"""예측 로그북 + 5일 단위 복기 · 자기수정.

매 실행마다 '무엇을 예측했는지'를 data/predictions.csv 에 남기고, 그 거래일이 끝나면
실제 결과를 채운다(정산). 정산된 거래일이 REVIEW_EVERY(5)일 쌓이면 복기를 돌려
적중률·초과수익을 측정하고, 그 결과로 다음 실행의 판단을 보정한다.

전진검증(daytrade.validate)과 무엇이 다른가
  검증은 과거 6개월을 되짚는 '시뮬레이션'이고, 여기 로그북은 **실제로 내보낸 예측**의
  성적이다. 유니버스 생존편향도, 모델 선택 편향도 섞이지 않은 진짜 실적 기록이다.

보정은 보수적으로만 한다 — 5일×20종목은 100관측뿐이라 과신하면 그게 바로 과최적화다.
  · 정산 거래일이 MIN_SESSIONS 미만이면 아무것도 바꾸지 않는다
  · 모든 보정은 표본수로 축소(n/(n+K))하고 상한을 둔다
  · 바뀐 값과 그 이유를 리포트에 그대로 표시한다
  · 손대는 대상은 '얼마나 베팅할지'(권장 종목수)와 '얼마나 까다롭게 고를지'(도달확률 하한)뿐이다.
    패턴·공시 학습 자체는 건드리지 않는다 — 그건 전진검증이 담당한다.
"""
from __future__ import annotations
import json
import datetime as dt
import numpy as np
import pandas as pd
from config import DATA_DIR, DT_TARGET_PCT, DT_COST_PCT

PRED_LOG = DATA_DIR / "predictions.csv"
REVIEW_FILE = DATA_DIR / "review.json"

REVIEW_EVERY = 5          # 복기 주기(정산된 거래일)
MIN_SESSIONS = 5          # 이보다 적으면 보정하지 않는다
K_SHRINK = 10.0           # 보정 축소강도(거래일 수 환산)
MAX_HIT_MARGIN = 6.0      # 도달확률 하한 상향 상한(%p)
AVOID_ONLY_SESSIONS = 15  # 이 기간 이상 초과수익이 음수면 매수 추천을 멈춘다

COLS = ["asof", "session", "kind", "market", "code", "name", "rank",
        "ev", "hit_prob", "pattern", "gate_state", "gate_score", "model",
        "k", "use_evt", "pred_dir", "realized_pnl", "realized_hit",
        "realized_ret", "correct", "settled"]


# ---------- 로그 적재 ----------
def _read_log() -> pd.DataFrame:
    if not PRED_LOG.exists():
        return pd.DataFrame(columns=COLS)
    try:
        df = pd.read_csv(PRED_LOG, dtype={"code": str})
        for c in COLS:
            if c not in df.columns:
                df[c] = np.nan
        return df[COLS]
    except Exception:
        return pd.DataFrame(columns=COLS)


def _write_log(df: pd.DataFrame) -> None:
    try:
        df.to_csv(PRED_LOG, index=False, encoding="utf-8-sig")
    except Exception:
        pass


def log_run(asof: str, gate: dict, model: dict, buy: list[dict],
            avoid: list[dict], flows: dict | None = None) -> None:
    """이번 실행의 예측을 로그북에 남긴다(같은 기준일 재실행 시 덮어쓴다)."""
    rows = []
    base = {"asof": asof, "session": "", "gate_state": gate.get("state"),
            "gate_score": gate.get("score"), "model": model.get("model"),
            "k": model.get("k"), "use_evt": bool(model.get("use_evt")),
            "settled": False}
    for kind, items in (("buy", buy), ("avoid", avoid)):
        for i, x in enumerate(items, 1):
            rows.append({**base, "kind": kind, "market": x.get("market"),
                         "code": x.get("code"), "name": x.get("name"), "rank": i,
                         "ev": x.get("ev"), "hit_prob": x.get("hit_prob"),
                         "pattern": x.get("pattern"), "pred_dir": ""})
    for mk, preds in (flows or {}).items():
        for who, p in preds.items():
            rows.append({**base, "kind": "flow", "market": mk, "code": who,
                         "name": who, "rank": 0, "ev": np.nan,
                         "hit_prob": np.nan, "pattern": "",
                         "pred_dir": p.get("dir")})
    if not rows:
        return
    fresh = pd.DataFrame(rows).reindex(columns=COLS)
    old = _read_log()
    if not old.empty:
        old = old[old["asof"] != asof]          # 같은 기준일은 최신 실행으로 교체
    merged = fresh if old.empty else pd.concat([old.dropna(axis=1, how="all"), fresh],
                                               ignore_index=True)
    _write_log(merged.reindex(columns=COLS))


# ---------- 정산 ----------
def settle(prices: dict[str, pd.DataFrame], sessions: list,
           target: float = DT_TARGET_PCT, cost: float = DT_COST_PCT) -> pd.DataFrame:
    """기준일 다음 거래일이 이미 끝난 로그 행에 실제 결과를 채운다."""
    log = _read_log()
    if log.empty:
        return log
    ses = sorted(pd.Timestamp(s).normalize() for s in sessions)
    todo = log["settled"] != True            # noqa: E712  (CSV 왕복 후 문자열 혼재)
    todo = todo | log["settled"].isna()
    if not todo.any():
        return log

    # 결과를 채울 열은 문자열·불린이 섞이므로 object로 맞춰 둔다(pandas dtype 경고 방지)
    for c in ("session", "realized_hit", "realized_pnl", "realized_ret",
              "correct", "settled"):
        log[c] = log[c].astype("object")

    inv_cache: dict[str, pd.DataFrame] = {}

    def investors(market: str) -> pd.DataFrame | None:
        if market not in inv_cache:
            p = DATA_DIR / f"investors_{market}.csv"
            try:
                inv_cache[market] = pd.read_csv(p)
            except Exception:
                inv_cache[market] = pd.DataFrame()
        return inv_cache[market]

    for i in log.index[todo]:
        asof = pd.Timestamp(str(log.at[i, "asof"])).normalize()
        nxt = next((s for s in ses if s > asof), None)
        if nxt is None:                       # 아직 다음 거래일이 오지 않음
            continue
        kind = log.at[i, "kind"]
        sess_str = nxt.strftime("%Y-%m-%d")

        if kind in ("buy", "avoid"):
            px = prices.get(str(log.at[i, "code"]))
            if px is None or nxt not in px.index:
                continue
            row = px.loc[nxt]
            hit = (row["high"] / row["open"] - 1) * 100 >= target
            pnl = (target if hit else (row["close"] / row["open"] - 1) * 100) - cost
            log.at[i, "session"] = sess_str
            log.at[i, "realized_hit"] = bool(hit)
            log.at[i, "realized_pnl"] = round(float(pnl), 3)
            log.at[i, "realized_ret"] = round(float((row["close"] / row["open"] - 1) * 100), 3)
            log.at[i, "settled"] = True
        elif kind == "flow":
            df = investors(str(log.at[i, "market"]))
            who = str(log.at[i, "code"])
            if df is None or df.empty or who not in df.columns:
                continue
            hitrow = df[df["date"] == sess_str]
            if hitrow.empty:
                continue
            actual = float(hitrow.iloc[0][who])
            pred = str(log.at[i, "pred_dir"])
            ok = (actual > 0 and pred == "매수") or (actual < 0 and pred == "매도")
            log.at[i, "session"] = sess_str
            log.at[i, "realized_ret"] = actual
            log.at[i, "correct"] = bool(ok) if pred in ("매수", "매도") else np.nan
            log.at[i, "settled"] = True

    _write_log(log)
    return log


# ---------- 복기 ----------
def _mean(s) -> float:
    s = pd.Series(s).dropna()
    return float(s.mean()) if len(s) else float("nan")


def build_review(log: pd.DataFrame, market_pnl: float | None = None) -> dict:
    """정산된 로그로 실제 성적을 집계한다."""
    if log.empty:
        return {"sessions": 0, "ready": False}
    done = log[(log["settled"] == True) | (log["settled"] == "True")]   # noqa: E712
    if done.empty:
        return {"sessions": 0, "ready": False}

    picks = done[done["kind"].isin(["buy", "avoid"])].copy()
    picks["realized_pnl"] = pd.to_numeric(picks["realized_pnl"], errors="coerce")
    buy = picks[picks["kind"] == "buy"]
    avoid = picks[picks["kind"] == "avoid"]
    sessions = sorted(picks["session"].dropna().unique())

    # 거래일별 평균 → 날짜 가중을 동일하게
    by_day = buy.groupby("session")["realized_pnl"].mean()
    av_day = avoid.groupby("session")["realized_pnl"].mean()
    hit_rate = _mean(pd.to_numeric(
        buy["realized_hit"].map({True: 1, "True": 1, False: 0, "False": 0}),
        errors="coerce")) * 100

    flows = done[done["kind"] == "flow"].copy()
    flows["correct"] = flows["correct"].map({True: 1, "True": 1, False: 0, "False": 0})
    flow_acc = {}
    for (mk, who), g in flows.groupby(["market", "code"]):
        c = pd.to_numeric(g["correct"], errors="coerce").dropna()
        if len(c):
            flow_acc[f"{mk}·{who}"] = {"n": int(len(c)), "acc": round(float(c.mean()) * 100, 1)}

    gate_rows = []
    for st, g in buy.groupby("gate_state"):
        d = g.groupby("session")["realized_pnl"].mean()
        if len(d):
            gate_rows.append({"state": st, "sessions": int(len(d)),
                              "pnl": round(float(d.mean()), 3)})
    gate_rows.sort(key=lambda r: -r["pnl"])

    out = {
        "ready": True,
        "sessions": len(sessions),
        "first": sessions[0] if sessions else "",
        "last": sessions[-1] if sessions else "",
        "buy_pnl": round(_mean(by_day), 3),
        "avoid_pnl": round(_mean(av_day), 3),
        "buy_hit": round(hit_rate, 1),
        "picks": int(len(buy)),
        "spread": round(_mean(by_day) - _mean(av_day), 3) if len(av_day) else None,
        "flow_acc": flow_acc,
        "by_gate": gate_rows,
        "last5": round(_mean(by_day.tail(5)), 3) if len(by_day) else None,
    }
    if market_pnl is not None:
        out["market_pnl"] = round(market_pnl, 3)
        out["edge"] = round(out["buy_pnl"] - market_pnl, 3)
    return out


def learn_adjustments(rev: dict, base_hit: float = 50.0) -> dict:
    """복기 결과 → 다음 실행 보정값. 표본이 적으면 손대지 않는다."""
    adj = {"confidence": 1.0, "hit_margin": 0.0, "mode": "normal",
           "applied": False, "notes": []}
    n = int(rev.get("sessions", 0))
    if not rev.get("ready") or n < MIN_SESSIONS:
        adj["notes"].append(
            f"정산된 거래일 {n}일 — {MIN_SESSIONS}일 미만이라 보정하지 않습니다(기록만 누적).")
        return adj

    shrink = n / (n + K_SHRINK)               # 표본이 적으면 보정폭을 줄인다
    edge = rev.get("edge")
    adj["applied"] = True

    # ① 권장 종목수 — 실제 초과수익이 나쁘면 베팅을 줄인다
    if edge is not None:
        raw = 1.0 + float(np.clip(edge / 0.30, -1.0, 0.5))   # -0.3%p → 0배, +0.15%p → 1.5배
        conf = 1.0 + (raw - 1.0) * shrink
        adj["confidence"] = round(float(np.clip(conf, 0.0, 1.2)), 2)
        adj["notes"].append(
            f"실제 초과수익 {edge:+.3f}%p ({n}일) → 권장 종목수 ×{adj['confidence']:.2f}")

    # ② 도달확률 하한 — 실제 도달률이 시장평균을 밑돌면 더 까다롭게 고른다
    hit = rev.get("buy_hit")
    if hit is not None and not np.isnan(hit) and hit < base_hit:
        margin = float(np.clip((base_hit - hit) * shrink, 0.0, MAX_HIT_MARGIN))
        adj["hit_margin"] = round(margin, 1)
        adj["notes"].append(
            f"실제 +2% 도달률 {hit:.0f}% < 시장평균 {base_hit:.0f}% → "
            f"매수 후보 도달확률 하한 +{margin:.1f}%p 상향")

    # ③ 지속적으로 엣지가 음수면 매수 추천을 멈추고 '지양 목록'만 신뢰한다
    if edge is not None and edge < 0 and n >= AVOID_ONLY_SESSIONS:
        adj["mode"] = "avoid_only"
        adj["confidence"] = 0.0
        adj["notes"].append(
            f"{n}일 누적 초과수익이 음수({edge:+.3f}%p) → 매수 추천 중단, "
            f"지양 목록만 참고하도록 전환")
    return adj


def run_review(prices: dict, sessions: list, market_pnl: float | None = None,
               base_hit: float = 50.0, log=print) -> dict:
    """정산 → 복기 → 보정값 산출. 매 실행마다 호출하고, 5일마다 복기를 갱신한다."""
    settled = settle(prices, sessions)
    rev = build_review(settled, market_pnl)
    prev = {}
    if REVIEW_FILE.exists():
        try:
            prev = json.loads(REVIEW_FILE.read_text(encoding="utf-8"))
        except Exception:
            prev = {}

    n = int(rev.get("sessions", 0))
    last_n = int((prev.get("review") or {}).get("sessions", 0))
    due = (n >= MIN_SESSIONS) and (n - last_n >= REVIEW_EVERY or not prev)
    if due or not prev.get("adjust"):
        adj = learn_adjustments(rev, base_hit)
        rev["refreshed"] = True
    else:
        adj = prev.get("adjust") or learn_adjustments(rev, base_hit)
        rev["refreshed"] = False
        adj["notes"] = list(adj.get("notes", [])) + [
            f"다음 복기까지 {REVIEW_EVERY - (n - last_n)}거래일 남음 "
            f"(직전 복기 {last_n}일 기준 값 유지)"]

    rev["every"] = REVIEW_EVERY
    rev["min_sessions"] = MIN_SESSIONS
    out = {"updated": dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).isoformat(
        timespec="seconds"), "review": rev, "adjust": adj}
    try:
        REVIEW_FILE.write_text(json.dumps(out, ensure_ascii=False, indent=1),
                               encoding="utf-8")
    except Exception:
        pass

    if rev.get("ready"):
        log(f"  복기: 정산 {n}거래일 · 매수 실적 {rev['buy_pnl']:+.2f}% / "
            f"지양 {rev['avoid_pnl']:+.2f}%"
            + (f" / 시장 {rev['market_pnl']:+.2f}% → 초과 {rev['edge']:+.2f}%p"
               if rev.get("edge") is not None else "")
            + f" · 도달률 {rev['buy_hit']:.0f}%"
            + (" · 복기 갱신" if rev.get("refreshed") else ""))
        for nt in adj["notes"]:
            log(f"    → {nt}")
    else:
        log(f"  복기: 정산된 거래일 없음 (로그만 누적)")
    return {"review": rev, "adjust": adj}


if __name__ == "__main__":
    log = _read_log()
    print(f"로그 {len(log)}행")
    if not log.empty:
        print(log.tail(8).to_string(index=False))
        rev = build_review(log)
        print("\n복기:", json.dumps(rev, ensure_ascii=False, indent=1))
        print("\n보정:", json.dumps(learn_adjustments(rev), ensure_ascii=False, indent=1))
