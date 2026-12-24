# Strategy stats

Generated 2026-12-24 11:05 AZ. Equity $2278.76. Daily hard max $113.94. Per-trade max loss $113.94. Streak-safe size (5 losses in a row <= daily max): $22.79 per trade.

Half-Kelly is shown for reference only and is never used for sizing. Win rates with n < 100 are not trustworthy.

Premium shadow: 1263 hypothetical spreads logged, 155 would have passed max-loss + EV checks, 1255 closed.

| strategy | n | win rate | 95% range | avg win | avg loss | EV/trade | half-Kelly (ref) | worst losing streak |
|---|---|---|---|---|---|---|---|---|
| paper: pm-break-retest | 1 | 0% | 0-0% | $0.00 | $24.48 | $-24.48 | - | 1 |
| paper: premium-credit-spreads/call-credit-spread | 7 | 100% | 100-100% | $9.88 | $0.00 | $+9.88 | - | 0 |
| paper: premium-credit-spreads/put-credit-spread | 20 | 100% | 100-100% | $10.48 | $0.00 | $+10.48 | - | 0 |
| shadow: IWM-call-credit-spread | 12 | 50% | 22-78% | $8.55 | $37.95 | $-14.70 | -86.0% | 6 |
| shadow: IWM-iron-condor | 2 | 50% | 0-100% | $5.76 | $14.24 | $-4.24 | -36.8% | 1 |
| shadow: IWM-put-credit-spread | 17 | 100% | 100-100% | $8.47 | $0.00 | $+8.47 | - | 0 |
| shadow: QQQ-call-credit-spread | 24 | 75% | 58-92% | $11.71 | $52.79 | $-4.41 | -18.8% | 3 |
| shadow: QQQ-iron-condor | 8 | 0% | 0-0% | $0.00 | $23.12 | $-23.12 | - | 8 |
| shadow: QQQ-put-credit-spread | 31 | 97% | 91-100% | $14.11 | $5.12 | $+13.49 | 47.8% | 1 |
| shadow: SPY-call-credit-spread | 28 | 71% | 55-88% | $12.33 | $40.00 | $-2.62 | -10.6% | 4 |
| shadow: SPY-iron-condor | 7 | 71% | 38-100% | $14.76 | $17.74 | $+5.47 | 18.5% | 1 |
| shadow: SPY-put-credit-spread | 26 | 100% | 100-100% | $11.69 | $0.00 | $+11.69 | - | 0 |
