#!/usr/bin/env python3
"""GitHub Actions session driver for the PAPER runner (Dec 15, 2026). PAPER ONLY: local_ledger broker, Yahoo data, no secrets
except the workflow's built-in GITHUB_TOKEN (used by git push and to dispatch the PM job).

Roles (one GitHub job each; a hosted job is capped at 6 h):
  am   : starts ~06:43 AZ, runs the paper runner, hands off to the PM job at 10:50 AZ (or keeps running until a PM job is ready,
         at most 5 h 45 min after it started). Dispatches the PM job from 10:15 AZ until one reports ready.
  pm   : starts ~10:07 AZ (dispatch or backup cron), installs, marks itself READY, waits for the AM job's final state push,
         then runs the runner until the daily reports are done (~14:05 AZ) or 14:40 AZ. If the AM job is dead (lease stale > 12
         min, or missing after 07:15 AZ) the PM job takes over at once.
  test : short run (default 6 min) for a test branch: runner + data probe + control-file (KILL) round trip; never trades
         (it only runs outside market hours or on a test branch).
Only ONE runner trades at a time: the AM runner is stopped (stop file, ~1 s) and its state pushed BEFORE the PM runner starts.
State sync: every 5 min (and at handoff/end) the job commits the actions-owned files and pushes; every 20 s (3 s while the PM job
waits) it fetches, and if the box pushed anything (KILL / PAUSE / engine/STOP / control/OWNER / tickets / limits) it pulls it in.
control/OWNER == "box" (rollback) stops the runner and ends the job. live_trading_enabled != false stops the job with an error."""
import os, sys, json, time, subprocess, argparse, glob
from datetime import datetime, timedelta, time as dtime
from zoneinfo import ZoneInfo

ROOT = os.environ.get("GROK_DESK_ROOT") or os.getcwd()
os.environ["GROK_DESK_ROOT"] = ROOT; os.environ["GROK_RUNNER_HOST"] = "actions"
sys.path.insert(0, os.path.join(ROOT, "engine"))
from common import is_trading_day, session_bounds_az, load_limits   # noqa: E402

AZ = ZoneInfo("America/Phoenix")
RUN_ID = os.environ.get("GITHUB_RUN_ID", "local") + "-" + os.environ.get("GITHUB_RUN_ATTEMPT", "1")
STOP_FILE = "/tmp/ci_runner_stop"
HB = os.path.join(ROOT, "PERFORMANCE", "runner_heartbeat.json")
# Files this job owns and pushes. Box-owned files (rules, active.json, tickets, control) are only ever pulled here.
OWNED = ["PAPER_LEDGER", "PERFORMANCE", "SKIPPED_TRADES", "LOSS_REVIEWS", "DAILY_REPORTS", "STRATEGY_LAB/shadow_signals.jsonl",
         "engine/logs", "APPROVED", "AUDIT_LOG", "STATE/actions", "KILL", "KILL_REASON.md", "PAUSE",
         "STRATEGY_LAB/premium_shadow.jsonl", "PERFORMANCE/strategy_stats.md", "PERFORMANCE/strategy_stats.json"]
T0 = time.time()
SKIPPED_IGNORED = set()

def now(): return datetime.now(AZ)
def say(msg):
    line = f"{now():%Y-%m-%d %H:%M:%S} AZ [{ARGS.role}] {msg}"
    print(line, flush=True)
    with open(os.path.join(ROOT, "engine", "logs", f"ci-{now():%Y-%m-%d}-{ARGS.role}.log"), "a") as f: f.write(line + "\n")   # one file per role: no merge conflicts
def git(*a, check=True, timeout=120):
    try: r = subprocess.run(["git", *a], cwd=ROOT, capture_output=True, text=True, timeout=timeout)   # a hung fetch/push must not freeze the loop
    except subprocess.TimeoutExpired: r = subprocess.CompletedProcess(["git", *a], 124, "", f"timed out after {timeout}s")
    if check and r.returncode: raise RuntimeError(f"git {' '.join(a)}: {r.stderr.strip()[:300]}")
    return r
def rd(path, default=None):
    try:
        with open(os.path.join(ROOT, path)) as f: return f.read()
    except OSError: return default
def jrd(path):
    try: return json.loads(rd(path) or "null")
    except ValueError: return None

def guard_paper():
    L, _ = load_limits()
    if L.get("mode") != "paper" or L.get("live_trading_enabled") is not False:
        stop_runner("limits.json is not paper / live_trading_enabled is not false")
        say("FATAL: limits.json is not paper mode or live_trading_enabled is not false. Job stops."); push("guard: refused (not paper)")
        sys.exit(1)

def commit(msg):
    # Dec 16, 2026 fix: "git add" exits 1 for an explicitly named path that .gitignore ignores (e.g. STRATEGY_LAB/premium_shadow.jsonl
    # before it was whitelisted). That made every sync raise, so no state was pushed and no box controls were pulled. Ignored, untracked
    # paths are now skipped (and reported once); a remaining add error falls back to adding each path on its own.
    paths = [p for p in OWNED if os.path.exists(os.path.join(ROOT, p)) or git("ls-files", p, check=False).stdout]
    keep = []
    for p in paths:
        if git("check-ignore", "-q", p, check=False).returncode == 0 and not git("ls-files", p, check=False).stdout:
            if p not in SKIPPED_IGNORED: SKIPPED_IGNORED.add(p); say(f"commit: skipping {p} (ignored by .gitignore, not tracked)")
            continue
        keep.append(p)
    if keep and git("add", "-A", "--", *keep, check=False).returncode:
        for p in keep:
            r = git("add", "-A", "--", p, check=False)
            if r.returncode: say(f"commit: git add {p} failed: {r.stderr.strip()[:160]}")
    if git("diff", "--cached", "--quiet", check=False).returncode == 0: return False
    git("commit", "-q", "-m", msg); return True

def sync(msg, push_now=False):
    """Commit local state, pull the box's changes (rebase), push. Returns True when the remote had new commits."""
    try: commit(msg)
    except Exception as e: say(f"commit failed (still pulling box controls): {e}"); print(f"::warning::commit failed: {str(e)[:200]}", flush=True)
    git("fetch", "-q", "origin", BRANCH)
    behind = int(git("rev-list", "--count", f"HEAD..origin/{BRANCH}").stdout.strip() or 0)
    ahead = int(git("rev-list", "--count", f"origin/{BRANCH}..HEAD").stdout.strip() or 0)
    if behind:
        r = git("rebase", "-q", "--autostash", "-X", "theirs", f"origin/{BRANCH}", check=False)
        if r.returncode: git("rebase", "--abort", check=False); say(f"rebase failed: {r.stderr.strip()[:200]}"); return False
    if (ahead or behind) and (push_now or ahead):
        for i in range(4):
            if git("push", "-q", "origin", f"HEAD:{BRANCH}", check=False).returncode == 0: break
            git("fetch", "-q", "origin", BRANCH); git("rebase", "-q", "--autostash", "-X", "theirs", f"origin/{BRANCH}", check=False)
            time.sleep(2 + i * 3)
        else: say("push failed 4x; will retry next cycle")
    return behind > 0

def push(msg): sync(msg, push_now=True)

def remote_has_news():
    git("fetch", "-q", "origin", BRANCH)
    return int(git("rev-list", "--count", f"HEAD..origin/{BRANCH}").stdout.strip() or 0) > 0

def lease_path(role, day=None): return f"STATE/actions/{role}-{day or TODAY}.json"
def lease_set(role, status, **kw):
    os.makedirs(os.path.join(ROOT, "STATE", "actions"), exist_ok=True)
    d = jrd(lease_path(role)) or {}
    d.update({"role": role, "run_id": RUN_ID, "status": status, "updated": now().isoformat(timespec="seconds"), **kw})
    with open(os.path.join(ROOT, lease_path(role)), "w") as f: json.dump(d, f, indent=1)
def lease_age(d):
    try: return (now() - datetime.fromisoformat(d["updated"])).total_seconds()
    except Exception: return 1e9

def claim(role):
    """Single owner per role per day. Another live run of the same role (fresh lease) or a finished one -> exit 0."""
    git("fetch", "-q", "origin", BRANCH); git("rebase", "-q", "--autostash", f"origin/{BRANCH}", check=False)
    d = jrd(lease_path(role))
    if d and d.get("run_id") != RUN_ID:
        if str(d.get("status", "")).startswith("done"): say(f"{role} already finished today (run {d.get('run_id')}); exiting"); sys.exit(0)
        if lease_age(d) < 12 * 60: say(f"another {role} run {d.get('run_id')} owns today (lease {lease_age(d):.0f}s old); exiting"); sys.exit(0)
    lease_set(role, "ready" if role == "pm" else "starting", job_started=datetime.fromtimestamp(T0, AZ).isoformat(timespec="seconds"))
    commit(f"{role}: claim {RUN_ID}")
    if git("push", "-q", "origin", f"HEAD:{BRANCH}", check=False).returncode:   # lost a race: re-read and decide again
        git("fetch", "-q", "origin", BRANCH); git("reset", "-q", "--hard", f"origin/{BRANCH}")
        d = jrd(lease_path(role))
        if d and d.get("run_id") != RUN_ID and lease_age(d) < 12 * 60: say(f"lost the {role} claim race to {d.get('run_id')}; exiting"); sys.exit(0)
        lease_set(role, "ready" if role == "pm" else "starting"); push(f"{role}: claim {RUN_ID} (retry)")
    say(f"claimed {role} for {TODAY} (run {RUN_ID})")

RUNNER = None
GAP_DONE = []
def start_runner():
    global RUNNER
    if os.path.exists(STOP_FILE): os.remove(STOP_FILE)
    env = dict(os.environ, GROK_RUNNER_STOP_FILE=STOP_FILE, PYTHONUNBUFFERED="1")
    RUNNER = subprocess.Popen([sys.executable, os.path.join(ROOT, "engine", "runner.py")], cwd=os.path.join(ROOT, "engine"), env=env,
                              stdout=open("/tmp/runner.out", "a"), stderr=subprocess.STDOUT)
    say(f"paper runner started (pid {RUNNER.pid})")
def runner_alive(): return RUNNER is not None and RUNNER.poll() is None
def stop_runner(why, wait_for_loop=False):
    if not runner_alive(): return
    if wait_for_loop:   # stop right after the NEXT loop finishes, so the PM runner's first loop follows within ~10-20 s
        first = (jrd("PERFORMANCE/runner_heartbeat.json") or {}).get("last_loop_started")
        for _ in range(150):
            hb = jrd("PERFORMANCE/runner_heartbeat.json") or {}
            if hb.get("last_loop_started") != first and hb.get("phase") == "sleep": break
            time.sleep(0.5)
    open(STOP_FILE, "w").write(why)
    for _ in range(90):
        if not runner_alive(): break
        time.sleep(1)
    if runner_alive(): RUNNER.terminate(); time.sleep(5)
    if runner_alive(): RUNNER.kill()
    say(f"paper runner stopped: {why}")

def control_check():
    """Box-pushed controls. Returns a reason to end the job, or None. KILL / PAUSE need nothing here: the runner reads them."""
    if (rd("control/OWNER", "actions") or "actions").strip().lower() == "box": return "control/OWNER=box (rollback to box-only mode)"
    if os.path.exists(os.path.join(ROOT, "engine", "STOP")): return "engine/STOP exists (runner stopped on purpose)"
    return None

def pm_run_inflight():
    """Return an existing queued/in_progress workflow_dispatch PM run created after this AM job started, or None."""
    try:
        r = subprocess.run(
            ["gh", "run", "list", "--workflow", "paper-session.yml", "--branch", BRANCH, "--limit", "10",
             "--json", "databaseId,status,event,createdAt"],
            cwd=ROOT, capture_output=True, text=True, timeout=30,
        )
        if r.returncode != 0 or not r.stdout.strip(): return None
        t0_utc = datetime.fromtimestamp(T0, tz=ZoneInfo("UTC"))
        for run in json.loads(r.stdout):
            if run.get("event") != "workflow_dispatch" or run.get("status") not in ("queued", "in_progress"): continue
            ca = datetime.fromisoformat(run["createdAt"].replace("Z", "+00:00"))
            if ca >= t0_utc - timedelta(minutes=2): return run
    except Exception:
        pass
    return None

def dispatch_pm():
    inflight = pm_run_inflight()
    if inflight:
        age_m = (datetime.now(ZoneInfo("UTC")) - datetime.fromisoformat(inflight["createdAt"].replace("Z", "+00:00"))).total_seconds() / 60
        say(f"PM run {inflight['databaseId']} already {inflight['status']} ({age_m:.0f}m); skipping duplicate dispatch")
        return
    cmd = ["gh", "workflow", "run", "paper-session.yml", "--ref", BRANCH, "-f", "role=pm"] + (["-f", f"extra_args={ARGS.pm_args}"] if ARGS.pm_args else [])
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    say("dispatched PM job" if r.returncode == 0 else f"PM dispatch failed: {r.stderr.strip()[:200]}")

def at(hhmm): h, m = map(int, hhmm.split(":")); return datetime.combine(now().date(), dtime(h, m), AZ)

def run_session(role, end_fn):
    """Run the runner with control polling and state pushes until end_fn() returns a reason."""
    lease_set(role, "running", runner_started=now().isoformat(timespec="seconds")); start_runner(); push(f"{role}: runner started")
    last_push = time.time(); last_dispatch = 0; restarts = 0
    while True:
        guard_paper()
        news = False
        try: news = remote_has_news()
        except Exception as e: say(f"fetch failed: {e}")
        if news or time.time() - last_push >= 300:
            lease_set(role, "running")
            try: sync(f"{role}: state {now():%H:%M}", push_now=True); last_push = time.time()
            except Exception as e: say(f"sync failed: {e}"); print(f"::warning::sync failed: {str(e)[:200]}", flush=True)
            if news: say("pulled box changes; controls now present: " + (", ".join(n for n in ("KILL", "PAUSE", "engine/STOP") if os.path.exists(os.path.join(ROOT, n))) or "none") + f"; owner={(rd('control/OWNER', 'actions') or '').strip()}")
        why = control_check()
        if why: stop_runner(why); lease_set(role, "done-control", reason=why); push(f"{role}: stopped ({why})"); return why
        if not runner_alive():
            if restarts >= 5: lease_set(role, "done-error"); push(f"{role}: runner keeps dying"); say("runner died 5 times; giving up"); return "runner died"
            restarts += 1; say(f"runner exited unexpectedly (code {RUNNER.returncode}); restart {restarts}"); start_runner()
        if role == "am" and now() >= at(ARGS.dispatch_at) and time.time() - last_dispatch >= 20 * 60:
            pm = jrd(lease_path("pm")) or {}
            if not (pm.get("status") in ("ready", "running") and lease_age(pm) < 12 * 60): dispatch_pm(); last_dispatch = time.time()
            else: last_dispatch = time.time() + 10 ** 6
        why = end_fn()
        if why: return why
        time.sleep(20)

def main():
    guard_paper()
    say(f"start: role {ARGS.role}, branch {BRANCH}, run {RUN_ID}, trading day {is_trading_day(now().date())}")
    try:
        import sources; say(f"option chain source: {sources.option_source_label()}")
    except Exception as e:
        say(f"option chain source: unknown ({type(e).__name__})")
    if ARGS.role != "test" and not is_trading_day(now().date()) and not ARGS.force: say("not a trading day (weekend/NYSE holiday); exiting"); return
    why = control_check()
    if why and ARGS.role != "test": say(f"not running: {why}"); return
    if ARGS.role == "test": return test()
    claim(ARGS.role)
    hard_end = T0 + ARGS.max_minutes * 60
    if ARGS.role == "am":
        def am_end():
            pm = jrd(lease_path("pm")) or {}
            pm_ready = pm.get("status") == "ready" and lease_age(pm) < 12 * 60
            if now() >= at(ARGS.handoff) and pm_ready: return "handoff to PM"
            if time.time() >= hard_end: return "AM job time limit"
            return None
        why = run_session("am", am_end)
        if why in ("handoff to PM", "AM job time limit"):
            pm_now = jrd(lease_path("pm")) or {}
            pm_ok = pm_now.get("status") in ("ready", "running") and lease_age(pm_now) < 12 * 60
            if why == "AM job time limit" and not pm_ok:
                say("WARNING: AM hit job time limit without PM ready; session uncovered until PM starts")
                print("::error::AM hit job time limit without PM ready — session uncovered until PM runner starts", flush=True)
                dispatch_pm()
            stop_runner(why, wait_for_loop=True)
            hb = jrd("PERFORMANCE/runner_heartbeat.json") or {}
            lease_set("am", "done", reason=why, pm_ready_at_exit=pm_ok, uncovered_handoff=(why == "AM job time limit" and not pm_ok),
                      last_loop_started=hb.get("last_loop_started"), stopped=now().isoformat(timespec="seconds"))
            push(f"am: {why}"); say(f"AM done: {why}; final state pushed")
        return
    # PM: READY (claimed) -> wait for the AM handoff (or a dead AM) -> run
    say("PM ready; waiting for the AM handoff")
    last_ready_push = time.time()
    while True:
        guard_paper()
        am = None
        try:
            git("fetch", "-q", "origin", BRANCH)
            r = git("show", f"origin/{BRANCH}:{lease_path('am')}", check=False)   # read the AM lease straight from the remote
            am = json.loads(r.stdout) if r.returncode == 0 and r.stdout.strip() else None
        except Exception as e: say(f"fetch failed: {e}"); time.sleep(3); continue
        if am and str(am.get("status", "")).startswith("done"): say(f"AM finished ({am.get('status')}); taking over"); break
        if am and lease_age(am) > 12 * 60: say(f"AM lease stale ({lease_age(am):.0f}s); AM job presumed dead; taking over"); break
        if not am and now() >= at("07:15"): say("no AM job today; taking over now"); break
        if time.time() - last_ready_push >= 240: lease_set("pm", "ready"); push("pm: ready"); last_ready_push = time.time()
        why = control_check()
        if why: say(f"not running: {why}"); lease_set("pm", "done-control", reason=why); push("pm: not started"); return
        time.sleep(3)
    # take over: bring in the AM job's final state. Local changes here are only the PM lease/log, so a hard reset is safe.
    commit("pm: pre-takeover")
    if git("rebase", "-q", "-X", "theirs", f"origin/{BRANCH}", check=False).returncode:
        git("rebase", "--abort", check=False); git("reset", "-q", "--hard", f"origin/{BRANCH}"); say("rebase failed; reset to the remote state")
    am = jrd(lease_path("am")) or {}
    def pm_end():
        d = jrd("engine/logs/done.json") or {}
        if now() >= at("14:05") and f"daily-{TODAY}" in d: return "daily reports done"
        if now() >= at(ARGS.end): return "PM end time"
        if time.time() >= hard_end: return "PM job time limit"
        return None
    def gap_note():
        try:
            for _ in range(30):
                hb = jrd("PERFORMANCE/runner_heartbeat.json") or {}
                if hb.get("version") and hb.get("started", "") >= am_ready_ts and hb.get("last_loop_started"): break
                time.sleep(1)
            a = datetime.fromisoformat(am.get("last_loop_started")); b = datetime.fromisoformat(hb["last_loop_started"])
            say(f"HANDOFF gap: AM last loop {a:%H:%M:%S} -> PM first loop {b:%H:%M:%S} = {(b - a).total_seconds():.0f}s")
        except Exception as e: say(f"handoff gap not measurable: {e}")
    am_ready_ts = now().isoformat(timespec="seconds")
    why = run_session("pm", lambda: (gap_note() if not GAP_DONE.append(1) and len(GAP_DONE) == 1 else None) or pm_end())
    stop_runner(why); lease_set("pm", "done", reason=why, am_last_loop_started=am.get("last_loop_started")); push(f"pm: {why}")
    say(f"PM done: {why}")

def test():
    """Short no-trade test: runner up, Alpaca/Yahoo data across SPY/QQQ/IWM, heartbeat, state push, control-file round trip."""
    import data
    for sym in ("SPY", "QQQ", "IWM"):
        t = data.bars(sym, "1m", "1d", False); ex = data.expirations(sym)
        ch = data.chain(sym, ex[0]) if ex else None
        srcs = sorted(set(map(str, ch["source"]))) if ch is not None and len(ch) and "source" in ch.columns else []
        ages = ch["age_s"].astype(float) if ch is not None and len(ch) and "age_s" in ch.columns else None
        say(f"TEST data: {sym} 1m bars {len(t)}, last {t.index[-1] if len(t) else None}; expiries {list(ex)[:2]}; chain rows {0 if ch is None else len(ch)}"
            + (f"; chain source: {', '.join(srcs) or 'none'}; chain quote age median {ages.median():.0f}s, min {ages.min():.0f}s" if ages is not None and len(ages) else ""))
    lease_set("test", "running"); start_runner(); push("test: runner started")
    end = time.time() + ARGS.test_minutes * 60; seen = set()
    while time.time() < end:
        guard_paper()
        if remote_has_news(): sync("test: state", push_now=True)
        for n in ("KILL", "PAUSE", "engine/STOP"):
            if os.path.exists(os.path.join(ROOT, n)) and n not in seen: seen.add(n); say(f"TEST control: {n} is present in the cloud workspace (pulled from the repo)")
            if not os.path.exists(os.path.join(ROOT, n)) and n in seen: seen.discard(n); say(f"TEST control: {n} was removed in the cloud workspace")
        if os.path.exists(os.path.join(ROOT, "KILL")):
            import importlib, limits as LM; importlib.reload(LM)
            try:
                tk = {"underlying": "SPY", "side": "BUY", "qty": 1, "entry": 0.5, "stop": 0.4, "target": 1.0, "dte": 0}
                r = LM.check_entry(tk, entry_price=0.5)
                say(f"TEST engine gate with KILL present: {str(r)[:220]}")
            except Exception as e: say(f"TEST engine gate call: {type(e).__name__}: {str(e)[:160]}")
        if rd("control/test_make_kill") and not os.path.exists(os.path.join(ROOT, "KILL")) and "made" not in seen:
            open(os.path.join(ROOT, "KILL"), "w").write("TEST KILL created by the cloud test job (test branch only)\n"); seen.add("made")
            say("TEST: created KILL in the cloud workspace (simulates an engine-side KILL)"); push("test: cloud-side KILL")
        why = control_check()
        if why: say(f"TEST control_check -> {why}")
        hb = jrd("PERFORMANCE/runner_heartbeat.json") or {}
        if int(time.time()) % 60 < 15: lease_set("test", "running", hb_time=hb.get("time"), hb_loop=hb.get("loop")); push("test: state")
        time.sleep(15)
    stop_runner("test finished", wait_for_loop=True); lease_set("test", "done"); push("test: done"); say("TEST done")

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--role", choices=["am", "pm", "test"], required=True)
    ap.add_argument("--handoff", default="10:50"); ap.add_argument("--dispatch-at", default="09:00"); ap.add_argument("--end", default="14:40")
    ap.add_argument("--max-minutes", type=int, default=350); ap.add_argument("--test-minutes", type=float, default=6)
    ap.add_argument("--pm-args", default="", help="tests only: extra args for the dispatched PM job")
    ap.add_argument("--force", action="store_true", help="run on a non-trading day (tests on a test branch only)")
    ARGS = ap.parse_args()
    BRANCH = os.environ.get("GITHUB_REF_NAME") or git("rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    TODAY = now().date().isoformat()
    if ARGS.force and BRANCH == "main": sys.exit("--force is for test branches only")
    git("config", "user.name", "grok-paper-desk[bot]", check=False); git("config", "user.email", "41898282+github-actions[bot]@users.noreply.github.com", check=False)
    main()
