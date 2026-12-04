# Morning Trend Breakout V1 — 144-stock replay comparison

**Status:** Research only. No live scanner registration, Render deployment, Neon write, Telegram alert, or order execution.

## Dataset and replay method

- Input: user-provided `nse-historical-5m-2026-10-19-to-2026-12-02.zip`
- 144 NSE stock symbols; 2,264 5-minute OHLCV rows per symbol (326,016 rows total)
- 31 observed sessions from 19 Oct to 2 Dec 2026, including the 8 Nov Muhurat session
- Warm-up: six sessions, 19–27 Oct
- Training: 28 Oct–17 Nov (15 observed sessions)
- Chronological holdout: 18 Nov–2 Dec (10 observed sessions)
- Indicators reproduced from `app/indicators.py`: EMA9/21, Wilder RSI14/ADX14/ATR14, session VWAP, first-session-bar TR=H-L and zero directional movement
- 15-minute context: only complete three-bar 15m buckets; EMA20 is continuous across sessions
- Signal close window: 09:45–11:00 IST; entry at next 5m candle open
- One trade per symbol per day; stop = 2.5 × signal ATR; no target; stop-first; adverse gaps fill at bar open; otherwise exit at session close
- Assumed round-trip cost: 0.07% of underlying entry price

The replay calculations use the same entry conditions and indicator definitions as the merged research module. Results below are underlying-price returns, not option-premium returns.

## Four controlled test cases

Only one dimension changes per test. All other settings remain fixed.

1. **V1 baseline:** ADX > 28, RVOL > 1.5, completed 15m bias, body ≥ 50%, close in outer 30%, extension ≤ 0.75 ATR.
2. **Tighter entry:** baseline with extension cap reduced to 0.50 ATR.
3. **Looser entry:** baseline with extension cap increased to 1.00 ATR.
4. **Lower ADX floor:** baseline with ADX floor reduced from 28 to 24.

## Results

All returns are percentage points of the underlying price per trade, after the assumed 0.07% round-trip cost.

| Test case | Period | Trades | Win rate | Avg net/trade | Profit factor |
|---|---:|---:|---:|---:|---:|
| V1 baseline | Training | 11 | 27.27% | -0.3170% | 0.404 |
| V1 baseline | Holdout | 11 | 54.55% | +0.2163% | 2.049 |
| V1 baseline | All scored | 22 | 40.91% | -0.0503% | 0.864 |
| Extension 0.50 ATR | Training | 8 | 25.00% | -0.3115% | 0.481 |
| Extension 0.50 ATR | Holdout | 6 | 66.67% | +0.3285% | 2.997 |
| Extension 0.50 ATR | All scored | 14 | 42.86% | -0.0372% | 0.910 |
| Extension 1.00 ATR | Training | 15 | 20.00% | -0.4854% | 0.245 |
| Extension 1.00 ATR | Holdout | 15 | 53.33% | +0.1978% | 1.843 |
| Extension 1.00 ATR | All scored | 30 | 36.67% | -0.1438% | 0.672 |
| ADX > 24 | Training | 13 | 30.77% | -0.3304% | 0.370 |
| ADX > 24 | Holdout | 14 | 57.14% | +0.2700% | 2.156 |
| ADX > 24 | All scored | 27 | 44.44% | -0.0191% | 0.949 |

## Interpretation

- None of the four variants is positive across the complete scored period; all-period profit factor remains below 1.
- The 0.50 ATR extension cap is the strongest of these four on the holdout, but that holdout contains only six trades and its training result is negative. This is not enough evidence to select it for production.
- Lowering ADX to 24 increased trade count but did not make the all-period result positive.
- The 1.00 ATR cap admitted more trades but had the weakest all-period average return and profit factor.
- Diagnostic toggles for removing the 15m bias and adding RSI 55/45 produced no change in the trade set on this particular archive. This is a sample observation, not proof that those filters are universally redundant.

## Decision

**Do not activate or deploy this strategy yet.** Retain V1 as a research baseline. The current archive is too short and the scored trade counts are too small to establish a durable edge. Extend the out-of-sample sample across more sessions and symbols before choosing thresholds.

The 6–7% objective is a return on option premium per completed trade. This underlying-only archive contains no historical option premium candles, bid/ask quotes, or option-chain replay, so it cannot test or validate that objective. Obtain historical individual stock-option contract data and then replay the actual selected expiry/strike with premium-side costs, slippage, and conservative intrabar execution.

