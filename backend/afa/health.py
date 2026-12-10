"""Data-health checks. Any issue blocks confirmed signals."""
from __future__ import annotations

from datetime import datetime
from typing import Optional

import pandas as pd

from .config import TF_MINUTES


def check_data_health(*, now: datetime, tick_time: Optional[datetime], bid: Optional[float], ask: Optional[float],
                      last_m5_open: Optional[pd.Timestamp], spread_points: Optional[float],
                      spread_median_points: Optional[float], stale_seconds: int = 30,
                      abnormal_spread_mult: float = 3.0, trade_allowed: bool = True, connected: bool = True) -> list:
    issues = []
    if not connected:
        issues.append("MT5_DISCONNECTED: terminal not connected to the broker")
        return issues
    if tick_time is None or bid is None or ask is None or bid <= 0 or ask <= 0:
        issues.append("NO_TICK: no live tick available")
        return issues
    age = (now - tick_time).total_seconds()
    weekend = now.weekday() == 5 or (now.weekday() == 4 and now.hour >= 22) or (now.weekday() == 6 and now.hour < 21)
    if not trade_allowed:
        issues.append("MARKET_CLOSED: symbol trading is disabled by the broker")
    elif age > stale_seconds:
        issues.append("MARKET_CLOSED: weekend / no ticks" if weekend else f"STALE_DATA: last tick {age:.0f}s old")
    if ask < bid:
        issues.append("BAD_QUOTE: ask below bid")
    if last_m5_open is not None:
        lag = (pd.Timestamp(now.replace(tzinfo=None)) - last_m5_open).total_seconds() / 60
        if lag > 2 * TF_MINUTES["M5"] + 1 and not weekend and trade_allowed and age <= stale_seconds:
            issues.append(f"MISSING_CANDLES: last closed M5 candle is {lag:.0f} min old")
    if spread_points and spread_median_points and spread_median_points > 0:
        if spread_points > abnormal_spread_mult * spread_median_points:
            issues.append(f"ABNORMAL_SPREAD: {spread_points:.0f} pts vs median {spread_median_points:.0f}")
    return issues
