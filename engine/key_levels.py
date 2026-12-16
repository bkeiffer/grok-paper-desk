"""Key-level break & retest signals (combined prior day/week/month highs+lows + daily/weekly floor pivots).
Added 2026-12-07 (Renn, small-n paper probation, MIDDAY-ONLY). Port of STRATEGY_LAB/key-levels/signals.py
(key_level_signals, kl-all family). Signals are computed on 5-MINUTE bars: if the caller passes 1m bars (live runner),
they are resampled to clock-aligned 5m bars and only COMPLETED 5m bars are used, so live = the 5m lab.
Only MIDDAY signals (10:30 < close <= 15:00 ET) are emitted; the break/retest state still tracks from the open."""
import os
from datetime import time as T, timedelta
import pandas as pd

NAME = "key-level-retest"
TOL = 0.001
RETEST_MAX_MIN = 30
DAILY_FIXES = {"2026-11-04": {"High": 769.23}}   # verified Yahoo daily bad tick, fixed the same way in the lab

def _pivots(h, l, c):
    p = (h + l + c) / 3
    return {"P": p, "R1": 2 * p - l, "S1": 2 * p - h, "R2": p + (h - l), "S2": p - (h - l)}

def levels_for_day(daily, d):
    """daily: DataFrame indexed by naive Timestamps (dates) with High/Low/Close. Sessions strictly before d."""
    prior = daily[daily.index < pd.Timestamp(d)]
    if len(prior) < 25: return None
    pdl_ = prior.iloc[-1]
    lv = [("PDH", pdl_.High), ("PDL", pdl_.Low)]
    dts = pd.Timestamp(d); wk_start = dts - pd.Timedelta(days=dts.weekday())
    pw = prior[(prior.index >= wk_start - pd.Timedelta(days=7)) & (prior.index < wk_start)]
    if len(pw): lv += [("PWH", pw.High.max()), ("PWL", pw.Low.min())]
    m_start = dts.replace(day=1); pm_start = (m_start - pd.Timedelta(days=1)).replace(day=1)
    pmo = prior[(prior.index >= pm_start) & (prior.index < m_start)]
    if len(pmo): lv += [("PMH_month", pmo.High.max()), ("PML_month", pmo.Low.min())]
    lv += [(f"d{k}", v) for k, v in _pivots(pdl_.High, pdl_.Low, pdl_.Close).items()]
    if len(pw): lv += [(f"w{k}", v) for k, v in _pivots(pw.High.max(), pw.Low.min(), pw.Close.iloc[-1]).items()]
    return dedupe(lv)

def dedupe(levels, tol=0.05):
    out = []
    for name, px in sorted(levels, key=lambda x: x[1]):
        if out and abs(px - out[-1][1]) <= tol:
            out[-1] = (out[-1][0] + "+" + name, out[-1][1]); continue
        out.append((name, float(px)))
    return out

def _window(t):
    if T(9, 30) < t <= T(10, 30): return "first_hour"
    if T(10, 30) < t <= T(15, 0): return "midday"
    if T(15, 0) < t <= T(15, 45): return "last_hour"
    return None

def to_5m(df, bar_min):
    """Return (5m bars incl. premarket, bar_min=5). Completed buckets only when resampling from finer bars."""
    if bar_min >= 5: return df
    g = df.resample("5min", label="left", closed="left")
    out = g.agg({"Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum"}).dropna(subset=["Close"])
    last_end = df.index[-1] + timedelta(minutes=bar_min)          # end of the last completed input bar
    out = out[[(b + timedelta(minutes=5)) <= last_end for b in out.index]]
    return out

_DAILY = {"at": None, "df": None}
DAILY_TTL_S = 6 * 3600
def daily_bars(d=None):
    """Daily OHLC for level computation (sessions strictly before d are used), cached for DAILY_TTL_S. Source: Yahoo daily (2y)."""
    import time
    if _DAILY["df"] is not None and time.time() - _DAILY["at"] < DAILY_TTL_S: return _DAILY["df"]
    import yfinance as yf
    import data  # hard timeout (Dec 11, 2026 rebuild): a hung Yahoo call can no longer stall the runner
    dd = data.timed(lambda: yf.Ticker("SPY").history(period="2y", interval="1d", auto_adjust=False, timeout=10), what="yfinance SPY daily 2y")
    if dd.empty: return None
    dd = dd[["Open", "High", "Low", "Close"]].astype(float)
    dd.index = pd.to_datetime(dd.index).tz_localize(None).normalize() if dd.index.tz is None else dd.index.tz_convert("America/New_York").tz_localize(None).normalize()
    for k, fx in DAILY_FIXES.items():
        for col, v in fx.items():
            if pd.Timestamp(k) in dd.index: dd.at[pd.Timestamp(k), col] = v
    _DAILY.update({"at": time.time(), "df": dd}); return dd

def key_level_retest_signals(day, bar_min, daily):
    """day: one session's bars (ET index, premarket ok). Returns MIDDAY retest signals stamped at the 5m bar close."""
    d5 = to_5m(day, bar_min)
    d = d5.index[-1].date()
    levels = levels_for_day(daily, d) if daily is not None else None
    if not levels: return []
    out = []; st = {name: {"up": None, "dn": None, "doneC": False, "doneP": False} for name, _ in levels}
    tm = d5.index.time; rth = (tm >= T(9, 30)) & (tm < T(16, 0))
    for ts, r in d5[rth].iterrows():
        end = ts + timedelta(minutes=5); w = _window(end.time())
        c, h, l = r.Close, r.High, r.Low
        fired = {"C": [], "P": []}
        for name, Lv in levels:
            s = st[name]
            if s["up"] is not None and not s["doneC"] and end - s["up"] <= timedelta(minutes=RETEST_MAX_MIN) and l <= Lv * (1 + TOL) and c > Lv:
                fired["C"].append((name, Lv)); s["doneC"] = True
            if s["dn"] is not None and not s["doneP"] and end - s["dn"] <= timedelta(minutes=RETEST_MAX_MIN) and h >= Lv * (1 - TOL) and c < Lv:
                fired["P"].append((name, Lv)); s["doneP"] = True
            if c > Lv and s["up"] is None: s["up"] = end
            if c < Lv * (1 - TOL): s["up"] = None
            if c < Lv and s["dn"] is None: s["dn"] = end
            if c > Lv * (1 + TOL): s["dn"] = None
        if w != "midday": continue
        if fired["C"] and fired["P"]: continue
        for dr in ("C", "P"):
            if fired[dr]:
                lv = ", ".join(f"{n} {p:.2f}" for n, p in fired[dr])
                out.append({"time": end, "strategy": NAME, "dir": dr, "window": w, "spot": float(c),
                            "reason": f"key level {'broke above' if dr == 'C' else 'broke below'} {lv}, retest held, 5m close {c:.2f}",
                            "levels": {"key_levels": {n: round(p, 2) for n, p in levels}, "retested": {n: round(p, 2) for n, p in fired[dr]}}})
    return out
