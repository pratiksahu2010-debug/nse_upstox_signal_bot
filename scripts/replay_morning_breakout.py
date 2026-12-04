"""Offline replay for research-only Morning Trend Breakout Entry Quality V1.

Input: one validated 5-minute underlying OHLCV CSV per symbol. No broker,
database, Telegram, option-chain or order APIs are called.
"""
import argparse
import logging
import sys
from dataclasses import replace
from datetime import date
from pathlib import Path

import pandas as pd

from scripts.replay_historical_5m import load_ohlcv, validate_quality_summary, validate_warmup_history
from app.morning_breakout_research import DEFAULT_CONFIG, replay_frame

log = logging.getLogger("morning_breakout_replay")


def replay_directory(
    input_dir: Path,
    output: Path,
    tick: float = 0.05,
    quality_summary: Path | None = None,
    evaluation_from_date: date | None = None,
    warmup_sessions: int = 6,
    cost_pct: float = DEFAULT_CONFIG.cost_pct_round_trip,
):
    files = sorted(input_dir.glob("*.csv"))
    if not files:
        raise ValueError(f"no CSV files found in {input_dir}")
    if quality_summary is not None:
        validate_quality_summary(files, quality_summary)
    if tick <= 0:
        raise ValueError("tick must be positive")
    if cost_pct < 0:
        raise ValueError("cost_pct cannot be negative")
    config = replace(DEFAULT_CONFIG, cost_pct_round_trip=cost_pct)
    rows = []
    for path in files:
        symbol = path.stem.upper()
        frame = load_ohlcv(path)
        if evaluation_from_date is not None:
            validate_warmup_history(frame, evaluation_from_date, warmup_sessions)
        rows.extend(replay_frame(
            symbol, frame, tick=tick, config=config,
            evaluation_from_date=evaluation_from_date,
        ))
        log.info("replayed %s", symbol)

    output.parent.mkdir(parents=True, exist_ok=True)
    columns = [
        "symbol", "side", "signal_bar_ts", "entry_bar_ts", "entry", "stop",
        "exit_bar_ts", "exit", "exit_reason", "bars_held", "signal_atr",
        "adx", "rvol20", "body_frac", "close_pos", "extension_atr",
        "gross_return_pct", "net_return_pct", "net_r", "positive_net",
    ]
    result = pd.DataFrame(rows, columns=columns)
    result.to_csv(output, index=False)
    if result.empty:
        print("No qualified signals.")
        return rows
    grouped = result.groupby("side").agg(
        trades=("net_return_pct", "size"),
        win_rate_pct=("positive_net", lambda values: 100.0 * values.mean()),
        avg_net_pct=("net_return_pct", "mean"),
        total_net_pct=("net_return_pct", "sum"),
        profit_factor=("net_return_pct", lambda values: (
            values[values > 0].sum() / abs(values[values < 0].sum())
            if (values < 0).any() else float("inf")
        )),
        avg_net_r=("net_r", "mean"),
    )
    print(grouped.to_string(float_format=lambda value: f"{value:.3f}"))
    print(f"\nTotal trades: {len(result)}")
    print(f"Average net return: {result['net_return_pct'].mean():.4f}% per underlying trade")
    print("Reminder: underlying returns are not option-premium returns.")
    log.info("saved %d trades to %s", len(result), output)
    return rows


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", required=True, type=Path)
    parser.add_argument("--output", type=Path, default=Path("research_results/morning_breakout_v1.csv"))
    parser.add_argument("--tick", type=float, default=0.05)
    parser.add_argument("--quality-summary", type=Path)
    parser.add_argument("--evaluation-from-date", type=date.fromisoformat)
    parser.add_argument("--warmup-sessions", type=int, default=6)
    parser.add_argument("--cost-pct", type=float, default=DEFAULT_CONFIG.cost_pct_round_trip,
                        help="assumed underlying round-trip cost in percent (default: 0.07)")
    args = parser.parse_args(argv)
    try:
        replay_directory(
            args.input_dir, args.output, args.tick, args.quality_summary,
            args.evaluation_from_date, args.warmup_sessions, args.cost_pct,
        )
    except (OSError, ValueError) as exc:
        log.error("replay stopped: %s", exc)
        return 1
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    sys.exit(main())
