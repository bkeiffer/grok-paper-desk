#!/usr/bin/env python3
"""Tests for the Dec 16, 2026 Alpaca paper-data wiring (GitHub Actions secrets -> environment). PAPER ONLY, temp desk, no network.
NEVER touches ~/trading-desk/.env: sources.ENV is pointed at temp paths only. Run: test_alpaca_env.py <temp_desk_root>"""
import os, sys, json, tempfile, logging
# Source desk root: the box path by default; on GitHub Actions CI it is the repo checkout (parent of engine/). Override: GROK_TEST_SOURCE_ROOT.
REAL = os.environ.get("GROK_TEST_SOURCE_ROOT") or ("/workspace/GROK_TRADING_DESK" if os.path.isdir("/workspace/GROK_TRADING_DESK")
                                                   else os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
root = os.path.abspath(sys.argv[1]); assert os.path.realpath(root) != os.path.realpath(REAL)
os.environ["GROK_DESK_ROOT"] = root
sys.path.insert(0, os.path.join(REAL, "engine"))
import pandas as pd
import sources, data, spreads

res = []
def check(name, ok, detail=""):
    res.append(bool(ok)); print(("PASS " if ok else "FAIL ") + name + (f" | {detail}" if detail else ""))

REAL_ENV_PATH = sources.ENV
TMP = tempfile.mkdtemp(prefix="alpaca_env_test_")
MISSING = os.path.join(TMP, "does-not-exist", ".env")
FAKE = {"ALPACA_API_KEY": "test-key-not-real", "ALPACA_SECRET_KEY": "test-secret-not-real"}
KEYS = ("ALPACA_API_KEY", "ALPACA_SECRET_KEY", "ALPACA_PAPER_TRADE")
saved = {k: os.environ.get(k) for k in KEYS}
def setenv(**kw):
    for k in KEYS: os.environ.pop(k, None)
    os.environ.update(kw)

try:
    # 1. .env absent -> environment
    sources.ENV = MISSING
    setenv(**FAKE)
    check(".env absent: keys read from os.environ", sources.alpaca_keys() == (FAKE["ALPACA_API_KEY"], FAKE["ALPACA_SECRET_KEY"]))
    check(".env absent: option_source() is AlpacaSource", isinstance(sources.option_source(), sources.AlpacaSource))
    check(".env absent: label says Alpaca", sources.option_source_label() == "Alpaca market data (indicative)")
    setenv(**FAKE, ALPACA_PAPER_TRADE="true")
    check("environment ALPACA_PAPER_TRADE=true accepted", sources.alpaca_keys() is not None)
    for v in ("false", "FALSE", " False "):
        setenv(**FAKE, ALPACA_PAPER_TRADE=v)
        check(f"environment ALPACA_PAPER_TRADE={v!r} refused", sources.alpaca_keys() is None)
    setenv(ALPACA_API_KEY=FAKE["ALPACA_API_KEY"])
    check("environment: secret missing -> None", sources.alpaca_keys() is None)
    setenv(ALPACA_SECRET_KEY=FAKE["ALPACA_SECRET_KEY"])
    check("environment: key missing -> None", sources.alpaca_keys() is None)
    setenv(ALPACA_API_KEY="", ALPACA_SECRET_KEY="")
    check("environment: empty keys -> None", sources.alpaca_keys() is None)
    setenv()
    check("environment: no keys set -> None", sources.alpaca_keys() is None)
    check("no keys: label says Yahoo", sources.option_source_label() == "Yahoo Finance (no Alpaca keys configured)")
    check("no keys: option_source() is None", sources.option_source() is None)

    # 2. .env present (TEMP fake file) -> file wins, environment ignored
    f1 = os.path.join(TMP, "fake1.env")
    open(f1, "w").write('ALPACA_API_KEY="file-key"\nALPACA_SECRET_KEY="file-secret"\nALPACA_PAPER_TRADE=true\n')
    sources.ENV = f1
    setenv(ALPACA_API_KEY="env-key", ALPACA_SECRET_KEY="env-secret")
    check(".env present: file keys win over environment", sources.alpaca_keys() == ("file-key", "file-secret"))
    f2 = os.path.join(TMP, "fake2.env")
    open(f2, "w").write("ALPACA_API_KEY=file-key\nALPACA_SECRET_KEY=file-secret\nALPACA_PAPER_TRADE=FALSE\n")
    sources.ENV = f2
    check(".env present: ALPACA_PAPER_TRADE=FALSE refused", sources.alpaca_keys() is None)
    f3 = os.path.join(TMP, "fake3.env")
    open(f3, "w").write("# no keys here\n")
    sources.ENV = f3
    setenv(**FAKE)
    check(".env present but without keys: environment NOT used (file first)", sources.alpaca_keys() is None)
    check("sources.ENV was never the real path during tests", sources.ENV != REAL_ENV_PATH)

    # 3. data.chain falls back to Yahoo and logs a throttled warning
    logf = os.path.join(root, "engine", "logs")
    yahoo_calls = []
    def fake_yahoo(sym, expiry):
        yahoo_calls.append(sym)
        return pd.DataFrame([{"right": "C", "strike": 600.0, "bid": 0.5, "ask": 0.52, "age_s": 905.0, "source": data.SRC_CHAIN}])
    real_yahoo = data.chain_yahoo
    data.chain_yahoo = fake_yahoo
    class Boom:
        name = "fake alpaca"
        def chain(self, sym, expiry): raise RuntimeError("boom with sensitive text")
    class Empty:
        name = "fake alpaca"
        def chain(self, sym, expiry): return pd.DataFrame()
    class Good:
        name = "fake alpaca"
        def chain(self, sym, expiry):
            return pd.DataFrame([{"right": "C", "strike": 600.0, "bid": 0.5, "ask": 0.52, "age_s": 1.0,
                                  "source": sources.AlpacaSource.name + " (age = quote timestamp)"}])
    real_src = sources.option_source
    def logs():
        import glob
        out = ""
        for fn in glob.glob(os.path.join(logf, "runner-*.log")): out += open(fn).read()
        return out
    try:
        sources.option_source = lambda: Boom()
        data._FALLBACK_WARNED.clear()
        df = data.chain("SPY", "2026-12-17")
        L1 = logs()
        check("Alpaca raises -> Yahoo chain returned", df is not None and "Yahoo" in str(df.source.iloc[0]) and yahoo_calls == ["SPY"])
        check("Alpaca raises -> warning written to runner log", "WARNING option chain SPY: Alpaca failed (RuntimeError); falling back to Yahoo" in L1, L1[-300:])
        check("warning does not include exception text", "sensitive" not in L1)
        data.chain("SPY", "2026-12-17")
        check("warning throttled: second failure within 15 min not logged again", logs().count("WARNING option chain SPY") == 1)
        data.chain("QQQ", "2026-12-17")
        check("throttle is per symbol: QQQ logged separately", logs().count("WARNING option chain QQQ") == 1)
        sources.option_source = lambda: Empty()
        data._FALLBACK_WARNED.clear()
        df = data.chain("IWM", "2026-12-17")
        check("Alpaca empty -> Yahoo fallback + 'empty chain' warning", "Yahoo" in str(df.source.iloc[0]) and "IWM: Alpaca failed (empty chain)" in logs())
        sources.option_source = lambda: Good()
        before = logs().count("WARNING option chain")
        df = data.chain("SPY", "2026-12-17")
        check("Alpaca OK -> Alpaca chain, no warning", "Alpaca" in str(df.source.iloc[0]) and logs().count("WARNING option chain") == before)
        sources.option_source = lambda: None
        df = data.chain("SPY", "2026-12-17")
        check("no Alpaca keys -> Yahoo, no fallback warning", "Yahoo" in str(df.source.iloc[0]) and logs().count("WARNING option chain") == before)
    finally:
        data.chain_yahoo = real_yahoo; sources.option_source = real_src

    # 4. spread leg quotes keep the chain source
    ch = pd.DataFrame([{"right": "P", "strike": 590.0, "bid": 0.55, "ask": 0.57, "age_s": 2.0, "source": "Alpaca test source"},
                       {"right": "P", "strike": 589.0, "bid": 0.20, "ask": 0.22, "age_s": 3.0, "source": "Alpaca test source"}])
    legs = [{"side": "sell", "right": "P", "strike": 590.0, "expiry": "2026-12-17"}, {"side": "buy", "right": "P", "strike": 589.0, "expiry": "2026-12-17"}]
    lq = spreads.leg_quotes(ch, legs)
    check("spread leg quotes carry the chain source", lq is not None and all(l.get("source") == "Alpaca test source" for l in lq))
finally:
    for k, v in saved.items():
        if v is None: os.environ.pop(k, None)
        else: os.environ[k] = v
    sources.ENV = REAL_ENV_PATH

print(f"\n{sum(res)}/{len(res)} passed")
sys.exit(0 if all(res) else 1)
