#!/usr/bin/env python3
"""Multi-leg PAPER credit spreads on the local ledger (Renn approved Dec 15, 2026, 10:14 PM AZ: "Yes do it for spreads").
PAPER ONLY. No broker, no Webull, never live. Structures: SPY/QQQ/IWM 0DTE put credit spread, call credit spread, iron condor
(built by engine/premium_shadow.py from the live chain). Strategy tag "premium-credit-spreads" in STRATEGY_LAB/active.json;
paper fills happen only while its status is "active" (otherwise premium_shadow.py just logs).

Ledger model (PAPER_LEDGER/state.json positions, asset_type "spread"):
  open : cash += credit x 100 x qty - fees (commission per contract per leg)        [credit = sum short bid - sum long ask]
  mark : position value = -(cost to close) x 100 x qty, cost to close = sum(short ask - long bid), capped at the width
  close: cash -= cost x 100 x qty + fees; P&L = (credit - cost) x 100 x qty - all fees
  max loss = (width - credit) x 100 x qty + open and close fees. Counts as THE one open position and as risk_usd in the daily budget.
Files: PAPER_LEDGER/spread_fills.jsonl (OPEN/CLOSE with every leg quote) and PAPER_LEDGER/spread_trades.jsonl (closed spreads).
Guards: defined risk only (every short leg covered by a further-OTM long of the same right and expiry; no naked shorts; the general
short-options switch in limits.json stays false), max loss <= per-trade max ($100) and <= remaining daily budget, 1 position total,
options-income checklist (EV > 0 after costs and bid-ask, short strikes at/outside the expected move, ETF only = no earnings,
no short calls in the quarterly ETF ex-dividend window), no rolling, whole-spread exits only.
Exits: take profit when cost <= 50% of credit on 2 CONSECUTIVE valid marks (tp_confirm_hits, Dec 20, 2026); stop when loss reaches 2x credit (cost >= 3x credit); close everything by 15:50 ET
(1:50 PM AZ, before the 1:55 PM AZ flatten); kill switch closes it. Early assignment is recorded as a risk note only."""
import os, json, math
from datetime import datetime, timedelta, date
from common import (P, ET, AZ, LEDGER, now_az, iso, jappend, load_limits, audit, KILL_FILE, max_positions, EARLY_CLOSE, hm,
                    assert_paper, is_trading_day)
import ledger, limits, data, pretrade_checklist as PC

STRATEGY = "premium-credit-spreads"
FILLS = os.path.join(LEDGER, "spread_fills.jsonl")
TRADES = os.path.join(LEDGER, "spread_trades.jsonl")
ETFS = ("SPY", "QQQ", "IWM")
ENTRY_START_ET, ENTRY_END_ET = "10:00", "15:00"
EXIT_BEFORE_FLATTEN_MIN = 5
MAX_LEG_QUOTE_AGE_S = 900
TP_CONFIRM_MARKS = 2   # take profit needs 2 consecutive valid marks (Renn approved Dec 20, 2026); stop and 1:50 PM AZ flatten stay immediate
EM_MIN_FRACTION = 0.9
MAX_QTY = 10
CHAIN_FN = None      # tests inject a fake chain function; None = data.chain
SPOT_FN = None

def _chain(sym, exp): return (CHAIN_FN or data.chain)(sym, exp)
def _fee():
    L, _ = load_limits(); return float(L["fills"]["commission_per_contract_usd"])

def is_active():
    try: return json.load(open(P("STRATEGY_LAB", "active.json")))["strategies"].get(STRATEGY, {}).get("status") == "active"
    except Exception: return False

def is_spread(p): return p.get("asset_type") == "spread"

def legs_of(rec):
    out = []
    for v in rec["legs"]:
        out.append({"side": "sell", "right": v["right"], "strike": float(v["short"]), "expiry": rec["expiry"], "bid": float(v["short_bid"]), "ask": float(v["short_ask"])})
        out.append({"side": "buy", "right": v["right"], "strike": float(v["long"]), "expiry": rec["expiry"], "bid": float(v["long_bid"]), "ask": float(v["long_ask"])})
    return out

def verticals(legs):
    out = []
    for rt in ("P", "C"):
        sh = [l for l in legs if l["right"] == rt and l["side"] == "sell"]; lo = [l for l in legs if l["right"] == rt and l["side"] == "buy"]
        if sh and lo: out.append((sh[0], lo[0]))
    return out

def coverage_problems(legs):
    R = []
    if not legs: return ["no legs"]
    if any(l.get("side") not in ("sell", "buy") or l.get("right") not in ("P", "C") for l in legs): R.append("leg side/right invalid")
    if len({l.get("expiry") for l in legs}) != 1: R.append("legs have different expiries (only same-expiry spreads allowed)")
    for rt in ("P", "C"):
        sh = [l for l in legs if l.get("right") == rt and l.get("side") == "sell"]; lo = [l for l in legs if l.get("right") == rt and l.get("side") == "buy"]
        if len(sh) > 1 or len(lo) > 1: R.append(f"more than one {rt} short or long leg")
        if sh and not lo: R.append(f"naked short {rt} {sh[0]['strike']} (no covering long leg): not allowed")
        if lo and not sh: R.append(f"long {rt} wing without a short leg (not a credit spread)")
        if sh and lo:
            s, l = float(sh[0]["strike"]), float(lo[0]["strike"])
            if (rt == "P" and not l < s) or (rt == "C" and not l > s): R.append(f"long {rt} {l} does not cover short {rt} {s} (must be further OTM)")
    return R

def width_of(legs): return max([abs(float(s["strike"]) - float(l["strike"])) for s, l in verticals(legs)] or [0.0])
def credit_of(legs): return round(sum(l["bid"] for l in legs if l["side"] == "sell") - sum(l["ask"] for l in legs if l["side"] == "buy"), 2)
def close_cost_of(legs):
    c = sum(s["ask"] - l["bid"] for s, l in verticals(legs))
    return round(min(max(c, 0.0), width_of(legs)), 2)

def quote_problems(legs, max_age_s=MAX_LEG_QUOTE_AGE_S):
    """Sanity checks on leg quotes: rejects negative, crossed (bid > ask), stale, or inverted vertical quotes."""
    R = []
    for l in legs:
        b, a = float(l.get("bid") or 0), float(l.get("ask") or 0)
        if b < 0 or a < 0: R.append(f"negative quote on {l.get('right')} {l.get('strike')} ({b}/{a})")
        elif b > 0 and a > 0 and b > a + 1e-9: R.append(f"crossed quote on {l.get('right')} {l.get('strike')} (bid {b} > ask {a})")
        age = l.get("age_s")
        if max_age_s is not None and age is not None and float(age) > max_age_s:
            R.append(f"stale leg quote {float(age):.0f}s old (> {max_age_s}s)")
    for s, l in verticals(legs):
        sb, sa = float(s.get("bid") or 0), float(s.get("ask") or 0)
        lb, la = float(l.get("bid") or 0), float(l.get("ask") or 0)
        if sa > 0 and lb > 0 and sa <= lb + 1e-9:
            R.append(f"inverted vertical quote: short {s['right']} {s['strike']} ask {sa:.2f} <= long {l['strike']} bid {lb:.2f}")
        elif sb > 0 and lb > 0 and sb < lb - 1e-9:
            R.append(f"inverted vertical quote: short {s['right']} {s['strike']} bid {sb:.2f} < long {l['strike']} bid {lb:.2f}")
        elif sa > 0 and la > 0 and sa < la - 1e-9:
            R.append(f"inverted vertical quote: short {s['right']} {s['strike']} ask {sa:.2f} < long {l['strike']} ask {la:.2f}")
    return R

def breakevens(legs, credit):
    return [round(s["strike"] - credit, 2) if s["right"] == "P" else round(s["strike"] + credit, 2) for s, l in verticals(legs)]

def max_loss_usd(width, credit, n_legs, qty, fee):
    return round(((width - credit) * 100 + 2 * fee * n_legs) * qty, 2)

def exdiv_window(d):
    """Conservative quarterly ETF ex-dividend window (SPY/QQQ/IWM go ex around the 3rd Friday of Mar/Jun/Sep/Dec):
    the Thursday before through the Monday after. Short calls are not opened in it (early-assignment risk)."""
    if d.month not in (3, 6, 9, 12): return False
    first = date(d.year, d.month, 1); fri = first + timedelta(days=(4 - first.weekday()) % 7 + 14)
    return fri - timedelta(days=1) <= d <= fri + timedelta(days=3)

def exit_by(d):
    _, prof = load_limits(); w = prof["windows_et"]
    t = hm(w["early_close_flatten_by"] if d in EARLY_CLOSE else w["flatten_0dte_by"])
    return (datetime.combine(d, t) - timedelta(minutes=EXIT_BEFORE_FLATTEN_MIN)).time()

def leg_quotes(ch, legs):
    """Fresh bid/ask/age for each leg from a chain DataFrame. Returns a new legs list, or None if any leg is missing."""
    if ch is None: return None
    out = []
    for l in legs:
        m = ch[(ch.right == l["right"]) & ((ch.strike - float(l["strike"])).abs() < 1e-6)]
        if m.empty: return None
        r = m.iloc[0]; q = dict(l)
        q.update({"bid": float(r.bid or 0), "ask": float(r.ask or 0), "age_s": float(r["age_s"]) if "age_s" in m.columns else None,
                  "source": str(r["source"]) if "source" in m.columns else "chain"})
        out.append(q)
    return out

def _per_trade_max(prof, base):
    return min([x for x in (prof.get("max_risk_per_trade_usd"), (prof.get("max_risk_per_trade_pct") or 0) * base) if x] or [0])

def check_entry(rec, legs, qty, s, now=None):
    """Full gate for opening a paper spread. Never loosens anything. Returns dict(status, reasons, ...)."""
    now = now or now_az(); t_et = now.astimezone(ET); L, prof = load_limits(); R = []; fee = float(L["fills"]["commission_per_contract_usd"])
    if L.get("mode") != "paper" or L.get("live_trading_enabled") is not False: R.append("limits.json is not paper-only")
    if os.path.exists(KILL_FILE): R.append("manual KILL file present")
    pz = limits.pause_active()
    if pz: R.append(f"entries paused through {pz.get('until_date')}")
    if s["kill"].get("active"): R.append("kill switch active")
    if s.get("busted"): R.append("challenge BUSTED")
    if s.get("goal_reached"): R.append("goal reached")
    eq = ledger.equity(s); mp = max_positions(prof, eq)
    if len(s["positions"]) >= mp: R.append(f"open positions {len(s['positions'])} >= max {mp} (a spread or condor is 1 position; no rolling)")
    u = str(rec.get("underlying", "")).upper(); today = t_et.date().isoformat()
    if u not in ETFS: R.append(f"{u} is not SPY/QQQ/IWM (spreads are ETF-only: no earnings risk)")
    if f"{u} 0DTE" not in prof.get("base_universe", []): R.append(f"{u} 0DTE not in base_universe")
    if rec.get("expiry") != today: R.append(f"expiry {rec.get('expiry')} is not today {today} (0DTE only)")
    if not is_trading_day(t_et.date()) or t_et.date() in EARLY_CLOSE: R.append("not a full trading day (no spread entries on early-close days)")
    if not (hm(ENTRY_START_ET) <= t_et.time() < hm(ENTRY_END_ET)): R.append(f"outside spread entry window {ENTRY_START_ET}-{ENTRY_END_ET} ET")
    R += coverage_problems(legs)
    if any(l.get("bid", 0) <= 0 or l.get("ask", 0) <= 0 for l in legs): R.append("a leg has no two-sided quote")
    ages = [l.get("age_s") for l in legs if l.get("age_s") is not None]
    if ages and max(ages) > MAX_LEG_QUOTE_AGE_S: R.append(f"a leg quote is {max(ages):.0f}s old (> {MAX_LEG_QUOTE_AGE_S}s)")
    R += quote_problems(legs, max_age_s=None)
    credit = credit_of(legs); width = width_of(legs); n = len(legs)
    if credit <= 0: R.append(f"net credit {credit} <= 0")
    if width <= 0 or credit >= width: R.append(f"credit {credit} vs width {width} invalid")
    try: qty = int(qty)
    except Exception: qty = 0
    if qty < 1: R.append("qty must be >= 1")
    ml = max_loss_usd(width, credit, n, max(qty, 1), fee)
    rb = limits.remaining_daily_budget(s, prof); per_trade = _per_trade_max(prof, rb["day_start_equity"])
    if ml > per_trade + 1e-9: R.append(f"max loss USD {ml:.2f} > per-trade max USD {per_trade:.2f}")
    if ml > rb["remaining_usd"] + 1e-9: R.append(f"max loss USD {ml:.2f} > remaining daily loss budget USD {rb['remaining_usd']:.2f} (HARD max)")
    dstop = limits.daily_stop_usd(s, prof)
    if ledger.day_pnl(s) - ml < -dstop - 1e-9: R.append(f"day P&L USD {ledger.day_pnl(s):.2f} minus max loss USD {ml:.2f} would breach the daily stop USD -{dstop:.2f}")
    if s["cash"] < ml: R.append(f"cash USD {s['cash']:.2f} < max loss USD {ml:.2f} (no margin)")
    ck = PC.checklist({"legs": legs, "credit": credit, "qty": max(qty, 1), "win_prob": rec.get("p_win_est")}, fee=fee, per_trade_max=per_trade)
    R += ck["rejects"]
    if ck["items"].get("ev_after_costs_usd") is None: R.append("checklist: EV after costs not computed (no win estimate)")
    em, spot = rec.get("expected_move"), rec.get("spot"); em_note = []
    if not em or not spot: R.append("expected move / spot missing")
    else:
        for sh, lo in verticals(legs):
            dist = abs(sh["strike"] - spot); where = "outside" if dist >= em else "inside"
            em_note.append(f"short {sh['right']} {sh['strike']} is {dist:.2f} from spot, {where} the expected move {em:.2f}")
            if dist < EM_MIN_FRACTION * em: R.append(f"short {sh['right']} {sh['strike']} sits inside {EM_MIN_FRACTION:.0%} of the expected move ({dist:.2f} < {EM_MIN_FRACTION * em:.2f})")
    if exdiv_window(t_et.date()) and any(l["side"] == "sell" and l["right"] == "C" for l in legs):
        R.append("short call inside the quarterly ETF ex-dividend window (early-assignment risk)")
    return {"status": "FAIL" if R else "PASS", "reasons": R, "credit": credit, "width": width, "qty": qty, "max_loss_usd": ml,
            "risk_usd": ml, "per_trade_max": per_trade, "daily_budget": rb, "checklist": ck, "expected_move_note": em_note,
            "earnings": "n/a (ETF)", "ex_dividend": "quarterly ETF window checked"}

def size_for(legs, s, prof, fee):
    per = max_loss_usd(width_of(legs), credit_of(legs), len(legs), 1, fee)
    if per <= 0: return 0
    rb = limits.remaining_daily_budget(s, prof); cap = min(_per_trade_max(prof, rb["day_start_equity"]), rb["remaining_usd"])
    return int(min(MAX_QTY, math.floor(cap / per + 1e-9)))

def open_spread(s, rec, legs, qty, chk, test=False):
    assert_paper(); fee = _fee(); n = len(legs); credit = chk["credit"]; width = chk["width"]
    fees = round(fee * n * qty, 2)
    s["seq"] += 1; pid = f"{now_az():%Y%m%d}-{s['seq']:04d}"
    cc = close_cost_of(legs)
    desc = "/".join(f"{'-' if l['side'] == 'sell' else '+'}{l['strike']:g}{l['right']}" for l in legs)
    p = {"id": pid, "asset_type": "spread", "side": "CREDIT", "strategy": STRATEGY, "structure": rec["strategy"].split("-", 1)[1],
         "underlying": rec["underlying"], "symbol": f"{rec['underlying']} {rec['expiry']} {desc}", "expiry": rec["expiry"], "legs": legs,
         "qty": qty, "credit": credit, "width": width, "max_loss_usd": chk["max_loss_usd"], "risk_usd": chk["max_loss_usd"],
         "max_profit_usd": round((credit * 100 - 2 * fee * n) * qty, 2), "breakevens": breakevens(legs, credit),
         "tp_cost": math.floor(credit * 50 + 1e-9) / 100, "stop_cost": round(min(3.0 * credit, width), 2),
         "tp_confirm_hits": 0,
         "entry_time": iso(), "entry_close_cost": cc, "last_close_cost": cc, "last_mark_time": iso(), "fees_paid": fees,
         "equity_at_entry": round(ledger.equity(s), 2), "limits_check": chk["status"], "checklist": chk["checklist"]["items"],
         "expected_move": rec.get("expected_move"), "spot_at_entry": rec.get("spot"), "expected_move_note": chk["expected_move_note"],
         "p_win_est": rec.get("p_win_est"), "ev_after_costs_usd": chk["checklist"]["items"].get("ev_after_costs_usd"),
         "assignment_risk_note": "American-style legs: a short leg that goes ITM can be assigned early (paper: risk note only). The long wing caps the loss; the desk closes the whole spread by 1:50 PM AZ.",
         "window": "midday", "test": bool(test)}
    s["cash"] = round(s["cash"] + credit * 100 * qty - fees, 2); s["positions"].append(p); s["day"]["trades"] += 1
    jappend(FILLS, {"time": iso(), "side": "OPEN", "position_id": pid, "symbol": p["symbol"], "qty": qty, "credit": credit, "fees": fees,
                    "legs": legs, "strategy": STRATEGY, "structure": p["structure"], "test": bool(test)})
    audit(f"PAPER SPREAD OPEN {qty} x {p['symbol']} ({p['structure']}) credit {credit:.2f} (shorts at bid, longs at ask), width {width:g}, "
          f"max loss USD {p['max_loss_usd']:.2f}, max profit USD {p['max_profit_usd']:.2f}, breakevens {p['breakevens']}, EV after costs USD {p['ev_after_costs_usd']}. "
          f"TP at cost {p['tp_cost']:.2f}, stop at cost {p['stop_cost']:.2f}, close by 1:50 PM AZ. Limits PASS. Position {pid}.")
    ledger.log_equity(s, f"open spread {pid}"); ledger.save(s)
    return p

def close_spread(s, p, cost, reason, legs_q=None):
    fee = _fee(); n = len(p["legs"]); qty = p["qty"]
    cost = round(min(max(float(cost), 0.0), p["width"]), 2)
    close_fees = round(fee * n * qty, 2)
    s["cash"] = round(s["cash"] - cost * 100 * qty - close_fees, 2)
    pnl = round((p["credit"] - cost) * 100 * qty - p["fees_paid"] - close_fees, 2)
    s["realized_total"] = round(s["realized_total"] + pnl, 2)
    if s.get("day"): s["day"]["realized"] = round(s["day"]["realized"] + pnl, 2)
    s["positions"] = [x for x in s["positions"] if x["id"] != p["id"]]
    rec = dict(p); rec.update({"exit_cost": cost, "exit_price": cost, "exit_time": iso(), "exit_reason": reason, "exit_legs": legs_q,
                               "pnl": pnl, "r_multiple": round(pnl / p["max_loss_usd"], 2) if p["max_loss_usd"] else None,
                               "fees_total": round(p["fees_paid"] + close_fees, 2), "last_close_cost": cost})
    jappend(FILLS, {"time": iso(), "side": "CLOSE", "position_id": p["id"], "symbol": p["symbol"], "qty": qty, "cost": cost, "fees": close_fees,
                    "legs": legs_q, "reason": reason, "strategy": STRATEGY, "test": p.get("test", False)})
    jappend(TRADES, rec)
    audit(f"PAPER SPREAD CLOSE {qty} x {p['symbol']} at cost {cost:.2f} (shorts at ask, longs at bid; whole spread, no legging out). "
          f"Reason: {reason}. P&L USD {pnl:+.2f} ({rec['r_multiple']}R of max loss USD {p['max_loss_usd']:.2f}). Position {p['id']}.")
    ledger.log_equity(s, f"close spread {p['id']}"); ledger.save(s)
    if pnl < 0:
        try:
            import reports as _rep
            _rep.loss_review(rec)
        except Exception as e:
            audit(f"spread loss_review error for {p['id']}: {type(e).__name__}: {e}")
    return rec

def _spot(sym):
    try:
        if SPOT_FN: return SPOT_FN(sym)
        df = data.bars(sym, "1m", "1d")
        return float(df.Close.iloc[-1]) if not df.empty else None
    except Exception: return None

def mark(p):
    """Fresh conservative cost to close (shorts at ask, longs at bid) or (None, legs) when any leg is missing, stale, crossed, or inverted."""
    try: ch = _chain(p["underlying"], p["expiry"])
    except Exception: ch = None
    lq = leg_quotes(ch, p["legs"])
    if not lq or any(l["ask"] <= 0 for l in lq if l["side"] == "sell"): return None, lq
    if quote_problems(lq): return None, lq
    return close_cost_of(lq), lq

def manage(s, t_et=None, allow_closed=False):
    """Mark every open spread and take exits. Called by executor.manage() under the ledger lock. Each spread is handled in its own
    try/except; the end-of-day close never needs data (falls back to the last mark)."""
    t_et = t_et or now_az().astimezone(ET); out = []; today = t_et.date().isoformat()
    for p in [x for x in s["positions"] if is_spread(x)]:
        try: cost, lq = mark(p)
        except Exception as e:
            cost, lq = None, None; audit(f"spread mark error for {p['id']} (kept last mark): {type(e).__name__}: {e}")
        if cost is not None:
            p["last_close_cost"] = cost; p["last_mark_time"] = iso(); p["last_mark_legs"] = lq
        late = p["expiry"] < today or (p["expiry"] == today and t_et.time() >= exit_by(t_et.date())) or allow_closed
        try:
            if late:
                use = cost if cost is not None else p["last_close_cost"]
                out.append(close_spread(s, p, use, "spread end-of-day close (flat by 1:55 PM AZ)" + ("" if cost is not None else "; no live quote, closed at last mark"), lq)); continue
            if cost is None:
                # bad / stale / crossed / inverted / missing quote: not a valid mark, so it breaks the TP confirmation streak (reset to 0)
                if int(p.get("tp_confirm_hits") or 0):
                    audit(f"SPREAD TP confirm reset to 0 for {p['id']}: mark skipped (no valid quote); needs 2 consecutive valid marks")
                p["tp_confirm_hits"] = 0; continue
            if cost >= p["stop_cost"] - 1e-9:   # stop is IMMEDIATE on 1 valid mark (checked before TP)
                out.append(close_spread(s, p, cost, f"stop: loss reached 2x credit (cost {cost:.2f} >= {p['stop_cost']:.2f})", lq)); continue
            if cost <= p["tp_cost"] + 1e-9:
                hits = int(p.get("tp_confirm_hits") or 0) + 1; p["tp_confirm_hits"] = hits
                if hits < TP_CONFIRM_MARKS:
                    audit(f"SPREAD TP confirm {hits}/{TP_CONFIRM_MARKS} {p['id']} {p['symbol']}: cost {cost:.2f} <= 50% of credit {p['credit']:.2f}; not closed yet, needs {TP_CONFIRM_MARKS} consecutive valid marks")
                    continue
                out.append(close_spread(s, p, cost, f"take profit: cost {cost:.2f} <= 50% of credit {p['credit']:.2f} (confirmed on {hits} consecutive valid marks)", lq)); continue
            p["tp_confirm_hits"] = 0   # valid mark above TP: streak broken
            if cost >= p["stop_cost"] - 1e-9: out.append(close_spread(s, p, cost, f"stop: loss reached 2x credit (cost {cost:.2f} >= {p['stop_cost']:.2f})", lq)); continue
            sp = _spot(p["underlying"])
            if sp is not None and not p.get("assignment_flag"):
                itm = [l for l in p["legs"] if l["side"] == "sell" and ((l["right"] == "P" and sp < l["strike"]) or (l["right"] == "C" and sp > l["strike"]))]
                if itm:
                    p["assignment_flag"] = iso()
                    audit(f"SPREAD RISK NOTE {p['id']}: short {itm[0]['right']} {itm[0]['strike']} is in the money (spot {sp:.2f}); early assignment possible on a real account. Paper: no action beyond the normal exits.")
        except Exception as e:
            audit(f"spread exit error for {p['id']}: {type(e).__name__}: {e}")
    return out

def flatten_one(s, p, reason):
    try: cost, lq = mark(p)
    except Exception: cost, lq = None, None
    return close_spread(s, p, cost if cost is not None else p["last_close_cost"], reason + ("" if cost is not None else " (no live quote; last mark)"), lq)

def try_enter(cands, chains, log=print, now=None):
    """Open at most one paper spread from the shadow candidates (best EV per USD of max loss first). Returns the position or None."""
    if not is_active() or not cands: return None
    from common import ledger_lock
    L, prof = load_limits(); fee = float(L["fills"]["commission_per_contract_usd"])
    with ledger_lock():
        s = ledger.load(); ledger.roll_day(s)
        if s["positions"]: log("SPREAD entry skipped: the one position slot is taken"); return None
        why_all = []
        for rec in sorted(cands, key=lambda r: -(r["ev_after_costs_usd"] / max(r["max_loss_usd"], 1))):
            legs = legs_of(rec)
            ch = chains.get(rec["underlying"])
            legs = (leg_quotes(ch, legs) if ch is not None else None) or legs
            qty = size_for(legs, s, prof, fee)
            chk = check_entry(rec, legs, max(qty, 1), s, now)
            if qty < 1: chk["reasons"].append("no qty fits the per-trade / remaining budget"); chk["status"] = "FAIL"
            if chk["status"] == "PASS":
                p = open_spread(s, rec, legs, qty, chk)
                log(f"SPREAD PAPER FILL {p['id']}: {qty} x {p['symbol']} credit {p['credit']:.2f}, max loss USD {p['max_loss_usd']:.2f}")
                return p
            why_all.append(f"{rec['strategy']}: {'; '.join(chk['reasons'][:3])}")
        log("SPREAD no entry: " + " | ".join(why_all)[:900])
    return None
