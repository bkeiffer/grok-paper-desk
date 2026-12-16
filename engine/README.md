# Grok Trading Desk paper engine (PAPER ONLY)
Python: /home/box/trading-desk/yfinance/.venv/bin/python. Limits: ../DESK_RULES/limits.json. No live broker code path.

Start / keep alive / watchdog: `./ensure_runner.sh` (idempotent; refuses if engine/STOP exists; restarts a runner whose heartbeat
is > 180 s old after a 75 s recheck). Stop process: `./stop_runner.sh` (writes engine/STOP with a "created by stop_runner.sh" line).
Trading kill (flatten + block): `touch /workspace/GROK_TRADING_DESK/KILL`; only Renn decides when it is deleted.
Status: `python executor.py status`; heartbeat ../PERFORMANCE/runner_heartbeat.json (pid, time, loop, phase, last_loop_seconds,
hung_data_threads, gap_before_last_loop_s); logs engine/logs/runner-YYYY-MM-DD.log (timestamped, one "entries check" line per minute
inside a window, every SKIP with its reason, loop gaps); engine/logs/runner.out (timestamped stdout/stderr).
Offline tests (throwaway desk, no network): `python tests/test_rebuild.py`. Do NOT run dry_run_test.py (it resets the real ledger; guarded).
Backtest/lab: `python backtest.py --write`; weekly re-score: `python rescore.py` (runner does this Friday after close).
Reports: `python reports.py daily` -> DAILY_REPORTS/<date>-scorecard.md, PERFORMANCE/report.md, PERFORMANCE/status.json.
Desk tickets: drop RISK-APPROVED JSON (TEMPLATES/trade-ticket.json) in APPROVED/; runner fills/rejects each minute in session, results in APPROVED/processed/.
Checker for any agent: `../tools/check_limits.py <ticket.json> [--price X]`. Skip logger: `../tools/log_skip.py RISK BLOCKED 'reason' --strategy tag`
(SINGLE quotes, or pass - and pipe the reason in; double quotes let the shell eat "$185").
Data: Yahoo (bars, RVOL, option chains). Every network call has a hard timeout (data.timed, 20 s yfinance / 12 s fallback). If yfinance
returns no bars ("possibly delisted"), data.bars retries Yahoo's public chart endpoint once; if both fail the runner logs the reason.
Alpaca market data for option quotes automatically once PAPER keys are in ~/trading-desk/.env (sources.py); order mirroring is off.

## Why the engine missed most of Dec 7-11, 2026 (desk review, Dec 11)
The box HIBERNATES when no agent is working, and the runner process is frozen with it (same pid survives; it is checkpointed and
restored). The equity_log mark rows only exist while some agent/routine has the box awake, e.g. Dec 9: 07:49-07:51, 07:56-07:58,
08:18-08:19, 10:32-10:39 ... A frozen runner cannot trade, so most first-hour signals were never seen. Code fixes cannot stop
hibernation; ./session_keepalive.sh is an optional routine helper that keeps the box busy through a window (needs Renn's OK).
Desk folders are recreated with .keep files on every start (empty folders do not survive a box restore/replacement).
A desktop autostart (~/.config/autostart/grok-desk-runner.desktop) calls ensure_runner.sh when the box desktop starts; weekday routines
should still call ensure_runner.sh before the open as the backstop.

## Dec 14, 2026 changes (Renn approved "all of the above"; all three TIGHTEN, paper only)
Trigger: trade 20261214-0001 bought 8 x SPY 719C at $0.14 (8 pts OTM) and stopped out in 28 s for -$24.48 (a -20% stop on a $0.14 option is 3 cents, inside normal spread noise). Backups: ../engine_backup_2026-12-14/.
1. **Contract price band $0.40-$0.65 (ask).** runner.pick_contract() only considers strikes with ask $40-$65 per contract (nearest the money first), that pass the existing
   quote-age (<= 120 s) and spread filters, sized so the -20% stop risk fits the remaining daily budget (about 3 contracts @ $0.40, 2 @ $0.50-0.60, 1 @ $0.65). If none
   qualifies the signal is skipped and logged, e.g. "no strike $0.40-0.65 passes spread filter (in-band strikes rejected: spread 1; ...)" or "no strike $0.40-0.65 available on the near-the-money side (...)"
   (runner log "SKIP" line + SKIPPED_TRADES, stage ENGINE). The floor lives in DESK_RULES/limits.json (min_premium_per_contract_usd 40) next to the $65 cap, and common.min_premium_usd()
   enforces a hard minimum of $40 even if the key is removed. It is also enforced in limits.check_entry (the single gate for engine and desk tickets), executor.ticket_gate and PIPELINE/validate.py.
   backtest.simulate() now enforces the $65 cap and the $40 floor too (price_band=True default; price_band=False reproduces the old uncapped behaviour for comparison only).
2. **pm-break-retest = SHADOW.** STRATEGY_LAB/active.json status "shadow": the runner still detects its first-hour SPY 0DTE signals but places NO paper order. Each signal goes to the
   runner log ("SHADOW <key>: ... NO order placed (shadow mode); would have bought N x <contract> at ask $X" or "would have skipped: <band reason>") and to
   STRATEGY_LAB/shadow_signals.jsonl (one JSON line: signal, would_buy contract/qty/stop/target or would_skip reason, fills 0). Shadow signals keep being logged when trading is blocked
   (daily budget used, pause, open position). The weekly re-scores (rescore.py, desk_checks/analyst_rescore.py) skip shadow strategies; backtest.py --write keeps shadow and KILLED entries.
   **To restore it (Renn decides, not a bot): edit STRATEGY_LAB/active.json, set "pm-break-retest" -> "status": "active" (keep windows ["first_hour"]). No code change and no restart are needed; the runner re-reads
   active.json every minute. Update the reason text and log the change in STRATEGY_LAB/changelog.md.** Its previous_status/previous_reason fields keep the old values.
3. **key-level-retest = inactive** (reason starts with "KILLED (Renn approved inactive, 2026-12-14)" so the weekly re-scores never auto re-enable it).
Tests: python tests/test_rebuild.py (58 checks incl. section 13: band, skip path, sizing, shadow, inactive, backtest cap); engine/desk_checks/selftest.py.

## Dec 15, 2026: freeze root cause confirmed (see engine/desk_checks/session_gap_report.py)
The box is a VM that the host PAUSES (snapshot/"virtual machine fork", see dmesg "crng reseeded due to virtual machine fork", 30 times
in ~17 h on Dec 15) whenever no agent session is connected. Background shell loops do NOT keep it awake: session_keepalive.sh ran all
day on Dec 15 but its own 5-minute lines froze in lockstep with the runner (08:20:53 -> 08:50:35 etc.). The box only stayed awake
07:30-08:20 AZ while the keep-awake routine's agent run was alive; after that run ended, 283 of 385 session minutes were frozen.
Nothing on-box can fix this. The real fix is to run the paper runner off-box (see /workspace/desk-uptime-fix/).
Check a session: venv python engine/desk_checks/session_gap_report.py YYYY-MM-DD 120  (PASS = no gap > 120 s, 07:30-13:55 AZ).

## Dec 15, 2026 (evening): the paper runner now runs on GitHub Actions (public repo bkeiffer/grok-paper-desk)
Renn chose a public repo for the full session (accepting the GitHub terms risk). Paper only: local_ledger broker, Yahoo data, no secrets
(only the workflow's built-in GITHUB_TOKEN). The workflow's first step fails the job if limits.json is not paper / live_trading_enabled != false.
- Jobs (.github/workflows/paper-session.yml, driver engine/cloud/ci_session.py), weekdays; NYSE holidays skipped via common.is_trading_day.
  AM cron 06:43 AZ (backups 07:03, 07:19). The AM job dispatches the PM job from 10:15 AZ (backup crons 10:07, 10:31).
  Handoff at 10:50 AZ, only once the PM job is installed and READY: the AM runner is stopped right after a loop (cloud stop file, ~1 s),
  its final state is pushed, and the PM job (polling every 3 s) pulls it and starts its runner. Tested: 6 s gap. If no PM job shows up,
  the AM job keeps running for up to 5 h 45 min. If the AM job dies (lease older than 12 min), the PM job takes over at once.
  PM ends after the daily reports (~14:05 AZ; hard stop 14:40). Leases (STATE/actions/<role>-<date>.json) allow one run per role per day.
  The cloud runner skips the pre-open SEC insider scan and the Friday engine re-score (those stay box/crew jobs).
- State: the job commits PAPER_LEDGER, PERFORMANCE, SKIPPED_TRADES, LOSS_REVIEWS, DAILY_REPORTS scorecards, shadow_signals, runner/ci logs,
  done.json, APPROVED/processed and cloud audit lines every 5 min and at handoff/end.
- Box side: ensure_runner.sh first runs engine/cloud/box_sync.py (clone at /workspace/grok-paper-desk; safe when the box wakes late).
  It pulls those files into this desk, merges control files both ways, and pushes rules, active.json, engine code and new APPROVED tickets.
  While engine/SESSION_OWNER = actions, ensure_runner.sh never starts a box runner (it stops one), and runner.py exits at once on the box.
- KILL / PAUSE / engine/STOP: three-way merge against the last sync (STATE/cloud_sync_state.json). A KILL made on the box reaches the
  cloud on the next box sync (crew preflight / ensure_runner.sh); the cloud job pulls within 20 s, and the runner then flattens and blocks
  entries. A KILL made by the cloud engine comes back to the box on the next sync. Deleting KILL on the box (Renn only) propagates too.
  engine/STOP on the box ends the cloud job. Tested Dec 15 on branch ci-test with a scratch desk (real KILL/PAUSE/STOP never touched).
- ROLLBACK to box-only (one line): /workspace/GROK_TRADING_DESK/engine/cloud/owner.sh box
  (pushes control/OWNER=box, the cloud job stops within ~20 s, pulls its final state, disables the workflow, starts the box runner).
  Back to cloud: engine/cloud/owner.sh actions.  Status: engine/cloud/owner.sh status.
- Check a session: python3 engine/cloud/box_sync.py && <venv python> engine/desk_checks/session_gap_report.py YYYY-MM-DD 120
