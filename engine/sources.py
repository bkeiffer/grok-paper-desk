"""Pluggable data sources and (optional) paper broker.
 - YahooSource (default, no keys): yfinance 1m bars + option chains. Option age = contract's last trade time.
 - AlpacaSource (used automatically when ALPACA_API_KEY/ALPACA_SECRET_KEY are filled in ~/trading-desk/.env, or, when that
   file does not exist, set in the environment, e.g. GitHub Actions secrets):
   read-only market data from data.alpaca.markets (option snapshots with real quote timestamps, 'indicative' feed on the
   free plan; IEX stock bars). Falls back to Yahoo on any error.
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

def option_source_label():
    """Which option-chain feed is configured (for one startup log line). Never includes key values."""
    return "Alpaca market data (indicative)" if alpaca_keys() else "Yahoo Finance (no Alpaca keys configured)"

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
    k = alpaca_keys()
    return AlpacaSource(k) if k else None
