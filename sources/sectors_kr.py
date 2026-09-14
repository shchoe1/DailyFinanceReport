"""한국 업종별 등락률 — 신 네이버 증권 JSON API. 전일 어느 업종이 강했는지 파악용.

수집 경로: stock.naver.com/api/domestic/market/upjong/list
과거에 쓰던 finance.naver.com/sise/sise_group.naver 는 SPA로 개편되어 HTML 표가 사라졌다.
수집 실패 시 빈 리스트를 반환해 리포트가 계속 동작하도록 한다.
"""
from __future__ import annotations
from config import stock_api_get

PAGE_SIZE = 200      # 업종은 80개 안팎 — 한 번에 전부


def _f(v, default: float = 0.0) -> float:
    try:
        return float(str(v).replace(",", "").strip())
    except (TypeError, ValueError):
        return default


def _leaders(raw: str | None) -> list[str]:
    """'1,356680,엑스게이트|1,411080,샌즈랩' → ['엑스게이트', '샌즈랩']."""
    out = []
    for part in (raw or "").split("|"):
        bits = part.split(",")
        if len(bits) >= 3 and bits[2].strip():
            out.append(bits[2].strip())
    return out


def fetch_kr_sectors() -> list[dict]:
    """[{'name', 'chg_pct', 'chg_3d', 'rise', 'fall', 'leaders'}] 등락 순 정렬."""
    try:
        data = stock_api_get("/domestic/market/upjong/list",
                             {"startIdx": 0, "pageSize": PAGE_SIZE})
    except Exception:
        return []

    rows, seen = [], set()
    for x in data or []:
        name = (x.get("name") or "").strip()
        if not name or name in seen:
            continue
        chg = _f(x.get("changeRate"))
        if abs(chg) > 30:          # 일간 업종 등락 ±30% 초과는 오류로 간주
            continue
        seen.add(name)
        rows.append({
            "name": name,
            "chg_pct": chg,
            "chg_3d": _f(x.get("recent3daysChangeRate")),
            "rise": int(_f(x.get("riseCnt"))),
            "fall": int(_f(x.get("fallCnt"))),
            "leaders": _leaders(x.get("leadingItem")),
            "asof": str(x.get("thistime") or "")[:8],
        })
    rows.sort(key=lambda r: r["chg_pct"], reverse=True)
    return rows


if __name__ == "__main__":
    secs = fetch_kr_sectors()
    print(f"{len(secs)} sectors (기준 {secs[0]['asof'] if secs else '-'})")
    for x in secs[:8]:
        print(f"  {x['chg_pct']:+6.2f}%  {x['name']:<16} 3일 {x['chg_3d']:+6.2f}% "
              f"상승{x['rise']:>3}/하락{x['fall']:<3} {' · '.join(x['leaders'][:2])}")
    print("  ...")
    for x in secs[-5:]:
        print(f"  {x['chg_pct']:+6.2f}%  {x['name']:<16} 3일 {x['chg_3d']:+6.2f}% "
              f"상승{x['rise']:>3}/하락{x['fall']:<3} {' · '.join(x['leaders'][:2])}")
