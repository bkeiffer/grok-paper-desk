# Strategy stats

Generated 2026-12-16 14:05 AZ. Equity $2000.00. Daily hard max $100.00. Per-trade max loss $100.00. Streak-safe size (5 losses in a row <= daily max): $20.00 per trade.

Half-Kelly is shown for reference only and is never used for sizing. Win rates with n < 100 are not trustworthy.

Premium shadow: 230 hypothetical spreads logged, 90 would have passed max-loss + EV checks, 230 closed.

| strategy | n | win rate | 95% range | avg win | avg loss | EV/trade | half-Kelly (ref) | worst losing streak |
|---|---|---|---|---|---|---|---|---|
| paper: pm-break-retest | 1 | 0% | 0-0% | $0.00 | $24.48 | $-24.48 | - | 1 |
| shadow: IWM-call-credit-spread | 10 | 40% | 10-70% | $7.88 | $37.95 | $-19.62 | -124.5% | 6 |
| shadow: IWM-iron-condor | 2 | 50% | 0-100% | $5.76 | $14.24 | $-4.24 | -36.8% | 1 |
| shadow: IWM-put-credit-spread | 14 | 100% | 100-100% | $9.17 | $0.00 | $+9.17 | - | 0 |
| shadow: QQQ-call-credit-spread | 12 | 58% | 30-86% | $14.88 | $56.32 | $-14.79 | -49.7% | 3 |
| shadow: QQQ-iron-condor | 8 | 0% | 0-0% | $0.00 | $23.12 | $-23.12 | - | 8 |
| shadow: QQQ-put-credit-spread | 18 | 94% | 84-100% | $15.47 | $5.12 | $+14.32 | 46.3% | 1 |
| shadow: SPY-call-credit-spread | 12 | 42% | 14-70% | $16.48 | $41.41 | $-17.29 | -52.4% | 4 |
| shadow: SPY-iron-condor | 6 | 67% | 29-100% | $12.01 | $17.74 | $+2.09 | 8.7% | 1 |
| shadow: SPY-put-credit-spread | 8 | 100% | 100-100% | $17.00 | $0.00 | $+17.00 | - | 0 |
