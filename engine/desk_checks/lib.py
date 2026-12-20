"""Shared helpers for the desk_checks scripts. Stdlib only, deterministic, PAPER ONLY.
DESK_ROOT env var (or --desk-root) redirects every path to a copy of the desk (used by the synthetic tests).
Nothing here talks to a broker, and nothing here edits DESK_RULES/limits.json."""
import os, sys, json, shutil, argparse, contextlib, fcntl, hashlib
from datetime import datetime, date, time as dtime, timedelta
from zoneinfo import ZoneInfo

REAL_DESK = "/workspace/GROK_TRADING_DESK"
AZ = ZoneInfo("America/Phoenix"); ET = ZoneInfo("America/New_York")

# NYSE calendar (same as engine/common.py)
HOLIDAYS = {date(2026,1,1), date(2026,1,19), date(2026,2,16), date(2026,4,3), date(2026,5,25), date(2026,6,19),
            date(2026,7,3), date(2026,9,7), date(2026,11,26), date(2026,12,25),
            date(2027,1,1), date(2027,1,18), date(2027,2,15), date(2027,3,26), date(2027,5,31), date(2027,6,18),
            date(2027,7,5), date(2027,9,6), date(2027,11,25), date(2027,12,24)}
EARLY_CLOSE = {date(2026,11,27), date(2026,12,24), date(2027,11,26)}

class Ctx:
    def __init__(self, root=None, now=None, dry_run=False, who="DESK CHECK"):
        self.root = os.path.abspath(root or os.environ.get("DESK_ROOT") or REAL_DESK)
        self.is_real = self.root == REAL_DESK
        self.now = (datetime.fromisoformat(now).astimezone(AZ) if now else
                    (datetime.fromisoformat(os.environ["DESK_NOW"]).astimezone(AZ) if os.environ.get("DESK_NOW") else datetime.now(AZ)))
        self.dry = dry_run; self.who = who
        self.dc = os.path.join(self.root, "engine", "desk_checks")
    def P(self, *a): return os.path.join(self.root, *a)
    @property
    def et_now(self): return self.now.astimezone(ET)
    @property
    def ledger(self): return self.P("PAPER_LEDGER")
    @property
    def archive(self): return self.P("PAPER_LEDGER", "archive")

def common_args(desc):
    ap = argparse.ArgumentParser(description=desc)
    ap.add_argument("--dry-run", action="store_true", help="read-only: report what would happen, write nothing")
    ap.add_argument("--desk-root", default=None, help="desk copy to operate on (tests); default the real desk")
    ap.add_argument("--now", default=None, help="override clock, ISO timestamp (tests)")
    return ap

def config(ctx, section):
    for p in (os.path.join(ctx.dc, "config.json"), os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")):
        if os.path.exists(p): return json.load(open(p))[section]
    raise SystemExit("desk_checks/config.json missing")

def jload(path, default=None):
    try:
        with open(path) as f: return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError): return default

def jlines(path):
    out = []
    if not os.path.exists(path): return out
    for l in open(path):
        l = l.strip()
        if not l: continue
        try: out.append(json.loads(l))
        except json.JSONDecodeError: out.append({"_corrupt_line": l[:120]})
    return out

def jdump(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w") as f: json.dump(obj, f, indent=2, default=str)
    os.replace(tmp, path)

def limits(ctx):
    L = jload(ctx.P("DESK_RULES", "limits.json"))
    if not L: raise SystemExit("limits.json missing/unreadable")
    prof = dict(L["profiles"][L["active_profile"]]); prof["_name"] = L["active_profile"]
    return L, prof

def paper_ok(L): return L.get("mode") == "paper" and L.get("live_trading_enabled") is False

def is_trading_day(d): return d.weekday() < 5 and d not in HOLIDAYS

def session_bounds_az(d):
    if not is_trading_day(d): return None
    o = datetime.combine(d, dtime(9, 30), ET).astimezone(AZ)
    c = datetime.combine(d, dtime(13 if d in EARLY_CLOSE else 16, 0), ET).astimezone(AZ)
    return o, c

def next_trading_day(d):
    d = d + timedelta(days=1)
    while not is_trading_day(d): d += timedelta(days=1)
    return d

def add_trading_days(d, n):
    for _ in range(n): d = next_trading_day(d)
    return d

def hm(s): h, m = s.split(":"); return dtime(int(h), int(m))

def et_of(ts): return datetime.fromisoformat(ts).astimezone(ET)

@contextlib.contextmanager
def ledger_lock(ctx):
    """Same lock file the engine uses, so we never read the ledger mid-write."""
    os.makedirs(ctx.ledger, exist_ok=True)
    with open(os.path.join(ctx.ledger, ".lock"), "a") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try: yield
        finally: fcntl.flock(fh, fcntl.LOCK_UN)

def backup(ctx, path, label):
    """Copy path into PAPER_LEDGER/archive/ before any change. Returns backup path."""
    if not os.path.exists(path): return None
    os.makedirs(ctx.archive, exist_ok=True)
    dest = os.path.join(ctx.archive, f"{os.path.basename(path)}.before-{label}-{ctx.now:%Y%m%dT%H%M%S}")
    shutil.copy2(path, dest); return dest

def audit(ctx, text):
    """Append in the same format as engine/common.audit()."""
    t = ctx.now; e = t.astimezone(ET)
    with open(ctx.P("AUDIT_LOG", "audit.md"), "a") as f:
        f.write(f"\n## {t:%Y-%m-%d %H:%M} MST / {e:%H:%M} ET\n{ctx.who}: {text}\n")

def state_file(ctx): return os.path.join(ctx.dc, "state.json")
def load_state(ctx): return jload(state_file(ctx), {}) or {}
def save_state(ctx, st): os.makedirs(ctx.dc, exist_ok=True); jdump(state_file(ctx), st)

def pause_file(ctx): return ctx.P("PAUSE")
def kill_file(ctx): return ctx.P("KILL")

def pause_info(ctx, today_et=None):
    """Returns the PAUSE file dict if it exists (active or not), else None."""
    return jload(pause_file(ctx))

def pause_active(ctx, d=None):
    p = pause_info(ctx)
    if not p: return False
    d = d or ctx.et_now.date()
    try: return d.isoformat() <= p["until_date"]
    except Exception: return True   # unreadable pause file: fail safe (paused)

def finish(ctx, name, summary, audit_text=None, sig_text=None):
    """Common tail: print JSON, write the audit entry (real runs only), exit 0.
    Audit rule: always when alert is true; otherwise at most once per day per script (no audit spam)."""
    summary = dict(summary); summary.update({"check": name, "dry_run": ctx.dry, "time": ctx.now.isoformat(timespec="seconds"), "desk_root": ctx.root})
    wrote = False
    if not ctx.dry and audit_text:
        st = load_state(ctx); key = f"{name}_last_audit"; today = ctx.et_now.date().isoformat()
        sig = hashlib.md5((today + (sig_text if sig_text is not None else audit_text)).encode()).hexdigest()
        if summary.get("alert") and st.get(key + "_sig") != sig or (not summary.get("alert") and st.get(key + "_day") != today):
            audit(ctx, audit_text); wrote = True
            st[key + "_day"] = today; st[key + "_sig"] = sig; save_state(ctx, st)
    summary["audit_written"] = wrote
    print(json.dumps(summary, indent=2, default=str))
    return 0
