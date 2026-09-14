"""리포트 생성 — 상세 HTML(로컬 저장) + 카카오 '나에게 보내기'용 200자 이하 메시지 청크."""
from __future__ import annotations
import datetime as dt
from html import escape
from config import REPORTS_DIR

ARROW = {"매수": "🟢매수", "매도": "🔴매도", "중립": "⚪중립"}

# 종목명 클릭 시 이동할 상세 페이지. 네이버 모바일 종목 페이지는 일봉·주봉 차트와
# 거래량·투자자별 매매가 한 화면에 있어 주간 흐름을 바로 볼 수 있다.
# 리포트를 주로 폰(카톡 '자세히 보기')에서 열기 때문에 모바일 주소를 기본으로 쓴다.
# PC 화면을 선호하면 https://stock.naver.com/domestic/stock/{code}/price 로 바꾸면 된다.
STOCK_URL = "https://m.stock.naver.com/domestic/stock/{code}/total"


def _link(code: str, label: str, cls: str = "", bold: bool = False) -> str:
    """종목 상세(네이버 증권) 링크. 코드가 없으면 글자만 돌려준다."""
    text = f"<b>{escape(label)}</b>" if bold else escape(label)
    code = str(code or "").strip()
    if not code.isdigit():
        return text
    return (f"<a href='{STOCK_URL.format(code=code)}' target='_blank' rel='noopener' "
            f"class='slink {cls}' title='{escape(label)} 상세·차트 (네이버 증권)'>{text}</a>")


def _f(n: int) -> str:
    return f"{n:+,}"


# ---------- 카카오 메시지(요약) ----------
def kakao_chunks(A: dict, today: str, gen_at: str | None = None) -> list[str]:
    """카카오 텍스트 템플릿(최대 200자) 제한에 맞춘 2~3개 메시지."""
    tone = A["us_tone"]
    fx = A.get("fx") or {}
    dep = A.get("deposit") or {}
    msgs = []

    # 1) 헤드라인 + 미국 시황
    head = (f"📈 한국증시 수급 브리핑\n🕕 {gen_at or today} 생성\n"
            f"[美 전일] 나스닥 {tone['ixic']:+.1f}% · 반도체 {tone['sox']:+.1f}%\n"
            f"→ {tone['tone']}")
    msgs.append(head[:200])

    # 1.5) 단기 데이트레이딩 — 매크로 게이트 + 추천/지양 상위
    d = A.get("daytrade") or {}
    if d.get("buy"):
        g, m = d["gate"], d["model"]
        msgs.append((f"⚡단기매매 게이트: {g['state']}\n"
                     f"점수 {g['score']:+.2f} · 권장 최대 {g['max_positions']}종목\n"
                     f"{g['advice']}\n"
                     f"목표 +{d['target_pct']:.0f}% 당일청산")[:200])
        def nm(x):
            return f"{x['name']}({x['hit_prob']:.0f}%)"
        msgs.append((f"🟢매수후보 TOP5 (도달확률)\n"
                     + "\n".join(f"{i}. {nm(x)} {x['ev']:+.2f}%"
                                 for i, x in enumerate(d["buy"][:5], 1)))[:200])
        msgs.append((f"🔴지양 TOP5 (기대수익)\n"
                     + " / ".join(f"{x['name']}({x['ev']:+.1f}%)" for x in d["avoid"][:5])
                     + f"\n검증{m['days']}일: 상위 {m['top_pnl']:+.2f}% vs 시장 "
                       f"{m['base_pnl']:+.2f}% → {m['verdict']}")[:200])

    # 2) 코스피 투자자별 예측
    for mk in ("KOSPI", "KOSDAQ"):
        m = A["markets"].get(mk)
        if not m:
            continue
        p = m["predictions"]
        line = (f"[{mk}] 당일 수급 예측\n"
                f"외국인 {ARROW[p['외국인']['dir']]}({p['외국인']['scale']}) {p['외국인']['est_range']}\n"
                f"기관 {ARROW[p['기관계']['dir']]}({p['기관계']['scale']})\n"
                f"개인 {ARROW[p['개인']['dir']]}({p['개인']['scale']})")
        msgs.append(line[:200])

    # 2.5) 직전일 매크로 — 원/달러 + 고객예탁금
    macro = "[직전일 매크로]"
    if fx:
        macro += (f"\n원/달러 {fx['level']:,.0f}원 (전일 {fx['chg_1d_won']:+.1f}원 "
                  f"{fx['chg_1d_pct']:+.2f}%, 원화 {fx['won_dir']})")
    if dep:
        macro += (f"\n고객예탁금 {dep['고객예탁금']/10000:,.1f}조 ({dep['trend']}, "
                  f"전일 {dep['전일대비']:+,}억)")
    if fx or dep:
        msgs.append(macro[:200])

    # 3) 섹터 영향 + 리밸런싱
    imp = A["sector_impact"][:3]
    imp_s = " ".join(f"{r['kr_sector']}{r['direction']}" for r in imp)
    reb = A["markets"].get("KOSPI", {}).get("rebalancing", {})
    reb_pen = reb.get("연기금", "")
    tail = (f"[섹터 영향(美→韓)] {imp_s}\n"
            f"[리밸런싱] {reb_pen.split(':',1)[-1].strip() if reb_pen else '-'}")
    msgs.append(tail[:200])

    # 3.5) KOSPI 개별종목 — 관심종목 + 상승 상위
    stk = A.get("kospi_stocks") or {}
    if stk.get("top"):
        w = " ".join(f"{x['name']} {x['chg']:+.1f}%({x['rank']}위)" for x in stk.get("watch", []))
        tops = " ".join(f"{x['name']} {x['chg']:+.1f}%" for x in stk["top"][:3])
        smsg = f"[KOSPI 종목]\n{w}\n🔺상승상위 {tops}"
        msgs.append(smsg[:200])

    # 3.7) 주요 뉴스 & 이벤트
    n = A.get("news") or {}
    if n:
        us = n.get("news_us") or []
        kr = n.get("news_kr") or []
        if us:
            u = us[0]
            us_line = f"{u.get('title_ko') or u['title']}\n({u['title']})"
            msgs.append((f"[美 전일뉴스]\n{us_line}")[:200])
        if kr:
            msgs.append((f"[韓 전일뉴스]\n· " + "\n· ".join(x["title"] for x in kr[:2]))[:200])
        ev = n.get("events", {})
        def evline(items):
            return " / ".join(f"{e['title']}" for e in items[:2]) if items else "-"
        emsg = (f"[오늘·내일 이벤트]\n🇺🇸 {evline(ev.get('US'))}\n🇰🇷 {evline(ev.get('KR'))}")
        msgs.append(emsg[:200])

    msgs.append("※ 확률적 휴리스틱 추정치이며 투자 권유가 아닙니다. 이 메시지들이 오늘의 브리핑 전문입니다.")
    return msgs


# ---------- 상세 HTML ----------
def _pred_rows(preds: dict) -> str:
    order = ["외국인", "기관계", "개인"]
    tr = ""
    for k in order:
        p = preds[k]
        color = {"매수": "#e11", "매도": "#06c", "중립": "#777"}[p["dir"]]
        reasons = "<br>".join("· " + r for r in p["reasons"])
        last = p.get("stats", {}).get("last", 0)
        last_c = "#e11" if last > 0 else ("#06c" if last < 0 else "#777")
        last_icon = "🟢" if last > 0 else ("🔴" if last < 0 else "⚪")
        tr += (f"<tr><td><b>{k}</b></td>"
               f"<td style='color:{last_c}'>{last_icon} {last:+,}</td>"
               f"<td style='color:{color};font-weight:700'>{ARROW[p['dir']]}</td>"
               f"<td>{p['scale']}</td><td>{p['est_range']}</td>"
               f"<td>{int(p['conf']*100)}%</td>"
               f"<td class='reason'>{reasons}</td></tr>")
    return tr


def _macro_block(A: dict) -> str:
    fx = A.get("fx") or {}
    dep = A.get("deposit") or {}
    if not fx and not dep:
        return ""
    fx_html = ""
    if fx:
        arrow = "▲" if fx["chg_1d_won"] > 0 else ("▼" if fx["chg_1d_won"] < 0 else "―")
        favor = ("외국인 우호" if fx["won_dir"] == "강세"
                 else "외국인 비우호" if fx["won_dir"] == "약세" else "중립")
        trail = " → ".join(f"{x:,.0f}" for x in fx["recent"])
        fx_html = f"""
        <div><b>원/달러 환율</b> <span class="sub">직전일 {fx['date']}</span><br>
         <span style="font-size:20px;font-weight:700">{fx['level']:,.1f}원</span> {arrow}
         전일대비 {fx['chg_1d_won']:+.1f}원 ({fx['chg_1d_pct']:+.2f}%) · 5일 {fx['chg_5d_pct']:+.2f}%<br>
         원화 <b>{fx['won_dir']}</b> ({favor})<br>
         <span class="sub">최근 5일: {trail}</span></div>"""
    dep_html = ""
    if dep:
        arrow = "▲" if dep["전일대비"] > 0 else ("▼" if dep["전일대비"] < 0 else "―")
        cap = ("개인 매수여력 확대" if dep["trend"] == "증가"
               else "개인 매수여력 축소" if dep["trend"] == "감소" else "보합")
        dep_html = f"""
        <div><b>고객예탁금</b> <span class="sub">직전일 {dep['date']} (T+2 공표)</span><br>
         <span style="font-size:20px;font-weight:700">{dep['고객예탁금']/10000:,.1f}조원</span> {arrow}
         전일 {dep['전일대비']:+,}억 · 5일 {dep['5일대비']:+,}억<br>
         <b>{dep['trend']}</b> → {cap}<br>
         <span class="sub">신용잔고 {dep['신용잔고']/10000:,.1f}조원</span></div>"""
    return f"""
    <h2>직전일 매크로·수급환경</h2>
    <div class="cols">{fx_html}{dep_html}</div>"""


def _indices_table(A: dict) -> str:
    idx = A.get("us_indices") or []
    if not idx:
        return ""
    cells = ""
    for it in idx:
        c = "#e11" if it["chg_pct"] > 0 else ("#06c" if it["chg_pct"] < 0 else "#777")
        cells += (f"<tr><td style='text-align:left'><b>{it['name']}</b></td>"
                  f"<td>{it['close']:,.2f}</td>"
                  f"<td style='color:{c};font-weight:700'>{it['chg_pct']:+.2f}%</td></tr>")
    return f"""
    <h2>미국 전일 주요 지수 <span class="sub">최근 마감 {A.get('us_asof') or '-'}</span></h2>
    <table class="grid"><tr><th>지수</th><th>종가</th><th>등락률</th></tr>{cells}</table>"""


def _arrow(pct) -> str:
    if pct is None:
        return "<span style='color:#aaa'>·</span>"
    if pct > 0:
        return "<span style='color:#e11'>▲</span>"
    if pct < 0:
        return "<span style='color:#06c'>▼</span>"
    return "<span style='color:#777'>―</span>"


def _trend_cell(x: dict) -> str:
    """전전날 → 직전일 화살표 추이."""
    prev, last = x.get("chg_prev"), x.get("chg")
    pv = f"{prev:+.1f}" if prev is not None else "-"
    lv = f"{last:+.1f}" if last is not None else "-"
    return (f"<td style='white-space:nowrap'>{_arrow(prev)}<span class='sub'> {pv}</span> "
            f"→ {_arrow(last)}<span class='sub'> {lv}</span></td>")


def _stock_row(x: dict, rank: bool = False) -> str:
    c = "#e11" if x["chg"] > 0 else ("#06c" if x["chg"] < 0 else "#777")
    name = _link(x.get("code", ""), x["name"], bold=True)
    if rank and x.get("rank"):
        name += f" <span class='sub'>{x['rank']}위</span>"
    return (f"<tr><td style='text-align:left'>{name}</td>"
            f"{_trend_cell(x)}"
            f"<td style='color:{c};font-weight:700'>{x['chg']:+.2f}%</td>"
            f"<td>{x['price']:,}</td><td>{x['mcap']/10000:,.0f}조</td></tr>")


def _stocks_block(A: dict) -> str:
    s = A.get("kospi_stocks") or {}
    if not s or not s.get("top"):
        return ""
    hdr = ("<tr><th>종목</th><th>2일 추이<br><span class='sub'>전전날→직전일</span></th>"
           "<th>직전일 등락</th><th>현재가</th><th>시총</th></tr>")
    watch = "".join(_stock_row(x, rank=True) for x in s.get("watch", []))
    mr = s.get("mid_rank", (0, 0))
    return f"""
    <h2>KOSPI 개별 종목 등락 <span class="sub">시총 상위 {s.get('universe',0)}종목 중 · 주가 등락률순</span></h2>
    <div class="sub" style="margin:2px 0 6px">▲상승 ▼하락 · 화살표 왼쪽=전전날, 오른쪽=직전일</div>
    <table class="grid">{hdr}{watch}</table>
    <div class="cols">
      <div><b>🔺 상승률 상위 10</b>
        <table class="grid">{hdr}{''.join(_stock_row(x) for x in s['top'])}</table></div>
      <div><b>중위 10</b> <span class="sub">({mr[0]}~{mr[1]}위)</span>
        <table class="grid">{hdr}{''.join(_stock_row(x) for x in s['mid'])}</table></div>
    </div>"""


def _news_block(A: dict) -> str:
    n = A.get("news") or {}
    if not n:
        return ""
    def news_ul(items):
        if not items:
            return "<li class='sub'>수집된 뉴스 없음</li>"
        li = ""
        for x in items:
            src = f" <span class='sub'>({x['source']})</span>" if x.get("source") else ""
            link = x.get("link") or "#"
            # 미국 뉴스는 한글 번역 + 원문(영어) 병기
            if x.get("title_ko"):
                headline = (f"{x['title_ko']} "
                            f"<span class='sub'>({x['title']})</span>")
            else:
                headline = x["title"]
            li += f"<li><a href='{link}' target='_blank'>{headline}</a>{src}</li>"
        return li

    def event_ul(items):
        if not items:
            return "<li class='sub'>예정 이벤트 없음</li>"
        li = ""
        badge = {"High": "🔴", "Medium": "🟠", "Low": "🟡"}
        for e in items:
            b = badge.get(e.get("impact", ""), "🔹" if e.get("tag") == "만기" else "📰")
            when = f"{e['date']} {e['time']}".strip()
            when = f"<span class='sub'>{when}</span> " if when.strip() else ""
            extra = ""
            if e.get("forecast") or e.get("previous"):
                extra = f" <span class='sub'>(예상 {e.get('forecast') or '-'}/이전 {e.get('previous') or '-'})</span>"
            li += f"<li>{b} {when}{e['title']}{extra}</li>"
        return li

    ev = n.get("events", {})
    return f"""
    <h2>📰 주요 뉴스 &amp; 이벤트</h2>
    <div class="cols">
      <div><b>🇺🇸 미국 전일 주요 뉴스</b><ul>{news_ul(n.get('news_us'))}</ul></div>
      <div><b>🇰🇷 한국 전일 주요 뉴스</b><ul>{news_ul(n.get('news_kr'))}</ul></div>
    </div>
    <div class="cols">
      <div><b>🇺🇸 미국 오늘·내일 이벤트</b><ul>{event_ul(ev.get('US'))}</ul></div>
      <div><b>🇰🇷 한국 오늘·내일 이벤트</b><ul>{event_ul(ev.get('KR'))}</ul></div>
    </div>
    <div class="sub">🔴High 🟠Medium 🟡Low 영향도 · 시각은 KST</div>"""


GATE_CSS = {"적극 진입": "go", "선별 진입": "go2", "관망": "wait", "진입 회피": "stop"}

# 정렬 토글 — 제목줄 클릭 시 해당 열 기준 재정렬(다시 클릭하면 역순).
# 표시값("+0.70%", "385,500", "54% (평균 46%)")을 파싱하지 않고 각 셀의 data-v(원시값)로 정렬한다.
SORT_ASSETS = """
<style>
 table.sortable th{cursor:pointer;user-select:none;white-space:nowrap}
 table.sortable th:hover{background:#eef6ff}
 table.sortable th .arrow{font-size:9px;margin-left:3px;color:#aaa}
 table.sortable th .arrow::after{content:"\\2195"}
 table.sortable th.asc .arrow,table.sortable th.desc .arrow{color:#2b6}
 table.sortable th.asc .arrow::after{content:"\\25B2"}
 table.sortable th.desc .arrow::after{content:"\\25BC"}
</style>
<script>
(function(){
  function val(cell){ return cell.getAttribute('data-v'); }
  function init(){
  document.querySelectorAll('table.sortable').forEach(function(table){
    var ths = Array.prototype.slice.call(table.querySelectorAll('thead th'));
    ths.forEach(function(th, idx){
      th.addEventListener('click', function(){
        var type = th.getAttribute('data-sort') || 'text';
        var cur = th.classList.contains('asc') ? 'asc'
                : th.classList.contains('desc') ? 'desc' : null;
        var dir = cur ? (cur === 'asc' ? 'desc' : 'asc')
                      : (th.getAttribute('data-first') || (type === 'num' ? 'desc' : 'asc'));
        ths.forEach(function(o){ o.classList.remove('asc','desc'); o.setAttribute('aria-sort','none'); });
        th.classList.add(dir);
        th.setAttribute('aria-sort', dir === 'asc' ? 'ascending' : 'descending');
        var body = table.tBodies[0], sign = (dir === 'asc' ? 1 : -1);
        var rows = Array.prototype.slice.call(body.rows);
        rows.sort(function(a, b){
          var x = val(a.cells[idx]), y = val(b.cells[idx]);
          if (type === 'num'){
            var nx = parseFloat(x), ny = parseFloat(y);
            if (isNaN(nx)) nx = -Infinity;
            if (isNaN(ny)) ny = -Infinity;
            return (nx - ny) * sign;
          }
          return String(x == null ? '' : x).localeCompare(String(y == null ? '' : y), 'ko') * sign;
        });
        rows.forEach(function(r){ body.appendChild(r); });
      });
    });
  });
  }
  // 이 스크립트는 표보다 앞에 놓이므로 DOM이 다 만들어진 뒤에 핸들러를 붙인다.
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
</script>"""


def _dt_head(k: int, target: float) -> str:
    """정렬 가능한 제목줄. (라벨, 정렬타입, 첫 클릭 방향)"""
    cols = [
        ("#", "num", "asc"),
        ("종목", "text", "asc"),
        ("시장", "text", "asc"),
        ("종가", "num", "desc"),
        ("직전일", "num", "desc"),
        (f"최근 {k}일 패턴", "text", "asc"),
        ("기대수익<br><span class='sub'>비용차감</span>", "num", "desc"),
        (f"+{target:.0f}% 도달확률", "num", "desc"),
        ("패턴<br>표본", "num", "desc"),
        ("20일<br>변동폭", "num", "desc"),
        ("공시<br><span class='sub'>전일 접수</span>", "num", "desc"),
        ("뉴스<br><span class='sub'>호재-악재</span>", "num", "desc"),
    ]
    th = "".join(f"<th data-sort='{t}' data-first='{d}' aria-sort='none' "
                 f"title='클릭하면 이 열 기준으로 재정렬'>{label}<span class='arrow'></span></th>"
                 for label, t, d in cols)
    return f"<thead><tr>{th}</tr></thead>"


def _dt_rows(items: list[dict]) -> str:
    out = ""
    for i, x in enumerate(items, 1):
        cls = "dn" if x["chg"] < 0 else "up"
        name, code = escape(str(x["name"])), escape(str(x["code"]))
        hit = (f"{x['hit_prob']:.0f}% <span class='sub'>(평균 {x['base_hit']:.0f}%)</span>"
               if x["hit_prob"] == x["hit_prob"] else "-")
        out += (f"<tr>"
                f"<td data-v='{i}'>{i}</td>"
                f"<td data-v=\"{name}\" style='text-align:left'>"
                f"{_link(x['code'], x['name'], bold=True)} "
                f"<span class='sub'>{_link(x['code'], x['code'])}</span></td>"
                f"<td data-v='{x['market']}' class='sub'>{x['market']}</td>"
                f"<td data-v='{x['close']:.0f}'>{x['close']:,.0f}</td>"
                f"<td data-v='{x['chg']:.2f}' class='{cls}'>{x['chg']:+.2f}%</td>"
                f"<td data-v='{x['pattern']}' style='text-align:left' class='reason'>"
                f"{x['pattern_text']}</td>"
                f"<td data-v='{x['ev']:.3f}'><b>{x['ev']:+.2f}%</b></td>"
                f"<td data-v='{x['hit_prob']:.1f}'>{hit}</td>"
                f"<td data-v='{x['pat_n']}' class='sub'>{x['pat_n']:,}</td>"
                f"<td data-v='{x['avg_range']:.2f}' class='sub'>{x['avg_range']:.1f}%</td>"
                f"{_disc_cell(x)}{_news_cell(x)}"
                f"</tr>")
    return out


def _disc_cell(x: dict) -> str:
    """전일 접수 공시 — 카테고리와 학습된 효과(%p). 위험 공시는 빨갛게."""
    cats = x.get("cats") or []
    if not cats:
        return "<td data-v='0' class='sub'>-</td>"
    shown = x.get("evt_shown", 0.0) or 0.0
    hard = x.get("hard") or []
    body = ", ".join(escape(c) for c in cats[:3])
    if len(cats) > 3:
        body += f" +{len(cats) - 3}"
    if hard:
        return (f"<td data-v='{shown:.3f}' class='reason' style='text-align:left'>"
                f"<b style='color:#c0392b'>⛔ {escape(hard[0])}</b><br>"
                f"<span class='sub'>{body}</span></td>")
    tag = f"<br><span class='sub'>{shown:+.2f}%p</span>" if abs(shown) >= 0.01 else ""
    return (f"<td data-v='{shown:.3f}' class='reason' style='text-align:left'>"
            f"<span class='sub'>{body}</span>{tag}</td>")


def _news_cell(x: dict) -> str:
    n = x.get("news") or {}
    if not n or not n.get("n"):
        return "<td data-v='-99' class='sub'>-</td>"
    net = int(n.get("pos", 0)) - int(n.get("neg", 0))
    icon = {"호재": "🟢", "악재": "🔴"}.get(n.get("tone"), "⚪")
    tip = escape(" / ".join(i["title"][:40] for i in n.get("items", [])[:2]))
    return (f"<td data-v='{net}' title=\"{tip}\">{icon}<br>"
            f"<span class='sub'>{net:+d}</span></td>")


def _pattern_table(d: dict) -> str:
    """모델이 실제로 학습한 패턴 순위 — 규칙성을 눈으로 확인하는 용도."""
    pt = d.get("patterns") or {}
    if not pt.get("best"):
        return ""

    def rows(items, mark):
        out = ""
        for x in items:
            out += (f"<tr><td>{mark}</td><td class='sub'>{x['market']}</td>"
                    f"<td><code>{x['pattern']}</code></td>"
                    f"<td style='text-align:left'>{x['text']}</td>"
                    f"<td><b>{x['pnl']:+.2f}%</b> <span class='sub'>(시장 {x['mu']:+.2f}%)</span></td>"
                    f"<td>{x['hit']:.0f}% <span class='sub'>(평균 {x['base']:.0f}%)</span></td>"
                    f"<td class='sub'>{x['n']:,}</td></tr>")
        return out

    return f"""
    <b>📐 학습된 패턴 순위</b> <span class="sub">직전 {pt['k']}일 패턴 {pt['count']}종 (표본 {pt['min_n']}건 이상)</span>
    <table class="grid">
      <tr><th></th><th>시장</th><th>패턴</th><th>해석</th><th>다음날 평균손익</th>
          <th>+{d['target_pct']:.0f}% 도달률</th><th>표본</th></tr>
      {rows(pt['best'], '🟢')}{rows(pt['worst'], '🔴')}
    </table>
    <div class="sub">패턴 기호열은 오래된 날 → 최근 날 순서 ·
    예 <code>UDD</code> = 급등 뒤 2일 연속 급락 → 다음 날 반등 경향</div>"""


def _disclosure_block(d: dict) -> str:
    """공시 축 — 학습된 카테고리 효과, 결합 기여도, 제외 종목, 전일 접수 공시."""
    dis = d.get("disclosure") or {}
    es = d.get("events") or {}
    if not dis.get("enabled"):
        return ""
    m = d["model"]
    gain = m.get("evt_gain") or {}

    def rows(items, mark):
        return "".join(
            f"<tr><td>{mark}</td><td class='sub'>{x['market']}</td>"
            f"<td style='text-align:left'>{escape(x['category'])}</td>"
            f"<td><b>{x['pnl']:+.2f}%</b> <span class='sub'>(시장 {x['mu']:+.2f}%)</span></td>"
            f"<td>{x['hit']:.0f}% <span class='sub'>(평균 {x['base']:.0f}%)</span></td>"
            f"<td class='sub'>{x['n']:,}</td></tr>" for x in items)

    eff_table = ""
    if es.get("best"):
        eff_table = f"""
    <b>📑 학습된 공시 효과</b>
    <span class="sub">카테고리 {es['count']}종(표본 {es['min_n']}건 이상) · 호재/악재를 데이터가 판정</span>
    <table class="grid">
      <tr><th></th><th>시장</th><th>공시 유형</th><th>다음날 평균손익</th>
          <th>+{d['target_pct']:.0f}% 도달률</th><th>표본</th></tr>
      {rows(es['best'][:6], '🟢')}{rows(es['worst'][:6], '🔴')}
    </table>"""

    contrib = ""
    if gain:
        used = "순위에 반영" if es.get("used") else "순위에 미반영"
        contrib = f"""
      <b>공시 결합 기여도</b> — {gain['pairs']}개 모델 조합 중 {gain['win']}개에서만 초과수익이 올라갔고,
      평균 변화는 <b>{gain['mean']:+.3f}%p</b>(최대 {gain['max']:+.3f} / 최소 {gain['min']:+.3f})입니다.
      채택 기준 {gain['min_gain']:+.2f}%p를 넘지 못하면 단순한 모델을 쓰므로 현재는 <b>{used}</b>입니다.<br>
      <span class="sub">공시 유형별 효과 자체는 의미가 읽히지만(아래 표), 하루 500종목 중 공시가 있는 종목이
      50~60개뿐이라 상위 20 선별에는 거의 영향을 주지 못합니다. 위험 공시 제외는 이와 무관하게 항상 적용됩니다.</span>"""

    excluded = [x for x in (dis.get("pending_list") or []) if x.get("hard")]
    exc_html = ""
    if excluded:
        lis = "".join(f"<li>{_link(x['code'], x['name'], bold=True)} "
                      f"<span class='sub'>{escape(x['code'])}</span> — "
                      f"<span style='color:#c0392b'>{escape(x['category'])}</span> "
                      f"<span class='sub'>{escape(x['title'][:70])}</span></li>" for x in excluded[:10])
        exc_html = f"""
    <div class="gate stop"><b>⛔ 위험 공시로 매수 후보에서 제외 ({len(excluded)}종목)</b>
      <ul>{lis}</ul>
      <span class="sub">상장폐지·감사의견거절·횡령·회생절차 등은 패턴과 무관하게 제외합니다.
      모회사가 자회사 건을 공시한 경우까지 걸러지지 않아 과도한 제외일 수 있으니 제목을 직접 확인하세요.</span>
    </div>"""

    notable = [x for x in (dis.get("pending_list") or [])
               if x["category"] not in ("정기보고서", "증권발행", "주주·지분", "기타",
                                        "IR개최", "임원변경", "감사보고서")][:12]
    not_html = ""
    if notable:
        lis = "".join(f"<li>{_link(x['code'], x['name'], bold=True)} "
                      f"<span class='sub'>[{escape(x['category'])}]</span> "
                      f"{escape(x['title'][:70])}</li>" for x in notable)
        not_html = f"""
    <b>🗂 기준일 이후 접수된 주요 공시</b>
    <span class="sub">전체 {dis['pending']}건 / {dis['pending_stocks']}종목 중 형식적 공시 제외</span>
    <ul>{lis}</ul>"""

    return f"""
    <div class="reb">
      <b>공시</b> DART 전체공시 {dis['rows']:,}건({dis['days']}일) → 유니버스 {dis['matched']:,}건 ·
      기준일 이후 {dis['pending']}건/{dis['pending_stocks']}종목<br>
      <span class="sub">접수일 다음 거래일에 배정 — 장 마감 후 공시가 다음 날 시가에 반영된다고 보고,
      브리핑이 06:07에 도는 만큼 당일 오전 공시는 쓰지 않습니다(백테스트와 실제 가용정보 일치).</span><br>
      {contrib}
    </div>
    {exc_html}
    {eff_table}
    {not_html}
"""


def _review_block(d: dict) -> str:
    """로그북 복기 — 실제로 내보낸 예측의 성적과 그에 따른 자기보정."""
    rv = d.get("review") or {}
    adj = d.get("adjust") or {}
    notes = "".join(f"<li>{escape(n)}</li>" for n in adj.get("notes", []))

    if not rv.get("ready"):
        return f"""
    <div class="reb">
      <b>📔 예측 로그북</b> — 아직 정산된 거래일이 없습니다. 매일 내보낸 예측을
      <code>data/predictions.csv</code> 에 쌓고, 그 거래일이 끝나면 실제 결과를 채웁니다.
      {rv.get('every', 5)}거래일이 모이면 복기가 시작됩니다.<br>
      <ul class="sub">{notes}</ul>
    </div>"""

    edge = rv.get("edge")
    edge_cls = ("go" if (edge or 0) >= 0.10 else "wait" if (edge or 0) >= 0 else "stop")
    gate_rows = "".join(
        f"<tr><td>{escape(g['state'])}</td><td>{g['sessions']}일</td>"
        f"<td><b>{g['pnl']:+.2f}%</b></td></tr>" for g in rv.get("by_gate", []))
    flow_rows = "".join(
        f"<tr><td>{escape(k)}</td><td>{v['n']}회</td><td><b>{v['acc']:.0f}%</b></td></tr>"
        for k, v in (rv.get("flow_acc") or {}).items())

    return f"""
    <div class="gate {edge_cls}">
      <b>📔 로그북 복기 — 실제로 내보낸 예측의 성적</b>
      <span class="sub">정산 {rv['sessions']}거래일 ({rv.get('first', '')} ~ {rv.get('last', '')}) ·
      {rv['picks']}건 · {rv.get('every', 5)}거래일마다 갱신
      {'· 이번 실행에서 갱신됨' if rv.get('refreshed') else ''}</span><br>
      매수 후보 일평균 <b>{rv['buy_pnl']:+.2f}%</b> ·
      지양 후보 {rv['avoid_pnl']:+.2f}% ·
      시장평균 {rv.get('market_pnl', float('nan')):+.2f}% ·
      <b>초과 {edge:+.2f}%p</b> ·
      +{d['target_pct']:.0f}% 도달률 {rv['buy_hit']:.0f}%
      {f"· 최근 5일 {rv['last5']:+.2f}%" if rv.get('last5') is not None else ''}<br>
      <div class="reason" style="margin-top:6px">
        <b>자기보정</b>{' 적용' if adj.get('applied') else ' 없음'}
        — 권장 종목수 ×{adj.get('confidence', 1.0)} ·
        도달확률 하한 +{adj.get('hit_margin', 0.0)}%p ·
        모드 {escape(str(adj.get('mode', 'normal')))}
        <ul>{notes}</ul>
      </div>
    </div>
    <div class="cols">
      <div><b>게이트 판정별 실제 성적</b>
        <table class="grid"><tr><th>게이트</th><th>거래일</th><th>매수 일평균</th></tr>
        {gate_rows or "<tr><td colspan='3' class='sub'>집계 전</td></tr>"}</table>
        <span class="sub">판정이 높을수록 성적이 좋아야 정상입니다. 역전되어 있으면 게이트를 의심하세요.</span>
      </div>
      <div><b>투자자 수급 예측 적중률</b>
        <table class="grid"><tr><th>대상</th><th>판정 횟수</th><th>적중률</th></tr>
        {flow_rows or "<tr><td colspan='3' class='sub'>집계 전</td></tr>"}</table>
        <span class="sub">방향(매수/매도)만 채점하며 '중립' 예측은 제외합니다.</span>
      </div>
    </div>
    <div class="sub">전진검증은 과거 6개월 시뮬레이션이고, 이 복기는 <b>실제로 발송한 예측</b>의 기록입니다.
    생존편향·모델선택 편향이 섞이지 않아 더 정직한 수치이지만, 표본이 쌓이기 전에는 변동이 큽니다.
    보정은 베팅 규모(권장 종목수)와 선별 기준(도달확률 하한)만 건드리고 패턴·공시 학습은 바꾸지 않습니다.</div>
"""


def _daytrade_block(A: dict) -> str:
    d = A.get("daytrade") or {}
    if not d or not d.get("buy"):
        return ""
    g, m = d["gate"], d["model"]
    gate_reasons = "<br>".join(f"· {r}" for r in g["reasons"])
    mt = "".join(
        f"<tr><td>{t['model']}</td><td>{t['k']}일</td>"
        f"<td>{'O' if t.get('use_evt') else 'X'}</td><td>{t['top_pnl']:+.2f}%</td>"
        f"<td>{t['base_pnl']:+.2f}%</td><td><b>{t['edge']:+.2f}%p</b></td>"
        f"<td>{t['bot_pnl']:+.2f}%</td><td>{t['top_hit']:.0f}%</td><td>{t['win_days']:.0f}%</td></tr>"
        for t in d.get("model_table", [])[:5])
    hdr = _dt_head(m["k"], d["target_pct"])
    return f"""{SORT_ASSETS}
    <h2>⚡ 단기 데이트레이딩 후보 <span class="sub">목표 +{d['target_pct']:.1f}% 당일 청산 · 기준일 {d['asof']} 종가</span></h2>

    <div class="gate {GATE_CSS.get(g['state'], 'wait')}">
      <b>매크로 게이트: {g['state']}</b> (종합점수 {g['score']:+.2f} · 권장 최대 {g['max_positions']}종목)<br>
      <span class="sub">{g['advice']}</span><br>
      <div class="reason" style="margin-top:6px">{gate_reasons}</div>
    </div>

    {_review_block(d)}

    <div class="reb">
      <b>모델</b> {m['model']} / 패턴길이 {m['k']}일 — 유니버스 {d['universe']}종목 · 학습표본 {d['samples']:,}건 ({d['sessions']}영업일)<br>
      <b>전진검증({m['days']}영업일)</b> 상위 {len(d['buy'])}종목 일평균 <b>{m['top_pnl']:+.2f}%</b> ·
      시장평균 {m['base_pnl']:+.2f}% · <b>초과 {m['edge']:+.2f}%p → {m['verdict']}</b> ·
      하위 {len(d['avoid'])}종목 {m['bot_pnl']:+.2f}%(스프레드 {m['spread']:+.2f}%p) ·
      목표도달률 {m['top_hit']:.0f}% · 플러스로 끝난 날 {m['win_days']:.0f}%<br>
      <span class="sub">진입=시가 / 청산=목표도달 시 +{d['target_pct']:.1f}%, 미도달 시 종가 ·
      왕복비용 {d['cost_pct']:.2f}% 차감 · 학습은 해당일 이전 데이터만 사용(미래참조 없음)</span>
    </div>

    <b>🟢 투자 가능 TOP {len(d['buy'])}</b>
    <span class="sub">제목줄을 누르면 그 기준으로 재정렬 (한 번 더 누르면 역순)</span>
    <table class="grid sortable">{hdr}<tbody>{_dt_rows(d['buy'])}</tbody></table>

    <b>🔴 투자 지양 BOTTOM {len(d['avoid'])}</b>
    <span class="sub">제목줄을 누르면 그 기준으로 재정렬 · <b>#</b> 열을 누르면 원래 순서로 복귀</span>
    <table class="grid sortable">{hdr}<tbody>{_dt_rows(d['avoid'])}</tbody></table>
    <div class="sub">패턴 기호: 급락(≤-3%) 하락(-3~-1%) 보합(-1~+1%) 상승(+1~+3%) 급등(≥+3%) ·
    도달확률 = 과거 동일패턴 다음 날 장중 +{d['target_pct']:.0f}% 도달 빈도(표본이 적으면 시장평균 쪽으로 축소 보정) ·
    매수후보는 <b>도달확률 ≥ 시장평균</b>, <b>20일 변동폭 ≥ {d['target_pct']:.0f}%</b>, <b>표본 ≥ 15건</b>을 모두 통과한 종목만</div>

    {_pattern_table(d)}

    {_disclosure_block(d)}

    <table class="grid" style="margin-top:8px">
      <tr><th>모델</th><th>패턴길이</th><th>공시</th><th>상위{len(d['buy'])} 일평균</th><th>시장평균</th>
          <th>초과</th><th>하위{len(d['avoid'])}</th><th>도달률</th><th>승일비율</th></tr>
      {mt}
    </table>
    <div class="sub">모델 후보 비교(초과수익 상위 5) — M1 패턴만 / M2 +종목효과 / M3 +종목×패턴 잔차 ·
    '공시' 열은 공시 효과를 순위에 섞었는지</div>
"""


def build_html(A: dict, today: str, gen_at: str | None = None) -> str:
    gen_at = gen_at or today
    tone = A["us_tone"]
    # 미국 섹터
    us_rows = ""
    imp_rows = ""
    for r in A["sector_impact"]:
        drv = ", ".join(dict.fromkeys(r["drivers"]))
        imp_rows += (f"<tr><td>{r['direction']} <b>{r['kr_sector']}</b></td>"
                     f"<td>{r['score']:+.2f}</td><td class='reason'>{drv}</td></tr>")

    market_blocks = ""
    for mk in ("KOSPI", "KOSDAQ"):
        m = A["markets"].get(mk)
        if not m:
            continue
        reb = m["rebalancing"]
        market_blocks += f"""
        <h2>{mk} <span class="sub">기준일 {m['latest_date']} · 이력 {m['rows']}일</span></h2>
        <table class="grid">
          <tr><th>투자자</th><th>직전일 실제(억)</th><th>당일 방향</th><th>규모</th><th>추정 순매수(억)</th><th>신뢰도</th><th>근거</th></tr>
          {_pred_rows(m['predictions'])}
        </table>
        <div class="reb">
          <b>리밸런싱·수급조절 압력</b><br>
          · {reb['연기금']}<br>· {reb['기관계']}
        </div>
        """

    def sector_li(s: dict) -> str:
        extra = ""
        if s.get("rise") is not None and (s.get("rise") or s.get("fall")):
            extra += f" <span class='sub'>상승 {s['rise']}/하락 {s['fall']}</span>"
        if s.get("chg_3d") is not None:
            extra += f" <span class='sub'>· 3일 {s['chg_3d']:+.2f}%</span>"
        if s.get("leaders"):
            extra += f" <span class='sub'>· {', '.join(s['leaders'][:2])}</span>"
        return f"<li><b>{s['chg_pct']:+.2f}%</b> {s['name']}{extra}</li>"

    kr_top = "".join(sector_li(s) for s in A["kr_sector_top"])
    kr_bot = "".join(sector_li(s) for s in A["kr_sector_bottom"])

    return f"""<!doctype html><html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{gen_at} · 한국증시 수급 브리핑</title>
<style>
 body{{font-family:'Malgun Gothic','Apple SD Gothic Neo',sans-serif;max-width:860px;margin:0 auto;padding:18px;color:#1a1a1a;background:#fafafa}}
 h1{{font-size:22px;margin:.2em 0}} h2{{font-size:18px;margin-top:1.4em;border-left:4px solid #2b6;padding-left:8px}}
 .sub{{font-size:12px;color:#888;font-weight:400}}
 .tone{{padding:10px 14px;border-radius:8px;background:#eef6ff;margin:10px 0;font-size:15px}}
 table{{border-collapse:collapse;width:100%;margin:8px 0;font-size:13px;background:#fff}}
 th,td{{border:1px solid #e2e2e2;padding:6px 8px;text-align:center;vertical-align:top}}
 td.reason{{text-align:left;color:#555;font-size:12px}}
 .reb{{background:#fff8e6;border:1px solid #f0e0a0;border-radius:8px;padding:10px;font-size:13px;margin:6px 0}}
 .cols{{display:flex;gap:16px;flex-wrap:wrap}} .cols>div{{flex:1;min-width:240px}}
 ul{{margin:.3em 0;padding-left:18px;font-size:13px}}
 .disc{{color:#999;font-size:11px;margin-top:20px;border-top:1px solid #ddd;padding-top:10px}}
 .gate{{border-radius:8px;padding:10px 14px;margin:8px 0;font-size:14px;border:1px solid}}
 .gate.go{{background:#e9f9ee;border-color:#8bd9a6}} .gate.go2{{background:#f2fbf4;border-color:#bfe6cc}}
 .gate.wait{{background:#fff8e6;border-color:#f0e0a0}} .gate.stop{{background:#fdecec;border-color:#f3b6b6}}
 td.up{{color:#c0392b}} td.dn{{color:#1558b0}}
 a.slink{{color:inherit;text-decoration:none;border-bottom:1px dotted #9aa3ad}}
 a.slink:hover{{color:#2a7d53;border-bottom-color:#2a7d53;background:#eef6ff}}
 ul a.slink{{border-bottom-style:dotted}}
</style></head><body>
<h1>📈 {gen_at} 한국증시 수급 브리핑</h1>
<div class="tone">
 <b>미국 전일 시황 (최근 마감 {A.get('us_asof') or '-'})</b><br>
 나스닥 <b>{tone['ixic']:+.2f}%</b> · S&amp;P/필반 반도체 <b>{tone['sox']:+.2f}%</b> ·
 VIX {tone['vix']:+.1f}% · 美10년물 {tone['tnx']:+.1f}% · 원/달러 <b>{tone['krw']:+.2f}%</b><br>
 종합 리스크 톤: <b>{tone['tone']}</b> (점수 {tone['score']})
</div>

{_indices_table(A)}

{_macro_block(A)}

{_daytrade_block(A)}

{_news_block(A)}

{market_blocks}

<h2>나스닥 → 한국 섹터 영향 (전이계수 반영)</h2>
<table class="grid"><tr><th>한국 섹터(예상)</th><th>영향점수</th><th>미국측 동인</th></tr>{imp_rows}</table>

<h2>전일 한국 업종 등락 (참고)</h2>
<div class="cols">
 <div><b>강세 상위</b><ul>{kr_top}</ul></div>
 <div><b>약세 하위</b><ul>{kr_bot}</ul></div>
</div>

{_stocks_block(A)}

<div class="disc">
 ⚠️ 본 리포트는 KRX 대체(네이버 금융)·yfinance 공개데이터 기반의 <b>확률적 휴리스틱 추정</b>입니다.
 외국인·기관·개인의 실제 당일 매매를 보장하지 않으며, 투자 판단의 책임은 이용자 본인에게 있습니다.<br>
 ⚠️ 단기 데이트레이딩 후보는 과거 6개월 등락패턴의 <b>통계적 경향</b>일 뿐 수익을 보장하지 않습니다.
 검증 수치는 시가 체결·지정가 도달을 가정한 이론값으로, 실제로는 슬리피지·미체결·거래정지·
 유니버스 생존편향(현재 시점 상위 종목으로 과거를 평가)이 성과를 낮출 수 있습니다. 투자 권유가 아닙니다.
 생성: {gen_at} (자동)
</div>
</body></html>"""


def save_html(A: dict, today: str, gen_at: str | None = None) -> str:
    html = build_html(A, today, gen_at)
    path = REPORTS_DIR / f"report_{today}.html"
    path.write_text(html, encoding="utf-8")
    return str(path)
