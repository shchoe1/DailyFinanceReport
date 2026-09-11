# 한국증시 수급 브리핑 봇

매 평일 아침 **06:00**, 외국인·기관·개인의 당일 수급 방향/규모를 휴리스틱으로 예측하고,
전일 나스닥 시황의 한국 섹터 영향을 분석해 **카카오톡 '나에게 보내기'** 로 발송합니다.
상세 리포트는 `reports/report_YYYY-MM-DD.html` 로도 저장됩니다.

> ⚠️ **면책**: 본 봇의 모든 '예측'은 KRX 대체(네이버 금융)·yfinance **공개 데이터 기반의 확률적 휴리스틱**입니다.
> 외국인/기관/개인의 실제 당일 매매를 보장하지 않으며, **투자 권유가 아닙니다.** 투자 판단·책임은 이용자 본인에게 있습니다.

**실행 방식은 2가지** — ⓐ 로컬 PC(윈도우 작업 스케줄러) 또는 ⓑ **GitHub Actions(클라우드, PC 불필요)**.
클라우드로 돌리려면 아래 [클라우드 실행(GitHub Actions)](#클라우드-실행-github-actions) 참고.

---

## 클라우드 실행 (GitHub Actions)
PC를 켜둘 필요 없이 매 평일 06:00(KST)에 GitHub 서버가 실행 → 리포트 생성 → GitHub Pages 게시 → 카톡 발송.

1. 이 폴더를 **공개(public) GitHub 저장소**로 업로드 (아래 '업로드' 참고)
2. 저장소 **Settings → Secrets and variables → Actions → New repository secret** 로 아래 추가:
   - `KAKAO_REST_API_KEY` — REST API 키
   - `KAKAO_CLIENT_SECRET` — 클라이언트 시크릿(사용 시)
   - `KAKAO_REFRESH_TOKEN` — 로컬 `kakao_token.json` 의 `refresh_token` 값
   - `GH_PAT` *(선택)* — refresh token 자동 회전용 PAT (Secrets: write 권한). 미설정이면 ~2개월마다 위 값을 수동 갱신
3. 저장소 **Settings → Pages → Source: GitHub Actions** 로 설정
4. 카카오 개발자 **앱 > 플랫폼(Web)** 에 `https://<사용자명>.github.io` 등록
5. 저장소 **Actions 탭 → daily-market-briefing → Run workflow** 로 즉시 테스트

> 스케줄은 `.github/workflows/daily.yml` 의 cron `0 21 * * 0-4`(=06:00 KST 월~금). 시간 변경은 UTC 기준으로 수정.
> 클라우드에서는 로컬 작업 스케줄러(`register_task.ps1`)가 필요 없습니다.

### 업로드 (로컬 → GitHub)
```powershell
cd C:\Fin
git remote add origin https://github.com/<사용자명>/<저장소>.git
git branch -M main
git push -u origin main      # 브라우저로 GitHub 로그인 창이 뜨면 인증
```
> `.env`·`kakao_token.json` 등 비밀 파일은 `.gitignore` 로 **업로드에서 자동 제외**됩니다.

---

## 무엇을 분석하나

| 항목 | 방법 | 데이터 출처 |
|---|---|---|
| **직전일 실제 수급** | 외국인/기관/개인 전일 순매수 실측치를 예측과 나란히 표기 | 네이버 금융 투자자별 매매동향 |
| 외국인 당일 방향·규모 | 미국 위험선호(나스닥·필반) + 원/달러 + 최근 수급 추세 | 네이버 금융 + yfinance |
| 기관 당일 방향·규모 | 외국인 역상관 + 자체 포지션 추세 | 네이버 금융 |
| 개인 당일 방향·규모 | 외국인·기관 반대편 + **고객예탁금(매수여력)** 반영 | 네이버 금융 |
| 연기금·기관 리밸런싱 압력 | 20일 누적 순매수 과열도(목표비중 회귀 가정) | 네이버 금융 |
| **원/달러 환율(직전일)** | 레벨·전일대비·5일 추이 (원화 강세=외국인 우호) | yfinance |
| **고객예탁금(직전일)** | 매수 대기자금 레벨·전일/5일 증감 (T+2 공표) | 네이버 증권 API(trendDeposit) |
| **미국 전일 주요 지수** | 나스닥·S&P500·다우·필라델피아반도체·VIX·10년물·달러인덱스·원달러 등락 | yfinance |
| **KOSPI 개별 종목 + 2일 추이** | 시총 상위 100 유니버스 등락률순 → 상승 상위 10 / 중위 10, **전전날→직전일 화살표**(삼성전자·SK하이닉스 항상 포함) | 네이버 증권 API(시총) + pykrx OHLCV |
| **주요 뉴스(전일)** | 미국·한국 증시 관련 헤드라인 각 3건 | Google News RSS |
| **주요 이벤트(오늘·내일)** | 미국·한국 경제 일정 각 3건 (옵션 만기일 자동 계산 포함) | ForexFactory 캘린더 + 만기일 계산 |
| 나스닥 → 한국 섹터 영향 | 미국 섹터 ETF 등락 × 전이계수(반도체 최고) | yfinance |
| **한국 업종 등락(79개)** | 업종별 등락률·3일 등락·상승/하락 종목수·대표종목 | 네이버 증권 API(upjong) |

---

## 단기 데이트레이딩 스크리너 (⚡ 신규)

목표 **+2% 당일 청산** 전략의 후보를 매일 **투자가능 TOP 20 / 투자지양 BOTTOM 20** 으로 뽑습니다.
두 축으로 판단합니다.

### ① 매크로 게이트 — "오늘 시장에 들어갈지"
기존 수급 브리핑 결과를 그대로 재사용해 종합점수를 냅니다.

| 입력 | 가중 |
|---|---|
| 美 전일 리스크톤(나스닥·반도체·VIX·환율 결합 점수) | ±2.0 |
| 외국인 당일 수급 예측 방향 | ±0.5 |
| 고객예탁금 증감(개인 매수여력) | ±0.3 |
| 원화 강세/약세 | ±0.3 |

점수 **≥0.8 적극 진입**(최대 5종목) / **≥0 선별 진입**(3종목) / **≥-0.8 관망**(1종목) / **그 미만 진입 회피**(0종목).

### ② 등락패턴 기술분석 — "어떤 종목을 살지"
종가 기준 전일대비 등락률을 5구간 기호로 바꿉니다.
`D(≤-3%) d(-3~-1%) f(-1~+1%) u(+1~+3%) U(≥+3%)`

직전 **k일(2~5일 중 검증으로 선택)** 기호열을 '패턴'으로 보고, **과거 6개월 같은 패턴의 다음 날**
손익 분포로 당일을 예측합니다. 예컨대 `DD`(-3%, -6% 연속 급락) 다음 날 반등 손익이 시장평균을
웃돌면 매수 후보로, `UU`(연속 급등) 다음 날이 평균을 밑돌면 지양 후보로 올라옵니다.

**예측 대상은 전략 손익 그 자체**입니다 — 시가 매수 → 장중 고가가 +2%에 닿으면 그 가격에 매도,
못 닿으면 종가 청산, 왕복비용 0.2% 차감. 따라서 '도달확률'과 '미도달 시 손실'이 한 지표에 녹습니다.

**모델(계층 축소추정)** — 종목당 6개월은 123영업일뿐이어서 종목별 패턴 확률을 그대로 쓰면 노이즈입니다.
그래서 표본수 n에 따라 `n/(n+K)` 로 축소한 3단 구조를 쓰고, 패턴길이 4종 × 모델 3종 = 12개 후보를
전진검증해 고릅니다. (요구사양의 5일 패턴도 후보에 있지만 5구간^5=3,125종으로 표본이 쪼개져 보통 탈락합니다.)

| 모델 | 구성 |
|---|---|
| M1 | 시장평균 + 패턴효과(시장 전체 풀링) |
| M2 | M1 + 종목 고유효과 |
| M3 | M2 + 종목×패턴 잔차효과(종목별 표본이 적어 -/0/+ 3구간 패턴) |

**전진검증(walk-forward)** — 6개월 중 뒤 30%를 검증구간으로 두고, 각 거래일마다 **그 날 이전
데이터만으로** 학습해 상위 20종목을 뽑고 실제 손익을 측정합니다(미래참조 없음). 리포트에는
`상위20 일평균 / 시장평균 / 초과수익 / 하위20 / 목표도달률 / 플러스로 끝난 날 비율` 이 모두
표시되므로, **모델에 실제로 엣지가 있는지 매일 눈으로 확인**할 수 있습니다. 초과수익이 0 근처면
그날은 신호를 믿지 마세요.

### 유니버스
코스피·코스닥 시총 상위 각 300종목 중 **거래대금 50억↑·주가 2,000원↑** 인 보통주
(ETF·ETN·스팩·우선주·거래정지 제외) — 2% 구간에서 실제로 진입·청산이 되는 유동성 확보용.
일봉은 종목당 ~0.04초여서 500여 종목 6개월치도 수십 초에 받아옵니다.

### 단독 실행
```powershell
.\.venv\Scripts\python.exe daytrade.py      # 게이트·모델검증·TOP20/BOTTOM20 콘솔 출력
```
설정은 `.env` 의 `DT_*` 값으로 조절합니다(목표수익률·비용·학습기간·유니버스 크기 등).
`RUN_DAYTRADE=0` 이면 기존 수급 브리핑만 생성합니다.

> ⚠️ **한계**: ⓐ 검증 수치는 시가 체결·지정가 도달을 가정한 이론값이라 슬리피지·미체결로 실제보다 낙관적입니다.
> ⓑ 유니버스가 '현재' 시총 상위라 과거 평가에 생존편향이 있습니다. ⓒ 12개 후보 중 최적안을 같은 6개월로
> 골랐으므로 검증 수치도 약간 낙관 쪽으로 편향됩니다. ⓓ **자동 주문 기능은 없습니다** — 후보 목록만 제시하며
> 매수·매도는 이용자가 직접 판단·실행합니다.

---

> 각 투자자 통계는 **직전일 실측치**와 **5일/20일 누적**을 함께 제공합니다. 매일 실행할수록 `data/*.csv` 에 이력이 쌓여 누적 통계가 정교해집니다.

> KRX 공식 사이트(`data.krx.co.kr`)는 현재 Akamai 봇 차단으로 프로그램 접근이 막혀 있어, 투자자 수급은 **네이버 금융**에서 수집합니다.

---

## 설치 (최초 1회)

### 1. 파이썬 패키지 (이미 설치됨)
가상환경 `.venv` 와 의존성은 구성 완료 상태입니다. 재설치가 필요하면:
```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

### 2. 카카오 개발자 앱 만들기  ← **사용자 작업 필요**
1. https://developers.kakao.com → 로그인 → **내 애플리케이션 > 애플리케이션 추가하기**
2. 만든 앱 클릭 → **앱 키 > REST API 키** 복사 (뒤에서 사용)
3. 좌측 **카카오 로그인** → **활성화 설정 ON**
4. **카카오 로그인 > Redirect URI** 에 다음을 정확히 등록:
   ```
   https://localhost:8080
   ```
5. **카카오 로그인 > 동의항목** → **"카카오톡 메시지 전송"(talk_message)** 을 **사용 설정**
   (선택 동의 또는 필수 동의로 켜면 됨)

### 3. `.env` 작성
```powershell
copy .env.example .env
```
`.env` 를 열어 값을 채웁니다:
```
KAKAO_REST_API_KEY=아까_복사한_REST_API_키
KAKAO_REDIRECT_URI=https://localhost:8080
SEND_KAKAO=1
```

### 4. 카카오 최초 인증 (토큰 발급)  ← **사용자 작업 필요**
```powershell
.\.venv\Scripts\python.exe kakao_auth.py
```
- 브라우저가 열리면 카카오 로그인 → **동의**
- 이동한 주소 `https://localhost:8080/?code=XXXX` (페이지가 안 열려도 정상) 의
  **주소창 전체 또는 code 값**을 터미널에 붙여넣기
- 성공하면 `kakao_token.json` 이 생기고, 카카오톡으로 **테스트 메시지**가 옵니다.

### 5. 동작 확인
```powershell
# 발송 없이 리포트만 생성 (reports\ 폴더에 HTML)
.\.venv\Scripts\python.exe main.py --dry-run

# 실제 카카오 발송까지
.\.venv\Scripts\python.exe main.py
```

### 6. 매일 06:00 자동 실행 등록  ← **사용자 작업 필요**
```powershell
.\register_task.ps1
```
- 평일(월~금) 오전 6시에 `run_daily.bat` 이 자동 실행됩니다.
- 즉시 테스트: `Start-ScheduledTask -TaskName KRMarketBriefing` → `reports\run.log` 확인
- 해제: `Unregister-ScheduledTask -TaskName KRMarketBriefing -Confirm:$false`

> **PC가 06:00에 켜져 있어야** 실행됩니다. 꺼져 있었다면 다음 부팅 시 `-StartWhenAvailable` 로 한 번 실행됩니다.

### 7. (선택) 리포트를 폰에서 보기 — GitHub Pages 웹 게시
카톡 '자세히 보기'를 누르면 폰에서 **상세 HTML 리포트 전문**이 열리도록 GitHub Pages에 게시합니다.
1. GitHub에 **공개(public) 저장소** 생성 (예: `market-report`)
2. **PAT 발급**: GitHub → Settings → Developer settings → Personal access tokens →
   Fine-grained token → 그 저장소에 **Contents: Read and write** 권한 → 토큰 복사
3. `.env` 에 추가:
   ```
   GITHUB_USER=깃허브사용자명
   GITHUB_REPO=market-report
   GITHUB_TOKEN=ghp_복사한토큰
   GITHUB_BRANCH=main
   ```
4. `python main.py` 를 한 번 실행 → `site/` 가 저장소에 푸시됨
5. GitHub 저장소 → **Settings → Pages → Source: Deploy from a branch → `main` / `(root)`** 저장
6. 카카오 개발자 **앱 > 플랫폼(Web) 사이트 도메인**에 `https://<사용자명>.github.io` 등록

공개 URL: `https://<사용자명>.github.io/<저장소>/report_YYYY-MM-DD.html`
> 미설정 시에도 리포트는 로컬(`reports/*.html`)에 저장되고 카톡 발송은 정상 진행됩니다.
> 첫 게시 후 Pages 빌드에 1~2분 걸릴 수 있습니다(이후엔 수초).

---

## 파일 구조
```
market-report/
├─ main.py               # 오케스트레이터 (수집→분석→저장→발송)
├─ analyze.py            # 수급 신호·예측·리밸런싱·섹터영향 휴리스틱
├─ report.py            # HTML 리포트 + 카카오 200자 메시지 생성
├─ daytrade.py          # 단기 데이트레이딩 스크리너(패턴학습·전진검증·매크로게이트)
├─ kakao.py              # 토큰 갱신 + 나에게 보내기
├─ kakao_auth.py         # 최초 1회 OAuth 인증
├─ publish.py            # 리포트를 surge.sh 에 게시(카톡 '자세히 보기' 링크)
├─ config.py             # 경로·상수·섹터 매핑
├─ sources/
│  ├─ investors.py       # 네이버 투자자별 순매수(개인/외국인/기관/연기금)
│  ├─ nasdaq.py          # yfinance 나스닥·섹터ETF·금리 + 원/달러 직전일 상세
│  ├─ sectors_kr.py      # 업종별 등락·3일추이·대표종목 (네이버 증권 API)
│  ├─ liquidity.py       # 증시자금동향(고객예탁금·신용잔고) (네이버 증권 API)
│  ├─ stocks_kr.py       # KOSPI 개별종목 등락 + 전전날/직전일 2일 추이
│  ├─ universe.py        # 코스피·코스닥 시총상위 유니버스(네이버 모바일 JSON API)
│  ├─ prices.py          # 종목별 6개월 일봉 수집 + data/ohlcv 캐시
│  └─ news.py            # Google News 헤드라인 + ForexFactory 경제 이벤트
├─ data/                 # 수급 이력 누적 CSV (자동 생성)
├─ reports/              # 일별 HTML 리포트 + run.log
├─ run_daily.bat         # 스케줄러가 호출하는 배치
├─ register_task.ps1     # 작업 스케줄러 등록
├─ .env                  # 카카오 키 (직접 작성, git 제외 권장)
└─ requirements.txt
```

---

## 유지보수 메모
- **리프레시 토큰 만료(~2개월)**: 봇이 매일 돌면 자동으로 갱신되어 사실상 만료되지 않습니다.
  2개월 이상 미실행 시에는 `kakao_auth.py` 를 다시 한 번 실행하세요.
- **수급 이력 누적**: 처음엔 최근 ~10일치만 있지만, 매일 실행할수록 `data/*.csv` 에
  쌓여 5일/20일 추세·리밸런싱 계산이 점점 정확해집니다.
- **네이버 금융 SPA 개편(2026)**: `finance.naver.com` 의 증시자금동향·업종·시총 페이지가 Next.js SPA로
  바뀌어 HTML 표 스크래핑이 모두 깨졌습니다. 그 페이지들이 실제로 호출하는 JSON API로 옮겨 복구했습니다.
  - 고객예탁금·신용잔고 → `https://stock.naver.com/api/domestic/market/trendDeposit?startIdx=0&pageSize=N`
  - 업종 등락 → `https://stock.naver.com/api/domestic/market/upjong/list?startIdx=0&pageSize=200`
  - 시총 상위 종목 → `https://m.stock.naver.com/api/stocks/marketValue/{KOSPI|KOSDAQ}?page=N&pageSize=100`
  주의: 같은 경로를 `finance.naver.com` 으로 부르면 JSON이 아니라 에러 페이지가 옵니다(호스트 고정 필요).
  투자자 수급(`investorDealTrendDay`)은 아직 레거시 HTML이 살아 있어 그대로 씁니다.
  공용 호출기는 `config.stock_api_get()` 이며, 엔드포인트가 또 바뀌면 이 함수 호출부만 고치면 됩니다.
- **네이버 연속호출 제한**: 네이버 차트(pykrx 백엔드)는 100여 요청을 연속 호출하면 막힙니다.
  그래서 500종목 일봉은 yfinance 청크 일괄(`sources/prices.py`)로 받고 pykrx는 소수 보충에만 씁니다.
- **네이버/야후 구조 변경**: 무료 스크래핑 특성상 사이트 개편 시 파싱이 깨질 수 있습니다.
  그때는 `sources/` 의 해당 파서만 수정하면 됩니다. 한 소스가 실패해도 나머지로 리포트는 계속 생성됩니다.
- **경제 이벤트(ForexFactory)**: 짧은 시간 반복 호출 시 429(호출제한)가 날 수 있어, 성공분을
  `data/ff_calendar.json` 에 캐시해 실패 시 재사용합니다. 하루 1회 운영에선 문제없습니다.
  한국 이벤트는 FF의 한국 커버리지가 얕아 **옵션 만기일 자동계산 + 증시일정 뉴스**로 보완하는 best-effort입니다.
- **미국 뉴스 번역**: 영어 헤드라인을 무료 Google 번역(gtx)으로 `한글(영어)` 병기합니다. 실패 시 원문만 표시.
- **카톡 링크 도메인**: 카카오는 메시지 링크를 '등록된 Web 플랫폼 사이트 도메인'으로만 허용합니다.
  링크(모바일 네이버 증시 `m.stock.naver.com`)가 정상 동작하려면 **앱 > 플랫폼(Web) 사이트 도메인에
  `https://m.stock.naver.com` 추가** 하세요. 미등록 시 링크가 localhost 등으로 대체됩니다.
  (참고: 카톡 메시지 본문 자체가 브리핑 전문이므로 링크는 보조 용도입니다.)
- **정확도**: 데이터가 쌓이면 `analyze.py` 의 가중치(`fscore`, `BETA` 등)를 실제 적중과 비교해
  튜닝할 수 있습니다. 과최적화를 피하려 규칙은 단순하게 유지했습니다.
