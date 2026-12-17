# Strategy stats

Generated 2026-12-17 14:05 AZ. Equity $2044.52. Daily hard max $100.00. Per-trade max loss $100.00. Streak-safe size (5 losses in a row <= daily max): $20.00 per trade.

Half-Kelly is shown for reference only and is never used for sizing. Win rates with n < 100 are not trustworthy.

Premium shadow: 431 hypothetical spreads logged, 104 would have passed max-loss + EV checks, 431 closed.

| strategy | n | win rate | 95% range | avg win | avg loss | EV/trade | half-Kelly (ref) | worst losing streak |
|---|---|---|---|---|---|---|---|---|
| paper: pm-break-retest | 1 | 0% | 0-0% | $0.00 | $24.48 | $-24.48 | - | 1 |
| paper: premium-credit-spreads/put-credit-spread | 4 | 100% | 100-100% | $11.13 | $0.00 | $+11.13 | - | 0 |
| shadow: IWM-call-credit-spread | 11 | 46% | 16-75% | $7.48 | $37.95 | $-17.30 | -115.7% | 6 |
| shadow: IWM-iron-condor | 2 | 50% | 0-100% | $5.76 | $14.24 | $-4.24 | -36.8% | 1 |
| shadow: IWM-put-credit-spread | 16 | 100% | 100-100% | $8.69 | $0.00 | $+8.69 | - | 0 |
| shadow: QQQ-call-credit-spread | 13 | 62% | 35-88% | $14.00 | $56.32 | $-13.04 | -46.6% | 3 |
| shadow: QQQ-iron-condor | 8 | 0% | 0-0% | $0.00 | $23.12 | $-23.12 | - | 8 |
| shadow: QQQ-put-credit-spread | 21 | 95% | 86-100% | $15.43 | $5.12 | $+14.45 | 46.8% | 1 |
| shadow: SPY-call-credit-spread | 17 | 59% | 35-82% | $13.88 | $41.41 | $-8.88 | -32.0% | 4 |
| shadow: SPY-iron-condor | 6 | 67% | 29-100% | $12.01 | $17.74 | $+2.09 | 8.7% | 1 |
| shadow: SPY-put-credit-spread | 10 | 100% | 100-100% | $15.48 | $0.00 | $+15.48 | - | 0 |
