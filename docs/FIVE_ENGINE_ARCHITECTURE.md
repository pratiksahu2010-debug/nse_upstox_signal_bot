# Five-Engine Research Bot — Architecture Blueprint

**Status:** Blueprint only — no production runtime changes, no Render/Neon changes, no orders.
**Target repository:** pratiksahu2010-debug/nse_upstox_signal_bot
**Base:** main
**Working branch:** research/five-engine-modular-blueprint

## 1. Objective

Replace the strategy/bot layer with five independent, research-only signal engines:

- A — EMA crossover
- D — Donchian breakout
- G — opening-range breakout
- Morning V1 — morning trend breakout
- Hybrid — hybrid CALL/PUT

The engines share market data, validated candles, indicator calculations, replay infrastructure, outcome tracking, and persistence adapters. They do **not** share entry rules, thresholds, per-engine state, cooldowns, or performance statistics.

This is a modular strategy redesign, not a rewrite of the broker, WebSocket, database, web server, or Telegram infrastructure.

## 2. Non-negotiable preservation boundary

Keep existing infrastructure and contracts unless a later migration step proves a specific adapter change is necessary:

- Upstox Market Data Feed V3 WebSocket, reconnect/resubscribe, quote cache and health telemetry.
- Upstox REST candle/instrument source and the existing completed-5-minute candle eligibility/freshness rules.
- Dhan fallback, provider rate limiting, retry/backoff and provider-health logic.
- Fixed/validated instrument universe and option-contract resolver.
- Neon PostgreSQL connection, schema migration discipline, event/outcome storage and scanner lease.
- FastAPI health/readiness/admin endpoints and one-worker scanner model.
- Telegram Bot API getUpdates polling; no webhook migration.
- Render service definition, Python runtime, start command, health check and environment variables.
- Signal-only safety: no order placement, modification, cancellation or execution code may be introduced or enabled.

**WebSocket rule:** ticks remain supplemental quote/feed-health data. A tick must never be treated as a completed 5-minute candle or trigger an engine. All five engines evaluate only finalized, validated 5-minute underlying OHLCV bars.

**Production isolation:** no engine is enabled for live Telegram dispatch by this redesign. Research outputs go to research storage/CSV and optional explicitly labelled paper notifications only after a separate approval.

## 3. Target package structure

```text
app/
  core/
    __init__.py
    models.py              # Bar, FeatureSet, EngineSignal, Evaluation, EngineContext
    clock.py               # IST/session calendar and completed-bar eligibility
    validation.py          # OHLCV, freshness, gap and warm-up checks
    indicators.py          # shared causal indicator calculations
    features.py            # shared immutable per-bar feature snapshot
    registry.py            # explicit engine registry; no implicit auto-enable
    dispatcher.py          # evaluate enabled research engines on one completed bar
    dedupe.py              # event identity and overlap grouping, not strategy gating
  engines/
    __init__.py
    base.py                # StrategyEngine protocol and common result contract
    engine_a.py
    engine_d.py
    engine_g.py
    morning_v1.py
    hybrid.py
    configs.py              # versioned engine-specific parameters
  research/
    replay.py               # chronological replay runner
    execution.py            # common next-bar-open fill and stop/target simulation
    metrics.py              # trade count, win rate, expectancy, PF, drawdown, MFE/MAE
    splits.py                # chronological train/validation/test partitioning
    overlap.py               # same-symbol/time event clustering
    reports.py               # per-engine and per-direction report output
  adapters/
    market_data.py           # façade over existing Upstox/Dhan candle providers
    websocket.py             # thin adapter over existing UpstoxMarketStream
    repository.py            # research persistence adapter over Neon/event store
    telegram.py              # existing polling/formatting adapter; not engine logic
  runtime/
    ...                      # existing web, scheduler, scanner lease and lifecycle
tests/
  core/
  engines/
  research/
  integration/
docs/
  FIVE_ENGINE_ARCHITECTURE.md
```

The structure is the target, not a mandate to move every current file immediately. Migration is incremental and import-compatible. Existing modules remain until all callers and tests have been migrated.

## 4. Shared data contract

Each finalized 5-minute bar is immutable and includes:

- symbol and instrument key
- candle start/end timestamps in Asia/Kolkata
- OHLCV and source/provider metadata
- validation status and freshness
- deterministic bar ID

A shared FeatureSet is computed once per symbol/bar and passed read-only to each engine. Initial common fields include EMA9, EMA21, EMA21 slope, session VWAP, RSI14, ADX14, +DI, -DI, ATR14, rolling volume/RVOL, prior highs/lows and candle-shape measures. Engine-specific features (e.g. Donchian channel, opening range, completed 15-minute bias) are calculated causally by the engine feature helper or a shared feature extension.

Never use the current incomplete bar, future rows, forward-filled future values, or a 15-minute bucket before all three constituent 5-minute bars have closed. Warm-up bars may inform indicators but may not produce trades.

## 5. Engine interface

Each engine implements a small deterministic interface:

- `engine_id` and `strategy_version`
- `required_warmup_bars`
- `evaluate(context, features) -> Evaluation`
- `config` (immutable, versioned)
- optional per-symbol state serialization only when the rule truly needs state

Evaluation returns zero or one candidate for a symbol/bar/direction, with:
- engine ID and version
- symbol, side (CALL/PUT), signal-bar timestamp and deterministic signal ID
- entry reference (normally next completed bar open in replay)
- invalidation reason / gate diagnostics
- stop and target policy identifiers, not hard-coded cross-engine assumptions
- feature snapshot and parameter/config hash

No engine imports another engine. No engine calls broker, database, Telegram, network, scheduler or filesystem APIs. No engine mutates shared feature data.

## 6. Engine specifications (initial frozen V1 definitions)

### A — EMA crossover

- Evaluate completed 5-minute candles only.
- Fresh EMA9/EMA21 crossover within the previous 1–3 completed same-session candles.
- CALL: bullish crossover, close above session VWAP, RSI 52–68, ADX >= 20, +DI > -DI.
- PUT: bearish crossover, close below session VWAP, RSI 32–48, ADX >= 20, -DI > +DI.
- Freshness, same-session reset and duplicate suppression are engine-local.

### D — Donchian breakout

- Previous 12 completed bars define the Donchian high/low; exclude current bar from the channel.
- CALL: close breaks above prior 12-bar high; EMA/VWAP alignment, RSI > 55, ADX > 18, RVOL >= 1.5.
- PUT: close breaks below prior 12-bar low; inverse EMA/VWAP alignment, RSI < 45, ADX > 18, RVOL >= 1.5.
- Breakout must be fresh; do not count a close already outside the channel on prior bar as a new breakout.

### G — opening-range breakout

- Opening range is the first three completed 5-minute bars (09:15–09:30 IST).
- Evaluate only after the opening range is complete.
- CALL: close breaks above opening-range high with EMA9 > EMA21, close > VWAP and directional RSI/ADX/DI confirmation.
- PUT: close breaks below opening-range low with inverse confirmations.
- Opening range resets each trading session; no prior-day leakage.

### Morning V1 — morning trend breakout

- Signal candle close window 09:45–11:00 IST.
- Fresh break of prior 20-bar high/low, excluding current bar.
- EMA9/21 and VWAP directional alignment.
- RVOL > 1.5; ADX > 28; directional DI.
- Completed 15-minute close vs EMA20 bias only; use only after all three constituent 5-minute bars have closed.
- Candle body >= 50% of range; close in outer 30% of range.
- Breakout extension <= 0.75 ATR.
- One signal per symbol per session/day.
- Native V1 stop experiment: 2.5 ATR. For fair entry-quality comparison, also replay with the common baseline exit model.

### Hybrid — hybrid CALL/PUT

- Keep the previously researched Hybrid rules as a separate engine and encode them in a versioned config.
- Research baseline: completed 5-minute bars; fresh directional EMA cross; close/VWAP and DI direction; ADX >= 30; RSI bands (CALL 55–62, PUT 35–50); ATR% <= 0.40%; EMA gap <= 0.05%; session window 10:00–14:00 IST.
- CALL additionally requires RVOL >= 1.0 and VWAP distance <= 0.30%.
- PUT tiering: Tier A if RVOL >= 1.0 OR VWAP distance <= 0.30%; otherwise Tier B. Preserve tier as metadata; do not silently mix tiers in summary metrics.
- These are research starting parameters, not promised performance and not approved production thresholds. Verify exact implementation against the historical research source before coding.

If source research documents differ from this blueprint, record the discrepancy and stop that engine's implementation for clarification rather than silently changing its rules.

## 7. Independent engine state and event identity

State key: (engine_id, strategy_version, symbol, session_date). State and cooldowns never leak between engines.

Signal identity: hash(engine_id, strategy_version, symbol, side, signal_bar_end). Store all raw engine candidates, including overlaps. A separate overlap-group ID can cluster signals from different engines for portfolio-level analysis; it must not erase the engine-specific records.

A signal from A and D on the same symbol/bar is two research observations, but not two independent portfolio trades. Reports must show:
1. per-engine standalone results;
2. per-engine CALL and PUT results;
3. overlap/consensus cohorts;
4. deduplicated portfolio simulation with an explicit conflict policy.

## 8. Fair replay protocol

- Use validated underlying OHLCV only; do not label underlying R as option-premium profit.
- Entry: next 5-minute candle open after the signal bar.
- Baseline exit for cross-engine entry comparison: SL 1.2 ATR, target 1.5R, maximum 12 bars, no overnight; stop-first if stop and target are both touched in one candle; session-end exit.
- Run Morning V1's native 2.5 ATR stop as a separate exit-policy experiment, not mixed into the entry comparison.
- Include realistic configured cost/slippage assumptions and disclose them.
- Use chronological train/validation/final-test splits. Do not tune on final test. Keep symbol/session manifests and config hashes with every run.
- Report sample size, win rate, expectancy in R, profit factor, max drawdown, average win/loss, MFE/MAE, time-in-trade, per-symbol concentration, per-session distribution and engine overlap.
- Never claim a minimum win rate or profitability before out-of-sample evidence supports it.

## 9. Migration sequence — one step at a time

**Phase 0 — blueprint (this commit):** document target architecture, preservation boundary, engine contracts and test gates. No runtime code changes.

**Phase 1 — inventory and compatibility tests:** map every import/caller of current engine, Normal module, research scripts, storage, Telegram and runtime. Add/confirm contract tests around WebSocket lifecycle, candle freshness, provider failover, DB persistence, health endpoints and signal-only guard. No strategy deletions.

**Phase 2 — shared core:** add typed models, immutable feature snapshot, engine protocol and registry. Keep old Normal path intact. Unit-test completed-bar-only semantics, deterministic IDs and no-lookahead.

**Phase 3 — research dispatcher and replay:** implement engine-independent chronological dispatcher and shared execution/metrics. Run a no-op engine and fixture-based replay before adding strategies.

**Phase 4 — engines one by one:** A, then D, then G, then Morning V1, then Hybrid. For each: port exact frozen rules, add unit tests, run fixture tests, run full historical replay, inspect per-direction/per-symbol results and save report. Do not start the next engine until the current engine passes its acceptance gate.

**Phase 5 — integration:** connect research dispatcher to the existing completed-candle pipeline in shadow/research-only mode. Preserve current production dispatch separately and disabled for this new engine set. Verify WebSocket health and data path remain unchanged.

**Phase 6 — retirement:** only after reference tests and dependency audit, remove obsolete strategy code and dead imports. Never delete shared data, broker, database, Telegram, health, scheduler, WebSocket, fallback or migration code as “old bot code”. Preserve historical tables and research artefacts.

**Phase 7 — production decision:** only after independent approval, review paper results and decide whether any one engine is eligible for a production adapter. No automatic promotion, deployment or environment changes.

## 10. Acceptance gates for every phase

- Python 3.11 import/compile succeeds.
- Unit and integration tests pass.
- No network/broker/Telegram calls from strategy unit tests.
- Only completed 5-minute bars can produce candidates.
- No future leakage in indicators, 15m bias, entry fill or outcome labels.
- Identical inputs/config produce identical signal IDs and replay results.
- Per-engine state and metrics remain isolated.
- Duplicate and overlap handling is deterministic.
- WebSocket reconnect/resubscribe, Dhan failover, rate limits, Neon persistence, Telegram polling, health/readiness and single-scanner lease tests remain green.
- `orders_enabled=false` / no order APIs remain enforced.
- No Render/Neon configuration or service changes in this project phase.

## 11. Explicitly out of scope

- No order execution or broker order endpoints.
- No WebSocket replacement or conversion of ticks into candles.
- No change to Upstox/Dhan provider priority or rate limits.
- No new Neon project/schema migration unless a reviewed migration proves necessary.
- No Render Blueprint sync/approval, deploy, restart, service resize or environment-variable edits.
- No automatic Telegram alerts from research engines.
- No promise that five engines will improve returns; performance must be established independently and out of sample.
