"""Loss reviews, daily scorecard, PERFORMANCE/report.md and PERFORMANCE/status.json.
CLI: python reports.py daily   (scorecard + performance report + status.json)"""
import os, sys, json, csv
from datetime import datetime
import pandas as pd
from common import P, ET, AZ, now_az, iso, jlines, jdump, load_limits
import ledger

def _closed(include_test=False):
    rows = jlines(ledger.CLOSED) + jlines(os.path.join(ledger.LEDGER, "spread_trades.jsonl"))   # spreads: engine/spreads.py
    rows.sort(key=lambda r: r.get("exit_time", ""))
    return [r for r in rows if include_test or not r.get("test")]

def loss_review(t):
    """Auto post-mortem for a losing trade (LOSS_REVIEWS/). Handles both single-leg options and credit spreads."""
    L, prof = load_limits()
    if t.get("asset_type") == "spread":
        held = (datetime.fromisoformat(t["exit_time"]) - datetime.fromisoformat(t["entry_time"])).total_seconds() / 60
        reason = str(t.get("exit_reason") or "")
        in_legs, out_legs = t.get("legs") or [], t.get("exit_legs") or []
        spr_in = round(sum(max(0.0, float(l.get("ask") or 0) - float(l.get("bid") or 0)) for l in in_legs), 2)
        spr_out = round(sum(max(0.0, float(l.get("ask") or 0) - float(l.get("bid") or 0)) for l in out_legs), 2)
        in_ages = [round(float(l["age_s"]), 1) for l in in_legs if l.get("age_s") is not None]
        out_ages = [round(float(l["age_s"]), 1) for l in out_legs if l.get("age_s") is not None]
        src = (in_legs[0].get("source") if in_legs else None) or "n/a"
        fixes = []
        if "stop" in reason and held <= 5: fixes.append(("stopped-fast", "Stopped within 5 minutes: short strike was pressured immediately; check entry momentum / expected-move distance."))
        elif "stop" in reason: fixes.append(("stop-hit", "2x credit stop worked as designed; review short strike distance vs realized move and intraday VIX."))
        if "end-of-day" in reason or "1:55" in reason: fixes.append(("eod-close", "Closed at end-of-day flatten window before hitting TP or stop; review late-day entry timing."))
        if "KILL" in reason: fixes.append(("kill-switch", "Closed by the kill switch: daily loss stop worked; review earlier losses that day."))
        if t.get("assignment_flag"): fixes.append(("itm-assignment-risk", "Short leg went ITM during the hold (early-assignment risk note); review expected-move buffer."))
        if "no live quote" in reason: fixes.append(("no-live-exit-quote", "Closed at last mark with no live exit quote; check data feed stability."))
        if not fixes: fixes.append(("thesis-wrong", "Spread failed normally within defined risk; count toward the strategy's 20-trade expectancy."))
        day = t["exit_time"][:10]; f = P("LOSS_REVIEWS", f"{day}_{t['id']}.md")
        with open(f, "w") as fh:
            fh.write(f"# Loss review {t['id']} ({t['strategy']} / {t.get('structure', 'spread')}){' TEST' if t.get('test') else ''}\n\n"
                     f"- Spread: {t['symbol']} x{t['qty']} (width {t.get('width')}, credit {t.get('credit', 0):.2f})\n"
                     f"- Entry {t['entry_time']} @ credit {t.get('credit', 0):.2f} (shorts at bid, longs at ask). Leg ages {in_ages or 'n/a'}s, source {src}\n"
                     f"- Exit {t['exit_time']} @ cost {t.get('exit_cost', 0):.2f} (shorts at ask, longs at bid). Leg ages {out_ages or 'n/a'}s. Reason: {reason}\n"
                     f"- Held {held:.0f} min. P&L ${t['pnl']:+.2f} ({t.get('r_multiple')}R) on max loss ${t.get('max_loss_usd', t.get('risk_usd', 0)):.2f}; fees ${t.get('fees_total', 0):.2f}\n"
                     f"- Combined leg spreads: entry {spr_in:.2f}, exit {spr_out:.2f}\n"
                     f"- Rules followed: limits {t.get('limits_check')}, TP cost {t.get('tp_cost')}, stop cost {t.get('stop_cost')}, max loss within cap at entry\n"
                     f"- Fix tags: {', '.join(k for k, _ in fixes)}\n- Concrete fix: {fixes[0][1]}\n")
            for k, v in fixes[1:]: fh.write(f"- Also: {v}\n")
        with open(P("LOSS_REVIEWS", "index.jsonl"), "a") as fh:
            fh.write(json.dumps({"id": t["id"], "date": day, "strategy": t["strategy"], "structure": t.get("structure"), "pnl": t["pnl"], "tags": [k for k, _ in fixes], "test": t.get("test", False)}) + "\n")
        return f
    eq_, xq = t.get("entry_quote", {}), t.get("exit_quote", {})
    spread_in = (eq_.get("ask", 0) - eq_.get("bid", 0)); spread_out = (xq.get("ask", 0) - xq.get("bid", 0))
    held = (datetime.fromisoformat(t["exit_time"]) - datetime.fromisoformat(t["entry_time"])).total_seconds() / 60
    fixes = []
    if "gap" in t["exit_reason"] or (t.get("exit_price", 0) < t.get("stop", 0) - 0.02): fixes.append(("gap-through-stop", "Bid gapped through the premium stop: prefer strikes closer to ATM (less gamma per dollar) or cut size one contract."))
    if "stop" in t["exit_reason"] and held <= 5: fixes.append(("stopped-fast", "Stopped within 5 minutes: entry was extended; require the signal bar to close within 0.15% of the trigger level."))
    if "time stop" in t["exit_reason"]: fixes.append(("no-follow-through", "Time stop: momentum did not follow through; test a 30-minute time stop for this strategy."))
    if eq_.get("ask") and spread_in / eq_["ask"] > 0.10: fixes.append(("wide-spread", f"Entry spread {spread_in:.2f} was over 10% of the ask: add a max-spread filter of 10%."))
    if t.get("window") == "midday": fixes.append(("midday", f"Midday trade allowed by filter '{t.get('filter')}': lab to check whether this filter is worth keeping."))
    if "KILL" in t["exit_reason"]: fixes.append(("kill-switch", "Closed by the kill switch: daily loss stop worked; review the earlier losses that day."))
    if not fixes: fixes.append(("thesis-wrong", "Setup triggered and failed normally; no rule broken. Count toward the strategy's 20-trade expectancy."))
    day = t["exit_time"][:10]; f = P("LOSS_REVIEWS", f"{day}_{t['id']}.md")
    with open(f, "w") as fh:
        fh.write(f"# Loss review {t['id']} ({t['strategy']}){' TEST' if t.get('test') else ''}\n\n"
                 f"- Contract: {t['symbol']} x{t['qty']}, {t.get('window')} window{', filter: ' + str(t.get('filter')) if t.get('filter') else ''}\n"
                 f"- Entry reason: {t.get('reason')}\n- Entry {t['entry_time']} @ {t['entry_price']:.2f} (ask). Quote age {eq_.get('age_s', 'n/a')}s, source {eq_.get('source')}\n"
                 f"- Exit {t['exit_time']} @ {t['exit_price']:.2f} (bid). Quote age {xq.get('age_s', 'n/a')}s. What invalidated it: {t['exit_reason']}\n"
                 f"- Held {held:.0f} min. P&L ${t['pnl']:+.2f} ({t.get('r_multiple')}R) on risk ${t['risk_usd']:.2f}; fees ${t.get('fees_total', 0):.2f}\n"
                 f"- Slippage: paid entry spread {spread_in:.2f}, exit spread {spread_out:.2f} (buy at ask, sell at bid)\n"
                 f"- Rules followed: limits {t.get('limits_check')}, stop {t['stop']}, target {t.get('target')}, risk within cap at entry\n"
                 f"- Fix tags: {', '.join(k for k, _ in fixes)}\n- Concrete fix: {fixes[0][1]}\n")
        for k, v in fixes[1:]: fh.write(f"- Also: {v}\n")
    with open(P("LOSS_REVIEWS", "index.jsonl"), "a") as fh:
        fh.write(json.dumps({"id": t["id"], "date": day, "strategy": t["strategy"], "pnl": t["pnl"], "tags": [k for k, _ in fixes], "test": t.get("test", False)}) + "\n")
    return f

def stats(rows):
    if not rows: return {"n": 0, "win_rate": 0, "avg_win": 0, "avg_loss": 0, "expectancy": 0, "pnl": 0, "avg_R": 0}
    df = pd.DataFrame(rows); w = df[df.pnl > 0]; l = df[df.pnl <= 0]
    return {"n": len(df), "win_rate": round(len(w) / len(df), 3), "avg_win": round(w.pnl.mean(), 2) if len(w) else 0,
            "avg_loss": round(l.pnl.mean(), 2) if len(l) else 0, "expectancy": round(df.pnl.mean(), 2), "pnl": round(df.pnl.sum(), 2),
            "avg_R": round(df.r_multiple.dropna().mean(), 2) if df.r_multiple.notna().any() else 0}

def table(by):
    out = "| Strategy | Trades | Win rate | Avg R | Avg win | Avg loss | Expectancy | P&L |\n|---|---|---|---|---|---|---|---|\n"
    for k, s in by.items():
        out += f"| {k} | {s['n']} | {s['win_rate']:.0%} | {s['avg_R']:+.2f} | ${s['avg_win']:.2f} | ${s['avg_loss']:.2f} | ${s['expectancy']:+.2f} | ${s['pnl']:+.2f} |\n"
    return out

def scorecard(day=None, include_test=False):
    day = day or now_az().astimezone(ET).date().isoformat()
    etd = lambda x: datetime.fromisoformat(x).astimezone(ET).date().isoformat()
    rows = [r for r in _closed(include_test) if etd(r["exit_time"]) == day]
    by = {}
    for r in rows: by.setdefault(r["strategy"], []).append(r)
    by = {k: stats(v) for k, v in by.items()}
    skips = [x for x in jlines(P("SKIPPED_TRADES", "skipped.jsonl")) if etd(x["time"]) == day and (include_test or not x.get("test"))]
    f = P("DAILY_REPORTS", f"{day}-scorecard.md")
    with open(f, "w") as fh:
        fh.write(f"# Strategy scorecard {day} (paper)\n\n{table(by) if by else 'No closed paper trades today.'}\n\nSkipped candidates today: {len(skips)} (see SKIPPED_TRADES/{day}.md)\n")
    return f

def equity_curve():
    if not os.path.exists(ledger.EQUITY): return pd.DataFrame()
    df = pd.read_csv(ledger.EQUITY); df["t"] = pd.to_datetime(df.time_az, utc=True).dt.tz_convert(AZ)
    return df

def status():
    L, prof = load_limits(); s = ledger.load(); eq = round(ledger.equity(s), 2)
    st = {"equity": eq, "starting_equity": s["starting_equity"], "goal": prof.get("goal_equity") or 10000, "goal_reached": bool(s.get("goal_reached") or eq >= (prof.get("goal_equity") or 1e18)),
          "busted": bool(s.get("busted")), "kill_active": bool(s["kill"].get("active")), "open_positions": len(s["positions"]),
          "profile": s["profile"], "broker": "local_ledger", "live_trading_enabled": False, "last_updated": iso()}
    jdump(P("PERFORMANCE", "status.json"), st); return st

def performance_report():
    L, prof = load_limits(); s = ledger.load(); rows = _closed(); st = status()
    eqc = equity_curve(); daily = pd.DataFrame()
    if not eqc.empty:
        eqc["d"] = eqc.t.dt.date; daily = eqc.groupby("d").equity.last()
    peak = dd = 0.0
    for v in (daily.values if len(daily) else []):
        peak = max(peak, v); dd = max(dd, (peak - v) / peak if peak else 0)
    allst = stats(rows); by = {}
    for r in rows: by.setdefault(r["strategy"], []).append(r)
    by = {k: stats(v) for k, v in by.items()}
    mid = [r for r in rows if r.get("window") == "midday"]; midf = {}
    for r in mid: midf.setdefault(str(r.get("filter", "")).split(":")[0], []).append(r)
    losses = [r for r in rows if r["pnl"] < 0]
    tags = {}
    for x in jlines(P("LOSS_REVIEWS", "index.jsonl")):
        if not x.get("test"):
            for t in x["tags"]: tags[t] = tags.get(t, 0) + 1
    changes = open(P("STRATEGY_LAB", "changelog.md")).read().splitlines()[-15:] if os.path.exists(P("STRATEGY_LAB", "changelog.md")) else []
    act = json.load(open(P("STRATEGY_LAB", "active.json"))) if os.path.exists(P("STRATEGY_LAB", "active.json")) else {"strategies": {}}
    ret = (st["equity"] / s["starting_equity"] - 1) if s["starting_equity"] else 0
    md = [f"# Grok Trading Desk: $200 to $10k paper challenge, performance report", f"Generated {now_az():%a %b %d, %Y %I:%M %p} AZ. Paper only; local ledger; real money disabled.\n",
          f"**Equity ${st['equity']:,.2f}** (start ${s['starting_equity']:,.2f}, return {ret:+.1%}). Goal ${st['goal']:,.0f}: {'REACHED' if st['goal_reached'] else f'{st['equity'] / st['goal']:.1%} of the way'}. "
          f"Busted: {'YES' if st['busted'] else 'no'}. Kill switch: {'ACTIVE' if st['kill_active'] else 'off'}. Max drawdown (daily closes): {dd:.1%}.\n",
          "## Overall", f"Trades {allst['n']}, win rate {allst['win_rate']:.0%}, avg win ${allst['avg_win']:.2f}, avg loss ${allst['avg_loss']:.2f}, expectancy ${allst['expectancy']:+.2f}/trade, avg {allst['avg_R']:+.2f}R, net P&L ${allst['pnl']:+.2f}.\n",
          "## Equity curve (end of day)", "| Date | Equity |", "|---|---|"] + [f"| {d} | ${v:,.2f} |" for d, v in (daily.items() if len(daily) else [])] + [
          "", "## Per strategy", table(by) if by else "No closed trades yet.", "",
          "## Midday trades by filter", (table({k: stats(v) for k, v in midf.items()}) if midf else "No midday trades yet."), "",
          "## Active strategies", "\n".join(f"- {k}: {v['status']} ({v['reason']}); windows {v.get('windows')}{' + midday (filtered)' if v.get('midday') else ''}" for k, v in act["strategies"].items()), "",
          "## Losing trades", (f"{len(losses)} losing trades. Most common post-mortem tags: " + ", ".join(f"{k} ({v})" for k, v in sorted(tags.items(), key=lambda x: -x[1]))) if losses else "No losing trades yet.",
          ] + [f"- {r['exit_time'][:16]} {r['strategy']} {r['symbol']} ${r['pnl']:+.2f}: {r['exit_reason']}" for r in losses[-10:]] + [
          "", "## Changes made (STRATEGY_LAB/changelog.md, latest)"] + (changes or ["None yet."])
    open(P("PERFORMANCE", "report.md"), "w").write("\n".join(md) + "\n")
    if st["goal_reached"] and not os.path.exists(P("PERFORMANCE", "GOAL_REACHED.md")):
        open(P("PERFORMANCE", "GOAL_REACHED.md"), "w").write(f"Goal reached {iso()} with equity ${st['equity']:,.2f}. Full report: PERFORMANCE/report.md\n")
    return P("PERFORMANCE", "report.md")

if __name__ == "__main__":
    if (sys.argv[1] if len(sys.argv) > 1 else "daily") == "daily":
        print(scorecard()); print(performance_report()); print(status())
