# Strategy stats

Generated 2026-12-23 14:05 AZ. Equity $2278.76. Daily hard max $110.58. Per-trade max loss $110.58. Streak-safe size (5 losses in a row <= daily max): $22.12 per trade.

Half-Kelly is shown for reference only and is never used for sizing. Win rates with n < 100 are not trustworthy.

Premium shadow: 1171 hypothetical spreads logged, 149 would have passed max-loss + EV checks, 1162 closed.

| strategy | n | win rate | 95% range | avg win | avg loss | EV/trade | half-Kelly (ref) | worst losing streak |
|---|---|---|---|---|---|---|---|---|
| paper: pm-break-retest | 1 | 0% | 0-0% | $0.00 | $24.48 | $-24.48 | - | 1 |
| paper: premium-credit-spreads/call-credit-spread | 7 | 100% | 100-100% | $9.88 | $0.00 | $+9.88 | - | 0 |
| paper: premium-credit-spreads/put-credit-spread | 20 | 100% | 100-100% | $10.48 | $0.00 | $+10.48 | - | 0 |
| shadow: IWM-call-credit-spread | 12 | 50% | 22-78% | $8.55 | $37.95 | $-14.70 | -86.0% | 6 |
| shadow: IWM-iron-condor | 2 | 50% | 0-100% | $5.76 | $14.24 | $-4.24 | -36.8% | 1 |
| shadow: IWM-put-credit-spread | 17 | 100% | 100-100% | $8.47 | $0.00 | $+8.47 | - | 0 |
| shadow: QQQ-call-credit-spread | 21 | 76% | 58-94% | $11.82 | $56.32 | $-4.41 | -18.6% | 3 |
| shadow: QQQ-iron-condor | 8 | 0% | 0-0% | $0.00 | $23.12 | $-23.12 | - | 8 |
| shadow: QQQ-put-credit-spread | 30 | 97% | 90-100% | $14.33 | $5.12 | $+13.68 | 47.7% | 1 |
| shadow: SPY-call-credit-spread | 28 | 71% | 55-88% | $12.33 | $40.00 | $-2.62 | -10.6% | 4 |
| shadow: SPY-iron-condor | 7 | 71% | 38-100% | $14.76 | $17.74 | $+5.47 | 18.5% | 1 |
| shadow: SPY-put-credit-spread | 24 | 100% | 100-100% | $11.96 | $0.00 | $+11.96 | - | 0 |
