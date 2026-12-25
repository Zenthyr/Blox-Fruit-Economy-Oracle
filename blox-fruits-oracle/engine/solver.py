"""Trade filters, Robux-peg log-linear solver, price statistics and the 40% Beli trade builder.

Trade:   {id, ts, region, side_a:{user, items:{id:qty}}, side_b:{...}, confirmed_by:[userA, userB]}
Listing: {user, ts, region, have:{id:qty}, want:{id:qty}, active}
"""
from collections import Counter, defaultdict, deque
from datetime import datetime, timedelta, timezone
from itertools import combinations_with_replacement
import math

import numpy as np

SLOTS = 4
BELI_GAP = 0.40
BELI_GAP_ROBUX = 1.00          # sources say 80-100% when perms/gamepasses are involved
PAIR_COOLDOWN = timedelta(days=14)
WINDOW = timedelta(days=30)    # older trades no longer price anything
TRADE_LIMIT, TRADE_LIMIT_PERIOD = 5, timedelta(hours=8)
HALF_LIFE_H = 33.0             # weight at 6h old is exactly 4x the weight at 72h old
TRIM = 0.15
MIN_TRADES = 3


def parse_ts(s):
    d = datetime.fromisoformat(s.replace("Z", "+00:00"))
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def reputation(user):
    """1.0 only for a verified account older than 90 days with a Third Sea badge."""
    ok = user and user.get("verified") and user.get("account_age_days", 0) > 90 and user.get("third_sea")
    return 1.0 if ok else 0.05


def decay(age_hours):
    return 0.5 ** (max(age_hours - 6.0, 0.0) / HALF_LIFE_H)


# ---------------------------------------------------------------- filters
def _clean(raw, items, now):
    """Validate one trade and cancel items present on both sides (they carry no price information)."""
    a, b = raw["side_a"], raw["side_b"]
    ua, ub = a["user"], b["user"]
    if ua == ub or not {ua, ub} <= set(raw.get("confirmed_by", [])):
        return None, "unsettled_or_self"
    for side in (a, b):
        q = side["items"]
        if not q or any(k not in items or type(v) is not int or v < 1 for k, v in q.items()) \
                or sum(q.values()) > SLOTS:
            return None, "invalid"
    ts = parse_ts(raw["ts"])
    if ts > now + timedelta(minutes=5):
        return None, "future_dated"
    ca, cb = Counter(a["items"]), Counter(b["items"])
    na, nb = dict(ca - cb), dict(cb - ca)
    if not na or not nb:
        return None, "no_price_information"
    return {"id": raw["id"], "ts": ts, "region": raw.get("region", "global"),
            "users": (ua, ub), "a": na, "b": nb}, None


def _loop_trades(edges, start, goal, since):
    """Trade ids along a path start -> goal in one item's recent transfer graph, or None."""
    queue, seen = deque([(start, [])]), {start}
    while queue:
        node, path = queue.popleft()
        for nxt, ts, tid in edges.get(node, ()):
            if ts < since:
                continue
            if nxt == goal:
                return path + [tid]
            if nxt not in seen:
                seen.add(nxt)
                queue.append((nxt, path + [tid]))
    return None


def filter_trades(raw_trades, items, now):
    """Returns (accepted_trades, {trade_id: rejection_reason})."""
    rejected, parsed, ids = {}, [], set()
    for raw in raw_trades:
        try:
            t, why = _clean(raw, items, now)
        except (KeyError, TypeError, ValueError, AttributeError):
            t, why = None, "malformed"
        if t and t["id"] in ids:
            t, why = None, "duplicate_id"
        if t:
            ids.add(t["id"])
            parsed.append(t)
        else:
            key = str(raw.get("id")) if isinstance(raw, dict) else "?"
            rejected[f"{key}#{len(rejected)}"] = why

    history = defaultdict(deque)                        # user -> recent trade times
    edges = defaultdict(lambda: defaultdict(list))      # item -> giver -> [(receiver, ts, id)]
    received_perms, last_pair, kept = set(), {}, {}
    for t in sorted(parsed, key=lambda t: (t["ts"], str(t["id"]))):
        ua, ub = t["users"]
        moves = [(ua, ub, i) for i in t["a"]] + [(ub, ua, i) for i in t["b"]]

        over = False
        for u in t["users"]:
            q = history[u]
            while q and t["ts"] - q[0] >= TRADE_LIMIT_PERIOD:
                q.popleft()
            over |= len(q) >= TRADE_LIMIT
            q.append(t["ts"])
        if over:
            rejected[t["id"]] = "exceeds_game_trade_limit"
            continue
        # A received perm activates on the spot, so it cannot be traded onward.
        if any((giver, i) in received_perms for giver, _, i in moves if items[i]["kind"] == "perm"):
            rejected[t["id"]] = "impossible_perm_resale"
            continue

        loop = set()
        for giver, receiver, i in moves:
            path = _loop_trades(edges[i], receiver, giver, t["ts"] - PAIR_COOLDOWN)
            if path:
                loop.update(path)
        for giver, receiver, i in moves:
            edges[i][giver].append((receiver, t["ts"], t["id"]))
            if items[i]["kind"] == "perm":
                received_perms.add((receiver, i))
        if loop:
            for tid in loop | {t["id"]}:
                kept.pop(tid, None)
                rejected[tid] = "circular_trade"
            continue

        pair = frozenset(t["users"])
        cats = {items[i]["kind"] for i in (*t["a"], *t["b"])}
        if any(t["ts"] - last_pair[(pair, c)] < PAIR_COOLDOWN for c in cats if (pair, c) in last_pair):
            rejected[t["id"]] = "pair_cooldown"
            continue
        for c in cats:
            last_pair[(pair, c)] = t["ts"]
        kept[t["id"]] = t
    return list(kept.values()), rejected


# ---------------------------------------------------------------- 40% Beli rule
def beli_check(side_a, side_b, items):
    """'ok' | 'blocked' | 'unknown' (a side has no known Beli price)."""
    every = [items[i] for i in (*side_a, *side_b)]
    robux = any(x["kind"] in ("perm", "gamepass") for x in every)
    if any(x["beli"] is None for x in every):
        return "unknown"
    a, b = (sum(items[i]["beli"] * q for i, q in s.items()) for s in (side_a, side_b))
    gap = abs(a - b) / max(a, b)
    return "ok" if gap <= (BELI_GAP_ROBUX if robux else BELI_GAP) + 1e-9 else "blocked"


def filler_slots(trade, items):
    """Tier E items that were needed to make a physical-only trade legal: {(side, item)}."""
    out = set()
    if any(items[i]["kind"] != "physical" for i in (*trade["a"], *trade["b"])):
        return out
    for key, other in (("a", "b"), ("b", "a")):
        side = trade[key]
        core = {i: q for i, q in side.items() if items[i]["tier"] != "E"}
        if core and len(core) < len(side) and beli_check(side, trade[other], items) == "ok" \
                and beli_check(core, trade[other], items) == "blocked":
            out |= {(key, i) for i in side if i not in core}
    return out


# ---------------------------------------------------------------- solver
def solve_values(trades, weights, items, trusted, iterations=150):
    """Damped, Huber-reweighted Gauss-Newton on r = ln(sum side A) - ln(sum side B).

    Anchors are fixed at their Robux price (1 REU = 1 anchored Robux). Returns ({id: REU}, fillers),
    containing only items determined uniquely by trusted trades that agree with the solution.
    """
    anchors = {i: float(x["robux"]) for i, x in items.items() if x.get("anchor")}
    fillers = [filler_slots(t, items) for t in trades]
    priced = {i for t, f in zip(trades, fillers) for s in ("a", "b") for i in t[s] if (s, i) not in f}
    free = sorted(priced - set(anchors))
    col = {i: n for n, i in enumerate(free)}
    x = np.full(len(free), math.log(np.median(list(anchors.values())) / 10))
    if not free:
        return anchors, fillers

    def linearise(x):
        val = {**anchors, **{i: math.exp(x[n]) for i, n in col.items()}}
        J, r = np.zeros((len(trades), len(free))), np.zeros(len(trades))
        for k, (t, f) in enumerate(zip(trades, fillers)):
            tot = {s: sum(val.get(i, 0.0) * q for i, q in t[s].items()) for s in ("a", "b")}
            if min(tot.values()) <= 0:
                continue
            r[k] = math.log(tot["a"] / tot["b"])
            for s, sign in (("a", 1), ("b", -1)):
                for i, q in t[s].items():
                    if i in col and (s, i) not in f:     # a filler never learns from its padded trade
                        J[k, col[i]] += sign * val[i] * q / tot[s]
        return J, r

    for _ in range(iterations):
        J, r = linearise(x)
        huber = np.minimum(1.0, 0.25 / np.maximum(np.abs(r), 1e-9))
        sw = np.sqrt(np.asarray(weights) * huber)
        A = np.vstack([J * sw[:, None], 0.02 * np.eye(len(free))])
        rhs = np.concatenate([-r * sw, np.zeros(len(free))])
        step = np.clip(np.linalg.lstsq(A, rhs, rcond=None)[0], -1, 1)
        x = np.clip(x + step, -5, 20)
        if np.max(np.abs(step)) < 1e-7:
            break

    # Sybil or contradictory trades must not be what makes an item look determined.
    J, r = linearise(x)
    Jw = J * (np.asarray(trusted, dtype=bool) & (np.abs(r) <= 0.4))[:, None]
    _, s, vt = np.linalg.svd(Jw, full_matrices=True)
    null = vt[int((s > 1e-6 * max(s.max(initial=0), 1)).sum()):]
    values = dict(anchors)
    for i, n in col.items():
        if np.linalg.norm(null[:, n]) < 1e-5:
            values[i] = math.exp(x[n])
    return values, fillers


def weighted_median(vals, wts):
    order = np.argsort(vals)
    cum = np.cumsum(np.asarray(wts)[order])
    half = cum[-1] / 2
    k = int(np.searchsorted(cum, half - 1e-12))
    if abs(cum[k] - half) < 1e-12 and k + 1 < len(order):
        return float((vals[order[k]] + vals[order[k + 1]]) / 2)
    return float(vals[order[k]])


def price_items(trades, items, users, now):
    """Fair value per item: IQR rejection, 15% trim each tail, then weighted median."""
    trades = [t for t in trades if now - t["ts"] <= WINDOW]
    reps = [min(reputation(users.get(u)) for u in t["users"]) for t in trades]
    wts = [r * decay((now - t["ts"]).total_seconds() / 3600) for r, t in zip(reps, trades)]
    values, fillers = solve_values(trades, wts, items, [r == 1 for r in reps])

    samples = defaultdict(list)                          # item -> (implied, weight, reputation)
    for t, f, w, rep in zip(trades, fillers, wts, reps):
        for s, o in (("a", "b"), ("b", "a")):
            for i, q in t[s].items():
                others = [j for j in (*t[s], *t[o]) if j != i]
                if (s, i) in f or any(j not in values and not any((z, j) in f for z in "ab") for j in others):
                    continue
                other = sum(values.get(j, 0) * n for j, n in t[o].items())
                own = sum(values.get(j, 0) * n for j, n in t[s].items() if j != i)
                implied = (other - own) / q
                if implied > 0 and other > 0:
                    samples[i].append((implied, w * min(1.0, implied * q / other), rep))

    out = {}
    for i in items:
        if items[i].get("anchor"):
            out[i] = {"fair": values[i], "source": "robux_peg", "confidence": None,
                      "samples": len(samples[i]), "outliers": 0}
            continue
        rows = sorted(samples[i])
        outliers = 0
        if i in values and len(rows) >= 4:
            logs = np.log([r[0] for r in rows])
            q1, q3 = np.percentile(logs, [25, 75])
            pad = max(1.5 * (q3 - q1), 0.05)
            good = [r for r, v in zip(rows, logs) if q1 - pad <= v <= q3 + pad]
            outliers, rows = len(rows) - len(good), good
        cut = int(len(rows) * TRIM)
        core = rows[cut:len(rows) - cut] if cut else rows
        if i not in values or sum(r[2] == 1 for r in rows) < MIN_TRADES or sum(r[1] for r in core) <= 0:
            out[i] = {"fair": None, "source": "insufficient_data", "confidence": 0,
                      "samples": len(rows), "outliers": outliers}
            continue
        v = np.array([r[0] for r in core])
        spread = float(np.subtract(*np.percentile(np.log(v), [75, 25])))
        mass = sum(r[2] for r in rows)
        out[i] = {"fair": weighted_median(v, [r[1] for r in core]), "source": "settled_trades",
                  "confidence": round(100 * (1 - math.exp(-mass / 10)) / (1 + 3 * spread)),
                  "samples": len(rows), "outliers": outliers}
    return out


def quote_listings(listings, users, prices, now, max_age=timedelta(hours=72)):
    """Bid/ask and unique seller/buyer counts, from reputable accounts' global listings only."""
    stats = defaultdict(lambda: {"bid": None, "ask": None, "sellers": set(), "buyers": set()})

    def worth(bundle):
        if not bundle or any(prices.get(i, {}).get("fair") is None for i in bundle):
            return None
        return sum(prices[i]["fair"] * q for i, q in bundle.items())

    for l in listings:
        try:
            if not l.get("active", True) or l.get("region", "global") != "global" \
                    or reputation(users.get(l["user"])) < 1 or now - parse_ts(l["ts"]) > max_age:
                continue
            for side, who, key, pick, other in (("have", "sellers", "ask", min, "want"),
                                                ("want", "buyers", "bid", max, "have")):
                for i in l[side]:
                    stats[i][who].add(l["user"])
                if list(l[side].values()) == [1]:
                    i, v = next(iter(l[side])), worth(l[other])
                    if v is not None:
                        stats[i][key] = v if stats[i][key] is None else pick(stats[i][key], v)
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
    return stats


def build_trade(target, inventory, values, items, tolerance=0.05, top=3):
    """Offers of at most 4 slots from inventory that pass the Beli rule and are near the target's value."""
    goal = values.get(target)
    if not goal:
        return []
    pool = [i for i, q in inventory.items() if q > 0 and values.get(i) and i != target]
    found = []
    for size in range(1, SLOTS + 1):
        for combo in combinations_with_replacement(pool, size):
            offer = Counter(combo)
            if any(n > inventory[i] for i, n in offer.items()):
                continue
            total = sum(values[i] * n for i, n in offer.items())
            diff, check = total / goal - 1, beli_check(offer, {target: 1}, items)
            if abs(diff) <= tolerance and check != "blocked":
                found.append({"offer": dict(offer), "diff_pct": round(100 * diff, 1), "beli": check})
    found.sort(key=lambda r: (r["beli"] != "ok", abs(r["diff_pct"]), sum(r["offer"].values())))
    return found[:top]
