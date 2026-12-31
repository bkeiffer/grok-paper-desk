# Strategy stats

Generated 2026-12-31 14:05 AZ. Equity $2368.32. Daily hard max $115.50. Per-trade max loss $115.50. Streak-safe size (5 losses in a row <= daily max): $23.10 per trade.

Half-Kelly is shown for reference only and is never used for sizing. Win rates with n < 100 are not trustworthy.

Premium shadow: 1967 hypothetical spreads logged, 189 would have passed max-loss + EV checks, 1962 closed.

| strategy | n | win rate | 95% range | avg win | avg loss | EV/trade | half-Kelly (ref) | worst losing streak |
|---|---|---|---|---|---|---|---|---|
| paper: pm-break-retest | 1 | 0% | 0-79% | $0.00 | $24.48 | $-24.48 | - | 1 |
| paper: premium-credit-spreads/call-credit-spread | 11 | 100% | 74-100% | $10.61 | $0.00 | $+10.61 | - | 0 |
| paper: premium-credit-spreads/put-credit-spread | 28 | 96% | 82-99% | $10.77 | $39.12 | $+8.99 | 41.7% | 1 |
| shadow: IWM-call-credit-spread | 12 | 50% | 25-75% | $8.55 | $37.95 | $-14.70 | -86.0% | 6 |
| shadow: IWM-iron-condor | 2 | 50% | 10-90% | $5.76 | $14.24 | $-4.24 | -36.8% | 1 |
| shadow: IWM-put-credit-spread | 21 | 100% | 84-100% | $8.21 | $0.00 | $+8.21 | - | 0 |
| shadow: QQQ-call-credit-spread | 29 | 79% | 62-90% | $11.92 | $52.79 | $-1.46 | -6.1% | 3 |
| shadow: QQQ-iron-condor | 8 | 0% | 0-32% | $0.00 | $23.12 | $-23.12 | - | 8 |
| shadow: QQQ-put-credit-spread | 43 | 95% | 84-99% | $13.37 | $21.62 | $+11.74 | 43.9% | 1 |
| shadow: SPY-call-credit-spread | 32 | 75% | 58-87% | $12.01 | $40.00 | $-1.00 | -4.1% | 4 |
| shadow: SPY-iron-condor | 7 | 71% | 36-92% | $14.76 | $17.74 | $+5.47 | 18.5% | 1 |
| shadow: SPY-put-credit-spread | 35 | 97% | 86-100% | $11.59 | $42.12 | $+10.05 | 43.4% | 1 |
