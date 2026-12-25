"""Rule-based 7/14-day forecasts and dual-horizon WFL.

The effect sizes are hand-set assumptions, NOT fitted or backtested. Publish them as heuristics
until enough history exists to score past forecasts and recalibrate.
"""
import math
from datetime import date, timedelta

EFFECT = {  # assumed 7-day log-return for each flag
    "sell_wall": -0.12, "rerun_risk": -0.25, "rework_hype": 0.05, "sell_the_news": -0.15,
    "euphoria_peak": -0.10, "accumulation": 0.06, "perm_stretch": -0.08, "supply_flood": -0.10,
}
TEXT = {
    "sell_wall": "Heavy sell wall / post-update dump risk",
    "rerun_risk": "HIGH CRASH RISK - SELL/EXIT: rerun or matching theme teased",
    "rework_hype": "Rework expected: speculative demand",
    "sell_the_news": "Rework just released: sell-the-news risk",
    "euphoria_peak": "EUPHORIA PEAK - TAKE PROFIT",
    "accumulation": "ACCUMULATION / UNDERVALUED",
    "perm_stretch": "Perm-to-physical ratio stretched: physical looks oversupplied",
    "supply_flood": "Supply flood / deflation warning",
}


def series(history, item, today):
    """{date: close} for one item up to today."""
    return {d: v for (d, i), v in history.items() if i == item and d <= today}


def change(s, today, days):
    """Relative change against the newest point at least `days` old (within a 3-day grace)."""
    old = [d for d in s if today - timedelta(days + 3) <= d <= today - timedelta(days)]
    return s[today] / s[max(old)] - 1 if old and today in s else None


def flags_for(item, items, history, quotes, prior_sellers, signals, today):
    meta, out = items[item], []
    own = series(history, item, today)
    q = quotes.get(item, {})
    sellers, buyers = len(q.get("sellers", ())), len(q.get("buyers", ()))
    mobile = meta.get("mobile_score")
    if sellers >= 10 and sellers >= 2 * max(buyers, 1) and (mobile is None or mobile < 5):
        out.append("sell_wall")
    event_item = any(item in e.get("items", []) for e in signals.get("events", []))
    if not meta.get("limited") and not event_item and prior_sellers and prior_sellers >= 10 \
            and sellers > 1.35 * prior_sellers:
        out.append("supply_flood")

    for e in signals.get("events", []):
        age = (today - date.fromisoformat(e["date"])).days
        if age < 0:
            continue
        hit = item in e.get("items", [])
        if meta.get("limited") and e["type"] in ("rerun_teaser", "rerun") and age <= 30 \
                and (hit or set(meta.get("themes", [])) & set(e.get("themes", []))):
            out.append("rerun_risk")
        elif hit and e["type"] == "rework_expected" and age <= 120:
            out.append("rework_hype")
        elif hit and e["type"] == "rework_released" and age <= 14:
            out.append("sell_the_news")

    m = {date.fromisoformat(r["date"]): r["count"] for r in signals.get("mentions", {}).get(item, [])}
    recent = sum(v for d, v in m.items() if 0 <= (today - d).days < 7)
    before = sum(v for d, v in m.items() if 7 <= (today - d).days < 14)
    week, month = change(own, today, 7), change(own, today, 30)
    if before and recent >= 1.5 * before and week is not None and abs(week) <= 0.03 \
            and month is not None and month > 0.10:
        out.append("euphoria_peak")
    if month is not None and month < -0.15 and (meta.get("pvp_score") or 0) >= 8:
        out.append("accumulation")

    if meta["kind"] == "physical":
        base = "dragon" if item.startswith("dragon_") else item
        perm = series(history, "perm_" + base, today)
        ratio = {d: perm[d] / own[d] for d in own if d in perm and (today - d).days <= 30}
        if len(ratio) >= 14 and today in ratio and ratio[today] > 1.15 * (sum(ratio.values()) / len(ratio)):
            out.append("perm_stretch")
    return sorted(set(out))


def forecast(item, items, history, flags, today):
    own = series(history, item, today)
    if len(own) < 7 or today not in own:
        return {"status": "insufficient_history", "days_of_history": len(own)}
    momentum = max(-0.2, min(0.2, change(own, today, 7) or 0.0))
    meta = items[item]
    utility = 0.02 if (meta.get("pvp_score") or 0) + (meta.get("mobile_score") or 0) >= 15 else 0.0
    d7 = 0.25 * math.log1p(momentum) + sum(EFFECT[f] for f in flags) + utility
    d7 = max(-0.5, min(0.5, d7))
    pct = lambda x: round(100 * math.expm1(x), 1)
    return {"status": "heuristic_uncalibrated", "change_7d_pct": pct(d7),
            "change_14d_pct": pct(max(-0.7, min(0.7, 1.6 * d7)))}


def market_signals(history, today):
    rise = change(series(history, "storage_1", today), today, 14)
    return {"storage_index_14d_pct": None if rise is None else round(100 * rise, 1),
            "inflation_warning": bool(rise is not None and rise > 0.10)}


def evaluate_trade(give, get, market_items):
    """Today's and 14-day verdict for the person giving `give` and receiving `get`."""
    def total(bundle, future):
        acc = 0.0
        for i, q in bundle.items():
            row = market_items.get(i, {})
            v = row.get("fair")
            if v is None:
                return None
            if future:
                change_pct = row.get("forecast", {}).get("change_14d_pct")
                if change_pct is None:
                    return None
                v *= 1 + change_pct / 100
            acc += v * q
        return acc or None

    def verdict(future):
        g, r = total(give, future), total(get, future)
        if g is None or r is None:
            return {"verdict": "Unknown", "pct": None}
        pct = 100 * (r / g - 1)
        return {"verdict": "Win" if pct > 5 else "Loss" if pct < -5 else "Fair", "pct": round(pct, 1)}

    return {"today": verdict(False), "day14": verdict(True)}
