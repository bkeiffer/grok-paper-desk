# Grok Trading Desk: $200 to $10k paper challenge, performance report
Generated Thu Dec 24, 2026 11:05 AM AZ. Paper only; local ledger; real money disabled.

**Equity $2,278.76** (start $2,000.00, return +13.9%). Goal $10,000: 22.8% of the way. Busted: no. Kill switch: off. Max drawdown (daily closes): 4.9%.

## Overall
Trades 28, win rate 96%, avg win $10.32, avg loss $-24.48, expectancy $+9.08/trade, avg +0.08R, net P&L $+254.28.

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
| 2026-12-17 | $2,044.52 |
| 2026-12-18 | $2,072.16 |
| 2026-12-21 | $2,095.92 |
| 2026-12-22 | $2,211.60 |
| 2026-12-23 | $2,278.76 |
| 2026-12-24 | $2,278.76 |

## Per strategy
| Strategy | Trades | Win rate | Avg R | Avg win | Avg loss | Expectancy | P&L |
|---|---|---|---|---|---|---|---|
| pm-break-retest | 1 | 0% | -1.00 | $0.00 | $-24.48 | $-24.48 | $-24.48 |
| premium-credit-spreads | 27 | 100% | +0.12 | $10.32 | $0.00 | $+10.32 | $+278.76 |


## Midday trades by filter
| Strategy | Trades | Win rate | Avg R | Avg win | Avg loss | Expectancy | P&L |
|---|---|---|---|---|---|---|---|
|  | 27 | 100% | +0.12 | $10.32 | $0.00 | $+10.32 | $+278.76 |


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

## 2026-12-20 ~2:45 PM AZ | Trading Desk | Safeguards (Renn approved Dec 20, 2026)
- 2-tick take-profit confirmation for paper spreads (engine/spreads.py) and shadow spreads (engine/premium_shadow.py): TP needs 2 consecutive valid marks (`tp_confirm_hits`); valid mark above TP or any bad/stale/inverted/missing quote resets to 0. Stop (2x credit) and time flatten (1:50 PM AZ paper / 1:55 PM AZ shadow) remain immediate. Exit rule change only for TP timing; strategy status, limits, capital, universe unchanged.
- CI auto-tests: .github/workflows/ci-tests.yml runs the 4 engine suites + selftest on code/rules pushes to main, Sunday 6:00 PM AZ, and manually.
- Paper-to-Live Graduation Gate: DESK_RULES/graduation_gate.md.
- Tests: test_alpaca_env 26/26, test_rebuild 58/58, test_dec15_changes 47/47, test_spreads 69/69, selftest ALL PASS.

## 2026-12-23 ~2:52 PM AZ | ANALYST | Wednesday strategy hunt (PAPER ONLY)
- **Data:** Yahoo 5m SPY/QQQ/IWM (60/60/59 sessions, 2026-09-30 to 2026-12-23 close) + SPY 1m (18 sessions); ^VIX closed 15.68 Wed. Option prices MODELED (BS, flat IV = prior-day ^VIX/^VXN x 0.7). Enforced limits.json ($2,000 equity, $100 daily budget, $0.40-$0.65 ask band, -20% stop, +100% target, 15m time stop).
- **pm-break-retest VIX > 17.85 (split after Dec 14):** STILL NOT CONFIRMED (0 new VIX > 17.85 sessions Dec 21-23; SPY OOS n=4 -0.052R; pooled stress -0.242R). Unfiltered rolling 60d SPY +0.004R (stress -0.219R), QQQ -0.080R, IWM +0.220R (stress -0.288R). Keep SHADOW.
- **ib-break-rvol (split after Dec 18):** 0 new OOS trades Dec 21-23; rolling 60d pooled n=30 +0.438R (ex2 +0.103R, stress +0.175R, stress ex2 -0.161R). Keep as OPEN LEAD.
- **vwap-first-reclaim (split after Dec 18):** REJECTED on SPY (n=38 -0.314R) and QQQ (n=36 +0.020R, stress -0.381R). **SMALL-N SHADOW PITCH** drafted for IWM (PIPELINE/pitches/20261223-1450-IWM-vwap-first-reclaim-pitch.json): n=20 base +1.100R (ex2 +0.661R), stress n=19 +0.664R (ex2 +0.159R), OOS20 +0.877R base / +0.514R stress, post-Dec 18 OOS 1/1 (+3.076R) vs random -0.272R. Caveats flagged (SPY/QQQ fail, n=1 prospective OOS, ^VIX vs ^RVX, live IWM strike-band skips).
- **New H1 gap-go-pullback:** REJECTED (pooled n=94 -0.080R, stress -0.422R, OOS20 -0.566R).
- **New H2 midday-vwap-band-break:** REJECTED (pooled n=11 -0.218R, ex2 -0.911R, stress -0.375R).
- **Artifacts:** STRATEGY_LAB/hunt-2026-12-23.md, STRATEGY_LAB/hunt-2026-12-23/, STRATEGY_LAB/hunt-2026-12-23-desk-lead-message.md. No changes to limits.json, active.json, strategies.py, or runner.
