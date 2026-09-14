"""실시간 급등주 대시보드 — Refresh 버튼으로 그 시점에 다시 수집·분석.

    python live.py            →  http://127.0.0.1:8765 자동 오픈
    python live.py --port 9000 --no-open

보여주는 것
  · 현재 상승률 상위 KOSPI 20 / KOSDAQ 10
  · 최근 3거래일 등락 추세 + 오늘 등락 (종가 기준 막대)
  · "왜 오르나" — 당일 공시 · 뉴스 헤드라인 · 업종 동반 상승(테마) · 거래대금 급증
  · 종목별 바로가기 (네이버 종목·뉴스·토론실, 구글뉴스, 유튜브 검색)

왜 정적 리포트가 아니라 서버인가
  버튼을 눌러 '그 시점에 다시 공부'하려면 누를 때마다 서버가 새로 수집해야 한다.
  파일로 열리는 HTML은 그럴 수 없다(브라우저에서 네이버·DART를 직접 부르면 CORS로 막힌다).

수집하지 않는 것 — 증권가 찌라시, 유튜브 생방송 내용
  · 찌라시: 공개된 수집 경로가 없고, 미확인 중요정보를 모아 퍼뜨리는 행위는
    자본시장법상 시장질서 교란행위가 될 수 있어 수집·합성하지 않는다.
  · 유튜브 생방송: 검색은 Data API 키가 필요하고, 생방송 자막은 대개 제공되지 않아
    '방송 내용'을 신뢰성 있게 읽어올 방법이 없다. 추측으로 채우지 않는다.
  대신 확인 가능한 근거(공시·뉴스·업종 동반·거래대금)를 제시하고,
  사람이 직접 훑을 수 있도록 토론실·유튜브 검색 링크를 함께 둔다.
"""
from __future__ import annotations
import json
import time
import webbrowser
import datetime as dt
import threading
import concurrent.futures as cf
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs

import requests
from config import UA, stock_api_get

KST = dt.timezone(dt.timedelta(hours=9))
PAGE_URL = "https://m.stock.naver.com/api/stocks/up/{market}?page={page}&pageSize={size}"
INTEG_URL = "https://m.stock.naver.com/api/stock/{code}/integration"
N_KOSPI, N_KOSDAQ = 20, 10
NEWS_TTL = 300          # 종목 뉴스 캐시(초) — 버튼을 연타해도 과도한 요청이 되지 않게
DISC_TTL = 180          # 당일 공시 캐시(초)
IND_TTL = 86400         # 업종명 매핑 캐시(초)

_cache: dict[str, tuple[float, object]] = {}
_lock = threading.Lock()


def _cached(key: str, ttl: int, fn):
    with _lock:
        hit = _cache.get(key)
        if hit and time.time() - hit[0] < ttl:
            return hit[1]
    val = fn()
    with _lock:
        _cache[key] = (time.time(), val)
    return val


def _mobile_json(url: str, timeout: int = 12):
    r = requests.get(url, timeout=timeout, headers={
        "User-Agent": ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
                       "AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148"),
        "Referer": "https://m.stock.naver.com/", "Accept": "application/json"})
    r.raise_for_status()
    return r.json()


def _num(s, d=0.0) -> float:
    if s is None:
        return d
    t = str(s).replace(",", "").strip()
    if not t or t in ("N/A", "-"):
        return d
    try:
        return float(t)
    except ValueError:
        return d


# ---------- 수집 ----------
def fetch_risers(market: str, n: int) -> list[dict]:
    """현재 상승률 상위 보통주 n개.

    KOSPI 상승률 순위는 레버리지·인버스 ETN이 대부분을 차지한다(상위 60개 중 46개).
    그래서 넉넉히 받아 ETF·ETN·우선주·스팩을 걸러내고, 부족하면 다음 페이지를 더 읽는다.
    """
    out: list[dict] = []
    seen: set[str] = set()
    for page in range(1, 5):
        try:
            data = _mobile_json(PAGE_URL.format(market=market, page=page, size=100))
        except Exception:
            break
        stocks = data.get("stocks") or []
        if not stocks:
            break
        out.extend(_pick(stocks, seen, market))
        if len(out) >= n or len(stocks) < 100:
            break
    return out[:n]


def _pick(stocks: list[dict], seen: set[str], market: str) -> list[dict]:
    out = []
    for x in stocks:
        code = str(x.get("itemCode", ""))
        if code in seen:
            continue
        if x.get("stockEndType") != "stock" or not code.endswith("0"):
            continue
        if "스팩" in (x.get("stockName") or ""):
            continue
        seen.add(code)
        out.append({
            "code": code, "name": x["stockName"], "market": market,
            "price": _num(x.get("closePrice")),
            "chg": _num(x.get("fluctuationsRatio")),
            "tvalue": _num(x.get("accumulatedTradingValue")) / 100,   # 백만→억
            "mcap": _num(x.get("marketValue")),
            "volume": _num(x.get("accumulatedTradingVolume")),
            "limit_up": (x.get("compareToPreviousPrice") or {}).get("name") == "UPPER_LIMIT",
            "status": x.get("marketStatus"),
            "asof": x.get("localTradedAt", "")[:19].replace("T", " "),
        })
    return out


def industry_map() -> dict[str, str]:
    """업종코드 → 업종명."""
    def fn():
        try:
            # pageSize 는 200이 상한 — 300을 넣으면 400이 떨어진다(업종은 80개 안팎이라 충분)
            rows = stock_api_get("/domestic/market/upjong/list",
                                 {"startIdx": 0, "pageSize": 200})
            return {str(r.get("no")): r.get("name") for r in rows or []}
        except Exception:
            return {}
    return _cached("industry_map", IND_TTL, fn)


def industry_of(code: str) -> str:
    """종목의 업종명 (종목당 1회만 조회하고 캐시)."""
    def fn():
        try:
            d = _mobile_json(INTEG_URL.format(code=code), timeout=10)
            return industry_map().get(str(d.get("industryCode")), "")
        except Exception:
            return ""
    return _cached(f"ind:{code}", IND_TTL, fn)


def trends(movers: list[dict]) -> dict[str, dict]:
    """최근 4거래일 종가로 3일 등락 추세. yfinance 일괄 1회 요청."""
    if not movers:
        return {}
    import warnings
    import yfinance as yf
    sym = {m["code"] + (".KQ" if m["market"] == "KOSDAQ" else ".KS"): m["code"]
           for m in movers}
    out: dict[str, dict] = {}
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            raw = yf.download(list(sym), period="1mo", interval="1d", group_by="ticker",
                              auto_adjust=True, progress=False, threads=True)
    except Exception:
        return {}
    import pandas as pd
    for s, code in sym.items():
        try:
            d = raw[s] if isinstance(raw.columns, pd.MultiIndex) else raw
            c = d["Close"].dropna()
            if len(c) < 5:
                continue
            ret = (c.pct_change() * 100).dropna()
            last = ret.tail(4)
            out[code] = {
                "days": [x.strftime("%m/%d") for x in last.index],
                "rets": [round(float(v), 2) for v in last.to_numpy()],
                "cum3": round(float(((c.iloc[-1] / c.iloc[-4]) - 1) * 100), 2) if len(c) >= 4 else None,
            }
        except Exception:
            continue
    return out


def today_disclosures() -> dict[str, list[dict]]:
    """당일(+전일 장마감 후) 공시를 회사명으로 묶어 둔다."""
    def fn():
        from sources.disclosure import fetch_day
        today = dt.datetime.now(KST).date()
        rows = []
        for d in (today, today - dt.timedelta(days=1)):
            if d.weekday() < 5:
                rows.extend(fetch_day(d))
        by: dict[str, list[dict]] = {}
        for r in rows:
            if r["category"] in ("정기보고서", "증권발행", "주주·지분", "기타",
                                 "감사보고서", "시장안내", "자산유동화"):
                continue
            by.setdefault(r["name"], []).append(r)
        return by
    return _cached("disc_today", DISC_TTL, fn)


def stock_news(name: str) -> dict:
    def fn():
        from sources.news import fetch_stock_news
        try:
            return fetch_stock_news(name, n=4, days=2)
        except Exception:
            return {"items": [], "pos": 0, "neg": 0, "tone": "중립", "n": 0}
    return _cached(f"news:{name}", NEWS_TTL, fn)


# ---------- 이유 조립 ----------
def build_reasons(m: dict, disc: dict, theme_count: dict) -> list[dict]:
    """왜 오르나 — 확인 가능한 근거만 모은다. 강한 근거부터."""
    out = []
    for d in disc.get(m["name"], [])[:3]:
        out.append({"kind": "공시", "weight": 3,
                    "text": f"[{d['category']}] {d['title'][:60]}",
                    "note": f"{d['date']} {d['time']} 접수"})

    ind = m.get("industry") or ""
    n_same = theme_count.get(ind, 0)
    if ind and n_same >= 2:
        out.append({"kind": "테마", "weight": 2,
                    "text": f"'{ind}' 업종에서 상승 상위에 {n_same}종목 동반 진입",
                    "note": "개별 이슈보다 업종·테마 이슈일 가능성"})

    if m.get("mcap") and m.get("tvalue"):
        turn = m["tvalue"] / m["mcap"] * 100
        if turn >= 5:
            out.append({"kind": "수급", "weight": 2,
                        "text": f"거래대금 {m['tvalue']:,.0f}억 = 시총의 {turn:.1f}%",
                        "note": "회전율이 높아 단기 자금이 집중된 상태"})

    if m.get("limit_up"):
        out.append({"kind": "가격", "weight": 2, "text": "상한가",
                    "note": "추격 진입 시 변동성·체결 위험이 큽니다"})

    nw = stock_news(m["name"])
    for it in nw.get("items", [])[:3]:
        out.append({"kind": "뉴스", "weight": 1 + (1 if it["tone"] == "호재" else 0),
                    "text": it["title"][:70], "note": it.get("source", ""),
                    "tone": it["tone"], "link": it.get("link", "")})

    t = m.get("trend") or {}
    if t.get("cum3") is not None and t["cum3"] >= 15:
        out.append({"kind": "주의", "weight": 0,
                    "text": f"최근 3거래일 누적 {t['cum3']:+.1f}%",
                    "note": "이미 크게 오른 뒤 — 학습된 패턴상 연속 급등 다음 날은 평균을 밑돕니다"})

    if not out:
        out.append({"kind": "미확인", "weight": 0,
                    "text": "공시·뉴스에서 확인되는 사유가 없습니다",
                    "note": "사유 불명 급등은 추격을 피하고 토론실·유튜브를 직접 확인하세요"})
    out.sort(key=lambda r: -r["weight"])
    return out[:6]


def collect(log=print) -> dict:
    t0 = time.time()
    movers: list[dict] = []
    for mk, n in (("KOSPI", N_KOSPI), ("KOSDAQ", N_KOSDAQ)):
        try:
            movers.extend(fetch_risers(mk, n))
        except Exception as e:
            log(f"[경고] {mk} 상승률 수집 실패: {e}")

    tr = trends(movers)
    with cf.ThreadPoolExecutor(8) as ex:
        inds = list(ex.map(lambda m: industry_of(m["code"]), movers))
    for m, ind in zip(movers, inds):
        m["industry"] = ind
        m["trend"] = tr.get(m["code"], {})

    theme_count: dict[str, int] = {}
    for m in movers:
        if m["industry"]:
            theme_count[m["industry"]] = theme_count.get(m["industry"], 0) + 1

    try:
        disc = today_disclosures()
    except Exception as e:
        log(f"[경고] 공시 수집 실패: {e}")
        disc = {}

    with cf.ThreadPoolExecutor(8) as ex:
        list(ex.map(lambda m: stock_news(m["name"]), movers))   # 캐시 예열(병렬)
    for m in movers:
        m["reasons"] = build_reasons(m, disc, theme_count)
        nw = stock_news(m["name"])
        m["news_tone"] = nw.get("tone", "중립")

    now = dt.datetime.now(KST)
    status = movers[0].get("status") if movers else ""
    return {
        "updated": now.strftime("%Y-%m-%d %H:%M:%S KST"),
        "elapsed": round(time.time() - t0, 1),
        "market_status": status,
        "kospi": [m for m in movers if m["market"] == "KOSPI"],
        "kosdaq": [m for m in movers if m["market"] == "KOSDAQ"],
        "themes": sorted([{"name": k, "n": v} for k, v in theme_count.items() if v >= 2],
                         key=lambda x: -x["n"]),
    }


# ---------- 웹 ----------
PAGE = r"""<!doctype html><html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>실시간 급등주 — 왜 오르나</title>
<style>
 :root{--navy:#1b2a41;--green:#2a7d53;--red:#c0392b;--blue:#1558b0;--gray:#6b7280;--light:#f2f5f7}
 *{box-sizing:border-box}
 body{font-family:'맑은 고딕','Apple SD Gothic Neo',sans-serif;margin:0;background:#fafbfc;color:var(--navy)}
 header{position:sticky;top:0;z-index:10;background:var(--navy);color:#fff;padding:12px 18px;
        display:flex;align-items:center;gap:14px;flex-wrap:wrap}
 header h1{font-size:17px;margin:0}
 .meta{font-size:12px;color:#c9d6e2}
 button{font:inherit;font-weight:700;border:0;border-radius:7px;padding:9px 18px;cursor:pointer;
        background:var(--green);color:#fff}
 button:disabled{background:#7f8c8d;cursor:progress}
 label{font-size:12px;color:#c9d6e2;display:flex;align-items:center;gap:5px}
 main{padding:16px 18px 40px;max-width:1500px;margin:0 auto}
 h2{font-size:16px;margin:22px 0 8px;border-left:4px solid var(--green);padding-left:8px}
 table{border-collapse:collapse;width:100%;background:#fff;font-size:13px}
 th,td{border:1px solid #e3e7eb;padding:6px 8px;vertical-align:top}
 th{background:var(--navy);color:#fff;font-weight:700;white-space:nowrap;font-size:12px}
 td.c{text-align:center;white-space:nowrap}
 tr:nth-child(even) td{background:#fafcfd}
 .up{color:var(--red);font-weight:700} .dn{color:var(--blue)}
 .nm{font-weight:700} .nm a{color:inherit;text-decoration:none;border-bottom:1px dotted #9aa3ad}
 .nm a:hover{color:var(--green)}
 .sub{color:var(--gray);font-size:11px}
 .bars{display:flex;align-items:flex-end;gap:3px;height:34px}
 .bar{width:13px;border-radius:2px 2px 0 0;position:relative}
 .bar span{position:absolute;top:-13px;left:50%;transform:translateX(-50%);font-size:9px;color:var(--gray)}
 .rsn{list-style:none;margin:0;padding:0}
 .rsn li{margin:0 0 4px;line-height:1.35}
 .tag{display:inline-block;font-size:10px;font-weight:700;color:#fff;border-radius:3px;
      padding:1px 5px;margin-right:5px}
 .t공시{background:var(--green)} .t테마{background:var(--blue)} .t수급{background:#b47e0a}
 .t뉴스{background:#5b6b7c} .t가격{background:var(--red)} .t주의{background:#8e44ad}
 .t미확인{background:#95a5a6}
 .links a{font-size:11px;color:var(--blue);text-decoration:none;margin-right:6px;white-space:nowrap}
 .links a:hover{text-decoration:underline}
 .note{background:#fff8e6;border:1px solid #f0e0a0;border-radius:8px;padding:10px 13px;
       font-size:12px;line-height:1.5;margin:14px 0}
 .themes{font-size:12px;color:var(--gray);margin:6px 0 0}
 #err{background:#fdecec;border:1px solid #f3b6b6;color:var(--red);padding:9px 12px;
      border-radius:7px;font-size:12px;display:none;margin:10px 0}
 .spin{display:inline-block;width:12px;height:12px;border:2px solid #fff6;border-top-color:#fff;
       border-radius:50%;animation:s .8s linear infinite;vertical-align:-2px;margin-right:6px}
 @keyframes s{to{transform:rotate(360deg)}}
</style></head><body>
<header>
  <h1>⚡ 실시간 급등주 — 왜 오르나</h1>
  <button id="rf" onclick="load()">↻ Refresh</button>
  <label><input type="checkbox" id="auto"> 60초마다 자동</label>
  <span class="meta" id="meta">불러오는 중…</span>
</header>
<main>
  <div id="err"></div>
  <div class="note">
    <b>이 화면은 버튼을 누른 그 시점에 다시 수집합니다.</b> 상승률 순위·3일 추세·당일 공시·뉴스를 새로 받아
    상승 사유를 다시 정리합니다.<br>
    <b>증권가 찌라시와 유튜브 생방송 내용은 수집하지 않습니다</b> — 찌라시는 공개 수집 경로가 없고 미확인
    중요정보를 모아 퍼뜨리는 것은 자본시장법상 시장질서 교란행위가 될 수 있습니다. 유튜브 생방송은 자막이
    제공되지 않아 내용을 신뢰성 있게 읽을 방법이 없습니다. 추측으로 채우지 않고, 확인 가능한 근거(공시·뉴스·
    업종 동반·거래대금)만 제시합니다. 종목별 <b>토론실·유튜브 검색 링크</b>로 직접 확인하세요.<br>
    <span style="color:#c0392b">⚠️ 급등 종목 추격매수는 손실 위험이 큽니다. 투자 판단과 책임은 본인에게 있습니다.</span>
  </div>
  <div id="body"></div>
</main>
<script>
const $ = s => document.querySelector(s);
function bars(t){
  if(!t || !t.rets || !t.rets.length) return '<span class="sub">-</span>';
  const mx = Math.max(3, ...t.rets.map(v => Math.abs(v)));
  return '<div class="bars">' + t.rets.map((v,i) => {
    const h = Math.max(3, Math.round(Math.abs(v)/mx*26));
    const col = v >= 0 ? '#c0392b' : '#1558b0';
    return `<div class="bar" style="height:${h}px;background:${col}" title="${t.days[i]} ${v>0?'+':''}${v}%">`
         + `<span>${v>0?'+':''}${v}</span></div>`;
  }).join('') + '</div><div class="sub">' + t.days.join(' ') +
    (t.cum3!=null ? ` · 3일 누적 ${t.cum3>0?'+':''}${t.cum3}%` : '') + '</div>';
}
function reasons(rs){
  return '<ul class="rsn">' + rs.map(r => {
    const body = r.link ? `<a href="${r.link}" target="_blank" rel="noopener" style="color:inherit">${esc(r.text)}</a>` : esc(r.text);
    return `<li><span class="tag t${r.kind}">${r.kind}</span>${body}`
         + (r.note ? ` <span class="sub">${esc(r.note)}</span>` : '') + '</li>';
  }).join('') + '</ul>';
}
function esc(s){ return String(s==null?'':s).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c])); }
function links(m){
  const q = encodeURIComponent(m.name);
  return `<div class="links">`
   + `<a href="https://m.stock.naver.com/domestic/stock/${m.code}/total" target="_blank" rel="noopener">차트</a>`
   + `<a href="https://m.stock.naver.com/domestic/stock/${m.code}/news" target="_blank" rel="noopener">뉴스</a>`
   + `<a href="https://m.stock.naver.com/domestic/stock/${m.code}/discuss" target="_blank" rel="noopener">토론실</a>`
   + `<a href="https://news.google.com/search?q=${q}&hl=ko&gl=KR&ceid=KR:ko" target="_blank" rel="noopener">구글뉴스</a>`
   + `<a href="https://www.youtube.com/results?search_query=${q}+주가" target="_blank" rel="noopener">유튜브</a>`
   + `</div>`;
}
function table(rows, title){
  if(!rows.length) return `<h2>${title}</h2><p class="sub">수집된 종목이 없습니다.</p>`;
  const body = rows.map((m,i) => `<tr>
    <td class="c">${i+1}</td>
    <td class="nm"><a href="https://m.stock.naver.com/domestic/stock/${m.code}/total" target="_blank" rel="noopener">${esc(m.name)}</a>
        <div class="sub">${m.code}${m.industry ? ' · ' + esc(m.industry) : ''}</div>${links(m)}</td>
    <td class="c">${m.price.toLocaleString()}</td>
    <td class="c up">+${m.chg.toFixed(2)}%${m.limit_up ? '<div class="sub" style="color:#c0392b">상한가</div>' : ''}</td>
    <td class="c">${bars(m.trend)}</td>
    <td class="c">${m.tvalue.toLocaleString(undefined,{maximumFractionDigits:0})}억<div class="sub">시총 ${m.mcap.toLocaleString(undefined,{maximumFractionDigits:0})}억</div></td>
    <td>${reasons(m.reasons)}</td></tr>`).join('');
  return `<h2>${title}</h2><table>
    <tr><th>#</th><th>종목</th><th>현재가</th><th>등락률</th><th>최근 3거래일 + 오늘</th>
        <th>거래대금</th><th>왜 오르나 (확인 가능한 근거)</th></tr>${body}</table>`;
}
async function load(){
  const b = $('#rf'); b.disabled = true; b.textContent = '수집 중…';
  $('#meta').innerHTML = '<span class="spin"></span>상승률·추세·공시·뉴스 재수집 중';
  $('#err').style.display = 'none';
  try{
    const r = await fetch('/api/movers?t=' + Date.now());
    if(!r.ok) throw new Error('HTTP ' + r.status);
    const d = await r.json();
    $('#body').innerHTML =
      (d.themes && d.themes.length ? `<p class="themes">동반 상승 업종: ` +
        d.themes.map(t => `<b>${esc(t.name)}</b> ${t.n}종목`).join(' · ') + `</p>` : '')
      + table(d.kospi, 'KOSPI 상승률 상위 ' + d.kospi.length)
      + table(d.kosdaq, 'KOSDAQ 상승률 상위 ' + d.kosdaq.length);
    const st = {OPEN:'장중', CLOSE:'장마감', PREOPEN:'장전'}[d.market_status] || d.market_status || '';
    $('#meta').textContent = `갱신 ${d.updated} · ${st} · 수집 ${d.elapsed}초`;
  }catch(e){
    $('#err').style.display = 'block';
    $('#err').textContent = '수집 실패: ' + e.message + ' — 잠시 후 다시 누르거나 서버 로그를 확인하세요.';
    $('#meta').textContent = '갱신 실패';
  }finally{ b.disabled = false; b.textContent = '↻ Refresh'; }
}
let timer = null;
$('#auto').addEventListener('change', e => {
  clearInterval(timer);
  if(e.target.checked) timer = setInterval(load, 60000);
});
load();
</script></body></html>"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass                      # 기본 접근로그는 끄고 필요한 것만 직접 찍는다

    def _send(self, code: int, ctype: str, body: bytes):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/":
            self._send(200, "text/html; charset=utf-8", PAGE.encode("utf-8"))
        elif path == "/api/movers":
            t0 = time.time()
            try:
                data = collect(log=lambda m: print(f"  {m}", flush=True))
                print(f"[{dt.datetime.now(KST):%H:%M:%S}] 갱신 완료 "
                      f"(KOSPI {len(data['kospi'])} · KOSDAQ {len(data['kosdaq'])} · "
                      f"{time.time() - t0:.1f}초)", flush=True)
                self._send(200, "application/json; charset=utf-8",
                           json.dumps(data, ensure_ascii=False).encode("utf-8"))
            except Exception as e:
                print(f"[오류] {type(e).__name__}: {e}", flush=True)
                self._send(500, "application/json; charset=utf-8",
                           json.dumps({"error": str(e)}, ensure_ascii=False).encode("utf-8"))
        else:
            self._send(404, "text/plain; charset=utf-8", b"not found")


def main() -> None:
    import sys
    port = 8765
    if "--port" in sys.argv:
        port = int(sys.argv[sys.argv.index("--port") + 1])
    url = f"http://127.0.0.1:{port}"
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"실시간 급등주 대시보드: {url}   (Ctrl+C 로 종료)", flush=True)
    if "--no-open" not in sys.argv:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n종료합니다.")
        srv.shutdown()


if __name__ == "__main__":
    main()
