#!/usr/bin/env python3
"""RISK guard (daily, after the close). PAPER ONLY. Can only TIGHTEN or PAUSE; never loosens, never edits limits.json.
Checks: drawdown from peak equity, daily loss vs the daily stop, consecutive-loss streak, paper-only flags.
Actions (all additive): write GROK_TRADING_DESK/PAUSE (auto-expiring entry pause the engine honors; open positions are still managed)
or GROK_TRADING_DESK/KILL (manual-clear; only for live-flag violations or a drawdown at/over the kill threshold).
Existing files are backed up to PAPER_LEDGER/archive/ before being changed, and a pause is only ever EXTENDED, never shortened.
Usage: risk_guard.py [--dry-run]. Always exits 0; prints one JSON summary."""
import os, sys, json, csv
from datetime import datetime, timedelta
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lib

TRACKED = ["max_risk_per_trade_pct", "max_risk_per_trade_usd", "premium_stop_pct", "daily_loss_stop_pct", "daily_loss_stop_usd", "time_stop_minutes", "bust_equity_usd"]
# direction: True = a higher value is looser (more risk)
HIGHER_IS_LOOSER = {"max_risk_per_trade_pct": True, "max_risk_per_trade_usd": True, "premium_stop_pct": True, "daily_loss_stop_pct": True,
                    "daily_loss_stop_usd": True, "time_stop_minutes": True, "bust_equity_usd": False}

def main():
    ap = lib.common_args("RISK guard"); a = ap.parse_args()
    ctx = lib.Ctx(a.desk_root, a.now, a.dry_run, "RISK (desk_checks/risk_guard)")
    C = lib.config(ctx, "risk_guard"); L, prof = lib.limits(ctx)
    st = lib.load_state(ctx); rg = st.setdefault("risk_guard", {})
    notes, actions, problems = [], [], []

    # latest completed session -> base date for pauses
    now = ctx.now; d = now.astimezone(lib.ET).date(); latest = None
    for _ in range(12):
        b = lib.session_bounds_az(d)
        if b and now >= b[1]: latest = d; break
        d -= timedelta(days=1)
    base_date = latest or now.astimezone(lib.ET).date()

    with lib.ledger_lock(ctx):
        state = lib.jload(ctx.P("PAPER_LEDGER", "state.json"), {}) or {}
        closed = [c for c in lib.jlines(ctx.P("PAPER_LEDGER", "closed_trades.jsonl")) + lib.jlines(ctx.P("PAPER_LEDGER", "spread_trades.jsonl")) if "_corrupt_line" not in c and not c.get("test")]
        eqrows = []
        p = ctx.P("PAPER_LEDGER", "equity_log.csv")
        if os.path.exists(p): eqrows = list(csv.DictReader(open(p)))
    closed.sort(key=lambda c: c["exit_time"])
    start = state.get("starting_equity", prof["starting_equity"])
    mult = lambda p: 100 if p["asset_type"] == "option" else 1
    pv = lambda p: (-min(float(p.get("last_close_cost", p.get("credit", 0.0))), float(p.get("width", 1e9))) * 100 * p["qty"]) if p.get("asset_type") == "spread" else p.get("last_bid", p["entry_price"]) * p["qty"] * mult(p)
    eq = state.get("cash", start) + sum(pv(p) for p in state.get("positions", []))

    def set_pause(sessions, reason, kind):
        until = lib.add_trading_days(base_date, sessions).isoformat(); cur = lib.pause_info(ctx)
        if cur and cur.get("until_date", "") >= until: notes.append(f"pause already covers through {cur['until_date']} (not shortened)"); return False
        rec = {"since": ctx.now.isoformat(timespec="seconds"), "until_date": until, "sessions": sessions, "kind": kind, "reason": reason, "by": "risk_guard",
               "note": "Entries blocked through until_date (ET session date). Open positions still managed. Expires automatically; delete the file to resume sooner."}
        bk = None
        if not ctx.dry:
            bk = lib.backup(ctx, lib.pause_file(ctx), "pause"); lib.jdump(lib.pause_file(ctx), rec)
        actions.append(f"PAUSE entries through {until} ({sessions} session{'s' if sessions != 1 else ''}): {reason}" + (f" [previous PAUSE backed up: {os.path.basename(bk)}]" if bk else ""))
        return True

    def set_kill(reason):
        kf = lib.kill_file(ctx)
        if os.path.exists(kf): notes.append("KILL already present"); return False
        if not ctx.dry:
            with open(kf, "w") as fh: fh.write(f"RISK guard: {reason}\n")
            with open(ctx.P("KILL_REASON.md"), "w") as fh:
                fh.write(f"# KILL created by RISK guard desk check\nTime: {ctx.now.isoformat(timespec='seconds')}\n\nReason: {reason}\n\n## How to resume\nThis needs a human decision. Delete GROK_TRADING_DESK/KILL (and KILL_REASON.md) to allow trading again.\n")
        actions.append(f"KILL created: {reason}"); return True

    # 1. paper-only flags
    if not lib.paper_ok(L):
        problems.append("limits.json is not paper-only (mode/live_trading_enabled)")
        if C["kill_on_live_flag"]: set_kill("limits.json is not paper mode / live_trading_enabled is not false")

    # 2. limits drift (information only; we never revert or edit)
    snap = {k: prof.get(k) for k in TRACKED}; prev = rg.get("limits_snapshot")
    loosened = []; tightened = []
    if prev:
        for k in TRACKED:
            o, n = prev.get(k), snap.get(k)
            if o == n: continue
            if o is None or n is None: loosened.append(f"{k}: {o} -> {n}") if (n is None and HIGHER_IS_LOOSER[k] and o is not None) else tightened.append(f"{k}: {o} -> {n}"); continue
            (loosened if (n > o) == HIGHER_IS_LOOSER[k] else tightened).append(f"{k}: {o} -> {n}")
    if loosened: notes.append("limits.json was LOOSENED since last check (made outside this guard; not touched): " + "; ".join(loosened))
    if tightened: notes.append("limits.json was tightened since last check: " + "; ".join(tightened))

    # 3. losing streak (counted only after the last pause trigger so one streak triggers once)
    base_t = rg.get("streak_base_exit_time", "")
    fresh = [c for c in closed if c["exit_time"] > base_t]
    streak = 0
    for c in reversed(fresh):
        if c["pnl"] < -C["min_loss_usd_to_count"] and c["pnl"] < 0: streak += 1
        else: break
    wins_since = any(c["pnl"] > 0 for c in fresh)
    if wins_since: rg["pauses_since_win"] = 0
    esc = rg.get("pauses_since_win", 0)
    if streak >= C["consecutive_losses_pause"]:
        sessions = min(C["pause_sessions_max"], C["pause_sessions_base"] + esc)
        if set_pause(sessions, f"{streak} consecutive losing trades (threshold {C['consecutive_losses_pause']}); pause #{esc + 1} since last win", "loss-streak"):
            problems.append(f"{streak} consecutive losses")
            if not ctx.dry: rg["streak_base_exit_time"] = fresh[-1]["exit_time"]; rg["pauses_since_win"] = esc + 1

    # 4. drawdown from peak
    peak = max([start] + [float(r["equity"]) for r in eqrows if r.get("equity") and "test" not in (r.get("note") or "")] + [eq])
    dd = (peak - eq) / peak if peak > 0 else 0.0
    if rg.get("dd_peak") is not None and peak > rg["dd_peak"] + 1e-9: rg.pop("dd_trigger_equity", None)  # new high water mark: re-arm
    if not ctx.dry: rg["dd_peak"] = round(peak, 2)
    trig = rg.get("dd_trigger_equity")
    if dd >= C["drawdown_kill_pct"]:
        if set_kill(f"drawdown {dd:.0%} from peak ${peak:.2f} to ${eq:.2f} (kill at {C['drawdown_kill_pct']:.0%})"): problems.append(f"drawdown {dd:.0%} (kill)")
    elif dd >= C["drawdown_pause_pct"] and (trig is None or eq < trig * 0.90):
        if set_pause(C["drawdown_pause_sessions"], f"drawdown {dd:.0%} from peak ${peak:.2f} to ${eq:.2f} (pause at {C['drawdown_pause_pct']:.0%})", "drawdown"):
            problems.append(f"drawdown {dd:.0%} (pause)")
            if not ctx.dry: rg["dd_trigger_equity"] = round(eq, 2)

    # 5. daily loss vs daily stop (latest completed session)
    day_loss = day_stop = None
    if latest:
        rows = [c for c in closed if lib.et_of(c["exit_time"]).date() == latest]
        day_loss = round(sum(c["pnl"] for c in rows), 2)
        sd = state.get("day") or {}
        base_eq = sd.get("start_equity") if sd.get("date") == latest.isoformat() else None
        if base_eq is None and rows: base_eq = eq - day_loss
        if base_eq:
            day_stop = round(min([x for x in (prof.get("daily_loss_stop_usd"), (prof.get("daily_loss_stop_pct") or 0) * base_eq) if x]), 2)
            if day_loss <= -day_stop:
                if day_loss < -day_stop * (1 + C["daily_loss_breach_tolerance_pct"]):
                    if set_pause(C["daily_loss_breach_pause_sessions"], f"daily loss ${day_loss:.2f} breached the -${day_stop:.2f} daily stop by more than {C['daily_loss_breach_tolerance_pct']:.0%}", "daily-breach"):
                        problems.append(f"daily stop breached (${day_loss:.2f} vs -${day_stop:.2f})")
                else: notes.append(f"daily loss stop hit on {latest} (${day_loss:.2f} vs -${day_stop:.2f}); engine handled it")

    pa = lib.pause_active(ctx); pinfo = lib.pause_info(ctx)
    if not ctx.dry:
        rg["limits_snapshot"] = snap; rg["last_run"] = ctx.now.isoformat(timespec="seconds"); lib.save_state(ctx, st)
    summary = {"equity": round(eq, 2), "peak_equity": round(peak, 2), "drawdown_pct": round(dd, 4), "loss_streak": streak, "pauses_since_win": rg.get("pauses_since_win", 0),
               "day_pnl_latest_session": day_loss, "daily_stop_usd": day_stop, "closed_trades": len(closed),
               "paused_now": bool(pa) and bool(pinfo), "pause": pinfo, "kill_file": os.path.exists(lib.kill_file(ctx)),
               "actions": actions, "notes": notes, "problems": problems, "limits_loosened_externally": loosened}
    summary["alert"] = bool(actions or problems)
    summary["headline"] = (f"RISK: {actions[0]}" if actions else f"RISK: {problems[0]}" if problems else
                           f"RISK: ok (equity ${eq:.2f}, drawdown {dd:.0%}, loss streak {streak}" + (f", paused through {pinfo['until_date']}" if pa and pinfo else "") + ")")
    atxt = (f"Daily guard: equity ${eq:.2f} (peak ${peak:.2f}, drawdown {dd:.1%}), loss streak {streak}, day P&L {day_loss}. "
            + (" ACTIONS: " + " | ".join(actions) if actions else "No action; limits unchanged (this guard never loosens or edits limits.json).")
            + (" NOTES: " + " | ".join(notes) if notes else ""))
    return lib.finish(ctx, "risk_guard", summary, atxt)

if __name__ == "__main__":
    try: sys.exit(main() or 0)
    except SystemExit as e:
        if e.code in (0, None): sys.exit(0)
        print(json.dumps({"check": "risk_guard", "alert": True, "headline": f"RISK could not run: {e.code}"})); sys.exit(0)
    except Exception as e:
        import traceback
        print(json.dumps({"check": "risk_guard", "alert": True, "headline": f"RISK crashed: {type(e).__name__}: {e}", "trace": traceback.format_exc()[-800:]})); sys.exit(0)
