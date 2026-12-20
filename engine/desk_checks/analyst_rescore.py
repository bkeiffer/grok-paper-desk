#!/usr/bin/env python3
"""ANALYST weekly re-score. PAPER ONLY.
Sizing (since Dec 8, 2026, Renn): backtest.py sizes with the DAILY LOSS BUDGET rule (5% of day-start equity, reduced by the day's net
losses, gains never raise it; starting equity from limits.json ($2,000)), so the fresh results it writes follow the live engine's sizing.
Re-runs the strategy lab backtest on fresh data (engine/backtest.py, same model/limits as
--write-results-only), backs up and refreshes STRATEGY_LAB/results.json, then updates STRATEGY_LAB/active.json by fixed rules:
  DISABLE  an enabled strategy when base 60d expectancy <= 0 (or avg R <= 0) with n >= min_n_disable, or its last >=20 LIVE paper trades average <= 0.
  ENABLE   a disabled strategy only when n >= min_n_enable AND expectancy > 0 AND avg R >= min_avg_R_enable under the current limits,
           and (optionally) it is also positive in both IV-stress runs. Enabled as 'probation'. Never ema13-reversion, never a strategy KILLED on live results.
  WINDOWS  a window is dropped at n >= 10 with avg R <= 0; added (first_hour/last_hour only) at n >= 20 with avg R > 0.
  MIDDAY   flag turns on only at n >= 30 and avg R > 0, off at n >= 5 and avg R <= 0. The runner still requires 1.5x RVOL or a catalyst for every midday entry.
  PROBATION entries (e.g. from engine/rescore.py at n >= 15) are reverted to inactive if the sample is below min_n_enable.
Universes / scale-ups are never changed here. Usage: analyst_rescore.py [--dry-run] [--results-from FILE]. Always exits 0; prints one JSON summary."""
import os, sys, json, subprocess
from datetime import datetime, timedelta
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lib

PY = "/home/box/trading-desk/yfinance/.venv/bin/python"

def fresh_results(ctx, path):
    if path: return json.load(open(path)), f"file {path}"
    engine = os.path.join(lib.REAL_DESK, "engine")   # backtest.py reads the real limits.json; run WITHOUT write flags (prints JSON only)
    r = subprocess.run([PY if os.path.exists(PY) else sys.executable, "backtest.py"], cwd=engine, capture_output=True, text=True, timeout=1500)
    out = r.stdout; i = out.find("{")
    if r.returncode != 0 or i < 0: raise RuntimeError(f"backtest.py failed rc={r.returncode}: {(r.stderr or out)[-300:]}")
    return json.loads(out[i:]), "backtest.py (fresh run)"

def main():
    ap = lib.common_args("ANALYST weekly re-score"); ap.add_argument("--results-from", default=None, help="use this results JSON instead of running backtest.py (tests)")
    a = ap.parse_args(); ctx = lib.Ctx(a.desk_root, a.now, a.dry_run, "ANALYST (desk_checks/analyst_rescore)")
    C = lib.config(ctx, "analyst"); L, prof = lib.limits(ctx)
    if not lib.paper_ok(L): return lib.finish(ctx, "analyst_rescore", {"alert": True, "changes": [], "headline": "ANALYST: refused, limits.json is not paper-only"})
    act_path = ctx.P("STRATEGY_LAB", "active.json"); act = lib.jload(act_path)
    if not act: return lib.finish(ctx, "analyst_rescore", {"alert": True, "changes": [], "headline": "ANALYST: STRATEGY_LAB/active.json missing/unreadable; no changes"})
    try: res, src = fresh_results(ctx, a.results_from)
    except Exception as e: return lib.finish(ctx, "analyst_rescore", {"alert": True, "changes": [], "headline": f"ANALYST: re-score failed, no changes ({str(e)[:160]})"}, f"Weekly re-score FAILED, nothing changed: {str(e)[:300]}")
    runs = res.get("runs", {}); base = (runs.get("SPY_5m_60d_base") or {}).get("by_strategy")
    if not base: return lib.finish(ctx, "analyst_rescore", {"alert": True, "changes": [], "headline": "ANALYST: results missing SPY_5m_60d_base; no changes"})
    rng = (runs["SPY_5m_60d_base"].get("range") or [None, None])[1]
    if rng and not a.results_from and (ctx.now.date() - datetime.fromisoformat(rng).date()).days > C["stale_results_max_age_days"] + 3:
        return lib.finish(ctx, "analyst_rescore", {"alert": True, "changes": [], "headline": f"ANALYST: data ends {rng}, too stale; no changes"})
    stress = [(runs.get(k) or {}).get("by_strategy") or {} for k in ("SPY_5m_60d_iv055", "SPY_5m_60d_iv085")]
    live_rows = [c for fn in ("closed_trades.jsonl", "spread_trades.jsonl")
                 for c in lib.jlines(ctx.P("PAPER_LEDGER", fn))
                 if "_corrupt_line" not in c and not c.get("test") and c.get("exit_time")]
    live_rows.sort(key=lambda c: c["exit_time"])
    changes, decisions = [], {}
    enabled = lambda c: c["status"] in ("active", "promoted", "probation")
    def desc(bt): return "no trades" if not bt else f"n={bt['n']}, {bt['avg_R']:+.3f}R, ${bt['expectancy_usd']:+.2f}/trade"

    for name, cfg in act["strategies"].items():
        bt = base.get(name); live = [c for c in live_rows if c["strategy"] == name][-20:]
        live_mean = sum(c["pnl"] for c in live) / len(live) if live else None
        was = cfg["status"]; d = {"status_before": was, "backtest": desc(bt), "live_last20": f"n={len(live)}, ${live_mean:+.2f}" if live else "n=0"}
        if enabled(cfg):
            why = None
            if bt and bt["n"] >= C["min_n_disable"] and (bt["expectancy_usd"] <= 0 or bt["avg_R"] <= 0): why = f"DISABLED by analyst: {desc(bt)} on 60d 5m base (n >= {C['min_n_disable']}, expectancy <= 0)"
            elif len(live) >= C["live_min_n_disable"] and live_mean <= 0: why = f"KILLED (analyst): last {len(live)} live paper trades expectancy ${live_mean:+.2f}"
            elif was == "probation" and C["revert_probation_below_min_n"] and (not bt or bt["n"] < C["min_n_enable"]): why = f"REVERTED by analyst: probation needs n >= {C['min_n_enable']}, have {desc(bt)}"
            if why: cfg["status"] = "inactive"; cfg["reason"] = why; cfg["midday"] = False; changes.append(f"{name}: {was} -> inactive ({why})")
        elif name not in C["never_enable"] and cfg["status"] != "shadow" and not str(cfg.get("reason", "")).startswith("KILLED") and bt:
            ok_n = bt["n"] >= C["min_n_enable"]; ok_e = bt["expectancy_usd"] > 0 and bt["avg_R"] >= C["min_avg_R_enable"]
            ok_s = True
            if C["require_iv_stress_positive"]: ok_s = all((s.get(name) or {}).get("expectancy_usd", -1) > 0 for s in stress)
            wins = [w for w in ("first_hour", "last_hour") if bt["by_window"].get(w, {}).get("n", 0) >= C["min_n_window_enable"] and bt["by_window"][w]["avg_R"] > 0]
            d["enable_tests"] = {"n_ok": ok_n, "expectancy_ok": ok_e, "iv_stress_ok": ok_s, "windows": wins}
            if ok_n and ok_e and ok_s and wins:
                cfg.update({"status": "probation", "windows": wins, "midday": False, "reason": f"ENABLED by analyst on probation: {desc(bt)} on 60d 5m base, positive in IV stress runs"})
                changes.append(f"{name}: inactive -> probation, windows {wins} ({cfg['reason']})")
        if enabled(cfg) and bt:
            bw = bt["by_window"]
            for w in list(cfg.get("windows", [])):
                x = bw.get(w)
                if x and x["n"] >= C["min_n_window_disable"] and x["avg_R"] <= 0:
                    cfg["windows"].remove(w); changes.append(f"{name}: window {w} removed (n={x['n']}, {x['avg_R']:+.3f}R)")
            for w in ("first_hour", "last_hour"):
                x = bw.get(w)
                if x and w not in cfg.get("windows", []) and x["n"] >= C["min_n_window_enable"] and x["avg_R"] > 0:
                    cfg.setdefault("windows", []).append(w); changes.append(f"{name}: window {w} added (n={x['n']}, {x['avg_R']:+.3f}R)")
            if not cfg.get("windows") and not cfg.get("midday"):
                cfg["status"] = "inactive"; cfg["reason"] = "DISABLED by analyst: no window with a positive sample left"; changes.append(f"{name}: {was} -> inactive (no profitable window left)")
            else:
                mid = bw.get("midday", {"n": 0, "avg_R": 0})
                if cfg.get("midday") and mid["n"] >= C["min_n_midday_disable"] and mid["avg_R"] <= 0: cfg["midday"] = False; changes.append(f"{name}: midday filtered entries OFF (n={mid['n']}, {mid['avg_R']:+.3f}R)")
                elif not cfg.get("midday") and mid["n"] >= C["min_n_midday_enable"] and mid["avg_R"] > 0: cfg["midday"] = True; changes.append(f"{name}: midday filtered entries ON (n={mid['n']}, {mid['avg_R']:+.3f}R; runner still requires 1.5x RVOL or news)")
        d["status_after"] = cfg["status"]; d["windows_after"] = cfg.get("windows"); d["midday_after"] = cfg.get("midday"); decisions[name] = d

    active_after = [k for k, v in act["strategies"].items() if enabled(v)]
    summary = {"data_range": runs["SPY_5m_60d_base"].get("range"), "results_source": src, "decisions": decisions, "changes": changes, "active_after": active_after}
    summary["alert"] = bool(changes)
    pm = next(iter(active_after), None); pm_s = f"{pm}: {desc(base.get(pm))}" if pm else "none"
    summary["headline"] = (f"ANALYST: {len(changes)} change(s): " + "; ".join(changes[:2]) + f". Active now: {active_after or 'none'}") if changes else f"ANALYST: no changes. Active: {active_after or 'none'} ({pm_s})"
    if not ctx.dry:
        rb = lib.backup(ctx, ctx.P("STRATEGY_LAB", "results.json"), "analyst"); ab = lib.backup(ctx, act_path, "analyst") if changes else None
        lib.jdump(ctx.P("STRATEGY_LAB", "results.json"), res)
        if changes: act["updated"] = ctx.now.isoformat(timespec="seconds"); lib.jdump(act_path, act)
        cl = ctx.P("STRATEGY_LAB", "changelog.md")
        with open(cl, "a") as fh:
            fh.write(f"- {ctx.now:%Y-%m-%d %H:%M} AZ: ANALYST weekly re-score (desk_checks, {src}; data {summary['data_range']}). "
                     + (("Changes: " + " | ".join(changes)) if changes else "No changes to active.json.") + f" Active: {active_after}. Backups: results {os.path.basename(rb) if rb else '-'}"
                     + (f", active {os.path.basename(ab)}" if ab else "") + ".\n")
        summary["backups"] = {"results": rb, "active": ab}
    atxt = (f"Weekly re-score (data {summary['data_range']}): " + (("CHANGES: " + " | ".join(changes)) if changes else "no changes to active.json")
            + f". Active: {active_after}. Paper only; universes and limits untouched.")
    return lib.finish(ctx, "analyst_rescore", summary, atxt)

if __name__ == "__main__":
    try: sys.exit(main() or 0)
    except SystemExit as e:
        if e.code in (0, None): sys.exit(0)
        print(json.dumps({"check": "analyst_rescore", "alert": True, "headline": f"ANALYST could not run: {e.code}"})); sys.exit(0)
    except Exception as e:
        import traceback
        print(json.dumps({"check": "analyst_rescore", "alert": True, "headline": f"ANALYST crashed: {type(e).__name__}: {e}", "trace": traceback.format_exc()[-800:]})); sys.exit(0)
