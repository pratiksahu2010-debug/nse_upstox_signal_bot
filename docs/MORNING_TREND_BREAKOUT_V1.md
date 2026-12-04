# Morning Trend Breakout — Entry Quality V1 (Research Only)

## Status and safety

This is a separate research strategy. It is **not registered with the production
scanner**, does not replace or modify the Normal module, and does not send
Telegram alerts. It is not an order-execution strategy. No Render environment
variable or Neon schema is required.

All calculations use underlying NSE stock OHLCV candles. Results are not option
premium returns and cannot establish the 6–7% option-premium objective.

## Entry rules

Evaluate only completed 5-minute candles. The signal candle must close between
09:45 and 11:00 IST. Ignore zero-volume candles. Enter at the next 5-minute
candle open. Permit one signal per symbol per trading day.

### LONG

- Fresh close above the previous 20-candle high (current candle excluded);
  previous close must be at or below the previous candle's 20-bar high.
- EMA9 > EMA21 and close > session VWAP.
- Volume ratio > 1.5, where current volume is divided by the mean of the
  preceding 20 non-zero 5-minute candle volumes.
- ADX14 > 28 and +DI > -DI.
- The latest fully completed 15-minute close is above its EMA20.
- Bullish candle, body at least 50% of range, close in the upper 30% of range.
- Breakout extension no greater than 0.75 ATR above the previous 20-bar high.

### SHORT

Use the exact mirror conditions: fresh close below the previous 20-candle low,
EMA9 < EMA21, close below VWAP, -DI > +DI, completed 15-minute close below
EMA20, bearish candle, body at least 50%, close in the lower 30%, and extension
no greater than 0.75 ATR below the previous 20-bar low.

RSI 55/45 is intentionally not mandatory in V1: the prior research comparison
reported it as redundant, but it can be re-enabled in the config for a controlled
test.

## Risk and exits

- Stop: 2.5 × signal ATR from the next-candle-open entry.
- No fixed profit target; exit at stop or the final available candle of the
  trading session.
- If a stop is touched, stop-first treatment is used; adverse gaps through the stop fill at the bar open.
- Assumed round-trip cost defaults to 0.07% of underlying entry price and can be
  changed with the replay CLI. It is an assumption, not broker-verified cost.
- Stop prices are rounded away from entry to the supplied underlying tick size.

## Reproducible replay

Prepare one validated SYMBOL.csv per underlying with columns
timestamp,open,high,low,close,volume, and (recommended) a quality summary from
the historical 5m audit.

~~~bash
python -m scripts.replay_morning_breakout \
  --input-dir research_data/nse_5m \
  --output research_results/morning_breakout_v1.csv \
  --evaluation-from-date 2026-10-28 \
  --warmup-sessions 6
~~~

The script writes one row per trade and prints LONG/SHORT metrics. If a
symbol_summary.csv from the historical data-quality audit is available, pass it
with --quality-summary to require every input symbol to have PASS status. Use
at least six distinct prior sessions as warm-up and use a later chronological
period as the scored holdout. Do not select thresholds on the holdout.

## Validation gates before any live integration

1. Run the historical replay and preserve the input manifest and output CSV.
2. Check per-symbol concentration and chronological out-of-sample sessions.
3. Compare 0.50, 0.75 and 1.00 ATR extension caps without changing other rules.
4. Obtain historical individual option-contract premium candles before making
   claims about option premium returns.
5. Paper-trade before considering any live scanner integration.

The strategy is intentionally not wired into app/engine.py. Live integration
requires a separate review of next-candle entry timing, persistence, dedupe,
cooldown, option selection, alert and outcome tracking.
