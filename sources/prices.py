"""일봉 OHLCV 수집 — yfinance 일괄 다운로드(주) + pykrx 종목별(보조).

네이버 차트(pykrx 백엔드)는 100여 요청을 연속 호출하면 차단되어 500종목 수집이 멈춘다.
그래서 이미 의존성인 yfinance 로 청크 일괄 다운로드(`005930.KS` / `196170.KQ`)를 주 경로로
쓰고, 빠진 종목만 pykrx 로 소수 보충한다(두 소스의 OHLCV 값은 동일함을 확인).

수정주가(auto_adjust) 기준이므로 증자·분할 때 과거값이 바뀐다. 따라서 매번 전체 구간을
다시 받고, CSV 캐시(data/ohlcv)는 수집 실패 시 폴백으로만 쓴다.
"""
from __future__ import annotations
import warnings
import datetime as dt
import pandas as pd
from config import OHLCV_DIR

COLS = ["open", "high", "low", "close", "volume"]
KR_COLS = {"시가": "open", "고가": "high", "저가": "low", "종가": "close", "거래량": "volume"}
CHUNK = 80          # yfinance 한 번에 받을 종목수
MAX_PYKRX = 60      # pykrx 보충 상한 (네이버 차단 회피)


def _suffix(market: str) -> str:
    return ".KQ" if market == "KOSDAQ" else ".KS"


def _clean(df: pd.DataFrame) -> pd.DataFrame | None:
    df = df[[c for c in COLS if c in df.columns]].dropna()
    if df.empty:
        return None
    df.index = pd.to_datetime(df.index).tz_localize(None).normalize()
    df.index.name = "date"
    df = df[(df["close"] > 0) & (df["open"] > 0) & (df["high"] > 0) & (df["low"] > 0)]
    return df[~df.index.duplicated(keep="last")].sort_index()


# ---------- 주 경로: yfinance 일괄 ----------
def fetch_chunk(symbols: list[str], months: int, retries: int = 2) -> dict[str, pd.DataFrame]:
    """yfinance 일괄 다운로드. 클라우드 IP는 Yahoo 쪽 제한이 잦아 재시도를 둔다."""
    import time
    import yfinance as yf
    period = f"{max(1, months)}mo"
    raw = None
    for attempt in range(retries + 1):
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                raw = yf.download(symbols, period=period, interval="1d", group_by="ticker",
                                  auto_adjust=True, progress=False, threads=True)
            if raw is not None and not raw.empty:
                break
        except Exception:
            raw = None
        if attempt < retries:
            time.sleep(2 * (attempt + 1))
    if raw is None or raw.empty:
        return {}
    out = {}
    tickers = {c[0] for c in raw.columns} if isinstance(raw.columns, pd.MultiIndex) else set(symbols)
    for sym in tickers:
        try:
            d = raw[sym] if isinstance(raw.columns, pd.MultiIndex) else raw
            d = d.rename(columns=str.lower)
            c = _clean(d)
            if c is not None:
                out[sym] = c
        except Exception:
            continue
    return out


# ---------- 보조 경로: pykrx 종목별 ----------
def fetch_one(code: str, frm: str, to: str) -> pd.DataFrame | None:
    from pykrx import stock as _stock
    try:
        df = _stock.get_market_ohlcv_by_date(frm, to, code, adjusted=True)
        if df is None or df.empty:
            return None
        return _clean(df.rename(columns=KR_COLS))
    except Exception:
        return None


# ---------- 캐시 ----------
def _cache_path(code: str):
    OHLCV_DIR.mkdir(parents=True, exist_ok=True)
    return OHLCV_DIR / f"{code}.csv"


def _read_cache(code: str) -> pd.DataFrame | None:
    p = _cache_path(code)
    if not p.exists():
        return None
    try:
        df = pd.read_csv(p, index_col="date", parse_dates=True)
        return df if not df.empty else None
    except Exception:
        return None


def load_prices(universe: list[dict], months: int = 6,
                log=None) -> dict[str, pd.DataFrame]:
    """유니버스(code·market 포함) 전체의 최근 months개월 일봉.

    yfinance 일괄 → 누락분 pykrx 보충 → 그래도 없으면 캐시 폴백.
    """
    codes = {x["code"]: x.get("market", "KOSPI") for x in universe}
    sym2code = {x["code"] + _suffix(x.get("market", "KOSPI")): x["code"] for x in universe}
    symbols = list(sym2code)

    out: dict[str, pd.DataFrame] = {}
    for i in range(0, len(symbols), CHUNK):
        part = symbols[i:i + CHUNK]
        try:
            got = fetch_chunk(part, months)
        except Exception as e:
            if log:
                log(f"  [경고] 일봉 청크 {i // CHUNK + 1} 실패: {e}")
            got = {}
        for sym, df in got.items():
            code = sym2code.get(sym)
            if code and len(df) > 20:
                out[code] = df

    missing = [c for c in codes if c not in out]
    if missing:
        frm = (dt.date.today() - dt.timedelta(days=int(months * 31) + 10)).strftime("%Y%m%d")
        to = dt.date.today().strftime("%Y%m%d")
        for code in missing[:MAX_PYKRX]:
            df = fetch_one(code, frm, to)
            if df is not None and len(df) > 20:
                out[code] = df

    for code in codes:
        if code not in out:
            c = _read_cache(code)
            if c is not None and len(c) > 20:
                out[code] = c

    for code, df in out.items():
        try:
            df.to_csv(_cache_path(code), encoding="utf-8")
        except Exception:
            pass
    return out


if __name__ == "__main__":
    import time
    from sources.universe import build_universe
    uni = build_universe(300, 300)
    t = time.time()
    px = load_prices(uni, months=6, log=print)
    print(f"{len(px)}/{len(uni)}종목 수집 {time.time() - t:.1f}초")
    k = "005930" if "005930" in px else next(iter(px))
    print(f"--- {k} ({len(px[k])}일) ---")
    print(px[k].tail(3).to_string())
