#!/usr/bin/env python3
"""SHADOW defined-risk premium selling (Dec 15, 2026, Renn's options-income guide). PAPER ONLY. Places NO orders and never
touches the ledger. Every 15 min in session it prices hypothetical SPY/QQQ/IWM 0DTE put credit spreads, call credit spreads and
iron condors from the live chain and logs them to STRATEGY_LAB/premium_shadow.jsonl; later passes mark open hypothetical spreads
and close them at ~50% of max profit, at a loss of 2x the credit, or at 1:55 PM AZ.

Why shadow: the paper ledger is single-leg and long-only (limits.json allowed_sides = BUY, short_options = false), and multi-leg
fills, marks and the kill-switch flatten are not built or tested. Turning these into paper fills needs that work first.

Structure (never naked): short strike = the strike nearest 1.0 x expected move OTM (expected move = S x ATM IV x sqrt(T)),
wing 1 strike further OTM. Credit = short bid - long ask (worst case). Max loss = (width - credit) x 100 + fees."""
import os, json, math, time
from common import P, ET, now_az, iso, jappend, jlines, load_limits
import data, pretrade_checklist as PC

LOG = P("STRATEGY_LAB", "premium_shadow.jsonl")
SYMS = ("SPY", "QQQ", "IWM")
EVERY_MIN = 15
FEE = 0.03

def _mid(r):
    b, a = float(r.bid or 0), float(r.ask or 0)
    return (b + a) / 2 if b > 0 and a > 0 else None

def _row(ch, right, strike):
    m = ch[(ch.right == right) & ((ch.strike - strike).abs() < 1e-6)]
    return None if m.empty else m.iloc[0]

def build(sym, ch, spot, now_et, expiry, per_trade_max):
    T = PC.years_to_expiry(expiry, now_et)
    atm = ch[(ch.strike - spot).abs() <= max(1.0, spot * 0.002)]
    ivs = []
    for _, r in atm.iterrows():
        m = _mid(r)
        iv = float(r.impliedVolatility or 0) if "impliedVolatility" in ch.columns else 0
        if (iv <= 0.01 or iv > 3) and m: iv = PC.implied_vol(m, spot, float(r.strike), T, r.right) or 0
        if 0.01 < iv <= 3: ivs.append(iv)
    if not ivs: return [], "no ATM IV"
    iv = sorted(ivs)[len(ivs) // 2]
    em = PC.expected_move(spot, iv, T)
    def vertical(right):
        target = spot - em if right == "P" else spot + em
        side = ch[(ch.right == right) & ((ch.strike <= spot) if right == "P" else (ch.strike >= spot))].copy()
        if side.empty: return None
        side["dist"] = (side.strike - target).abs()
        s = side.sort_values(["dist", "strike"]).iloc[0]
        ks = float(s.strike)
        cands = ch[(ch.right == right) & ((ch.strike < ks) if right == "P" else (ch.strike > ks))].copy()
        if cands.empty: return None
        cands["dist"] = (cands.strike - ks).abs()
        w = cands.sort_values(["dist", "strike"]).iloc[0]
        sb, sa, wb, wa = float(s.bid or 0), float(s.ask or 0), float(w.bid or 0), float(w.ask or 0)
        if sb <= 0 or wa <= 0: return None
        if (sa > 0 and sb > sa) or (wb > 0 and wb > wa) or (sa > 0 and wb > 0 and sa <= wb) or (wb > 0 and sb < wb) or (sa > 0 and sa < wa): return None
        credit = round(sb - wa, 2)
        width = abs(ks - float(w.strike))
        if credit <= 0 or width <= 0: return None
        d = PC.bs_delta(spot, ks, T, iv, right)
        return {"right": right, "short": ks, "long": float(w.strike), "short_bid": sb, "short_ask": sa, "long_bid": wb, "long_ask": wa,
                "credit": credit, "width": width, "short_delta": round(d, 3) if d is not None else None,
                "short_outside_em": abs(ks - spot) >= em}
    put, call = vertical("P"), vertical("C")
    out = []
    for name, legs in (("put-credit-spread", [put]), ("call-credit-spread", [call]), ("iron-condor", [put, call])):
        if any(l is None for l in legs): continue
        credit = round(sum(l["credit"] for l in legs), 2)
        width = max(l["width"] for l in legs)
        n_legs = 2 * len(legs)
        max_loss = round((width - credit) * 100 + 2 * FEE * n_legs, 2)
        p_win = max(0.0, 1.0 - sum(abs(l["short_delta"] if l["short_delta"] is not None else 0.5) for l in legs))
        tp = 0.5 * credit * 100
        sl = min(2.0 * credit, width - credit) * 100
        costs = 2 * FEE * n_legs + sum((l["short_ask"] - l["short_bid"]) + (l["long_ask"] - l["long_bid"]) for l in legs) * 100
        ev = round(p_win * tp - (1 - p_win) * sl - costs, 2)
        rec = {"strategy": sym + "-" + name, "underlying": sym, "expiry": expiry, "spot": round(spot, 2), "iv_atm": round(iv, 4),
               "expected_move": round(em, 2), "legs": legs, "credit": credit, "width": width, "max_loss_usd": max_loss,
               "p_win_est": round(p_win, 3), "ev_after_costs_usd": ev, "costs_usd": round(costs, 2),
               "take_profit_cost": round(0.5 * credit, 2), "stop_cost": round(3.0 * credit, 2), "status": "open", "shadow": True}
        why = []
        if max_loss > per_trade_max: why.append("max loss %.2f > %.2f" % (max_loss, per_trade_max))
        if ev <= 0: why.append("EV %.2f <= 0" % ev)
        rec["would_trade"] = not why; rec["skip_reasons"] = why
        out.append(rec)
    return out, ""

def mark(records, chains):
    for r in records:
        if r.get("status") != "open" or r.get("kind") != "entry": continue
        ch = chains.get(r["underlying"])
        if ch is None: r["tp_confirm_hits"] = 0; continue   # no chain = no valid mark: breaks the TP streak
        cost = 0.0; ok = True
        for l in r["legs"]:
            s, w = _row(ch, l["right"], l["short"]), _row(ch, l["right"], l["long"])
            if s is None or w is None: ok = False; break
            sb, sa, wb, wa = float(s.bid or 0), float(s.ask or 0), float(w.bid or 0), float(w.ask or 0)
            if sa <= 0 or (sb > 0 and sb > sa) or (wa > 0 and wb > wa) or (wb > 0 and sa <= wb) or (sb > 0 and wb > 0 and sb < wb) or (wa > 0 and sa < wa):
                ok = False; break
            cost += sa - wb
        if not ok: r["tp_confirm_hits"] = 0; continue   # bad / crossed / inverted quote: breaks the TP streak (reset to 0)
        r["last_close_cost"] = round(cost, 2); r["last_mark"] = iso()
        now_et = now_az().astimezone(ET)
        reason = None
        late = (now_et.hour, now_et.minute) >= (15, 55) or now_et.date().isoformat() > r["expiry"]
        # same 2-tick TP confirmation as engine/spreads.py (Dec 20, 2026): stop and time exits stay IMMEDIATE on 1 valid mark
        if cost - r["credit"] >= 2.0 * r["credit"] - 1e-9: reason = "stop: loss 2x credit"
        elif late: reason = "closed by 1:55 PM AZ"
        elif cost <= r["take_profit_cost"] + 1e-9:
            r["tp_confirm_hits"] = int(r.get("tp_confirm_hits") or 0) + 1
            if r["tp_confirm_hits"] >= 2: reason = "take profit ~50% of max profit (confirmed on 2 consecutive valid marks)"
        else:
            r["tp_confirm_hits"] = 0
        if reason:
            n_legs = 2 * len(r["legs"])
            r.update({"status": "closed", "exit_cost": round(cost, 2), "exit_reason": reason, "exit_time": iso(),
                      "pnl_usd": round((r["credit"] - cost) * 100 - 2 * FEE * n_legs, 2)})

_LAST = {"slot": None}

def _mark_pass(chains=None, log=print):
    if not os.path.exists(LOG): return
    recs = jlines(LOG)
    opens = [r for r in recs if r.get("kind") == "entry" and r.get("status") == "open"]
    if not opens or _over_budget() or data.hung_threads() > 0: return
    chains = dict(chains or {})
    for r in opens:
        sym = r["underlying"]
        if sym not in chains:
            try: chains[sym] = data.chain(sym, r["expiry"])
            except Exception: chains[sym] = None
    mark(recs, chains)
    tmp = LOG + ".tmp"
    with open(tmp, "w") as f:
        for r in recs: f.write(json.dumps(r, default=str) + "\n")
    os.replace(tmp, LOG)

BUDGET_S = 60          # wall-clock budget for one shadow pass; never lets shadow work stall the trading loop
_T0 = {"t": 0.0}
def _over_budget(): return time.time() - _T0["t"] > BUDGET_S

def jl_today_entries(slot):
    out = []
    try:
        for line in open(LOG):
            try: r = json.loads(line)
            except Exception: continue
            if r.get("kind") == "entry" and r.get("slot") == slot: out.append(r)
    except FileNotFoundError: pass
    return out

def scan(log=print):
    _T0["t"] = time.time()
    if data.hung_threads() > 0:
        log("PREMIUM-SHADOW skipped: %d timed-out data threads still stuck" % data.hung_threads()); return
    t = now_az(); t_et = t.astimezone(ET)
    slot = t.strftime("%Y-%m-%d %H:") + "%02d" % ((t.minute // EVERY_MIN) * EVERY_MIN)
    if _LAST["slot"] == slot:
        _mark_pass(log=log); return
    _LAST["slot"] = slot
    L, prof = load_limits()
    per_trade_max = float(prof.get("max_loss_per_trade_usd") or 100.0)
    today = t_et.date().isoformat()
    chains = {}
    for sym in SYMS:
        if _over_budget(): log("PREMIUM-SHADOW: time budget %ds used; rest skipped this pass" % BUDGET_S); break
        try:
            df = data.bars(sym, "1m", "1d")
            if df.empty: log("PREMIUM-SHADOW %s: no bars" % sym); continue
            spot = float(df.Close.iloc[-1])
            if today not in data.expirations(sym): log("PREMIUM-SHADOW %s: no 0DTE expiry today" % sym); continue
            ch = data.chain(sym, today)
            if ch is None or not len(ch): log("PREMIUM-SHADOW %s: no chain" % sym); continue
            chains[sym] = ch
            recs, why = build(sym, ch, spot, t_et, today, per_trade_max)
            if why: log("PREMIUM-SHADOW %s: %s" % (sym, why))
            for r in recs:
                r.update({"kind": "entry", "time": iso(t), "slot": slot})
                jappend(LOG, r)
                log("PREMIUM-SHADOW %s: credit %s width %s max loss $%s EV $%s would_trade=%s %s (shadow, no order)" % (
                    r["strategy"], r["credit"], r["width"], r["max_loss_usd"], r["ev_after_costs_usd"], r["would_trade"], r["skip_reasons"]))
        except Exception as e:
            log("PREMIUM-SHADOW %s: error %s: %s" % (sym, type(e).__name__, e))
    _mark_pass(chains, log)
    try:
        import spreads
        if spreads.is_active():
            cands = [r for r in jl_today_entries(slot) if r.get("would_trade")]
            if cands: spreads.try_enter(cands, chains, log)
    except Exception as e:
        log("SPREAD entry error (skipped): %s: %s" % (type(e).__name__, e))
