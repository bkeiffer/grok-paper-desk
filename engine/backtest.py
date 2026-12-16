"""Strategy lab backtester. Underlying bars are real (Yahoo); option prices are MODELED with Black-Scholes because no free
historical intraday option quotes exist. IV = prior-day VIX (VXN for QQQ) x iv_mult (0.7 base; 0DTE ATM IV typically runs
below 30-day VIX). Buys at model ask, sells at model bid (half-spread max($0.01, 3% of mid)), fees per limits.json,
premium stop, premium target, time stop and 15:55 ET flatten, same as live.
Usage: python backtest.py [--write]   (writes STRATEGY_LAB/backtest-YYYY-MM-DD.md, results.json, active.json)"""
import sys, json, math
from datetime import time as T, timedelta, datetime
import numpy as np, pandas as pd, yfinance as yf
from common import P, ET, now_az, load_limits, iso, audit, min_premium_usd
import strategies as S

def ncdf(x): return 0.5 * (1 + math.erf(x / math.sqrt(2)))
def bs(Sp, K, t_years, sig, right):
    if t_years <= 0: return max(0.0, (Sp - K) if right == "C" else (K - Sp))
    d1 = (math.log(Sp / K) + 0.5 * sig * sig * t_years) / (sig * math.sqrt(t_years)); d2 = d1 - sig * math.sqrt(t_years)
    return Sp * ncdf(d1) - K * ncdf(d2) if right == "C" else K * ncdf(-d2) - Sp * ncdf(-d1)
def hs(mid): return max(0.01, 0.03 * mid)
def tyears(ts, dte): return max((datetime.combine(ts.date(), T(16, 0), ET) - ts).total_seconds() / 60 + 390 * dte, 0) / (252 * 390)

def load(sym, interval, period):
    df = yf.Ticker(sym).history(period=period, interval=interval, prepost=True, auto_adjust=False)
    df.index = df.index.tz_convert(ET); return df[["Open", "High", "Low", "Close", "Volume"]]

def vol_index(sym):
    v = yf.Ticker("^VXN" if sym == "QQQ" else "^VIX").history(period="6mo").Close
    v.index = v.index.tz_localize(None).date if v.index.tz is None else v.index.tz_convert(ET).date; return v

def rvol_table(df5):
    rth = df5[(df5.index.time >= T(9, 30)) & (df5.index.time < T(16, 0))].copy()
    rth["slot"] = rth.index.time; rth["d"] = rth.index.date
    piv = rth.pivot_table(index="d", columns="slot", values="Volume")
    base = piv.shift(1).rolling(20, min_periods=10).mean()
    return piv / base   # rvol by (date, 5m slot start)

def rvol_at(rv, ts):
    slot_start = (ts - timedelta(minutes=5)); slot_start = slot_start.replace(minute=slot_start.minute - slot_start.minute % 5, second=0)
    try: return float(rv.loc[ts.date(), slot_start.time()])
    except Exception: return float("nan")

def simulate(day, sig, bar_min, sigma, budget_risk, prof, fee, dte=0, price_band=True):
    """One trade from a signal. Returns dict or None (no affordable contract).
    price_band=True (default since Dec 14, 2026, same rule as the live runner): only contracts with ask <= max_premium_per_contract_usd
    ($0.65, the $65 per-contract cap) and ask >= the $0.40 floor are eligible; None if no strike fits. price_band=False reproduces the
    old, uncapped lab behaviour for comparison research only."""
    t0 = sig["time"]; Sp = sig["spot"]; right = sig["dir"]; stop_pct = prof["premium_stop_pct"]; tgt_pct = prof["premium_target_pct"]
    base = math.ceil(Sp) if right == "C" else math.floor(Sp)
    for k in range(0, 40):
        K = base + k if right == "C" else base - k
        mid = bs(Sp, K, tyears(t0, dte), sigma, right); ask = round(mid + hs(mid), 2)
        if ask < 0.05: return None
        if price_band:
            cap_prem = prof.get("max_premium_per_contract_usd")
            if cap_prem and ask * 100 > cap_prem + 1e-9: continue          # too expensive: next strike out is cheaper
            if ask * 100 < min_premium_usd(prof) - 1e-9: return None        # below the floor; every further strike is cheaper still
        stop = round(ask * (1 - stop_pct), 2)
        risk1 = (ask - stop) * 100 + 2 * fee
        if risk1 <= budget_risk: break
    else: return None
    qty = max(1, int(budget_risk // risk1)); target = round(ask * (1 + tgt_pct), 2)
    after = day[(day.index + timedelta(minutes=bar_min)) > t0]
    flat = datetime.combine(t0.date(), T(15, 55), ET); tstop = t0 + timedelta(minutes=prof["time_stop_minutes"])
    exitp, why, tx = None, None, None
    def bid_at(px, ts):
        m = bs(px, K, tyears(ts, dte), sigma, right); return max(0.0, round(m - hs(m), 2))
    for ts, r in after.iterrows():
        end = ts + timedelta(minutes=bar_min); mid_t = ts + timedelta(minutes=bar_min / 2)
        bad, good = (r.Low, r.High) if right == "C" else (r.High, r.Low)
        b_open, b_bad, b_good, b_close = bid_at(r.Open, ts), bid_at(bad, mid_t), bid_at(good, mid_t), bid_at(r.Close, end)
        if b_open <= stop: exitp, why, tx = b_open, "stop (gap)", ts; break
        if b_bad <= stop: exitp, why, tx = max(stop - 0.01, 0), "stop", mid_t; break
        if b_good >= target: exitp, why, tx = target, "target", mid_t; break
        if end >= tstop or end >= flat: exitp, why, tx = b_close, "time" if end < flat else "eod flatten", end; break
    if exitp is None: return None
    risk = risk1 * qty; pnl = (exitp - ask) * 100 * qty - 2 * fee * qty
    return {"time": str(t0), "date": str(t0.date()), "strategy": sig["strategy"], "dir": right, "window": sig["window"], "strike": K,
            "entry": ask, "exit": exitp, "qty": qty, "why": why, "pnl": round(pnl, 2), "risk": round(risk, 2), "R": round(pnl / risk, 3),
            "minutes": round((tx - t0).total_seconds() / 60, 1)}

def daily_budget_risk(day_start, day_pnl, prof):
    """Live sizing rule since Dec 8, 2026 (Renn): daily loss budget = daily_loss_stop_pct x day-start equity, reduced by the day's net
    realized losses (gains never raise it), capped by the single-trade ceiling max_risk_per_trade_pct x day-start equity. Floored at 0."""
    vals = [x for x in (prof.get("daily_loss_stop_usd"), prof["daily_loss_stop_pct"] * day_start if prof.get("daily_loss_stop_pct") else None) if x]
    budget = min(vals) if vals else 0.0
    ceil_ = [x for x in (prof.get("max_risk_per_trade_usd"), prof["max_risk_per_trade_pct"] * day_start if prof.get("max_risk_per_trade_pct") else None) if x]
    if ceil_: budget = min(budget, min(ceil_))
    return max(0.0, budget + min(0.0, day_pnl))

def run(sym="SPY", interval="5m", period="60d", budget_equity=None, iv_mult=0.7, dte=0, midday_filter=True, rv=None):
    L, prof = load_limits(); fee = L["fills"]["commission_per_contract_usd"]
    budget_equity = budget_equity or prof["starting_equity"]   # fixed-sizing lab view: full daily loss budget at the profile's starting equity
    budget_risk = daily_budget_risk(budget_equity, 0.0, prof)
    df = load(sym, interval, period); vix = vol_index(sym); bar_min = int(interval[:-1])
    if rv is None: rv = rvol_table(load(sym, "5m", "60d"))
    trades, skipped = [], {"no_contract": 0, "midday_filtered": 0}
    days = sorted(set(df.index.date))
    for d in days:
        day = df[df.index.date == d]
        if len(day[(day.index.time >= T(9, 30))]) < 300 // bar_min: continue
        prior = [x for x in vix.index if x < d]
        if not prior: continue
        sigma = float(vix[prior[-1]]) / 100 * iv_mult
        busy_until = {}
        for sig in S.day_signals(day, bar_min):
            if sig["window"] == "midday":
                rvv = rvol_at(rv, sig["time"]); sig["rvol"] = rvv
                if midday_filter and not (rvv >= prof["midday_filter"]["rvol_min"]): skipped["midday_filtered"] += 1; continue
            if busy_until.get(sig["strategy"]) and sig["time"] < busy_until[sig["strategy"]]: continue
            tr = simulate(day, sig, bar_min, sigma, budget_risk, prof, fee, dte)
            if tr is None: skipped["no_contract"] += 1; continue
            tr["rvol"] = sig.get("rvol"); trades.append(tr)
            busy_until[sig["strategy"]] = pd.Timestamp(tr["time"]) + timedelta(minutes=tr["minutes"])
    return trades, skipped, (str(days[0]), str(days[-1]), len(days))

def summarize(trades):
    out = {}
    df = pd.DataFrame(trades)
    if df.empty: return out
    for (name), g in df.groupby("strategy"):
        w = g[g.pnl > 0]; l = g[g.pnl <= 0]
        out[name] = {"n": int(len(g)), "win_rate": round(len(w) / len(g), 3), "avg_R": round(g.R.mean(), 3),
                     "avg_win": round(w.pnl.mean(), 2) if len(w) else 0, "avg_loss": round(l.pnl.mean(), 2) if len(l) else 0,
                     "expectancy_usd": round(g.pnl.mean(), 2), "total_usd": round(g.pnl.sum(), 2),
                     "by_window": {k: {"n": int(len(x)), "avg_R": round(x.R.mean(), 3)} for k, x in g.groupby("window")}}
    return out

def challenge_path(active_cfg, sym="SPY", interval="5m", period="60d", start=None, iv_mult=0.7, rv=None):
    """Replay active strategies in time order with LIVE sizing (daily loss budget since Dec 8, 2026): a new trade's risk <=
    remaining daily budget (5% of day-start equity, net of the day's losses, gains never raise it), 1 position under $1k,
    daily loss stop 5% of day-start equity, bust below $20, allowed windows only."""
    L, prof = load_limits(); fee = L["fills"]["commission_per_contract_usd"]; start = start or prof["starting_equity"]
    df = load(sym, interval, period); vix = vol_index(sym); bar_min = int(interval[:-1]); eq = start; n = 0; low = start; curve = []
    for d in sorted(set(df.index.date)):
        day = df[df.index.date == d]; prior = [x for x in vix.index if x < d]
        if not prior or len(day[(day.index.time >= T(9, 30))]) < 300 // bar_min: continue
        sigma = float(vix[prior[-1]]) / 100 * iv_mult; day_start = eq; busy = None
        sigs = sorted([x for x in S.day_signals(day, bar_min) if x["strategy"] in active_cfg and x["window"] in active_cfg[x["strategy"]]], key=lambda x: x["time"])
        for sig in sigs:
            if eq < prof["bust_equity_usd"] or eq - day_start <= -prof["daily_loss_stop_pct"] * day_start: break
            if busy and sig["time"] < busy: continue
            cap = daily_budget_risk(day_start, eq - day_start, prof)
            if cap <= 0: break
            tr = simulate(day, sig, bar_min, sigma, cap, prof, fee)
            if tr is None or tr["risk"] > cap + 1e-9: continue
            eq += tr["pnl"]; n += 1; low = min(low, eq); busy = pd.Timestamp(tr["time"]) + timedelta(minutes=tr["minutes"])
        curve.append((str(d), round(eq, 2)))
    return {"final_equity": round(eq, 2), "trades": n, "min_equity": round(low, 2), "curve": curve}

if __name__ == "__main__":
    write = "--write" in sys.argv; results_only = "--write-results-only" in sys.argv
    L, prof = load_limits(); rv = rvol_table(load("SPY", "5m", "60d"))
    res = {"generated": iso(), "model": "BS on real SPY bars, IV = prior VIX x mult, half-spread max(0.01, 3pct of mid), fees " + str(L["fills"]["commission_per_contract_usd"]) + "/contract/side", "runs": {}}
    configs = [("SPY_5m_60d_base", dict(interval="5m", period="60d")), ("SPY_1m_8d_base", dict(interval="1m", period="8d")),
               ("SPY_5m_60d_iv055", dict(interval="5m", period="60d", iv_mult=0.55)), ("SPY_5m_60d_iv085", dict(interval="5m", period="60d", iv_mult=0.85)),
               ("SPY_5m_60d_midday_unfiltered", dict(interval="5m", period="60d", midday_filter=False)),
               ("SPY_5m_60d_at_1000", dict(interval="5m", period="60d", budget_equity=1000.0)),
               ("SPY_1DTE_5m_60d_at_1000", dict(interval="5m", period="60d", budget_equity=1000.0, dte=1))]
    allt = {}
    for name, kw in configs:
        tr, sk, rng = run(rv=rv, **kw); allt[name] = tr
        res["runs"][name] = {"range": rng, "skipped": sk, "by_strategy": summarize(tr)}
    try:
        rvq = rvol_table(load("QQQ", "5m", "60d")); tr, sk, rng = run("QQQ", "5m", "60d", 1000.0, rv=rvq)
        res["runs"]["QQQ_0DTE_5m_60d_at_1000"] = {"range": rng, "skipped": sk, "by_strategy": summarize(tr)}
    except Exception as e: res["runs"]["QQQ_0DTE_5m_60d_at_1000"] = {"error": str(e)}
    base = res["runs"]["SPY_5m_60d_base"]["by_strategy"]; recent = res["runs"]["SPY_1m_8d_base"]["by_strategy"]
    active = {}
    for name in S.STRATEGIES:
        b0 = base.get(name) or {"by_window": {}}
        good_w = [w for w, x in b0["by_window"].items() if x["n"] >= 5 and x["avg_R"] > 0 and w != "midday"]
        b = base.get(name); ok = bool(b and b["n"] >= 15 and b["expectancy_usd"] > 0 and name != "ema13-reversion")
        why = ("comparison strategy (not momentum), kept inactive" if name == "ema13-reversion" else
               "no trades" if not b else f"n={b['n']}, expectancy ${b['expectancy_usd']:+.2f}/trade, avg {b['avg_R']:+.2f}R on 60d 5m base")
        active[name] = {"status": "active" if ok else "inactive", "reason": why, "universe": ["SPY 0DTE"], "windows": good_w,
                        "midday": bool(ok and b["by_window"].get("midday", {}).get("avg_R", -1) > 0)}
    res["active"] = [k for k, v in active.items() if v["status"] == "active"]
    cfg = {k: v["windows"] + (["midday"] if v["midday"] else []) for k, v in active.items() if v["status"] == "active"}
    res["challenge_path_60d"] = challenge_path(cfg, rv=rv) if cfg else None
    print(json.dumps(res, indent=1, default=str))
    if results_only:
        json.dump(res, open(P("STRATEGY_LAB", "results.json"), "w"), indent=2, default=str)
    if write:
        day = now_az().date().isoformat()
        json.dump(res, open(P("STRATEGY_LAB", "results.json"), "w"), indent=2, default=str)
        try: prev = json.load(open(P("STRATEGY_LAB", "active.json")))["strategies"]
        except Exception: prev = {}
        for k, v in prev.items():   # manual decisions survive a lab refresh: shadow mode and Renn-approved KILLED entries are never overwritten
            if v.get("status") == "shadow" or str(v.get("reason", "")).startswith("KILLED"): active[k] = v
        json.dump({"updated": iso(), "strategies": active, "scale_ups": []}, open(P("STRATEGY_LAB", "active.json"), "w"), indent=2)
        pd.DataFrame(allt["SPY_5m_60d_base"]).to_csv(P("STRATEGY_LAB", f"trades-SPY_5m_60d-{day}.csv"), index=False)
        pd.DataFrame(allt["SPY_1m_8d_base"]).to_csv(P("STRATEGY_LAB", f"trades-SPY_1m_8d-{day}.csv"), index=False)
