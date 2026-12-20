#!/home/box/trading-desk/yfinance/.venv/bin/python
"""SKEPTIC/RISK: log every rejected or blocked candidate so strategies can be judged later.
Usage: log_skip.py <SKEPTIC|RISK> <REJECTED|CHALLENGED|BLOCKED> "<reason>" [--strategy tag] [--candidate path]
       log_skip.py <SKEPTIC|RISK> <REJECTED|CHALLENGED|BLOCKED> - [--strategy tag] [--candidate path]   (reason read from stdin)
QUOTING: put the reason in SINGLE quotes (or pass - and pipe it in). In double quotes the shell eats "$185" -> "85".
Guard (Dec 11, 2026): a reason with a newline, pasted command text, or a likely eaten "$" amount is refused, so nothing bad reaches the log."""
import sys, re; import os; sys.path.insert(0, "/workspace/GROK_TRADING_DESK/engine" if os.path.isdir("/workspace/GROK_TRADING_DESK/engine") else os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "engine"))
a = sys.argv; opt = lambda k: a[a.index(k) + 1] if k in a else None
if len(a) < 4: print(__doc__); sys.exit(2)
reason = sys.stdin.read().strip() if a[3] == "-" else a[3]
bad = []
if "\n" in reason.strip(): bad.append("reason has a line break (one line only)")
if re.search(r"log_skip\.py|\.venv/bin/python|\bcd /workspace|\$V\b|&&", reason): bad.append("reason contains pasted shell command text")
if re.search(r"(^|[\s~(])\$?(?<![\d.$])0{2}(?=[/\s,)]|$)", reason): bad.append("reason has a bare '00' where a dollar amount was probably eaten by the shell; use single quotes")
if bad: print("REFUSED (nothing logged): " + "; ".join(bad)); sys.exit(1)
import executor
executor.log_skip(a[1].upper(), f"{a[2].upper()}: {reason}", opt("--strategy"), {"candidate": opt("--candidate")})
print("logged")
