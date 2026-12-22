#!/usr/bin/env python3
"""Tests for PAPER multi-leg credit spreads (engine/spreads.py, Dec 15, 2026). Temp desk copy, no network (synthetic chains).
Run: test_spreads.py <temp_desk_root>"""
import os, sys, json, subprocess
# Source desk root: the box path by default; on GitHub Actions CI it is the repo checkout (parent of engine/). Override: GROK_TEST_SOURCE_ROOT.
REAL = os.environ.get("GROK_TEST_SOURCE_ROOT") or ("/workspace/GROK_TRADING_DESK" if os.path.isdir("/workspace/GROK_TRADING_DESK")
                                                   else os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
root = os.path.abspath(sys.argv[1]); assert os.path.realpath(root) != os.path.realpath(REAL)
os.environ["GROK_DESK_ROOT"] = root
sys.path.insert(0, os.path.join(REAL, "engine"))
import pandas as pd
from datetime import datetime, date
import common, ledger, limits, executor, spreads, reports, strategy_stats as SS
from common import ET
PY = sys.executable
res = []
def check(name, ok, detail=""):
    res.append(bool(ok)); print(("PASS " if ok else "FAIL ") + name + (f" | {detail}" if detail else ""))

L, prof = common.load_limits()
check("paper guard + general short-options switch still off", L["mode"] == "paper" and L["live_trading_enabled"] is False
      and L["instruments"]["short_options"] is False and L["instruments"]["allowed_sides"] == ["BUY"])
TODAY_ET = common.now_az().astimezone(ET).date()
EXP = "2026-12-16"; NOW = datetime(2026, 12, 16, 11, 0, tzinfo=ET)

def fresh_state(realized_today=0.0):
    s = ledger.load()
    s.update({"cash": 2000.0, "positions": [], "kill": {"active": False}, "busted": False, "goal_reached": False,
              "day": {"date": TODAY_ET.isoformat(), "start_equity": 2000.0, "realized": realized_today, "trades": 0}})
    return s

def chain(rows):
    return pd.DataFrame([{"right": r, "strike": k, "bid": b, "ask": a, "age_s": 5.0, "source": "test"} for r, k, b, a in rows])

def rec(legs, underlying="SPY", p_win=0.9, em=8.0, spot=600.0, strategy="SPY-put-credit-spread"):
    return {"strategy": strategy, "underlying": underlying, "expiry": EXP, "spot": spot, "expected_move": em, "p_win_est": p_win,
            "legs": legs, "ev_after_costs_usd": 4.0, "max_loss_usd": 67.12}
PCS = [{"right": "P", "short": 590, "long": 589, "short_bid": 0.55, "short_ask": 0.57, "long_bid": 0.20, "long_ask": 0.22}]
R = rec(PCS); LEGS = spreads.legs_of(R)
fee = L["fills"]["commission_per_contract_usd"]

# ---- guards
naked = [l for l in LEGS if l["side"] == "sell"]
s = fresh_state(); ck = spreads.check_entry(R, naked, 1, s, NOW)
check("naked short put rejected", ck["status"] == "FAIL" and any("naked" in x for x in ck["reasons"]), "; ".join(ck["reasons"][:2]))
bad_wing = [dict(LEGS[0]), dict(LEGS[1], strike=591.0)]
check("long wing on the wrong side rejected", any("does not cover" in x for x in spreads.coverage_problems(bad_wing)))
mixed = [dict(LEGS[0]), dict(LEGS[1], expiry="2026-12-17")]
check("legs on different expiries rejected", any("different expiries" in x for x in spreads.coverage_problems(mixed)))
wide = spreads.legs_of(rec([{"right": "P", "short": 590, "long": 585, "short_bid": 1.0, "short_ask": 1.02, "long_bid": 0.4, "long_ask": 0.42}]))
ck = spreads.check_entry(rec([{"right": "P", "short": 590, "long": 585, "short_bid": 1.0, "short_ask": 1.02, "long_bid": 0.4, "long_ask": 0.42}]), wide, 1, s, NOW)
check("max loss > $100 rejected", ck["status"] == "FAIL" and any("per-trade max" in x for x in ck["reasons"]), f"max loss {ck['max_loss_usd']}")
ck = spreads.check_entry(R, LEGS, 1, s, NOW)
check("good put credit spread passes all guards", ck["status"] == "PASS", "; ".join(ck["reasons"]))
check("max loss = (width - credit) x 100 + fees", abs(ck["max_loss_usd"] - round((1 - 0.33) * 100 + 2 * fee * 2, 2)) < 1e-6, str(ck["max_loss_usd"]))
s2 = fresh_state(realized_today=-50.0); ck = spreads.check_entry(R, LEGS, 1, s2, NOW)
check("daily budget: $50 lost today -> $67 max-loss spread rejected", ck["status"] == "FAIL" and any("remaining daily" in x for x in ck["reasons"]), "; ".join(ck["reasons"][:2]))
ck = spreads.check_entry(rec(PCS, p_win=0.80), LEGS, 1, s, NOW)
check("EV <= 0 after costs rejected", ck["status"] == "FAIL" and any("EV" in x for x in ck["reasons"]))
ck = spreads.check_entry(rec(PCS, em=12.0), LEGS, 1, s, NOW)
check("short strike inside the expected move rejected", ck["status"] == "FAIL" and any("expected move" in x for x in ck["reasons"]))
ck = spreads.check_entry(rec(PCS, underlying="NVDA"), LEGS, 1, s, NOW)
check("non-ETF (earnings risk) rejected", ck["status"] == "FAIL" and any("ETF" in x for x in ck["reasons"]))
ck = spreads.check_entry(R, LEGS, 1, s, datetime(2026, 12, 16, 9, 45, tzinfo=ET))
check("before 10:00 ET rejected", ck["status"] == "FAIL" and any("window" in x for x in ck["reasons"]))
check("ex-div window: Dec 18 2026 yes, Dec 16 no", spreads.exdiv_window(date(2026, 12, 18)) and not spreads.exdiv_window(date(2026, 12, 16)))
CCS = [{"right": "C", "short": 610, "long": 611, "short_bid": 0.55, "short_ask": 0.57, "long_bid": 0.20, "long_ask": 0.22}]
ck = spreads.check_entry(dict(rec(CCS, strategy="SPY-call-credit-spread"), expiry="2026-12-17"), [dict(l, expiry="2026-12-17") for l in spreads.legs_of(rec(CCS))], 1, s,
                         datetime(2026, 12, 17, 11, 0, tzinfo=ET))
check("short call in ex-div window rejected", any("ex-dividend" in x for x in ck["reasons"]))

# ---- open + MTM
s = fresh_state(); ledger.save(s)
p = spreads.open_spread(s, R, LEGS, 1, spreads.check_entry(R, LEGS, 1, s, NOW))
s = ledger.load()
check("open: cash += credit x 100 - fees", abs(s["cash"] - (2000 + 33 - fee * 2)) < 1e-6, f"cash {s['cash']}")
check("open: legs, credit, width, max loss, breakeven recorded", p["credit"] == 0.33 and p["width"] == 1.0 and p["breakevens"] == [589.67]
      and len(p["legs"]) == 2 and p["risk_usd"] == p["max_loss_usd"] and p["tp_cost"] == 0.16 and p["stop_cost"] == 0.99, json.dumps({k: p[k] for k in ("credit", "width", "breakevens", "tp_cost", "stop_cost")}))
check("MTM at entry = cost to close (shorts at ask, longs at bid)", abs(ledger.equity(s) - (2000 + 33 - 0.06 - 37)) < 1e-6, f"equity {ledger.equity(s):.2f}")
ck2 = spreads.check_entry(R, LEGS, 1, s, NOW)
check("second position (another spread) rejected", ck2["status"] == "FAIL" and any("open positions" in x for x in ck2["reasons"]))
tk = {"underlying": "SPY", "asset_type": "option", "side": "BUY", "symbol": "SPY261216C00600000", "option": {"expiry": EXP, "strike": 600, "right": "C"},
      "qty": 1, "stop": 0.40, "target": 1.0, "time_stop_min": 15, "strategy": "t"}
lc = limits.check_entry(tk, s, entry_price=0.50)
check("long option blocked while a spread is open (1 position shared)", lc["status"] == "FAIL", "; ".join(lc["reasons"][:2]))
spreads.CHAIN_FN = lambda sym, exp: chain([("P", 590, 0.38, 0.40), ("P", 589, 0.15, 0.17)])
spreads.SPOT_FN = lambda sym: 600.0
out = spreads.manage(s, datetime(2026, 12, 16, 11, 30, tzinfo=ET))
check("MTM update, no exit inside the bands", not out and s["positions"][0]["last_close_cost"] == 0.25 and abs(ledger.equity(s) - (2032.94 - 25)) < 1e-6)
spreads.CHAIN_FN = lambda sym, exp: chain([("P", 590, 0.15, 0.17), ("P", 589, 0.01, 0.02)])
out = spreads.manage(s, datetime(2026, 12, 16, 11, 45, tzinfo=ET))
check("2-tick TP: 1st valid TP mark does not close (tp_confirm_hits == 1)", not out and len(s["positions"]) == 1 and s["positions"][0].get("tp_confirm_hits") == 1)
out = spreads.manage(s, datetime(2026, 12, 16, 11, 46, tzinfo=ET))
tp_pnl = round((0.33 - 0.16) * 100 - 0.12, 2)
check("take profit at 50% of credit: whole spread closed", len(out) == 1 and "take profit" in out[0]["exit_reason"] and out[0]["pnl"] == tp_pnl and not s["positions"], f"pnl {out and out[0]['pnl']}")
check("closed P&L after fees reconciles to cash", abs(s["cash"] - (2000 + tp_pnl)) < 1e-6, f"cash {s['cash']}")

def reopen():
    s = ledger.load(); s["day"]["realized"] = 0.0; ledger.save(s)
    return s, spreads.open_spread(s, R, LEGS, 1, spreads.check_entry(R, LEGS, 1, fresh_state(), NOW))
s, p = reopen(); c0 = s["cash"]
spreads.CHAIN_FN = lambda sym, exp: chain([("P", 590, 1.05, 1.10), ("P", 589, 0.04, 0.05)])
out = spreads.manage(s, datetime(2026, 12, 16, 12, 0, tzinfo=ET))
check("stop at 2x credit loss (cost capped at width)", len(out) == 1 and out[0]["exit_reason"].startswith("stop") and out[0]["exit_cost"] == 1.0
      and out[0]["pnl"] == round(-0.67 * 100 - 0.12, 2) and -out[0]["pnl"] <= out[0]["max_loss_usd"] + 1e-9, f"{out and out[0]['pnl']}")
s, p = reopen()
spreads.CHAIN_FN = lambda sym, exp: chain([("P", 590, 0.38, 0.40), ("P", 589, 0.15, 0.17)])
out = spreads.manage(s, datetime(2026, 12, 16, 15, 51, tzinfo=ET))
check("time exit: closed by 15:50 ET (1:50 PM AZ)", len(out) == 1 and "end-of-day" in out[0]["exit_reason"])
s, p = reopen()
spreads.CHAIN_FN = lambda sym, exp: (_ for _ in ()).throw(RuntimeError("feed down"))
out = spreads.manage(s, datetime(2026, 12, 16, 12, 30, tzinfo=ET))
check("data error mid-day: no crash, no exit, last mark kept", out == [] and len(s["positions"]) == 1)
out = spreads.manage(s, datetime(2026, 12, 16, 15, 52, tzinfo=ET))
check("data error at the close: still flattened at the last mark", len(out) == 1 and "last mark" in out[0]["exit_reason"])
s, p = reopen()
spreads.CHAIN_FN = lambda sym, exp: chain([("P", 590, 0.38, 0.40), ("P", 589, 0.15, 0.17)])
executor.flatten(s, "KILL SWITCH: test"); ledger.save(s)
check("kill switch flatten closes the spread", not s["positions"] and "KILL" in common.jlines(spreads.TRADES)[-1]["exit_reason"])
s, p = reopen()
s2 = executor.manage(allow_closed=True)
check("executor.manage routes spreads (closed market -> spread flattened, no crash)", not s2["positions"], f"open {len(s2['positions'])}")

# ---- try_enter (active gate)
s = ledger.load(); s["day"]["realized"] = 0.0; ledger.save(s)
ap = os.path.join(root, "STRATEGY_LAB", "active.json"); A = json.load(open(ap)); A["strategies"]["premium-credit-spreads"]["status"] = "shadow"; json.dump(A, open(ap, "w"))
check("try_enter does nothing while status is shadow", spreads.try_enter([R], {"SPY": None}, log=lambda m: None, now=NOW) is None and not ledger.load()["positions"])
ap = os.path.join(root, "STRATEGY_LAB", "active.json"); A = json.load(open(ap)); A["strategies"]["premium-credit-spreads"]["status"] = "active"; json.dump(A, open(ap, "w"))
spreads.CHAIN_FN = lambda sym, exp: chain([("P", 590, 0.55, 0.57), ("P", 589, 0.20, 0.22)])
pp = spreads.try_enter([R], {"SPY": chain([("P", 590, 0.55, 0.57), ("P", 589, 0.20, 0.22)])}, log=lambda m: None, now=NOW)
check("try_enter opens one paper spread when active (qty sized to <= $100 max loss)", pp is not None and pp["qty"] == 1 and len(ledger.load()["positions"]) == 1)
check("try_enter refuses a second one (no stacking / rolling)", spreads.try_enter([R], {}, log=lambda m: None, now=NOW) is None and len(ledger.load()["positions"]) == 1)
IC = PCS + CCS
s = ledger.load()
spreads.CHAIN_FN = lambda sym, exp: chain([("P", 590, 0.38, 0.40), ("P", 589, 0.15, 0.17)])
spreads.manage(s, datetime(2026, 12, 16, 15, 53, tzinfo=ET)); ledger.save(s)
icl = spreads.legs_of(rec(IC, strategy="SPY-iron-condor"))
ck = spreads.check_entry(rec(IC, p_win=0.95, strategy="SPY-iron-condor"), icl, 1, ledger.load(), NOW)
check("iron condor: 4 legs, both sides covered, width = one side", not spreads.coverage_problems(icl) and ck["width"] == 1.0 and abs(ck["credit"] - 0.66) < 1e-9, "; ".join(ck["reasons"]))
s = ledger.load(); pic = spreads.open_spread(s, rec(IC, strategy="SPY-iron-condor"), icl, 1, ck)
spreads.CHAIN_FN = lambda sym, exp: chain([("P", 590, 0.15, 0.17), ("P", 589, 0.01, 0.02), ("C", 610, 0.10, 0.12), ("C", 611, 0.01, 0.02)])
out = spreads.manage(s, datetime(2026, 12, 16, 13, 0, tzinfo=ET))
out = out or spreads.manage(s, datetime(2026, 12, 16, 13, 1, tzinfo=ET)); ledger.save(s)
check("iron condor TP closes all 4 legs together", len(out) == 1 and "take profit" in out[0]["exit_reason"] and len(out[0]["exit_legs"]) == 4, f"{out and out[0]['exit_reason']}")
A["strategies"]["premium-credit-spreads"]["status"] = "shadow"; json.dump(A, open(ap, "w"))

# ---- reconciliation: SKEPTIC, RISK guard, reports, stats
# Test-clock fix (Dec 22, 2026): spread exits are stamped with the real wall clock (spreads.close_spread uses iso()), while the
# simulated session is Dec 16 midday. Run after 1:55 PM AZ, SKEPTIC flagged those test exits as flatten-late. Re-stamp the temp
# desk's test spread exits to the simulated exit time (13:01 ET) so the check does not depend on the hour the suite runs.
_sim_exit = datetime(TODAY_ET.year, TODAY_ET.month, TODAY_ET.day, 13, 1, tzinfo=ET).astimezone(common.AZ).isoformat(timespec="seconds")
for _fn, _key in (("spread_trades.jsonl", "exit_time"), ("spread_fills.jsonl", "time")):
    _fp = os.path.join(root, "PAPER_LEDGER", _fn)
    if os.path.exists(_fp):
        _rows = [json.loads(l) for l in open(_fp) if l.strip()]
        for _r in _rows:
            if _fn == "spread_trades.jsonl" or _r.get("side") == "CLOSE": _r[_key] = _sim_exit
        open(_fp, "w").write("".join(json.dumps(_r) + "\n" for _r in _rows))
reports.status()
r = subprocess.run([PY, os.path.join(REAL, "engine", "desk_checks", "skeptic_audit.py"), "--desk-root", root, "--date", TODAY_ET.isoformat(), "--no-kill"], capture_output=True, text=True)
try: sk = json.loads(r.stdout)
except Exception: sk = {"hard": -1, "findings": [r.stderr[-400:]]}
hard = [f for f in sk.get("findings", []) if isinstance(f, dict) and f.get("sev") == "hard"]
check("SKEPTIC reconciles spread cash flows: 0 hard findings (no false KILL)", sk.get("hard") == 0, json.dumps(hard)[:600] if hard else "")
check("SKEPTIC created no KILL file", not os.path.exists(os.path.join(root, "KILL")))
st = ledger.load(); eq = ledger.equity(st); sj = json.load(open(os.path.join(root, "PERFORMANCE", "status.json")))
import csv
last = list(csv.DictReader(open(os.path.join(root, "PAPER_LEDGER", "equity_log.csv"))))[-1]
check("status.json and equity_log match the ledger", abs(sj["equity"] - eq) < 0.01 and abs(float(last["equity"]) - eq) < 0.01, f"{sj['equity']} {last['equity']} {eq:.2f}")
closed_sp = [c for c in common.jlines(spreads.TRADES)]
check("closed spread records have P&L after fees and legs", all("pnl" in c and "fees_total" in c and c.get("legs") for c in closed_sp), f"n={len(closed_sp)}")
check("realized_total = long closed + spread closed", abs(st["realized_total"] - round(sum(c["pnl"] for c in common.jlines(ledger.CLOSED)) + sum(c["pnl"] for c in closed_sp), 2)) < 0.02)
r = subprocess.run([PY, os.path.join(REAL, "engine", "desk_checks", "risk_guard.py"), "--desk-root", root, "--dry-run"], capture_output=True, text=True)
check("RISK guard runs with spread trades (dry run)", r.returncode == 0, r.stderr[-300:])
check("reports include spread trades", any(x.get("strategy") == "premium-credit-spreads" for x in reports._closed()))
SS.main(); sj2 = json.load(open(os.path.join(root, "PERFORMANCE", "strategy_stats.json")))
check("strategy_stats has paper spread groups", any(k.startswith("paper: premium-credit-spreads/") for k in sj2["strategies"]), str(list(sj2["strategies"]))[:200])
# ---- Dec 20, 2026 operational audit tests: inverted/crossed/stale quotes, spread loss review, SKEPTIC spread counts & warnings
s_inv = fresh_state()
inv_legs = spreads.legs_of(rec([{"right": "P", "short": 714, "long": 713, "short_bid": 0.19, "short_ask": 0.20, "long_bid": 0.21, "long_ask": 0.22}]))
check("quote_problems catches inverted vertical (Dec 17 20261217-0005 replay)", any("inverted" in x for x in spreads.quote_problems(inv_legs)))
cross_legs = spreads.legs_of(rec([{"right": "P", "short": 590, "long": 589, "short_bid": 0.58, "short_ask": 0.55, "long_bid": 0.20, "long_ask": 0.22}]))
check("check_entry rejects crossed leg quote (bid > ask)", spreads.check_entry(R, cross_legs, 1, s_inv, NOW)["status"] == "FAIL")
stale_legs = [dict(LEGS[0], age_s=950.0), dict(LEGS[1], age_s=10.0)]
check("quote_problems catches stale leg quote (>900s)", any("stale" in x for x in spreads.quote_problems(stale_legs)))

# mark() returns None on inverted vertical quote so spread does NOT false-TP at 0.00
p_inv = {"id": "TEST-INV", "asset_type": "spread", "underlying": "SPY", "expiry": EXP, "width": 1.0, "legs": LEGS}
spreads.CHAIN_FN = lambda sym, exp: chain([("P", 590, 0.19, 0.20), ("P", 589, 0.21, 0.22)])
mc, _ = spreads.mark(p_inv)
check("mark() rejects inverted vertical quote (no false 0.00 exit)", mc is None, str(mc))
spreads.CHAIN_FN = lambda sym, exp: pd.DataFrame([{"right": "P", "strike": 590, "bid": 0.10, "ask": 0.12, "age_s": 950.0, "source": "test"}, {"right": "P", "strike": 589, "bid": 0.02, "ask": 0.03, "age_s": 5.0, "source": "test"}])
mc_stale, _ = spreads.mark(p_inv)
check("mark() rejects stale leg quote (>900s)", mc_stale is None, str(mc_stale))

# losing spread close writes LOSS_REVIEWS/<date>_<id>.md and index.jsonl
lr_dir = os.path.join(root, "LOSS_REVIEWS")
lr_files = [f for f in os.listdir(lr_dir) if f.endswith(".md")]
lr_idx = common.jlines(os.path.join(lr_dir, "index.jsonl"))
check("losing spread closes automatically write LOSS_REVIEWS/*.md + index.jsonl",
      len(lr_files) >= 1 and any(x.get("strategy") == "premium-credit-spreads" for x in lr_idx), f"files={lr_files}")

# SKEPTIC counts spread entries/exits and warns on inverted vertical exit (works on weekends too via weekday date 2026-12-16)
import copy
sk_fills = common.jlines(spreads.FILLS); sk_trades = common.jlines(spreads.TRADES)
if sk_trades:
    t0 = copy.deepcopy(sk_trades[0]); t0["id"] = "20261216-9999"; t0["entry_time"] = "2026-12-16T10:15:00-07:00"; t0["exit_time"] = "2026-12-16T10:20:00-07:00"
    t0["exit_legs"] = [{"side": "sell", "right": "P", "strike": 590.0, "expiry": "2026-12-16", "bid": 0.19, "ask": 0.20, "age_s": 1.0, "source": "test"},
                       {"side": "buy", "right": "P", "strike": 589.0, "expiry": "2026-12-16", "bid": 0.21, "ask": 0.22, "age_s": 1.0, "source": "test"}]
    t0["exit_cost"] = 0.0; t0["pnl"] = round(t0["credit"] * 100 * t0["qty"] - t0.get("fees_total", 0), 2)
    common.jappend(spreads.FILLS, {"time": "2026-12-16T10:15:00-07:00", "side": "OPEN", "position_id": t0["id"], "symbol": t0["symbol"], "qty": t0["qty"], "credit": t0["credit"], "fees": 0.06, "legs": t0["legs"], "strategy": spreads.STRATEGY, "test": False})
    common.jappend(spreads.FILLS, {"time": "2026-12-16T10:20:00-07:00", "side": "CLOSE", "position_id": t0["id"], "symbol": t0["symbol"], "qty": t0["qty"], "cost": 0.0, "fees": 0.06, "legs": t0["exit_legs"], "strategy": spreads.STRATEGY, "test": False})
    common.jappend(spreads.TRADES, t0)
r_sk16 = subprocess.run([PY, os.path.join(REAL, "engine", "desk_checks", "skeptic_audit.py"), "--desk-root", root, "--date", "2026-12-16", "--dry-run", "--no-kill"], capture_output=True, text=True)
sk16 = json.loads(r_sk16.stdout)
check("SKEPTIC counts spread entries/exits and flags inverted vertical quote",
      sk16.get("spread_entries", 0) >= 1 and sk16.get("spread_exits", 0) >= 1 and any(f.get("code") == "spread-inverted-quote" for f in sk16.get("findings", [])),
      f"sp_entries={sk16.get('spread_entries')} sp_exits={sk16.get('spread_exits')} codes={[f.get('code') for f in sk16.get('findings', [])]}")


# ---- Dec 20, 2026 safeguards: 2-tick take-profit confirmation (stop + 1:50 PM AZ flatten stay immediate)
TP_CH = lambda sym, exp: chain([("P", 590, 0.15, 0.17), ("P", 589, 0.01, 0.02)])      # cost 0.16 <= tp 0.16
MID_CH = lambda sym, exp: chain([("P", 590, 0.38, 0.40), ("P", 589, 0.15, 0.17)])     # cost 0.25 (between TP and stop)
STOP_CH = lambda sym, exp: chain([("P", 590, 1.05, 1.10), ("P", 589, 0.04, 0.05)])    # cost capped at width 1.00 >= stop 0.99
INV_CH = lambda sym, exp: chain([("P", 590, 0.19, 0.20), ("P", 589, 0.21, 0.22)])     # inverted vertical (Dec 17 replay)
STALE_CH = lambda sym, exp: pd.DataFrame([{"right": "P", "strike": 590, "bid": 0.15, "ask": 0.17, "age_s": 950.0, "source": "test"},
                                         {"right": "P", "strike": 589, "bid": 0.01, "ask": 0.02, "age_s": 5.0, "source": "test"}])
T = lambda hh, mm: datetime(2026, 12, 16, hh, mm, tzinfo=ET)
spreads.SPOT_FN = lambda sym: 600.0

s, p = reopen(); spreads.CHAIN_FN = TP_CH
check("new spread starts with tp_confirm_hits == 0", p.get("tp_confirm_hits") == 0, str(p.get("tp_confirm_hits")))
out = spreads.manage(s, T(11, 0))
check("2-tick TP: 1st valid TP mark does NOT close; tp_confirm_hits == 1", not out and len(s["positions"]) == 1 and s["positions"][0]["tp_confirm_hits"] == 1)
ledger.save(s); s = ledger.load()
check("2-tick TP: tp_confirm_hits persists across a state save/reload (AM->PM handoff)", s["positions"][0].get("tp_confirm_hits") == 1)
spreads.CHAIN_FN = MID_CH
out = spreads.manage(s, T(11, 1))
check("2-tick TP: valid mark above TP resets tp_confirm_hits to 0", not out and s["positions"][0]["tp_confirm_hits"] == 0, str(s["positions"][0].get("tp_confirm_hits")))
spreads.CHAIN_FN = TP_CH
out = spreads.manage(s, T(11, 2))
check("2-tick TP: after reset, next TP mark is again only 1/2 (not closed)", not out and len(s["positions"]) == 1 and s["positions"][0]["tp_confirm_hits"] == 1)
spreads.CHAIN_FN = INV_CH
out = spreads.manage(s, T(11, 3))
check("2-tick TP: inverted quote is not a valid mark -> no TP, streak reset to 0", not out and len(s["positions"]) == 1 and s["positions"][0]["tp_confirm_hits"] == 0)
spreads.CHAIN_FN = TP_CH
out = spreads.manage(s, T(11, 4))
check("2-tick TP: TP mark after a bad quote counts as 1/2 only", not out and s["positions"][0]["tp_confirm_hits"] == 1)
spreads.CHAIN_FN = STALE_CH
out = spreads.manage(s, T(11, 5))
check("2-tick TP: stale quote (>900s) does not confirm TP, streak reset to 0", not out and len(s["positions"]) == 1 and s["positions"][0]["tp_confirm_hits"] == 0)
spreads.CHAIN_FN = TP_CH
out1 = spreads.manage(s, T(11, 6)); out = spreads.manage(s, T(11, 7))
check("2-tick TP: 2nd consecutive valid TP mark DOES close with expected P&L", not out1 and len(out) == 1 and "take profit" in out[0]["exit_reason"]
      and "confirmed on 2 consecutive" in out[0]["exit_reason"] and out[0]["pnl"] == tp_pnl and not s["positions"], f"pnl {out and out[0]['pnl']}")

# bad quote alone never triggers TP
s, p = reopen(); spreads.CHAIN_FN = INV_CH
out = spreads.manage(s, T(11, 10)); out2 = spreads.manage(s, T(11, 11))
check("bad/inverted quote never triggers TP (even twice in a row)", not out and not out2 and len(s["positions"]) == 1)
spreads.CHAIN_FN = MID_CH; spreads.manage(s, T(15, 52)); ledger.save(s)   # flatten the leftover test spread

# stop immediate: 1 TP hit, then stop on the very next valid mark
s, p = reopen(); spreads.CHAIN_FN = TP_CH
spreads.manage(s, T(11, 20)); spreads.CHAIN_FN = STOP_CH
out = spreads.manage(s, T(11, 21))
check("2x stop-loss still closes IMMEDIATELY on 1 valid mark", len(out) == 1 and out[0]["exit_reason"].startswith("stop") and not s["positions"])

# flatten immediate: 1 TP hit, then 1:50 PM AZ close on the next mark
s, p = reopen(); spreads.CHAIN_FN = TP_CH
out1 = spreads.manage(s, T(15, 49))
out = spreads.manage(s, T(15, 50))
check("1:50 PM AZ flatten still closes IMMEDIATELY on 1 valid mark (even with TP 1/2 pending)", not out1 and len(out) == 1 and "end-of-day" in out[0]["exit_reason"] and not s["positions"])
s, p = reopen(); spreads.CHAIN_FN = TP_CH
out1 = spreads.manage(s, T(15, 49)); spreads.CHAIN_FN = lambda sym, exp: (_ for _ in ()).throw(RuntimeError("feed down"))
out = spreads.manage(s, T(15, 51))
check("1:50 PM AZ flatten still closes with no live quote (last mark)", not out1 and len(out) == 1 and "end-of-day" in out[0]["exit_reason"])

# ---- shadow mirrors the same 2-tick rule
import premium_shadow as PS
PS.now_az = lambda: datetime(2026, 12, 16, 11, 0, tzinfo=common.AZ)
def mk_sh(credit=0.20):
    return {"kind": "entry", "status": "open", "underlying": "SPY", "expiry": "2026-12-16", "credit": credit, "take_profit_cost": round(0.5 * credit, 2),
            "stop_cost": round(3 * credit, 2), "legs": [{"right": "P", "short": 590.0, "long": 589.0}]}
def sh_cost(short_ask, long_bid):
    return pd.DataFrame([{"strike": 590.0, "right": "P", "bid": short_ask - 0.01, "ask": short_ask}, {"strike": 589.0, "right": "P", "bid": long_bid, "ask": long_bid + 0.01}])
SH_TP, SH_MID, SH_STOP = sh_cost(0.12, 0.04), sh_cost(0.25, 0.04), sh_cost(0.65, 0.04)
SH_INV = pd.DataFrame([{"strike": 590.0, "right": "P", "bid": 0.19, "ask": 0.20}, {"strike": 589.0, "right": "P", "bid": 0.21, "ask": 0.22}])
r = mk_sh(); PS.mark([r], {"SPY": SH_TP})
check("shadow 2-tick TP: 1st valid TP mark does NOT close; tp_confirm_hits == 1", r["status"] == "open" and r.get("tp_confirm_hits") == 1, json.dumps(r))
PS.mark([r], {"SPY": SH_MID})
check("shadow 2-tick TP: valid mark above TP resets to 0", r["status"] == "open" and r.get("tp_confirm_hits") == 0)
PS.mark([r], {"SPY": SH_TP}); PS.mark([r], {"SPY": SH_INV})
check("shadow 2-tick TP: inverted quote resets streak to 0, no close", r["status"] == "open" and r.get("tp_confirm_hits") == 0)
PS.mark([r], {"SPY": SH_TP}); PS.mark([r], {})
check("shadow 2-tick TP: missing chain resets streak to 0", r["status"] == "open" and r.get("tp_confirm_hits") == 0)
PS.mark([r], {"SPY": SH_TP}); PS.mark([r], {"SPY": SH_TP})
check("shadow 2-tick TP: 2nd consecutive valid TP mark closes", r["status"] == "closed" and "take profit" in r["exit_reason"] and r["pnl_usd"] > 0, json.dumps(r))
r = mk_sh(); PS.mark([r], {"SPY": SH_TP}); PS.mark([r], {"SPY": SH_STOP})
check("shadow stop still immediate on 1 valid mark", r["status"] == "closed" and "stop" in r["exit_reason"])
PS.now_az = lambda: datetime(2026, 12, 16, 13, 55, tzinfo=common.AZ)
r = mk_sh(); PS.mark([r], {"SPY": SH_TP})
check("shadow 1:55 PM AZ close still immediate on 1 valid mark (even at TP)", r["status"] == "closed" and "1:55" in r["exit_reason"], json.dumps(r))

print(f"\n{sum(res)}/{len(res)} passed")
sys.exit(0 if all(res) else 1)
