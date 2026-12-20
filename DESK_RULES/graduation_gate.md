# Paper-to-Live Graduation Gate (binding checklist)

Adopted Dec 20, 2026 (Renn approved all 4 safeguards, including this gate). PAPER ONLY until every item below is met.
`DESK_RULES/limits.json` is the source of truth: `mode: paper`, `live_trading_enabled: false`. Nothing in this file changes a limit.

The desk may **pitch** moving from paper to real money only when ALL five gates are met and documented in `AUDIT_LOG/audit.md` with evidence
(file paths, trade ids, run URLs). Meeting the gates is not permission: only Renn's written sign-off (gate 5) can enable live trading.

## 1. Data realism
- [ ] The final paper validation phase runs on **real exchange options quotes** (OPRA or the live broker feed), not Alpaca's free
      `indicative` estimates. Indicative per-leg noise and the Dec 17, 2026 strike inversion (`20261217-0005`, fake $0.00 take profit)
      are why indicative-feed results cannot be treated as real-money evidence.

## 2. Statistical edge
- [ ] At least **30-50 clean paper trades** in the validated regime (same strategy, rules and limits).
- [ ] **Positive net expectancy** after realistic slippage and commissions.
- [ ] "Clean" = passed the fill-realism guards (no inverted/crossed/stale/negative leg quotes) and the 2-tick take-profit confirmation
      (take profit needs 2 consecutive valid marks; `engine/spreads.py`, Dec 20, 2026).

## 3. Clean audit trail
- [ ] **Zero unresolved SKEPTIC fill-realism errors** (no inverted, crossed or stale fills).
- [ ] **Zero daily hard-max loss breaches** (5% of day-start equity = $100 at $2,000).
- [ ] **Zero unflat 0DTE closes** (spreads flat by 1:50 PM AZ, all 0DTE by 1:55 PM AZ).
- [ ] **Automatic loss review completed for every losing trade** (`LOSS_REVIEWS/`).

## 4. Engineering reliability
- [ ] Full CI test suite (`.github/workflows/ci-tests.yml` in `bkeiffer/grok-paper-desk`) green on `main`.
- [ ] `engine/desk_checks/selftest.py` ALL PASS.
- [ ] **Zero critical cloud-runner failures** in the prior 2 weeks.

## 5. Explicit approval
- [ ] **Renn's written sign-off** is required to change `live_trading_enabled` from `false` to `true`.
- [ ] Never auto-promoted: no bot, routine, script or passing checklist may flip `live_trading_enabled`.

Until then: paper only, never call Webull `place_*`, never place real orders.
