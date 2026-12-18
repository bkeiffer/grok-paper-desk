# Strategy stats

Generated 2026-12-18 14:05 AZ. Equity $2072.16. Daily hard max $102.23. Per-trade max loss $102.23. Streak-safe size (5 losses in a row <= daily max): $20.45 per trade.

Half-Kelly is shown for reference only and is never used for sizing. Win rates with n < 100 are not trustworthy.

Premium shadow: 627 hypothetical spreads logged, 113 would have passed max-loss + EV checks, 627 closed.

| strategy | n | win rate | 95% range | avg win | avg loss | EV/trade | half-Kelly (ref) | worst losing streak |
|---|---|---|---|---|---|---|---|---|
| paper: pm-break-retest | 1 | 0% | 0-0% | $0.00 | $24.48 | $-24.48 | - | 1 |
| paper: premium-credit-spreads/put-credit-spread | 7 | 100% | 100-100% | $10.31 | $0.00 | $+10.31 | - | 0 |
| shadow: IWM-call-credit-spread | 12 | 50% | 22-78% | $8.55 | $37.95 | $-14.70 | -86.0% | 6 |
| shadow: IWM-iron-condor | 2 | 50% | 0-100% | $5.76 | $14.24 | $-4.24 | -36.8% | 1 |
| shadow: IWM-put-credit-spread | 16 | 100% | 100-100% | $8.69 | $0.00 | $+8.69 | - | 0 |
| shadow: QQQ-call-credit-spread | 13 | 62% | 35-88% | $14.00 | $56.32 | $-13.04 | -46.6% | 3 |
| shadow: QQQ-iron-condor | 8 | 0% | 0-0% | $0.00 | $23.12 | $-23.12 | - | 8 |
| shadow: QQQ-put-credit-spread | 23 | 96% | 87-100% | $14.88 | $5.12 | $+14.01 | 47.1% | 1 |
| shadow: SPY-call-credit-spread | 19 | 63% | 42-85% | $14.21 | $41.41 | $-6.28 | -22.1% | 4 |
| shadow: SPY-iron-condor | 7 | 71% | 38-100% | $14.76 | $17.74 | $+5.47 | 18.5% | 1 |
| shadow: SPY-put-credit-spread | 13 | 100% | 100-100% | $13.50 | $0.00 | $+13.50 | - | 0 |
