#!/usr/bin/env python3
"""Box <-> GitHub sync for the cloud PAPER runner (Dec 15, 2026). Safe to run any time, any number of times, also when the box
wakes up hours late: it always resets its clone to the latest remote state first. Standard library + git only.

  python3 engine/cloud/box_sync.py [--quiet] [--desk DIR] [--clone DIR] [--branch main] [--seed]

PULL (cloud -> box, only while engine/SESSION_OWNER says "actions"): ledger, heartbeat, status/report, skipped trades, loss reviews,
  scorecards, shadow signals, runner logs, done.json, processed tickets, cloud leases, new cloud audit lines.
CONTROL (both ways): KILL, KILL_REASON.md, PAUSE, engine/STOP. Three-way merge against the last synced state: a change on one side is
  copied to the other (including Renn deleting KILL on the box); if both sides changed, the file that EXISTS wins (fail safe).
PUSH (box -> cloud): DESK_RULES/limits.json + catalyst_calendar.json, STRATEGY_LAB/active.json, results.json, changelog.md, engine
  code, new RISK-approved tickets in APPROVED/*.json (each pushed once), control/OWNER (= engine/SESSION_OWNER, default "box").
--seed pushes the box's ledger/state files to the cloud (used by owner.sh when switching the session owner to actions).
Needs $GITHUB_TOKEN to push (pulls work without it: the repo is public). Never reads or copies ~/trading-desk/.env."""
import os, sys, json, glob, shutil, hashlib, subprocess, argparse, time, fnmatch
from datetime import datetime, timezone

REPO = "bkeiffer/grok-paper-desk"
ap = argparse.ArgumentParser()
ap.add_argument("--desk", default="/workspace/GROK_TRADING_DESK"); ap.add_argument("--clone", default="/workspace/grok-paper-desk")
ap.add_argument("--branch", default="main"); ap.add_argument("--quiet", action="store_true"); ap.add_argument("--seed", action="store_true")
ap.add_argument("--force-pull", action="store_true", help="pull cloud-owned files even if the owner is box (rollback)")
ap.add_argument("--owner", help="override the owner value pushed as control/OWNER (owner.sh uses this)")
A = ap.parse_args()
DESK, CLONE, BR = A.desk, A.clone, A.branch
STATE_F = os.path.join(DESK, "STATE", f"cloud_sync_state{'' if BR == 'main' else '-' + BR}.json")

PULL = ["PAPER_LEDGER/state.json", "PAPER_LEDGER/positions.json", "PAPER_LEDGER/fills.jsonl", "PAPER_LEDGER/closed_trades.jsonl", "PAPER_LEDGER/spread_fills.jsonl", "PAPER_LEDGER/spread_trades.jsonl",
        "PAPER_LEDGER/equity_log.csv", "PERFORMANCE/runner_heartbeat.json", "PERFORMANCE/status.json", "PERFORMANCE/report.md",
        "PERFORMANCE/GOAL_REACHED.md", "SKIPPED_TRADES/*", "LOSS_REVIEWS/*", "DAILY_REPORTS/*-scorecard.md",
        "STRATEGY_LAB/shadow_signals.jsonl", "STRATEGY_LAB/premium_shadow.jsonl", "PERFORMANCE/strategy_stats.md", "PERFORMANCE/strategy_stats.json", "engine/logs/runner-*.log", "engine/logs/ci-*.log", "engine/logs/done.json",
        "APPROVED/processed/*", "APPROVED/.waiting.json", "STATE/actions/*"]
SEED = PULL[:7] + ["PERFORMANCE/runner_heartbeat.json", "PERFORMANCE/status.json", "PERFORMANCE/report.md", "STRATEGY_LAB/shadow_signals.jsonl",
                   "LOSS_REVIEWS/*", "SKIPPED_TRADES/*", "engine/logs/done.json"]
CONTROL = ["KILL", "KILL_REASON.md", "PAUSE", "engine/STOP"]
ENGINE_CODE = ["engine/" + f for f in ("common.py", "data.py", "executor.py", "key_levels.py", "ledger.py", "limits.py", "reports.py",
               "runner.py", "sources.py", "strategies.py", "backtest.py", "rescore.py", "README.md", "requirements.txt")] + \
              ["engine/cloud/ci_session.py", "engine/cloud/box_sync.py", "engine/cloud/owner.sh",
              "engine/premium_shadow.py", "engine/spreads.py", "engine/pretrade_checklist.py", "engine/strategy_stats.py",
              "DESK_RULES/options_income_rules.md"] + \
              ["engine/desk_checks/" + f for f in ("analyst_rescore.py", "config.json", "daily.sh", "lib.py",
               "risk_guard.py", "selftest.py", "session_gap_report.py", "skeptic_audit.py", "weekly.sh")]
PUSH = ["DESK_RULES/limits.json", "DESK_RULES/catalyst_calendar.json", "STRATEGY_LAB/active.json", "STRATEGY_LAB/results.json",
        "STRATEGY_LAB/changelog.md"] + ENGINE_CODE

def out(m):
    if not A.quiet: print(m)
def git(*a, check=True, auth=False):
    pre = []
    if auth and os.environ.get("GITHUB_TOKEN"):
        pre = ["-c", "credential.helper=", "-c", "credential.helper=!f(){ echo username=x-access-token; echo \"password=$GITHUB_TOKEN\"; }; f"]
    r = subprocess.run(["git", *pre, *a], cwd=CLONE, capture_output=True, text=True, timeout=120)
    if check and r.returncode: raise RuntimeError(f"git {a[0]}: {r.stderr.strip()[:300]}")
    return r
def sha(p):
    try:
        with open(p, "rb") as f: return hashlib.sha1(f.read()).hexdigest()
    except OSError: return None
def copy(src, dst):
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    tmp = dst + ".cloudsync.tmp"; shutil.copyfile(src, tmp); os.replace(tmp, dst)
def rm(p):
    try: os.remove(p)
    except FileNotFoundError: pass
def expand(root, pats):
    s = set()
    for pat in pats:
        for f in glob.glob(os.path.join(root, pat)):
            if os.path.isfile(f) and not f.endswith(".cloudsync.tmp") and os.path.basename(f) != ".keep": s.add(os.path.relpath(f, root))
    return s
def owner():
    try: return open(os.path.join(DESK, "engine", "SESSION_OWNER")).read().strip().lower() or "box"
    except OSError: return "box"

def main():
    st = json.load(open(STATE_F)) if os.path.exists(STATE_F) else {"control": {}, "pushed_tickets": [], "audit_lines": 0}
    prev_ctl, prev_t = dict(st["control"]), list(st["pushed_tickets"])
    def save(ok):   # on a failed push keep the OLD control/ticket state, so nothing is mistaken for a cloud-side change next time
        if not ok: st["control"], st["pushed_tickets"] = prev_ctl, prev_t
        os.makedirs(os.path.dirname(STATE_F), exist_ok=True); json.dump(st, open(STATE_F, "w"), indent=1)
    if not os.path.isdir(os.path.join(CLONE, ".git")):
        subprocess.run(["git", "clone", "-q", "-b", BR, f"https://github.com/{REPO}.git", CLONE], check=True, timeout=180)
    git("fetch", "-q", "origin", BR); git("checkout", "-q", "-B", BR, f"origin/{BR}"); git("reset", "-q", "--hard", f"origin/{BR}")
    own = A.owner or owner(); pulled, pushed, ctl = [], [], []
    # 1. PULL (cloud owns these files while it owns the session)
    if (own == "actions" or A.force_pull) and not A.seed:
        for rel in sorted(expand(CLONE, PULL)):
            s, d = os.path.join(CLONE, rel), os.path.join(DESK, rel)
            if sha(s) != sha(d): copy(s, d); pulled.append(rel)
        for n in expand(CLONE, ["APPROVED/processed/*"]):   # processed in the cloud -> remove the box's pending copy
            b = os.path.join(DESK, "APPROVED", os.path.basename(n))
            if os.path.exists(b): rm(b); pulled.append("removed APPROVED/" + os.path.basename(n))
        ca = os.path.join(CLONE, "AUDIT_LOG", "audit.md")
        if os.path.exists(ca):
            lines = open(ca).read().splitlines(); new = lines[st.get("audit_lines", 0):]
            if new:
                with open(os.path.join(DESK, "AUDIT_LOG", "audit.md"), "a") as f: f.write("\n".join(new) + "\n")
                pulled.append(f"audit +{len(new)} lines")
            st["audit_lines"] = len(lines)
    if A.seed:
        for rel in sorted(expand(DESK, SEED)):
            if sha(os.path.join(DESK, rel)) != sha(os.path.join(CLONE, rel)): copy(os.path.join(DESK, rel), os.path.join(CLONE, rel)); pushed.append("seed " + rel)
    # 2. CONTROL three-way merge
    for n in CONTROL:
        b, r, last = sha(os.path.join(DESK, n)), sha(os.path.join(CLONE, n)), st["control"].get(n)
        if b != r:
            if b != last and r == last: to_cloud = True
            elif r != last and b == last: to_cloud = False
            else: to_cloud = b is not None   # both changed: existence wins
            if to_cloud:
                if b: copy(os.path.join(DESK, n), os.path.join(CLONE, n))
                else: rm(os.path.join(CLONE, n))
                ctl.append(f"{n} {'set' if b else 'cleared'} -> cloud")
            else:
                if r: copy(os.path.join(CLONE, n), os.path.join(DESK, n))
                else: rm(os.path.join(DESK, n))
                ctl.append(f"{n} {'set' if r else 'cleared'} by cloud -> box")
        st["control"][n] = sha(os.path.join(DESK, n))
    # 3. PUSH box-owned files
    for rel in PUSH:
        s, d = os.path.join(DESK, rel), os.path.join(CLONE, rel)
        if os.path.exists(s) and sha(s) != sha(d): copy(s, d); pushed.append(rel)
    processed = {os.path.basename(f) for f in expand(CLONE, ["APPROVED/processed/*"])}
    box_t = {os.path.basename(f) for f in expand(DESK, ["APPROVED/*.json"])}
    for n in sorted(box_t - processed - set(st["pushed_tickets"])):
        copy(os.path.join(DESK, "APPROVED", n), os.path.join(CLONE, "APPROVED", n)); st["pushed_tickets"].append(n); pushed.append("ticket " + n)
    for n in [t for t in st["pushed_tickets"] if t not in box_t and t not in processed]:   # box expired/withdrew a pushed ticket
        if os.path.exists(os.path.join(CLONE, "APPROVED", n)): rm(os.path.join(CLONE, "APPROVED", n)); pushed.append("withdrew ticket " + n)
    st["pushed_tickets"] = st["pushed_tickets"][-200:]
    os.makedirs(os.path.join(CLONE, "control"), exist_ok=True)
    of = os.path.join(CLONE, "control", "OWNER")
    if (open(of).read().strip() if os.path.exists(of) else "") != own:
        open(of, "w").write(own + "\n"); pushed.append(f"control/OWNER={own}")
    # 4. commit + push
    if pushed or any("-> cloud" in c for c in ctl):
        git("add", "-A"); git("-c", "user.name=grok-desk-box", "-c", "user.email=bkeiffer@users.noreply.github.com", "commit", "-q", "-m",
            f"box sync {datetime.now().astimezone():%Y-%m-%d %H:%M %Z}: " + "; ".join((ctl + pushed)[:8]))
        if not os.environ.get("GITHUB_TOKEN"): save(False); print("cloud sync WARNING: no GITHUB_TOKEN; box changes were NOT pushed"); return 2
        for i in range(4):
            if git("push", "-q", "origin", f"HEAD:{BR}", check=False, auth=True).returncode == 0: break
            git("fetch", "-q", "origin", BR); git("rebase", "-q", "-X", "theirs", f"origin/{BR}", check=False); time.sleep(2 + 2 * i)
        else: save(False); print("cloud sync ERROR: push failed 4x (control files/tickets did not reach the cloud)"); return 3
    save(True)
    hb = {}
    try: hb = json.load(open(os.path.join(CLONE, "PERFORMANCE", "runner_heartbeat.json")))
    except Exception: pass
    age = "?"
    try: age = f"{(datetime.now(timezone.utc) - datetime.fromisoformat(hb['time'])).total_seconds():.0f}s"
    except Exception: pass
    print(f"cloud sync: owner={own}; pulled {len(pulled)}; pushed {len(pushed)}; control: {', '.join(ctl) or 'no change'}; "
          f"cloud heartbeat {age} old (host {'actions' if 'host' not in hb else hb.get('host')}, pid {hb.get('pid')})")
    return 0

if __name__ == "__main__":
    try: sys.exit(main())
    except Exception as e: print(f"cloud sync ERROR: {type(e).__name__}: {str(e)[:300]}"); sys.exit(1)
