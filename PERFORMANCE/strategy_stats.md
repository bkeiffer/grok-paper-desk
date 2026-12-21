# Strategy stats

Generated 2026-12-21 14:05 AZ. Equity $2095.92. Daily hard max $103.61. Per-trade max loss $103.61. Streak-safe size (5 losses in a row <= daily max): $20.72 per trade.

Half-Kelly is shown for reference only and is never used for sizing. Win rates with n < 100 are not trustworthy.

Premium shadow: 804 hypothetical spreads logged, 121 would have passed max-loss + EV checks, 799 closed.

| strategy | n | win rate | 95% range | avg win | avg loss | EV/trade | half-Kelly (ref) | worst losing streak |
|---|---|---|---|---|---|---|---|---|
| paper: pm-break-retest | 1 | 0% | 0-0% | $0.00 | $24.48 | $-24.48 | - | 1 |
| paper: premium-credit-spreads/put-credit-spread | 9 | 100% | 100-100% | $10.66 | $0.00 | $+10.66 | - | 0 |
| shadow: IWM-call-credit-spread | 12 | 50% | 22-78% | $8.55 | $37.95 | $-14.70 | -86.0% | 6 |
| shadow: IWM-iron-condor | 2 | 50% | 0-100% | $5.76 | $14.24 | $-4.24 | -36.8% | 1 |
| shadow: IWM-put-credit-spread | 16 | 100% | 100-100% | $8.69 | $0.00 | $+8.69 | - | 0 |
| shadow: QQQ-call-credit-spread | 15 | 67% | 43-90% | $13.28 | $56.32 | $-9.92 | -37.3% | 3 |
| shadow: QQQ-iron-condor | 8 | 0% | 0-0% | $0.00 | $23.12 | $-23.12 | - | 8 |
| shadow: QQQ-put-credit-spread | 24 | 96% | 88-100% | $14.71 | $5.12 | $+13.88 | 47.2% | 1 |
| shadow: SPY-call-credit-spread | 21 | 67% | 46-87% | $14.17 | $41.41 | $-4.36 | -15.4% | 4 |
| shadow: SPY-iron-condor | 7 | 71% | 38-100% | $14.76 | $17.74 | $+5.47 | 18.5% | 1 |
| shadow: SPY-put-credit-spread | 16 | 100% | 100-100% | $13.26 | $0.00 | $+13.26 | - | 0 |
