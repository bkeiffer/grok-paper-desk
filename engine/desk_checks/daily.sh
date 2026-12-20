#!/bin/bash
# Daily desk checks (run after the close): SKEPTIC audit, then RISK guard. Each prints one JSON summary; always exits 0.
# Usage: daily.sh [--dry-run]     (extra args are passed to both scripts)
cd "$(dirname "$0")" || exit 0
PY=/home/box/trading-desk/yfinance/.venv/bin/python
[ -x "$PY" ] || PY=python3   # CI fallback off the box (Dec 20, 2026)
echo "=== SKEPTIC ==="; "$PY" skeptic_audit.py "$@"
echo "=== RISK ==="; "$PY" risk_guard.py "$@"
exit 0
