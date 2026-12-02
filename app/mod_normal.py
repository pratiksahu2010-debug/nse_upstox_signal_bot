"""Normal-only NSE F&O strategy using completed 5-minute EMA 9/21, VWAP,
RSI, ADX and +DI/-DI. ATR is retained only for existing risk-level sizing.

Early candidates are persisted silently by the engine. Only confirmed 8/12
candidates can become signals; no RSI crossover wait or higher timeframe is used.
"""
import math

import pandas as pd

from .common import Ctx, Signal, SymbolInfo, round_tick
from .config import NORMAL as C
from .indicators import Features


LONG_RSI_TRIGGER = 52.0
SHORT_RSI_TRIGGER = 42.0


def _tick_round_directional(value: float, tick: float, direction: str) -> float:
    """Round a stop/target away from entry so tick rounding cannot weaken its distance."""
    if not tick or tick <= 0:
        return round(value, 2)
    units = value / tick
    if direction == "down":
        return round(math.floor(units + 1e-10) * tick, 6)
    return round(math.ceil(units - 1e-10) * tick, 6)


def setup_side(f: Features):
    """Core 6-point setup: completed 5m EMA alignment, VWAP and ADX."""
    if pd.isna(f.adx) or f.adx < C.adx_min:
        return 0
    if f.ema9 > f.ema21 and f.close > f.vwap:
        return 1
    if f.ema9 < f.ema21 and f.close < f.vwap:
        return -1
    return 0


def confirmation_gate(f: Features, side: int) -> bool:
    """DI must agree before a candidate can become a Telegram signal."""
    if side > 0:
        return float(f.pdi) > float(f.mdi)
    if side < 0:
        return float(f.mdi) > float(f.pdi)
    return False


def score_breakdown(f: Features, side: int) -> dict:
    """Six binary 5m conditions, exactly two points each (maximum 12)."""
    if side not in (-1, 1):
        raise ValueError("side must be 1 (LONG) or -1 (SHORT)")
    conditions = {
        "ema_9_21_alignment": (f.ema9 > f.ema21 if side > 0 else f.ema9 < f.ema21),
        "ema_21_slope": (f.ema21_slope > 0 if side > 0 else f.ema21_slope < 0),
        "vwap_alignment": (f.close > f.vwap if side > 0 else f.close < f.vwap),
        "rsi_direction": (f.rsi > 50 if side > 0 else f.rsi < 50),
        "adx_strength": f.adx >= C.adx_min,
        "di_direction": confirmation_gate(f, side),
    }
    return {
        name: {"passed": bool(passed), "points": 2 if passed else 0}
        for name, passed in conditions.items()
    }


def score_signal(f: Features, side: int) -> int:
    """Return the 0–12 directional score; each condition is worth 0 or 2."""
    return sum(item["points"] for item in score_breakdown(f, side).values())


def rsi_triggered(f: Features, side: int) -> bool:
    """Legacy diagnostic helper; live Normal entries no longer wait for RSI crosses."""
    if side > 0:
        return f.rsi_prev < LONG_RSI_TRIGGER <= f.rsi
    return f.rsi_prev > SHORT_RSI_TRIGGER >= f.rsi


def evaluate(info: SymbolInfo, df: pd.DataFrame, f: Features, ctx: Ctx):
    """Create a Normal signal at 8/12 only when the mandatory core and DI gates pass."""
    if not C.first_signal <= f.bar_end.time() <= C.last_entry and not ctx.ignore_time:
        return None, "time_window"

    side = setup_side(f)
    if side == 0:
        return None, "ema_vwap_adx"

    score = score_signal(f, side)
    if score < C.score_min:
        return None, "score_min"
    if not confirmation_gate(f, side):
        return None, "di_direction"

    if pd.isna(f.atr) or f.atr <= 0:
        return None, "invalid_atr"
    if (not math.isfinite(C.sl_atr) or C.sl_atr <= 0
            or not math.isfinite(C.tp1_r) or C.tp1_r <= 0
            or not math.isfinite(C.tp2_r) or C.tp2_r <= C.tp1_r):
        return None, "invalid_risk_config"

    entry = round_tick(float(f.close), info.tick)
    raw_risk = C.sl_atr * float(f.atr)
    if side > 0:
        sl = _tick_round_directional(entry - raw_risk, info.tick, "down")
    else:
        sl = _tick_round_directional(entry + raw_risk, info.tick, "up")

    risk = abs(entry - sl)
    if not math.isfinite(risk) or risk <= 0:
        return None, "invalid_levels"

    raw_tp1 = entry + side * C.tp1_r * risk
    raw_tp2 = entry + side * C.tp2_r * risk
    if side > 0:
        tp1 = _tick_round_directional(raw_tp1, info.tick, "up")
        tp2 = _tick_round_directional(raw_tp2, info.tick, "up")
    else:
        tp1 = _tick_round_directional(raw_tp1, info.tick, "down")
        tp2 = _tick_round_directional(raw_tp2, info.tick, "down")

    if (side > 0 and not sl < entry < tp1 < tp2) or (
            side < 0 and not sl > entry > tp1 > tp2):
        return None, "invalid_levels"

    breakdown = score_breakdown(f, side)
    reasons = [
        "Completed 5m EMA 9/21 alignment",
        "Price on the correct side of session VWAP",
        f"RSI {'above' if side > 0 else 'below'} 50"
        if breakdown["rsi_direction"]["passed"] else "RSI confirmation not scored",
        f"ADX {f.adx:.1f} (minimum {C.adx_min:.0f})",
        f"{'+DI' if side > 0 else '-DI'} leads",
        f"Normal score {score}/12 (minimum {C.score_min})",
        f"ATR {f.atr:.2f}; stop {C.sl_atr:.2f}x ATR",
    ]
    return Signal(
        "normal", info.symbol, "LONG" if side > 0 else "SHORT",
        f.bar_ts, entry, sl, tp1, tp2, f.atr, score,
        "normal_score_6_8", reasons, info,
    ), None
