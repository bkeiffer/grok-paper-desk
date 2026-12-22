"""Pluggable data sources and (optional) paper broker.
 - YahooSource (default, no keys): yfinance 1m bars + option chains. Option age = contract's last trade time.
 - AlpacaSource (used automatically when ALPACA_API_KEY/ALPACA_SECRET_KEY are filled in ~/trading-desk/.env, or, when that
   file does not exist, set in the environment, e.g. GitHub Actions secrets):
   read-only market data from data.alpaca.markets (option snapshots with real quote timestamps, 'indicative' feed on the
   free plan; IEX stock bars). Falls back to Yahoo on any error.
 - TradierSource (Dec 22, 2026, read-only OPRA quotes): used FIRST for option chains when TRADIER_ACCESS_TOKEN is set in
   ~/trading-desk/.env or the environment (GitHub Actions secret). GET https://api.tradier.com/v1/markets/options/chains only;
   no order, account or execution endpoints are ever called. Falls back to Alpaca, then Yahoo, on any error.
 - AlpacaPaperBroker: order mirroring to https://paper-api.alpaca.markets ONLY (hard-coded, any other host refused).
   OFF by default (limits.json alpaca_paper_mirror=false); the local ledger stays the book of record.
 - Webull: Branden's Webull accounts are all REAL money; Webull is used only through the chat connector for read-only
   quote checks. This box code never talks to Webull, and no place_* order tool is ever called.
Keys are read from the .env file or the environment and never printed or logged."""
import os, re, json, urllib.request, urllib.parse
from datetime import datetime, timezone, timedelta
import pandas as pd
from common import AZ, ET, now_az

ENV = os.path.expanduser("/home/box/trading-desk/.env")
PAPER_TRADING_HOST = "https://paper-api.alpaca.markets"
DATA_HOST = "https://data.alpaca.markets"

def _env():
    d = {}
    if os.path.exists(ENV):
        for line in open(ENV):
            m = re.match(r"\s*([A-Z_]+)\s*=\s*(.*)\s*$", line)
            if m: d[m.group(1)] = m.group(2).strip().strip('"').strip("'")
    return d

def alpaca_keys():
    """(key, secret) for Alpaca PAPER market data, or None. Reads ~/trading-desk/.env when that file exists (box); otherwise falls back to the
    process environment (GitHub Actions secrets ALPACA_API_KEY / ALPACA_SECRET_KEY, Dec 16, 2026). Returns None unless flagged paper.
    Keys are never printed or logged."""
    if os.path.exists(ENV):
        e = _env()
    else:
        e = {n: os.environ.get(n, "").strip() for n in ("ALPACA_API_KEY", "ALPACA_SECRET_KEY", "ALPACA_PAPER_TRADE")}
    k, s = e.get("ALPACA_API_KEY", ""), e.get("ALPACA_SECRET_KEY", "")
    if str(e.get("ALPACA_PAPER_TRADE") or "true").strip().lower() == "false": return None  # refuse anything not flagged paper
    return (k, s) if k and s else None

TRADIER_HOST = "https://api.tradier.com"
TRADIER_CHAIN_PATH = "/v1/markets/options/chains"   # read-only market data; the only Tradier endpoint this engine calls
TRADIER_NAME = "Tradier market data (api.tradier.com, OPRA real-time consolidated)"

def tradier_token():
    """Tradier API access token for READ-ONLY market data, or None. Reads TRADIER_ACCESS_TOKEN from ~/trading-desk/.env when that
    file exists and holds a non-empty value; otherwise from the process environment (GitHub Actions secret TRADIER_ACCESS_TOKEN).
    The token is never printed or logged."""
    tok = ""
    if os.path.exists(ENV):
        tok = (_env().get("TRADIER_ACCESS_TOKEN") or "").strip()
    if not tok:
        tok = (os.environ.get("TRADIER_ACCESS_TOKEN") or "").strip().strip('"').strip("'").strip()
    return tok or None

def option_feed_name():
    """Configured option-chain feed in priority order: Tradier OPRA, else Alpaca indicative, else Yahoo. Never includes secrets."""
    if tradier_token(): return TRADIER_NAME
    return "Alpaca market data (indicative)" if alpaca_keys() else "Yahoo Finance (no Alpaca keys configured)"

def option_source_label():
    """Which option-chain feed is configured (for one startup log line). Never includes key values.
    Since Dec 22, 2026 this reports Tradier OPRA first when TRADIER_ACCESS_TOKEN is configured."""
    return option_feed_name()

def _get(url, keys):
    req = urllib.request.Request(url, headers={"APCA-API-KEY-ID": keys[0], "APCA-API-SECRET-KEY": keys[1]})
    with urllib.request.urlopen(req, timeout=15) as r: return json.loads(r.read())

OCC = re.compile(r"^([A-Z]+)(\d{6})([CP])(\d{8})$")

def _parse_iso_utc(ts):
    s = str(ts).strip()
    if s.endswith("Z"): s = s[:-1] + "+00:00"
    m = re.match(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})\.(\d+)([+-]\d{2}:\d{2})$", s)
    if m: s = f"{m.group(1)}.{m.group(2)[:6].ljust(6, '0')}{m.group(3)}"
    return datetime.fromisoformat(s)

class AlpacaSource:
    name = "Alpaca market data (data.alpaca.markets, indicative options feed / IEX stocks)"
    def __init__(self, keys): self.keys = keys
    def chain(self, sym, expiry):
        url = f"{DATA_HOST}/v1beta1/options/snapshots/{sym}?" + urllib.parse.urlencode({"feed": "indicative", "expiration_date": expiry, "limit": 1000})
        rows, fetched = [], now_az()
        while url:
            j = _get(url, self.keys)
            for osym, snap in (j.get("snapshots") or {}).items():
                m = OCC.match(osym); q = snap.get("latestQuote") or {}; tr = snap.get("latestTrade") or {}
                if not m or not q or not q.get("t"): continue
                qt = _parse_iso_utc(q["t"])
                rows.append({"contractSymbol": osym, "strike": int(m.group(4)) / 1000, "right": m.group(3), "bid": q.get("bp", 0), "ask": q.get("ap", 0),
                             "lastPrice": tr.get("p", 0), "lastTradeDate": qt, "age_s": (fetched - qt.astimezone(AZ)).total_seconds(), "fetched_at": fetched,
                             "source": self.name + " (age = quote timestamp)"})
            tok = j.get("next_page_token")
            url = (url.split("&page_token")[0] + "&page_token=" + tok) if tok else None
        return pd.DataFrame(rows) if rows else None

def _tradier_get(url, token):
    """GET a Tradier read-only market-data URL. Refuses any URL that is not on api.tradier.com under /v1/markets/."""
    if not url.startswith(TRADIER_HOST + "/v1/markets/"):
        raise RuntimeError("REFUSED: only Tradier read-only /v1/markets/ endpoints are allowed")
    req = urllib.request.Request(url, method="GET", headers={"Authorization": "Bearer " + token, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as r: return json.loads(r.read())

def _isnan(n):
    return n != n

def _ms_epoch(v):
    """Tradier bid_date/ask_date/trade_date: Unix epoch milliseconds. Returns ms as float, or None for 0/None/invalid."""
    try:
        n = float(v)
    except (TypeError, ValueError):
        return None
    if not n or n <= 0 or _isnan(n): return None
    if n < 1e11: n *= 1000.0   # tolerate seconds
    return n

def _num(v, default=0.0):
    try:
        n = float(v)
        return default if _isnan(n) else n
    except (TypeError, ValueError):
        return default

class TradierSource:
    """Read-only Tradier production option chains (OPRA real-time consolidated). Never places orders."""
    name = TRADIER_NAME
    def __init__(self, token): self.token = token
    def chain(self, sym, expiry):
        url = TRADIER_HOST + TRADIER_CHAIN_PATH + "?" + urllib.parse.urlencode({"symbol": sym, "expiration": expiry, "greeks": "true"})
        j = _tradier_get(url, self.token)
        return parse_tradier_chain(j, now_az())

def parse_tradier_chain(j, fetched=None):
    """Map a Tradier /markets/options/chains JSON body to the same row schema AlpacaSource.chain returns
    (contractSymbol, strike, right C/P, bid, ask, lastPrice, lastTradeDate, age_s, fetched_at, source).
    options may be None, {"option": [...]}, or {"option": {...}} for a single contract. Returns None if there are no rows.
    age_s uses the NEWER of bid_date / ask_date (an untraded wing can keep an old bid_date while its ask keeps updating);
    if both are missing/0 the row gets age_s = 1e9, which the spread stale-quote check rejects."""
    fetched = fetched or now_az()
    opts = j.get("options") if isinstance(j, dict) else None
    if not isinstance(opts, dict): return None
    items = opts.get("option")
    if isinstance(items, dict): items = [items]
    if not isinstance(items, list): return None
    rows = []
    for o in items:
        if not isinstance(o, dict): continue
        ot = str(o.get("option_type") or "").strip().lower()
        right = "C" if ot in ("call", "c") else "P" if ot in ("put", "p") else None
        if right is None or o.get("strike") is None: continue
        try: strike = float(o["strike"])
        except (TypeError, ValueError): continue
        ts = [x for x in (_ms_epoch(o.get("bid_date")), _ms_epoch(o.get("ask_date"))) if x is not None]
        if ts:
            qt = datetime.fromtimestamp(max(ts) / 1000.0, tz=timezone.utc)
            age = (fetched - qt.astimezone(AZ)).total_seconds()
        else:
            qt, age = None, 1e9
        row = {"contractSymbol": o.get("symbol"), "strike": strike, "right": right,
               "bid": _num(o.get("bid")), "ask": _num(o.get("ask")), "lastPrice": _num(o.get("last")),
               "lastTradeDate": qt if qt is not None else pd.NaT, "age_s": age, "fetched_at": fetched,
               "source": TradierSource.name,
               "volume": _num(o.get("volume")), "openInterest": _num(o.get("open_interest")), "open_interest": _num(o.get("open_interest"))}
        g = o.get("greeks")
        if isinstance(g, dict):
            for k in ("delta", "gamma", "theta", "vega", "rho", "mid_iv"):
                if k in g: row["greek_" + k] = g.get(k)
        rows.append(row)
    return pd.DataFrame(rows) if rows else None

class AlpacaPaperBroker:
    """Optional mirror of local-ledger fills to an Alpaca PAPER account. Refuses any non-paper host."""
    def __init__(self, keys):
        self.keys = keys; self.host = PAPER_TRADING_HOST
        assert self.host == "https://paper-api.alpaca.markets", "paper host only"
    def submit(self, symbol, qty, side, limit_price):
        body = json.dumps({"symbol": symbol, "qty": str(qty), "side": side, "type": "limit", "limit_price": str(limit_price), "time_in_force": "day"}).encode()
        req = urllib.request.Request(self.host + "/v2/orders", data=body, method="POST",
                                     headers={"APCA-API-KEY-ID": self.keys[0], "APCA-API-SECRET-KEY": self.keys[1], "Content-Type": "application/json"})
        if not req.full_url.startswith("https://paper-api.alpaca.markets/"): raise SystemExit("REFUSED: non-paper Alpaca host")
        with urllib.request.urlopen(req, timeout=15) as r: return json.loads(r.read())

def option_source():
    """Alpaca source when paper keys exist, else None (Yahoo). Unchanged: Tradier is selected separately via tradier_source()."""
    k = alpaca_keys()
    return AlpacaSource(k) if k else None

def tradier_source():
    t = tradier_token()
    return TradierSource(t) if t else None
