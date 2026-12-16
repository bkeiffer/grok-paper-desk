"""Intraday SPY signal logic shared by the backtester and the live runner (same code both ways).
day_signals(df, bar_min) takes one session's bars (ET index, premarket included) and returns signals stamped at
the bar's close time. Only data up to that bar is used (EMAs, VWAP and ranges are causal)."""
from datetime import time as T, timedelta
import pandas as pd

STRATEGIES = {
    "orb-breakout": "Opening-range (9:30-9:45 ET) breakout/continuation: close beyond OR high/low on the VWAP side.",
    "pm-break-retest": "Premarket high/low break, then a retest within 0.10% that holds.",
    "vwap-ema-trend": "Trend continuation: 13 EMA above/below 48 EMA, price on the VWAP side, pullback to the 13 EMA that holds.",
    "power-hour-momentum": "Last hour: break of the 14:30-15:00 ET range on the VWAP side with 13/48 EMA alignment.",
    "ema13-reversion": "Comparison only (desk setup rule, not momentum): fade a $1+ stretch from the 13 EMA back toward it.",
    "key-level-retest": "MIDDAY-ONLY (small-n probation, added 2026-12-07): combined key levels (prior day/week/month H/L + daily/weekly "
                       "floor pivots); 5m close beyond a level, then a retest within 0.10% within 30 min that holds. See key_levels.py.",
}

def window_of(t):
    if T(9, 30) < t <= T(10, 30): return "first_hour"
    if T(10, 30) < t <= T(15, 0): return "midday"
    if T(15, 0) < t <= T(15, 45): return "last_hour"
    return None

def prepare(df):
    df = df.copy()
    df["ema13"] = df.Close.ewm(span=13, adjust=False).mean()
    df["ema48"] = df.Close.ewm(span=48, adjust=False).mean()
    tm = df.index.time
    rth = (tm >= T(9, 30)) & (tm < T(16, 0))
    tp = (df.High + df.Low + df.Close) / 3
    pv = (tp * df.Volume).where(rth, 0).cumsum(); vv = df.Volume.where(rth, 0).cumsum()
    df["vwap"] = (pv / vv.replace(0, float("nan")))
    df["rth"] = rth
    return df

def day_signals(df, bar_min):
    df = prepare(df); out = []
    tm = df.index.time
    pm = df[(tm >= T(4, 0)) & (tm < T(9, 30))]
    pmh, pml = (float(pm.High.max()), float(pm.Low.min())) if len(pm) else (None, None)
    orb = df[(tm >= T(9, 30)) & (tm < T(9, 45))]
    orh, orl = (float(orb.High.max()), float(orb.Low.min())) if len(orb) else (None, None)
    done = set(); broke = {"up": False, "dn": False}; last_sig = {}
    rows = df[df.rth]
    for ts, r in rows.iterrows():
        end = (ts + timedelta(minutes=bar_min)); t = end.time(); w = window_of(t)
        if w is None: continue
        sig = []
        c, o, h, l, e13, e48, vw = r.Close, r.Open, r.High, r.Low, r.ema13, r.ema48, r.vwap
        if orh and t > T(9, 45):
            if "orb-C" not in done and c > orh and c > vw: sig.append(("orb-breakout", "C", f"close {c:.2f} > OR high {orh:.2f}, above VWAP {vw:.2f}")); done.add("orb-C")
            if "orb-P" not in done and c < orl and c < vw: sig.append(("orb-breakout", "P", f"close {c:.2f} < OR low {orl:.2f}, below VWAP {vw:.2f}")); done.add("orb-P")
        if pmh:
            if broke["up"] and "pm-C" not in done and l <= pmh * 1.001 and c > pmh:
                sig.append(("pm-break-retest", "C", f"PMH {pmh:.2f} broke, retest low {l:.2f} held, close {c:.2f}")); done.add("pm-C")
            if broke["dn"] and "pm-P" not in done and h >= pml * 0.999 and c < pml:
                sig.append(("pm-break-retest", "P", f"PML {pml:.2f} broke, retest high {h:.2f} held, close {c:.2f}")); done.add("pm-P")
            if c > pmh: broke["up"] = True
            if c < pml: broke["dn"] = True
        if t > T(9, 45):
            if e13 > e48 and c > vw and l <= e13 * 1.0005 and c > e13 and c > o: sig.append(("vwap-ema-trend", "C", f"13EMA {e13:.2f} > 48EMA {e48:.2f}, pullback to 13EMA held, above VWAP {vw:.2f}"))
            if e13 < e48 and c < vw and h >= e13 * 0.9995 and c < e13 and c < o: sig.append(("vwap-ema-trend", "P", f"13EMA {e13:.2f} < 48EMA {e48:.2f}, pullback to 13EMA rejected, below VWAP {vw:.2f}"))
            if c - e13 >= 1.0: sig.append(("ema13-reversion", "P", f"close {c:.2f} is {c - e13:.2f} above 13EMA {e13:.2f}"))
            if e13 - c >= 1.0: sig.append(("ema13-reversion", "C", f"close {c:.2f} is {e13 - c:.2f} below 13EMA {e13:.2f}"))
        if w == "last_hour":
            rng = df[(tm >= T(14, 30)) & (tm < T(15, 0))]
            if len(rng):
                rh, rl = float(rng.High.max()), float(rng.Low.min())
                if "ph-C" not in done and c > rh and c > vw and e13 > e48: sig.append(("power-hour-momentum", "C", f"close {c:.2f} > 14:30-15:00 high {rh:.2f}, above VWAP, EMAs up")); done.add("ph-C")
                if "ph-P" not in done and c < rl and c < vw and e13 < e48: sig.append(("power-hour-momentum", "P", f"close {c:.2f} < 14:30-15:00 low {rl:.2f}, below VWAP, EMAs down")); done.add("ph-P")
        for name, d, why in sig:
            k = (name, d)
            if name in ("vwap-ema-trend", "ema13-reversion") and k in last_sig and (end - last_sig[k]) < timedelta(minutes=30): continue
            last_sig[k] = end
            out.append({"time": end, "strategy": name, "dir": d, "reason": why, "window": w, "spot": float(c),
                        "levels": {"pmh": pmh, "pml": pml, "orh": orh, "orl": orl, "vwap": float(vw), "ema13": float(e13), "ema48": float(e48)}})
    return out

# ---- key-level-retest (added 2026-12-07): computed separately on 5m bars by key_levels.py; failures never break other strategies
_KL_LOGGED = set(); _KL_BAR = [1]
def _key_level_signals(day):
    try:
        import key_levels as KL
        d = day.index[-1].date()
        return KL.key_level_retest_signals(day, _KL_BAR[0], KL.daily_bars(d))
    except Exception as e:
        from datetime import date
        k = (date.today(), type(e).__name__)
        if k not in _KL_LOGGED:
            _KL_LOGGED.add(k)
            try:
                from common import audit; audit(f"key-level-retest signal error (other strategies unaffected): {type(e).__name__}: {e}", "ENGINE")
            except Exception: pass
        return []

def _bar_minutes(df):
    if len(df) < 3: return 1
    diffs = pd.Series(df.index).diff().dropna().dt.total_seconds() / 60
    m = float(diffs.median())
    return 1 if m <= 1.5 else (5 if m <= 7 else int(round(m)))

_base_day_signals = day_signals
def day_signals(df, bar_min):
    _KL_BAR[0] = bar_min
    out = _base_day_signals(df, bar_min)
    out.extend(_key_level_signals(df))
    return sorted(out, key=lambda s: s["time"])
