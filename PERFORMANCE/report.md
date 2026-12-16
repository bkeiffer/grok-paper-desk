# Grok Trading Desk: $200 to $10k paper challenge, performance report
Generated Tue Dec 15, 2026 02:21 PM AZ. Paper only; local ledger; real money disabled.

**Equity $475.52** (start $500.00, return -4.9%). Goal $10,000: 4.8% of the way. Busted: no. Kill switch: ACTIVE. Max drawdown (daily closes): 4.9%.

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
| 2026-12-15 | $475.52 |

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

## Losing trades
1 losing trades. Most common post-mortem tags: stopped-fast (1)
- 2026-12-14T07:45 pm-break-retest SPY261214C00719000 $-24.48: premium stop 0.11 hit (bid 0.11)

## Changes made (STRATEGY_LAB/changelog.md, latest)
  RETEST n=27, 30% win, +$3.61/trade, +0.42R, avg win +4.07R / avg loss -1.11R, excl top-2 +0.06R, OOS n=14 +0.62R | BREAKOUT-FAILEXIT n=39, 20% win, -$2.01, -0.28R, avg win +3.03R / avg loss -1.13R, excl top-2 -0.56R | breakout-failexit + runner n=38 +0.18R (excl top-2 -0.73R) | random midday filtered -0.58R.
  The fail-exit never triggered in midday (the -20% premium stop always hit first). Decision: RETEST wired; breakout-failexit not wired (midday <= 0).
  Changes: new engine/key_levels.py; engine/strategies.py appends key-level-retest MIDDAY signals computed on 5m bars (1m runner input is resampled to completed 5m bars; verified identical to the lab on 5m and on runner-style incremental 1m); STRATEGY_LAB/active.json adds key-level-retest status active, windows [], midday true, small-n probation reason.
  Not changed: limits.json, executor.py, runner.py, backtest.py, rescore.py, desk_checks/analyst_rescore.py, other strategies' active.json entries. No new exit rule needed (retest uses the standard -20% / +100% / 15-min exits).
  Analyst: backtest.py now reports key-level-retest with midday-only trades (60d 5m base n=27, +0.423R, $+3.61), so the weekly ANALYST disable rule (n >= 20 and expectancy <= 0) and the midday-off rule (n >= 5 and avg R <= 0) both apply to it. Dry run: analyst_rescore --dry-run -> no changes, active [pm-break-retest, key-level-retest].
  Backups: PAPER_LEDGER/archive/key-level-retest-wiring-20261207T135137/ (strategies.py, active.json, analyst_rescore.py, results.json). Runner restarted: pid 612394 -> 757406, heartbeat 14:01 AZ.

## 2026-12-08 18:22 MST: desk-ticket fill-time gate (no strategy or limit change)
  Changes: engine/executor.py process_tickets() gates desk tickets (rejects TEST/expired/non-TICKET/out-of-universe/>$65/stop looser than -20%/time stop >15/over the $25 daily budget/free-text trigger) and fills only when a structured entry_trigger is met; PIPELINE intraday expiry +30 -> +120 min; stage-5 structured trigger required. active.json, strategies and limits.json NOT changed. Engine signal entries (pm-break-retest, key-level-retest) are not affected.
  Backups: PAPER_LEDGER/archive/20261208T181739-ticket-hardening/.
- 2026-12-11 18:36 AZ: key-level-retest midday (filtered) entries disabled: backtest midday n=35, avg -0.29R
- 2026-12-11 18:36 AZ: Weekly re-score done. Loss-review tags this week: none. Active: ['pm-break-retest', 'key-level-retest']
- 2026-12-12 08:58 AZ: WEEKLY STRATEGY HUNT (ANALYST). Yahoo SPY 5m 60 sessions Sep 18-Dec 11 (OOS last 20), BS-modeled premiums, $65 cap + $25 budget. Tested gap-fade (n=12, -1.08R), open-drive (n=6, outlier-driven, OOS 0/3), pm-break-fail (n=12, -0.31R): all REJECTED; random first hour -0.34R. Promoted none, disabled none. pm-break-retest kept (capped n=32 +0.07R, excl top-2 -0.25R, flagged). Recommended to Desk Lead: key-level-retest -> inactive; cap ask in backtest.simulate. active.json, strategies.py, limits.json unchanged. Files: STRATEGY_LAB/hunt-2026-12-12.md, hunt-2026-12-12/.
- 2026-12-14 09:45 AZ: STRATEGY HUNT (ANALYST, Desk Lead request). Yahoo SPY 5m 60 sessions to 12-14 09:35 AZ + 1m 19 sessions; BS-modeled premiums, $65 cap + $25 budget. Re-tested orb-breakout, ema13-reversion, vwap-ema-trend (today's inactive signals), pm-break-retest, key-level-retest, new pdhl-reject: none qualify, no pitch. Contract study: far-OTM $0.10-0.20 -1.09R vs ntm $0.40-0.65 -0.37R. Recommended (not applied): $0.40 premium floor; pm-break-retest -> SHADOW until floor; key-level-retest -> inactive. active.json, strategies.py, limits.json unchanged. Files: STRATEGY_LAB/hunt-2026-12-14.md, hunt-2026-12-14/, hunt-2026-12-14-recommendations.md.
- 2026-12-14 09:54 AZ: RENN APPROVED 3 TIGHTENINGS (paper only). (1) Contract price band: option entries only with ask $0.40-$0.65 ($40-$65/contract), nearest-the-money strike that passes the spread + quote-age filters, else skip + log 'no strike $0.40-0.65 passes spread filter'; sizing stays <= $25 risk at -20% (3 @ $0.40, 2 @ $0.50-0.60, 1 @ $0.65). Enforced in runner.pick_contract, limits.check_entry, executor.ticket_gate, PIPELINE/validate.py; limits.json min_premium_per_contract_usd 40 (hard minimum $40 in common.py). backtest.simulate now enforces the $65 cap + $40 floor (price_band flag). (2) pm-break-retest active -> SHADOW (signals logged to runner log SHADOW lines + STRATEGY_LAB/shadow_signals.jsonl, no paper fills); restore = set status back to active in active.json (no code change/restart). (3) key-level-retest active -> inactive (n=60, -0.47R; reason KILLED-prefixed so re-scores never auto re-enable). Rescore scripts skip shadow; backtest.py --write keeps shadow/KILLED. Trigger: trade 20261214-0001, 8 x SPY 719C @ $0.14, stopped in 28 s, -$24.48. Backups: engine_backup_2026-12-14/. Tests: engine/tests/test_rebuild.py 58/58. Runner restarted pid 159837 -> 223622 (version 2026-12-14-band-shadow).
