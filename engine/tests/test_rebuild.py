"""Offline tests for the Dec 11, 2026 engine rebuild. PAPER ONLY, no network, never touches the real desk.
Run:  GROK_DESK_ROOT is set by this file itself to a throwaway copy, then:
  /home/box/trading-desk/yfinance/.venv/bin/python engine/tests/test_rebuild.py"""
import os, sys, json, time, shutil, tempfile, threading, subprocess
# Source desk root: the box path by default; on GitHub Actions CI it is the repo checkout (parent of engine/). Override: GROK_TEST_SOURCE_ROOT.
REAL = os.environ.get("GROK_TEST_SOURCE_ROOT") or ("/workspace/GROK_TRADING_DESK" if os.path.isdir("/workspace/GROK_TRADING_DESK")
                                                   else os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
TMP = tempfile.mkdtemp(prefix="grokdesk-test-")
os.environ["GROK_DESK_ROOT"] = TMP
for d in ("DESK_RULES", "tools"): shutil.copytree(os.path.join(REAL, d), os.path.join(TMP, d))
os.makedirs(os.path.join(TMP, "STRATEGY_LAB"))
_a = json.load(open(os.path.join(REAL, "STRATEGY_LAB", "active.json")))   # fixture: pm-break-retest ACTIVE for the fill tests (sections 13+ flip it to shadow/inactive)
_a["strategies"]["pm-break-retest"]["status"] = "active"; _a["strategies"]["key-level-retest"]["status"] = "active"
json.dump(_a, open(os.path.join(TMP, "STRATEGY_LAB", "active.json"), "w"))
sys.path.insert(0, os.path.join(REAL, "engine"))
from datetime import datetime, timedelta
import pandas as pd
import common
assert common.DESK == TMP and common.DESK != common.REAL_DESK, "tests must never run on the real desk"
import data, ledger, limits, executor, runner, strategies as S, key_levels
from common import ET, AZ

RES = []
def check(name, ok, detail=""):
    RES.append((name, bool(ok))); print(("PASS " if ok else "FAIL ") + name + (f" | {detail}" if detail else ""))

CLOCK = [datetime(2026, 12, 14, 7, 41, 30, tzinfo=AZ)]   # Monday, first hour (9:41:30 ET)
fake_now = lambda: CLOCK[0]
for m in (common, executor, ledger, limits, runner, data):
    if hasattr(m, "now_az"): m.now_az = fake_now
S._key_level_signals = lambda day: []          # no network for daily levels in tests (strategy code itself untouched)
def reset_ledger():
    for f in ("state.json", "positions.json", "fills.jsonl", "closed_trades.jsonl", "equity_log.csv"):
        p = os.path.join(TMP, "PAPER_LEDGER", f)
        if os.path.exists(p): os.remove(p)

# 1. folders survive: created with .keep, symlink, recreated after a wipe
check("desk folders created on import with .keep files", all(os.path.exists(os.path.join(TMP, d, ".keep")) for d in common.DESK_DIRS))
check("PIPELINE/5_tickets_approved symlink -> ../APPROVED", os.readlink(os.path.join(TMP, "PIPELINE", "5_tickets_approved")) == "../APPROVED")
shutil.rmtree(os.path.join(TMP, "PIPELINE", "3_skeptic")); shutil.rmtree(os.path.join(TMP, "APPROVED", "processed"))
made = common.ensure_desk_dirs()
check("wiped folders recreated by ensure_desk_dirs()", set(made) >= {"PIPELINE/3_skeptic", "APPROVED/processed"}, str(made))

# 2. hard timeout on a hanging data call
data.CALL_TIMEOUT_S = 1.0; data.FALLBACK_TIMEOUT_S = 1.0
t0 = time.time()
try: data.timed(time.sleep, 30, what="hang test"); ok = False
except data.DataTimeout: ok = True
check("timed() aborts a hanging call", ok and time.time() - t0 < 2.0, f"{time.time() - t0:.2f}s")
check("hung thread is counted", data.hung_threads() >= 1, str(data.hung_threads()))

def hang(*a, **k): time.sleep(30)
data._yf_history = hang; data._chart_api = hang
t0 = time.time(); df = data.bars("SPY", "1m", "1d"); dt = time.time() - t0
check("bars() with BOTH sources hanging returns empty fast (no stall)", df.empty and dt < 3.0, f"{dt:.2f}s, status: {data.last_status('SPY', '1m', '1d')}")
check("empty bars carry a reason", "timed out" in data.last_status("SPY", "1m", "1d"))

# 3. synthetic session that produces a pm-break-retest CALL signal at 9:41 ET
def session_bars(day="2026-12-14"):
    idx, rows = [], []
    t = pd.Timestamp(f"{day} 04:00", tz=ET)
    while t < pd.Timestamp(f"{day} 09:41", tz=ET):
        hh = t.strftime("%H:%M")
        if hh < "09:30": o, h, l, c = 600.5, (601.0 if hh == "08:00" else 600.8), 600.2, 600.5
        elif hh < "09:35": o, h, l, c = 600.5, 600.9, 600.3, 600.6
        elif hh == "09:35": o, h, l, c = 600.6, 601.6, 600.6, 601.5
        elif hh < "09:40": o, h, l, c = 601.9, 602.3, 601.9, 602.1
        else: o, h, l, c = 602.0, 602.0, 601.3, 601.7
        idx.append(t); rows.append((o, h, l, c, 100000)); t += pd.Timedelta(minutes=1)
    return pd.DataFrame(rows, index=pd.DatetimeIndex(idx), columns=data.COLS)
BARS = session_bars()
sig = [x for x in S.day_signals(BARS, 1) if x["strategy"] == "pm-break-retest"]
check("synthetic bars give a pm-break-retest C signal at 9:41 ET (strategy code unchanged)", len(sig) == 1 and sig[0]["dir"] == "C" and sig[0]["time"].strftime("%H:%M") == "09:41", str([(x["strategy"], x["dir"], str(x["time"])) for x in sig]))

def chain_df(spot_ask=0.50):
    f = pd.Timestamp(CLOCK[0]); rows = []
    for k in range(598, 606):
        for r in ("C", "P"):
            ask = spot_ask if (r == "C" and k == 602) or (r == "P" and k == 601) else 0.95
            rows.append({"contractSymbol": f"SPY261214{r}{k * 1000:08d}", "strike": float(k), "right": r, "bid": round(ask - 0.02, 2), "ask": ask,
                         "lastPrice": ask, "lastTradeDate": f - pd.Timedelta(seconds=20), "age_s": 20.0, "fetched_at": f, "source": "TEST chain"})
    return pd.DataFrame(rows)

# 4. runner entry path with EMPTY data -> logged skip, nothing filled, no exception
reset_ledger(); data.bars = lambda *a, **k: data._empty()
data._LAST[("SPY", "1m", "1d")] = "EMPTY: yfinance returned no rows ('possibly delisted; no price data found'); Yahoo chart API fallback returned no rows"
runner.try_entries(ledger.load())
logf = os.path.join(TMP, "engine", "logs", "runner-2026-12-14.log"); lg = open(logf).read() if os.path.exists(logf) else ""
sk = open(os.path.join(TMP, "SKIPPED_TRADES", "2026-12-14.md")).read()
check("empty bars in the first hour -> timestamped runner log SKIP", "2026-12-14 07:41:30 AZ SKIP empty-SPY" in lg)
check("empty bars -> SKIPPED_TRADES entry with the reason", "1m bars EMPTY during first_hour window" in sk and "possibly delisted" in sk)
runner.try_entries(ledger.load())
sk2 = open(os.path.join(TMP, "SKIPPED_TRADES", "2026-12-14.md")).read()
check("repeat empty-bar skips are throttled in SKIPPED_TRADES (still logged)", sk2.count("SPY 1m bars EMPTY") == 1 and open(logf).read().count("SKIP empty-SPY") == 2)

# 5. stale bars -> logged skip
CLOCK[0] = datetime(2026, 12, 14, 7, 45, 30, tzinfo=AZ); data.bars = lambda *a, **k: BARS
runner.try_entries(ledger.load())
check("stale bars (last bar 4+ min old) -> SKIP with age", "SKIP stale-SPY" in open(logf).read())

# 6. runner entry path with a real signal -> paper fill within limits
CLOCK[0] = datetime(2026, 12, 14, 7, 41, 30, tzinfo=AZ)
data.expirations = lambda sym: ["2026-12-14", "2026-12-15"]
data.chain = lambda sym, exp: chain_df()
runner.try_entries(ledger.load())
s = ledger.load(); p = s["positions"][0] if s["positions"] else None
L, prof = common.load_limits()
check("signal -> PAPER fill on the local ledger", p is not None and p["strategy"] == "pm-break-retest" and p["symbol"] == "SPY261214C00602000", json.dumps({k: p.get(k) for k in ("symbol", "qty", "entry_price", "stop", "time_stop_min", "risk_usd")}) if p else "no position")
check("fill respects limits: -20% stop, 15-min time stop, risk <= $100 (5% of $2,000), ask <= $0.65",
      p and p["stop"] == round(p["entry_price"] * 0.8, 2) and p["time_stop_min"] == 15 and p["risk_usd"] <= 100.0 and p["entry_price"] * 100 <= 65, "")
check("limits: $2,000 / 5% daily / $65 / 1 position at any equity / 15 min / -20% / SPY+QQQ+IWM 0DTE (Renn Dec 15, 2026)",
      prof["starting_equity"] == 2000 and prof["daily_loss_stop_pct"] == 0.05 and prof["max_premium_per_contract_usd"] == 65 and
      prof["max_open_positions_rules"] == [{"equity_below": None, "max": 1}] and prof["time_stop_minutes"] == 15 and prof["premium_stop_pct"] == 0.2 and
      L["live_trading_enabled"] is False and L["mode"] == "paper" and prof["base_universe"] == ["SPY 0DTE", "QQQ 0DTE", "IWM 0DTE"])
runner.try_entries(ledger.load())
check("same signal never fills twice / max 1 position", len(ledger.load()["positions"]) == 1)

# 7. manage(): time stop after 15 minutes
CLOCK[0] = datetime(2026, 12, 14, 7, 57, 0, tzinfo=AZ)
executor.manage()
cl = [json.loads(l) for l in open(os.path.join(TMP, "PAPER_LEDGER", "closed_trades.jsonl"))]
check("manage() closes at the 15-min time stop on paper", len(ledger.load()["positions"]) == 0 and "time stop" in cl[-1]["exit_reason"], cl[-1]["exit_reason"] if cl else "")

# 8. desk ticket: sample APPROVED ticket processed on paper (+ a reject + a wait)
reset_ledger(); CLOCK[0] = datetime(2026, 12, 14, 8, 5, 0, tzinfo=AZ)
base = {"id": "20261214-0750-SPY-sample", "skeptic": "CLEARED", "risk": "APPROVED", "route": "TICKET", "asset_type": "option", "side": "BUY",
        "underlying": "SPY", "symbol": "SPY261214C00602000", "option": {"expiry": "2026-12-14", "strike": 602, "right": "C"},
        "entry_price": 0.50, "stop": 0.40, "target": 1.00, "qty": 2, "time_stop_min": 15, "strategy": "test-desk-ticket",
        "expires_at": "2026-12-14T08:30:00-07:00", "entry_trigger": {"type": "price_above", "level": 601.5, "symbol": "SPY"}, "test": False}
A = os.path.join(TMP, "APPROVED")
json.dump(base, open(os.path.join(A, "20261214-0750-SPY-sample.json"), "w"))
json.dump(base | {"entry_trigger": "if SPY reclaims 601.5"}, open(os.path.join(A, "20261214-0751-SPY-freetext.json"), "w"))
px = lambda sym: {"price": 601.7, "age_s": 30, "source": "TEST"}
data.chain = lambda sym, exp: chain_df()
out = executor.process_tickets(now=CLOCK[0], price_fn=px)
r = {o["ticket"]: o["result"] for o in out}
check("APPROVED ticket with structured trigger met -> FILLED on paper", r.get("20261214-0750-SPY-sample.json", "").startswith("FILLED"), r.get("20261214-0750-SPY-sample.json"))
check("free-text trigger ticket -> REJECTED at the gate", r.get("20261214-0751-SPY-freetext.json", "").startswith("REJECTED") and "non-machine-checkable" in r["20261214-0751-SPY-freetext.json"])
check("processed tickets moved to APPROVED/processed with executor_result", sorted(f for f in os.listdir(os.path.join(A, "processed")) if f.endswith(".json")) == ["20261214-0750-SPY-sample.json", "20261214-0751-SPY-freetext.json"])
CLOCK[0] = datetime(2026, 12, 14, 8, 6, 0, tzinfo=AZ)
data.chain = lambda sym, exp: chain_df().assign(bid=lambda d: d.bid.where(d.contractSymbol != "SPY261214C00602000", 0.38))
executor.manage()
cl = [json.loads(l) for l in open(os.path.join(TMP, "PAPER_LEDGER", "closed_trades.jsonl"))]
check("-20% premium stop closes the ticket position (bid 0.38 <= stop 0.40)", not ledger.load()["positions"] and "premium stop" in cl[-1]["exit_reason"], cl[-1]["exit_reason"])
json.dump(base | {"entry_trigger": {"type": "price_above", "level": 605.0, "symbol": "SPY"}}, open(os.path.join(A, "20261214-0805-SPY-wait.json"), "w"))
out = executor.process_tickets(now=CLOCK[0], price_fn=px)
check("after a -$24 stop-out the HARD $100 daily budget ($2,000 capital) still has room: ticket WAITS for its trigger", out and out[0]["result"].startswith("WAITING: trigger not met"), out[0]["result"] if out else "")
reset_ledger()
json.dump(base | {"entry_trigger": {"type": "price_above", "level": 605.0, "symbol": "SPY"}}, open(os.path.join(A, "20261214-0805-SPY-wait.json"), "w"))
out = executor.process_tickets(now=CLOCK[0], price_fn=px)
check("trigger not met -> ticket WAITS in APPROVED/", out and out[0]["result"].startswith("WAITING: trigger not met"), out[0]["result"] if out else "")
os.remove(os.path.join(A, "20261214-0805-SPY-wait.json"))

# 9. full loop with a HANGING data source: loop finishes, heartbeat records the duration
reset_ledger()
data.bars = runner.data.bars = __import__("importlib").reload(data).bars  # fresh data module with hanging sources
for m in (data,): m.now_az = fake_now
data.CALL_TIMEOUT_S = 1.0; data.FALLBACK_TIMEOUT_S = 1.0; data._yf_history = hang; data._chart_api = hang
runner.data = data
CLOCK[0] = datetime(2026, 12, 14, 7, 50, 0, tzinfo=AZ)
t0 = time.time(); runner.loop(max_loops=2, sleep=lambda s: None); dt = time.time() - t0
hb = json.load(open(os.path.join(TMP, "PERFORMANCE", "runner_heartbeat.json")))
check("2 loops complete despite hanging Yahoo (no stall)", runner.ST["loop"] == 2 and dt < 15, f"{dt:.1f}s")
check("heartbeat has loop, phase, last_loop_seconds, hung_data_threads", all(k in hb for k in ("loop", "phase", "last_loop_seconds", "hung_data_threads", "version")) and hb["last_loop_seconds"] is not None, json.dumps(hb))
check("hanging-data skip is logged with the timeout reason", "timed out after 1s" in open(logf).read())

# 10. in-process watchdog: an overrun phase triggers re-exec; a freeze does not
calls = []
runner.reexec = lambda why: calls.append(why) or (_ for _ in ()).throw(SystemExit)
runner.ST["deadline"] = time.time() - 1; runner.ST["phase"] = "test overrun"
th = threading.Thread(target=lambda: (lambda: None)() or _wd(), daemon=True)
def _wd():
    try: runner.watchdog()
    except SystemExit: pass
th = threading.Thread(target=_wd, daemon=True); th.start(); th.join(20)
check("watchdog re-execs on a phase overrun", calls and "test overrun" in calls[0], calls[0] if calls else "no call")

# 11. validate.py accepts --stage 1 and --stage 1_candidates
PY = sys.executable; V = os.path.join(REAL, "PIPELINE", "validate.py")
f = os.path.join(REAL, "PIPELINE", "6_done", sorted(os.listdir(os.path.join(REAL, "PIPELINE", "6_done")))[0])
o1 = subprocess.run([PY, V, "check", f, "--stage", "1"], capture_output=True, text=True).stdout
o2 = subprocess.run([PY, V, "check", f, "--stage", "1_candidates"], capture_output=True, text=True).stdout
check("validate.py: '--stage 1' == '--stage 1_candidates' (no 'unknown stage')", "unknown stage" not in o1 and "[1_candidates]" in o1 and o1.splitlines()[0].split()[-1] == o2.splitlines()[0].split()[-1])

# 12. log_skip.py guard (runs against the throwaway desk)
LS = os.path.join(REAL, "tools", "log_skip.py"); env = dict(os.environ)
g1 = subprocess.run([PY, LS, "SKEPTIC", "REJECTED", "AMZN 260C ~85 w/ spread\ncd /workspace/GROK_TRADING_DESK; $V tools/log_skip.py X"], capture_output=True, text=True, env=env)
g2 = subprocess.run([PY, LS, "SKEPTIC", "REJECTED", "META 660C ~00/contract"], capture_output=True, text=True, env=env)
g3 = subprocess.run([PY, LS, "SKEPTIC", "REJECTED", "META 660C spread 2.30, ~$600/contract, FOMC in window"], capture_output=True, text=True, env=env)
check("log_skip.py refuses pasted shell text", g1.returncode == 1 and "REFUSED" in g1.stdout)
check("log_skip.py refuses an eaten $ amount ('~00')", g2.returncode == 1 and "REFUSED" in g2.stdout)
check("log_skip.py logs a clean reason (to the test desk only)", g3.returncode == 0 and "~$600/contract" in open(os.path.join(TMP, "SKIPPED_TRADES", "skipped.jsonl")).read())

# ============================================================ 13. Dec 14, 2026 changes: price band, shadow mode, inactive strategy, backtest cap
AJ = os.path.join(TMP, "STRATEGY_LAB", "active.json"); DONE = os.path.join(TMP, "engine", "logs", "done.json")
SHADOW = os.path.join(TMP, "STRATEGY_LAB", "shadow_signals.jsonl")
def set_status(name, st):
    a = json.load(open(AJ)); a["strategies"][name]["status"] = st; json.dump(a, open(AJ, "w"))
def fresh():
    reset_ledger()
    for f in (DONE, SHADOW):
        if os.path.exists(f): os.remove(f)
def band_chain(calls):
    """calls: {strike: ask or (bid, ask)}; every other call strike and all puts are $0.95 (above the $0.65 cap)."""
    f = pd.Timestamp(CLOCK[0]); rows = []
    for k in range(598, 606):
        for r in ("C", "P"):
            v = calls.get(k, 0.95) if r == "C" else 0.95
            bid, ask = v if isinstance(v, tuple) else (round(v - 0.02, 2), v)
            rows.append({"contractSymbol": "SPY261214%s%08d" % (r, k * 1000), "strike": float(k), "right": r, "bid": bid, "ask": ask, "lastPrice": ask,
                         "lastTradeDate": f - pd.Timedelta(seconds=20), "age_s": 20.0, "fetched_at": f, "source": "TEST chain"})
    return pd.DataFrame(rows)
def skips():
    p = os.path.join(TMP, "SKIPPED_TRADES", "skipped.jsonl"); return [json.loads(l) for l in open(p)] if os.path.exists(p) else []
def fills():
    p = os.path.join(TMP, "PAPER_LEDGER", "fills.jsonl"); return [l for l in open(p) if l.strip()] if os.path.exists(p) else []
CLOCK[0] = datetime(2026, 12, 14, 7, 41, 30, tzinfo=AZ); data.bars = lambda *a, **k: BARS; data.expirations = lambda sym: ["2026-12-14", "2026-12-15"]
L, prof = common.load_limits()
check("limits.json has min_premium_per_contract_usd 40 next to the $65 cap (both bounds)", prof["min_premium_per_contract_usd"] == 40.0 and prof["max_premium_per_contract_usd"] == 65.0 and common.min_premium_usd(prof) == 40.0)
check("min_premium_usd() can never be lowered below $40 by config", common.min_premium_usd({"min_premium_per_contract_usd": 5}) == 40.0 and common.min_premium_usd({}) == 40.0 and common.min_premium_usd({"min_premium_per_contract_usd": 50}) == 50.0)

# 13a. band: skips $0.95/$0.70 (over cap) and $0.30/$0.14 (below floor), buys the nearest-the-money strike inside $0.40-$0.65
fresh(); set_status("pm-break-retest", "active")
data.chain = lambda sym, exp: band_chain({601: 0.95, 602: 0.70, 603: 0.55, 604: 0.30, 605: 0.14})
runner.try_entries(ledger.load()); s = ledger.load(); p = s["positions"][0] if s["positions"] else None
check("band: buys the $0.55 strike (603C), skipping $0.70 (over $65) and $0.30/$0.14 (under $40)", p is not None and p["symbol"] == "SPY261214C00603000" and abs(p["entry_price"] - 0.55) < 1e-9, json.dumps({k: p.get(k) for k in ("symbol", "qty", "entry_price", "stop", "risk_usd")}) if p else "no position")
check("band fill: qty 9 (scaled within the $100 daily max), risk <= $100, -20% stop, cost per contract inside $40-$65", p and p["qty"] == 9 and p["risk_usd"] <= 100 and p["stop"] == 0.44 and 40 <= p["entry_price"] * 100 <= 65)

# 13b. today's trade replayed (only $0.14/$0.10 strikes under the cap): no fill, SKIP logged with the band reason
fresh(); n0 = len(skips())
data.chain = lambda sym, exp: band_chain({601: 0.95, 602: 0.95, 603: 0.14, 604: 0.10, 605: 0.08})
runner.try_entries(ledger.load()); new = skips()[n0:]
check("skip path: penny-only chain (the $0.14 trade of Dec 14) -> NO fill", not ledger.load()["positions"] and not fills())
check("skip path: SKIP reason names the band", new and "no strike $0.40-0.65" in new[-1]["reason"] and new[-1]["strategy"] == "pm-break-retest", new[-1]["reason"] if new else "no skip logged")
fresh(); n0 = len(skips())
data.chain = lambda sym, exp: band_chain({601: 0.95, 602: 0.95, 603: (0.30, 0.55), 604: 0.30})
runner.try_entries(ledger.load()); new = skips()[n0:]
check("skip path: in-band strike with a wide spread -> 'no strike $0.40-0.65 passes spread filter'", not ledger.load()["positions"] and new and "no strike $0.40-0.65 passes spread filter" in new[-1]["reason"], new[-1]["reason"] if new else "")

# 13c. sizing under the $25 risk at the -20% stop (and the $65 cap)
want = {0.40: 3, 0.50: 2, 0.55: 2, 0.60: 2, 0.65: 1}; got = {}
for a_, q_ in want.items():
    data.chain = lambda sym, exp, a_=a_: band_chain({601: a_, 602: a_, 603: a_, 604: a_, 605: a_})
    pk, why = runner.pick_contract("SPY", "2026-12-14", "C", 601.7, 25.0, 500.0, prof, 0.03); got[a_] = pk["qty"] if pk else why
    if pk: assert pk["qty"] * ((pk["ask"] - pk["stop"]) * 100 + 0.06) <= 25 + 1e-9 and pk["ask"] * 100 <= 65
check("sizing: 3 @ $0.40, 2 @ $0.50-0.60, 1 @ $0.65 (risk <= $25 at the -20% stop)", got == want, str(got))
data.chain = lambda sym, exp: band_chain({601: 0.66, 602: 0.66}); pk, why = runner.pick_contract("SPY", "2026-12-14", "C", 601.7, 25.0, 500.0, prof, 0.03)
check("$0.66 is over the $65 cap (no pick)", pk is None); data.chain = lambda sym, exp: band_chain({601: 0.39, 602: 0.39}); pk2, _ = runner.pick_contract("SPY", "2026-12-14", "C", 601.7, 25.0, 500.0, prof, 0.03)
check("$0.39 is under the $40 floor (no pick)", pk2 is None)

# 13d. every other entry path enforces the floor too: limits.check_entry (engine + tickets), ticket_gate, validate.py
tk = {"asset_type": "option", "side": "BUY", "strategy": "t", "underlying": "SPY", "option": {"expiry": "2026-12-14", "strike": 719, "right": "C"}, "qty": 2, "stop": 0.11}
r14 = limits.check_entry(tk, ledger.load(), entry_price=0.14); r50 = limits.check_entry(dict(tk, stop=0.40), ledger.load(), entry_price=0.50)
check("limits.check_entry rejects a $0.14 ask (below the $40 floor) and passes $0.50", r14["status"] == "FAIL" and any("below the $40" in x for x in r14["reasons"]) and not any("premium floor" in x for x in r50["reasons"]), str(r14["reasons"][:1]))
gt = executor.ticket_gate(base | {"entry_price": 0.14, "stop": 0.11, "qty": 2}, "x.json", now=CLOCK[0], s=ledger.load())
check("desk ticket with a $0.14 ask is rejected by ticket_gate (floor)", any("premium floor" in x for x in gt), str([x for x in gt if "floor" in x]))

# 13e. SHADOW mode: signal detected + logged, NO fill, NO ledger write; flipping the flag back restores fills with no code change
fresh(); set_status("pm-break-retest", "shadow")
data.chain = lambda sym, exp: band_chain({603: 0.55}); n0 = len(skips()); runner.try_entries(ledger.load())
rec = [json.loads(l) for l in open(SHADOW)] if os.path.exists(SHADOW) else []
check("shadow: NO paper fill and no open position", not fills() and not ledger.load()["positions"])
check("shadow: signal recorded in shadow_signals.jsonl with the contract it WOULD have bought", len(rec) == 3 and sorted(x["universe"] for x in rec) == ["IWM 0DTE", "QQQ 0DTE", "SPY 0DTE"] and all(x["strategy"] == "pm-break-retest" and x["fills"] == 0 and x["would_buy"] for x in rec) and [x for x in rec if x["universe"] == "SPY 0DTE"][0]["would_buy"]["contract"] == "SPY261214C00603000" and [x for x in rec if x["universe"] == "SPY 0DTE"][0]["would_buy"]["qty"] == 9, json.dumps(rec)[:1500])
lgt = open(logf).read()
check("shadow: runner log has a SHADOW line saying no order was placed", "SHADOW pm-break-retest-C-" in lgt and "NO order placed (shadow mode)" in lgt)
runner.try_entries(ledger.load()); check("shadow: the same signal is not logged twice", len(open(SHADOW).read().splitlines()) == 3)
fresh(); data.chain = lambda sym, exp: band_chain({603: 0.55}); _pa = limits.pause_active; limits.pause_active = lambda: {"reason": "test"}
runner.try_entries(ledger.load()); limits.pause_active = _pa
check("shadow: still logged while trading is blocked (e.g. pause / budget used), still no fill", len(open(SHADOW).read().splitlines()) == 3 and not fills())
fresh(); data.chain = lambda sym, exp: band_chain({603: (0.30, 0.55)}); runner.try_entries(ledger.load()); r2 = [json.loads(l) for l in open(SHADOW)]
check("shadow: records the band skip reason when no strike qualifies", r2 and r2[0]["would_buy"] is None and "passes spread filter" in r2[0]["would_skip"], str(r2[0]["would_skip"]) if r2 else "")
fresh(); set_status("pm-break-retest", "active"); data.chain = lambda sym, exp: band_chain({603: 0.55}); runner.try_entries(ledger.load())
check("restore: setting status back to active in active.json (no code change) fills again", len(ledger.load()["positions"]) == 1 and not os.path.exists(SHADOW))

# 13f. inactive strategy: ignored (no fill, no shadow record); the REAL active.json carries the Dec 14 settings
fresh(); set_status("pm-break-retest", "inactive"); data.chain = lambda sym, exp: band_chain({603: 0.55})
runner.try_entries(ledger.load()); check("inactive: signal ignored, no fill, no shadow record", not fills() and not os.path.exists(SHADOW) and "pm-break-retest" not in runner.active_cfg())
fresh(); set_status("pm-break-retest", "active"); set_status("key-level-retest", "inactive")
_ds = S.day_signals; S.day_signals = lambda df, bm: [dict(x, strategy="key-level-retest") for x in _ds(df, bm) if x["strategy"] == "pm-break-retest"]
runner.try_entries(ledger.load()); S.day_signals = _ds
check("key-level-retest inactive: its signal is ignored (no fill, no shadow record)", not fills() and not os.path.exists(SHADOW) and "key-level-retest" not in runner.active_cfg())
RA = json.load(open(os.path.join(REAL, "STRATEGY_LAB", "active.json")))["strategies"]
check("REAL active.json: pm-break-retest = shadow, key-level-retest = inactive, both with reason + date 2026-12-14",
      RA["pm-break-retest"]["status"] == "shadow" and RA["key-level-retest"]["status"] == "inactive" and "2026-12-14" in RA["pm-break-retest"]["reason"] and "2026-12-14" in RA["key-level-retest"]["reason"] and "restore" in RA["pm-break-retest"]["reason"].lower(),
      str({k: v["status"] for k, v in RA.items()}))
check("REAL active.json: every long-option strategy is shadow/inactive (only premium-credit-spreads may be active, Renn Dec 15, 2026: defined-risk spreads)", all(v["status"] in ("shadow", "inactive") for k, v in RA.items() if k != "premium-credit-spreads") and RA.get("premium-credit-spreads", {}).get("status", "shadow") in ("active", "shadow", "inactive"))

# 13g. backtest.simulate enforces the $65 cap and the $40 floor
import backtest as B
idx = pd.date_range("2026-12-14 09:30", "2026-12-14 11:00", freq="1min", tz=ET)
day = pd.DataFrame({"Open": 602.0, "High": 602.05, "Low": 601.95, "Close": 602.0, "Volume": 1000}, index=idx)
sg = {"time": pd.Timestamp("2026-12-14 09:41", tz=ET), "spot": 602.0, "dir": "C", "strategy": "t", "window": "first_hour"}
t_new = B.simulate(day, sg, 1, 0.15, 25.0, prof, 0.03); t_old = B.simulate(day, sg, 1, 0.15, 25.0, prof, 0.03, price_band=False)
check("backtest.simulate: entry ask inside $0.40-$0.65 and risk <= budget (cap enforced)", t_new and 0.40 <= t_new["entry"] <= 0.65 and t_new["risk"] <= 25, str(t_new and (t_new["entry"], t_new["qty"], t_new["risk"])))
check("backtest.simulate: the old uncapped behaviour (price_band=False) would have bought above $0.65 (the bug)", t_old and t_old["entry"] > 0.65, str(t_old and t_old["entry"]))
check("backtest.simulate: no strike in the band (low vol, every ask < $0.40) -> None, no trade", B.simulate(day, sg, 1, 0.02, 25.0, prof, 0.03) is None and B.simulate(day, sg, 1, 0.02, 25.0, prof, 0.03, price_band=False) is not None)
check("backtest.simulate: put side also band-limited", (lambda t: t and 0.40 <= t["entry"] <= 0.65)(B.simulate(day, dict(sg, dir="P"), 1, 0.15, 25.0, prof, 0.03)))

n_fail = sum(1 for _, ok in RES if not ok)
print(f"\n{len(RES) - n_fail}/{len(RES)} passed; test desk {TMP}")
shutil.rmtree(TMP, ignore_errors=True)
sys.exit(1 if n_fail else 0)
