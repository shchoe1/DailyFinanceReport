"""전자공시(DART) 수집 + 공시 유형 분류.

수집 경로: dart.fss.or.kr/dsac001/mainAll.do?selectDate=YYYYMMDD&currentPage=N
  · 인증키 없이 날짜별 전체공시를 100건/페이지로 제공 → 과거 이력도 받을 수 있다.
  · 하루 400건 안팎, 그 중 54%가 장 마감(15:30) 이후 접수된다.
  · OpenDART API는 키가 필요해 쓰지 않는다(키 발급 없이 동작하는 것이 목표).

분류 원칙 — **호재/악재 점수를 사람이 손으로 매기지 않는다.**
  제목에서 공시 '유형(카테고리)'만 규칙으로 뽑고, 각 유형이 다음 거래일 손익에
  실제로 어떤 영향을 줬는지는 daytrade.py가 6개월 데이터로 학습한다.
  유상증자가 악재인지 호재인지도 데이터가 정하게 한다.
  예외는 HARD_BAD — 상장폐지·감사의견거절·횡령 등 매매 자체가 위험한 유형으로,
  이건 학습 대상이 아니라 매수 후보에서 제외하는 규칙이다.
"""
from __future__ import annotations
import re
import time
import datetime as dt
import pandas as pd
import requests
from config import DATA_DIR, UA

LIST_URL = "https://dart.fss.or.kr/dsac001/mainAll.do"
CACHE = DATA_DIR / "disclosures.csv"
MAX_PAGES = 12
SLEEP = 0.15          # DART 예우 — 초기 6개월 수집 시 과도한 연속호출 방지
ROW_RE = re.compile(r"<tr[^>]*>(.*?)</tr>", re.S)
CELL_RE = re.compile(r"<td[^>]*>(.*?)</td>", re.S)
TIME_RE = re.compile(r"\d{2}:\d{2}")

# --- 매매 자체가 위험한 유형 (제외 규칙) ---
# 정상 공시를 위험으로 잘못 잡으면 좋은 후보를 배제하게 되므로 문구를 좁게 본다.
#   · "감사보고서제출"은 정상, 위험한 건 "의견거절·한정·부적정"
#   · "주권매매거래정지(액면병합)"·"정지해제"는 정상, 위험한 건 실질심사·개선기간
#   · 회생절차 "개시/폐지"는 위험, "종결"은 졸업이므로 제외하지 않음
HARD_RULES: list[tuple[str, str]] = [
    (r"상장폐지(?!.*(해소|미해당|이의|기각))", "상장폐지"),
    (r"정리매매", "상장폐지"),
    (r"의견거절|한정의견|부적정의견|감사의견\s*(거절|한정|부적정)|감사범위제한", "감사의견거절"),
    (r"횡령|배임", "횡령·배임"),
    (r"회생절차\s*(개시|폐지)|파산\s*(신청|선고)|부도\s*발생", "회생·부도"),
    (r"불성실공시법인\s*지정(?!\s*(예고\s*)?(해제|취소))", "불성실공시"),
    (r"관리종목\s*지정(?!\s*해제)", "관리종목지정"),
    (r"상장적격성\s*실질심사|개선기간\s*(부여|연장)", "실질심사"),
    (r"자본전액잠식|자본금\s*전액", "자본잠식"),
]
HARD_C = [(re.compile(p), c) for p, c in HARD_RULES]
# 자회사·타법인 건을 모회사가 공시한 경우는 그 종목 자체의 위험이 아니다
OTHER_ENTITY_RE = re.compile(r"자회사|종속회사|타법인|계열회사|관계회사|피투자")

# (정규식, 카테고리) — 위에서부터 먼저 맞는 것 하나를 쓴다. 순서가 중요하다.
CATS: list[tuple[str, str]] = [
    (r"풍문|보도에\s*대한\s*해명|해명공시", "풍문·보도해명"),
    (r"주식분할|액면분할", "주식분할"),
    (r"액면병합|주식병합", "주식병합"),
    (r"무상증자", "무상증자"),
    (r"유상증자", "유상증자"),
    (r"전환사채|신주인수권부사채|교환사채", "주식연계사채"),
    (r"자기주식.*소각|이익소각|주식소각", "주식소각"),
    (r"자기주식취득|자기주식\s*신탁", "자기주식취득"),
    (r"자기주식처분", "자기주식처분"),
    (r"감자", "감자"),
    (r"단일판매|공급계약", "공급계약"),
    (r"매출액또는손익구조", "손익구조변동"),
    (r"잠정실적|결산실적|영업실적", "실적공시"),
    (r"배당", "배당결정"),
    (r"기업가치제고", "기업가치제고"),
    (r"타법인주식.*취득", "타법인취득"),
    (r"타법인주식.*처분", "타법인처분"),
    (r"최대주주.*변경|경영권", "최대주주변경"),
    (r"합병|회사분할|영업양수|영업양도", "합병·양수도"),
    (r"소송|가처분|분쟁", "소송"),
    (r"중대재해|화재|사고", "사고·재해"),
    (r"특허", "특허"),
    (r"임상|품목허가|식품의약품|FDA", "임상·허가"),
    (r"기업설명회|IR\s*개최", "IR개최"),
    (r"전환가액의?\s*조정", "전환가액조정"),
    (r"채무보증", "채무보증"),
    (r"특수관계인", "특수관계인거래"),
    (r"주식매수선택권|스톡옵션", "스톡옵션부여"),
    (r"신탁계약", "자기주식신탁"),
    (r"매매거래정지|거래정지", "거래정지(절차)"),
    (r"증권신고서|증권발행실적|투자설명서|일괄신고|소액공모|증권발행결과", "증권발행"),
    (r"감사보고서", "감사보고서"),
    (r"주주총회|주주명부|의결권|주식등의\s*대량보유|최대주주등소유주식", "주주·지분"),
    (r"투자판단관련", "투자판단사항"),
    (r"임원|이사의\s*선임|대표이사", "임원변경"),
    (r"현황보고|사업보고서|분기보고서|반기보고서|기업집단현황", "정기보고서"),
    (r"자산유동화|자산양도", "자산유동화"),
    (r"시장안내|시장조치", "시장안내"),
]
CATS_C = [(re.compile(p), c) for p, c in CATS]

CORRECTION_RE = re.compile(r"^\[(기재정정|첨부정정|첨부추가|정정|발행조건확정|연장결정)\]")


def classify(title: str) -> tuple[str, bool]:
    """공시 제목 → (카테고리, 위험여부).

    위험여부(hard)는 상장폐지·감사의견거절·횡령 등 매매 자체를 피해야 하는 경우만 True.
    자회사·타법인 건을 모회사가 공시한 경우는 그 종목의 위험이 아니므로 False로 둔다.
    """
    t = CORRECTION_RE.sub("", title or "").strip()
    for rx, cat in HARD_C:
        if rx.search(t):
            return cat, not bool(OTHER_ENTITY_RE.search(t))
    for rx, cat in CATS_C:
        if rx.search(t):
            return cat, False
    return "기타", False


def categorize(title: str) -> str:
    return classify(title)[0]


def _strip(html_: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", html_)).strip()


def _norm_date(s: str) -> str | None:
    m = re.match(r"(\d{4})[.\-](\d{2})[.\-](\d{2})", (s or "").strip())
    return "-".join(m.groups()) if m else None


def fetch_day(day: dt.date, session: requests.Session | None = None) -> list[dict]:
    """하루치 전체공시. 100건 미만이 오는 페이지에서 멈춘다."""
    s = session or requests.Session()
    out: list[dict] = []
    for page in range(1, MAX_PAGES + 1):
        try:
            r = s.get(LIST_URL, params={"selectDate": day.strftime("%Y%m%d"),
                                        "currentPage": page},
                      headers={"User-Agent": UA, "Referer": "https://dart.fss.or.kr/"},
                      timeout=20)
            r.raise_for_status()
        except Exception:
            break
        rows = 0
        for tr in ROW_RE.findall(r.text):
            cells = [_strip(c) for c in CELL_RE.findall(tr)]
            if len(cells) < 5 or not TIME_RE.match(cells[0]):
                continue
            rows += 1
            d = _norm_date(cells[4])
            if not d:
                continue
            cat, hard = classify(cells[2])
            out.append({"date": d, "time": cells[0],
                        "market": (cells[1].split() or [""])[0],
                        "name": cells[3], "title": cells[2],
                        "category": cat, "hard": hard})
        if rows < 100:
            break
        time.sleep(SLEEP)
    return out


def load_history(days: int = 200, log=None) -> pd.DataFrame:
    """최근 days일(달력일) 공시 이력. data/disclosures.csv 에 누적하고 빠진 날짜만 받는다."""
    today = dt.date.today()
    want = {today - dt.timedelta(days=i) for i in range(days + 1)}
    want = {d for d in want if d.weekday() < 5}          # 주말 제외(공시 없음)

    old = pd.DataFrame()
    if CACHE.exists():
        try:
            old = pd.read_csv(CACHE, dtype=str)
        except Exception:
            old = pd.DataFrame()

    have = set()
    if not old.empty and "date" in old.columns:
        have = {dt.date.fromisoformat(x) for x in old["date"].dropna().unique()
                if re.fullmatch(r"\d{4}-\d{2}-\d{2}", x)}
    # 오늘과 어제는 장중·장후 공시가 계속 올라오므로 항상 다시 받는다
    refetch = {today, today - dt.timedelta(days=1)}
    todo = sorted((want - have) | (want & refetch), reverse=True)

    if todo and log:
        log(f"  공시 수집: {len(todo)}일 (캐시 {len(have)}일 보유)")
    s = requests.Session()
    fresh: list[dict] = []
    for i, d in enumerate(todo, 1):
        fresh.extend(fetch_day(d, s))
        if log and (i % 20 == 0 or i == len(todo)):
            log(f"    {i}/{len(todo)}일 · 누적 {len(fresh):,}건")
        time.sleep(SLEEP)

    df = pd.concat([old, pd.DataFrame(fresh)], ignore_index=True) if fresh else old
    if df.empty:
        return pd.DataFrame(columns=["date", "time", "market", "name", "title",
                                     "category", "hard"])
    df = (df.dropna(subset=["date", "name", "title"])
            .drop_duplicates(subset=["date", "time", "name", "title"], keep="last")
            .sort_values(["date", "time"]).reset_index(drop=True))
    # 분류 규칙이 바뀌면 캐시된 과거 공시도 새 규칙으로 다시 붙인다
    cls = [classify(t) for t in df["title"]]
    df["category"] = [c for c, _ in cls]
    df["hard"] = [h for _, h in cls]
    try:
        df.to_csv(CACHE, index=False, encoding="utf-8-sig")
    except Exception:
        pass
    return df


def attach_codes(df: pd.DataFrame, universe: list[dict]) -> pd.DataFrame:
    """회사명 → 종목코드 매칭(정확 일치). 유니버스 밖 공시는 버린다.

    DART 목록에는 종목코드가 없어 이름으로 붙인다. 유니버스 이름은 네이버 증권
    표기와 같아 대부분 그대로 맞는다(하루 400건 중 100건 내외가 유니버스 종목).
    """
    name2 = {x["name"]: (x["code"], x["market"]) for x in universe}
    if df.empty:
        return df.assign(code=pd.Series(dtype=str))
    out = df.copy()
    out["code"] = out["name"].map(lambda n: (name2.get(n) or (None,))[0])
    # 시장구분 교차검증 — 동명의 비상장사(기)·코넥스(넥) 공시가 섞이는 것을 막는다
    mkt = {"유": "KOSPI", "코": "KOSDAQ"}
    out["_uni_mkt"] = out["name"].map(lambda n: (name2.get(n) or (None, None))[1])
    out["_dart_mkt"] = out["market"].map(mkt)
    out = out[out["_dart_mkt"].notna() & (out["_dart_mkt"] == out["_uni_mkt"])]
    return out.drop(columns=["_uni_mkt", "_dart_mkt"]).dropna(subset=["code"]).reset_index(drop=True)


def session_events(df: pd.DataFrame, sessions: list) -> pd.DataFrame:
    """공시를 '영향을 줄 거래일'에 배정한다.

    배정 규칙: 접수일 d의 공시 → d 다음 거래일. 장중 공시는 그날 종가에 이미 반영되어
    패턴이 흡수하므로, 새 정보로 취급하는 시점은 다음 거래일 시가 매수 시점이다.
    브리핑이 06:07에 도는 만큼 당일 오전 공시(07:00~)는 실시간으로 볼 수 없어
    의도적으로 '전일까지의 공시'만 쓴다(백테스트와 실제 가용 정보를 일치시킴).
    """
    if df.empty or not len(sessions):
        return pd.DataFrame(columns=["code", "date", "category"])
    ses = pd.to_datetime(pd.Series(sorted(sessions))).reset_index(drop=True)
    fdate = pd.to_datetime(df["date"])
    idx = ses.searchsorted(fdate, side="right")          # d 이후 첫 거래일
    ok = idx < len(ses)
    out = pd.DataFrame({
        "code": df["code"].to_numpy()[ok.to_numpy() if hasattr(ok, "to_numpy") else ok],
        "date": ses.to_numpy()[idx[ok]],
        "category": df["category"].to_numpy()[ok.to_numpy() if hasattr(ok, "to_numpy") else ok],
        "title": df["title"].to_numpy()[ok.to_numpy() if hasattr(ok, "to_numpy") else ok],
        "hard": df["hard"].to_numpy()[ok.to_numpy() if hasattr(ok, "to_numpy") else ok],
    })
    return out.drop_duplicates(subset=["code", "date", "category", "title"]).reset_index(drop=True)


if __name__ == "__main__":
    from sources.universe import build_universe
    df = load_history(days=20, log=print)
    print(f"\n공시 {len(df):,}건 · {df['date'].nunique()}일")
    print("\n--- 카테고리 분포 상위 15 ---")
    print(df["category"].value_counts().head(15).to_string())
    uni = build_universe(300, 300)
    m = attach_codes(df, uni)
    print(f"\n유니버스 매칭: {len(m):,}건 / {m['code'].nunique()}종목")
    bad = m[m["hard"].astype(bool)]
    print(f"위험 유형(매수 제외) 공시: {len(bad)}건")
    for _, r in bad.head(5).iterrows():
        print(f"  {r['date']} {r['name']} [{r['category']}] {r['title'][:50]}")
