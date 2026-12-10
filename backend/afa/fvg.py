"""Fair Value Gaps: detection, freshness, mitigation, premium/discount."""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Optional

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class Fvg:
    direction: str        # "bull" | "bear"
    start_idx: int        # candle 1
    end_idx: int          # candle 3
    low: float
    high: float
    size: float
    fill_pct: float = 0.0
    mitigated: bool = False   # fully traded through
    age_bars: int = 0

    @property
    def mid(self) -> float:
        return (self.low + self.high) / 2


def make_fvg(df: pd.DataFrame, i3: int, min_size: float = 0.0) -> Optional[Fvg]:
    """FVG formed by candles i3-2, i3-1, i3. Bull: high[1] < low[3]. Bear: low[1] > high[3]."""
    if i3 < 2:
        return None
    h1, l1 = df["high"].iat[i3 - 2], df["low"].iat[i3 - 2]
    h3, l3 = df["high"].iat[i3], df["low"].iat[i3]
    if h1 < l3 and (l3 - h1) >= min_size:
        return Fvg("bull", i3 - 2, i3, float(h1), float(l3), float(l3 - h1))
    if l1 > h3 and (l1 - h3) >= min_size:
        return Fvg("bear", i3 - 2, i3, float(h3), float(l1), float(l1 - h3))
    return None


def assess_fvg(fvg: Fvg, df: pd.DataFrame) -> Fvg:
    """Mitigation + freshness using only candles AFTER the gap formed."""
    after = df.iloc[fvg.end_idx + 1:]
    age = len(df) - 1 - fvg.end_idx
    if after.empty:
        return replace(fvg, age_bars=age)
    if fvg.direction == "bull":
        depth = fvg.high - float(after["low"].min())
        full = float(after["low"].min()) <= fvg.low
    else:
        depth = float(after["high"].max()) - fvg.low
        full = float(after["high"].max()) >= fvg.high
    fill = float(np.clip(depth / fvg.size, 0.0, 1.0)) if fvg.size > 0 else 1.0
    return replace(fvg, fill_pct=fill, mitigated=bool(full), age_bars=age)


def detect_fvgs(df: pd.DataFrame, min_size: float = 0.0, only_valid: bool = True) -> list:
    out = []
    for i in range(2, len(df)):
        f = make_fvg(df, i, min_size)
        if f is None:
            continue
        f = assess_fvg(f, df)
        if only_valid and f.mitigated:
            continue
        out.append(f)
    return out


def premium_discount(price: float, range_low: float, range_high: float) -> str:
    if range_high <= range_low:
        return "equilibrium"
    mid = (range_low + range_high) / 2
    if np.isclose(price, mid):
        return "equilibrium"
    return "discount" if price < mid else "premium"
