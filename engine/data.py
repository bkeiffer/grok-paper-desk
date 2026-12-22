"""Market data for the paper engine. Free sources only: Yahoo Finance via yfinance (1m bars, option chains).
Every quote carries its source and age. CBOE delayed chains return 403 from this box, so they are not used.

Rebuilt Dec 11, 2026 (desk review):
 - EVERY network call runs under a hard wall-clock timeout (timed()), so a hung Yahoo request can never stall the runner loop.
   A call that overruns is abandoned (daemon thread) and counted in hung_threads(); the runner re-execs itself if they pile up.
 - bars() never fails silently: when yfinance returns nothing (the "$SPY: possibly delisted; no price data found" case seen
   Dec 7-10) it retries once on Yahoo's public chart endpoint (same Yahoo bars, no cookie/crumb) and records why in
   last_status(sym, interval, period), which the runner writes to its log and to SKIPPED_TRADES."""
import os, glob, json, re, time, threading, logging, urllib.request, urllib.parse
from datetime import datetime, timedelta, timezone
import pandas as pd, yfinance as yf
from common import ET, AZ, now_az, P

SRC_BARS = "Yahoo Finance via yfinance, 1-minute bars"
SRC_CHAIN = "Yahoo Finance via yfinance, option chain (bid/ask; age = contract's last trade time)"
COLS = ["Open", "High", "Low", "Close", "Volume"]
CALL_TIMEOUT_S = 20        # hard cap on any single yfinance call (yfinance's own socket timeout is 10 s, but it can retry/hang)
FALLBACK_TIMEOUT_S = 12    # hard cap on the chart-endpoint fallback
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"}
logging.getLogger("yfinance").setLevel(logging.CRITICAL)  # its "possibly delisted" noise is replaced by last_status() reasons

class DataTimeout(Exception): pass
_HUNG = []
_LAST = {}

def timed(fn, *a, timeout=None, what="data call", **kw):
    """Run fn(*a, **kw) with a hard wall-clock timeout. Raises DataTimeout if it overruns (the worker thread is abandoned)."""
    lim = timeout or CALL_TIMEOUT_S; box = {}
    def run():
        try: box["v"] = fn(*a, **kw)
        except BaseException as e: box["e"] = e
    th = threading.Thread(target=run, daemon=True, name=f"data:{what}")
    th.start(); th.join(lim)
    if th.is_alive():
        _HUNG.append((time.time(), what, th))
        raise DataTimeout(f"{what} timed out after {lim:.0f}s")
    if "e" in box: raise box["e"]
    return box.get("v")

def hung_threads():
    """Number of abandoned data threads that are still running (a stuck socket)."""
    _HUNG[:] = [x for x in _HUNG if x[2].is_alive()]
    return len(_HUNG)

def last_status(sym, interval="1m", period="1d"):
    return _LAST.get((sym, interval, period), "not fetched yet")

def _empty(): return pd.DataFrame(columns=COLS, index=pd.DatetimeIndex([], tz=ET))

def _yf_history(sym, period, interval, prepost):
    return yf.Ticker(sym).history(period=period, interval=interval, prepost=prepost, auto_adjust=False, timeout=10)

def _chart_api(sym, period, interval, prepost):
    """Yahoo public chart endpoint (no cookie/crumb). Same bars yfinance downloads; used only when yfinance comes back empty."""
    q = urllib.parse.urlencode({"range": period, "interval": interval, "includePrePost": str(bool(prepost)).lower()})
    req = urllib.request.Request(f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(sym)}?{q}", headers=UA)
    with urllib.request.urlopen(req, timeout=FALLBACK_TIMEOUT_S - 2) as r: j = json.loads(r.read())
    res = ((j.get("chart") or {}).get("result") or [None])[0]
    if not res or not res.get("timestamp"): return _empty()
    qt = res["indicators"]["quote"][0]
    df = pd.DataFrame({"Open": qt["open"], "High": qt["high"], "Low": qt["low"], "Close": qt["close"], "Volume": qt["volume"]},
                      index=pd.to_datetime(res["timestamp"], unit="s", utc=True).tz_convert(ET))
    return df.dropna(subset=["Open", "High", "Low", "Close"]).astype(float)

def bars(sym, interval="1m", period="2d", prepost=True):
    """OHLCV bars (ET index). Never raises and never hangs; on failure returns an EMPTY frame and last_status() says why."""
    key = (sym, interval, period); why = []; df = None
    try:
        df = timed(_yf_history, sym, period, interval, prepost, what=f"yfinance {sym} {interval}/{period}")
        if df is None or df.empty: why.append("yfinance returned no rows ('possibly delisted; no price data found')"); df = None
    except DataTimeout as e: why.append(str(e))
    except Exception as e: why.append(f"yfinance error {type(e).__name__}: {str(e)[:160]}")
    if df is None:
        try:
            df = timed(_chart_api, sym, period, interval, prepost, timeout=FALLBACK_TIMEOUT_S, what=f"Yahoo chart API {sym} {interval}/{period}")
            if df is None or df.empty: why.append("Yahoo chart API fallback returned no rows"); df = None
        except DataTimeout as e: why.append(str(e))
        except Exception as e: why.append(f"Yahoo chart API error {type(e).__name__}: {str(e)[:160]}")
        if df is None:
            _LAST[key] = "EMPTY: " + "; ".join(why); return _empty()
        _LAST[key] = "ok via Yahoo chart API fallback (" + "; ".join(why) + ")"
    else:
        _LAST[key] = "ok"
    df.index = df.index.tz_convert(ET)
    return df[COLS]

def bar_age_seconds(df, interval_s=60):
    last_close_time = df.index[-1].to_pydatetime() + timedelta(seconds=interval_s)
    return (now_az() - last_close_time.astimezone(AZ)).total_seconds()

def expirations(sym):
    """Listed option expiries (YYYY-MM-DD), under the hard timeout. Raises DataTimeout/Exception on failure."""
    return list(timed(lambda: yf.Ticker(sym).options, what=f"yfinance {sym} expirations"))

FALLBACK_WARN_EVERY_S = 900   # at most one Yahoo-fallback warning per symbol per 15 min
_FALLBACK_WARNED = {}

def _fallback_warning(sym, why):
    """Log (runner log + stderr) that the Alpaca option chain failed and Yahoo (delayed option timestamps) is used instead.
    Throttled per symbol. Logs only the symbol and the error type/HTTP status, never keys or URLs."""
    now = time.time()
    if now - _FALLBACK_WARNED.get(sym, 0) < FALLBACK_WARN_EVERY_S: return
    _FALLBACK_WARNED[sym] = now
    t = now_az()
    msg = f"WARNING option chain {sym}: Alpaca failed ({why}); falling back to Yahoo Finance (option timestamps delayed ~15 min)"
    logging.getLogger("engine.data").warning(msg)
    try:
        d = P("engine", "logs"); os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, f"runner-{t:%Y-%m-%d}.log"), "a") as f: f.write(f"{t:%Y-%m-%d %H:%M:%S} AZ {msg}\n")
    except Exception:
        pass

def _why(e):
    return type(e).__name__ + (f" HTTP {e.code}" if getattr(e, "code", None) else "")

def _tradier_fallback_warning(sym, why, nxt):
    """Log (runner log + stderr) that the Tradier OPRA option chain failed and the next feed is used. Throttled per symbol
    (shares the Alpaca throttle clock). Logs only the symbol and the error type/HTTP status, never the token or URLs."""
    key = "tradier:" + sym
    now = time.time()
    if now - _FALLBACK_WARNED.get(key, 0) < FALLBACK_WARN_EVERY_S: return
    _FALLBACK_WARNED[key] = now
    t = now_az()
    msg = f"WARNING option chain {sym}: Tradier OPRA failed ({why}); falling back to {nxt}"
    logging.getLogger("engine.data").warning(msg)
    try:
        d = P("engine", "logs"); os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, f"runner-{t:%Y-%m-%d}.log"), "a") as f: f.write(f"{t:%Y-%m-%d %H:%M:%S} AZ {msg}\n")
    except Exception:
        pass

def chain(sym, expiry):
    """Option chain with bid/ask and age. Feed priority (Dec 22, 2026):
    Tradier OPRA (when TRADIER_ACCESS_TOKEN is configured) -> Alpaca indicative (when PAPER keys exist) -> Yahoo."""
    import sources
    tsrc = sources.tradier_source() if hasattr(sources, "tradier_source") else None
    src = sources.option_source()
    if tsrc:
        why = None
        try:
            df = timed(tsrc.chain, sym, expiry, timeout=45, what=f"Tradier {sym} {expiry} chain")
            if df is not None and len(df): return df
            why = "empty chain"
        except Exception as e:
            why = _why(e)
        _tradier_fallback_warning(sym, why, "Alpaca indicative" if src else "Yahoo Finance (option timestamps delayed ~15 min)")
    if src:
        why = None
        try:
            df = timed(src.chain, sym, expiry, timeout=45, what=f"Alpaca {sym} {expiry} chain")
            if df is not None and len(df): return df
            why = "empty chain"
        except Exception as e:
            why = _why(e)
        _fallback_warning(sym, why)  # fall back to Yahoo below; the source column records which feed priced the fill
    try: return chain_yahoo(sym, expiry)
    except Exception: return None

def chain_yahoo(sym, expiry):
    t = yf.Ticker(sym)
    if expiry not in timed(lambda: t.options, what=f"yfinance {sym} expirations"): return None
    oc = timed(t.option_chain, expiry, what=f"yfinance {sym} {expiry} chain"); fetched = now_az()
    out = []
    for right, df in (("C", oc.calls), ("P", oc.puts)):
        df = df.copy(); df["right"] = right; out.append(df)
    df = pd.concat(out, ignore_index=True)
    df["fetched_at"] = fetched; df["source"] = SRC_CHAIN
    df["age_s"] = [(fetched - pd.Timestamp(x).tz_convert(AZ).to_pydatetime()).total_seconds() if pd.notna(x) else 1e9
                   for x in df["lastTradeDate"]]
    return df

def option_quote(sym, expiry, strike, right):
    df = chain(sym, expiry)
    if df is None: return None
    r = df[(df.strike == float(strike)) & (df.right == right)]
    if r.empty: return None
    r = r.iloc[0]
    return {"bid": float(r.bid or 0), "ask": float(r.ask or 0), "last": float(r.lastPrice or 0),
            "last_trade": str(r.lastTradeDate), "age_s": float(r.age_s), "contract": r.contractSymbol,
            "fetched_at": r.fetched_at.isoformat(timespec="seconds"), "source": r.source}

def rvol_5m(sym, t_et=None, lookback=20):
    """Volume of the latest completed 5-min bar vs the average of the same time slot over the previous `lookback` sessions."""
    df = bars(sym, "5m", "60d", prepost=False)
    if df.empty: return None, "no data"
    t_et = t_et or df.index[-1]
    last = df[df.index <= t_et].iloc[-1]; slot = last.name.time(); today = last.name.date()
    hist = df[(df.index.time == slot) & (df.index.date < today)].tail(lookback)
    if len(hist) < 10: return None, f"only {len(hist)} past sessions"
    return float(last.Volume / hist.Volume.mean()), f"5m bar {last.name:%Y-%m-%d %H:%M} ET vs {len(hist)}-session slot avg"

def catalyst(t_az=None):
    """Scheduled catalyst today (DESK_RULES/catalyst_calendar.json) or breaking-news keyword hit in an X_SCANS file written in the last 60 min."""
    from common import load_limits
    L, prof = load_limits(); f = prof["midday_filter"]; t_az = t_az or now_az()
    cal = json.load(open(P(f["scheduled_catalysts_file"])))
    today = t_az.astimezone(ET).date().isoformat()
    ev = [e for e in cal["events"] if e["date"] == today]
    if ev: return f"scheduled: {ev[0]['event']} ({today} {ev[0]['time_et']} ET, catalyst_calendar.json)"
    cutoff = t_az.astimezone(timezone.utc) - timedelta(minutes=60)
    for fn in sorted(glob.glob(P("X_SCANS", "*.md")), key=os.path.getmtime)[-3:]:
        for line in open(fn):
            m = re.search(r"(20\d\d-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.\d+)?Z", line)
            if not m: continue
            ts = datetime.fromisoformat(m.group(1)).replace(tzinfo=timezone.utc)
            if ts < cutoff: continue
            for kw in f["breaking_news_keywords"]:
                if kw.lower() in line.lower():
                    return f"breaking news ({ts.astimezone(AZ):%H:%M} AZ) keyword '{kw.strip()}' in {os.path.basename(fn)}: {line.strip()[:160]}"
    return None
