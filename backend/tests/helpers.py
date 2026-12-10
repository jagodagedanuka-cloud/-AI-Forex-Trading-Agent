"""Synthetic-candle helpers. These are TEST FIXTURES ONLY and are never imported by production code."""
from __future__ import annotations

import numpy as np
import pandas as pd

from afa.config import TF_MINUTES
from afa.models import Snapshot, SymbolSpec, Tick


def df_from_ohlc(rows, tf="M5", start="2025-03-03 00:00"):
    t = pd.date_range(start, periods=len(rows), freq=f"{TF_MINUTES[tf]}min")
    d = pd.DataFrame(rows, columns=["open", "high", "low", "close"])
    d.insert(0, "time", t)
    d["tick_volume"] = 100
    d["spread"] = 10
    return d


def df_from_closes(closes, wick=0.2, tf="M5", start="2025-03-03 00:00"):
    rows, prev = [], closes[0]
    for c in closes:
        rows.append((prev, max(prev, c) + wick, min(prev, c) - wick, c))
        prev = c
    return df_from_ohlc(rows, tf, start)


def resample(m5: pd.DataFrame, tf: str) -> pd.DataFrame:
    """Aggregate M5 -> tf keeping only COMPLETE candles."""
    m = TF_MINUTES[tf]
    g = m5.set_index("time").resample(f"{m}min", label="left", closed="left")
    out = g.agg({"open": "first", "high": "max", "low": "min", "close": "last", "tick_volume": "sum", "spread": "max"})
    cnt = g["close"].count()
    out = out[cnt == m // 5].dropna().reset_index()
    return out


EURUSD = SymbolSpec(name="EURUSD", base="EURUSD", digits=5, point=0.00001, tick_size=0.00001, tick_value=1.0,
                    contract_size=100000, volume_min=0.01, volume_max=100, volume_step=0.01, stops_level=0)


def trend_path(n, start_price, drift, amp, period, seed=1):
    rng = np.random.default_rng(seed)
    i = np.arange(n)
    return start_price + drift * i + amp * np.sin(2 * np.pi * i / period) + rng.normal(0, amp * 0.05, n)


def m5_from_path(path, wick=0.00012, start="2025-02-03 00:00"):
    rows, prev = [], path[0]
    for c in path:
        rows.append((prev, max(prev, c) + wick, min(prev, c) - wick, c))
        prev = c
    return df_from_ohlc(rows, "M5", start)


def frames_from_m5(m5):
    return {tf: (m5 if tf == "M5" else resample(m5, tf)) for tf in ["D1", "H4", "H1", "M30", "M15", "M5"]}


def snapshot(frames, equity=10000.0, spread=0.00010, now=None, issues=None, comm=7.0, spec=EURUSD):
    last = frames["M5"]
    close = float(last["close"].iat[-1])
    now = now or (last["time"].iat[-1] + pd.Timedelta(minutes=5) + pd.Timedelta(seconds=3)).to_pydatetime()
    return Snapshot(symbol=spec.base, spec=spec, frames=frames,
                    tick=Tick(close - spread / 2, close + spread / 2, now), now=now,
                    issues=issues or [], equity=equity, commission_per_lot=comm)
