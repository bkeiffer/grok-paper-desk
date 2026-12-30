#!/usr/bin/env python3
"""SKEPTIC + EXECUTOR fill-quality audit (daily, after the close). PAPER ONLY, deterministic, read-only on the ledger.
Audits one completed session of PAPER_LEDGER: stale quotes, wide spreads, slippage vs mid, buy-at-ask / sell-at-bid, windows,
risk cap, stop / time stop / flatten-by honored, flat at close, and ledger vs equity consistency.
HARD anomaly -> creates GROK_TRADING_DESK/KILL (+ KILL_REASON.md). WARN -> reported only.
Usage: skeptic_audit.py [--dry-run] [--date YYYY-MM-DD] [--no-kill]. Always exits 0; prints one JSON summary."""
import os, sys, json
from datetime import datetime, timedelta
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lib

def main():
    ap = lib.common_args("SKEPTIC daily audit"); ap.add_argument("--date", default=None, help="ET session date to audit (default: latest completed session)")
    ap.add_argument("--no-kill", action="store_true", help="report hard anomalies but do not create KILL")
    a = ap.parse_args(); ctx = lib.Ctx(a.desk_root, a.now, a.dry_run, "SKEPTIC (desk_checks/skeptic_audit)")
    C = lib.config(ctx, "skeptic"); L, prof = lib.limits(ctx); fills_cfg = L["fills"]; max_age = fills_cfg["max_quote_age_seconds"]; min_age = float(C.get("min_quote_age_seconds", -1.0))
    F = []  # findings
    def add(sev, code, ref, msg): F.append({"sev": sev, "code": code, "ref": ref, "msg": msg})

    # ---- which session
    now = ctx.now
    latest = None; d = now.astimezone(lib.ET).date()
    for _ in range(12):
        b = lib.session_bounds_az(d)
        if b and now >= b[1] + timedelta(minutes=C["post_close_grace_min"]): latest = d; break
        d -= timedelta(days=1)
    target = datetime.fromisoformat(a.date).date() if a.date else latest
    summary = {"session_date": target.isoformat() if target else None, "latest_completed_session": latest.isoformat() if latest else None}
    if target is None or lib.session_bounds_az(target) is None:
        return lib.finish(ctx, "skeptic_audit", {**summary, "alert": False, "hard": 0, "warn": 0, "findings": [], "action": None,
            "headline": f"SKEPTIC: {target} is not a trading day, nothing to audit."}, f"Daily audit: {target} not a trading day; nothing to audit.")
    open_az, close_az = lib.session_bounds_az(target); early = target in lib.EARLY_CLOSE
    w = prof["windows_et"]; flat_t = lib.hm(w["early_close_flatten_by"] if early else w["flatten_0dte_by"])
    last_entry_t = lib.hm(w["early_close_last_entry"] if early else w["last_hour"][1])
    is_latest = (target == latest)

    # ---- load ledger (under the engine's lock so we never read mid-write)
    with lib.ledger_lock(ctx):
        state = lib.jload(ctx.P("PAPER_LEDGER", "state.json"), {}) or {}
        fills = lib.jlines(ctx.P("PAPER_LEDGER", "fills.jsonl")); closed = lib.jlines(ctx.P("PAPER_LEDGER", "closed_trades.jsonl"))
        sfills = lib.jlines(ctx.P("PAPER_LEDGER", "spread_fills.jsonl")); strades = lib.jlines(ctx.P("PAPER_LEDGER", "spread_trades.jsonl"))   # credit spreads (engine/spreads.py)
        eqlog = []
        p = ctx.P("PAPER_LEDGER", "equity_log.csv")
        if os.path.exists(p):
            import csv
            eqlog = list(csv.DictReader(open(p)))
        posview = lib.jload(ctx.P("PAPER_LEDGER", "positions.json"), None)
    for r in fills + closed + sfills + strades:
        if "_corrupt_line" in r: add("hard", "corrupt-ledger-line", "ledger", f"unparseable ledger line: {r['_corrupt_line']}")
    fills = [f for f in fills if "_corrupt_line" not in f]; closed = [c for c in closed if "_corrupt_line" not in c]
    sfills = [f for f in sfills if "_corrupt_line" not in f]; strades = [c for c in strades if "_corrupt_line" not in c]
    is_sp = lambda p: p.get("asset_type") == "spread"
    def sp_value(p): return -min(float(p.get("last_close_cost", p.get("credit", 0.0))), float(p.get("width", 1e9))) * 100 * p["qty"]
    def sp_cover(legs):
        bad = []
        if len({l.get("expiry") for l in legs}) > 1: bad.append("legs on different expiries")
        for rt in ("P", "C"):
            sh = [l for l in legs if l.get("right") == rt and l.get("side") == "sell"]; lo = [l for l in legs if l.get("right") == rt and l.get("side") == "buy"]
            if len(sh) != len(lo) or len(sh) > 1: bad.append(f"{rt}: {len(sh)} short vs {len(lo)} long legs")
            elif sh and ((rt == "P" and not lo[0]["strike"] < sh[0]["strike"]) or (rt == "C" and not lo[0]["strike"] > sh[0]["strike"])): bad.append(f"{rt} long wing does not cover the short")
        if not any(l.get("side") == "sell" for l in legs): bad.append("no short leg")
        return bad
    opens = state.get("positions", [])

    if not lib.paper_ok(L): add("hard", "not-paper", "limits.json", "limits.json is not paper mode / live_trading_enabled is not false")

    fdate = lambda f: lib.et_of(f["time"]).date()
    day_fills = [f for f in fills if fdate(f) == target and not f.get("test")]
    buys = [f for f in day_fills if f["side"] == "BUY"]; sells = [f for f in day_fills if f["side"] == "SELL"]
    by_id = {c["id"]: c for c in closed}; by_id.update({c["id"]: c for c in strades}); by_id.update({p["id"]: p for p in opens})
    slips = []; tol = C["fill_vs_quote_tolerance_usd"]

    def spread_checks(ref, q, price, side):
        bid, ask = q.get("bid") or 0, q.get("ask") or 0
        if bid <= 0 or ask <= 0:
            if side == "BUY": add("hard", "no-two-sided-market", ref, f"{side} filled with bid {bid} / ask {ask}")
            return
        spr = ask - bid; mid = (ask + bid) / 2
        if spr > max(C["spread_abs_floor_usd"], C["spread_hard_pct"] * ask): add("hard", "wide-spread", ref, f"{side} spread {spr:.2f} = {spr/ask:.0%} of ask (hard > {C['spread_hard_pct']:.0%})")
        elif spr > max(C["spread_abs_floor_usd"], C["spread_warn_pct"] * ask): add("warn", "wide-spread", ref, f"{side} spread {spr:.2f} = {spr/ask:.0%} of ask (warn > {C['spread_warn_pct']:.0%})")
        slip = (price - mid) if side == "BUY" else (mid - price); slips.append(slip / mid if mid else 0)
        if slip > max(C["slip_abs_floor_usd"], C["slip_vs_mid_hard_pct"] * mid): add("hard", "slippage", ref, f"{side} {price:.2f} vs mid {mid:.2f}: slippage {slip:.2f} = {slip/mid:.0%} of mid")
        elif slip > max(C["slip_abs_floor_usd"], C["slip_vs_mid_warn_pct"] * mid): add("warn", "slippage", ref, f"{side} {price:.2f} vs mid {mid:.2f}: slippage {slip:.2f} = {slip/mid:.0%} of mid")
        want = ask if side == "BUY" else bid
        if abs(price - want) > tol: add("hard" if side == "BUY" else "warn", "not-at-touch", ref, f"{side} price {price:.2f} != {'ask' if side=='BUY' else 'bid'} {want:.2f}")

    def age_check(ref, q, side, hard_ok=True):
        age = q.get("age_s")
        if str(q.get("source", "")).startswith("SIMULATED"): add("hard", "simulated-quote", ref, f"{side} used a SIMULATED quote on a non-test trade"); return
        if age is None: add("warn", "no-quote-age", ref, f"{side} quote has no age_s"); return
        if float(age) < min_age: add("warn", "negative-quote-age", ref, f"{side} quote age {float(age):.3f}s (< {min_age:.1f}s clock-skew tolerance)"); return
        if age > max_age * C["stale_quote_hard_factor"]: add("hard", "stale-quote", ref, f"{side} quote {age:.0f}s old (limit {max_age}s)")
        elif age > max_age * C["stale_quote_warn_factor"]: add("warn", "stale-quote", ref, f"{side} quote {age:.0f}s old (limit {max_age}s)")

    # ---- entries
    for f in buys:
        ref = f["position_id"]; q = f.get("quote") or {}; pos = by_id.get(ref)
        if not q: add("hard", "no-quote-on-fill", ref, "BUY has no recorded quote"); continue
        age_check(ref, q, "BUY"); spread_checks(ref, q, f["price"], "BUY")
        t_et = lib.et_of(f["time"]); tz = t_et.time()
        if not (open_az <= t_et.astimezone(lib.AZ) < close_az): add("hard", "fill-outside-session", ref, f"BUY at {t_et:%H:%M} ET is outside the session")
        else:
            win = f.get("window"); fw = {k: tuple(lib.hm(x) for x in w[k]) for k in ("first_hour", "midday", "last_hour")}
            inwin = [k for k, (s_, e_) in fw.items() if s_ <= tz < e_]
            if not inwin or tz >= last_entry_t: add("hard", "entry-outside-windows", ref, f"BUY at {t_et:%H:%M} ET is outside allowed entry windows (last entry {last_entry_t:%H:%M})")
            elif win and win not in inwin: add("warn", "window-label-mismatch", ref, f"BUY labelled {win} but time {t_et:%H:%M} ET is {inwin[0]}")
            if early and "first_hour" not in inwin: add("hard", "early-close-entry", ref, "entry after first hour on an early-close day")
            if (win == "midday" or "midday" in inwin) and not f.get("filter"): add("hard", "midday-no-filter", ref, "midday entry without RVOL/catalyst filter")
        if pos:
            cap_usd = min([x for x in (prof.get("max_risk_per_trade_usd"), prof["max_risk_per_trade_pct"] * pos.get("equity_at_entry", 0)) if x] or [0])
            if pos.get("risk_usd") is not None and cap_usd and pos["risk_usd"] > cap_usd * (1 + C["risk_cap_tolerance_pct"]) + 0.01:
                add("hard", "risk-cap", ref, f"risk ${pos['risk_usd']:.2f} > cap ${cap_usd:.2f} (equity at entry ${pos.get('equity_at_entry')})")
            if pos.get("limits_check") != "PASS": add("hard", "limits-not-pass", ref, f"limits_check = {pos.get('limits_check')}")
            e, st = pos.get("entry_price"), pos.get("stop")
            if st is None or e is None or st >= e: add("hard", "bad-stop", ref, f"stop {st} not below entry {e}")
            elif st < round(e * (1 - prof["premium_stop_pct"]), 2) - 0.02: add("hard", "stop-too-loose", ref, f"stop {st} is looser than -{prof['premium_stop_pct']:.0%} of entry {e}")
            ts = pos.get("time_stop_min")
            if ts is None or ts > prof["time_stop_minutes"]: add("hard", "time-stop-missing/loose", ref, f"time_stop_min {ts} vs limit {prof['time_stop_minutes']}")
            if pos.get("asset_type") != "option" or str(pos.get("side", "BUY")).upper() != "BUY": add("hard", "instrument", ref, "non-option or non-BUY position")
        else: add("hard", "orphan-fill", ref, "BUY fill has no position/closed trade record")

    # concurrency at each entry (positions overlapping in time)
    recs = [r for r in list(closed) + list(strades) + list(opens) if not r.get("test")]
    for r in recs:
        if lib.et_of(r["entry_time"]).date() != target: continue
        t0 = datetime.fromisoformat(r["entry_time"]); n = 0
        for o in recs:
            if o["id"] == r["id"]: continue
            o0 = datetime.fromisoformat(o["entry_time"]); o1 = datetime.fromisoformat(o["exit_time"]) if o.get("exit_time") else None
            if o0 <= t0 and (o1 is None or o1 > t0): n += 1
        mp = next((x["max"] for x in prof["max_open_positions_rules"] if x["equity_below"] is None or r.get("equity_at_entry", 0) < x["equity_below"]), 1)
        if n + 1 > mp: add("hard", "max-positions", r["id"], f"{n+1} positions open at entry, max {mp} at equity ${r.get('equity_at_entry')}")

    # ---- exits
    exits = [c for c in closed if not c.get("test") and lib.et_of(c["exit_time"]).date() == target]
    sell_ids = {f["position_id"] for f in sells}
    for c in exits:
        ref = c["id"]; xq = c.get("exit_quote") or {}; reason = c.get("exit_reason", "")
        flat_exit = "flatten" in reason.lower() or "KILL" in reason
        if ref not in sell_ids: add("hard", "sell-fill-missing", ref, "closed trade has no SELL in fills.jsonl")
        if xq and xq.get("bid") is not None and not flat_exit:
            age_check(ref, xq, "SELL")
        if xq and (xq.get("bid") or 0) > 0 and abs(c["exit_price"] - xq["bid"]) > tol and not xq.get("note"): add("warn", "not-at-touch", ref, f"SELL {c['exit_price']:.2f} != bid {xq['bid']:.2f}")
        if xq.get("bid") and xq.get("ask") and not flat_exit: spread_checks(ref, xq, c["exit_price"], "SELL")
        if not xq: add("warn", "no-exit-quote", ref, f"exit '{reason}' recorded without a quote")
        # arithmetic
        m = 100 if c["asset_type"] == "option" else 1
        exp_pnl = round((c["exit_price"] - c["entry_price"]) * c["qty"] * m - c.get("fees_total", 0), 2)
        if abs(exp_pnl - c["pnl"]) > 0.02: add("hard", "pnl-arithmetic", ref, f"pnl {c['pnl']} != recomputed {exp_pnl}")
        # stop / target honored
        if reason.startswith("premium stop"):
            if c["exit_price"] < c["stop"] - 0.005 and (c["stop"] - c["exit_price"]) / max(c["stop"], 0.01) > C["gap_through_stop_warn_pct"]:
                add("warn", "gap-through-stop", ref, f"stop {c['stop']} but sold {c['exit_price']:.2f} (market gap)")
        elif reason.startswith("target") and c.get("target") and c["exit_price"] < c["target"] - 0.011: add("warn", "target-not-honored", ref, f"target {c['target']} but sold {c['exit_price']:.2f}")
        if c.get("risk_usd") and c["pnl"] < 0:
            mult = -c["pnl"] / c["risk_usd"]
            if mult > C["loss_vs_risk_hard_multiple"]: add("hard", "loss-beyond-possible", ref, f"loss ${-c['pnl']:.2f} = {mult:.1f}x planned risk (more than the whole premium could lose)")
            elif mult > C["loss_vs_risk_warn_multiple"]: add("warn", "loss-over-risk", ref, f"loss ${-c['pnl']:.2f} = {mult:.2f}x planned risk (gap/slippage past the stop)")
        # time stop
        held = (datetime.fromisoformat(c["exit_time"]) - datetime.fromisoformat(c["entry_time"])).total_seconds() / 60
        tsm = c.get("time_stop_min") or prof["time_stop_minutes"]
        if held > tsm + C["time_stop_grace_min_hard"]: add("hard", "time-stop-missed", ref, f"held {held:.0f} min, time stop {tsm} min")
        elif held > tsm + C["time_stop_grace_min_warn"]: add("warn", "time-stop-late", ref, f"held {held:.0f} min, time stop {tsm} min")
        # flatten by
        xt = lib.et_of(c["exit_time"]); late_by = (xt - datetime.combine(target, flat_t, lib.ET)).total_seconds() / 60
        if late_by > C["flatten_grace_min_hard"]: add("hard", "flatten-late", ref, f"exit {xt:%H:%M} ET, flatten-by {flat_t:%H:%M} ET")
        elif late_by > C["flatten_grace_min_warn"]: add("warn", "flatten-late", ref, f"exit {xt:%H:%M} ET, flatten-by {flat_t:%H:%M} ET")
    # ---- credit spreads (engine/spreads.py): whole-spread fills, defined risk, leg quote quality, P&L arithmetic, cap, flatten
    def sp_leg_checks(ref, legs, side_lbl):
        if not legs: return
        for l in legs:
            if str(l.get("source", "")).startswith("SIMULATED"):
                add("hard", "simulated-quote", ref, f"spread {side_lbl} used a SIMULATED leg quote on a non-test trade")
            age = l.get("age_s")
            if age is not None and float(age) < min_age:
                add("warn", "spread-negative-quote-age", ref, f"spread {side_lbl} leg {l.get('right')} {l.get('strike')} quote age {float(age):.3f}s (< {min_age:.1f}s clock-skew tolerance)")
            if age is not None and float(age) > 900:
                add("warn", "spread-stale-quote", ref, f"spread {side_lbl} leg {l.get('right')} {l.get('strike')} quote {float(age):.0f}s old (> 900s)")
            b, a_ = float(l.get("bid") or 0), float(l.get("ask") or 0)
            if b > 0 and a_ > 0 and b > a_ + 1e-9:
                add("warn", "spread-crossed-quote", ref, f"spread {side_lbl} leg {l.get('right')} {l.get('strike')} crossed (bid {b:.2f} > ask {a_:.2f})")
        for rt in ("P", "C"):
            sh = [l for l in legs if l.get("right") == rt and l.get("side") == "sell"]
            lo = [l for l in legs if l.get("right") == rt and l.get("side") == "buy"]
            if len(sh) == 1 and len(lo) == 1:
                sb, sa = float(sh[0].get("bid") or 0), float(sh[0].get("ask") or 0)
                lb, la = float(lo[0].get("bid") or 0), float(lo[0].get("ask") or 0)
                if (sa > 0 and lb > 0 and sa <= lb + 1e-9) or (sb > 0 and lb > 0 and sb < lb - 1e-9) or (sa > 0 and la > 0 and sa < la - 1e-9):
                    add("warn", "spread-inverted-quote", ref, f"spread {side_lbl} inverted vertical {rt} short {sh[0]['strike']} ({sb:.2f}/{sa:.2f}) vs long {lo[0]['strike']} ({lb:.2f}/{la:.2f})")
    s_open = {}; s_close = {}
    for f in sfills: (s_open if f.get("side") == "OPEN" else s_close)[f["position_id"]] = (s_open if f.get("side") == "OPEN" else s_close).get(f["position_id"], 0) + f["qty"]
    day_sfills = [f for f in sfills if not f.get("test") and fdate(f) == target]
    sp_opens = [f for f in day_sfills if f.get("side") == "OPEN"]
    for f in sp_opens:
        sp_leg_checks(f["position_id"], f.get("legs") or [], "OPEN")
    sp_exits = [c for c in strades if not c.get("test") and lib.et_of(c["exit_time"]).date() == target]
    for c in sp_exits:
        ref = c["id"]; bad = sp_cover(c.get("legs") or [])
        if bad: add("hard", "spread-not-covered", ref, "; ".join(bad))
        if s_open.get(ref) != c["qty"] or s_close.get(ref) != c["qty"]: add("hard", "spread-fill-mismatch", ref, f"spread qty {c['qty']} vs OPEN {s_open.get(ref)} CLOSE {s_close.get(ref)}")
        exp_pnl = round((c["credit"] - c["exit_cost"]) * 100 * c["qty"] - c.get("fees_total", 0), 2)
        if abs(exp_pnl - c["pnl"]) > 0.02: add("hard", "pnl-arithmetic", ref, f"spread pnl {c['pnl']} != recomputed {exp_pnl}")
        if c["exit_cost"] > c["width"] + 0.001: add("hard", "spread-cost-over-width", ref, f"close cost {c['exit_cost']} > width {c['width']}")
        if -c["pnl"] > c["max_loss_usd"] + 0.05: add("hard", "loss-beyond-possible", ref, f"spread loss USD {-c['pnl']:.2f} > max loss USD {c['max_loss_usd']:.2f}")
        cap = (prof.get("max_risk_per_trade_pct") or 0.05) * float(c.get("equity_at_entry") or 0) / (1 - (prof.get("daily_loss_stop_pct") or 0.05))
        if prof.get("max_risk_per_trade_usd"): cap = min(cap, prof["max_risk_per_trade_usd"])
        if c["max_loss_usd"] > cap + 0.01: add("hard", "risk-cap", ref, f"spread max loss USD {c['max_loss_usd']:.2f} > per-trade cap USD {cap:.2f}")
        xt = lib.et_of(c["exit_time"]); late_by = (xt - datetime.combine(target, flat_t, lib.ET)).total_seconds() / 60
        if late_by > C["flatten_grace_min_hard"]: add("hard", "flatten-late", ref, f"spread exit {xt:%H:%M} ET, flatten-by {flat_t:%H:%M} ET")
        et0 = lib.et_of(c["entry_time"])
        if not ((10, 0) <= (et0.hour, et0.minute) < (15, 0)): add("warn", "entry-window", ref, f"spread entry {et0:%H:%M} ET outside 10:00-15:00 ET")
        if c.get("exit_legs"):
            sp_leg_checks(ref, c["exit_legs"], "CLOSE")
            verts = [(next(l for l in c["exit_legs"] if l["right"] == rt and l["side"] == "sell"),
                      next(l for l in c["exit_legs"] if l["right"] == rt and l["side"] == "buy"))
                     for rt in ("P", "C") if any(l["right"] == rt and l["side"] == "sell" for l in c["exit_legs"]) and any(l["right"] == rt and l["side"] == "buy" for l in c["exit_legs"])]
            if verts:
                exp_cost = round(min(max(sum(float(s.get("ask") or 0) - float(l.get("bid") or 0) for s, l in verts), 0.0), float(c["width"])), 2)
                if abs(exp_cost - float(c["exit_cost"])) > 0.02:
                    add("warn", "spread-quote-mismatch", ref, f"spread exit_cost {c['exit_cost']:.2f} != leg-quote close cost {exp_cost:.2f}")
    for p in opens:
        if is_sp(p):
            bad = sp_cover(p.get("legs") or [])
            if bad: add("hard", "spread-not-covered", p["id"], "; ".join(bad))
            if s_open.get(p["id"]) != p["qty"] or p["id"] in s_close: add("hard", "spread-fill-mismatch", p["id"], f"open spread qty {p['qty']} vs OPEN {s_open.get(p['id'])} CLOSE {s_close.get(p['id'])}")
    for f in sfills:
        if not f.get("test") and fdate(f) == target and f["position_id"] not in by_id: add("hard", "orphan-fill", f["position_id"], "spread fill has no position/closed record")
    # a SELL without a record
    for f in sells:
        if f["position_id"] not in by_id: add("hard", "orphan-fill", f["position_id"], "SELL fill has no closed-trade record")

    # ---- flat at close (only meaningful for the latest completed session)
    flat_status = None
    if is_latest:
        for p in opens:
            if p.get("test"): continue
            exp = (p.get("option") or {}).get("expiry") or p.get("expiry")
            if exp and exp <= target.isoformat(): add("hard", "not-flat-at-close", p["id"], f"{p['symbol']} (expiry {exp}) still open after the close")
            else: add("warn", "open-after-close", p["id"], f"{p['symbol']} still open after the close")
        flat_status = len([p for p in opens if not p.get("test")]) == 0

    # ---- ledger / equity consistency (whole ledger; cheap)
    if state:
        mult = lambda p: 100 if p["asset_type"] == "option" else 1
        realized = round(sum(c["pnl"] for c in closed) + sum(c["pnl"] for c in strades), 2)
        open_cost = sum((-(p["credit"] * 100 * p["qty"]) + p.get("fees_paid", 0)) if is_sp(p) else (p["entry_price"] * p["qty"] * mult(p) + p.get("fees_paid", 0)) for p in opens)
        # owner-ordered capital reset (e.g. Renn Dec 15, 2026: paper capital -> $2,000): cash = reset equity + P&L realized since the reset
        rs = [a for a in (state.get("capital_adjustments") or []) if a.get("type") == "capital_reset" and a.get("realized_total_at_reset") is not None]
        if rs:
            exp_cash = round(float(rs[-1]["to_equity"]) + realized - float(rs[-1]["realized_total_at_reset"]) - open_cost, 2)
        else:
            exp_cash = round(state["starting_equity"] + realized - open_cost, 2)
        if abs(exp_cash - state["cash"]) > C["ledger_cash_tolerance_usd"]: add("hard", "cash-mismatch", "ledger", f"state cash {state['cash']:.2f} != recomputed {exp_cash:.2f} from fills/closed trades")
        if abs(state.get("realized_total", 0) - realized) > C["ledger_cash_tolerance_usd"]: add("hard", "realized-mismatch", "ledger", f"realized_total {state.get('realized_total')} != sum of closed pnl {realized}")
        if state["cash"] < -0.005: add("hard", "negative-cash", "ledger", f"cash {state['cash']:.2f} (leverage)")
        # fills vs closed/open pairing
        bq = {}; sq = {}
        for f in fills:
            (bq if f["side"] == "BUY" else sq)[f["position_id"]] = (bq if f["side"] == "BUY" else sq).get(f["position_id"], 0) + f["qty"]
        for c in closed:
            if bq.get(c["id"]) != c["qty"] or sq.get(c["id"]) != c["qty"]: add("hard", "fill-qty-mismatch", c["id"], f"closed trade qty {c['qty']} vs fills BUY {bq.get(c['id'])} SELL {sq.get(c['id'])}")
        for p in opens:
            if is_sp(p): continue
            if bq.get(p["id"]) != p["qty"] or p["id"] in sq: add("hard", "fill-qty-mismatch", p["id"], f"open position qty {p['qty']} vs fills BUY {bq.get(p['id'])} SELL {sq.get(p['id'])}")
        if posview is not None and sorted(p["id"] for p in posview) != sorted(p["id"] for p in opens): add("warn", "positions-view-stale", "ledger", "positions.json differs from state.json positions")
        eq = state["cash"] + sum(sp_value(p) if is_sp(p) else p.get("last_bid", p["entry_price"]) * p["qty"] * mult(p) for p in opens)
        if eqlog:
            try:
                last = float(eqlog[-1]["equity"])
                if abs(last - eq) > C["equity_log_tolerance_usd"]: add("warn", "equity-log-mismatch", "ledger", f"equity_log last {last:.2f} vs state {eq:.2f}")
            except Exception: add("warn", "equity-log-unreadable", "ledger", "equity_log.csv last row unreadable")
        st_json = lib.jload(ctx.P("PERFORMANCE", "status.json"))
        if st_json and is_latest:
            try:
                upd = datetime.fromisoformat(st_json["last_updated"])
                if upd >= close_az and abs(st_json["equity"] - eq) > C["equity_log_tolerance_usd"]: add("warn", "status-json-mismatch", "PERFORMANCE", f"status.json equity {st_json['equity']} vs state {eq:.2f}")
            except Exception: pass
    else: add("warn", "no-state", "ledger", "PAPER_LEDGER/state.json missing")

    hard = [f for f in F if f["sev"] == "hard"]; warn = [f for f in F if f["sev"] == "warn"]
    tot_entries = len(buys) + len(sp_opens); tot_exits = len(exits) + len(sp_exits)
    summary.update({"fills_audited": len(buys) + len(sells) + len(day_sfills), "entries": tot_entries, "exits": tot_exits,
                    "spread_entries": len(sp_opens), "spread_exits": len(sp_exits), "flat_at_close": flat_status,
                    "avg_slippage_vs_mid_pct": round(sum(slips) / len(slips), 4) if slips else None, "hard": len(hard), "warn": len(warn), "findings": F})
    # ---- action
    action = None; kill_f = lib.kill_file(ctx)
    if hard and C["kill_on_hard"] and not a.no_kill and (is_latest or not a.date):
        if os.path.exists(kill_f): action = "KILL already present (not rewritten)"
        else:
            action = "KILL created" + (" (would be)" if ctx.dry else "")
            if not ctx.dry:
                txt = f"SKEPTIC hard anomaly audit {target}: " + "; ".join(f"[{f['code']}] {f['ref']}: {f['msg']}" for f in hard[:8])
                with open(kill_f, "w") as fh: fh.write(txt + "\n")
                with open(ctx.P("KILL_REASON.md"), "w") as fh:
                    fh.write(f"# KILL created by SKEPTIC desk check\nTime: {ctx.now.isoformat(timespec='seconds')}\nSession audited: {target}\n\n## Hard anomalies\n"
                             + "".join(f"- **{f['code']}** ({f['ref']}): {f['msg']}\n" for f in hard)
                             + "\n## How to resume\nReview the anomaly. If it is a false alarm or fixed, delete GROK_TRADING_DESK/KILL (and KILL_REASON.md). The engine clears its own session kill at the next session.\n")
    elif hard: action = "hard anomaly reported, no KILL (--no-kill, or historical date)"
    summary["action"] = action
    n = f"{tot_entries} entries / {tot_exits} exits" + (f" (spreads: {len(sp_opens)}/{len(sp_exits)})" if (sp_opens or sp_exits) else "")
    summary["headline"] = (f"SKEPTIC {target}: {len(hard)} HARD anomalies ({hard[0]['code']}: {hard[0]['msg']}); {action}" if hard else
                           f"SKEPTIC {target}: {len(warn)} warnings ({warn[0]['code']}: {warn[0]['msg']}), no hard anomalies" if warn else
                           f"SKEPTIC {target}: clean ({n}; flat at close; ledger consistent)")
    summary["alert"] = bool(hard or warn)  # a problem was found (hard = KILL; warnings are surfaced only)
    if not ctx.dry:
        os.makedirs(os.path.join(ctx.dc, "reports"), exist_ok=True); lib.jdump(os.path.join(ctx.dc, "reports", f"skeptic-{target}.json"), summary)
    atxt = f"Daily audit of session {target}: {n}; {len(hard)} hard anomalies, {len(warn)} warnings. " + \
           ("; ".join(f"[{f['code']}] {f['ref']}: {f['msg']}" for f in (hard + warn)[:6]) + (f" ACTION: {action}." if action else "")) if F else \
           f"Daily audit of session {target}: {n}; clean (quotes fresh, spreads/slippage within limits, stops/time stops/flatten honored, flat at close, ledger consistent)."
    return lib.finish(ctx, "skeptic_audit", summary, atxt, sig_text="|".join(f"{f['sev']}:{f['code']}:{f['ref']}" for f in F))

if __name__ == "__main__":
    try: sys.exit(main() or 0)
    except SystemExit as e:
        if e.code in (0, None): sys.exit(0)
        print(json.dumps({"check": "skeptic_audit", "alert": True, "headline": f"SKEPTIC could not run: {e.code}"})); sys.exit(0)
    except Exception as e:
        import traceback
        print(json.dumps({"check": "skeptic_audit", "alert": True, "headline": f"SKEPTIC crashed: {type(e).__name__}: {e}", "trace": traceback.format_exc()[-800:]})); sys.exit(0)
