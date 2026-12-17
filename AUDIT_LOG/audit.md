# Cloud runner audit lines (appended to the box AUDIT_LOG/audit.md by engine/cloud/box_sync.py)

## 2026-12-15 18:07 MST / 20:07 ET
ENGINE: Paper runner started (pid 2194, 2026-12-15-actions-owner).

## 2026-12-16 07:49 MST / 09:49 ET
ENGINE: Paper runner started (pid 2388, 2026-12-15-actions-owner).

## 2026-12-16 07:49 MST / 09:49 ET
EXECUTOR (paper engine): Kill switch from 2026-12-15 cleared at new session 2026-12-16. New entries allowed again.

## 2026-12-16 10:51 MST / 12:51 ET
ENGINE: Paper runner started (pid 7182, 2026-12-15-actions-owner).

## 2026-12-16 14:05 MST / 16:05 ET
ENGINE: Daily scorecard, PERFORMANCE/report.md and status.json updated.

## 2026-12-16 ~6:15 PM AZ | Desk Lead | Alpaca paper-data feed wired for GitHub Actions
- 2026-12-16 ~6:15 PM AZ | Desk Lead | Alpaca paper-data feed wired for the GitHub Actions runner (Renn approved Option B: "Wire Alpaca paper feed into GitHub Actions"). engine/sources.py: alpaca_keys() reads ~/trading-desk/.env when it exists (box unchanged), otherwise ALPACA_API_KEY / ALPACA_SECRET_KEY / ALPACA_PAPER_TRADE from the environment; still refuses ALPACA_PAPER_TRADE=false; keys never logged. .github/workflows/paper-session.yml passes the two repo secrets plus ALPACA_PAPER_TRADE="true" to the Session step only; .env refusal guard kept. engine/data.py logs a throttled warning (once per symbol per 15 min) to the runner log when Alpaca fails or returns empty and Yahoo is used. Startup log line names the option-chain source (runner + ci_session); role=test probe prints the chain source and quote age. Spread leg quotes already record source. No limits, freshness thresholds, live_trading_enabled, alpaca_paper_mirror, OWNER, KILL/PAUSE/STOP changed. Tests: new engine/tests/test_alpaca_env.py 26/26, test_rebuild 58/58, test_dec15_changes 46/46, selftest ALL PASS, test_spreads 40/41 (only failure is the after-hours SKEPTIC flatten-late check: exits stamped at the real clock 20:10 ET, unrelated). Secret values are NOT in the repo; Renn adds them in GitHub. Until then the runner keeps using Yahoo. Paper only.

## 2026-12-16 18:34 MST / 20:34 ET
ENGINE: Paper runner started (pid 2184, 2026-12-15-actions-owner).

## 2026-12-17 07:00 MST / 09:00 ET
ENGINE: Paper runner started (pid 2213, 2026-12-15-actions-owner).
