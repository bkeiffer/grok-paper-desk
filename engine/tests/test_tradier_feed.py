#!/usr/bin/env python3
"""Tests for the Dec 22, 2026 read-only Tradier OPRA option-chain feed (engine/sources.py, engine/data.py). PAPER ONLY, temp desk,
NO network: every HTTP call is mocked, no real token is needed or read. NEVER touches ~/trading-desk/.env (sources.ENV is pointed at
temp paths only). Run: test_tradier_feed.py <temp_desk_root>"""
import os, sys, json, tempfile, glob, urllib.request, urllib.parse
REAL = os.environ.get("GROK_TEST_SOURCE_ROOT") or ("/workspace/GROK_TRADING_DESK" if os.path.isdir("/workspace/GROK_TRADING_DESK")
                                                   else os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
root = os.path.abspath(sys.argv[1]); assert os.path.realpath(root) != os.path.realpath(REAL)
os.environ["GROK_DESK_ROOT"] = root
sys.path.insert(0, os.path.join(REAL, "engine"))
import pandas as pd
from datetime import datetime, timezone
import sources, data, spreads
from common import AZ

res = []
def check(name, ok, detail=""):
    res.append(bool(ok)); print(("PASS " if ok else "FAIL ") + name + (f" | {detail}" if detail else ""))

REAL_ENV_PATH = sources.ENV
TMP = tempfile.mkdtemp(prefix="tradier_feed_test_")
MISSING = os.path.join(TMP, "does-not-exist", ".env")
FAKE_TOKEN = "fake-tradier-token-not-real"
KEYS = ("TRADIER_ACCESS_TOKEN", "ALPACA_API_KEY", "ALPACA_SECRET_KEY", "ALPACA_PAPER_TRADE")
saved = {k: os.environ.get(k) for k in KEYS}
def setenv(**kw):
    for k in KEYS: os.environ.pop(k, None)
    os.environ.update(kw)

FETCHED = datetime(2026, 12, 22, 9, 0, 0, tzinfo=AZ)
F_MS = int(FETCHED.timestamp() * 1000)

def opt(sym, typ, strike, bid, ask, bid_age=5, ask_age=3, **kw):
    o = {"symbol": sym, "option_type": typ, "strike": strike, "bid": bid, "ask": ask, "last": ask, "volume": 120,
         "open_interest": 4500,
         "bid_date": None if bid_age is None else F_MS - int(bid_age * 1000),
         "ask_date": None if ask_age is None else F_MS - int(ask_age * 1000),
         "greeks": {"delta": -0.2, "gamma": 0.01, "theta": -0.05, "vega": 0.02, "mid_iv": 0.15}}
    o.update(kw); return o

LIST_BODY = {"options": {"option": [
    opt("SPY261222P00723000", "put", 723.0, 0.42, 0.44),
    opt("SPY261222P00722000", "put", 722.0, 0.24, 0.26),
    opt("SPY261222C00729000", "call", 729.0, 0.15, 0.17, bid_age=40, ask_age=12),
    opt("SPY261222C00730000", "call", 730.0, 0.02, 0.03, bid_age=6, ask_age=4),
    opt("SPY261222C00731000", "call", 731.0, 0.01, 0.02, bid_age=None, ask_age=None, bid_date=0),
]}}
SINGLE_BODY = {"options": {"option": opt("QQQ261222C00669000", "call", 669.0, 0.24, 0.25)}}

class FakeResp:
    def __init__(self, body): self.body = body
    def read(self): return json.dumps(self.body).encode()
    def __enter__(self): return self
    def __exit__(self, *a): return False

CALLS = []
def fake_urlopen_factory(body=None, exc=None):
    def fake(req, timeout=None):
        CALLS.append({"url": req.full_url, "method": req.get_method(),
                      "auth_ok": req.get_header("Authorization") == "Bearer " + FAKE_TOKEN,
                      "accept": req.get_header("Accept")})
        if exc: raise exc
        return FakeResp(body)
    return fake

def logs():
    out = ""
    for fn in glob.glob(os.path.join(root, "engine", "logs", "runner-*.log")): out += open(fn).read()
    return out

real_urlopen = urllib.request.urlopen
real_yahoo, real_opt_src = data.chain_yahoo, sources.option_source
try:
    # 1. token lookup
    sources.ENV = MISSING
    setenv()
    check("no token anywhere -> tradier_token() None", sources.tradier_token() is None and sources.tradier_source() is None)
    setenv(TRADIER_ACCESS_TOKEN="  " + FAKE_TOKEN + " \n")
    check(".env absent: token read from environment and stripped", sources.tradier_token() == FAKE_TOKEN)
    check("token set: tradier_source() is TradierSource", isinstance(sources.tradier_source(), sources.TradierSource))
    check("token set: feed label is Tradier OPRA", sources.option_source_label() == sources.TRADIER_NAME
          and sources.option_feed_name() == "Tradier market data (api.tradier.com, OPRA real-time consolidated)")
    setenv(TRADIER_ACCESS_TOKEN="   ")
    check("blank token -> None", sources.tradier_token() is None)
    setenv(ALPACA_API_KEY="k-not-real", ALPACA_SECRET_KEY="s-not-real")
    check("no Tradier, Alpaca keys -> label Alpaca indicative (unchanged)", sources.option_source_label() == "Alpaca market data (indicative)")
    setenv()
    check("no Tradier, no Alpaca -> label Yahoo (unchanged)", sources.option_source_label() == "Yahoo Finance (no Alpaca keys configured)")
    f1 = os.path.join(TMP, "with-tradier.env"); open(f1, "w").write('TRADIER_ACCESS_TOKEN="file-token"\n')
    sources.ENV = f1; setenv(TRADIER_ACCESS_TOKEN="env-token")
    check(".env present with token: file value used", sources.tradier_token() == "file-token")
    f2 = os.path.join(TMP, "no-tradier.env"); open(f2, "w").write("ALPACA_API_KEY=x\n")
    sources.ENV = f2
    check(".env present without token: environment token used", sources.tradier_token() == "env-token")
    sources.ENV = MISSING

    # 2. parsing
    df = sources.parse_tradier_chain(LIST_BODY, FETCHED)
    check("list shape: 5 rows", df is not None and len(df) == 5, None if df is None else len(df))
    need = {"contractSymbol", "strike", "right", "bid", "ask", "lastPrice", "lastTradeDate", "age_s", "fetched_at", "source"}
    check("row schema has every column Alpaca rows have", df is not None and need <= set(df.columns), sorted(set(need) - set(df.columns)) if df is not None else "")
    check("option_type put/call -> right P/C", list(df.right) == ["P", "P", "C", "C", "C"])
    check("strikes, bid, ask mapped", list(df.strike) == [723.0, 722.0, 729.0, 730.0, 731.0] and list(df.bid)[:2] == [0.42, 0.24] and list(df.ask)[:2] == [0.44, 0.26])
    check("volume / open_interest mapped", df.volume.iloc[0] == 120 and df.openInterest.iloc[0] == 4500)
    check("greeks mapped when present", "greek_delta" in df.columns and df.greek_delta.iloc[0] == -0.2)
    check("age_s from ms timestamps uses the newer of bid/ask", abs(df.age_s.iloc[0] - 3) < 1e-6 and abs(df.age_s.iloc[2] - 12) < 1e-6,
          list(df.age_s))
    check("bid_date 0 and ask_date None -> age_s 1e9 (stale)", df.age_s.iloc[4] == 1e9 and pd.isna(df.lastTradeDate.iloc[4]))
    check("source string is Tradier OPRA", all(s == "Tradier market data (api.tradier.com, OPRA real-time consolidated)" for s in df.source))
    d1 = sources.parse_tradier_chain(SINGLE_BODY, FETCHED)
    check("single-dict options.option parsed as one row", d1 is not None and len(d1) == 1 and d1.right.iloc[0] == "C" and d1.strike.iloc[0] == 669.0)
    check("options null -> None", sources.parse_tradier_chain({"options": None}, FETCHED) is None)
    check("missing options -> None", sources.parse_tradier_chain({}, FETCHED) is None)
    check("empty option list -> None", sources.parse_tradier_chain({"options": {"option": []}}, FETCHED) is None)
    check("non-dict body -> None", sources.parse_tradier_chain(None, FETCHED) is None)
    dz = sources.parse_tradier_chain({"options": {"option": [opt("X", "put", 1.0, None, None, bid_age=None, ask_age=None, ask_date=0)]}}, FETCHED)
    check("null bid/ask -> 0.0, zero timestamps -> stale", dz.bid.iloc[0] == 0.0 and dz.ask.iloc[0] == 0.0 and dz.age_s.iloc[0] == 1e9)
    ds = sources.parse_tradier_chain({"options": {"option": [opt("X", "put", 1.0, 0.1, 0.2, bid_age=None, ask_age=None,
                                                                  bid_date=str(F_MS - 7000), ask_date="bad")]}}, FETCHED)
    check("string ms timestamp parsed, bad timestamp ignored", abs(ds.age_s.iloc[0] - 7) < 1e-6, ds.age_s.iloc[0])

    # 3. HTTP request shape (mocked) and read-only guard
    setenv(TRADIER_ACCESS_TOKEN=FAKE_TOKEN)
    CALLS.clear(); urllib.request.urlopen = fake_urlopen_factory(LIST_BODY)
    dfc = sources.TradierSource(FAKE_TOKEN).chain("SPY", "2026-12-22")
    c = CALLS[0] if CALLS else {}
    q = urllib.parse.parse_qs(urllib.parse.urlparse(c.get("url", "https://x/")).query)
    check("chain GET goes to api.tradier.com/v1/markets/options/chains", c.get("url", "").startswith("https://api.tradier.com/v1/markets/options/chains?") and c.get("method") == "GET", c.get("url"))
    check("chain query: symbol, expiration, greeks=true", q.get("symbol") == ["SPY"] and q.get("expiration") == ["2026-12-22"] and q.get("greeks") == ["true"])
    check("headers: Bearer token + Accept application/json", c.get("auth_ok") and c.get("accept") == "application/json")
    check("TradierSource.chain returns parsed rows", dfc is not None and len(dfc) == 5)
    refused = []
    for bad in ("https://api.tradier.com/v1/accounts/abc/orders", "https://sandbox.tradier.com/v1/markets/options/chains", "http://api.tradier.com/v1/markets/quotes"):
        try: sources._tradier_get(bad, FAKE_TOKEN); refused.append(False)
        except RuntimeError: refused.append(True)
    check("non market-data / non-production Tradier URLs refused", all(refused) and len(CALLS) == 1)
    src_text = open(os.path.join(REAL, "engine", "sources.py")).read()
    check("sources.py has no Tradier order/account endpoints", "/v1/accounts" not in src_text and "/orders" not in src_text.split("TRADIER_HOST")[1].split("class AlpacaPaperBroker")[0])

    # 4. feed priority in data.chain
    yahoo_calls, alpaca_calls = [], []
    def fake_yahoo(sym, expiry):
        yahoo_calls.append(sym)
        return pd.DataFrame([{"right": "C", "strike": 600.0, "bid": 0.5, "ask": 0.52, "age_s": 905.0, "source": data.SRC_CHAIN}])
    data.chain_yahoo = fake_yahoo
    class AlpGood:
        name = "fake alpaca"
        def chain(self, sym, expiry):
            alpaca_calls.append(sym)
            return pd.DataFrame([{"right": "C", "strike": 600.0, "bid": 0.5, "ask": 0.52, "age_s": 1.0,
                                  "source": sources.AlpacaSource.name + " (age = quote timestamp)"}])
    class AlpBoom(AlpGood):
        def chain(self, sym, expiry): alpaca_calls.append(sym); raise RuntimeError("alpaca down")
    data._FALLBACK_WARNED.clear()

    setenv(TRADIER_ACCESS_TOKEN=FAKE_TOKEN)
    sources.option_source = lambda: AlpGood()
    urllib.request.urlopen = fake_urlopen_factory(LIST_BODY)
    alpaca_calls.clear(); yahoo_calls.clear()
    df = data.chain("SPY", "2026-12-22")
    check("token set + Tradier OK -> Tradier chain, Alpaca/Yahoo not called", "Tradier" in str(df.source.iloc[0]) and not alpaca_calls and not yahoo_calls)

    urllib.request.urlopen = fake_urlopen_factory(exc=RuntimeError("boom " + FAKE_TOKEN))
    alpaca_calls.clear(); yahoo_calls.clear(); data._FALLBACK_WARNED.clear()
    df = data.chain("SPY", "2026-12-22")
    L = logs()
    check("Tradier raises -> falls back to Alpaca", "Alpaca" in str(df.source.iloc[0]) and alpaca_calls == ["SPY"] and not yahoo_calls)
    check("Tradier failure -> throttled warning in runner log", "WARNING option chain SPY: Tradier OPRA failed (RuntimeError); falling back to Alpaca indicative" in L, L[-300:])
    check("Tradier warning never contains the token", FAKE_TOKEN not in L)
    data.chain("SPY", "2026-12-22")
    check("Tradier warning throttled per symbol", logs().count("WARNING option chain SPY: Tradier OPRA failed") == 1)

    urllib.request.urlopen = fake_urlopen_factory({"options": None})
    alpaca_calls.clear(); data._FALLBACK_WARNED.clear()
    df = data.chain("QQQ", "2026-12-22")
    check("Tradier empty (options null) -> Alpaca + 'empty chain' warning", "Alpaca" in str(df.source.iloc[0])
          and "QQQ: Tradier OPRA failed (empty chain)" in logs())

    sources.option_source = lambda: AlpBoom()
    urllib.request.urlopen = fake_urlopen_factory(exc=RuntimeError("down"))
    yahoo_calls.clear()
    df = data.chain("IWM", "2026-12-22")
    check("Tradier fails and Alpaca fails -> Yahoo", "Yahoo" in str(df.source.iloc[0]) and yahoo_calls == ["IWM"])

    sources.option_source = lambda: None
    yahoo_calls.clear(); data._FALLBACK_WARNED.clear()
    df = data.chain("SPY", "2026-12-22")
    check("Tradier fails, no Alpaca keys -> Yahoo, warning names Yahoo", "Yahoo" in str(df.source.iloc[0])
          and "SPY: Tradier OPRA failed (RuntimeError); falling back to Yahoo" in logs())

    setenv(ALPACA_API_KEY="k-not-real", ALPACA_SECRET_KEY="s-not-real")   # no Tradier token
    sources.option_source = lambda: AlpGood()
    CALLS.clear(); urllib.request.urlopen = fake_urlopen_factory(LIST_BODY)
    alpaca_calls.clear()
    df = data.chain("SPY", "2026-12-22")
    check("no token -> Tradier never called, Alpaca indicative used (unchanged behaviour)", not CALLS and alpaca_calls == ["SPY"] and "Alpaca" in str(df.source.iloc[0]))
    setenv()
    sources.option_source = lambda: None
    CALLS.clear(); yahoo_calls.clear()
    df = data.chain("SPY", "2026-12-22")
    check("no token, no Alpaca -> Yahoo, Tradier never called", not CALLS and yahoo_calls == ["SPY"])

    # 5. spread legs carry the Tradier source and pass quote_problems
    tdf = sources.parse_tradier_chain(LIST_BODY, FETCHED)
    legs = [{"side": "sell", "right": "P", "strike": 723.0, "expiry": "2026-12-22"}, {"side": "buy", "right": "P", "strike": 722.0, "expiry": "2026-12-22"}]
    lq = spreads.leg_quotes(tdf, legs)
    check("spread leg quotes recorded with the Tradier OPRA source", lq is not None and all(l["source"] == sources.TRADIER_NAME for l in lq))
    check("healthy Tradier put spread passes spreads.quote_problems()", lq is not None and spreads.quote_problems(lq) == [], spreads.quote_problems(lq) if lq else "")
    clegs = [{"side": "sell", "right": "C", "strike": 729.0, "expiry": "2026-12-22"}, {"side": "buy", "right": "C", "strike": 730.0, "expiry": "2026-12-22"}]
    cq = spreads.leg_quotes(tdf, clegs)
    check("healthy Tradier call spread passes spreads.quote_problems()", cq is not None and spreads.quote_problems(cq) == [])
    stale = spreads.leg_quotes(tdf, [{"side": "sell", "right": "C", "strike": 730.0, "expiry": "2026-12-22"}, {"side": "buy", "right": "C", "strike": 731.0, "expiry": "2026-12-22"}])
    check("Tradier leg with no quote timestamp is flagged stale by quote_problems()", stale is not None and any("stale" in p for p in spreads.quote_problems(stale)))
    inv = sources.parse_tradier_chain({"options": {"option": [opt("A", "put", 723.0, 0.10, 0.12), opt("B", "put", 722.0, 0.20, 0.22)]}}, FETCHED)
    iq = spreads.leg_quotes(inv, legs)
    check("inverted Tradier vertical still caught by quote_problems()", iq is not None and any("inverted" in p for p in spreads.quote_problems(iq)))
finally:
    urllib.request.urlopen = real_urlopen
    data.chain_yahoo = real_yahoo; sources.option_source = real_opt_src
    for k, v in saved.items():
        if v is None: os.environ.pop(k, None)
        else: os.environ[k] = v
    sources.ENV = REAL_ENV_PATH

print(f"\n{sum(res)}/{len(res)} passed")
sys.exit(0 if all(res) else 1)
