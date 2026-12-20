#!/bin/bash
# Weekly ANALYST re-score (run once a week after the Friday close, e.g. Friday ~2:30 PM AZ or over the weekend).
# Usage: weekly.sh [--dry-run]     Prints one JSON summary; always exits 0.
cd "$(dirname "$0")" || exit 0
PY=/home/box/trading-desk/yfinance/.venv/bin/python
[ -x "$PY" ] || PY=python3   # CI fallback off the box (Dec 20, 2026)
echo "=== ANALYST ==="; "$PY" analyst_rescore.py "$@"
exit 0
