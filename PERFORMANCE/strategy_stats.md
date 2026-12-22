# Strategy stats

Generated 2026-12-22 14:05 AZ. Equity $2211.60. Daily hard max $104.80. Per-trade max loss $104.80. Streak-safe size (5 losses in a row <= daily max): $20.96 per trade.

Half-Kelly is shown for reference only and is never used for sizing. Win rates with n < 100 are not trustworthy.

Premium shadow: 994 hypothetical spreads logged, 137 would have passed max-loss + EV checks, 993 closed.

| strategy | n | win rate | 95% range | avg win | avg loss | EV/trade | half-Kelly (ref) | worst losing streak |
|---|---|---|---|---|---|---|---|---|
| paper: pm-break-retest | 1 | 0% | 0-0% | $0.00 | $24.48 | $-24.48 | - | 1 |
| paper: premium-credit-spreads/call-credit-spread | 3 | 100% | 100-100% | $10.21 | $0.00 | $+10.21 | - | 0 |
| paper: premium-credit-spreads/put-credit-spread | 17 | 100% | 100-100% | $10.64 | $0.00 | $+10.64 | - | 0 |
| shadow: IWM-call-credit-spread | 12 | 50% | 22-78% | $8.55 | $37.95 | $-14.70 | -86.0% | 6 |
| shadow: IWM-iron-condor | 2 | 50% | 0-100% | $5.76 | $14.24 | $-4.24 | -36.8% | 1 |
| shadow: IWM-put-credit-spread | 17 | 100% | 100-100% | $8.47 | $0.00 | $+8.47 | - | 0 |
| shadow: QQQ-call-credit-spread | 18 | 72% | 52-93% | $12.34 | $56.32 | $-6.73 | -27.3% | 3 |
| shadow: QQQ-iron-condor | 8 | 0% | 0-0% | $0.00 | $23.12 | $-23.12 | - | 8 |
| shadow: QQQ-put-credit-spread | 26 | 96% | 89-100% | $14.64 | $5.12 | $+13.88 | 47.4% | 1 |
| shadow: SPY-call-credit-spread | 24 | 67% | 48-86% | $13.51 | $40.00 | $-4.33 | -16.0% | 4 |
| shadow: SPY-iron-condor | 7 | 71% | 38-100% | $14.76 | $17.74 | $+5.47 | 18.5% | 1 |
| shadow: SPY-put-credit-spread | 23 | 100% | 100-100% | $12.10 | $0.00 | $+12.10 | - | 0 |
