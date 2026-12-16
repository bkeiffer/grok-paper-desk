"""Machine-enforced limits. check_entry() is the single gate every paper entry passes (engine trades and desk tickets).
Returns {"status": "PASS"|"FAIL", "reasons": [...], "risk_usd", "cap_usd"}."""
import os, json
from common import load_limits, KILL_FILE, max_positions, P, now_az, ET, min_premium_usd
import ledger

def pause_active():
    """desk_checks/risk_guard.py writes DESK/PAUSE {"until_date": "YYYY-MM-DD"} (ET session date). New entries are blocked through
    that date; open positions are still managed. Unreadable file = paused (fail safe). Delete the file to resume sooner."""
    f = P("PAUSE")
    if not os.path.exists(f): return None
    try:
        d = json.load(open(f)); return d if now_az().astimezone(ET).date().isoformat() <= d["until_date"] else None
    except Exception: return {"reason": "PAUSE file unreadable (fail safe)"}

def option_risk(entry, stop, qty, fee):  # per definition in limits.json
    return round(((entry - stop) * 100 + 2 * fee) * qty, 2)

def check_entry(t, s=None, entry_price=None):
    L, prof = load_limits(); s = s or ledger.load(); ledger.roll_day(s)
    R = []; eq = ledger.equity(s)
    if L.get("mode") != "paper": R.append("mode is not paper")
    if L.get("live_trading_enabled") is not False: R.append("live_trading_enabled is not false")
    if os.path.exists(KILL_FILE): R.append("manual KILL file present")
    pz = pause_active()
    if pz: R.append(f"entries paused by risk guard through {pz.get('until_date')}: {pz.get('reason')}")
    if s["kill"].get("active"): R.append(f"kill switch active since {s['kill'].get('since')}: {s['kill'].get('reason')}")
    if s.get("busted"): R.append("challenge BUSTED; restart needs Branden's instruction")
    if s.get("goal_reached"): R.append("goal reached; new entries paused until Branden says how to continue")
    if t.get("asset_type") not in L["instruments"]["allowed_asset_types"]: R.append(f"asset type {t.get('asset_type')} not allowed")
    if str(t.get("side", "BUY")).upper() not in L["instruments"]["allowed_sides"]: R.append("only BUY (long) entries allowed: no short options, no short stock")
    if not t.get("strategy"): R.append("missing strategy tag")
    try: qty = int(t.get("qty", 0))
    except Exception: qty = 0
    if qty < 1: R.append("qty must be >= 1")
    entry = entry_price if entry_price is not None else t.get("entry_price")
    stop = t.get("stop")
    if entry is None: R.append("no entry price (quote) to check against")
    if stop is None: R.append("missing stop (never invented)")
    fee = L["fills"]["commission_per_contract_usd"] if t.get("asset_type") == "option" else 0.0
    if t.get("asset_type") == "option" and entry is not None:   # contract price band $0.40-$0.65 (Renn, Dec 14, 2026)
        mn, mx = min_premium_usd(prof), prof.get("max_premium_per_contract_usd")
        if entry * 100 < mn - 1e-9: R.append(f"ask ${entry:.2f} x 100 = ${entry * 100:.2f} is below the ${mn:.0f} per-contract premium floor (allowed band ${mn / 100:.2f}-${(mx or 0) / 100:.2f})")
        if mx and entry * 100 > mx + 1e-9: R.append(f"ask ${entry:.2f} x 100 = ${entry * 100:.2f} exceeds the ${mx:.0f} per-contract premium cap")
    risk = cost = None
    if entry is not None and stop is not None and qty >= 1:
        if stop >= entry: R.append(f"stop {stop} must be below entry {entry} for a long position")
        if t.get("asset_type") == "option":
            risk = option_risk(entry, stop, qty, fee); cost = entry * 100 * qty + fee * qty
        else:
            risk = round((entry - stop) * qty, 2); cost = entry * qty
    # Daily loss budget (Renn, Dec 8, 2026): replaces the per-trade cap. A new trade's risk must fit inside the remaining
    # daily budget = 5% of the day's starting equity - today's realized losses net of gains (gains never raise it)
    # - planned risk of any open position. max_risk_per_trade_pct (5% of day start) is the single-trade ceiling.
    rb = remaining_daily_budget(s, prof); cap = rb["remaining_usd"]
    if risk is not None and risk > cap + 1e-9:
        R.append(f"risk ${risk:.2f} exceeds remaining daily loss budget ${cap:.2f} (daily budget ${rb['budget_usd']:.2f} = "
                 f"{prof.get('daily_loss_stop_pct', 0):.0%} of day-start equity ${rb['day_start_equity']:.2f}; realized today ${rb['realized_today']:+.2f}; open-position risk ${rb['open_risk_usd']:.2f})")
    if cost is not None and cost > s["cash"]: R.append(f"cost ${cost:.2f} exceeds cash ${s['cash']:.2f} (no leverage/margin)")
    mp = max_positions(prof, eq)
    if len(s["positions"]) >= mp: R.append(f"open positions {len(s['positions'])} >= max {mp} at equity ${eq:.2f}")
    if not prof.get("allow_averaging_down", False):
        key = (t.get("underlying"), (t.get("option") or {}).get("right"))
        if any((p.get("underlying"), (p.get("option") or {}).get("right")) == key for p in s["positions"]):
            R.append("already holding this underlying/direction: no adding or averaging down")
    dstop = daily_stop_usd(s, prof)
    realized_today = float((s.get("day") or {}).get("realized") or 0.0)
    if realized_today <= -dstop + 1e-9:
        R.append(f"realized loss today ${realized_today:.2f} reached the daily loss stop -${dstop:.2f}; no new entries this session")
    if risk is not None and ledger.day_pnl(s) - risk < -dstop:
        R.append(f"day P&L ${ledger.day_pnl(s):.2f} minus trade risk ${risk:.2f} would breach daily loss stop -${dstop:.2f}")
    return {"status": "FAIL" if R else "PASS", "reasons": R, "risk_usd": risk, "cap_usd": cap, "cost_usd": cost,
            "equity": round(eq, 2), "daily_stop_usd": dstop, "max_positions": mp, "daily_budget": rb}

def remaining_daily_budget(s, prof):
    """Remaining daily loss budget for a NEW entry (see check_entry). Realized today = closed-trade P&L of the session day."""
    base = s["day"]["start_equity"] if s.get("day") else ledger.equity(s)
    vals = [x for x in (prof.get("daily_loss_stop_usd"), prof["daily_loss_stop_pct"] * base if prof.get("daily_loss_stop_pct") else None) if x]
    budget = min(vals) if vals else 0.0
    ceiling = [x for x in (prof.get("max_risk_per_trade_usd"), prof["max_risk_per_trade_pct"] * base if prof.get("max_risk_per_trade_pct") else None) if x]
    if ceiling: budget = min(budget, min(ceiling))
    realized = float((s.get("day") or {}).get("realized") or 0.0)
    open_risk = sum(float(p.get("risk_usd") or 0.0) for p in s.get("positions", []))
    remaining = max(0.0, budget + min(0.0, realized) - open_risk)
    return {"day_start_equity": round(base, 2), "budget_usd": round(budget, 2), "realized_today": round(realized, 2),
            "open_risk_usd": round(open_risk, 2), "remaining_usd": round(remaining, 2)}

def daily_stop_usd(s, prof):
    base = s["day"]["start_equity"] if s.get("day") else ledger.equity(s)
    vals = [x for x in (prof.get("daily_loss_stop_usd"), prof["daily_loss_stop_pct"] * base if prof.get("daily_loss_stop_pct") else None) if x]
    return round(min(vals), 2)

def portfolio_check(s):
    """Mid-day limit check on the whole ledger. Any failure trips the kill switch."""
    L, prof = load_limits(); R = []; eq = ledger.equity(s)
    if L.get("mode") != "paper" or L.get("live_trading_enabled") is not False: R.append("limits.json no longer paper-only")
    if s["cash"] < -0.005: R.append(f"cash negative ${s['cash']:.2f} (leverage)")
    if len(s["positions"]) > max_positions(prof, s["day"]["start_equity"] if s.get("day") else eq) and len(s["positions"]) > max_positions(prof, eq):
        R.append(f"{len(s['positions'])} open positions exceeds max")
    if ledger.day_pnl(s) <= -daily_stop_usd(s, prof): R.append(f"day P&L ${ledger.day_pnl(s):.2f} reached daily loss stop -${daily_stop_usd(s, prof):.2f}")
    return R
