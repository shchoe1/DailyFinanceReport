"""코스피·코스닥 단기 트레이딩 유니버스 — 네이버 모바일 증권 JSON API.

PC 시총 페이지(sise_market_sum.naver)는 네이버 개편으로 HTML 테이블이 사라져
모바일 API(m.stock.naver.com/api/stocks/marketValue)를 사용한다.
단위: marketValue=억원, accumulatedTradingValue=백만원.
"""
from __future__ import annotations
from config import naver_api_session, DT_MIN_TVALUE, DT_MIN_PRICE

API = "https://m.stock.naver.com/api/stocks/marketValue/{market}?page={page}&pageSize=100"
PAGE_SIZE = 100


def _num(s, default: float = 0.0) -> float:
    """'1,234' / 'N/A' / None → float."""
    if s is None:
        return default
    t = str(s).replace(",", "").strip()
    if not t or t in {"N/A", "-"}:
        return default
    try:
        return float(t)
    except ValueError:
        return default


def _tradable(x: dict) -> bool:
    """보통주·정상거래 종목만 — ETF/ETN/스팩/우선주/거래정지 제외."""
    if x.get("stockEndType") != "stock":
        return False
    if x.get("tradableStatusCode") not in (None, "ok"):
        return False
    tst = (x.get("tradeStopType") or {}).get("name")
    if tst and tst != "TRADING":
        return False
    code = str(x.get("itemCode", ""))
    if len(code) != 6 or not code.isdigit():
        return False
    if not code.endswith("0"):      # 국내 보통주는 끝자리 0, 우선주는 5/7/9
        return False
    name = x.get("stockName") or ""
    if "스팩" in name:              # 스팩은 합병 이슈로 등락패턴이 무의미
        return False
    return True


def fetch_market_list(market: str, top_n: int) -> list[dict]:
    """시가총액 상위 top_n 종목 (market: 'KOSPI' | 'KOSDAQ')."""
    s = naver_api_session()
    out: list[dict] = []
    pages = (top_n + PAGE_SIZE - 1) // PAGE_SIZE
    for p in range(1, pages + 1):
        r = s.get(API.format(market=market, page=p), timeout=15)
        r.raise_for_status()
        stocks = r.json().get("stocks") or []
        if not stocks:
            break
        for x in stocks:
            if not _tradable(x):
                continue
            out.append({
                "code": x["itemCode"],
                "name": x["stockName"],
                "market": market,
                "close": _num(x.get("closePrice")),
                "chg": _num(x.get("fluctuationsRatio")),
                "mcap": _num(x.get("marketValue")),                      # 억원
                "tvalue": _num(x.get("accumulatedTradingValue")) / 100,   # 백만원 → 억원
            })
        if len(stocks) < PAGE_SIZE:
            break
    return out[:top_n]


def build_universe(top_kospi: int, top_kosdaq: int,
                   min_tvalue: float = DT_MIN_TVALUE,
                   min_price: int = DT_MIN_PRICE) -> list[dict]:
    """시총 상위 + 거래대금·주가 필터를 통과한 데이트레이딩 후보 유니버스.

    거래대금 필터는 2% 구간에서 진입·청산이 실제로 가능한 유동성을 확보하기 위한 것.
    장중 실행 시 당일 거래대금이 덜 쌓여 과도히 걸러지는 것을 막으려, 거래대금 조건은
    유니버스의 과반이 탈락하면 완화한다.
    """
    rows: list[dict] = []
    for mk, n in (("KOSPI", top_kospi), ("KOSDAQ", top_kosdaq)):
        try:
            rows.extend(fetch_market_list(mk, n))
        except Exception as e:
            print(f"[경고] {mk} 유니버스 수집 실패: {e}", flush=True)

    priced = [x for x in rows if x["close"] >= min_price]
    liquid = [x for x in priced if x["tvalue"] >= min_tvalue]
    if len(liquid) < len(priced) * 0.5:     # 장중·반장 등으로 거래대금이 덜 쌓인 경우
        liquid = priced
    # 코드 중복 제거
    seen, uniq = set(), []
    for x in liquid:
        if x["code"] in seen:
            continue
        seen.add(x["code"])
        uniq.append(x)
    return uniq


if __name__ == "__main__":
    u = build_universe(300, 300)
    print(f"유니버스 {len(u)}종목 "
          f"(KOSPI {sum(1 for x in u if x['market']=='KOSPI')} / "
          f"KOSDAQ {sum(1 for x in u if x['market']=='KOSDAQ')})")
    for x in u[:5]:
        print(f"  {x['code']} {x['name']:<10} {x['close']:>9,.0f}원 "
              f"시총 {x['mcap']/10000:>6.1f}조 거래대금 {x['tvalue']:>7,.0f}억")
