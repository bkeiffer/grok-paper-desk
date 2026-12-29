# Strategy stats

Generated 2026-12-29 14:05 AZ. Equity $2349.04. Daily hard max $115.52. Per-trade max loss $115.52. Streak-safe size (5 losses in a row <= daily max): $23.10 per trade.

Half-Kelly is shown for reference only and is never used for sizing. Win rates with n < 100 are not trustworthy.

Premium shadow: 1619 hypothetical spreads logged, 166 would have passed max-loss + EV checks, 1618 closed.

| strategy | n | win rate | 95% range | avg win | avg loss | EV/trade | half-Kelly (ref) | worst losing streak |
|---|---|---|---|---|---|---|---|---|
| paper: pm-break-retest | 1 | 0% | 0-79% | $0.00 | $24.48 | $-24.48 | - | 1 |
| paper: premium-credit-spreads/call-credit-spread | 10 | 100% | 72-100% | $10.18 | $0.00 | $+10.18 | - | 0 |
| paper: premium-credit-spreads/put-credit-spread | 23 | 100% | 86-100% | $10.75 | $0.00 | $+10.75 | - | 0 |
| shadow: IWM-call-credit-spread | 12 | 50% | 25-75% | $8.55 | $37.95 | $-14.70 | -86.0% | 6 |
| shadow: IWM-iron-condor | 2 | 50% | 10-90% | $5.76 | $14.24 | $-4.24 | -36.8% | 1 |
| shadow: IWM-put-credit-spread | 17 | 100% | 82-100% | $8.47 | $0.00 | $+8.47 | - | 0 |
| shadow: QQQ-call-credit-spread | 27 | 78% | 59-89% | $11.59 | $52.79 | $-2.71 | -11.7% | 3 |
| shadow: QQQ-iron-condor | 8 | 0% | 0-32% | $0.00 | $23.12 | $-23.12 | - | 8 |
| shadow: QQQ-put-credit-spread | 35 | 97% | 86-100% | $13.79 | $5.12 | $+13.25 | 48.0% | 1 |
| shadow: SPY-call-credit-spread | 29 | 72% | 54-85% | $12.31 | $40.00 | $-2.12 | -8.6% | 4 |
| shadow: SPY-iron-condor | 7 | 71% | 36-92% | $14.76 | $17.74 | $+5.47 | 18.5% | 1 |
| shadow: SPY-put-credit-spread | 29 | 100% | 88-100% | $11.29 | $0.00 | $+11.29 | - | 0 |
