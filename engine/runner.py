"""Autonomous paper runner. One long-lived loop (started by ensure_runner.sh, nohup):
 - pre-open (~90 min before the bell): Form 4 insider scan
 - regular session, every 60 s: mark/manage positions, kill/bust/goal checks, desk tickets, then new entries from ACTIVE
   strategies inside allowed windows (first hour, last hour; midday only behind the RVOL/catalyst filter)
 - after close: scorecard, PERFORMANCE/report.md, status.json; Friday (last session of the week): weekly re-score
Stop: touch engine/STOP (process exits) or run engine/stop_runner.sh. Trading kill: touch /workspace/GROK_TRADING_DESK/KILL.

Rebuilt Dec 11, 2026 (desk review). Strategy logic, windows and every limit are unchanged. What changed:
 - every data call has a hard timeout (data.timed); empty/stale bars are logged with a reason (runner log + SKIPPED_TRADES)
 - one timestamped log line per entries check, so "was the window actually evaluated?" is answerable from the log
 - heartbeat records loop number, phase, last loop duration, hung data threads and the gap before the loop
 - loop gaps > 150 s are logged (box hibernation freezes this process; see engine/README.md)
 - an in-process watchdog re-execs the runner if one loop phase overruns its deadline; ensure_runner.sh restarts a runner
   whose heartbeat is older than 3 minutes (after a recheck, so a box that just woke up is not killed)
 - a data failure during an entry (expiry list / option chain) no longer burns the signal: it retries while still fresh
 - single-instance lock; desk folders recreated with .keep files on start; stdout/stderr lines are timestamped"""
import os, sys, json, time, math, traceback, subprocess, threading, logging, fcntl
from datetime import datetime, timedelta, time as T
from common import (P, ET, AZ, now_az, iso, audit, load_limits, assert_paper, in_session, session_bounds_az, is_trading_day,
                    EARLY_CLOSE, hm, jdump, jappend, max_positions, ensure_desk_dirs, min_premium_usd)
import ledger, limits, data, executor, strategies as S

VERSION = "2026-12-15-actions-owner"
STOP = P("engine", "STOP"); EXTRA_STOP = os.environ.get("GROK_RUNNER_STOP_FILE")  # cloud job graceful stop (not a desk STOP)
HB = P("PERFORMANCE", "runner_heartbeat.json"); DONE = P("engine", "logs", "done.json")
LOCK = P("engine", "logs", "runner.lock")
SHADOW_LOG = P("STRATEGY_LAB", "shadow_signals.jsonl")   # strategies with status "shadow" in active.json: signals logged here, never filled
GAP_LOG_S = 150            # a loop that starts this long after the previous one is logged as a gap
PHASE_DEFAULT_S = 300      # in-process watchdog: max seconds any normal loop phase may take before the runner re-execs
MAX_HUNG_THREADS = 3       # abandoned (timed-out) data threads tolerated before a clean re-exec
HOST = os.environ.get("GROK_RUNNER_HOST", "box")   # "actions" = GitHub Actions cloud runner (Dec 15, 2026; see engine/README.md)
OWNER_FILE = P("engine", "SESSION_OWNER")          # box-only flag: "actions" = the cloud runner owns the session, the box runner must not run
def owner_blocks():
    """True when this is the BOX runner and engine/SESSION_OWNER says the GitHub Actions runner owns the session (no double trading)."""
    if HOST == "actions": return False
    try: return open(OWNER_FILE).read().strip().lower() == "actions"
    except OSError: return False
def stop_requested(): return os.path.exists(STOP) or bool(EXTRA_STOP and os.path.exists(EXTRA_STOP))
def _nap(sec):
    """Sleep up to sec seconds, waking early on a STOP / cloud stop file so a handoff takes ~1 s instead of up to 60 s."""
    end = time.time() + sec
    while time.time() < end:
        if stop_requested(): return
        time.sleep(min(1.0, max(0.0, end - time.time())))
SKIP_THROTTLE_MIN = 15     # same data-skip reason goes to SKIPPED_TRADES at most once per 15 min (every one goes to the log)

def log(msg):
    t = now_az()
    with open(P("engine", "logs", f"runner-{t:%Y-%m-%d}.log"), "a") as f: f.write(f"{t:%Y-%m-%d %H:%M:%S} AZ {msg}\n")
def done_get():
    try: return json.load(open(DONE)) if os.path.exists(DONE) else {}
    except Exception: return {}
def done_set(k): d = done_get(); d[k] = iso(); jdump(DONE, d)
def done_del(k): d = done_get(); d.pop(k, None); jdump(DONE, d)

_SKIPS = {}
def skip_throttled(kind, reason, strategy=None, details=None):
    """Data/engine skip: every occurrence goes to the runner log; SKIPPED_TRADES gets the first one per kind per 15 min."""
    log(f"SKIP {kind}: {reason}")
    now = time.time(); last = _SKIPS.get(kind)
    if last and now - last["t"] < SKIP_THROTTLE_MIN * 60: last["n"] += 1; return
    n = last["n"] if last else 0
    _SKIPS[kind] = {"t": now, "n": 0}
    executor.log_skip("ENGINE", reason + (f" (repeated {n}x in the previous {SKIP_THROTTLE_MIN} min; see engine/logs)" if n else ""), strategy, details)

def active_cfg():
    return {k: v for k, v in json.load(open(P("STRATEGY_LAB", "active.json")))["strategies"].items() if v["status"] != "inactive"}

def expiry_for(sym, dte):
    today = now_az().astimezone(ET).date().isoformat(); exps = [e for e in data.expirations(sym) if e >= today]
    if dte == 0: return today if today in exps else None
    later = [e for e in exps if e > today]; return later[dte - 1] if len(later) >= dte else None

def pick_contract(sym, expiry, right, spot, cap, cash, prof, fee):
    """Nearest-the-money strike whose ASK is inside the price band $0.40-$0.65 ($40-$65 per contract; Renn, Dec 14, 2026) and that passes the
    quote-freshness (<= 120 s since the last trade) and spread filters, sized so the -20% stop risk fits the remaining daily budget (cap).
    Returns (pick, "") or (None, reason). Never buys outside the band; if nothing in the band passes, the signal is skipped (reason logged)."""
    ch = data.chain(sym, expiry)
    if ch is None: return None, f"no {expiry} chain for {sym}"
    lo_usd, hi_usd = min_premium_usd(prof), float(prof.get("max_premium_per_contract_usd") or 1e9)
    band = f"${lo_usd / 100:.2f}-{hi_usd / 100:.2f}" if hi_usd < 1e8 else f"${lo_usd / 100:.2f}+"
    c = ch[(ch.right == right) & ((ch.strike >= math.floor(spot)) if right == "C" else (ch.strike <= math.ceil(spot)))]
    c = c.sort_values("strike", ascending=(right == "C"))
    above = below = 0; fails = {"spread": 0, "stale": 0, "risk": 0, "cash": 0}; stale_ex = ""
    for _, r in c.iterrows():
        bid, ask = float(r.bid or 0), float(r.ask or 0)
        if bid <= 0 or ask <= 0: continue
        if ask * 100 > hi_usd + 1e-9: above += 1; continue
        if ask * 100 < lo_usd - 1e-9: below += 1; continue
        if r.age_s > 120: fails["stale"] += 1; stale_ex = stale_ex or f"{r.contractSymbol} last trade {r.age_s:.0f}s ago"; continue
        if (ask - bid) > max(0.03, 0.10 * ask): fails["spread"] += 1; continue
        stop = round(ask * (1 - prof["premium_stop_pct"]), 2); risk1 = (ask - stop) * 100 + 2 * fee
        if risk1 > cap: fails["risk"] += 1; continue
        qty = int(min(cap // risk1, cash // (ask * 100 + fee)))
        if qty < 1: fails["cash"] += 1; continue
        return {"contract": r.contractSymbol, "strike": float(r.strike), "bid": bid, "ask": ask, "stop": stop,
                "target": round(ask * (1 + prof["premium_target_pct"]), 2), "qty": qty, "age_s": float(r.age_s)}, ""
    detail = f"{above} strike(s) priced above ${hi_usd / 100:.2f}, {below} below ${lo_usd / 100:.2f}" if hi_usd < 1e8 else f"{below} below ${lo_usd / 100:.2f}"
    n_in = sum(fails.values())
    if n_in == 0: return None, f"no strike {band} available on the near-the-money side ({detail})"
    rej = ", ".join(f"{k} {v}" for k, v in fails.items() if v)
    head = {"spread": f"no strike {band} passes spread filter", "stale": f"no strike {band} passes quote-freshness filter ({stale_ex})",
            "risk": f"no strike {band} fits the remaining daily loss budget ${cap:.2f} at the -{prof['premium_stop_pct']:.0%} stop",
            "cash": f"no strike {band} affordable with cash ${cash:.2f}"}
    first = next(k for k in ("spread", "stale", "risk", "cash") if fails[k])
    return None, f"{head[first]} (in-band strikes rejected: {rej}; {detail})"

def shadow_signal(sym, dte, u, w, sg, key, prof, L, s):
    """SHADOW mode (status "shadow" in STRATEGY_LAB/active.json): detect + log the signal and what the engine WOULD have bought, but place NO
    paper order and write nothing to the ledger. One JSON line per signal in STRATEGY_LAB/shadow_signals.jsonl and a SHADOW line in the runner log."""
    rec = {"time": iso(), "key": key, "strategy": sg["strategy"], "dir": sg["dir"], "window": w, "universe": u, "signal_time": str(sg["time"]),
           "spot": sg["spot"], "reason": sg["reason"], "levels": sg.get("levels"), "would_buy": None, "would_skip": None, "fills": 0}
    try:
        exp = expiry_for(sym, dte)
        if not exp: rec["would_skip"] = f"no {u} expiry today"
        else:
            budget = limits.remaining_daily_budget(s, prof)["budget_usd"]   # full daily budget: the question is what the setup would have done
            pick, why = pick_contract(sym, exp, sg["dir"], sg["spot"], budget, s["cash"], prof, L["fills"]["commission_per_contract_usd"])
            if pick: rec["would_buy"] = pick
            else: rec["would_skip"] = why
    except Exception as e:
        rec["error"] = f"{type(e).__name__}: {e}"
    jappend(SHADOW_LOG, rec)
    wb = rec["would_buy"]
    log(f"SHADOW {key}: {sg['strategy']}-{sg['dir']} spot {sg['spot']:.2f} [{w}] NO order placed (shadow mode); "
        + (f"would have bought {wb['qty']} x {wb['contract']} at ask ${wb['ask']:.2f}" if wb else f"would have skipped: {rec['would_skip'] or rec.get('error')}"))

def midday_filter(sym, prof):
    rv, how = data.rvol_5m(sym)
    if rv is not None and rv >= prof["midday_filter"]["rvol_min"]: return f"rvol {rv:.2f}x ({how})"
    cat = data.catalyst()
    return cat

def try_entries(s):
    L, prof = load_limits(); t_et = now_az().astimezone(ET)
    # When trading is blocked (kill/pause/bust/goal, or the 1 position is already open) only SHADOW strategies are still evaluated: they
    # place no orders, and their signals must keep being logged so the shadow sample is not biased by the day's P&L.
    blocked = bool(s["kill"].get("active") or s.get("busted") or s.get("goal_reached") or os.path.exists(P("KILL")) or limits.pause_active()
                   or len(s["positions"]) >= max_positions(prof, ledger.equity(s)))
    w = S.window_of(t_et.time())
    if t_et.date() in EARLY_CLOSE and w != "first_hour": return
    if w is None: return
    cfg = active_cfg()
    if blocked: cfg = {k: v for k, v in cfg.items() if v["status"] == "shadow"}
    if not cfg: return
    unis = sorted({u for v in cfg.values() for u in v["universe"]})
    for u in unis:
        sym, dte = u.split()[0], (0 if "0DTE" in u else 1)
        _phase(f"bars {sym}")
        df = data.bars(sym, "1m", "1d")
        if df.empty:
            skip_throttled(f"empty-{sym}", f"{sym} 1m bars EMPTY during {w} window, entries not evaluated: {data.last_status(sym, '1m', '1d')}", None, {"window": w}); continue
        n_all = len(df)
        df = df[[(ix + timedelta(minutes=1)).to_pydatetime() <= now_az() for ix in df.index]]  # completed bars only
        if df.empty:
            skip_throttled(f"nocomplete-{sym}", f"{sym}: {n_all} bars but none completed yet during {w} window", None, {"window": w}); continue
        age = data.bar_age_seconds(df)
        if age > L["fills"]["max_quote_age_seconds"]:
            skip_throttled(f"stale-{sym}", f"{sym} 1m bars STALE during {w} window: last completed bar {df.index[-1]:%H:%M} ET is {age:.0f}s old "
                           f"> {L['fills']['max_quote_age_seconds']}s, entries not evaluated ({data.last_status(sym, '1m', '1d')})", None, {"window": w}); continue
        _phase(f"signals {sym}")
        sigs = [x for x in S.day_signals(df, 1) if (t_et - x["time"].to_pydatetime()).total_seconds() <= 120]
        names = ", ".join(f"{x['strategy']}-{x['dir']}" for x in sigs)
        log(f"entries check {u} [{w}]: {len(df)} completed 1m bars, last {df.index[-1]:%H:%M} ET, age {age:.0f}s, fresh signals {len(sigs)} {names}".rstrip())
        for sg in sigs:
            c = cfg.get(sg["strategy"])
            if not c or u not in c["universe"]: continue
            filt = None
            if w == "midday":
                if not c.get("midday"): log(f"signal {sg['strategy']}-{sg['dir']} ignored: midday entries are off for it in active.json"); continue
                _phase("midday filter")
                filt = midday_filter(sym, prof)
                if not filt: executor.log_skip("ENGINE", f"midday signal without RVOL/catalyst filter: {sg['reason']}", sg["strategy"]); continue
            elif w not in c.get("windows", []): log(f"signal {sg['strategy']}-{sg['dir']} ignored: window {w} not enabled for it"); continue
            key = f"{sg['strategy']}-{sg['dir']}-{sg['time']:%Y%m%d%H%M}" + ("" if sym == "SPY" else f"-{sym}")   # SPY keys unchanged
            if key in done_get(): continue
            done_set(key)
            if c["status"] == "shadow":
                _phase("shadow record"); shadow_signal(sym, dte, u, w, sg, key, prof, L, s); continue
            _phase("expiry lookup")
            try: exp = expiry_for(sym, dte)
            except Exception as e:
                done_del(key)  # data failure, not a decision: the signal may be retried while it is still fresh (<= 120 s)
                skip_throttled(f"expiry-{sym}", f"{u} expiry lookup failed ({type(e).__name__}: {e}); signal {key} will retry while fresh", sg["strategy"]); continue
            if not exp: executor.log_skip("ENGINE", f"no {u} expiry today", sg["strategy"]); continue
            cap = limits.remaining_daily_budget(s, prof)["remaining_usd"]   # daily loss budget (5% of day-start equity, net of realized losses, minus open risk)
            if cap <= 0: executor.log_skip("ENGINE", f"remaining daily loss budget ${cap:.2f}: no new entries this session; signal: {sg['reason']}", sg["strategy"], {"window": w}); continue
            _phase("option chain")
            pick, why = pick_contract(sym, exp, sg["dir"], sg["spot"], cap, s["cash"], prof, L["fills"]["commission_per_contract_usd"])
            if not pick and why.startswith("no ") and why.endswith(f"chain for {sym}"):
                done_del(key); skip_throttled(f"chain-{sym}", f"{why}; signal {key} will retry while fresh", sg["strategy"], {"window": w}); continue
            if not pick: executor.log_skip("ENGINE", f"{why}; signal: {sg['reason']}", sg["strategy"], {"window": w}); continue
            t = {"ticket_id": key, "asset_type": "option", "side": "BUY", "underlying": sym, "symbol": pick["contract"],
                 "option": {"expiry": exp, "strike": pick["strike"], "right": sg["dir"]}, "qty": pick["qty"], "stop": pick["stop"],
                 "target": pick["target"], "time_stop_min": prof["time_stop_minutes"], "strategy": sg["strategy"], "window": w,
                 "filter": filt, "reason": sg["reason"], "levels": sg["levels"], "universe": u, "test": False}
            _phase("enter")
            p = executor.enter(t)
            log(f"signal {key} -> {'FILLED ' + p['id'] if p else 'not filled (see SKIPPED_TRADES)'}")
            if p: return

# ---------------------------------------------------------------- loop state, heartbeat, watchdog
ST = {"loop": 0, "phase": "start", "deadline": time.time() + PHASE_DEFAULT_S, "progress": time.time(), "last_start": None,
      "last_start_ts": None, "last_loop_s": None, "last_ok": None, "gap_s": None, "started": iso()}
def _phase(name, allow_s=PHASE_DEFAULT_S):
    ST["phase"] = name; ST["deadline"] = time.time() + allow_s; ST["progress"] = time.time()

_HB_LOCK = threading.Lock()
def heartbeat(t=None, by="loop"):
    t = t or now_az()
    with _HB_LOCK: jdump(HB, {"by": by, "pid": os.getpid(), "time": iso(t), "in_session": in_session(t), "version": VERSION, "started": ST["started"],
               "loop": ST["loop"], "phase": ST["phase"], "last_loop_started": ST["last_start"], "last_loop_seconds": ST["last_loop_s"],
               "last_loop_ok": ST["last_ok"], "gap_before_last_loop_s": ST["gap_s"], "hung_data_threads": data.hung_threads()})

def reexec(why):
    log(f"RE-EXEC: {why}")
    try: audit(f"Paper runner re-exec'd itself (pid {os.getpid()} kept): {why}", "ENGINE")
    except Exception: pass
    try: sys.stdout.flush(); sys.stderr.flush()
    except Exception: pass
    os.execv(sys.executable, [sys.executable, os.path.abspath(__file__)])

def watchdog():
    """Re-execs the runner if a loop phase overruns its deadline. A long gap between this thread's own 15 s ticks means the
    whole box was frozen (hibernation), not a stall, so the deadline is pushed out instead of firing."""
    last = time.time()
    while True:
        time.sleep(15); now = time.time()
        if now - last > 45: ST["deadline"] = max(ST["deadline"], now + PHASE_DEFAULT_S); log(f"watchdog: process was frozen ~{now - last:.0f}s (box hibernation); not a stall")
        elif now > ST["deadline"]:
            reexec(f"loop phase '{ST['phase']}' overran its deadline by {now - ST['deadline']:.0f}s (loop {ST['loop']})")
        else:
            try: heartbeat(by="watchdog")  # the loop is inside its phase deadline (e.g. a 10-min insider scan): still healthy
            except Exception: pass
        last = now

def loop_once(t):
    d = t.date(); b = session_bounds_az(d); key = d.isoformat()
    if not b: return
    if HOST != "actions" and b[0] - timedelta(minutes=90) <= t < b[0] and f"insider-{key}" not in done_get():  # box-only (SEC scan for SCOUT)
        _phase("insider scan", 660)
        r = subprocess.run([sys.executable, P("tools", "insider_scan.py")], timeout=600, capture_output=True, text=True)
        for line in (r.stdout + r.stderr).strip().splitlines()[-5:]: log(f"insider_scan: {line[:200]}")
        done_set(f"insider-{key}")
    if b[0] <= t < b[1]:
        _phase("manage"); s = executor.manage()
        _phase("tickets"); executor.process_tickets()
        _phase("entries"); s = ledger.load(); try_entries(s)
        try:   # SHADOW premium selling (Dec 15, 2026): logs only, never orders; any error is logged and ignored
            _phase("premium shadow", 240)
            import premium_shadow; premium_shadow.scan(log)
        except Exception as e:
            log(f"premium shadow error (ignored): {type(e).__name__}: {e}")
        if t >= b[1] - timedelta(minutes=15) or (d in EARLY_CLOSE and t >= b[0] + timedelta(hours=1)):
            log("post-entry monitor: loop ok (entries closed, waiting for session end)")
    if t >= b[1] + timedelta(minutes=5) and f"daily-{key}" not in done_get():
        _phase("daily reports", 900)
        executor.manage(allow_closed=True)
        import reports; reports.scorecard(); reports.performance_report(); reports.status()
        try:
            import strategy_stats; strategy_stats.main()
        except Exception as e:
            log(f"strategy_stats error (ignored): {type(e).__name__}: {e}")
        done_set(f"daily-{key}"); audit("Daily scorecard, PERFORMANCE/report.md and status.json updated.", "ENGINE")
    nxt = d + timedelta(days=1)
    while not is_trading_day(nxt): nxt += timedelta(days=1)
    if HOST != "actions" and t >= b[1] + timedelta(minutes=15) and nxt.isocalendar()[1] != d.isocalendar()[1] and f"weekly-{key}" not in done_get():
        _phase("weekly rescore", 1900)
        r = subprocess.run([sys.executable, P("engine", "rescore.py")], cwd=P("engine"), timeout=1800, capture_output=True, text=True)
        for line in (r.stdout + r.stderr).strip().splitlines()[-5:]: log(f"rescore: {line[:200]}")
        done_set(f"weekly-{key}")

def loop(max_loops=None, sleep=None):
    sleep = sleep or _nap
    assert_paper()
    made = ensure_desk_dirs()
    if owner_blocks():
        log("SESSION_OWNER=actions: the GitHub Actions runner owns the session; box runner not starting (rollback: engine/cloud/owner.sh box)"); return
    log(f"runner start (pid {os.getpid()}, version {VERSION}, host {HOST}){'; recreated folders: ' + ', '.join(made) if made else ''}")
    try:
        import sources; log(f"option chain source: {sources.option_source_label()}")
    except Exception as e:
        log(f"option chain source: unknown ({type(e).__name__})")
    audit("Paper runner started (pid %d, %s)." % (os.getpid(), VERSION), "ENGINE")
    if max_loops is None: threading.Thread(target=watchdog, daemon=True, name="watchdog").start()
    while max_loops is None or ST["loop"] < max_loops:
        if os.path.exists(STOP): log("STOP file found; exiting"); audit("Paper runner stopped by STOP file.", "ENGINE"); return
        if EXTRA_STOP and os.path.exists(EXTRA_STOP): log(f"cloud stop file found ({HOST} job handoff/end); exiting"); return
        if owner_blocks(): log("SESSION_OWNER=actions: box runner exiting; the GitHub Actions runner owns the session"); audit("Box paper runner exited: SESSION_OWNER=actions.", "ENGINE"); return
        t = now_az(); t0 = time.time()
        if ST["last_start_ts"]:
            ST["gap_s"] = round(t0 - ST["last_start_ts"], 1)
            if ST["gap_s"] > GAP_LOG_S: log(f"loop gap {ST['gap_s']:.0f}s since the previous loop (box hibernation/freeze or a stall)")
        ST["loop"] += 1; ST["last_start"] = iso(t); ST["last_start_ts"] = t0
        if data.hung_threads() >= MAX_HUNG_THREADS and max_loops is None: reexec(f"{data.hung_threads()} timed-out data threads still stuck")
        _phase("loop start"); heartbeat(t)
        try:
            loop_once(t); ST["last_ok"] = True
        except Exception:
            ST["last_ok"] = False; log("ERROR " + traceback.format_exc().replace("\n", " | "))
        ST["last_loop_s"] = round(time.time() - t0, 1); _phase("sleep", 180); heartbeat()
        if ST["last_loop_s"] > 50: log(f"slow loop: {ST['last_loop_s']}s")
        if max_loops is not None and ST["loop"] >= max_loops: return
        sleep(max(1, 60 - now_az().second) if in_session() else 60)

class TSStream:
    """Prefixes every line written to stdout/stderr (yfinance/pandas warnings, prints) with an AZ timestamp."""
    def __init__(self, raw): self.raw, self.buf = raw, ""
    def write(self, s):
        self.buf += s
        while "\n" in self.buf:
            line, self.buf = self.buf.split("\n", 1)
            self.raw.write(f"{now_az():%Y-%m-%d %H:%M:%S} AZ {line}\n")
        self.raw.flush(); return len(s)
    def flush(self): self.raw.flush()
    def isatty(self): return False

def main():
    fh = open(LOCK, "w")
    try: fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError: print(f"{now_az():%Y-%m-%d %H:%M:%S} AZ another runner holds engine/logs/runner.lock; exiting"); return
    sys.stdout = TSStream(sys.__stdout__); sys.stderr = TSStream(sys.__stderr__)
    logging.basicConfig(stream=sys.stderr, level=logging.WARNING, format="%(name)s %(levelname)s %(message)s")
    loop()

if __name__ == "__main__": main()
