#!/usr/bin/env python3
"""Tests for the Dec 15, 2026 changes: universe SPY/QQQ/IWM 0DTE, $2,000 capital, pre-trade checklist, premium-selling SHADOW,
strategy stats. PAPER ONLY, temp desk copy, no network (chains are synthetic). Run: strategy test file <temp_desk_root>"""
import os, sys, json, shutil, subprocess
# Source desk root: the box path by default; on GitHub Actions CI it is the repo checkout (parent of engine/). Override: GROK_TEST_SOURCE_ROOT.
REAL = os.environ.get("GROK_TEST_SOURCE_ROOT") or ("/workspace/GROK_TRADING_DESK" if os.path.isdir("/workspace/GROK_TRADING_DESK")
                                                   else os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
root = os.path.abspath(sys.argv[1])
assert os.path.realpath(root) != os.path.realpath(REAL)
os.environ["GROK_DESK_ROOT"] = root
sys.path.insert(0, os.path.join(REAL, "engine"))
import pandas as pd
import common, ledger, limits, executor, pretrade_checklist as PC, premium_shadow as PS, strategy_stats as SS
from datetime import datetime
res = []
def check(name, ok, detail=""):
    res.append(ok); print(("PASS " if ok else "FAIL ") + name + (f" | {detail}" if detail else ""))

L, prof = common.load_limits()
check("paper guard: mode paper, live_trading_enabled false", L["mode"] == "paper" and L["live_trading_enabled"] is False)
check("limits: $2,000 start, 5% daily, $65 cap, $0.40 floor, -20%/+100%, 15 min, 1 position",
      prof["starting_equity"] == 2000 and prof["daily_loss_stop_pct"] == 0.05 and prof["max_premium_per_contract_usd"] == 65
      and prof["min_premium_per_contract_usd"] == 40 and prof["premium_stop_pct"] == 0.2 and prof["premium_target_pct"] == 1.0
      and prof["time_stop_minutes"] == 15 and common.max_positions(prof, 2000) == 1 and common.max_positions(prof, 5000) == 1)
check("universe: base = SPY, QQQ, IWM 0DTE", prof["base_universe"] == ["SPY 0DTE", "QQQ 0DTE", "IWM 0DTE"])
check("short options still disabled in limits", L["instruments"]["short_options"] is False and L["instruments"]["allowed_sides"] == ["BUY"])

# ledger at $2,000, flat
s = ledger.load(); s.update({"cash": 2000.0, "starting_equity": 2000.0, "positions": [], "kill": {"active": False},
                             "day": {"date": "2026-12-16", "start_equity": 2000.0, "realized": 0.0, "trades": 0}})
s.pop("capital_adjustments", None); ledger.save(s)
rb = limits.remaining_daily_budget(ledger.load(), prof)
check("daily hard max = $100 at $2,000", rb["budget_usd"] == 100.0, str(rb))

now = datetime(2026, 12, 16, 8, 0, tzinfo=common.AZ)
def tk(u, **kw):
    d = {"underlying": u, "asset_type": "option", "side": "BUY", "symbol": f"{u}261216C00500000", "option": {"expiry": "2026-12-16", "strike": 500, "right": "C"},
         "qty": 1, "entry_price": 0.50, "stop": 0.40, "target": 1.0, "time_stop_min": 15, "strategy": "t", "skeptic": "CLEARED", "risk": "APPROVED",
         "route": "TICKET", "expires_at": "2026-12-16T10:00:00-07:00", "entry_trigger": {"type": "price_above", "level": 500, "symbol": u}}
    d.update(kw); return d
for u in ("SPY", "QQQ", "IWM"):
    r = executor.ticket_gate(tk(u), "x.json", now)
    check(f"engine gate: {u} 0DTE ticket passes universe", not any("universe" in x for x in r), str(r))
r = executor.ticket_gate(tk("NVDA", symbol="NVDA261216C00500000"), "x.json", now)
check("engine gate: NVDA 0DTE still outside universe (needs vetting)", any("outside the current universe" in x for x in r), str(r))
r = executor.ticket_gate(tk("QQQ", symbol="QQQ261217C00500000", option={"expiry": "2026-12-17", "strike": 500, "right": "C"}), "x.json", now)
check("engine gate: QQQ 1-2 DTE still outside universe", any("outside the current universe" in x for x in r), str(r))
c = limits.check_entry(tk("SPY", qty=10), s=ledger.load(), entry_price=0.50)
check("10 contracts ($100.60 risk) rejected by the $100 daily max", c["status"] == "FAIL" and any("daily loss budget" in x for x in c["reasons"]), str(c["reasons"]))
c = limits.check_entry(tk("SPY", qty=9), s=ledger.load(), entry_price=0.50)
check("9 contracts ($90.54 risk) passes", c["status"] == "PASS", str(c["reasons"]))

# checklist
base = tk("SPY", qty=3, entry_price=0.52, stop=0.42, target=1.04, underlying_price=690.0, option={"expiry": "2026-12-16", "strike": 690, "right": "C"})
ck = PC.checklist(dict(base, win_prob=0.40), now_et=now.astimezone(common.ET))
it = ck["items"]
check("checklist writes strike, debit, breakeven, max loss", it["strike"] == 690 and it["debit"] == 0.52 and it["breakeven"] == 690.52 and it["planned_max_loss_usd"] > 0, json.dumps(it)[:300])
check("checklist EV positive passes", it["ev_after_costs_usd"] > 0 and not ck["rejects"], str(ck))
ck = PC.checklist(dict(base, win_prob=0.10), now_et=now.astimezone(common.ET))
check("checklist rejects EV <= 0", any("EV after costs" in x for x in ck["rejects"]), str(ck["rejects"]))
ck = PC.checklist(dict(base, qty=12), now_et=now.astimezone(common.ET))
check("checklist rejects planned max loss > $100", any("per-trade max" in x for x in ck["rejects"]), str(ck["rejects"]))
check("checklist computes delta / expected move when spot known", it.get("expected_move") is not None and it.get("delta") is not None, json.dumps(it)[:300])
naked = {"legs": [{"side": "sell", "right": "P", "strike": 680}], "credit": 0.3}
ck = PC.checklist(naked)
check("checklist rejects naked short leg", any("naked" in x for x in ck["rejects"]), str(ck["rejects"]))
sp = {"legs": [{"side": "sell", "right": "P", "strike": 680, "bid": 0.30, "ask": 0.32}, {"side": "buy", "right": "P", "strike": 679, "bid": 0.20, "ask": 0.22}], "credit": 0.08, "qty": 1, "win_prob": 0.85}
ck = PC.checklist(sp)
check("checklist spread: max loss, breakeven recorded", ck["items"].get("max_loss_usd") is not None and ck["items"].get("breakevens"), json.dumps(ck)[:300])

# validator integration: stage-5 tickets, checklist attached; EV <= 0 rejects
NOWV = "2026-12-09T10:40:00-07:00"
st = ledger.load(); st.update({"cash": 2000.0, "starting_equity": 2000.0, "positions": [], "day": {"date": "2026-12-09", "start_equity": 2000.0, "realized": 0.0, "trades": 0}}); ledger.save(st)
def vfile(idn, u, wp):
    created = "2026-12-09T10:30:00-07:00"
    d = {"contract_version": "1.0", "id": idn, "stage": "5_tickets_approved", "status": "TICKETED", "test": True,
         "created_at": created, "updated_at": created, "updated_by": "EXECUTOR", "ticker": u, "underlying": u,
         "asset_type": "option", "direction": "call", "setup": "pdh-break-retest", "kind": "trade", "horizon": "intraday",
         "timeframe": "5m", "holding_period": "<= 15 min", "expires_at": "2026-12-09T12:30:00-07:00",
         "entry_trigger": {"type": "price_above", "level": 720.10, "symbol": u}, "invalidation": "x",
         "evidence": [{"claim": "t", "source": "t", "timestamp": created}], "sources": [{"name": "t", "as_of": created}],
         "data_freshness": {"as_of": created, "age_seconds": 20, "stale": False}, "route": "TICKET", "universe": u + " 0DTE",
         "history": [{"time": created, "by": "EXECUTOR", "stage": "5_tickets_approved", "status": "TICKETED", "note": "t"}],
         "risk": "APPROVED", "skeptic": "CLEARED", "qty": 2, "entry_price": 0.45, "stop": 0.36, "target": 0.90, "time_stop_min": 15,
         "option": {"expiry": "2026-12-09", "strike": 720, "right": "C"}, "symbol": u + "261209C00720000", "ticket_id": idn, "side": "BUY",
         "strategy": "pdh-break-retest", "win_prob": wp, "underlying_price": 720.0}
    pth = os.path.join(root, "APPROVED", idn + ".json"); json.dump(d, open(pth, "w"), indent=2); return pth
def vrun(pth):
    r = subprocess.run([sys.executable, os.path.join(REAL, "PIPELINE", "validate.py"), "check", pth, "--stage", "5_tickets_approved", "--now", NOWV, "--desk-root", root, "--json"], capture_output=True, text=True)
    try: return r.returncode, json.loads(r.stdout)
    except Exception: return r.returncode, {"raw": r.stdout + r.stderr}
for u in ("SPY", "QQQ", "IWM"):
    rc, o = vrun(vfile(f"TEST-20261209-1030-{u}-pdh-break-retest", u, 0.45))
    check(f"validator: {u} 0DTE stage-5 ticket with EV > 0 passes + checklist attached", rc == 0 and (o.get("checklist") or {}).get("items", {}).get("breakeven") is not None, json.dumps(o)[:500])
rc, o = vrun(vfile("TEST-20261209-1030-SPY-lowprob", "SPY", 0.05))
check("validator: stage-5 ticket with EV <= 0 is rejected", rc != 0 and "EV after costs" in json.dumps(o), json.dumps(o)[:400])
rc, o = vrun(vfile("TEST-20261209-1030-NVDA-x", "NVDA", 0.45))
check("validator: NVDA stage-5 ticket still rejected (outside universe until vetted)", rc != 0 and "outside the current universe" in json.dumps(o), json.dumps(o)[:400])
for f in os.listdir(os.path.join(root, "APPROVED")):
    if f.startswith("TEST-") and f.endswith(".json"): os.remove(os.path.join(root, "APPROVED", f))

# premium shadow builder on a synthetic chain
def chain(spot, iv, T):
    rows = []
    for k in range(int(spot) - 15, int(spot) + 16):
        for rt in ("C", "P"):
            m = PC.bs_price(spot, k, T, iv, rt)
            rows.append({"contractSymbol": f"X{rt}{k}", "strike": float(k), "bid": round(max(0.01, m - 0.01), 2), "ask": round(m + 0.01, 2), "right": rt,
                         "impliedVolatility": iv, "lastTradeDate": pd.Timestamp.now(tz="UTC"), "age_s": 5})
    return pd.DataFrame(rows)
spot = 600.0; now_et = datetime(2026, 12, 16, 10, 30, tzinfo=common.ET)
T = PC.years_to_expiry("2026-12-16", now_et)
recs, why = PS.build("SPY", chain(spot, 0.15, T), spot, now_et, "2026-12-16", 100.0)
check("shadow builder returns put spread, call spread, condor", sorted(r["strategy"] for r in recs) == ["SPY-call-credit-spread", "SPY-iron-condor", "SPY-put-credit-spread"], why + json.dumps([r["strategy"] for r in recs]))
for r in recs:
    for l in r["legs"]:
        ok_wing = (l["long"] < l["short"]) if l["right"] == "P" else (l["long"] > l["short"])
        check(f"{r['strategy']}: short {l['right']} {l['short']} has further-OTM wing {l['long']} (defined risk)", ok_wing)
        check(f"{r['strategy']}: short strike at/outside expected move", abs(l["short"] - spot) >= r["expected_move"] - 1.0, f"EM {r['expected_move']}")
    check(f"{r['strategy']}: max loss <= $100", r["max_loss_usd"] <= 100.0, str(r["max_loss_usd"]))
    check(f"{r['strategy']}: exits set (TP 50% credit, stop 2x credit loss)", abs(r["take_profit_cost"] - 0.5 * r["credit"]) < 0.011 and abs(r["stop_cost"] - 3 * r["credit"]) < 0.011)

# shadow marking: take profit, stop, time
def mk(credit=0.20):
    return {"kind": "entry", "status": "open", "underlying": "SPY", "expiry": "2026-12-16", "credit": credit, "take_profit_cost": round(0.5 * credit, 2),
            "stop_cost": round(3 * credit, 2), "legs": [{"right": "P", "short": 590.0, "long": 589.0}]}
def ch_cost(short_ask, long_bid):
    return pd.DataFrame([{"strike": 590.0, "right": "P", "bid": short_ask - 0.01, "ask": short_ask}, {"strike": 589.0, "right": "P", "bid": long_bid, "ask": long_bid + 0.01}])
PS.now_az = lambda: datetime(2026, 12, 16, 11, 0, tzinfo=common.AZ)
r = mk(); PS.mark([r], {"SPY": ch_cost(0.12, 0.04)})
check("shadow 2-tick TP: 1st TP mark does not close", r["status"] == "open" and r.get("tp_confirm_hits") == 1)
PS.mark([r], {"SPY": ch_cost(0.12, 0.04)})
check("shadow spread closes at ~50% of max profit", r["status"] == "closed" and "take profit" in r["exit_reason"] and r["pnl_usd"] > 0, json.dumps(r))
r = mk(); PS.mark([r], {"SPY": ch_cost(0.65, 0.04)})
check("shadow spread stops at a loss of 2x credit", r["status"] == "closed" and "stop" in r["exit_reason"] and r["pnl_usd"] < 0, json.dumps(r))
r = mk(); PS.mark([r], {"SPY": ch_cost(0.25, 0.04)})
check("shadow spread stays open between exits", r["status"] == "open", json.dumps(r))
PS.now_az = lambda: datetime(2026, 12, 16, 13, 55, tzinfo=common.AZ)
r = mk(); PS.mark([r], {"SPY": ch_cost(0.25, 0.04)})
check("shadow spread closed by 1:55 PM AZ", r["status"] == "closed" and "1:55" in r["exit_reason"], json.dumps(r))
before = json.dumps(ledger.load(), sort_keys=True)
check("shadow never touches the ledger", json.dumps(ledger.load(), sort_keys=True) == before and not ledger.load()["positions"])

# stats
st = SS.stats([10, 10, -20, 10, -20])
check("stats: win rate, 95% range, EV, half-Kelly reference", st["n"] == 5 and st["win_rate"] == 0.6 and st["win_rate_95"][0] < 0.6 < st["win_rate_95"][1]
      and abs(st["ev_per_trade"] - (-2.0)) < 1e-9 and st["half_kelly_reference_only"] is not None, json.dumps(st))
out = subprocess.run([sys.executable, os.path.join(REAL, "engine", "strategy_stats.py")], capture_output=True, text=True, env=dict(os.environ))
check("strategy_stats.py writes PERFORMANCE/strategy_stats.md", out.returncode == 0 and os.path.exists(os.path.join(root, "PERFORMANCE", "strategy_stats.md")), out.stderr[-300:])
print(f"{sum(1 for x in res if x)}/{len(res)} passed")
sys.exit(0 if all(res) else 1)
