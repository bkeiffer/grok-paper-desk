"""Local paper ledger (PAPER_LEDGER/). No broker. Files:
 state.json (cash, open positions, day info, kill/bust/goal flags), positions.json (view), fills.jsonl,
 closed_trades.jsonl, equity_log.csv. Buys fill at the ask, sells at the bid, fees per contract per side."""
import os, json, csv, shutil
from common import LEDGER, ET, AZ, now_az, iso, jdump, jappend, jlines, load_limits, audit, P, KILL_FILE

STATE = os.path.join(LEDGER, "state.json")
FILLS = os.path.join(LEDGER, "fills.jsonl")
CLOSED = os.path.join(LEDGER, "closed_trades.jsonl")
EQUITY = os.path.join(LEDGER, "equity_log.csv")
POSV = os.path.join(LEDGER, "positions.json")

def new_state(start=None, note=""):
    L, prof = load_limits(); start = float(start or prof["starting_equity"])
    return {"profile": prof["_name"], "starting_equity": start, "cash": start, "positions": [], "realized_total": 0.0,
            "day": None, "kill": {"active": False}, "busted": False, "goal_reached": False, "seq": 0,
            "created": iso(), "note": note, "broker": "local_ledger (Alpaca paper not connected: no PAPER keys supplied)"}

def load():
    if not os.path.exists(STATE):
        s = new_state(); save(s); return s
    return json.load(open(STATE))

def save(s):
    jdump(STATE, s); jdump(POSV, s["positions"])

def mult(p): return 100 if p["asset_type"] in ("option", "spread") else 1

def pos_value(p):
    if p.get("asset_type") == "spread":   # credit spread (engine/spreads.py): a liability = cost to close (shorts at ask, longs at bid)
        return -min(float(p.get("last_close_cost", p.get("credit", 0.0))), float(p.get("width", 1e9))) * 100 * p["qty"]
    return p.get("last_bid", p["entry_price"]) * p["qty"] * mult(p)

def equity(s): return s["cash"] + sum(pos_value(p) for p in s["positions"])

def roll_day(s):
    """Start a new session day record (ET date). Clears a kill switch from a previous session (not a manual KILL file)."""
    d = now_az().astimezone(ET).date().isoformat()
    if not s["day"] or s["day"]["date"] != d:
        s["day"] = {"date": d, "start_equity": round(equity(s), 2), "realized": 0.0, "trades": 0}
        if s["kill"].get("active") and s["kill"].get("date") != d and not os.path.exists(KILL_FILE):
            audit(f"Kill switch from {s['kill'].get('date')} cleared at new session {d}. New entries allowed again.")
            s["kill"] = {"active": False}
    return s

def day_pnl(s): return round(equity(s) - s["day"]["start_equity"], 2) if s["day"] else 0.0

def log_equity(s, note=""):
    new = not os.path.exists(EQUITY)
    with open(EQUITY, "a", newline="") as f:
        w = csv.writer(f)
        if new: w.writerow(["time_az", "cash", "positions_value", "equity", "day_pnl", "open_positions", "note"])
        w.writerow([iso(), round(s["cash"], 2), round(equity(s) - s["cash"], 2), round(equity(s), 2), day_pnl(s), len(s["positions"]), note])

def open_position(s, t, fill_price, quote, check):
    """t = ticket dict (asset_type, underlying, symbol, option{expiry,strike,right}, qty, stop, target, strategy, window, filter, reason, test)."""
    L, prof = load_limits(); fee = L["fills"]["commission_per_contract_usd"] if t["asset_type"] == "option" else 0.0
    m = 100 if t["asset_type"] == "option" else 1
    cost = fill_price * t["qty"] * m + fee * t["qty"]
    s["seq"] += 1
    pid = f"{now_az():%Y%m%d}-{s['seq']:04d}"
    p = dict(t); p.update({"id": pid, "entry_price": fill_price, "entry_time": iso(), "entry_quote": quote,
                           "fees_paid": fee * t["qty"], "last_bid": quote.get("bid", fill_price), "risk_usd": check["risk_usd"],
                           "limits_check": check["status"], "equity_at_entry": round(equity(s), 2)})
    s["cash"] -= cost; s["positions"].append(p); s["day"]["trades"] += 1
    jappend(FILLS, {"time": iso(), "side": "BUY", "position_id": pid, "symbol": t["symbol"], "qty": t["qty"], "price": fill_price,
                    "fees": fee * t["qty"], "quote": quote, "strategy": t["strategy"], "window": t.get("window"),
                    "filter": t.get("filter"), "test": t.get("test", False), "ticket_id": t.get("ticket_id")})
    audit(f"PAPER BUY {t['qty']} {t['symbol']} @ {fill_price:.2f} (ask; source {quote.get('source')}, quote age {quote.get('age_s', 0):.0f}s). "
          f"Strategy {t['strategy']}, window {t.get('window')}{', filter: ' + t['filter'] if t.get('filter') else ''}. Stop {t['stop']}, target {t.get('target')}. "
          f"Risk ${check['risk_usd']:.2f} vs cap ${check['cap_usd']:.2f}. Limits PASS. {'TEST. ' if t.get('test') else ''}Position {pid}.")
    log_equity(s, f"open {pid}"); save(s)
    return p

def close_position(s, p, exit_price, reason, quote):
    L, prof = load_limits(); fee = L["fills"]["commission_per_contract_usd"] if p["asset_type"] == "option" else 0.0
    m = mult(p); proceeds = exit_price * p["qty"] * m - fee * p["qty"]
    s["cash"] += proceeds
    pnl = round(proceeds - (p["entry_price"] * p["qty"] * m + p["fees_paid"]), 2)
    s["realized_total"] = round(s["realized_total"] + pnl, 2)
    if s["day"]: s["day"]["realized"] = round(s["day"]["realized"] + pnl, 2)
    s["positions"] = [x for x in s["positions"] if x["id"] != p["id"]]
    rec = dict(p); rec.update({"exit_price": exit_price, "exit_time": iso(), "exit_reason": reason, "exit_quote": quote,
                               "pnl": pnl, "r_multiple": round(pnl / p["risk_usd"], 2) if p["risk_usd"] else None,
                               "fees_total": round(p["fees_paid"] + fee * p["qty"], 2)})
    jappend(FILLS, {"time": iso(), "side": "SELL", "position_id": p["id"], "symbol": p["symbol"], "qty": p["qty"], "price": exit_price,
                    "fees": fee * p["qty"], "quote": quote, "reason": reason, "strategy": p["strategy"], "test": p.get("test", False)})
    jappend(CLOSED, rec)
    audit(f"PAPER SELL {p['qty']} {p['symbol']} @ {exit_price:.2f} (bid; {quote.get('source')}, age {quote.get('age_s', 0):.0f}s). "
          f"Reason: {reason}. P&L ${pnl:+.2f} ({rec['r_multiple']}R). Strategy {p['strategy']}. Position {p['id']}.")
    log_equity(s, f"close {p['id']}"); save(s)
    if pnl < 0:
        try:
            import reports; reports.loss_review(rec)
        except Exception as e:
            audit(f"Loss review for {p['id']} failed: {e}")
    return rec

def reset(start=None, archive_label="reset"):
    """Archive the current ledger files and start a fresh ledger."""
    ts = now_az().strftime("%Y%m%dT%H%M%S")
    dest = os.path.join(LEDGER, "archive", f"{archive_label}-{ts}"); os.makedirs(dest, exist_ok=True)
    for f in (STATE, FILLS, CLOSED, EQUITY, POSV):
        if os.path.exists(f): shutil.move(f, dest)
    s = new_state(start, note=f"fresh ledger after {archive_label}"); save(s); log_equity(s, "ledger start")
    return s, dest
