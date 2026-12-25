"""Orchestrator: read data/, write market_data.json and history.csv."""
import argparse, csv, io, json, os
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

import predictor
import solver

FIELDS = ["date", "item", "open", "high", "low", "close", "volume", "bid", "ask", "sellers"]


def load_json(path, default=None):
    # A corrupt file must fail the run; only a missing one falls back to the default.
    if default is not None and not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def write(path, text):
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def run(data_dir, now):
    data = Path(data_dir)
    items = {x["id"]: x for x in load_json(data / "items_master.json")["items"]}
    feed = load_json(data / "discord_trades.json", {})
    signals = load_json(data / "signals.json", {})
    users, today = feed.get("users", {}), now.date()

    trades, rejected = solver.filter_trades(feed.get("trades", []), items, now)
    glob = [t for t in trades if t["region"] == "global"]
    prices = solver.price_items(glob, items, users, now)
    regional = solver.price_items([t for t in trades if t["region"] != "global"], items, users, now)
    quotes = solver.quote_listings(feed.get("listings", []), users, prices, now)

    rows = {}
    path = data / "history.csv"
    if path.exists():
        with path.open(newline="", encoding="utf-8") as fh:
            rows = {(r["date"], r["item"]): r for r in csv.DictReader(fh)}
    day = today.isoformat()
    for i, p in prices.items():
        traded = [t for t in glob if i in t["a"] or i in t["b"]]
        volume = sum(t["ts"].date() == today for t in traded)
        # Pegged anchors are always recorded; others need a trade-derived price.
        if p["fair"] is None:
            continue
        v, old = round(p["fair"], 4), rows.get((day, i))
        q = quotes.get(i, {})
        rows[(day, i)] = {
            "date": day, "item": i, "open": old["open"] if old else v,
            "high": max(v, float(old["high"])) if old else v,
            "low": min(v, float(old["low"])) if old else v, "close": v, "volume": volume,
            "bid": q.get("bid") or "", "ask": q.get("ask") or "", "sellers": len(q.get("sellers", ()))}

    history = {(date.fromisoformat(d), i): float(r["close"]) for (d, i), r in rows.items()}
    then = (today - timedelta(days=2)).isoformat()
    why = Counter(rejected.values())
    out = {}
    for i, meta in items.items():
        p, q = prices[i], quotes.get(i, {})
        prior = rows.get((then, i), {}).get("sellers")
        flags = predictor.flags_for(i, items, history, quotes, int(prior or 0), signals, today)
        mine = [t for t in glob if i in t["a"] or i in t["b"]]
        out[i] = {
            "name": meta["name"], "kind": meta["kind"], "tier": meta["tier"], **p,
            "bid": q.get("bid"), "ask": q.get("ask"),
            "trades_24h": sum(now - t["ts"] <= timedelta(hours=24) for t in mine),
            "trades_7d": sum(now - t["ts"] <= timedelta(days=7) for t in mine),
            "regional_fair": regional[i]["fair"] if not meta.get("anchor") else None,
            "flags": [{"code": f, "text": predictor.TEXT[f]} for f in flags],
            "forecast": predictor.forecast(i, items, history, flags, today),
        }

    buf = io.StringIO()
    w = csv.DictWriter(buf, FIELDS, lineterminator="\n")
    w.writeheader()
    w.writerows(rows[k] for k in sorted(rows))
    write(path, buf.getvalue())
    market = {"generated_at": now.isoformat(), "unit": "REU",
              "audit": {"accepted_trades": len(trades), "rejected": dict(why)},
              "market": predictor.market_signals(history, today), "items": out}
    write(data / "market_data.json", json.dumps(market, indent=1, allow_nan=False) + "\n")
    return market


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=Path(__file__).resolve().parent.parent / "data")
    ap.add_argument("--now", help="ISO timestamp, for testing")
    args = ap.parse_args()
    now = solver.parse_ts(args.now) if args.now else solver.datetime.now(solver.timezone.utc)
    m = run(args.data, now)
    priced = sum(x["source"] == "settled_trades" for x in m["items"].values())
    print(f"accepted={m['audit']['accepted_trades']} rejected={m['audit']['rejected']} trade_priced={priced}")
