"""Research-only Morning Trend Breakout entry-quality strategy.

This module is deliberately NOT registered with the live scanner. It operates on
completed 5-minute underlying candles and is intended for offline replay/paper
validation. It never selects or trades an option contract.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import time

import numpy as np
import pandas as pd

from .indicators import add_indicators

SESSION_OPEN_MINUTE = 9 * 60 + 15


@dataclass(frozen=True)
class MorningBreakoutConfig:
    lookback: int = 20
    adx_min: float = 28.0
    rvol_min: float = 1.5
    body_frac_min: float = 0.50
    close_edge_frac: float = 0.30
    max_extension_atr: float = 0.75
    stop_atr: float = 2.5
    first_signal_close: time = time(9, 45)
    last_signal_close: time = time(11, 0)
    rsi_long_min: float | None = None
    rsi_short_max: float | None = None
    cost_pct_round_trip: float = 0.07


DEFAULT_CONFIG = MorningBreakoutConfig()


def _completed_15m_bias(frame: pd.DataFrame) -> pd.Series:
    """Map latest fully completed 15m close-vs-EMA20 bias onto each 5m bar.

    A 15m bucket is accepted only when its three expected 5m bars are present.
    Its value becomes available at the close of the third bar, never earlier.
    EMA20 is continuous across sessions; buckets are session-aligned from 09:15.
    """
    result = pd.Series(0, index=frame.index, dtype="int8")
    if frame.empty or not isinstance(frame.index, pd.DatetimeIndex):
        return result

    local = frame.index
    minute = local.hour * 60 + local.minute
    offset = minute - SESSION_OPEN_MINUTE
    valid = offset >= 0
    if not valid.any():
        return result

    work = pd.DataFrame({
        "close": pd.to_numeric(frame["close"], errors="coerce").to_numpy(),
        "day": [stamp.date() for stamp in local],
        "bucket": np.where(valid, offset // 15, -1),
        "stamp": local,
    }, index=local).loc[valid]
    records = []
    for _, group in work.groupby(["day", "bucket"], sort=True):
        stamps = list(group["stamp"])
        if len(stamps) != 3:
            continue
        first_minute = stamps[0].hour * 60 + stamps[0].minute
        expected = [first_minute, first_minute + 5, first_minute + 10]
        observed = [stamp.hour * 60 + stamp.minute for stamp in stamps]
        if observed != expected:
            continue
        close = float(group["close"].iloc[-1])
        if not math.isfinite(close):
            continue
        completed_at = stamps[-1] + pd.Timedelta(minutes=5)
        records.append((completed_at, close))

    if not records:
        return result
    bars = pd.DataFrame(records, columns=["completed_at", "close"]).set_index("completed_at")
    bars = bars[~bars.index.duplicated(keep="last")].sort_index()
    ema20 = bars["close"].ewm(span=20, adjust=False).mean()
    bias = np.sign(bars["close"] - ema20).astype("int8")

    five_minute_close_times = local + pd.Timedelta(minutes=5)
    positions = bias.index.searchsorted(five_minute_close_times, side="right") - 1
    values = np.zeros(len(frame), dtype="int8")
    available = positions >= 0
    values[available] = bias.to_numpy()[positions[available]]
    return pd.Series(values, index=frame.index, dtype="int8")


def add_morning_breakout_features(frame: pd.DataFrame) -> pd.DataFrame:
    """Add causal 5m indicators and completed-15m trend context."""
    if not isinstance(frame.index, pd.DatetimeIndex):
        raise ValueError("OHLCV frame must use a DatetimeIndex")
    required = {"open", "high", "low", "close", "volume"}
    missing = required - set(frame.columns)
    if missing:
        raise ValueError(f"OHLCV frame missing columns: {sorted(missing)}")
    out = add_indicators(frame)
    volume = pd.to_numeric(out["volume"], errors="coerce")
    prior_nonzero = volume.where(volume > 0).shift(1)
    out["rvol20"] = volume / prior_nonzero.rolling(20, min_periods=20).mean()
    out["bias15"] = _completed_15m_bias(out)
    return out


def evaluate_setup(
    frame: pd.DataFrame,
    position: int,
    config: MorningBreakoutConfig = DEFAULT_CONFIG,
) -> dict | None:
    """Return a qualified LONG/SHORT setup at a completed 5m candle, else None."""
    if position < config.lookback + 1 or position >= len(frame) - 1:
        return None
    row = frame.iloc[position]
    stamp = frame.index[position]
    if row.get("volume", 0) <= 0:
        return None
    close_time = (stamp + pd.Timedelta(minutes=5)).time()
    if not config.first_signal_close <= close_time <= config.last_signal_close:
        return None

    numeric = ("open", "high", "low", "close", "volume", "ema9", "ema21",
               "vwap", "adx", "pdi", "mdi", "atr", "rvol20", "bias15")
    try:
        values = {key: float(row[key]) for key in numeric}
    except (KeyError, TypeError, ValueError):
        return None
    if not all(math.isfinite(value) for value in values.values()):
        return None
    if values["atr"] <= 0 or values["close"] <= 0 or values["high"] <= values["low"]:
        return None
    if values["adx"] <= config.adx_min or values["rvol20"] <= config.rvol_min:
        return None

    prior = frame.iloc[position - config.lookback:position]
    prior_before = frame.iloc[position - config.lookback - 1:position - 1]
    if len(prior) != config.lookback or len(prior_before) != config.lookback:
        return None
    hh = float(pd.to_numeric(prior["high"], errors="coerce").max())
    ll = float(pd.to_numeric(prior["low"], errors="coerce").min())
    prior_hh = float(pd.to_numeric(prior_before["high"], errors="coerce").max())
    prior_ll = float(pd.to_numeric(prior_before["low"], errors="coerce").min())
    previous_close = float(frame["close"].iloc[position - 1])

    candle_range = values["high"] - values["low"]
    body_frac = abs(values["close"] - values["open"]) / candle_range
    close_pos = (values["close"] - values["low"]) / candle_range
    side = 0
    extension = 0.0

    if (values["close"] > hh and previous_close <= prior_hh
            and values["ema9"] > values["ema21"] and values["close"] > values["vwap"]
            and values["pdi"] > values["mdi"] and values["bias15"] > 0
            and values["close"] > values["open"]
            and body_frac >= config.body_frac_min
            and close_pos >= 1.0 - config.close_edge_frac):
        extension = (values["close"] - hh) / values["atr"]
        if extension <= config.max_extension_atr:
            side = 1
            if config.rsi_long_min is not None:
                rsi = float(row.get("rsi", float("nan")))
                if not math.isfinite(rsi) or rsi < config.rsi_long_min:
                    side = 0

    if (side == 0 and values["close"] < ll and previous_close >= prior_ll
            and values["ema9"] < values["ema21"] and values["close"] < values["vwap"]
            and values["mdi"] > values["pdi"] and values["bias15"] < 0
            and values["close"] < values["open"]
            and body_frac >= config.body_frac_min
            and close_pos <= config.close_edge_frac):
        extension = (ll - values["close"]) / values["atr"]
        if extension <= config.max_extension_atr:
            side = -1
            if config.rsi_short_max is not None:
                rsi = float(row.get("rsi", float("nan")))
                if not math.isfinite(rsi) or rsi > config.rsi_short_max:
                    side = 0

    if side == 0:
        return None
    return {
        "side": "LONG" if side > 0 else "SHORT",
        "side_sign": side,
        "signal_bar_ts": stamp,
        "signal_close_time": stamp + pd.Timedelta(minutes=5),
        "breakout_level": hh if side > 0 else ll,
        "atr": values["atr"],
        "adx": values["adx"],
        "rvol20": values["rvol20"],
        "body_frac": body_frac,
        "close_pos": close_pos,
        "extension_atr": extension,
    }


def _round_stop(entry: float, raw_stop: float, tick: float, side: int) -> float:
    if not math.isfinite(tick) or tick <= 0:
        return raw_stop
    units = raw_stop / tick
    return (math.floor(units + 1e-10) if side > 0 else math.ceil(units - 1e-10)) * tick


def replay_frame(
    symbol: str,
    frame: pd.DataFrame,
    tick: float = 0.05,
    config: MorningBreakoutConfig = DEFAULT_CONFIG,
    evaluation_from_date=None,
) -> list[dict]:
    """Causal one-signal-per-symbol/day replay; enter at next 5m candle open.

    Stops are underlying-price stops at 2.5x signal ATR. No profit target is used.
    If a stop is touched, it is filled at the stop; otherwise exit at session close.
    """
    if frame.empty:
        return []
    ind = add_morning_breakout_features(frame)
    rows = []
    signaled_days = set()
    i = max(config.lookback + 1, 45)
    while i < len(ind) - 1:
        stamp = ind.index[i]
        day = stamp.date()
        if day in signaled_days:
            i += 1
            continue
        if evaluation_from_date is not None and day < evaluation_from_date:
            i += 1
            continue
        setup = evaluate_setup(ind, i, config)
        if setup is None:
            i += 1
            continue

        entry_bar = i + 1
        entry_stamp = ind.index[entry_bar]
        if entry_stamp.date() != day or entry_stamp - stamp != pd.Timedelta(minutes=5):
            i += 1
            continue
        side = int(setup["side_sign"])
        entry = float(ind["open"].iloc[entry_bar])
        if not math.isfinite(entry) or entry <= 0:
            i += 1
            continue
        risk = config.stop_atr * float(setup["atr"])
        stop = _round_stop(entry, entry - side * risk, tick, side)
        risk_points = abs(entry - stop)
        if not math.isfinite(risk_points) or risk_points <= 0:
            i += 1
            continue

        session_positions = np.flatnonzero(ind.index.date == day)
        session_last_pos = int(session_positions[-1])
        exit_price = float(ind["close"].iloc[session_last_pos])
        exit_stamp = ind.index[session_last_pos] + pd.Timedelta(minutes=5)
        exit_reason = "SESSION_CLOSE"
        bars_held = 0
        for j in range(entry_bar, session_last_pos + 1):
            bar = ind.iloc[j]
            bars_held += 1
            touched = float(bar["low"]) <= stop if side > 0 else float(bar["high"]) >= stop
            if touched:
                # Respect adverse opening gaps through the stop instead of
                # assuming a fill at a better, stale stop price.
                bar_open = float(bar["open"])
                exit_price = min(bar_open, stop) if side > 0 else max(bar_open, stop)
                exit_stamp = ind.index[j] + pd.Timedelta(minutes=5)
                exit_reason = "STOP"
                break

        gross_pct = side * (exit_price - entry) / entry * 100.0
        net_pct = gross_pct - config.cost_pct_round_trip
        net_r = (side * (exit_price - entry) - config.cost_pct_round_trip * entry / 100.0) / risk_points
        rows.append({
            "symbol": symbol, "side": setup["side"],
            "signal_bar_ts": stamp.isoformat(), "entry_bar_ts": entry_stamp.isoformat(),
            "entry": entry, "stop": stop, "exit_bar_ts": exit_stamp.isoformat(),
            "exit": exit_price, "exit_reason": exit_reason, "bars_held": bars_held,
            "signal_atr": setup["atr"], "adx": setup["adx"], "rvol20": setup["rvol20"],
            "body_frac": setup["body_frac"], "close_pos": setup["close_pos"],
            "extension_atr": setup["extension_atr"], "gross_return_pct": gross_pct,
            "net_return_pct": net_pct, "net_r": net_r, "positive_net": net_pct > 0,
        })
        signaled_days.add(day)
        i = session_last_pos + 1
    return rows
