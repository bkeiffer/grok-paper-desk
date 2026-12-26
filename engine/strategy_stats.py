#!/usr/bin/env python3
"""Per-strategy stats (options-income guide rules 05, 14, 15, 20). PAPER ONLY, read-only on the ledger.
Reads PAPER_LEDGER/closed_trades.jsonl (paper fills) and STRATEGY_LAB/premium_shadow.jsonl + shadow_signals.jsonl (shadow).
Writes PERFORMANCE/strategy_stats.md and .json. Usage: strategy_stats.py
Per strategy: n, win rate, 95% Wilson score range, avg win, avg loss, EV per trade, half-Kelly (reference only,
never sizing), longest losing streak, and the streak-safe max loss (daily max / 5)."""
import os, json, math
from collections import defaultdict
from common import P, now_az, load_limits
import ledger

def stats(pnls):
    n = len(pnls)
    if not n: return {"n": 0}
    wins = [x for x in pnls if x > 0]; losses = [-x for x in pnls if x <= 0]
    p = len(wins) / n
    z = 1.95996
    denom = 1 + z * z / n
    center = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt((p * (1 - p) + z * z / (4 * n)) / n) / denom
    ci_lo, ci_hi = max(0.0, center - half), min(1.0, center + half)
    aw = sum(wins) / len(wins) if wins else 0.0
    al = sum(losses) / len(losses) if losses else 0.0
    ev = sum(pnls) / n
    b = (aw / al) if al > 0 else None
    kelly = (p - (1 - p) / b) if b else None
    streak = cur = 0
    for x in pnls:
        cur = cur + 1 if x <= 0 else 0; streak = max(streak, cur)
    return {"n": n, "win_rate": round(p, 3), "win_rate_95": [round(ci_lo, 3), round(ci_hi, 3)],
            "avg_win": round(aw, 2), "avg_loss": round(al, 2), "ev_per_trade": round(ev, 2),
            "half_kelly_reference_only": round(kelly / 2, 3) if kelly is not None else None, "longest_losing_streak": streak,
            "trust": "low (n < 100)" if n < 100 else "ok"}

def jl(path):
    if not os.path.exists(path): return []
    out = []
    for l in open(path):
        try: out.append(json.loads(l))
        except Exception: pass
    return out

def main():
    L, prof = load_limits()
    s = ledger.load(); eq = ledger.equity(s)
    base = (s.get("day") or {}).get("start_equity") or eq
    daily_max = round(prof["daily_loss_stop_pct"] * base, 2)
    groups = defaultdict(list)
    for t in jl(P("PAPER_LEDGER", "closed_trades.jsonl")):
        if t.get("test"): continue
        groups["paper: " + str(t.get("strategy"))].append(float(t.get("pnl") or 0))
    for t in jl(P("PAPER_LEDGER", "spread_trades.jsonl")):
        if t.get("test"): continue
        groups["paper: premium-credit-spreads/" + str(t.get("structure"))].append(float(t.get("pnl") or 0))
    for t in jl(P("STRATEGY_LAB", "premium_shadow.jsonl")):
        if t.get("kind") == "entry" and t.get("status") == "closed" and t.get("would_trade"):
            groups["shadow: " + str(t.get("strategy"))].append(float(t.get("pnl_usd") or 0))
    res = {k: stats(v) for k, v in sorted(groups.items())}
    prem = jl(P("STRATEGY_LAB", "premium_shadow.jsonl"))
    entries = [x for x in prem if x.get("kind") == "entry"]
    summary = {"generated": now_az().isoformat(timespec="seconds"), "equity": round(eq, 2), "daily_hard_max_usd": daily_max,
               "streak5_safe_max_loss_per_trade_usd": round(daily_max / 5, 2), "per_trade_max_loss_usd": daily_max,
               "premium_shadow_entries": len(entries), "premium_shadow_would_trade": sum(1 for x in entries if x.get("would_trade")),
               "premium_shadow_closed": sum(1 for x in entries if x.get("status") == "closed"), "strategies": res}
    os.makedirs(P("PERFORMANCE"), exist_ok=True)
    json.dump(summary, open(P("PERFORMANCE", "strategy_stats.json"), "w"), indent=2)
    lines = ["# Strategy stats", "", "Generated %s AZ. Equity $%.2f. Daily hard max $%.2f. Per-trade max loss $%.2f. "
             "Streak-safe size (5 losses in a row <= daily max): $%.2f per trade." % (now_az().strftime("%Y-%m-%d %H:%M"), eq, daily_max, daily_max, daily_max / 5),
             "", "Half-Kelly is shown for reference only and is never used for sizing. Win rates with n < 100 are not trustworthy.", "",
             "Premium shadow: %d hypothetical spreads logged, %d would have passed max-loss + EV checks, %d closed." % (
                 summary["premium_shadow_entries"], summary["premium_shadow_would_trade"], summary["premium_shadow_closed"]), "",
             "| strategy | n | win rate | 95% range | avg win | avg loss | EV/trade | half-Kelly (ref) | worst losing streak |",
             "|---|---|---|---|---|---|---|---|---|"]
    for k, v in res.items():
        if not v["n"]: continue
        lines.append("| %s | %d | %.0f%% | %.0f-%.0f%% | $%.2f | $%.2f | $%+.2f | %s | %d |" % (
            k, v["n"], 100 * v["win_rate"], 100 * v["win_rate_95"][0], 100 * v["win_rate_95"][1], v["avg_win"], v["avg_loss"],
            v["ev_per_trade"], "-" if v["half_kelly_reference_only"] is None else "%.1f%%" % (100 * v["half_kelly_reference_only"]),
            v["longest_losing_streak"]))
    if not res: lines.append("| (no closed trades yet) | 0 | | | | | | | |")
    open(P("PERFORMANCE", "strategy_stats.md"), "w").write("\n".join(lines) + "\n")
    print(json.dumps(summary))

if __name__ == "__main__": main()
