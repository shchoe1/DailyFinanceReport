"""증시 자금 동향 — 고객예탁금(투자자예탁금) + 신용잔고.

고객예탁금은 개인의 '매수 대기 자금'으로, 증가 시 개인 매수 여력 확대 신호.
공표가 T+2 지연되므로 '직전 발표치'를 직전일 기준으로 사용한다. 단위: 억원.

수집 경로: 신 네이버 증권 JSON API(stock.naver.com/api/domestic/market/trendDeposit).
과거에 쓰던 finance.naver.com/sise/sise_deposit.naver 는 SPA로 개편되어 HTML 표가 사라졌다.
"""
from __future__ import annotations
import pandas as pd
from config import stock_api_get, DATA_DIR

PAGE_SIZE = 40          # 최근 약 2개월분


def _to_int(v) -> int:
    """'1,028,462' / '58598' / None → int."""
    if v is None:
        return 0
    t = str(v).replace(",", "").strip()
    if not t or t in {"-", "+"}:
        return 0
    try:
        return int(float(t))
    except ValueError:
        return 0


def _date(bizdate: str) -> str | None:
    """'20260909' → '2026-09-09'."""
    t = str(bizdate or "").strip()
    return f"{t[:4]}-{t[4:6]}-{t[6:8]}" if len(t) == 8 and t.isdigit() else None


def fetch_deposit() -> pd.DataFrame:
    """columns: date, 고객예탁금(억), 신용잔고(억). 날짜 오름차순."""
    rows = []
    for x in stock_api_get("/domestic/market/trendDeposit",
                           {"startIdx": 0, "pageSize": PAGE_SIZE}) or []:
        d = _date(x.get("bizdate"))
        dep = _to_int(x.get("customerDeposit"))
        if not d or dep <= 0:
            continue
        rows.append({"date": d, "고객예탁금": dep,
                     "신용잔고": _to_int(x.get("creditLoan"))})
    if not rows:
        return pd.DataFrame(columns=["date", "고객예탁금", "신용잔고"])
    return (pd.DataFrame(rows).drop_duplicates(subset="date")
            .sort_values("date").reset_index(drop=True))


def load_and_update_deposit() -> pd.DataFrame:
    fresh = fetch_deposit()
    path = DATA_DIR / "deposit.csv"
    if path.exists() and not fresh.empty:
        try:
            old = pd.read_csv(path)
            fresh = (pd.concat([old, fresh]).drop_duplicates(subset="date", keep="last")
                     .sort_values("date").reset_index(drop=True))
        except Exception:
            pass
    if not fresh.empty:
        fresh.to_csv(path, index=False, encoding="utf-8-sig")
    return fresh


def deposit_summary(df: pd.DataFrame) -> dict:
    """직전일(최신) 고객예탁금 + 전일대비 + 5일 변화."""
    if df is None or df.empty:
        return {}
    last = df.iloc[-1]
    prev = df.iloc[-2] if len(df) >= 2 else last
    d5 = df.iloc[-6] if len(df) >= 6 else df.iloc[0]
    val = int(last["고객예탁금"])
    chg1 = val - int(prev["고객예탁금"])
    chg5 = val - int(d5["고객예탁금"])
    return {
        "date": last["date"],
        "고객예탁금": val,                 # 억원
        "전일대비": chg1,
        "5일대비": chg5,
        "신용잔고": int(last["신용잔고"]),
        "trend": "증가" if chg1 > 0 else ("감소" if chg1 < 0 else "보합"),
    }


if __name__ == "__main__":
    df = load_and_update_deposit()
    print(f"{len(df)} rows")
    print(df.tail(6).to_string(index=False))
    print("summary:", deposit_summary(df))
