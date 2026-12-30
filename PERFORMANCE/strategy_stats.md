# Strategy stats

Generated 2026-12-30 14:06 AZ. Equity $2309.92. Daily hard max $117.45. Per-trade max loss $117.45. Streak-safe size (5 losses in a row <= daily max): $23.49 per trade.

Half-Kelly is shown for reference only and is never used for sizing. Win rates with n < 100 are not trustworthy.

Premium shadow: 1772 hypothetical spreads logged, 177 would have passed max-loss + EV checks, 1759 closed.

| strategy | n | win rate | 95% range | avg win | avg loss | EV/trade | half-Kelly (ref) | worst losing streak |
|---|---|---|---|---|---|---|---|---|
| paper: pm-break-retest | 1 | 0% | 0-79% | $0.00 | $24.48 | $-24.48 | - | 1 |
| paper: premium-credit-spreads/call-credit-spread | 10 | 100% | 72-100% | $10.18 | $0.00 | $+10.18 | - | 0 |
| paper: premium-credit-spreads/put-credit-spread | 24 | 96% | 80-99% | $10.75 | $39.12 | $+8.67 | 40.3% | 1 |
| shadow: IWM-call-credit-spread | 12 | 50% | 25-75% | $8.55 | $37.95 | $-14.70 | -86.0% | 6 |
| shadow: IWM-iron-condor | 2 | 50% | 10-90% | $5.76 | $14.24 | $-4.24 | -36.8% | 1 |
| shadow: IWM-put-credit-spread | 20 | 100% | 84-100% | $8.33 | $0.00 | $+8.33 | - | 0 |
| shadow: QQQ-call-credit-spread | 27 | 78% | 59-89% | $11.59 | $52.79 | $-2.71 | -11.7% | 3 |
| shadow: QQQ-iron-condor | 8 | 0% | 0-32% | $0.00 | $23.12 | $-23.12 | - | 8 |
| shadow: QQQ-put-credit-spread | 38 | 95% | 83-98% | $13.63 | $21.62 | $+11.77 | 43.2% | 1 |
| shadow: SPY-call-credit-spread | 31 | 74% | 57-86% | $11.92 | $40.00 | $-1.47 | -6.2% | 4 |
| shadow: SPY-iron-condor | 7 | 71% | 36-92% | $14.76 | $17.74 | $+5.47 | 18.5% | 1 |
| shadow: SPY-put-credit-spread | 32 | 100% | 89-100% | $11.44 | $0.00 | $+11.44 | - | 0 |
