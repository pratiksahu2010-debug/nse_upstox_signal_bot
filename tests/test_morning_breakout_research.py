from datetime import time

import pandas as pd

from app.morning_breakout_research import (
    DEFAULT_CONFIG,
    MorningBreakoutConfig,
    _completed_15m_bias,
    evaluate_setup,
    replay_frame,
)


def _setup_frame(side="LONG"):
    prior_day = pd.date_range("2026-11-30 09:15", periods=40, freq="5min", tz="Asia/Kolkata")
    today = pd.date_range("2026-12-01 09:15", periods=12, freq="5min", tz="Asia/Kolkata")
    index = prior_day.append(today)
    frame = pd.DataFrame({
        "open": 100.0, "high": 101.0, "low": 99.0, "close": 100.0,
        "volume": 1000.0, "ema9": 101.0, "ema21": 100.0, "vwap": 100.5,
        "adx": 30.0, "pdi": 30.0, "mdi": 10.0, "atr": 2.0,
        "rvol20": 2.0, "bias15": 1,
    }, index=index)
    position = 40 + 6  # 09:45 candle; it closes at 09:50 IST.
    if side == "LONG":
        frame.iloc[position, frame.columns.get_loc("open")] = 100.5
        frame.iloc[position, frame.columns.get_loc("high")] = 102.2
        frame.iloc[position, frame.columns.get_loc("low")] = 100.4
        frame.iloc[position, frame.columns.get_loc("close")] = 102.0
        frame.iloc[position - 1, frame.columns.get_loc("close")] = 100.5
        frame.iloc[position, frame.columns.get_loc("bias15")] = 1
    else:
        frame["ema9"] = 99.0
        frame["ema21"] = 100.0
        frame["vwap"] = 99.5
        frame["pdi"] = 10.0
        frame["mdi"] = 30.0
        frame["bias15"] = -1
        frame.iloc[position, frame.columns.get_loc("open")] = 99.5
        frame.iloc[position, frame.columns.get_loc("high")] = 99.6
        frame.iloc[position, frame.columns.get_loc("low")] = 97.8
        frame.iloc[position, frame.columns.get_loc("close")] = 98.0
        frame.iloc[position - 1, frame.columns.get_loc("close")] = 100.5
    return frame, position


def test_long_entry_quality_setup_passes():
    frame, position = _setup_frame("LONG")
    result = evaluate_setup(frame, position)
    assert result is not None
    assert result["side"] == "LONG"
    assert result["extension_atr"] == 0.5


def test_short_entry_quality_setup_passes():
    frame, position = _setup_frame("SHORT")
    result = evaluate_setup(frame, position)
    assert result is not None
    assert result["side"] == "SHORT"


def test_rejects_overextended_breakout():
    frame, position = _setup_frame("LONG")
    frame.iloc[position, frame.columns.get_loc("close")] = 103.0
    frame.iloc[position, frame.columns.get_loc("high")] = 103.1
    assert evaluate_setup(frame, position) is None


def test_rejects_weak_body_and_wrong_close_location():
    frame, position = _setup_frame("LONG")
    frame.iloc[position, frame.columns.get_loc("open")] = 101.8
    assert evaluate_setup(frame, position) is None


def test_rsi_filter_is_optional_and_not_enabled_by_default():
    frame, position = _setup_frame("LONG")
    assert DEFAULT_CONFIG.rsi_long_min is None
    strict = MorningBreakoutConfig(rsi_long_min=55.0)
    frame["rsi"] = 54.0
    assert evaluate_setup(frame, position, strict) is None


def test_signal_window_uses_candle_close_time():
    frame, position = _setup_frame("LONG")
    config = MorningBreakoutConfig(first_signal_close=time(10, 0), last_signal_close=time(10, 0))
    assert evaluate_setup(frame, position, config) is None


def test_completed_15m_bias_only_appears_after_third_five_minute_bar():
    index = pd.date_range("2026-12-01 09:15", periods=6, freq="5min", tz="Asia/Kolkata")
    frame = pd.DataFrame({"close": [100, 101, 102, 103, 104, 105]}, index=index)
    bias = _completed_15m_bias(frame)
    assert bias.iloc[0] == 0
    assert bias.iloc[1] == 0
    # The first 15m close equals its EMA20; the next completed 15m bar
    # creates a positive bias, available only after its third 5m candle.
    assert bias.iloc[2] == 0
    assert bias.iloc[3] == 0
    assert bias.iloc[4] == 0
    assert bias.iloc[5] == 1


def test_replay_enters_at_next_bar_open_and_uses_stop_first(monkeypatch):
    frame, position = _setup_frame("LONG")
    frame.iloc[position + 1, frame.columns.get_loc("open")] = 102.5
    frame.iloc[position + 1, frame.columns.get_loc("high")] = 102.8
    frame.iloc[position + 1, frame.columns.get_loc("low")] = 101.0
    frame.iloc[position + 1, frame.columns.get_loc("close")] = 102.0
    frame.iloc[position + 2, frame.columns.get_loc("low")] = 97.0
    frame.iloc[position + 2, frame.columns.get_loc("high")] = 103.0
    frame.iloc[position + 2, frame.columns.get_loc("close")] = 100.0
    monkeypatch.setattr(
        "app.morning_breakout_research.add_morning_breakout_features",
        lambda data: data,
    )
    monkeypatch.setattr(
        "app.morning_breakout_research.evaluate_setup",
        lambda data, pos, config: (
            {"side": "LONG", "side_sign": 1, "atr": 2.0, "adx": 30.0,
             "rvol20": 2.0, "body_frac": 0.8, "close_pos": 0.9,
             "extension_atr": 0.5} if pos == position else None
        ),
    )
    config = MorningBreakoutConfig(cost_pct_round_trip=0.07)
    rows = replay_frame("ABC", frame, config=config)
    assert len(rows) == 1
    assert rows[0]["entry"] == 102.5
    assert rows[0]["exit_reason"] == "STOP"
    assert rows[0]["exit"] == rows[0]["stop"]
