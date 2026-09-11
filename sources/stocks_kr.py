"""KOSPI 개별 종목 등락 — 시가총액 상위 유니버스를 등락률로 정렬해 상위/중위 제공.

수집 경로: 네이버 모바일 증권 JSON API(sources.universe.fetch_market_list).
과거에 쓰던 finance.naver.com/sise/sise_market_sum.naver 는 SPA 개편으로 HTML 표가 사라졌다.
삼성전자(005930)·SK하이닉스(000660)는 항상 포함.
"""
from __future__ import annotations
import datetime as dt
from sources.universe import fetch_market_list

WATCH = {"005930": "삼성전자", "000660": "SK하이닉스"}


def fetch_kospi_universe(top_n: int = 100) -> list[dict]:
    """KOSPI 시총 상위 유니버스 (기본 100종목).

    반환 키는 기존 리포트 계약을 유지한다: code·name·chg·price(원)·mcap(억).
    """
    # ETF·우선주 등이 걸러지는 만큼 여유 있게 받아서 top_n으로 맞춘다
    rows = fetch_market_list("KOSPI", top_n + 40)
    return [{"code": x["code"], "name": x["name"], "chg": x["chg"],
             "price": int(x["close"]), "mcap": int(x["mcap"])}
            for x in rows][:top_n]


def attach_prev_trend(stocks: list[dict]) -> None:
    """표시 종목들에 전전날 등락률(chg_prev)을 부착 — pykrx OHLCV 사용.
    직전일 등락(chg)은 시총 API 값을 그대로 쓰고, 하루 전(전전날) 등락만 계산.
    표시되는 25종목 내외만 조회하므로 네이버 연속호출 제한에 걸리지 않는다.
    """
    from pykrx import stock as _stock
    today = dt.date.today()
    frm = (today - dt.timedelta(days=12)).strftime("%Y%m%d")
    to = today.strftime("%Y%m%d")
    cache: dict[str, float | None] = {}
    for s in stocks:
        code = s["code"]
        if code not in cache:
            cache[code] = None
            try:
                df = _stock.get_market_ohlcv_by_date(frm, to, code)
                closes = (df["종가"] if "종가" in df.columns else df.iloc[:, 3]).tolist()
                if len(closes) >= 3 and closes[-3]:
                    cache[code] = round((closes[-2] / closes[-3] - 1) * 100, 2)
            except Exception:
                cache[code] = None
        s["chg_prev"] = cache[code]


def kospi_movers(top_n: int = 100) -> dict:
    """등락률 정렬 → 상위 10 / 중위 10 + 관심종목(삼성전자·SK하이닉스)."""
    uni = fetch_kospi_universe(top_n)
    if not uni:
        return {"universe": 0, "top": [], "mid": [], "watch": []}
    ranked = sorted(uni, key=lambda x: x["chg"], reverse=True)
    n = len(ranked)
    top = ranked[:10]
    mid_start = max(0, n // 2 - 5)
    mid = ranked[mid_start:mid_start + 10]
    watch = []
    for code in WATCH:
        hit = next((x for x in ranked if x["code"] == code), None)
        if hit:
            watch.append({**hit, "rank": ranked.index(hit) + 1})
    # 표시되는 종목에만 전전날 추이 부착(개별 dict 객체 기준)
    try:
        attach_prev_trend(top + mid + watch)
    except Exception:
        pass
    return {"universe": n, "top": top, "mid": mid, "watch": watch,
            "mid_rank": (mid_start + 1, mid_start + len(mid))}


if __name__ == "__main__":
    m = kospi_movers()
    print(f"universe={m['universe']}  중위구간 순위 {m['mid_rank']}")
    print("--- 관심종목 ---")
    for x in m["watch"]:
        print(f"  {x['rank']:>3}위 {x['name']} {x['chg']:+.2f}% (시총 {x['mcap']/10000:,.0f}조)")
    print("--- 상승 상위 10 ---")
    for x in m["top"]:
        print(f"  {x['name']} {x['chg']:+.2f}% (시총 {x['mcap']/10000:,.0f}조)")
    print("--- 중위 10 ---")
    for x in m["mid"]:
        print(f"  {x['name']} {x['chg']:+.2f}% (시총 {x['mcap']/10000:,.0f}조)")
