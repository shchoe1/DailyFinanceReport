"""단기 데이트레이딩 스크리너 — 등락패턴 학습 + 매크로 게이트.

전략 가정
  · 진입: 예측 대상 거래일 **시가** 매수
  · 청산: 장중 고가가 목표수익(기본 +2%)에 닿으면 그 가격에 매도, 못 닿으면 **종가** 청산
  · 따라서 하루 손익 pnl = +2%(도달) 또는 종가/시가-1(미도달), 여기서 왕복비용 차감
  이 pnl 자체를 예측 대상으로 삼으므로 '도달확률'과 '미도달 시 손실'이 한 지표에 녹는다.

패턴 정의
  종가 기준 전일대비 등락률을 5구간 기호로 변환한다.
    D: ≤-3% / d: -3~-1% / f: -1~+1% / u: +1~+3% / U: ≥+3%
  직전 k일(2~5일) 기호열이 '패턴'이고, 과거 같은 패턴 다음 날의 pnl 분포로 당일을 예측한다.
  k가 길면 패턴이 구체적이지만 표본이 급감(5구간^5=3,125종)하므로 검증으로 길이를 고른다.
  예) 'DD'(-3%, -6% 연속 급락) 다음 날 반등 pnl이 시장평균보다 높으면 매수 후보,
      'UU'(연속 급등) 다음 날 pnl이 평균을 밑돌면 지양 후보.

모델(3단 계층 추정 — 종목당 6개월은 123영업일뿐이어서 축소추정이 필수)
  M1  시장평균 + 패턴효과(시장 전체 풀링, 5구간 k일 패턴)
  M2  M1 + 종목 고유효과(종목의 무조건부 pnl 평균)
  M3  M2 + 종목×패턴 잔차효과(종목별 표본이 적어 3구간 -/0/+ 거친 패턴 사용)
  각 효과는 표본수 n에 따라 n/(n+K)로 축소한다(표본이 적으면 평균으로 수렴).
  k(2·3·4) × 모델(M1·M2·M3) 9개 후보를 워크포워드 검증해 최적안을 고른다.
"""
from __future__ import annotations
import datetime as dt
import numpy as np
import pandas as pd

from config import (DT_TARGET_PCT, DT_COST_PCT, DT_MONTHS, DT_TOP_KOSPI,
                    DT_TOP_KOSDAQ, DT_LIST_N)

# 등락률 → 기호 (5구간 / 거친 3구간)
FINE_EDGES = [-3.0, -1.0, 1.0, 3.0]
FINE_SYMS = ["D", "d", "f", "u", "U"]
COARSE = {"D": "-", "d": "-", "f": "0", "u": "+", "U": "+"}
SYM_DESC = {"D": "급락", "d": "하락", "f": "보합", "u": "상승", "U": "급등"}

KS = (2, 3, 4, 5)                            # 검증할 패턴 길이 (5일 = 요구사양 기본안)
MODELS = ("M1", "M2", "M3")
K_PAT, K_STOCK, K_SPAT = 30.0, 25.0, 8.0     # 축소추정 사전강도(표본수 환산)
MIN_DAYS = 100                               # 종목 최소 영업일수 (신규상장 제외)
MIN_PAT_N = 15                               # 패턴효과를 인정할 최소 풀링 표본
REFIT_EVERY = 5                              # 워크포워드 재학습 주기(영업일)
TEST_FRAC = 0.3                              # 검증 구간 비율(뒤쪽)


# ---------- 패널 구성 ----------
def symbolize(ret: pd.Series) -> pd.Series:
    """등락률(%) → 5구간 기호."""
    vals = ret.to_numpy(dtype=float)
    idx = np.digitize(np.nan_to_num(vals), FINE_EDGES, right=False)
    out = pd.Series([FINE_SYMS[i] for i in idx], index=ret.index, dtype=object)
    return out.where(ret.notna())


def _last_complete_date(now_kst: dt.datetime) -> pd.Timestamp:
    """장 마감(15:30) 전이면 당일 봉은 미완성이므로 전일까지만 완성봉으로 본다."""
    d = now_kst.date()
    if now_kst.hour < 16:
        return pd.Timestamp(d - dt.timedelta(days=1))
    return pd.Timestamp(d)


def build_panel(prices: dict[str, pd.DataFrame], meta: dict[str, dict],
                now_kst: dt.datetime,
                target: float = DT_TARGET_PCT,
                cost: float = DT_COST_PCT) -> tuple[pd.DataFrame, dict]:
    """종목×일자 패널. 각 행은 '그 날 시가 매수 → 목표도달/종가 청산' 결과.

    반환: (panel, states) — states는 종목별 현재 패턴(마지막 완성봉 기준).
    """
    cutoff = _last_complete_date(now_kst)
    frames, states = [], {}
    kmax = max(KS)
    for code, px in prices.items():
        px = px[px.index <= cutoff]
        if len(px) < MIN_DAYS:
            continue
        ret = px["close"].pct_change() * 100
        sym = symbolize(ret)
        hi_pct = (px["high"] / px["open"] - 1) * 100
        oc_pct = (px["close"] / px["open"] - 1) * 100
        tp_hit = hi_pct >= target
        pnl = np.where(tp_hit, target, oc_pct) - cost

        # 20일 평균 고저폭 — 목표치(+2%)에 닿을 '여력'. shift(1)로 당일 정보 배제
        range20 = ((px["high"] / px["low"] - 1) * 100).rolling(20).mean().shift(1)

        d = pd.DataFrame({
            "code": code,
            "market": meta.get(code, {}).get("market", "KOSPI"),
            "date": px.index,
            "ret": ret.to_numpy(),
            "tp_hit": tp_hit.to_numpy(),
            "pnl": pnl,
            "range20": range20.to_numpy(),
        })
        # 패턴: 예측 대상일 t 직전 k일(t-k … t-1) 기호열
        shifted = {i: sym.shift(i).to_numpy() for i in range(1, kmax + 1)}
        for k in KS:
            d[f"p{k}"] = ["".join(p) if all(isinstance(c, str) for c in p) else None
                          for p in zip(*[shifted[i] for i in range(k, 0, -1)])]
        frames.append(d)

        syms = [s for s in sym.to_numpy()[-kmax:] if isinstance(s, str)]
        states[code] = {
            "asof": px.index[-1],
            "last_rets": [round(float(x), 2) for x in ret.to_numpy()[-kmax:]],
            "patterns": {k: ("".join(syms[-k:]) if len(syms) >= k else None) for k in KS},
            "close": float(px["close"].iloc[-1]),
            "avg_range": float(((px["high"] / px["low"] - 1) * 100).tail(20).mean()),
            "self_hit": float(tp_hit.tail(60).mean() * 100),
        }

    if not frames:
        return pd.DataFrame(), {}
    panel = pd.concat(frames, ignore_index=True).dropna(subset=["pnl"])
    return panel, states


def _coarse(pat: str | None) -> str | None:
    return "".join(COARSE[c] for c in pat) if pat else None


# ---------- 학습 ----------
def fit(train: pd.DataFrame, k: int, model: str) -> dict:
    """학습 구간에서 시장평균·패턴효과·종목효과·종목×패턴 잔차효과를 축소추정."""
    pcol = f"p{k}"
    t = train.dropna(subset=[pcol])
    mu = t.groupby("market")["pnl"].mean().to_dict()
    base_hit = t.groupby("market")["tp_hit"].mean().to_dict()

    # 패턴효과 (시장별 풀링)
    g = t.groupby(["market", pcol]).agg(n=("pnl", "size"), m=("pnl", "mean"),
                                       hit=("tp_hit", "mean"))
    g["edge"] = (g["m"] - [mu.get(mk, 0.0) for mk, _ in g.index]) * (g["n"] / (g["n"] + K_PAT))
    g.loc[g["n"] < MIN_PAT_N, "edge"] = 0.0
    pat = g[["n", "m", "hit", "edge"]].to_dict("index")

    stock: dict = {}
    spat: dict = {}
    if model in ("M2", "M3"):
        s = t.groupby(["code", "market"]).agg(n=("pnl", "size"), m=("pnl", "mean"),
                                              hit=("tp_hit", "mean"))
        stock = {c: {"n": r["n"], "hit": r["hit"],
                     "edge": (r["m"] - mu.get(mk, 0.0)) * (r["n"] / (r["n"] + K_STOCK))}
                 for (c, mk), r in s.iterrows()}

    if model == "M3":
        pred = np.array([mu.get(mk, 0.0) + pat.get((mk, p), {}).get("edge", 0.0)
                         + stock.get(c, {}).get("edge", 0.0)
                         for mk, p, c in zip(t["market"], t[pcol], t["code"])])
        r = pd.DataFrame({"code": t["code"].to_numpy(),
                          "cpat": [_coarse(p) for p in t[pcol]],
                          "resid": t["pnl"].to_numpy() - pred})
        gg = r.groupby(["code", "cpat"]).agg(n=("resid", "size"), m=("resid", "mean"))
        spat = {idx: {"n": row["n"], "edge": row["m"] * (row["n"] / (row["n"] + K_SPAT))}
                for idx, row in gg.iterrows()}

    return {"k": k, "model": model, "mu": mu, "base_hit": base_hit,
            "pat": pat, "stock": stock, "spat": spat}


def score(fitted: dict, market: str, code: str, pattern: str | None) -> dict:
    """기대 pnl(%)과 구성요소."""
    mu = fitted["mu"].get(market, 0.0)
    p = fitted["pat"].get((market, pattern), {}) if pattern else {}
    pe = float(p.get("edge", 0.0))
    se = float(fitted["stock"].get(code, {}).get("edge", 0.0))
    spe = float(fitted["spat"].get((code, _coarse(pattern)), {}).get("edge", 0.0)) if pattern else 0.0
    base = float(fitted["base_hit"].get(market, 0.0)) * 100
    n = int(p.get("n", 0))
    raw_hit = float(p.get("hit", np.nan)) * 100 if p else base
    # 표본이 적은 패턴의 도달확률은 시장 평균으로 축소 — 33건의 79%를 그대로 믿지 않도록
    hit = (n * raw_hit + K_PAT * base) / (n + K_PAT) if n else base
    return {
        "ev": mu + pe + se + spe,
        "mu": mu, "pat_edge": pe, "stock_edge": se, "spat_edge": spe,
        "pat_n": n, "raw_hit": raw_hit, "hit": hit, "base_hit": base,
    }


def _score_frame(fitted: dict, df: pd.DataFrame, k: int) -> pd.DataFrame:
    pcol = f"p{k}"
    sc = [score(fitted, mk, c, p)
          for mk, c, p in zip(df["market"], df["code"], df[pcol])]
    return pd.DataFrame({"ev": [s["ev"] for s in sc],
                         "hit": [s["hit"] for s in sc],
                         "base_hit": [s["base_hit"] for s in sc],
                         "pat_n": [s["pat_n"] for s in sc]}, index=df.index)


def select(fitted: dict, df: pd.DataFrame, k: int, n_list: int,
           target: float = DT_TARGET_PCT):
    """매수 후보 선별 규칙 — 학습·검증·실제 리스트가 같은 규칙을 쓰도록 한 곳에 둔다.

    매수: ① 패턴 표본 충분 ② 도달확률이 시장평균 이상 ③ 20일 평균 고저폭 ≥ 목표치
         (②③ 없이 기대수익만 보면 '+2%에 닿을 일이 없는 저변동 종목'이 올라온다)
    지양: 기대수익 하위 — 별도 필터 없음
    """
    s = _score_frame(fitted, df, k)
    ok = (s["pat_n"] >= MIN_PAT_N) & (s["hit"] >= s["base_hit"])
    if "range20" in df.columns:
        ok &= df["range20"].fillna(0) >= target
    buy = s.loc[ok, "ev"].sort_values(ascending=False).index[:n_list]
    avoid = s["ev"].sort_values().index[:n_list]
    return list(buy), list(avoid), s


# ---------- 워크포워드 검증 ----------
def validate(panel: pd.DataFrame, n_list: int = DT_LIST_N) -> tuple[dict, list[dict]]:
    """뒤쪽 TEST_FRAC 구간을 주 단위 재학습으로 전진검증.

    매 거래일 상위 n_list 종목을 시가 매수했다고 가정한 실현 pnl 평균을, 같은 날 유니버스
    평균(벤치마크)과 비교한다. 하위 n_list(지양 리스트) 평균도 함께 본다.
    학습에는 그 날짜 '이전' 데이터만 쓰므로 미래참조(look-ahead)는 없다.
    """
    dates = np.sort(panel["date"].unique())
    if len(dates) < MIN_DAYS:
        return {}, []
    test_dates = dates[int(len(dates) * (1 - TEST_FRAC)):]

    results = []
    for k in KS:
        pcol = f"p{k}"
        for model in MODELS:
            top_pnl, bot_pnl, base_pnl, top_hit, n_cand = [], [], [], [], []
            fitted = None
            for i, d in enumerate(test_dates):
                if i % REFIT_EVERY == 0:
                    fitted = fit(panel[panel["date"] < d], k, model)
                day = panel[(panel["date"] == d) & panel[pcol].notna()]
                if len(day) < n_list * 3:
                    continue
                top, bot, _ = select(fitted, day, k, n_list)
                if len(top) < max(3, n_list // 4):      # 후보가 거의 없는 날은 제외
                    continue
                n_cand.append(len(top))
                top_pnl.append(day.loc[top, "pnl"].mean())
                bot_pnl.append(day.loc[bot, "pnl"].mean())
                base_pnl.append(day["pnl"].mean())
                top_hit.append(day.loc[top, "tp_hit"].mean())
            if top_pnl:
                results.append({
                    "k": k, "model": model, "days": len(top_pnl),
                    "top_pnl": float(np.mean(top_pnl)),
                    "bot_pnl": float(np.mean(bot_pnl)),
                    "base_pnl": float(np.mean(base_pnl)),
                    "edge": float(np.mean(top_pnl) - np.mean(base_pnl)),
                    "spread": float(np.mean(top_pnl) - np.mean(bot_pnl)),
                    "top_hit": float(np.mean(top_hit) * 100),
                    "win_days": float(np.mean([1 if x > 0 else 0 for x in top_pnl]) * 100),
                    "avg_cand": float(np.mean(n_cand)),
                })
    if not results:
        return {}, []
    best = max(results, key=lambda r: r["edge"])
    # 초과수익의 표준오차 — 38일 남짓 검증이라 엣지가 작으면 사실상 노이즈다
    best["verdict"] = ("엣지 뚜렷" if best["edge"] >= 0.30 else
                       "엣지 약함" if best["edge"] >= 0.10 else
                       "엣지 미약(노이즈 수준)")
    return best, sorted(results, key=lambda r: -r["edge"])


# ---------- 매크로 게이트 ----------
def macro_gate(A: dict) -> dict:
    """기존 수급·시황 분석을 재사용해 '오늘 시장에 들어갈지'를 판정."""
    tone = A.get("us_tone") or {}
    fx = A.get("fx") or {}
    dep = A.get("deposit") or {}
    reasons = []

    s = float(np.clip(tone.get("score", 0.0), -2, 2))
    reasons.append(f"美 전일 {tone.get('tone', '-')} (나스닥 {tone.get('ixic', 0):+.1f}%, "
                   f"반도체 {tone.get('sox', 0):+.1f}%, VIX {tone.get('vix', 0):+.1f}%) → {s:+.2f}")

    pred = (A.get("markets", {}).get("KOSPI", {}) or {}).get("predictions", {})
    fdir = (pred.get("외국인") or {}).get("dir")
    if fdir:
        v = {"매수": 0.5, "매도": -0.5}.get(fdir, 0.0)
        s += v
        reasons.append(f"외국인 당일 수급 예측 {fdir} → {v:+.2f}")

    if dep:
        t = dep.get("trend")
        v = {"증가": 0.3, "감소": -0.3}.get(t, 0.0)
        s += v
        reasons.append(f"고객예탁금 {t} ({dep.get('고객예탁금', 0) / 10000:,.1f}조) → {v:+.2f}")

    if fx:
        w = fx.get("won_dir")
        v = {"강세": 0.3, "약세": -0.3}.get(w, 0.0)
        s += v
        reasons.append(f"원화 {w} ({fx.get('level', 0):,.0f}원) → {v:+.2f}")

    if s >= 0.8:
        state, advice, max_pos = "적극 진입", "추천 상위 종목 위주로 분할 진입 가능", 5
    elif s >= 0.0:
        state, advice, max_pos = "선별 진입", "상위 소수 종목만, 비중 축소 진입", 3
    elif s >= -0.8:
        state, advice, max_pos = "관망", "신규 진입 자제, 관찰만 권장", 1
    else:
        state, advice, max_pos = "진입 회피", "시장 분위기 악화 — 당일 매매를 쉬는 편이 낫다", 0
    return {"score": round(float(s), 2), "state": state, "advice": advice,
            "max_positions": max_pos, "reasons": reasons}


# ---------- 종목 리스트 ----------
def _pattern_text(state: dict, k: int) -> str:
    rets = state["last_rets"][-k:]
    pat = state["patterns"].get(k) or ""
    return (" → ".join(f"{r:+.1f}%" for r in rets)
            + " (" + "→".join(SYM_DESC.get(c, "?") for c in pat) + ")")


def pattern_summary(fitted: dict, k: int, min_n: int = 40, top: int = 5) -> dict:
    """학습된 패턴 순위 — 모델이 실제로 무엇을 배웠는지 보여주기 위한 요약."""
    rows = [{"market": mk, "pattern": p,
             "text": "→".join(SYM_DESC[c] for c in p),
             "n": int(v["n"]), "hit": round(float(v["hit"]) * 100, 1),
             "pnl": round(float(v["m"]), 3),
             "base": round(float(fitted["base_hit"].get(mk, 0)) * 100, 1),
             "mu": round(float(fitted["mu"].get(mk, 0)), 3)}
            for (mk, p), v in fitted["pat"].items() if v["n"] >= min_n]
    rows.sort(key=lambda r: -r["pnl"])
    return {"k": k, "min_n": min_n, "best": rows[:top],
            "worst": list(reversed(rows[-top:])), "count": len(rows)}


def rank_stocks(fitted: dict, states: dict, meta: dict, best: dict,
                n_list: int = DT_LIST_N) -> tuple[list[dict], list[dict]]:
    """최적 모델로 당일 후보를 점수화 → 매수 후보 / 지양 각 n_list."""
    k = best["k"]
    rows = []
    for code, st in states.items():
        pat = st["patterns"].get(k)
        if not pat:
            continue
        mk = meta.get(code, {}).get("market", "KOSPI")
        sc = score(fitted, mk, code, pat)
        rows.append({
            "code": code,
            "name": meta.get(code, {}).get("name", code),
            "market": mk,
            "close": st["close"],
            "chg": st["last_rets"][-1],
            "tvalue": meta.get(code, {}).get("tvalue", 0.0),
            "pattern": pat,
            "pattern_text": _pattern_text(st, k),
            "ev": round(sc["ev"], 3),
            "hit_prob": round(sc["hit"], 1),
            "raw_hit": round(sc["raw_hit"], 1),
            "base_hit": round(sc["base_hit"], 1),
            "pat_n": sc["pat_n"],
            "avg_range": round(st["avg_range"], 2),
            "self_hit": round(st["self_hit"], 1),
            "parts": {p: round(sc[p], 3) for p in ("pat_edge", "stock_edge", "spat_edge")},
        })
    # 검증과 똑같은 선별 규칙 적용 (표본·도달확률·변동폭)
    buyable = [r for r in rows
               if r["pat_n"] >= MIN_PAT_N
               and r["hit_prob"] >= r["base_hit"]
               and r["avg_range"] >= DT_TARGET_PCT]
    buyable.sort(key=lambda r: -r["ev"])
    rows.sort(key=lambda r: r["ev"])
    return buyable[:n_list], rows[:n_list]


# ---------- 엔트리포인트 ----------
def build_daytrade(A: dict, now_kst: dt.datetime | None = None, log=print) -> dict:
    """유니버스 → 6개월 일봉 → 패턴 학습·검증 → 매크로 게이트 + 추천/지양 리스트."""
    from sources.universe import build_universe
    from sources.prices import load_prices

    KST = dt.timezone(dt.timedelta(hours=9))
    now_kst = now_kst or dt.datetime.now(KST)

    uni = build_universe(DT_TOP_KOSPI, DT_TOP_KOSDAQ)
    if not uni:
        raise RuntimeError("유니버스 수집 실패")
    meta = {x["code"]: x for x in uni}
    log(f"  유니버스 {len(uni)}종목 (KOSPI {sum(1 for x in uni if x['market'] == 'KOSPI')} / "
        f"KOSDAQ {sum(1 for x in uni if x['market'] == 'KOSDAQ')})")

    prices = load_prices(uni, months=DT_MONTHS, log=log)
    log(f"  일봉 수집 {len(prices)}종목")

    panel, states = build_panel(prices, meta, now_kst)
    if panel.empty:
        raise RuntimeError("패널 구성 실패(유효 종목 없음)")
    asof = max(s["asof"] for s in states.values()).strftime("%Y-%m-%d")
    log(f"  학습표본 {len(panel):,}건 · {panel['date'].nunique()}영업일 · 기준일 {asof}")

    best, table = validate(panel)
    if not best:
        raise RuntimeError("검증 구간 부족")
    log(f"  최적 모델 {best['model']}/k={best['k']} — 상위{DT_LIST_N} {best['top_pnl']:+.2f}% "
        f"vs 시장 {best['base_pnl']:+.2f}% (초과 {best['edge']:+.2f}%p, {best['days']}일 검증) "
        f"→ {best['verdict']}")

    fitted = fit(panel, best["k"], best["model"])
    buy, avoid = rank_stocks(fitted, states, meta, best)
    patterns = pattern_summary(fitted, best["k"])
    log(f"  학습 패턴 {patterns['count']}종(표본 {patterns['min_n']}건+) — "
        f"최상 {patterns['best'][0]['pattern']} {patterns['best'][0]['pnl']:+.2f}% / "
        f"최악 {patterns['worst'][0]['pattern']} {patterns['worst'][0]['pnl']:+.2f}%")
    gate = macro_gate(A)
    log(f"  매크로 게이트: {gate['state']} (점수 {gate['score']})")

    return {
        "asof": asof,
        "target_pct": DT_TARGET_PCT,
        "cost_pct": DT_COST_PCT,
        "universe": len(prices),
        "samples": int(len(panel)),
        "sessions": int(panel["date"].nunique()),
        "gate": gate,
        "model": best,
        "model_table": table,
        "patterns": patterns,
        "buy": buy,
        "avoid": avoid,
    }


if __name__ == "__main__":
    fake = {"us_tone": {"score": 0.4, "tone": "중립", "ixic": 0.3, "sox": 0.8, "vix": -1.0},
            "fx": {"level": 1380, "won_dir": "강세"},
            "deposit": {"trend": "증가", "고객예탁금": 580000},
            "markets": {"KOSPI": {"predictions": {"외국인": {"dir": "매수"}}}}}
    r = build_daytrade(fake)
    print(f"\n=== 매크로 게이트: {r['gate']['state']} (점수 {r['gate']['score']}) ===")
    for x in r["gate"]["reasons"]:
        print("  ·", x)
    print("\n=== 모델 검증 (초과수익 상위 5개 후보) ===")
    for t in r["model_table"][:5]:
        print(f"  {t['model']}/k={t['k']}: 상위 {t['top_pnl']:+.2f}% / 하위 {t['bot_pnl']:+.2f}% / "
              f"시장 {t['base_pnl']:+.2f}% → 초과 {t['edge']:+.2f}%p, 도달률 {t['top_hit']:.0f}%, "
              f"승일 {t['win_days']:.0f}%")
    pt = r["patterns"]
    print(f"\n=== 학습된 패턴 순위 (k={pt['k']}일, 표본 {pt['min_n']}건+ {pt['count']}종) ===")
    for lbl, key in (("🟢 최상", "best"), ("🔴 최악", "worst")):
        for x in pt[key]:
            print(f"  {lbl} {x['market']:<7}{x['pattern']:<5} {x['text']:<14} "
                  f"다음날 {x['pnl']:+.2f}%(시장 {x['mu']:+.2f}%) "
                  f"도달률 {x['hit']:.0f}%(평균 {x['base']:.0f}%) 표본 {x['n']:,}")

    print(f"\n=== 투자 가능 TOP {len(r['buy'])} (기준일 {r['asof']}, 판정 {r['model']['verdict']}) ===")
    for i, x in enumerate(r["buy"], 1):
        print(f"{i:>2}. {x['name']:<12}{x['market']:<7}{x['close']:>9,.0f}원  "
              f"기대 {x['ev']:+.2f}%  도달확률 {x['hit_prob']:.0f}%(평균{x['base_hit']:.0f}%, "
              f"원시{x['raw_hit']:.0f}%)  표본{x['pat_n']:>4}  변동폭{x['avg_range']:.1f}%  "
              f"{x['pattern_text']}")
    print(f"\n=== 투자 지양 BOTTOM {len(r['avoid'])} ===")
    for i, x in enumerate(r["avoid"], 1):
        print(f"{i:>2}. {x['name']:<12}{x['market']:<7}기대 {x['ev']:+.2f}%  "
              f"도달확률 {x['hit_prob']:.0f}%  {x['pattern_text']}")
