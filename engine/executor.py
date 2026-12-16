"""Paper EXECUTOR: fills, manages, flattens, kill switch, bust and goal checks. Local ledger only; never a broker.
CLI:  python executor.py status | process-tickets | manage | flatten "<reason>" | reset [start] | kill "<reason>" """
import os, sys, json, glob, shutil
from datetime import datetime, date, timedelta, time as dtime
from common import (P, ET, AZ, now_az, iso, audit, load_limits, assert_paper, ledger_lock, in_session, session_bounds_az,
                    KILL_FILE, jappend, jdump, EARLY_CLOSE, hm, is_trading_day)
import ledger, limits, data

def log_skip(stage, reason, strategy=None, details=None, test=False):
    t = now_az(); day = t.astimezone(ET).date().isoformat()
    rec = {"time": iso(t), "stage": stage, "strategy": strategy, "reason": reason, "details": details or {}, "test": test}
    jappend(P("SKIPPED_TRADES", "skipped.jsonl"), rec)
    f = P("SKIPPED_TRADES", f"{day}.md"); new = not os.path.exists(f)
    with open(f, "a") as fh:
        if new: fh.write(f"# Skipped trades {day}\nEvery candidate SKEPTIC rejected, RISK blocked, or the engine/limits skipped, with the reason.\n\n")
        fh.write(f"- {t:%H:%M} AZ | {stage} | {strategy or '-'} | {reason}{' | TEST' if test else ''}\n")

def quote_for(p, sim=None):
    if sim and (p.get("id") in sim or p["symbol"] in sim):
        q = dict(sim.get(p.get("id")) or sim[p["symbol"]]); q.update({"source": "SIMULATED (test only)", "age_s": 0}); return q
    if p["asset_type"] == "option":
        o = p["option"]; return data.option_quote(p["underlying"], o["expiry"], o["strike"], o["right"])
    df = data.bars(p["underlying"], "1m", "1d")
    if df.empty: return None
    px = float(df.Close.iloc[-1])
    return {"bid": px, "ask": px, "last": px, "age_s": data.bar_age_seconds(df), "source": data.SRC_BARS + " (last close; no bid/ask in free feed)"}

def quote_ok(q, allow_closed=False):
    L, _ = load_limits()
    if not q: return False, "no quote"
    if q.get("source", "").startswith("SIMULATED"): return True, ""
    if q["bid"] <= 0 or q["ask"] <= 0: return False, f"no two-sided market (bid {q['bid']}, ask {q['ask']})"
    if allow_closed: return True, "market closed: test fill on last available quote"
    if not in_session(): return False, "market closed"
    if q["age_s"] > L["fills"]["max_quote_age_seconds"]: return False, f"quote {q['age_s']:.0f}s old > {L['fills']['max_quote_age_seconds']}s"
    return True, ""

def enter(t, s=None, allow_closed=False, sim=None, quote=None):
    """Fill a complete ticket at the ask after a limits PASS at that price. Returns position or None."""
    assert_paper()
    if sim and not t.get("test"): raise SystemExit("simulated quotes are allowed only for TEST tickets")
    with ledger_lock():
        s = s or ledger.load(); ledger.roll_day(s)
        q = quote or quote_for(t, sim); ok, why = quote_ok(q, allow_closed)
        if not ok:
            log_skip("EXECUTOR", f"no fill: {why}", t.get("strategy"), {"symbol": t.get("symbol")}, t.get("test", False)); return None
        chk = limits.check_entry(t, s, entry_price=q["ask"])
        if chk["status"] != "PASS":
            log_skip("LIMITS", "; ".join(chk["reasons"]), t.get("strategy"), {"symbol": t.get("symbol"), "qty": t.get("qty"), "ask": q["ask"]}, t.get("test", False))
            audit(f"Limits FAIL, no fill for {t.get('symbol')} x{t.get('qty')} ({t.get('strategy')}): {'; '.join(chk['reasons'])}")
            return None
        if why: q["note"] = why
        return ledger.open_position(s, t, q["ask"], q, chk)

def flatten(s, reason, sim=None):
    for p in list(s["positions"]):
        if p.get("asset_type") == "spread":
            try:
                import spreads; spreads.flatten_one(s, p, reason)
            except Exception as e:
                audit(f"spread flatten error for {p.get('id')}: {type(e).__name__}: {e}; closing at the worst case (full width)")
                import spreads; spreads.close_spread(s, p, p.get("width", 0), reason + " (error; closed at full width)", None)
            continue
        q = quote_for(p, sim)
        if q and q.get("bid", 0) > 0: px = q["bid"]
        else:
            px = p.get("last_bid", 0.0); q = (q or {}) | {"note": "no live bid; closed at last marked bid", "source": (q or {}).get("source", "last mark"), "age_s": (q or {}).get("age_s", -1)}
        ledger.close_position(s, p, px, reason, q)

def trip_kill(s, reason, sim=None):
    flatten(s, f"KILL SWITCH: {reason}", sim)
    s["kill"] = {"active": True, "since": iso(), "date": s["day"]["date"], "reason": reason}
    ledger.save(s)
    audit(f"KILL SWITCH TRIPPED: {reason}. All paper positions flattened; new entries blocked for the rest of session {s['day']['date']}"
          f"{' and until the KILL file is removed' if os.path.exists(KILL_FILE) else ''}.")

def flatten_time(d):
    L, prof = load_limits(); w = prof["windows_et"]
    return hm(w["early_close_flatten_by"] if d in EARLY_CLOSE else w["flatten_0dte_by"])

def manage(sim=None, allow_closed=False):
    """Mark every open position, take stop/target/time exits, then run kill, bust and goal checks."""
    assert_paper(); L, prof = load_limits()
    if sim:
        s0 = ledger.load()
        if not all(p.get("test") for p in s0["positions"]): raise SystemExit("simulated quotes allowed only when every open position is TEST")
    with ledger_lock():
        s = ledger.load(); ledger.roll_day(s); t_et = now_az().astimezone(ET)
        for p in list(s["positions"]):
            if p.get("asset_type") == "spread": continue   # handled by spreads.manage below
            q = quote_for(p, sim); ok, why = quote_ok(q, allow_closed or bool(sim))
            late = (p["asset_type"] == "option" and p["option"]["expiry"] <= t_et.date().isoformat() and t_et.time() >= flatten_time(t_et.date()))
            if late:
                ledger.close_position(s, p, (q or {}).get("bid", p.get("last_bid", 0)) or 0.0, "0DTE end-of-day flatten", q or {}); continue
            if not ok: continue
            p["last_bid"] = q["bid"]; p["last_mark_time"] = iso(); p["last_quote_age_s"] = q.get("age_s")
            held = (now_az() - datetime.fromisoformat(p["entry_time"])).total_seconds() / 60
            if q["bid"] <= p["stop"]: ledger.close_position(s, p, q["bid"], f"premium stop {p['stop']} hit (bid {q['bid']})", q)
            elif p.get("target") and q["bid"] >= p["target"]: ledger.close_position(s, p, q["bid"], f"target {p['target']} hit", q)
            elif p.get("time_stop_min") and held >= p["time_stop_min"]: ledger.close_position(s, p, q["bid"], f"time stop {p['time_stop_min']} min", q)
        if any(p.get("asset_type") == "spread" for p in s["positions"]):
            try:
                import spreads; spreads.manage(s, t_et, allow_closed=allow_closed)
            except Exception as e:
                audit(f"spread manage error (skipped this loop): {type(e).__name__}: {e}")
        ledger.save(s)
        if os.path.exists(KILL_FILE) and (s["positions"] or not s["kill"].get("active")):
            trip_kill(s, "manual KILL file present", sim)
        if not s["kill"].get("active"):
            bad = limits.portfolio_check(s)
            if bad: trip_kill(s, "; ".join(bad), sim)
        eq = ledger.equity(s)
        if prof.get("bust_equity_usd") and not s["positions"] and eq < prof["bust_equity_usd"] and not s["busted"]:
            s["busted"] = True; s["busted_at"] = iso(); ledger.save(s)
            audit(f"CHALLENGE BUSTED: equity ${eq:.2f} is below ${prof['bust_equity_usd']:.2f} (cost of one 0DTE contract). Engine stops trading; restart only on Branden's instruction.")
        if prof.get("goal_equity") and eq >= prof["goal_equity"] and not s["goal_reached"]:
            s["goal_reached"] = True; s["goal_reached_at"] = iso(); ledger.save(s)
            audit(f"GOAL REACHED: paper equity ${eq:.2f} >= ${prof['goal_equity']:.0f}. New entries paused; full report due to Branden.")
        ledger.log_equity(s, "mark"); ledger.save(s)
        return s

# ---------------------------------------------------------------------------------------------------------------------
# Desk ticket FILL-TIME GATE (Renn approved Dec 8, 2026, 6:15 PM AZ). Every desk ticket dropped in APPROVED/ passes ticket_gate()
# before anything is filled. It can only REJECT or make the ticket WAIT; it never loosens a limit. limits.check_entry still runs at fill.
TRIGGER_TYPES = ("price_above", "price_below")

def _parse_ts(s):
    if not isinstance(s, str): return None
    try:
        d = datetime.fromisoformat(s.replace("Z", "+00:00")); return d if d.tzinfo else None
    except Exception: return None

def _occ_symbol(u, o):
    try:
        e = date.fromisoformat(o["expiry"])
        return f"{u}{e:%y%m%d}{o['right']}{int(round(float(o['strike']) * 1000)):08d}"
    except Exception: return None

def _allowed_universes(prof, eq):
    """Same rule as PIPELINE/validate.py: base_universe + milestone add-ons that have a logged scale-up in STRATEGY_LAB/active.json."""
    allowed = set(prof.get("base_universe", [])); scale = []
    try: scale = [str(x.get("universe", x) if isinstance(x, dict) else x) for x in (json.load(open(P("STRATEGY_LAB", "active.json"))).get("scale_ups") or [])]
    except Exception: pass
    for m in prof.get("scaling_milestones", []):
        if eq >= m["equity_at_least"]:
            for u in m["may_add"]:
                if any(u in x for x in scale): allowed.add(u)
    return allowed

def _universe_label(t, today):
    u = str(t.get("underlying") or "").upper()
    if t.get("asset_type") == "stock": return "stock"
    try: e = date.fromisoformat((t.get("option") or {}).get("expiry"))
    except Exception: return f"{u} option (bad or missing expiry)"
    if e < today: return f"{u} option (EXPIRED contract, expiry {e})"
    dte, d = 0, today
    while d < e:
        d += timedelta(days=1)
        if is_trading_day(d): dte += 1
    tag = "0DTE" if dte == 0 else ("1-2 DTE" if dte <= 2 else f"{dte}DTE")
    return f"{u} {tag}" if u in ("SPY", "QQQ", "IWM") else f"single-name option ({u} {tag})"

def underlying_price(sym):
    """Latest 1-minute-bar price of the underlying: {"price", "age_s", "source"} or None. (Tests replace this via price_fn.)"""
    df = data.bars(sym, "1m", "1d")
    if df.empty: return None
    return {"price": float(df.Close.iloc[-1]), "age_s": data.bar_age_seconds(df), "source": data.SRC_BARS}

def trigger_problem(t):
    """None if entry_trigger is a machine-checkable dict {"type": price_above|price_below, "level": number, "symbol": <underlying>}."""
    g = t.get("entry_trigger")
    if not isinstance(g, dict): return "non-machine-checkable trigger (entry_trigger must be an object {type, level, symbol}, not free text)"
    if g.get("type") not in TRIGGER_TYPES: return f"non-machine-checkable trigger (type {g.get('type')!r} must be one of {list(TRIGGER_TYPES)})"
    lv = g.get("level")
    if isinstance(lv, bool) or not isinstance(lv, (int, float)) or lv != lv or lv in (float("inf"), float("-inf")) or lv <= 0:
        return f"non-machine-checkable trigger (level {lv!r} must be a positive number)"
    if str(g.get("symbol", "")).upper() != str(t.get("underlying", "")).upper():
        return f"non-machine-checkable trigger (symbol {g.get('symbol')!r} must equal the ticket underlying {t.get('underlying')!r})"
    return None

def ticket_gate(t, fname, now=None, s=None):
    """Static fill-time gate. Returns a list of rejection reasons (empty = the ticket may wait for its trigger / be filled)."""
    now = now or now_az(); L, prof = load_limits(); R = []
    if not isinstance(t, dict): return ["ticket is not a JSON object"]
    if t.get("test") or str(fname).startswith("TEST-"): R.append("TEST ticket (test=true or TEST- filename) can never be filled")
    if t.get("skeptic") != "CLEARED" or t.get("risk") != "APPROVED": R.append("ticket needs skeptic=CLEARED and risk=APPROVED")
    if "route" in t and t.get("route") != "TICKET": R.append(f"route {t.get('route')!r} is not TICKET")
    exp = _parse_ts(t.get("expires_at"))
    if t.get("expires_at") in (None, ""): R.append("missing expires_at (every desk ticket must carry expires_at; legacy tickets without it are rejected)")
    elif not exp: R.append(f"expires_at {t.get('expires_at')!r} is not ISO-8601 with a UTC offset")
    elif exp <= now: R.append(f"expired (expires_at {exp.isoformat()} <= now {now.isoformat(timespec='seconds')})")
    today = now.astimezone(ET).date(); label = _universe_label(t, today)
    s = s if s is not None else ledger.load(); ledger.roll_day(s); eq = ledger.equity(s)
    allowed = _allowed_universes(prof, eq)
    if label not in allowed: R.append(f"outside the current universe: {label} (allowed now {sorted(allowed)}; expiry must be today {today} for 0DTE)")
    o = t.get("option") or {}; u = str(t.get("underlying") or "").upper()
    if t.get("asset_type") == "option":
        if t.get("side") and str(t["side"]).upper() != "BUY": R.append("only BUY (long) tickets allowed")
        if not (o.get("expiry") and o.get("strike") is not None and o.get("right") in ("C", "P")): R.append("option ticket needs option{expiry, strike, right C|P}")
        elif t.get("symbol") != _occ_symbol(u, o): R.append(f"symbol {t.get('symbol')!r} does not match option fields ({_occ_symbol(u, o)})")
    entry, stop = t.get("entry_price"), t.get("stop")
    num = lambda x: isinstance(x, (int, float)) and not isinstance(x, bool) and x == x
    if not num(entry) or entry <= 0: R.append("missing or invalid entry_price (planned ask)"); entry = None
    if not num(stop): R.append("missing or invalid stop"); stop = None
    try: qty = int(t.get("qty", 0))
    except Exception: qty = 0
    if qty < 1: R.append("qty must be >= 1")
    if entry is not None and t.get("asset_type") == "option":
        cap = prof.get("max_premium_per_contract_usd")
        if cap and entry * 100 > cap + 1e-9: R.append(f"ask ${entry:.2f} x 100 = ${entry * 100:.2f} exceeds the ${cap:.2f} per-contract premium cap")
        from common import min_premium_usd
        mn = min_premium_usd(prof)
        if entry * 100 < mn - 1e-9: R.append(f"ask ${entry:.2f} x 100 = ${entry * 100:.2f} is below the ${mn:.0f} per-contract premium floor (band ${mn / 100:.2f}-${(cap or 0) / 100:.2f})")
    if entry is not None and stop is not None:
        if stop >= entry: R.append(f"stop {stop} must be below entry {entry}")
        else:
            pct = prof.get("premium_stop_pct", 0.2); floor = round(entry * (1 - pct), 2)
            if stop < floor - 1e-9: R.append(f"stop {stop} is looser than the -{pct:.0%} premium stop ({floor})")
            if qty >= 1:
                fee = L["fills"]["commission_per_contract_usd"] if t.get("asset_type") == "option" else 0.0
                risk = limits.option_risk(entry, stop, qty, fee) if t.get("asset_type") == "option" else round((entry - stop) * qty, 2)
                rem = limits.remaining_daily_budget(s, prof)["remaining_usd"]
                if risk > rem + 1e-9: R.append(f"qty {qty} x risk = ${risk:.2f} exceeds the remaining daily loss budget ${rem:.2f} (HARD max)")
    ts, tcap = t.get("time_stop_min"), prof.get("time_stop_minutes")
    if not num(ts) or ts <= 0: R.append("missing time_stop_min")
    elif tcap and ts > tcap: R.append(f"time_stop_min {ts} > {tcap} min limit")
    w = prof.get("windows_et", {}); last = hm(w.get("early_close_last_entry", "12:30") if today in EARLY_CLOSE else w.get("last_hour", ["15:00", "15:45"])[1])
    if now.astimezone(ET).time() >= last: R.append(f"past the last-entry time {last:%H:%M} ET")
    tp = trigger_problem(t)
    if tp: R.append(tp)
    return R

def _settle(f, t, res, waiting):
    t["executor_result"] = res
    jdump(P("APPROVED", "processed", os.path.basename(f)), t); os.remove(f)
    waiting.pop(os.path.basename(f), None)

def process_tickets(allow_closed=False, now=None, price_fn=None):
    """Desk path: RISK-APPROVED JSON tickets in APPROVED/*.json. Each one is gated (ticket_gate) -> REJECTED to processed/ with a reason,
    or waits (stays in APPROVED/) until its machine-checkable entry_trigger is met on a fresh underlying price and the option has a
    fresh two-sided quote, or expires; then it is filled by enter() (which still runs limits.check_entry). Paper only."""
    now = now or now_az(); price_fn = price_fn or underlying_price
    os.makedirs(P("APPROVED", "processed"), exist_ok=True); out = []
    wf = P("APPROVED", ".waiting.json")
    try: waiting = json.load(open(wf))
    except Exception: waiting = {}
    L, prof = load_limits(); w0 = json.dumps(waiting, sort_keys=True)
    for f in sorted(glob.glob(P("APPROVED", "*.json"))):
        name = os.path.basename(f); res = {"ticket": name, "time": iso(now)}
        try: t = json.load(open(f))
        except Exception as e: t = {"unreadable_ticket": True, "error": str(e), "raw": open(f, errors="replace").read()[:2000]}
        with ledger_lock(): reasons = ticket_gate(t, name, now) if "unreadable_ticket" not in t else ["unreadable ticket JSON"]
        tt = t if isinstance(t, dict) else {}
        if reasons:
            res["result"] = "REJECTED: " + "; ".join(reasons)
            log_skip("EXECUTOR", res["result"], tt.get("strategy"), {"ticket": f}, bool(tt.get("test")) or name.startswith("TEST-"))
            audit(f"Ticket {name} REJECTED at the fill-time gate: {'; '.join(reasons)}")
            _settle(f, t if isinstance(t, dict) else {"raw": t}, res, waiting); out.append(res); continue
        g = t["entry_trigger"]; wait_why = None; q = None
        px = None
        try: px = price_fn(g["symbol"])
        except Exception as e: wait_why = f"no underlying price ({e})"
        if wait_why is None:
            if not px: wait_why = f"no {g['symbol']} price available"
            elif not allow_closed and px.get("age_s", 0) > L["fills"]["max_quote_age_seconds"]: wait_why = f"{g['symbol']} price {px['age_s']:.0f}s old > {L['fills']['max_quote_age_seconds']}s"
            elif g["type"] == "price_above" and not px["price"] >= g["level"]: wait_why = f"trigger not met: {g['symbol']} {px['price']:.2f} < {g['level']} (price_above)"
            elif g["type"] == "price_below" and not px["price"] <= g["level"]: wait_why = f"trigger not met: {g['symbol']} {px['price']:.2f} > {g['level']} (price_below)"
        if wait_why is None:
            q = quote_for(t); ok, why = quote_ok(q, allow_closed)
            if not ok: wait_why = f"trigger met ({g['symbol']} {px['price']:.2f}) but no fillable option quote: {why}"
            elif t.get("asset_type") == "option" and q["ask"] * 100 > prof.get("max_premium_per_contract_usd", 1e9) + 1e-9:
                res["result"] = f"REJECTED: live ask ${q['ask']:.2f} x 100 exceeds the ${prof.get('max_premium_per_contract_usd')} per-contract premium cap at fill time"
                log_skip("EXECUTOR", res["result"], t.get("strategy"), {"ticket": f}, False); audit(f"Ticket {name} REJECTED at fill time: {res['result']}")
                _settle(f, t, res, waiting); out.append(res); continue
        if wait_why:
            first = name not in waiting
            waiting[name] = {"since": waiting.get(name, {}).get("since", iso(now)), "last_check": iso(now), "reason": wait_why}
            if first: audit(f"Ticket {name} WAITING (stays in APPROVED/ until its trigger is met or it expires {t.get('expires_at')}): {wait_why}")
            res["result"] = "WAITING: " + wait_why; out.append(res); continue
        p = enter(t, allow_closed=allow_closed, quote=q)
        res["result"] = f"FILLED {p['id']}" if p else "NOT FILLED (see SKIPPED_TRADES)"
        _settle(f, t, res, waiting); out.append(res)
    live = {n for n in waiting if os.path.exists(P("APPROVED", n))}
    waiting = {n: v for n, v in waiting.items() if n in live}
    if json.dumps(waiting, sort_keys=True) != w0 and (waiting or os.path.exists(wf)): jdump(wf, waiting)
    return out

if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "status":
        s = ledger.load(); ledger.roll_day(s)
        print(json.dumps({"equity": round(ledger.equity(s), 2), "cash": round(s["cash"], 2), "day_pnl": ledger.day_pnl(s),
                          "open": [(p["id"], p["symbol"], p["qty"], p["entry_price"]) for p in s["positions"]],
                          "kill": s["kill"], "busted": s["busted"], "goal_reached": s["goal_reached"], "broker": s["broker"]}, indent=2))
    elif cmd == "process-tickets": print(process_tickets())
    elif cmd == "manage": manage()
    elif cmd == "flatten":
        with ledger_lock(): s = ledger.load(); ledger.roll_day(s); flatten(s, sys.argv[2] if len(sys.argv) > 2 else "manual flatten")
    elif cmd == "kill":
        with ledger_lock(): s = ledger.load(); ledger.roll_day(s); trip_kill(s, sys.argv[2] if len(sys.argv) > 2 else "manual kill command")
    elif cmd == "reset":
        s, d = ledger.reset(float(sys.argv[2]) if len(sys.argv) > 2 else None); audit(f"Paper ledger reset to ${s['cash']:.2f}; old files archived in {d}."); print(d)
