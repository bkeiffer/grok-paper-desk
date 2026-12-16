#!/usr/bin/env python3
"""Pre-trade checklist from the options-income guide (DESK_RULES/options_income_rules.md, section 21). PAPER ONLY, offline math.
Used by PIPELINE/validate.py for every stage-4 / stage-5 ticket. Never places anything.

checklist(d, ...) -> {"items": {...}, "rejects": [...], "warnings": [...]}
Rejects (hard): computed EV after costs <= 0; planned max loss > the per-trade max (the daily hard max, $100 at $2,000);
a spread/condor with a short leg that has no bought wing (naked). Missing optional inputs only produce warnings."""
import math
from datetime import datetime, date

R = 0.04

def _ncdf(x): return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))

def num(x): return isinstance(x, (int, float)) and not isinstance(x, bool) and x == x

def bs_price(S, K, T, iv, right):
    if T <= 1e-6 or iv <= 0: return max(0.0, (S - K) if right == "C" else (K - S))
    sq = iv * math.sqrt(T)
    d1 = (math.log(S / K) + (R + 0.5 * iv * iv) * T) / sq; d2 = d1 - sq
    if right == "C": return S * _ncdf(d1) - K * math.exp(-R * T) * _ncdf(d2)
    return K * math.exp(-R * T) * _ncdf(-d2) - S * _ncdf(-d1)

def bs_delta(S, K, T, iv, right):
    if not (S and K and iv) or S <= 0 or K <= 0 or iv <= 0: return None
    if T <= 1e-6: return (1.0 if S > K else 0.0) if right == "C" else (-1.0 if S < K else 0.0)
    d1 = (math.log(S / K) + (R + 0.5 * iv * iv) * T) / (iv * math.sqrt(T))
    return _ncdf(d1) if right == "C" else _ncdf(d1) - 1.0

def implied_vol(price, S, K, T, right):
    if not price or price <= 0 or T <= 1e-6: return None
    lo, hi = 1e-3, 5.0
    if not (bs_price(S, K, T, lo, right) - 1e-6 <= price <= bs_price(S, K, T, hi, right) + 1e-6): return None
    for _ in range(80):
        mid = (lo + hi) / 2
        if bs_price(S, K, T, mid, right) > price: hi = mid
        else: lo = mid
    return (lo + hi) / 2

def years_to_expiry(expiry, now_et):
    e = date.fromisoformat(str(expiry)[:10])
    close = datetime.combine(e, datetime.min.time()).replace(hour=16, tzinfo=now_et.tzinfo)
    return max(60.0, (close - now_et).total_seconds()) / (365.0 * 86400.0)

def expected_move(S, iv, T): return S * iv * math.sqrt(T) if (S and iv and T) else None

def checklist(d, fee=0.03, per_trade_max=100.0, now_et=None, quote=None):
    if d.get("legs"): return spread_checklist(d, fee, per_trade_max, now_et)
    out = {"items": {}, "rejects": [], "warnings": []}
    it = out["items"]
    o = d.get("option") or {}
    try: qty = int(d.get("qty") or 0)
    except Exception: qty = 0
    entry, stop, target = d.get("entry_price"), d.get("stop"), d.get("target")
    right, K = o.get("right"), o.get("strike")
    S = d.get("underlying_price") if num(d.get("underlying_price")) else d.get("spot")
    # 1. write the trade down
    it["strike"] = K; it["debit"] = entry
    if num(entry) and num(K) and right in ("C", "P"):
        it["breakeven"] = round(K + entry, 2) if right == "C" else round(K - entry, 2)
    if num(entry) and num(stop) and qty >= 1 and stop < entry:
        it["planned_max_loss_usd"] = round(((entry - stop) * 100 + 2 * fee) * qty, 2)
        it["expiry_max_loss_usd"] = round((entry * 100 + fee) * qty, 2)
    if num(entry) and num(target) and qty >= 1 and target > entry:
        it["planned_win_usd"] = round(((target - entry) * 100 - 2 * fee) * qty, 2)
    bid, ask = (quote.get("bid"), quote.get("ask")) if quote else (d.get("bid"), d.get("ask"))
    spread = (ask - bid) if (num(bid) and num(ask) and ask >= bid) else None
    it["bid_ask_spread"] = spread
    it["round_trip_fees_usd"] = round(2 * fee * qty, 2) if qty else None
    # 2. delta / IV / expected move / IV rank
    iv = d.get("iv"); T = None
    if o.get("expiry") and now_et is not None:
        try: T = years_to_expiry(o["expiry"], now_et)
        except Exception: T = None
    if not num(iv) and num(S) and num(K) and T and right in ("C", "P"):
        mid = ((bid + ask) / 2) if (num(bid) and num(ask) and bid > 0) else entry
        iv = implied_vol(mid, float(S), float(K), T, right) if num(mid) else None
    it["iv"] = round(iv, 4) if num(iv) else None
    delta = d.get("delta")
    if not num(delta) and num(S) and num(K) and num(iv) and T and right in ("C", "P"):
        delta = bs_delta(float(S), float(K), T, iv, right)
    it["delta"] = round(delta, 3) if num(delta) else None
    it["p_itm_approx"] = round(abs(delta), 3) if num(delta) else None
    em = expected_move(S, iv, T) if (num(S) and num(iv) and T) else None
    it["expected_move"] = round(em, 2) if em else None
    if em and num(S) and num(K): it["strike_vs_expected_move"] = "inside" if abs(K - S) <= em else "outside"
    it["iv_rank"] = d.get("iv_rank", "not available (no 52-week IV history stored)")
    # earnings / ex-dividend
    u = str(d.get("underlying") or d.get("ticker") or "").upper()
    if u in ("SPY", "QQQ", "IWM", "DIA"):
        it["earnings"] = "n/a (ETF)"
        it["ex_dividend"] = d.get("ex_dividend", "not checked (ETF long option: no assignment risk to a long holder)")
    else:
        it["earnings"] = d.get("earnings_date", "NOT CHECKED"); it["ex_dividend"] = d.get("ex_dividend", "NOT CHECKED")
        if "earnings_date" not in d: out["warnings"].append("checklist: earnings date not checked for this single name")
    # 3. EV after costs
    p, src = d.get("win_prob"), "ticket win_prob"
    if not num(p): p, src = d.get("lab_win_rate"), "ticket lab_win_rate"
    if num(p) and 0 <= p <= 1 and "planned_win_usd" in it and "planned_max_loss_usd" in it:
        cost = (spread * 100 * qty) if spread else 0.0
        ev = p * it["planned_win_usd"] - (1 - p) * it["planned_max_loss_usd"] - cost
        it.update({"win_prob_used": p, "win_prob_source": src, "ev_after_costs_usd": round(ev, 2)})
        if ev <= 0: out["rejects"].append(f"checklist EV after costs ${ev:.2f} <= 0 (p={p:.2f} from {src}, spread cost ${cost:.2f})")
    else:
        it["ev_after_costs_usd"] = None
        out["warnings"].append("checklist: EV not computed (ticket has no win_prob / lab_win_rate); ANALYST should add win_prob")
    # 4. size by max loss
    if "planned_max_loss_usd" in it and it["planned_max_loss_usd"] > per_trade_max + 1e-9:
        out["rejects"].append(f"checklist planned max loss ${it['planned_max_loss_usd']:.2f} > per-trade max ${per_trade_max:.2f}")
    it["streak5_safe_loss_usd"] = round(per_trade_max / 5.0, 2)
    if "planned_max_loss_usd" in it and it["planned_max_loss_usd"] > per_trade_max / 5.0 + 1e-9:
        out["warnings"].append(f"checklist: planned max loss ${it['planned_max_loss_usd']:.2f} > streak-safe ${per_trade_max / 5.0:.2f} (5 losses in a row would exceed the daily max; planning note)")
    # 5. exits
    it["exits"] = {"stop": stop, "target": target, "time_stop_min": d.get("time_stop_min"), "flat_by": "1:55 PM AZ"}
    it["correlated_positions"] = "SPY/QQQ/IWM are correlated and count as one; desk max 1 open position"
    return out

def spread_checklist(d, fee, per_trade_max, now_et):
    out = {"items": {}, "rejects": [], "warnings": []}
    it = out["items"]; legs = d["legs"]
    try: qty = int(d.get("qty") or 1)
    except Exception: qty = 1
    credit = d.get("credit")
    sells = [l for l in legs if l.get("side") == "sell"]; buys = [l for l in legs if l.get("side") == "buy"]
    widths = []
    for rt in ("P", "C"):
        s_ = [l for l in sells if l.get("right") == rt]; b_ = [l for l in buys if l.get("right") == rt]
        if len(s_) != len(b_):
            out["rejects"].append(f"checklist: short {rt} leg without a bought {rt} wing (naked short not allowed)"); return out
        if s_: widths.append(abs(float(s_[0]["strike"]) - float(b_[0]["strike"])))
    if not num(credit) or credit <= 0 or not widths:
        out["rejects"].append("checklist: spread needs a positive credit and a width"); return out
    width = max(widths); n = len(legs)
    max_loss = round(((width - credit) * 100 + 2 * fee * n) * qty, 2)
    it.update({"credit": credit, "width": width, "max_profit_usd": round((credit * 100 - 2 * fee * n) * qty, 2), "max_loss_usd": max_loss,
               "take_profit_at_pct_of_credit": 50, "stop_at_loss_x_credit": 2, "close_by": "1:55 PM AZ"})
    ps = [l["strike"] for l in sells if l.get("right") == "P"]; cs = [l["strike"] for l in sells if l.get("right") == "C"]
    it["breakevens"] = ([round(ps[0] - credit, 2)] if ps else []) + ([round(cs[0] + credit, 2)] if cs else [])
    if max_loss > per_trade_max + 1e-9: out["rejects"].append(f"checklist spread max loss ${max_loss:.2f} > per-trade max ${per_trade_max:.2f}")
    p = d.get("win_prob")
    if num(p):
        tp = 0.5 * credit * 100 * qty; sl = min(2 * credit, width - credit) * 100 * qty
        costs = 2 * fee * n * qty + sum(max(0.0, (l.get("ask") or 0) - (l.get("bid") or 0)) for l in legs) * 100 * qty
        ev = p * tp - (1 - p) * sl - costs
        it["ev_after_costs_usd"] = round(ev, 2)
        if ev <= 0: out["rejects"].append(f"checklist spread EV after costs ${ev:.2f} <= 0")
    else:
        out["warnings"].append("checklist: spread EV not computed (no win_prob)")
    return out
