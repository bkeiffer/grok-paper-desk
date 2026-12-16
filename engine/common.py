"""Shared paths, clock, NYSE calendar, audit log, locking and limits for the Grok Trading Desk paper engine.
PAPER ONLY. Nothing in this package talks to a broker. live_trading_enabled must stay false."""
import json, os, fcntl, contextlib
from datetime import datetime, date, time as dtime, timedelta
from zoneinfo import ZoneInfo

REAL_DESK = "/workspace/GROK_TRADING_DESK"
# GROK_DESK_ROOT lets the offline tests run against a throwaway copy of the desk; the runner never sets it.
DESK = os.environ.get("GROK_DESK_ROOT") or REAL_DESK
AZ = ZoneInfo("America/Phoenix"); ET = ZoneInfo("America/New_York")
P = lambda *a: os.path.join(DESK, *a)
LIMITS_FILE = P("DESK_RULES", "limits.json")
LEDGER = P("PAPER_LEDGER")
AUDIT = P("AUDIT_LOG", "audit.md")
KILL_FILE = P("KILL")
# Every desk folder the engine, the pipeline and the crew routines expect. Empty folders do NOT survive a box
# replacement/restore (seen Dec 10, 2026: APPROVED/processed, PIPELINE/2_analyzed..4_risk, pitches, pitches/.delivered vanished),
# so each one is (re)created here on every import and gets a .keep file so it is never empty again.
DESK_DIRS = ["APPROVED", "APPROVED/processed", "AUDIT_LOG", "CANDIDATES", "DAILY_REPORTS", "INSIDER_SCANS", "LOSS_REVIEWS",
             "OPTIONS_SCANS", "PAPER_LEDGER", "PERFORMANCE", "PIPELINE/1_candidates", "PIPELINE/2_analyzed", "PIPELINE/3_skeptic",
             "PIPELINE/4_risk", "PIPELINE/6_done", "PIPELINE/pitches", "PIPELINE/pitches/.delivered", "SKIPPED_TRADES", "STRATEGY_LAB",
             "X_SCANS", "engine/logs"]

def ensure_desk_dirs():
    made = []
    for d in DESK_DIRS:
        p = P(d)
        if not os.path.isdir(p): os.makedirs(p, exist_ok=True); made.append(d)
        k = os.path.join(p, ".keep")
        if not os.path.exists(k):
            try: open(k, "a").close()
            except OSError: pass
    link = P("PIPELINE", "5_tickets_approved")
    if not os.path.lexists(link):
        try: os.symlink("../APPROVED", link); made.append("PIPELINE/5_tickets_approved -> ../APPROVED")
        except OSError: pass
    return made

ensure_desk_dirs()

# NYSE full-day holidays and 13:00 ET early closes (from NYSE published calendar, 2026-2027).
HOLIDAYS = {date(2026,1,1), date(2026,1,19), date(2026,2,16), date(2026,4,3), date(2026,5,25), date(2026,6,19),
            date(2026,7,3), date(2026,9,7), date(2026,11,26), date(2026,12,25),
            date(2027,1,1), date(2027,1,18), date(2027,2,15), date(2027,3,26), date(2027,5,31), date(2027,6,18),
            date(2027,7,5), date(2027,9,6), date(2027,11,25), date(2027,12,24)}
EARLY_CLOSE = {date(2026,11,27), date(2026,12,24), date(2027,11,26)}

def now_az(): return datetime.now(AZ)
def now_et(): return datetime.now(ET)
def iso(dt=None): return (dt or now_az()).isoformat(timespec="seconds")

def is_trading_day(d): return d.weekday() < 5 and d not in HOLIDAYS

def session_bounds_az(d):
    """(open, close) in Arizona time for date d, or None if closed."""
    if not is_trading_day(d): return None
    o = datetime.combine(d, dtime(9, 30), ET).astimezone(AZ)
    c = datetime.combine(d, dtime(13 if d in EARLY_CLOSE else 16, 0), ET).astimezone(AZ)
    return o, c

def in_session(t=None):
    t = t or now_az(); b = session_bounds_az(t.date())
    return bool(b and b[0] <= t < b[1])

def next_session_open(t=None):
    t = t or now_az(); d = t.date()
    for i in range(0, 15):
        b = session_bounds_az(d + timedelta(days=i))
        if b and b[1] > t: return b[0]

def hm(s): h, m = s.split(":"); return dtime(int(h), int(m))

def load_limits():
    with open(LIMITS_FILE) as f: L = json.load(f)
    prof = dict(L["profiles"][L["active_profile"]]); prof["_name"] = L["active_profile"]
    return L, prof

# Contract price band (Renn approved Dec 14, 2026; trade 20261214-0001 bought 8 x $0.14 and stopped out in 28 s for -$24.48).
# Entries may only use options whose ask is $0.40-$0.65 per share ($40-$65 per contract). The floor is a hard minimum in code:
# limits.json can raise it but never lower it below this value.
MIN_PREMIUM_FLOOR_USD = 40.0
def min_premium_usd(prof):
    try: v = float(prof.get("min_premium_per_contract_usd") or 0)
    except Exception: v = 0.0
    return max(MIN_PREMIUM_FLOOR_USD, v)

def max_positions(prof, equity):
    for r in prof["max_open_positions_rules"]:
        if r["equity_below"] is None or equity < r["equity_below"]: return r["max"]

def audit(text, who="EXECUTOR (paper engine)"):
    t = now_az(); e = t.astimezone(ET)
    with open(AUDIT, "a") as f:
        f.write(f"\n## {t:%Y-%m-%d %H:%M} MST / {e:%H:%M} ET\n{who}: {text}\n")

@contextlib.contextmanager
def ledger_lock():
    with open(os.path.join(LEDGER, ".lock"), "w") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try: yield
        finally: fcntl.flock(fh, fcntl.LOCK_UN)

def jdump(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w") as f: json.dump(obj, f, indent=2, default=str)
    os.replace(tmp, path)

def jappend(path, obj):
    with open(path, "a") as f: f.write(json.dumps(obj, default=str) + "\n")

def jlines(path):
    if not os.path.exists(path): return []
    return [json.loads(l) for l in open(path) if l.strip()]

def assert_paper():
    L, _ = load_limits()
    if L.get("mode") != "paper" or L.get("live_trading_enabled") is not False:
        raise SystemExit("REFUSED: limits.json is not paper mode / live_trading_enabled is not false. Paper engine will not run.")
    return L
