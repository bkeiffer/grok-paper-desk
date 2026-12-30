#!/usr/bin/env python3
"""Session uptime check for the PAPER runner (added Dec 15, 2026; early-close/holiday aware Dec 26, 2026). Read-only.
Usage: session_gap_report.py [YYYY-MM-DD] [max_gap_s=120]
Scans engine/logs/runner-<date>.log for the NYSE session window (07:30-13:55 AZ on full days, 07:30-10:55 AZ on early-close
days; skips weekends/holidays) and reports the largest gap between consecutive lines plus every 'loop gap' / 'frozen' line.
PASS = no gap over max_gap_s inside the session window (or non-trading day)."""
import re, sys, os
from datetime import datetime, date, timedelta

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
from common import is_trading_day, session_bounds_az, EARLY_CLOSE

day = sys.argv[1] if len(sys.argv) > 1 else date.today().isoformat()
lim = int(sys.argv[2]) if len(sys.argv) > 2 else 120
d = date.fromisoformat(day)

if not is_trading_day(d):
    print(f"{day}: NYSE closed (weekend/holiday) — no session expected")
    print("RESULT: PASS")
    sys.exit(0)

bounds = session_bounds_az(d)
start = bounds[0].replace(tzinfo=None)
end = (bounds[1] - timedelta(minutes=5)).replace(tzinfo=None)
tag = " [early close]" if d in EARLY_CLOSE else ""
log = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "logs", f"runner-{day}.log")
if not os.path.exists(log):
    print(f"{day} session {start:%H:%M}-{end:%H:%M} AZ{tag}: MISSING log {log}")
    print("RESULT: FAIL")
    sys.exit(1)

ts_re = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) AZ")
times, events = [], []
for line in open(log, errors="replace"):
    m = ts_re.match(line)
    if not m: continue
    t = datetime.fromisoformat(m.group(1))
    if "loop gap" in line or "frozen" in line: events.append(line.strip()[:140])
    times.append(t)
pts = [start] + [t for t in times if start <= t <= end] + [min(end, datetime.now())]
gaps = sorted(((b - a).total_seconds(), a, b) for a, b in zip(pts, pts[1:]))
big = [g for g in gaps if g[0] > lim]
print(f"{day} session {start:%H:%M}-{end:%H:%M} AZ{tag}: {len(pts)-2} log lines, max gap {gaps[-1][0]:.0f}s ({gaps[-1][1]:%H:%M:%S}-{gaps[-1][2]:%H:%M:%S} AZ)")
print(f"gaps > {lim}s: {len(big)}; total frozen-ish time {sum(g[0] for g in big)/60:.0f} min")
for g in sorted(big, key=lambda x: x[1])[:40]: print(f"  {g[1]:%H:%M:%S}-{g[2]:%H:%M:%S} AZ  {g[0]:.0f}s")
print("RESULT:", "PASS" if not big else "FAIL")
