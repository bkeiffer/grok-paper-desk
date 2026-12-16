"""Weekly strategy re-score (Friday after close, run by the runner). Kills strategies with negative expectancy over their
last 20 live paper trades or 2 straight losing weeks; promotes winners; re-runs the backtest on fresh data to find new
winners; rolls up loss-review tags; handles milestone scale-ups. Every change goes to STRATEGY_LAB/changelog.md."""
import json, os, subprocess, sys
from datetime import datetime, timedelta
import pandas as pd
from common import P, now_az, iso, jlines, load_limits, audit
import ledger

PY = sys.executable
def log(line):
    f = P("STRATEGY_LAB", "changelog.md"); new = not os.path.exists(f)
    with open(f, "a") as fh:
        if new: fh.write("# Strategy lab changelog\nEvery activation, kill, promotion and scale-up, with the reason.\n\n")
        fh.write(f"- {now_az():%Y-%m-%d %H:%M} AZ: {line}\n")

def main():
    L, prof = load_limits(); notes = []
    act = json.load(open(P("STRATEGY_LAB", "active.json")))
    rows = [r for r in jlines(ledger.CLOSED) if not r.get("test")]
    df = pd.DataFrame(rows)
    subprocess.run([PY, "backtest.py", "--write-results-only"], cwd=P("engine"), capture_output=True)
    fresh = json.load(open(P("STRATEGY_LAB", "results.json")))["runs"]
    base = fresh["SPY_5m_60d_base"]["by_strategy"]
    for name, cfg in act["strategies"].items():
        if cfg["status"] == "shadow": continue   # shadow = signals logged, no fills; only Renn flips it (see engine/README.md)
        live = df[df.strategy == name].sort_values("exit_time") if not df.empty else pd.DataFrame()
        last20 = live.tail(20)
        weeks = live.groupby(pd.to_datetime(live.exit_time, utc=True).dt.strftime("%G-W%V")).pnl.sum() if len(live) else pd.Series(dtype=float)
        bt = base.get(name)
        if cfg["status"] in ("active", "promoted", "probation"):
            if len(last20) >= 20 and last20.pnl.mean() < 0:
                cfg["status"] = "inactive"; cfg["reason"] = f"KILLED: last 20 live trades expectancy ${last20.pnl.mean():+.2f}"; log(f"{name} killed: {cfg['reason']}")
            elif len(weeks) >= 2 and (weeks.tail(2) < 0).all():
                cfg["status"] = "inactive"; cfg["reason"] = f"KILLED: 2 straight losing weeks ({', '.join(f'{k} ${v:+.2f}' for k, v in weeks.tail(2).items())})"; log(f"{name} killed: {cfg['reason']}")
            elif len(last20) >= 10 and last20.pnl.mean() > 0 and cfg["status"] != "promoted":
                cfg["status"] = "promoted"; cfg["reason"] = f"PROMOTED: last {len(last20)} live trades expectancy ${last20.pnl.mean():+.2f}"; log(f"{name} promoted: {cfg['reason']}")
        elif cfg["status"] == "inactive" and name != "ema13-reversion" and not str(cfg.get("reason", "")).startswith("KILLED") and bt and bt["n"] >= 15 and bt["expectancy_usd"] > 0:
            wins = [w for w, x in bt["by_window"].items() if x["n"] >= 5 and x["avg_R"] > 0 and w != "midday"]
            cfg.update({"status": "probation", "windows": wins, "reason": f"ACTIVATED on probation: fresh 60d backtest n={bt['n']}, ${bt['expectancy_usd']:+.2f}/trade"})
            log(f"{name} activated on probation: {cfg['reason']}")
        if bt and cfg["status"] != "inactive":
            mid = bt["by_window"].get("midday", {})
            want = bool(mid.get("n", 0) >= 5 and mid.get("avg_R", -1) > 0)
            if want != bool(cfg.get("midday")):
                cfg["midday"] = want; log(f"{name} midday (filtered) entries {'enabled' if want else 'disabled'}: backtest midday n={mid.get('n', 0)}, avg {mid.get('avg_R', 0):+.2f}R")
    # scale-ups
    eq = ledger.equity(ledger.load())
    for m in prof.get("scaling_milestones", []):
        if eq >= m["equity_at_least"]:
            for u, run in (("QQQ 0DTE", "QQQ_0DTE_5m_60d_at_1000"), ("SPY 1-2 DTE", "SPY_1DTE_5m_60d_at_1000")):
                if u.split()[0] not in " ".join(m["may_add"]) and u not in m["may_add"]: continue
                for name, cfg in act["strategies"].items():
                    r = fresh.get(run, {}).get("by_strategy", {}).get(name)
                    if cfg["status"] != "inactive" and r and r["n"] >= 15 and r["expectancy_usd"] > 0 and u not in cfg["universe"]:
                        cfg["universe"].append(u); log(f"SCALE-UP: {name} adds {u} at equity ${eq:,.2f} (milestone ${m['equity_at_least']:,.0f}); lab {run} n={r['n']}, ${r['expectancy_usd']:+.2f}/trade")
    tags = {}
    for x in jlines(P("LOSS_REVIEWS", "index.jsonl")):
        if not x.get("test") and x["date"] >= (now_az() - timedelta(days=7)).date().isoformat():
            for t in x["tags"]: tags[t] = tags.get(t, 0) + 1
    log(f"Weekly re-score done. Loss-review tags this week: {tags or 'none'}. Active: {[k for k, v in act['strategies'].items() if v['status'] != 'inactive']}")
    act["updated"] = iso(); json.dump(act, open(P("STRATEGY_LAB", "active.json"), "w"), indent=2)
    audit("Weekly strategy re-score complete; see STRATEGY_LAB/changelog.md.", "STRATEGY LAB")

if __name__ == "__main__": main()
