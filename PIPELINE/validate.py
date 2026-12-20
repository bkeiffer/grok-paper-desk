#!/home/box/trading-desk/yfinance/.venv/bin/python
"""PIPELINE validator (PAPER ONLY). Checks pipeline stage files against PIPELINE/CONTRACT.md.

Usage (venv /home/box/trading-desk/yfinance/.venv/bin/python):
  validate.py check <file.json> [--stage NAME|N] [--price X] [--now ISO] [--desk-root DIR] [--json]
  validate.py check-all [--now ISO] [--desk-root DIR]            # every file in stages 1-5 and pitches
  validate.py status [--desk-root DIR]                           # counts per stage + queue listing
  validate.py expire [--dry-run] [--include-watch] [--now ISO] [--desk-root DIR]
  validate.py collect [--dry-run] [--desk-root DIR]              # APPROVED/processed -> 6_done outcomes

Exit codes: 0 valid / nothing wrong; 1 contract or limits FAIL; 2 usage/unreadable; 3 TEST file in the live APPROVED/ folder.
Stage 5 tickets are dry-run through engine/limits.py check_entry. Nothing is ever placed, filled or sent anywhere.
--desk-root redirects the PIPELINE folders AND the engine's paths (limits.json, ledger, APPROVED, audit) to a desk copy."""
import os, sys, json, glob, re, shutil, argparse
from datetime import datetime, timedelta, date

# Desk root: the box desk, else this checkout (CI on GitHub Actions, Dec 20, 2026)
REAL_DESK = "/workspace/GROK_TRADING_DESK" if os.path.isdir("/workspace/GROK_TRADING_DESK") else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENGINE_DIR = os.path.join(REAL_DESK, "engine")
sys.path.insert(0, ENGINE_DIR)
import common  # noqa: E402

STAGES = ["1_candidates", "2_analyzed", "3_skeptic", "4_risk", "5_tickets_approved", "6_done", "pitches"]
FLOW_STAGES = STAGES[:5]
NAME_RE = re.compile(r"^(TEST-)?\d{8}-\d{4}-[A-Z][A-Z0-9.]*-[a-z0-9][a-z0-9-]*\.json$")
PITCH_RE = re.compile(r"^(TEST-)?\d{8}-\d{4}-[A-Z][A-Z0-9.]*-[a-z0-9][a-z0-9-]*-pitch\.json$")
ROLES = {"SCOUT", "ANALYST", "SKEPTIC", "RISK", "EXECUTOR", "DESK_LEAD"}
STATUS_BY_STAGE = {
    "1_candidates": {"NEW"},
    "2_analyzed": {"ANALYZED"},
    "3_skeptic": {"CLEARED", "CHALLENGED", "REJECTED"},
    "4_risk": {"APPROVED", "BLOCKED"},
    "5_tickets_approved": {"TICKETED"},
    "6_done": {"FILLED", "NOT_FILLED", "REJECTED", "BLOCKED", "CHALLENGED", "EXPIRED", "WATCH_CLOSED", "PITCHED_ONLY"},
    "pitches": {"PITCHED"},
}
ROUTES = {"TICKET", "WATCH", "SHADOW"}
INTRADAY_EXPIRY_MIN = 120   # Renn-approved Dec 8, 2026: intraday ideas live created + 120 min (still capped at the 0DTE flatten); swing unchanged (2 days)
HORIZONS = {"intraday", "swing"}
ENVELOPE = ["contract_version", "id", "stage", "status", "test", "created_at", "updated_at", "updated_by", "ticker", "underlying",
            "asset_type", "direction", "setup", "kind", "horizon", "timeframe", "holding_period", "expires_at", "entry_trigger",
            "invalidation", "evidence", "sources", "data_freshness", "route", "universe", "history"]
STAGE_REQ = {
    "2_analyzed": ["thesis", "counter_thesis"],
    "3_skeptic": ["skeptic", "skeptic_reasons"],
    "4_risk": ["skeptic", "risk", "risk_reasons", "qty", "entry_price", "stop", "target", "time_stop_min", "max_loss_usd"],
    "5_tickets_approved": ["ticket_id", "skeptic", "risk", "side", "symbol", "qty", "stop", "target", "time_stop_min", "strategy"],
    "6_done": ["outcome"],
    "pitches": ["pitch"],
}

# ---------------------------------------------------------------- desk root redirection
def set_desk_root(root):
    """Point common's (and ledger/limits/executor's) desk paths at root. Engine code uses module globals looked up at call time
    for common.DESK/LIMITS_FILE/AUDIT, but ledger binds LEDGER at import; patch both."""
    root = os.path.abspath(root)
    common.DESK = root
    common.LIMITS_FILE = os.path.join(root, "DESK_RULES", "limits.json")
    common.LEDGER = os.path.join(root, "PAPER_LEDGER")
    common.AUDIT = os.path.join(root, "AUDIT_LOG", "audit.md")
    common.KILL_FILE = os.path.join(root, "KILL")
    import ledger, limits
    ledger.LEDGER = common.LEDGER
    ledger.STATE = os.path.join(common.LEDGER, "state.json")
    ledger.FILLS = os.path.join(common.LEDGER, "fills.jsonl")
    ledger.CLOSED = os.path.join(common.LEDGER, "closed_trades.jsonl")
    ledger.EQUITY = os.path.join(common.LEDGER, "equity_log.csv")
    ledger.POSV = os.path.join(common.LEDGER, "positions.json")
    limits.KILL_FILE = common.KILL_FILE
    return root

def pipeline_dir(root): return os.path.join(root, "PIPELINE")
def stage_dir(root, stage): return os.path.join(pipeline_dir(root), stage)
def approved_dir(root): return os.path.join(root, "APPROVED")

# ---------------------------------------------------------------- helpers
def parse_ts(s):
    if not isinstance(s, str): return None
    try:
        d = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return d if d.tzinfo else None
    except Exception:
        return None

def load_json(path):
    with open(path) as f: return json.load(f)

def is_test(d, path):
    return bool(d.get("test")) or os.path.basename(path).startswith("TEST-")

def stage_of_path(path):
    parts = os.path.abspath(path).split(os.sep)
    for i in range(len(parts) - 1, -1, -1):
        if parts[i] in STAGES and "PIPELINE" in parts[:i] or (parts[i] == "processed" and "APPROVED" in parts[:i]):
            if parts[i] == "processed": return "6_done_engine"
            return parts[i]
    if "APPROVED" in parts[:-1]: return "5_tickets_approved"
    return None

def ledger_readonly(root):
    """Load ledger state without writing (ledger.load() creates a new state file if missing)."""
    p = os.path.join(root, "PAPER_LEDGER", "state.json")
    return load_json(p) if os.path.exists(p) else None

def trading_days_between(d0, d1):
    """Number of trading sessions after d0 up to and including d1 (0 if same day)."""
    n, d = 0, d0
    while d < d1:
        d += timedelta(days=1)
        if common.is_trading_day(d): n += 1
    return n

def universe_of(d, session_date):
    """Classify the idea's universe. Returns label."""
    u = (d.get("underlying") or d.get("ticker") or "").upper()
    if d.get("asset_type") == "stock": return "stock"
    o = d.get("option") or {}
    exp = o.get("expiry")
    if not exp:
        # contract not chosen yet (early stages): a declared "<U> 0DTE" / "<U> 1-2 DTE" is used provisionally
        decl = str(d.get("universe") or "")
        if u in ("SPY", "QQQ", "IWM") and decl in (f"{u} 0DTE", f"{u} 1-2 DTE"): return decl
        return f"{u} option (expiry unknown)"
    try: e = date.fromisoformat(exp)
    except Exception: return f"{u} option (bad expiry)"
    if e < session_date: return f"{u} option (EXPIRED contract, expiry {exp})"
    dte = 0 if e == session_date else trading_days_between(session_date, e)
    tag = "0DTE" if dte == 0 else ("1-2 DTE" if dte <= 2 else f"{dte}DTE")
    if u in ("SPY", "QQQ", "IWM"): return f"{u} {tag}"
    return f"single-name option ({u} {tag})"

def allowed_universes(root, equity):
    L = load_json(os.path.join(root, "DESK_RULES", "limits.json"))
    prof = L["profiles"][L["active_profile"]]
    allowed = set(prof.get("base_universe", []))
    scale_ups = []
    aj = os.path.join(root, "STRATEGY_LAB", "active.json")
    if os.path.exists(aj):
        scale_ups = [str(x.get("universe", x) if isinstance(x, dict) else x) for x in (load_json(aj).get("scale_ups") or [])]
    pending = []
    for m in prof.get("scaling_milestones", []):
        if equity is not None and equity >= m["equity_at_least"]:
            for u in m["may_add"]:
                if any(u in s for s in scale_ups): allowed.add(u)       # scaling_rule: needs logged lab expectancy
                else: pending.append(u)
    return allowed, pending, L, prof

def session_date_for(ts):
    """ET date of ts; if that day is not a trading day, the next trading day."""
    d = ts.astimezone(common.ET).date()
    while not common.is_trading_day(d): d += timedelta(days=1)
    return d

def flatten_dt(session_d, prof):
    w = prof.get("windows_et", {})
    t = common.hm(w.get("early_close_flatten_by", "12:55") if session_d in common.EARLY_CLOSE else w.get("flatten_0dte_by", "15:55"))
    return datetime.combine(session_d, t, common.ET)

# ---------------------------------------------------------------- core validation
class Report:
    def __init__(self, path, stage):
        self.path, self.stage = path, stage; self.errors, self.warnings, self.info = [], [], []
        self.limits = None; self.checklist = None
    def err(self, m): self.errors.append(m)
    def warn(self, m): self.warnings.append(m)
    def out(self):
        return {"file": self.path, "stage": self.stage, "result": "PASS" if not self.errors else "FAIL",
                "errors": self.errors, "warnings": self.warnings, "info": self.info, "limits_check": self.limits, "checklist": self.checklist}

def check_file(path, root, stage=None, price=None, now=None, live_quote=False):
    now = now or common.now_az()
    r = Report(path, stage)
    try: d = load_json(path)
    except Exception as e:
        r.err(f"unreadable JSON: {e}"); return r
    stage = stage or d.get("stage") or stage_of_path(path)
    r.stage = stage
    if stage not in STAGES:
        r.err(f"unknown stage {stage!r}"); return r
    base = os.path.basename(path)
    if stage == "pitches":
        if not PITCH_RE.match(base): r.err(f"pitch filename {base} does not match <id>-pitch.json")
    elif not NAME_RE.match(base):
        r.err(f"filename {base} does not match YYYYMMDD-HHMM-<TICKER>-<setup>.json")
    stem = base[:-5] if base.endswith(".json") else base
    if stage == "pitches" and stem.endswith("-pitch"): stem = stem[:-6]
    # envelope
    for k in ENVELOPE:
        if k not in d: r.err(f"missing envelope field {k}")
    if d.get("id") and d["id"] != stem: r.err(f"id {d['id']} != filename stem {stem}")
    if d.get("contract_version") != "1.0": r.warn(f"contract_version {d.get('contract_version')} (expected 1.0)")
    if d.get("stage") and stage_of_path(path) in STAGES and d["stage"] != stage_of_path(path):
        r.err(f"stage field {d['stage']} but file is in folder {stage_of_path(path)}")
    if d.get("status") not in STATUS_BY_STAGE[stage]:
        r.err(f"status {d.get('status')!r} not allowed in {stage} (allowed: {sorted(STATUS_BY_STAGE[stage])})")
    if d.get("updated_by") not in ROLES: r.err(f"updated_by {d.get('updated_by')!r} not a desk role {sorted(ROLES)}")
    if d.get("asset_type") not in ("option", "stock"): r.err(f"asset_type {d.get('asset_type')!r} must be option or stock")
    dirs_ok = {"call", "put"} if d.get("asset_type") == "option" else {"long"}
    if d.get("direction") not in dirs_ok: r.err(f"direction {d.get('direction')!r} must be one of {sorted(dirs_ok)} (long only)")
    if d.get("horizon") not in HORIZONS: r.err(f"horizon {d.get('horizon')!r} must be intraday or swing")
    if d.get("kind") not in ("trade", "strategy"): r.err(f"kind {d.get('kind')!r} must be trade or strategy")
    if d.get("route") not in ROUTES: r.err(f"route {d.get('route')!r} must be TICKET, WATCH or SHADOW")
    for k in ("evidence", "sources", "history"):
        if k in d and not isinstance(d[k], list): r.err(f"{k} must be a list")
    for i, ev in enumerate(d.get("evidence") or []):
        if not isinstance(ev, dict) or not ev.get("claim") or not ev.get("source"): r.err(f"evidence[{i}] needs claim and source")
        elif not parse_ts(ev.get("timestamp")): r.err(f"evidence[{i}] timestamp missing or not ISO with offset")
    df = d.get("data_freshness")
    if not isinstance(df, dict) or "as_of" not in df or "stale" not in df: r.err("data_freshness needs as_of and stale")
    created, expires = parse_ts(d.get("created_at")), parse_ts(d.get("expires_at"))
    if not created: r.err("created_at missing or not ISO with offset")
    if not expires: r.err("expires_at missing or not ISO with offset")

    s = ledger_readonly(root)
    eq = None
    if s:
        import ledger
        eq = ledger.equity(s)
    allowed, pending, L, prof = allowed_universes(root, eq)
    sess = session_date_for(created or now)
    uni = universe_of(d, sess)
    in_universe = uni in allowed
    r.info.append(f"universe {uni}; allowed now {sorted(allowed)}" + (f"; milestone reached but no logged lab scale-up: {pending}" if pending else "")
                  + f"; equity ${eq:.2f}" if eq is not None else "")
    if d.get("universe") and d["universe"] != uni:
        r.warn(f"universe field {d['universe']!r} differs from computed {uni!r}")
    if not in_universe and d.get("route") == "TICKET":
        r.err(f"route TICKET but universe {uni} is outside the current universe {sorted(allowed)}: use WATCH or SHADOW")
    if in_universe and d.get("route") in ("WATCH", "SHADOW") and stage in ("1_candidates", "2_analyzed"):
        r.info.append(f"route {d.get('route')} although {uni} is allowed (allowed, not required)")

    # expiry windows
    if created and expires:
        if expires <= created: r.err("expires_at must be after created_at")
        if d.get("horizon") == "intraday":
            lim = created + timedelta(minutes=INTRADAY_EXPIRY_MIN)
            fl = flatten_dt(sess, prof)
            if fl > created: lim = min(lim, fl)
            if expires > lim + timedelta(seconds=1): r.err(f"intraday expires_at {expires.isoformat()} is later than {lim.isoformat()} (created + {INTRADAY_EXPIRY_MIN} min / flatten)")
        elif d.get("horizon") == "swing":
            if expires > created + timedelta(days=2) + timedelta(seconds=1): r.err("swing expires_at is later than created_at + 2 days")
        if expires <= now and stage in FLOW_STAGES:
            r.err(f"EXPIRED: expires_at {expires.isoformat()} <= now {now.isoformat()} (run validate.py expire)")
    if isinstance(df, dict) and df.get("stale") is True and stage in ("3_skeptic", "4_risk", "5_tickets_approved") and d.get("status") in ("CLEARED", "APPROVED", "TICKETED"):
        r.err("stale data: cannot be CLEARED/APPROVED/TICKETED")

    # stage fields
    for k in STAGE_REQ.get(stage, []):
        if k == "time_stop_min" and k in d and d[k] is None and (d.get("route") in ("WATCH", "SHADOW") or d.get("horizon") == "swing"):
            continue   # WATCH/SHADOW and swing ideas may have no minute time stop
        if k not in d or d[k] in (None, "", []): r.err(f"missing {stage} field {k}")
    if d.get("kind") == "strategy" and stage in ("2_analyzed", "3_skeptic", "4_risk") and not d.get("lab_evidence"):
        r.err("kind strategy requires lab_evidence (backtest n, avg R, control, out-of-sample)")
    if stage in ("3_skeptic", "4_risk", "5_tickets_approved") and d.get("skeptic") not in ("CLEARED", "CHALLENGED", "REJECTED"):
        r.err(f"skeptic {d.get('skeptic')!r} must be CLEARED, CHALLENGED or REJECTED")
    if stage in ("4_risk", "5_tickets_approved") and d.get("skeptic") != "CLEARED":
        r.err(f"{stage} requires skeptic=CLEARED (got {d.get('skeptic')!r})")
    if stage == "3_skeptic" and d.get("skeptic") != d.get("status"):
        r.err(f"status {d.get('status')} != skeptic verdict {d.get('skeptic')}")
    if stage == "4_risk":
        if d.get("risk") not in ("APPROVED", "BLOCKED"): r.err(f"risk {d.get('risk')!r} must be APPROVED or BLOCKED")
        if d.get("risk") != d.get("status"): r.err(f"status {d.get('status')} != risk verdict {d.get('risk')}")
    if stage == "6_done" and d.get("outcome") not in STATUS_BY_STAGE["6_done"]:
        r.err(f"outcome {d.get('outcome')!r} invalid")
    if stage == "pitches":
        p = d.get("pitch")
        if isinstance(p, dict):
            for k in ("title", "what_we_found", "why_edge", "what_desk_is_doing"):
                if not p.get(k): r.err(f"pitch.{k} missing")

    # sizing / risk math for stages 4 and 5
    if stage in ("4_risk", "5_tickets_approved"):
        check_sizing(d, r, root, s, prof, L, price, in_universe, uni, allowed, live_quote, now)
    if stage == "5_tickets_approved" and d.get("asset_type") == "option" and not (d.get("option") or {}).get("expiry"):
        r.err("stage 5 option ticket must carry option.expiry (universe cannot be provisional)")
    if stage == "5_tickets_approved" and d.get("asset_type") == "option" and (d.get("option") or {}).get("expiry"):
        # 0DTE is judged on the session the ticket would be filled in (now), not on the day it was created
        uni_now = universe_of(d, session_date_for(now))
        if uni_now != uni:
            r.info.append(f"universe on fill session {session_date_for(now)}: {uni_now}")
            if uni_now not in allowed:
                r.err(f"on the fill session the contract is {uni_now}, outside the current universe {sorted(allowed)}")
    if stage in ("4_risk", "5_tickets_approved"):
        # options-income pre-trade checklist (Dec 15, 2026): written down for every trade; EV <= 0 or max loss > daily max rejects
        try:
            sys.path.insert(0, os.path.join(REAL_DESK, "engine"))
            import pretrade_checklist as PC
            dd = dict(d)
            if price is not None: dd["entry_price"] = price
            pmax = None
            if s is not None:
                import limits as _lim
                pmax = _lim.remaining_daily_budget(json.loads(json.dumps(s)), prof)["budget_usd"]
            if not pmax: pmax = (prof.get("daily_loss_stop_pct") or 0.05) * float(prof.get("starting_equity") or 2000)
            fee_ = L["fills"]["commission_per_contract_usd"] if d.get("asset_type") == "option" else 0.0
            ck = PC.checklist(dd, fee=fee_, per_trade_max=pmax, now_et=now.astimezone(common.ET))
            r.checklist = ck
            hard = d.get("route") == "TICKET" or stage == "5_tickets_approved"
            for x in ck["rejects"]: (r.err if hard else r.warn)(x)
            for x in ck["warnings"]: r.warn(x)
            it = ck["items"]
            r.info.append("checklist: strike %s, debit/credit %s, breakeven %s, planned max loss $%s, EV after costs %s, delta %s, expected move %s (%s), IV rank %s" % (
                it.get("strike"), it.get("debit", it.get("credit")), it.get("breakeven", it.get("breakevens")), it.get("planned_max_loss_usd", it.get("max_loss_usd")),
                it.get("ev_after_costs_usd"), it.get("delta"), it.get("expected_move"), it.get("strike_vs_expected_move"), it.get("iv_rank")))
        except Exception as e:
            r.warn(f"checklist failed to run: {type(e).__name__}: {e}")
    if stage == "5_tickets_approved":
        # the engine fills only on a machine-checkable trigger (engine/executor.py trigger_problem); free text is rejected there
        import executor
        tp = executor.trigger_problem(d)
        if tp: r.err(f"stage 5 {tp}")
        if d.get("route") != "TICKET": r.err(f"stage 5 requires route TICKET (got {d.get('route')!r}); WATCH/SHADOW ideas are never ticketed")
        if d.get("risk") != "APPROVED": r.err(f"stage 5 requires risk=APPROVED (got {d.get('risk')!r})")
        if str(d.get("side", "")).upper() != "BUY": r.err("stage 5 requires side=BUY")
        if d.get("ticket_id") and d.get("id") and d["ticket_id"] != d["id"]: r.warn("ticket_id != id")
        if d.get("asset_type") == "option":
            o = d.get("option") or {}
            if not (o.get("expiry") and o.get("strike") is not None and o.get("right") in ("C", "P")):
                r.err("option ticket needs option{expiry, strike, right C|P}")
            elif (o["right"] == "C") != (d.get("direction") == "call"):
                r.err(f"option right {o['right']} does not match direction {d.get('direction')}")
        if is_test(d, path) and os.path.realpath(os.path.dirname(path)) == os.path.realpath(approved_dir(REAL_DESK)):
            r.err("TEST ticket is in the LIVE APPROVED/ folder: the engine would fill it. Remove it."); r.test_in_live = True
    return r

def check_sizing(d, r, root, s, prof, L, price, in_universe, uni, allowed, live_quote, now):
    fee = L["fills"]["commission_per_contract_usd"] if d.get("asset_type") == "option" else 0.0
    try: qty = int(d.get("qty") or 0)
    except Exception: qty = 0
    entry = price if price is not None else d.get("entry_price")
    stop = d.get("stop")
    approved = d.get("status") in ("APPROVED", "TICKETED")
    if entry is None and live_quote and d.get("asset_type") == "option":
        try:
            import executor
            q = executor.quote_for(d); entry = q["ask"] if q else None
            r.info.append(f"live ask {entry} (age {q.get('age_s')}s)" if q else "no live quote")
        except Exception as e:
            r.warn(f"live quote failed: {e}")
    if approved and qty < 1: r.err("APPROVED/TICKETED needs qty >= 1")
    if approved and entry is None: r.err("no entry_price (planned ask) and no --price: cannot size")
    if approved and stop is None: r.err("missing stop")
    if entry is not None and stop is not None:
        if stop >= entry: r.err(f"stop {stop} must be below entry {entry}")
        elif d.get("asset_type") == "option":
            floor = round(entry * (1 - prof.get("premium_stop_pct", 0.2)), 2)
            if stop < floor - 1e-9: r.err(f"stop {stop} is looser than the -{prof.get('premium_stop_pct', 0.2):.0%} premium stop {floor}")
        if qty >= 1:
            m = 100 if d.get("asset_type") == "option" else 1
            risk = round(((entry - stop) * m + 2 * fee) * qty, 2)
            if d.get("asset_type") == "option":
                prem = entry * 100
                cap_prem = prof.get("max_premium_per_contract_usd")
                if cap_prem and prem > cap_prem + 1e-9: r.err(f"premium ${prem:.2f} per contract exceeds ${cap_prem:.2f} max spend per contract")
                floor_prem = max(40.0, float(prof.get("min_premium_per_contract_usd") or 0))   # Renn Dec 14, 2026: ask band $0.40-$0.65
                if prem < floor_prem - 1e-9: r.err(f"premium ${prem:.2f} per contract is below the ${floor_prem:.2f} per-contract floor (ask band ${floor_prem / 100:.2f}-${(cap_prem or 0) / 100:.2f})")
            if d.get("max_loss_usd") is not None and abs(float(d["max_loss_usd"]) - risk) > 0.02:
                r.warn(f"max_loss_usd {d['max_loss_usd']} != computed planned risk ${risk:.2f}")
            r.info.append(f"planned risk ${risk:.2f} for qty {qty} at entry {entry}, stop {stop}")
            if s is not None:
                import limits
                s2 = json.loads(json.dumps(s))
                rb = limits.remaining_daily_budget(s2, prof)
                if risk > rb["remaining_usd"] + 1e-9:
                    msg = f"planned risk ${risk:.2f} exceeds remaining daily loss budget ${rb['remaining_usd']:.2f} (HARD max {prof.get('daily_loss_stop_pct', 0):.0%} of day-start equity)"
                    (r.err if approved and d.get("route") == "TICKET" else r.warn)(msg)
    ts = d.get("time_stop_min")
    if approved and d.get("asset_type") == "option" and uni.endswith("0DTE") and prof.get("time_stop_minutes"):
        if not ts: r.err("0DTE option needs time_stop_min")
        elif ts > prof["time_stop_minutes"]: r.err(f"time_stop_min {ts} > {prof['time_stop_minutes']} min limit for 0DTE")
    # engine limits dry run (never places anything)
    if d.get("route") == "TICKET" or r.stage == "5_tickets_approved":
        if s is None: r.warn("no ledger state found; limits dry-run skipped"); return
        import limits
        t = dict(d); t.setdefault("side", "BUY")
        if not t.get("strategy") and t.get("setup"): t["strategy"] = t["setup"]   # stage 4 may not carry the engine tag yet
        s2 = json.loads(json.dumps(s))
        before = json.dumps(s2, sort_keys=True)
        res = limits.check_entry(t, s=s2, entry_price=entry)
        r.limits = {k: res.get(k) for k in ("status", "reasons", "risk_usd", "cap_usd", "cost_usd", "equity", "daily_budget")}
        r.limits["entry_price_used"] = entry
        if res["status"] != "PASS" and approved:
            for x in res["reasons"]: r.err(f"limits.check_entry FAIL: {x}")

# ---------------------------------------------------------------- commands
def all_stage_files(root):
    out = []
    for st in STAGES:
        dd = stage_dir(root, st)
        for f in sorted(glob.glob(os.path.join(dd, "*.json"))):
            if st == "5_tickets_approved" and os.path.dirname(os.path.realpath(f)) != os.path.realpath(approved_dir(root)):
                continue
            out.append((st, f))
    return out

def unique_move(src, dst_dir, suffix=""):
    os.makedirs(dst_dir, exist_ok=True)
    b = os.path.basename(src); stem, ext = os.path.splitext(b)
    dst = os.path.join(dst_dir, f"{stem}{suffix}{ext}"); n = 2
    while os.path.exists(dst):
        dst = os.path.join(dst_dir, f"{stem}{suffix}-{n}{ext}"); n += 1
    shutil.move(src, dst); return dst

def cmd_expire(root, now, dry, include_watch):
    moved = []
    for st in FLOW_STAGES:
        for f in sorted(glob.glob(os.path.join(stage_dir(root, st), "*.json"))):
            try: d = load_json(f)
            except Exception: continue
            exp = parse_ts(d.get("expires_at"))
            if not exp or exp > now: continue
            if d.get("route") in ("WATCH", "SHADOW") and not include_watch and st != "5_tickets_approved": continue
            rec = {"from_stage": st, "file": os.path.basename(f), "expires_at": d.get("expires_at"), "route": d.get("route")}
            if not dry:
                d.setdefault("history", []).append({"time": common.iso(now), "by": "PIPELINE", "stage": "6_done", "status": "EXPIRED",
                                                    "note": f"expired in {st} (expires_at {d.get('expires_at')})"})
                d.update({"stage": "6_done", "status": "EXPIRED", "outcome": "EXPIRED",
                          "outcome_detail": f"expired in {st} at {d.get('expires_at')}" + (" (removed from APPROVED/ before engine fill)" if st == "5_tickets_approved" else "")})
                dst = unique_move(f, stage_dir(root, "6_done"), "" if st == "5_tickets_approved" else f".from-{st}")
                with open(dst, "w") as fh: json.dump(d, fh, indent=2)
                rec["moved_to"] = dst
            moved.append(rec)
    return moved

def cmd_collect(root, now, dry):
    out = []
    for f in sorted(glob.glob(os.path.join(approved_dir(root), "processed", "*.json"))):
        try: d = load_json(f)
        except Exception: continue
        if "id" not in d or "contract_version" not in d: continue      # not a pipeline ticket
        res = (d.get("executor_result") or {}).get("result", "")
        outcome = "FILLED" if res.startswith("FILLED") else ("REJECTED" if res.startswith("REJECTED") else "NOT_FILLED")
        pid = res.split()[1] if res.startswith("FILLED") and len(res.split()) > 1 else None
        dst = os.path.join(stage_dir(root, "6_done"), os.path.basename(f))
        if os.path.exists(dst): continue
        if not dry:
            d.setdefault("history", []).append({"time": common.iso(now), "by": "EXECUTOR", "stage": "6_done", "status": outcome, "note": res})
            d.update({"stage": "6_done", "status": outcome, "outcome": outcome, "outcome_detail": res, "position_id": pid})
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            with open(dst, "w") as fh: json.dump(d, fh, indent=2)
        out.append({"file": os.path.basename(f), "outcome": outcome, "result": res})
    return out

def cmd_status(root):
    rows = []
    for st in STAGES:
        fs = sorted(glob.glob(os.path.join(stage_dir(root, st), "*.json")))
        rows.append((st, os.path.realpath(stage_dir(root, st)), len(fs), [os.path.basename(x) for x in fs]))
    proc = sorted(glob.glob(os.path.join(approved_dir(root), "processed", "*.json")))
    return rows, [os.path.basename(x) for x in proc]

def print_report(r, as_json):
    o = r.out()
    if as_json: print(json.dumps(o, indent=2, default=str)); return
    print(f"{o['result']} {r.path} [{r.stage}]")
    for e in r.errors: print("  ERROR:", e)
    for w in r.warnings: print("  warn: ", w)
    for i in r.info:
        if i: print("  info: ", i)
    if r.limits: print(f"  limits.check_entry (dry run): {r.limits['status']} risk ${r.limits['risk_usd']} remaining budget ${r.limits['cap_usd']} @ {r.limits['entry_price_used']}")

STAGE_ALIASES = {"1": "1_candidates", "candidates": "1_candidates", "2": "2_analyzed", "analyzed": "2_analyzed",
                 "3": "3_skeptic", "skeptic": "3_skeptic", "4": "4_risk", "risk": "4_risk", "5": "5_tickets_approved",
                 "tickets": "5_tickets_approved", "tickets_approved": "5_tickets_approved", "approved": "5_tickets_approved",
                 "6": "6_done", "done": "6_done", "pitch": "pitches", "pitches": "pitches"}

def normalize_stage(s):
    """Accept '--stage 1' as well as '--stage 1_candidates' (and stage1 / candidates / 5_tickets_approved ...). Added Dec 11, 2026."""
    if s is None: return None
    k = str(s).strip().strip("/").lower()
    if k in STAGES: return k
    k = k.removeprefix("stage").removeprefix("_").removeprefix("-")
    return STAGE_ALIASES.get(k, s)

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["check", "check-all", "status", "expire", "collect"])
    ap.add_argument("file", nargs="?")
    ap.add_argument("--stage"); ap.add_argument("--price", type=float); ap.add_argument("--now")
    ap.add_argument("--desk-root", default=None); ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--include-watch", action="store_true"); ap.add_argument("--json", action="store_true")
    ap.add_argument("--live-quote", action="store_true", help="fetch a live ask if the ticket has no entry_price (read-only)")
    a = ap.parse_args()
    a.stage = normalize_stage(a.stage)
    root = set_desk_root(a.desk_root or os.environ.get("DESK_ROOT") or REAL_DESK)
    now = parse_ts(a.now) if a.now else common.now_az()
    if a.now and not now: print("bad --now (need ISO with offset)"); return 2
    if a.cmd == "check":
        if not a.file: print("usage: validate.py check <file>"); return 2
        r = check_file(a.file, root, a.stage, a.price, now, a.live_quote)
        print_report(r, a.json)
        if getattr(r, "test_in_live", False): return 3
        return 0 if not r.errors else 1
    if a.cmd == "check-all":
        bad, test_live = 0, False
        for st, f in all_stage_files(root):
            r = check_file(f, root, st if st != "5_tickets_approved" else None, None, now)
            print_report(r, a.json); bad += bool(r.errors); test_live |= getattr(r, "test_in_live", False)
        print(f"checked; {bad} failing")
        return 3 if test_live else (1 if bad else 0)
    if a.cmd == "status":
        rows, proc = cmd_status(root)
        for st, real, n, names in rows:
            link = f" -> {real}" if os.path.islink(stage_dir(root, st)) else ""
            print(f"{st:20s} {n:3d}{link}  {' '.join(names)}")
        print(f"{'APPROVED/processed':20s} {len(proc):3d}  {' '.join(proc)}")
        return 0
    if a.cmd == "expire":
        m = cmd_expire(root, now, a.dry_run, a.include_watch)
        print(json.dumps({"dry_run": a.dry_run, "expired": m}, indent=2)); return 0
    if a.cmd == "collect":
        m = cmd_collect(root, now, a.dry_run)
        print(json.dumps({"dry_run": a.dry_run, "collected": m}, indent=2)); return 0

if __name__ == "__main__":
    sys.exit(main())
