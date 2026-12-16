# Grok Trading Desk: $200 to $10k paper challenge, performance report
Generated Wed Dec 16, 2026 02:05 PM AZ. Paper only; local ledger; real money disabled.

**Equity $2,000.00** (start $2,000.00, return +0.0%). Goal $10,000: 20.0% of the way. Busted: no. Kill switch: off. Max drawdown (daily closes): 4.9%.

## Overall
Trades 1, win rate 0%, avg win $0.00, avg loss $-24.48, expectancy $-24.48/trade, avg -1.00R, net P&L $-24.48.

## Equity curve (end of day)
| Date | Equity |
|---|---|
| 2026-12-04 | $200.00 |
| 2026-12-07 | $200.00 |
| 2026-12-08 | $500.00 |
| 2026-12-09 | $500.00 |
| 2026-12-10 | $500.00 |
| 2026-12-11 | $500.00 |
| 2026-12-14 | $475.52 |
| 2026-12-15 | $2,000.00 |
| 2026-12-16 | $2,000.00 |

## Per strategy
| Strategy | Trades | Win rate | Avg R | Avg win | Avg loss | Expectancy | P&L |
|---|---|---|---|---|---|---|---|
| pm-break-retest | 1 | 0% | -1.00 | $0.00 | $-24.48 | $-24.48 | $-24.48 |


## Midday trades by filter
No midday trades yet.

## Active strategies
- orb-breakout: inactive (n=66, expectancy $-3.42/trade, avg -0.20R on 60d 5m base); windows []
- pm-break-retest: shadow (SHADOW since 2026-12-14 (Renn approved 'all of the above'): signals are detected and logged (runner log SHADOW lines + STRATEGY_LAB/shadow_signals.jsonl) but NO paper orders are placed. Why: trade 20261214-0001 bought 8 x $0.14 and stopped out in 28 s (-$24.48); ANALYST hunt 2026-12-14: far-OTM -0.76R vs near-the-money +0.07R, edge carried by 2 winners. The $0.40-$0.65 premium floor went live the same day. To restore: set status back to "active" (Renn decides; no code change, no restart needed; see engine/README.md). Previous: n=38, expectancy $+3.33/trade, avg +0.15R on 60d 5m base); windows ['first_hour']
- vwap-ema-trend: inactive (n=151, expectancy $-6.99/trade, avg -0.47R on 60d 5m base); windows []
- power-hour-momentum: inactive (n=33, expectancy $-10.89/trade, avg -0.70R on 60d 5m base); windows []
- ema13-reversion: inactive (comparison strategy (not momentum), kept inactive); windows []
- key-level-retest: inactive (KILLED (Renn approved inactive, 2026-12-14): midday entries were already off since the Dec 11 re-score (n=35, -0.29R); ANALYST hunt 2026-12-14: n=60, -0.47R, excl top-2 -0.65R, OOS -0.27R, second hunt in a row negative. Revert only if a new key-level variant shows OOS > 0, positive excl top-2, n >= 30. Previous: SMALL-N PROBATION (added 2026-12-07, Renn's call 'win big, win small, lose small'): MIDDAY-ONLY, combined key levels (prior day/week/month H/L + daily/weekly floor pivots) break & retest on 5m bars. Lab 60d 5m midday filtered: n=27, 30% win, +$3.61/trade, +0.42R; avg win +4.07R vs avg loss -1.11R; excl. top-2 winners +0.06R (outlier-driven). Breakout-failexit alternative was -0.28R midday. Weekly analyst re-score disables it if this midday expectancy goes <= 0.); windows []
- premium-credit-spreads: active (ACTIVE (paper fills) from Dec 16, 2026. Renn Dec 15, 2026 10:14 PM AZ: 'Yes do it for spreads'. Gate met Dec 15 ~10:35 PM AZ: test_spreads 41/41, selftest ALL PASS, test_rebuild 58/58, synthetic_flow 75/75, test_dec15 46/46, live-loop dry run (real Yahoo chains, fake clock) with no stalls (2-6 s per loop) and the 1:50 PM AZ spread close firing. Defined-risk 0DTE put/call credit spreads and iron condors on SPY/QQQ/IWM, PAPER multi-leg fills (engine/spreads.py). Entries only when the checklist passes (EV > 0 after costs) 10:00-15:00 ET; max loss <= $100 and the daily budget; 1 position shared with long options; TP 50% of max profit, stop at a 2x-credit loss, closed by 1:50 PM AZ; no naked shorts, no rolling. To go back to log-only: set status to 'shadow' (no restart needed).); windows []

## Losing trades
1 losing trades. Most common post-mortem tags: stopped-fast (1)
- 2026-12-14T07:45 pm-break-retest SPY261214C00719000 $-24.48: premium stop 0.11 hit (bid 0.11)

## Changes made (STRATEGY_LAB/changelog.md, latest)

## 2026-12-15 22:45 AZ: Expansion research, micro futures / FX / spot crypto (ANALYST; Renn via Trading Desk) RESEARCH ONLY
- Backtested 9 markets with 2 pre-set intraday candidates each (ORB and MR fade) on free Yahoo bars. Primary: 1h, ~730 days. Recent check: 5m, ~60 days.
- Markets: MES/MNQ/M2K/MGC via ES=F/NQ=F/RTY=F/GC=F at micro multipliers; EURUSD/USDJPY/GBPUSD in 1,000-unit lots; BTC/ETH spot, long only.
- Sizing: $2,000, $100 per trade and per day, 1 position. A trade is skipped if one unit risks more than $100.
- Costs: futures $1.25/side + 1 tick per side; FX 1.0–1.5 pip spread + 0.2–0.3 pip slippage per side; crypto 0.25% taker + half-spread per side. Stress test at 2× costs.
- Result: no candidate passes (OOS EV > 0, beats random p95, positive without top 2, positive at 2× costs, n ≥ 30). No pitches written. Verdict: drop all three for now.
- Leads to re-test only: EURUSD asia-range-london-break and M2K 5m rth-open-orb (small n).
- Files: STRATEGY_LAB/expansion_research.md, STRATEGY_LAB/expansion-2026-12-15/ (lab.py, fetch.py, results.json, trades_*.csv, data/), STRATEGY_LAB/expansion-2026-12-15-desk-lead-message.md.
- No change to engine, limits.json, universe, strategies.py, active.json or runner. No orders. Paper only.
## 2026-12-16 07:50 AZ: Cloud sync fix, engine/cloud/ci_session.py + box_sync.py + repo .gitignore (Trading Desk executor) ENGINE OPS
- Root cause: the cloud AM job (run 49819203931) stopped pushing state after "am: runner started" (7:25 AZ). STRATEGY_LAB/premium_shadow.jsonl (added to ci_session OWNED on Dec 15) is ignored by the repo's .gitignore (/STRATEGY_LAB/*). Once the runner's premium-shadow scan created it in session, every "git add -A -- <OWNED>" exited 1. sync() raised before fetch/rebase/push, so the loop logged "sync failed" only to its local log: no state pushed and no box controls (KILL/PAUSE/STOP/OWNER) pulled. Reproduced locally against a scratch bare remote; the old code raises and the new code pushes.
- Fix: commit() skips ignored, untracked paths and falls back to a per-path add. sync() still fetches/rebases/pushes when commit fails, and emits a ::warning:: annotation. git() calls get a 120 s timeout. box_sync PULL now includes STRATEGY_LAB/premium_shadow.jsonl and PERFORMANCE/strategy_stats.md/.json. Repo .gitignore whitelists STRATEGY_LAB/premium_shadow.jsonl.
- Tests: tests/test_rebuild 58/58, test_dec15_changes 46/46, test_spreads 41/41, desk_checks/selftest ALL PASS. Cloud: role=test on ci-test (run 49822446609) pushed "test: state" every ~60 s, committed premium_shadow.jsonl, in-session heartbeat, ledger kill.active false.
- The running AM job keeps the old code until a new run starts. No limits, universe, active.json, OWNER, KILL/PAUSE/STOP touched. Backup: engine_backup_2026-12-16/. Paper only; live_trading_enabled false.
