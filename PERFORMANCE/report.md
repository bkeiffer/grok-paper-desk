# Grok Trading Desk: $200 to $10k paper challenge, performance report
Generated Thu Dec 31, 2026 02:05 PM AZ. Paper only; local ledger; real money disabled.

**Equity $2,368.32** (start $2,000.00, return +18.4%). Goal $10,000: 23.7% of the way. Busted: no. Kill switch: off. Max drawdown (daily closes): 4.9%.

## Overall
Trades 40, win rate 95%, avg win $10.72, avg loss $-31.80, expectancy $+8.60/trade, avg +0.08R, net P&L $+343.84.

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
| 2026-12-28 | $2,310.40 |
| 2026-12-29 | $2,349.04 |
| 2026-12-30 | $2,309.92 |
| 2026-12-31 | $2,368.32 |

## Per strategy
| Strategy | Trades | Win rate | Avg R | Avg win | Avg loss | Expectancy | P&L |
|---|---|---|---|---|---|---|---|
| pm-break-retest | 1 | 0% | -1.00 | $0.00 | $-24.48 | $-24.48 | $-24.48 |
| premium-credit-spreads | 39 | 97% | +0.11 | $10.72 | $-39.12 | $+9.44 | $+368.32 |


## Midday trades by filter
| Strategy | Trades | Win rate | Avg R | Avg win | Avg loss | Expectancy | P&L |
|---|---|---|---|---|---|---|---|
|  | 39 | 97% | +0.11 | $10.72 | $-39.12 | $+9.44 | $+368.32 |


## Active strategies
- orb-breakout: inactive (n=66, expectancy $-3.42/trade, avg -0.20R on 60d 5m base); windows []
- pm-break-retest: shadow (SHADOW since 2026-12-14 (Renn approved 'all of the above'): signals are detected and logged (runner log SHADOW lines + STRATEGY_LAB/shadow_signals.jsonl) but NO paper orders are placed. Why: trade 20261214-0001 bought 8 x $0.14 and stopped out in 28 s (-$24.48); ANALYST hunt 2026-12-14: far-OTM -0.76R vs near-the-money +0.07R, edge carried by 2 winners. The $0.40-$0.65 premium floor went live the same day. To restore: set status back to "active" (Renn decides; no code change, no restart needed; see engine/README.md). Previous: n=38, expectancy $+3.33/trade, avg +0.15R on 60d 5m base); windows ['first_hour']
- vwap-ema-trend: inactive (n=151, expectancy $-6.99/trade, avg -0.47R on 60d 5m base); windows []
- power-hour-momentum: inactive (n=33, expectancy $-10.89/trade, avg -0.70R on 60d 5m base); windows []
- ema13-reversion: inactive (comparison strategy (not momentum), kept inactive); windows []
- key-level-retest: inactive (KILLED (Renn approved inactive, 2026-12-14): midday entries were already off since the Dec 11 re-score (n=35, -0.29R); ANALYST hunt 2026-12-14: n=60, -0.47R, excl top-2 -0.65R, OOS -0.27R, second hunt in a row negative. Revert only if a new key-level variant shows OOS > 0, positive excl top-2, n >= 30. Previous: SMALL-N PROBATION (added 2026-12-07, Renn's call 'win big, win small, lose small'): MIDDAY-ONLY, combined key levels (prior day/week/month H/L + daily/weekly floor pivots) break & retest on 5m bars. Lab 60d 5m midday filtered: n=27, 30% win, +$3.61/trade, +0.42R; avg win +4.07R vs avg loss -1.11R; excl. top-2 winners +0.06R (outlier-driven). Breakout-failexit alternative was -0.28R midday. Weekly analyst re-score disables it if this midday expectancy goes <= 0.); windows []
- premium-credit-spreads: active (ACTIVE (paper fills) from Dec 16, 2026. Renn Dec 15, 2026 10:14 PM AZ: 'Yes do it for spreads'. Gate met Dec 15 ~10:35 PM AZ: test_spreads 41/41, selftest ALL PASS, test_rebuild 58/58, synthetic_flow 75/75, test_dec15 46/46, live-loop dry run (real Yahoo chains, fake clock) with no stalls (2-6 s per loop) and the 1:50 PM AZ spread close firing. Defined-risk 0DTE put/call credit spreads and iron condors on SPY/QQQ/IWM, PAPER multi-leg fills (engine/spreads.py). Entries only when the checklist passes (EV > 0 after costs) 10:00-15:00 ET; max loss <= $100 and the daily budget; 1 position shared with long options; TP 50% of max profit, stop at a 2x-credit loss, closed by 1:50 PM AZ; no naked shorts, no rolling. To go back to log-only: set status to 'shadow' (no restart needed).); windows []

## Losing trades
2 losing trades. Most common post-mortem tags: stopped-fast (1), stop-hit (1), itm-assignment-risk (1)
- 2026-12-14T07:45 pm-break-retest SPY261214C00719000 $-24.48: premium stop 0.11 hit (bid 0.11)
- 2026-12-30T09:25 premium-credit-spreads QQQ 2026-12-30 -672P/+671P $-39.12: stop: loss reached 2x credit (cost 0.58 >= 0.57)

## Changes made (STRATEGY_LAB/changelog.md, latest)
- **Fixed `engine/desk_checks/session_gap_report.py`:** Uses `common.is_trading_day` and `common.session_bounds_az` so holidays exit PASS cleanly (no `FileNotFoundError`) and NYSE early-close days check `07:30–10:55 AZ` instead of `07:30–13:55 AZ`.
- **Fixed `engine/runner.py`:** Logs `post-entry monitor: loop ok` each minute after `first_hour` on `EARLY_CLOSE` days so early-close sessions have minute-level liveness lines (no change to full-day sessions, entries, exits, or risk).
- **Fixed `engine/strategy_stats.py`:** Switched 95% win-rate range from Wald (`p ± 1.96*SE`, which collapsed to `100-100%` / `0-0%` on small samples) to Wilson score interval (`z = 1.95996`). Refreshed `PERFORMANCE/strategy_stats.{md,json}`.
- **No changes** to `DESK_RULES/limits.json`, `STRATEGY_LAB/active.json`, universe, or capital. Backups saved in `STATE/backups/2026-12-26/`. All 5 engine test suites + `selftest.py` passed.

## 2026-12-30 14:30 AZ (13:30 PT) — Cloud PM handoff hardening & desk_checks sync (PAPER ONLY)
- **Root cause (Dec 30 PM handoff gap 12:38–14:00 AZ / 11:38–13:00 PT):** GitHub Actions incident `7tc25rmr251l` ("Run start delays for Actions runners") held PM run `52800234853` (dispatched 10:15:04 AM AZ) in `queued` for 3h 51m 34s until 2:06:40 PM AZ (and AM backup `52769803537` until the exact same second). AM hit its 345m job limit at 12:38:03 PM AZ while 8 follow-up PM runs cancelled each other in concurrency group `paper-main-pm`.
- **Fixed `.github/workflows/paper-session.yml` & `engine/cloud/ci_session.py`:** Moved PM dispatch from `10:15` to `09:00 AZ` (+ added `09:05 AZ` backup cron with updated `' 16 ' || ' 17 '` role/concurrency match), bumped `--max-minutes` to `350` (`timeout-minutes: 356`), added `pm_run_inflight()` to prevent duplicate concurrency-cancelled dispatches and preserve FIFO queue position, fixed PM wait-loop `ready` lease refresh skip bug (`% 300 < 3` -> 240s monotonic timer), and added explicit `::error::` + `uncovered_handoff` lease flag if AM hits time limit without PM ready.
- **Fixed `engine/desk_checks/skeptic_audit.py` & `config.json`:** Added `min_quote_age_seconds: -1.0` clock-skew tolerance (accepts small negatives like `-0.122s`; warns on `< -1.0s`).
- **Synced `engine/desk_checks/session_gap_report.py` & fixed `engine/cloud/box_sync.py`:** Committed the Dec 26 early-close/holiday-aware `session_gap_report.py` and added `engine/desk_checks/*` code/config files to `ENGINE_CODE` in `box_sync.py`.
- **Tests:** `test_alpaca_env` 26/26, `test_dec15_changes` 47/47, `test_spreads` 69/69, `test_tradier_feed` 46/46, `test_rebuild` 58/58, `selftest` ALL PASS.
- **Untouched:** `DESK_RULES/limits.json`, `STRATEGY_LAB/active.json`, strategy rules, capital, universe.

## 2026-12-30 — Wednesday strategy hunt (ANALYST)
- hunt-2026-12-30.md + hunt-2026-12-30/. Re-tested pm-break-retest (VIX>17.85 still unconfirmed, keep SHADOW), ib-break-rvol (open lead, 0 new OOS trades), vwap-first-reclaim (keep SHADOW; IWM RV calibration flag stands). New gap-fill-through and trend-day-hod-break REJECTED. No pitches, no recommendations, nothing changed.
