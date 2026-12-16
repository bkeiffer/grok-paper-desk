# grok-paper-desk (PAPER ONLY)

Cloud runner for a **paper** SPY 0DTE trading engine. Nothing here talks to a real broker: the broker is a local JSON ledger
(`PAPER_LEDGER/`), market data comes from Yahoo, and `DESK_RULES/limits.json` must say `"mode": "paper"` and
`"live_trading_enabled": false` or the workflow refuses to run. No API keys or secrets are used.

Why it exists: the home box that ran the engine is paused by its host whenever no agent session is active, which froze the runner
for most of each session. GitHub Actions runs the same engine for the whole session instead.

- `.github/workflows/paper-session.yml`: weekday AM job (~06:43 AZ) and PM job (~10:07 AZ), handoff at 10:50 AZ, end after the daily report.
- `engine/cloud/ci_session.py`: job driver (leases, handoff, state commits every 5 min, control polling every 20 s).
- `engine/cloud/box_sync.py`: runs on the home box; pulls the ledger and logs, pushes control files (KILL/PAUSE/STOP), tickets and rules.
- `control/OWNER`: `actions` = the cloud runner owns the session; `box` = rollback, and the cloud job stops.

Owner: Branden Keiffer (bkeiffer). Educational paper trading only. Not investment advice.
