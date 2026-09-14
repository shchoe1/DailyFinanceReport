"""공용 설정: 경로, HTTP 세션, 상수."""
from __future__ import annotations
import os
from pathlib import Path
import requests
from dotenv import load_dotenv

BASE = Path(__file__).resolve().parent
DATA_DIR = BASE / "data"
REPORTS_DIR = BASE / "reports"
DATA_DIR.mkdir(exist_ok=True)
REPORTS_DIR.mkdir(exist_ok=True)

load_dotenv(BASE / ".env")

# --- 카카오 ---
KAKAO_REST_API_KEY = os.getenv("KAKAO_REST_API_KEY", "")
KAKAO_REDIRECT_URI = os.getenv("KAKAO_REDIRECT_URI", "https://localhost:8080")
# 앱에 '클라이언트 시크릿'이 켜져 있으면 필수. 꺼져 있으면 비워두면 됨.
KAKAO_CLIENT_SECRET = os.getenv("KAKAO_CLIENT_SECRET", "")
KAKAO_TOKEN_FILE = BASE / "kakao_token.json"

# --- 발송 옵션 ---
# 카카오는 해외 IP(클라우드) 발송이 막히므로 로컬(한국)에서만, 텔레그램은 클라우드에서.
SEND_KAKAO = os.getenv("SEND_KAKAO", "1") == "1"
SEND_TELEGRAM = os.getenv("SEND_TELEGRAM", "0") == "1"
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")

# --- 리포트 웹 게시(GitHub Pages) — 카톡 '자세히 보기' 링크용 ---
GITHUB_USER = os.getenv("GITHUB_USER", "")     # GitHub 사용자명
GITHUB_REPO = os.getenv("GITHUB_REPO", "")     # 공개 저장소 이름 (예: market-report)
GITHUB_TOKEN = os.getenv("GITHUB_TOKEN", "")   # Personal Access Token (contents 쓰기 권한)
GITHUB_BRANCH = os.getenv("GITHUB_BRANCH", "main")
# GitHub Actions 등 클라우드에서 Pages가 호스팅할 때의 공개 URL 베이스
# 예: https://<user>.github.io/<repo>  (설정 시 git push 대신 이 URL만 사용)
REPORT_BASE_URL = os.getenv("REPORT_BASE_URL", "").rstrip("/")
SITE_DIR = BASE / "site"

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36")


def naver_session() -> requests.Session:
    s = requests.Session()
    s.headers.update({"User-Agent": UA, "Referer": "https://finance.naver.com/sise/"})
    return s


# 미국 섹터 ETF -> (한글 섹터명, 연관 한국 업종/키워드)
US_SECTORS = {
    "XLK":  ("미국 기술",        ["IT", "반도체", "소프트웨어"]),
    "SOXX": ("미국 반도체",      ["반도체", "반도체소재/장비"]),
    "XLC":  ("미국 커뮤니케이션", ["인터넷", "게임", "미디어"]),
    "XLY":  ("미국 임의소비재",  ["자동차", "유통", "화장품"]),
    "XLI":  ("미국 산업재",      ["조선", "기계", "방산"]),
    "XLE":  ("미국 에너지",      ["정유", "화학"]),
    "XLF":  ("미국 금융",        ["은행", "증권", "보험"]),
    "XLV":  ("미국 헬스케어",    ["제약", "바이오"]),
    "XLB":  ("미국 소재",        ["철강", "화학", "2차전지소재"]),
    "XLP":  ("미국 필수소비재",  ["음식료", "필수소비재"]),
    "XLU":  ("미국 유틸리티",    ["전력", "유틸리티"]),
}

# 미국 섹터 -> 한국 대표 업종 영향 매핑 (섹터 임팩트 계산용)
US_TO_KR = {
    "SOXX": ["반도체", "IT부품"],
    "XLK":  ["IT", "소프트웨어"],
    "XLC":  ["인터넷/게임", "미디어"],
    "XLY":  ["자동차", "2차전지"],
    "XLE":  ["정유/화학"],
    "XLF":  ["은행/증권"],
    "XLV":  ["제약/바이오"],
    "XLB":  ["철강/소재"],
}


# --- 단기 데이트레이딩 스크리너 ---
RUN_DAYTRADE = os.getenv("RUN_DAYTRADE", "1") == "1"
DT_TARGET_PCT = float(os.getenv("DT_TARGET_PCT", "2.0"))      # 목표 수익률(%) — 장중 도달 시 매도
DT_COST_PCT = float(os.getenv("DT_COST_PCT", "0.20"))         # 왕복 비용(거래세+수수료+슬리피지, %)
DT_MONTHS = int(os.getenv("DT_MONTHS", "6"))                  # 학습 기간(개월)
DT_TOP_KOSPI = int(os.getenv("DT_TOP_KOSPI", "300"))          # 코스피 시총상위 유니버스
DT_TOP_KOSDAQ = int(os.getenv("DT_TOP_KOSDAQ", "300"))        # 코스닥 시총상위 유니버스
DT_MIN_TVALUE = float(os.getenv("DT_MIN_TVALUE", "50"))       # 최소 거래대금(억) — 진입·청산 유동성
DT_MIN_PRICE = int(os.getenv("DT_MIN_PRICE", "2000"))         # 최소 주가(원) — 호가단위 슬리피지 회피
DT_LIST_N = int(os.getenv("DT_LIST_N", "20"))                 # 추천/지양 각 종목 수
OHLCV_DIR = DATA_DIR / "ohlcv"


def naver_api_session() -> requests.Session:
    """네이버 모바일 증권 JSON API용 세션 (PC 시총 페이지는 SPA 개편으로 테이블 소실)."""
    s = requests.Session()
    s.headers.update({
        "User-Agent": ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
                       "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"),
        "Referer": "https://m.stock.naver.com/",
        "Accept": "application/json",
    })
    return s


# --- 신 네이버 증권 SPA 백엔드 ---
# finance.naver.com 의 증시자금동향·업종 페이지는 Next.js SPA로 개편되어 HTML 테이블이 없다.
# 그 페이지들이 실제로 호출하는 JSON API가 stock.naver.com/api 이며, 같은 경로를
# finance.naver.com 으로 부르면 에러 페이지가 오므로 호스트를 반드시 이쪽으로 둔다.
STOCK_API = "https://stock.naver.com/api"


def stock_api_get(path: str, params: dict | None = None, timeout: int = 15) -> list | dict:
    """stock.naver.com/api JSON 호출. 페이징 응답({content:[…]})이면 content를 돌려준다."""
    r = requests.get(
        f"{STOCK_API}{path}", params=params, timeout=timeout,
        headers={"User-Agent": UA,
                 "Accept": "application/json, text/plain, */*",
                 "Accept-Language": "ko-KR,ko;q=0.9",
                 "Referer": "https://finance.naver.com/"})
    r.raise_for_status()
    data = r.json()
    if isinstance(data, dict) and "content" in data:
        return data["content"]
    return data

# --- 공시·뉴스 결합 (데이트레이딩 스크리너) ---
RUN_DISCLOSURE = os.getenv("RUN_DISCLOSURE", "1") == "1"   # DART 전체공시 수집·학습
DT_DISC_DAYS = int(os.getenv("DT_DISC_DAYS", "200"))       # 공시 학습 기간(달력일)
RUN_STOCK_NEWS = os.getenv("RUN_STOCK_NEWS", "1") == "1"   # 종목별 호재/악재 뉴스 수집
DT_NEWS_N = int(os.getenv("DT_NEWS_N", "10"))              # 뉴스 조회할 상·하위 종목수

# --- 예측 로그북 · 복기(자기수정) ---
RUN_REVIEW = os.getenv("RUN_REVIEW", "1") == "1"           # 예측 로그 적재 + 5일 복기
REVIEW_MKT_DAYS = int(os.getenv("REVIEW_MKT_DAYS", "20"))  # 복기 비교용 시장평균 산출 기간(거래일)
