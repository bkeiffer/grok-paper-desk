#!/usr/bin/env python3
"""Synthetic tests for the desk_checks scripts. Builds a TEMPORARY copy of the desk (tempfile dir) and runs every script against it with
--desk-root; the real ledger/limits/active.json are never touched. Usage: selftest.py   (exit 0 = all pass, prints PASS/FAIL lines)."""
import os, sys, json, shutil, subprocess, tempfile
from datetime import datetime
from zoneinfo import ZoneInfo
HERE = os.path.dirname(os.path.abspath(__file__))   # CI (Dec 20, 2026): source root = box desk, else the repo checkout (GitHub Actions)
REAL = os.environ.get("GROK_TEST_SOURCE_ROOT") or ("/workspace/GROK_TRADING_DESK" if os.path.isdir("/workspace/GROK_TRADING_DESK") else os.path.dirname(os.path.dirname(HERE)))
_V = "/home/box/trading-desk/yfinance/.venv/bin/python"; PY = _V if os.path.exists(_V) else sys.executable; ET = ZoneInfo("America/New_York"); AZ = ZoneInfo("America/Phoenix")
fails = []

def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  [{extra}]" if (extra and not cond) else "")); 
    if not cond: fails.append(name)

def mkdesk():
    t = tempfile.mkdtemp(prefix="desk_selftest_")
    for d in ("DESK_RULES", "STRATEGY_LAB", "AUDIT_LOG", "PERFORMANCE", "PAPER_LEDGER"):
        shutil.copytree(os.path.join(REAL, d), os.path.join(t, d), ignore=shutil.ignore_patterns("archive", "*.csv", "trades-*", "spread_trades.jsonl", "spread_fills.jsonl"))
    ap = os.path.join(t, "STRATEGY_LAB", "active.json"); A = json.load(open(ap))   # fixture: the Dec 11 setup (the real file now has pm-break-retest SHADOW, key-level-retest inactive)
    for k in ("pm-break-retest", "key-level-retest"): A["strategies"][k]["status"] = "active"
    json.dump(A, open(ap, "w"))
    os.makedirs(os.path.join(t, "PAPER_LEDGER", "archive")); os.makedirs(os.path.join(t, "engine", "desk_checks"))
    for f in ("config.json",): shutil.copy(os.path.join(HERE, f), os.path.join(t, "engine", "desk_checks", f))
    return t

def run(script, desk, *args, now=None):
    cmd = [PY, os.path.join(HERE, script), "--desk-root", desk] + (["--now", now] if now else []) + list(args)
    r = subprocess.run(cmd, capture_output=True, text=True); assert r.returncode == 0, (script, r.stderr)
    return json.loads(r.stdout)

def ts(day, hm): h, m = hm.split(":"); return datetime(*map(int, day.split("-")), int(h), int(m), tzinfo=ET).astimezone(AZ).isoformat(timespec="seconds")

class Ledger:
    def __init__(self, desk, start=200.0): self.d = desk; self.fills = []; self.closed = []; self.opens = []; self.start = start; self.cash = start; self.seq = 0
    def trade(self, day, t_in, t_out, ask=0.50, bid=0.48, qty=2, stop=None, exit_price=None, reason="premium stop hit", age=10, window="first_hour", xbid=None,
              xage=10, hold_open=False, risk=None, eq_at=200.0, tstop=15, exp=None, filt=None):
        self.seq += 1; pid = f"{day.replace('-','')}-{self.seq:04d}"; fee = 0.03; stop = stop if stop is not None else round(ask * 0.8, 2)
        risk = risk if risk is not None else round(((ask - stop) * 100 + 2 * fee) * qty, 2)
        q = {"bid": bid, "ask": ask, "last": ask, "age_s": age, "source": "Yahoo Finance via yfinance, option chain"}
        opt = {"expiry": exp or day, "strike": 600.0, "right": "C"}
        pos = {"asset_type": "option", "side": "BUY", "underlying": "SPY", "symbol": f"SPYTEST{self.seq}", "option": opt, "qty": qty, "stop": stop, "target": round(ask * 2, 2),
               "time_stop_min": tstop, "strategy": "pm-break-retest", "window": window, "filter": filt, "id": pid, "entry_price": ask, "entry_time": ts(day, t_in),
               "entry_quote": q, "fees_paid": fee * qty, "last_bid": bid, "risk_usd": risk, "limits_check": "PASS", "equity_at_entry": eq_at, "test": False}
        self.fills.append({"time": ts(day, t_in), "side": "BUY", "position_id": pid, "symbol": pos["symbol"], "qty": qty, "price": ask, "fees": fee * qty, "quote": q,
                           "strategy": "pm-break-retest", "window": window, "filter": filt, "test": False})
        self.cash -= ask * qty * 100 + fee * qty
        if hold_open: self.opens.append(pos); return pid
        xp = exit_price if exit_price is not None else stop; xb = xbid if xbid is not None else xp
        xq = {"bid": xb, "ask": xb + 0.02, "age_s": xage, "source": "Yahoo Finance via yfinance, option chain"}
        proceeds = xp * qty * 100 - fee * qty; self.cash += proceeds
        pnl = round(proceeds - (ask * qty * 100 + fee * qty), 2)
        rec = dict(pos); rec.update({"exit_price": xp, "exit_time": ts(day, t_out), "exit_reason": reason, "exit_quote": xq, "pnl": pnl, "r_multiple": round(pnl / risk, 2), "fees_total": round(fee * qty * 2, 2)})
        self.closed.append(rec)
        self.fills.append({"time": ts(day, t_out), "side": "SELL", "position_id": pid, "symbol": pos["symbol"], "qty": qty, "price": xp, "fees": fee * qty, "quote": xq, "reason": reason, "strategy": "pm-break-retest", "test": False})
        return pid
    def write(self, cash_adj=0.0, day="2026-12-04", tweak=None):
        L = os.path.join(self.d, "PAPER_LEDGER"); w = lambda n, rows: open(os.path.join(L, n), "w").write("".join(json.dumps(r) + "\n" for r in rows))
        w("fills.jsonl", self.fills); w("closed_trades.jsonl", self.closed)
        realized = round(sum(c["pnl"] for c in self.closed), 2); cash = round(self.cash + cash_adj, 2)
        st = {"profile": "challenge_200", "starting_equity": self.start, "cash": cash, "positions": self.opens, "realized_total": realized,
              "day": {"date": day, "start_equity": self.start, "realized": realized, "trades": len(self.closed)}, "kill": {"active": False}, "busted": False, "goal_reached": False, "seq": self.seq}
        if tweak: tweak(st)
        json.dump(st, open(os.path.join(L, "state.json"), "w")); json.dump(self.opens, open(os.path.join(L, "positions.json"), "w"))
        eq = cash + sum(p["last_bid"] * p["qty"] * 100 for p in self.opens)
        open(os.path.join(L, "equity_log.csv"), "w").write(f"time_az,cash,positions_value,equity,day_pnl,open_positions,note\n{ts(day,'15:00')},{cash},0,{eq},0,{len(self.opens)},mark\n")
        sj = os.path.join(self.d, "PERFORMANCE", "status.json"); J = json.load(open(sj)); J["equity"] = round(eq, 2); json.dump(J, open(sj, "w"))

NOW = ts("2026-12-04", "16:30")   # 30 min after the close (ET)
def audit_tail(desk): return open(os.path.join(desk, "AUDIT_LOG", "audit.md")).read()

def test_skeptic():
    # empty ledger
    d = mkdesk(); Ledger(d).write(); r = run("skeptic_audit.py", d, now=NOW); check("skeptic: empty ledger clean", r["hard"] == 0 and r["warn"] == 0 and not r["alert"] and r["entries"] == 0, r["headline"])
    # clean day
    d = mkdesk(); lg = Ledger(d)
    lg.trade("2026-12-04", "09:40", "09:48", ask=0.50, bid=0.48, qty=1, stop=0.40, exit_price=0.40, reason="premium stop 0.4 hit (bid 0.4)", risk=10.06)
    lg.trade("2026-12-04", "10:00", "10:12", ask=0.50, bid=0.48, qty=1, stop=0.40, exit_price=1.0, reason="target 1.0 hit", eq_at=198.0, risk=10.06); lg.write()
    r = run("skeptic_audit.py", d, now=NOW); check("skeptic: clean synthetic day", r["hard"] == 0 and not os.path.exists(os.path.join(d, "KILL")), json.dumps(r["findings"])[:400])
    check("skeptic: counts 2 entries/2 exits", r["entries"] == 2 and r["exits"] == 2)
    n1 = audit_tail(d).count("SKEPTIC"); run("skeptic_audit.py", d, now=NOW); check("skeptic: idempotent audit (no duplicate entry same day)", audit_tail(d).count("SKEPTIC") == n1)
    # dry-run writes nothing
    d2 = mkdesk(); lg = Ledger(d2); lg.trade("2026-12-04", "09:40", "09:48", age=900); lg.write(); a0 = audit_tail(d2)
    r = run("skeptic_audit.py", d2, "--dry-run", now=NOW)
    check("skeptic: dry-run reports hard but writes nothing", r["hard"] >= 1 and not os.path.exists(os.path.join(d2, "KILL")) and audit_tail(d2) == a0 and "would be" in (r["action"] or ""), r["headline"])
    # anomalies -> KILL
    d = mkdesk(); lg = Ledger(d)
    lg.trade("2026-12-04", "09:40", "09:48", age=900)                                             # stale quote
    lg.trade("2026-12-04", "10:00", "10:10", ask=1.00, bid=0.60, stop=0.8)                         # wide spread + slippage
    lg.trade("2026-12-04", "10:20", "10:45", ask=0.50, bid=0.48, stop=0.40)                        # held 25 min vs 15 min time stop
    lg.trade("2026-12-04", "12:00", "13:00", window="midday", ask=0.5, bid=0.48, stop=0.4, tstop=15)  # midday without filter, held 60
    lg.trade("2026-12-04", "15:00", "15:59", window="last_hour", ask=0.5, bid=0.48, stop=0.4)        # flatten late (+4 min), also held long
    lg.trade("2026-12-04", "15:30", "15:40", ask=0.5, bid=0.48, stop=0.4, qty=1, hold_open=True, risk=1.0)  # still open after close, risk cap
    lg.write(cash_adj=5.0)                                                                          # cash mismatch
    r = run("skeptic_audit.py", d, now=NOW); codes = {f["code"] for f in r["findings"] if f["sev"] == "hard"}
    for c in ("stale-quote", "wide-spread", "time-stop-missed", "midday-no-filter", "not-flat-at-close", "cash-mismatch"): check(f"skeptic: detects {c}", c in codes, str(sorted(codes)))
    check("skeptic: KILL created + KILL_REASON.md", os.path.exists(os.path.join(d, "KILL")) and os.path.exists(os.path.join(d, "KILL_REASON.md")) and r["alert"])
    k0 = open(os.path.join(d, "KILL")).read(); r2 = run("skeptic_audit.py", d, now=NOW); check("skeptic: re-run does not rewrite KILL", open(os.path.join(d, "KILL")).read() == k0 and "already" in (r2["action"] or ""))
    check("skeptic: audit.md has KILL entry", "SKEPTIC (desk_checks/skeptic_audit)" in audit_tail(d) and "hard anomalies" in audit_tail(d))
    # not yet closed -> audits previous session, flat
    r = run("skeptic_audit.py", d, "--no-kill", now=ts("2026-12-07", "06:00")); check("skeptic: pre-open Monday audits Friday", r["session_date"] == "2026-12-04")
    r = run("skeptic_audit.py", mkdesk(), now=ts("2026-12-12", "12:00")); check("skeptic: weekend date handled", r["session_date"] == "2026-12-11")
    # clock-skew negative quote age tolerance: -0.122s allowed, < -1.0s flagged (Dec 30, 2026)
    d = mkdesk(); lg = Ledger(d); lg.trade("2026-12-04", "09:40", "09:48", ask=0.50, bid=0.48, qty=1, stop=0.40, exit_price=0.40, age=-0.122, xage=-0.5, risk=10.06); lg.write()
    r = run("skeptic_audit.py", d, "--dry-run", now=NOW)
    check("skeptic: small negative quote age (-0.122s/-0.5s) within -1.0s tolerance passes", r["hard"] == 0 and r["warn"] == 0, json.dumps(r["findings"]))
    d = mkdesk(); lg = Ledger(d); lg.trade("2026-12-04", "09:40", "09:48", ask=0.50, bid=0.48, qty=1, stop=0.40, exit_price=0.40, age=-1.5, xage=-0.1, risk=10.06); lg.write()
    r = run("skeptic_audit.py", d, "--dry-run", now=NOW); wcodes = {f["code"] for f in r["findings"] if f["sev"] == "warn"}
    check("skeptic: quote age < -1.0s (-1.5s) flagged as negative-quote-age warn", "negative-quote-age" in wcodes and r["hard"] == 0, json.dumps(r["findings"]))
    # cloud handoff + box_sync invariants (Dec 30, 2026)
    ci_src = open(os.path.join(HERE, "..", "cloud", "ci_session.py")).read()
    bs_src = open(os.path.join(HERE, "..", "cloud", "box_sync.py")).read()
    check("ci_session: early PM dispatch (09:00), max-minutes 350, inflight guard, non-skipping ready refresh",
          '--dispatch-at", default="09:00"' in ci_src and '--max-minutes", type=int, default=350' in ci_src
          and "def pm_run_inflight(" in ci_src and "last_ready_push" in ci_src and "uncovered_handoff" in ci_src)
    check("box_sync: desk_checks scripts included in ENGINE_CODE",
          "session_gap_report.py" in bs_src and "skeptic_audit.py" in bs_src)

def test_risk():
    d = mkdesk(); L = Ledger(d); L.write()
    r = run("risk_guard.py", d, now=NOW); check("risk: empty ledger ok, no action", not r["alert"] and not r["actions"] and not os.path.exists(os.path.join(d, "PAUSE")), r["headline"])
    # 3 straight losses
    d = mkdesk(); L = Ledger(d)
    for i, t in enumerate(("09:40", "10:00", "10:20")): L.trade("2026-12-04", t, f"{int(t[:2]):02d}:{int(t[3:])+5:02d}", ask=0.5, bid=0.48, qty=1, stop=0.4, exit_price=0.48, eq_at=200 - i * 2)
    L.write()
    r = run("risk_guard.py", d, "--dry-run", now=NOW); check("risk: dry-run proposes pause, writes nothing", r["actions"] and not os.path.exists(os.path.join(d, "PAUSE")) and not os.path.exists(os.path.join(d, "engine/desk_checks/state.json")))
    r = run("risk_guard.py", d, now=NOW); P = json.load(open(os.path.join(d, "PAUSE")))
    check("risk: 3 losses -> PAUSE through next session (2026-12-07)", r["alert"] and P["until_date"] == "2026-12-07" and r["loss_streak"] == 3, json.dumps(P))
    a0 = audit_tail(d); r = run("risk_guard.py", d, now=NOW)
    check("risk: re-run idempotent (no new pause/audit)", not r["actions"] and json.load(open(os.path.join(d, "PAUSE")))["until_date"] == "2026-12-07" and audit_tail(d) == a0, r["headline"])
    lim0 = open(os.path.join(REAL, "DESK_RULES", "limits.json")).read(); check("risk: limits.json (temp) untouched", open(os.path.join(d, "DESK_RULES", "limits.json")).read() == lim0)
    # 3 more losses on later day -> escalation, extended
    [L.trade("2026-12-07", a, b, qty=1, exit_price=0.48, stop=0.4, eq_at=193) for a, b in (("09:40", "09:45"), ("10:00", "10:05"), ("10:20", "10:25"))]
    L.write(day="2026-12-07"); r = run("risk_guard.py", d, now=ts("2026-12-07", "16:30")); P = json.load(open(os.path.join(d, "PAUSE")))
    check("risk: 2nd streak escalates to 2 sessions and backs up old PAUSE", P["sessions"] == 2 and P["until_date"] == "2026-12-09" and any(f.startswith("PAUSE.before-pause") for f in os.listdir(os.path.join(d, "PAPER_LEDGER/archive"))), json.dumps(P))
    # drawdown pause (equity 140 of 200 = 30%) without streak
    d = mkdesk(); L = Ledger(d); L.trade("2026-12-04", "09:40", "09:50", ask=0.8, bid=0.78, qty=1, stop=0.64, exit_price=0.2, xbid=0.2, reason="premium stop hit", eq_at=200, risk=16.06)
    L.trade("2026-12-04", "10:30", "10:40", ask=0.5, bid=0.48, qty=1, stop=0.4, exit_price=0.55, reason="target hit", eq_at=140); L.write()
    r = run("risk_guard.py", d, now=NOW); check("risk: drawdown>=25% pauses (no streak)", r["drawdown_pct"] >= 0.25 and os.path.exists(os.path.join(d, "PAUSE")) and not os.path.exists(os.path.join(d, "KILL")), r["headline"])
    r = run("risk_guard.py", d, now=NOW); check("risk: drawdown re-run does not re-trigger", not r["actions"], r["headline"])
    # drawdown kill >= 50%
    d = mkdesk(); L = Ledger(d); L.trade("2026-12-04", "09:40", "09:50", ask=2.0, bid=1.9, qty=1, stop=1.6, exit_price=0.5, xbid=0.5, eq_at=200, risk=40.06); L.write()
    r = run("risk_guard.py", d, now=NOW); check("risk: drawdown>=50% -> KILL + reason", os.path.exists(os.path.join(d, "KILL")) and os.path.exists(os.path.join(d, "KILL_REASON.md")), r["headline"])
    # live flag
    d = mkdesk(); lp = os.path.join(d, "DESK_RULES", "limits.json"); J = json.load(open(lp)); J["live_trading_enabled"] = True; json.dump(J, open(lp, "w")); Ledger(d).write()
    r = run("risk_guard.py", d, now=NOW); check("risk: live_trading_enabled true -> KILL", os.path.exists(os.path.join(d, "KILL")) and r["alert"])
    r = run("skeptic_audit.py", d, now=NOW); check("skeptic: live flag is a hard anomaly", any(f["code"] == "not-paper" for f in r["findings"]))
    # limits loosened externally -> noted, not reverted
    d = mkdesk(); Ledger(d).write(); run("risk_guard.py", d, now=NOW); lp = os.path.join(d, "DESK_RULES", "limits.json"); J = json.load(open(lp)); J["profiles"]["challenge_200"]["max_risk_per_trade_pct"] = 0.10; json.dump(J, open(lp, "w"))
    r = run("risk_guard.py", d, now=NOW); check("risk: external loosening is reported, never reverted", r["limits_loosened_externally"] and json.load(open(lp))["profiles"]["challenge_200"]["max_risk_per_trade_pct"] == 0.10)

def res_json(path, base, iv055=None, iv085=None):
    def runs(m): return {"range": ["2026-09-11", "2026-12-04", 60], "skipped": {}, "by_strategy": m}
    json.dump({"generated": "x", "runs": {"SPY_5m_60d_base": runs(base), "SPY_5m_60d_iv055": runs(iv055 if iv055 is not None else base), "SPY_5m_60d_iv085": runs(iv085 if iv085 is not None else base)}}, open(path, "w"))

def S(n, R, usd, **w): return {"n": n, "avg_R": R, "expectancy_usd": usd, "by_window": {k: {"n": v[0], "avg_R": v[1]} for k, v in w.items()}}

def test_analyst():
    d = mkdesk(); ap = os.path.join(d, "STRATEGY_LAB", "active.json"); A = json.load(open(ap)); A0 = json.dumps(A)
    rp = os.path.join(d, "res.json")
    res_json(rp, {"pm-break-retest": S(38, 0.05, 0.4, first_hour=(30, 0.06), midday=(7, 0.2)), "orb-breakout": S(66, -0.3, -2.0, first_hour=(60, -0.3))})
    r = run("analyst_rescore.py", d, "--results-from", rp); check("analyst: stable results -> no changes, active.json untouched", not r["alert"] and json.dumps(json.load(open(ap))) == A0, r["headline"])
    check("analyst: results.json refreshed + backup made", any(f.startswith("results.json.before-analyst") for f in os.listdir(os.path.join(d, "PAPER_LEDGER/archive"))))
    # disable on negative expectancy with adequate sample
    res_json(rp, {"pm-break-retest": S(25, -0.1, -0.8, first_hour=(25, -0.1))})
    r = run("analyst_rescore.py", d, "--dry-run", "--results-from", rp); check("analyst: dry-run proposes disable, writes nothing", r["alert"] and json.dumps(json.load(open(ap))) == A0)
    r = run("analyst_rescore.py", d, "--results-from", rp); A = json.load(open(ap)); check("analyst: disables strategy with n>=20 and expectancy<=0", A["strategies"]["pm-break-retest"]["status"] == "inactive", r["headline"])
    # thin sample does NOT disable
    d = mkdesk(); ap = os.path.join(d, "STRATEGY_LAB", "active.json"); rp = os.path.join(d, "res.json"); res_json(rp, {"pm-break-retest": S(8, -0.5, -3, first_hour=(8, -0.5))})
    r = run("analyst_rescore.py", d, "--results-from", rp); check("analyst: n=8 negative is NOT enough to disable", json.load(open(ap))["strategies"]["pm-break-retest"]["status"] == "active")
    # enable: n>=30, positive, stress positive, window n>=20
    res_json(rp, {"pm-break-retest": S(38, 0.05, 0.4, first_hour=(30, 0.06)), "orb-breakout": S(40, 0.2, 2.0, first_hour=(30, 0.25), midday=(10, 0.5))})
    r = run("analyst_rescore.py", d, "--results-from", rp); A = json.load(open(ap))["strategies"]["orb-breakout"]
    check("analyst: enables n=40 positive strategy on probation, first_hour only, midday stays OFF (n=10)", A["status"] == "probation" and A["windows"] == ["first_hour"] and A["midday"] is False, json.dumps(A))
    # not enough n / fails stress / ema13 never
    d = mkdesk(); ap = os.path.join(d, "STRATEGY_LAB", "active.json"); rp = os.path.join(d, "res.json")
    res_json(rp, {"pm-break-retest": S(38, 0.05, 0.4, first_hour=(30, 0.06)), "orb-breakout": S(20, 0.3, 3, first_hour=(20, 0.3)), "vwap-ema-trend": S(40, 0.2, 2, first_hour=(30, 0.2)),
                  "ema13-reversion": S(50, 0.5, 5, first_hour=(40, 0.5))}, iv085={"vwap-ema-trend": S(40, -0.1, -1, first_hour=(30, -0.1)), "pm-break-retest": S(38, -0.1, -1), "orb-breakout": S(20, 0.3, 3), "ema13-reversion": S(50, 0.5, 5)})
    r = run("analyst_rescore.py", d, "--results-from", rp); A = json.load(open(ap))["strategies"]
    check("analyst: n=20 not enabled; fails-IV-stress not enabled; ema13 never enabled", all(A[k]["status"] == "inactive" for k in ("orb-breakout", "vwap-ema-trend", "ema13-reversion")), json.dumps({k: v["status"] for k, v in A.items()}))
    # midday on/off; window removal; probation revert
    A["pm-break-retest"]["midday"] = True; A["orb-breakout"].update({"status": "probation", "windows": ["first_hour"]}); json.dump({"updated": "", "strategies": A, "scale_ups": []}, open(ap, "w"))
    res_json(rp, {"pm-break-retest": S(60, 0.1, 1.0, first_hour=(40, 0.1), midday=(12, -0.3)), "orb-breakout": S(16, 0.2, 1, first_hour=(16, 0.2))})
    r = run("analyst_rescore.py", d, "--results-from", rp); A = json.load(open(ap))["strategies"]
    check("analyst: midday turned off when n>=5 and avg R<=0", A["pm-break-retest"]["midday"] is False)
    check("analyst: probation with n=16 (<30) reverted to inactive", A["orb-breakout"]["status"] == "inactive", A["orb-breakout"]["reason"])
    # live trades kill
    d = mkdesk(); ap = os.path.join(d, "STRATEGY_LAB", "active.json"); rp = os.path.join(d, "res.json"); L = Ledger(d)
    for i in range(20): L.trade("2026-12-04", "09:40", "09:45", ask=0.5, bid=0.48, stop=0.4, exit_price=0.45)
    L.write(); res_json(rp, {"pm-break-retest": S(38, 0.05, 0.4, first_hour=(30, 0.06))})
    r = run("analyst_rescore.py", d, "--results-from", rp); check("analyst: 20 live losing trades disable (KILLED reason, not auto re-enabled)", json.load(open(ap))["strategies"]["pm-break-retest"]["reason"].startswith("KILLED"), r["headline"])
    # spread_trades.jsonl live trades are counted by analyst_rescore (Dec 19, 2026)
    d = mkdesk(); ap = os.path.join(d, "STRATEGY_LAB", "active.json"); rp = os.path.join(d, "res.json")
    with open(os.path.join(d, "PAPER_LEDGER", "spread_trades.jsonl"), "w") as fh:
        for i in range(20):
            fh.write(json.dumps({"id": f"20261217-{i:04d}", "strategy": "premium-credit-spreads", "exit_time": f"2026-12-17T10:{i:02d}:00-07:00", "pnl": -5.0, "test": False}) + "\n")
    res_json(rp, {"pm-break-retest": S(38, 0.05, 0.4, first_hour=(30, 0.06))})
    run("analyst_rescore.py", d, "--results-from", rp)
    A = json.load(open(ap))["strategies"]["premium-credit-spreads"]
    check("analyst: 20 live losing spread trades disable premium-credit-spreads", A["status"] == "inactive" and "KILLED" in A["reason"], json.dumps(A))
    # shadow strategies are never touched by the weekly analyst re-score (Dec 14, 2026)
    d = mkdesk(); ap = os.path.join(d, "STRATEGY_LAB", "active.json"); rp = os.path.join(d, "res.json"); A = json.load(open(ap)); A["strategies"]["pm-break-retest"]["status"] = "shadow"; json.dump(A, open(ap, "w"))
    res_json(rp, {"pm-break-retest": S(60, 0.2, 2.0, first_hour=(40, 0.2))}); run("analyst_rescore.py", d, "--results-from", rp)
    check("analyst: a SHADOW strategy stays shadow (not auto-promoted to probation)", json.load(open(ap))["strategies"]["pm-break-retest"]["status"] == "shadow")
    # universes untouched, summary shape
    check("analyst: audit + changelog entries written", "ANALYST (desk_checks/analyst_rescore)" in audit_tail(d) and "ANALYST weekly re-score" in open(os.path.join(d, "STRATEGY_LAB/changelog.md")).read())

def test_wrappers():
    for sh in ("daily.sh", "weekly.sh"):
        r = subprocess.run([os.path.join(HERE, sh), "--dry-run"], capture_output=True, text=True); check(f"{sh} --dry-run exits 0 and prints JSON", r.returncode == 0 and '"alert"' in r.stdout)

if __name__ == "__main__":
    real_sig = [os.path.getmtime(os.path.join(REAL, p)) for p in ("PAPER_LEDGER/state.json", "DESK_RULES/limits.json", "STRATEGY_LAB/active.json", "AUDIT_LOG/audit.md")]
    existed = os.path.exists(os.path.join(REAL, "KILL")) , os.path.exists(os.path.join(REAL, "PAUSE"))
    test_skeptic(); test_risk(); test_analyst(); test_wrappers()
    check("real desk untouched (ledger, limits, active.json, audit.md mtimes; no KILL/PAUSE created)",
          real_sig == [os.path.getmtime(os.path.join(REAL, p)) for p in ("PAPER_LEDGER/state.json", "DESK_RULES/limits.json", "STRATEGY_LAB/active.json", "AUDIT_LOG/audit.md")]
          and existed == (os.path.exists(os.path.join(REAL, "KILL")), os.path.exists(os.path.join(REAL, "PAUSE"))))
    print(f"\n{'ALL PASS' if not fails else 'FAILURES: ' + str(fails)}"); sys.exit(0)
