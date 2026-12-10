"""Three-candle displacement engine (ATR-normalised)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import numpy as np
import pandas as pd

from .config import StrategyConfig
from .fvg import Fvg, assess_fvg, make_fvg


@dataclass(frozen=True)
class Displacement:
    direction: str            # "bull" | "bear"
    start_idx: int
    end_idx: int
    strength_atr: float       # sum of bodies / ATR
    fvg: Fvg


def find_displacement(df: pd.DataFrame, atr_s: np.ndarray, direction: str, from_idx: int,
                      cfg: StrategyConfig) -> Optional[Displacement]:
    """First qualifying 3-candle displacement starting at/after from_idx.

    Requirements (all): 3 consecutive same-direction candles, each body >= disp_body_min_atr*ATR and
    body/range >= disp_body_ratio_min, progressive closes, summed bodies >= disp_total_min_atr*ATR,
    and a valid FVG between candle 1 and candle 3 of at least fvg_min_atr*ATR.
    ATR is taken from the candle BEFORE the displacement so the move cannot inflate its own threshold.
    """
    o, h, l, c = (df[k].to_numpy() for k in ("open", "high", "low", "close"))
    bull = direction == "bull"
    for s in range(max(from_idx, 1), len(df) - 2):
        a = atr_s[s - 1]
        if not np.isfinite(a) or a <= 0:
            continue
        total, ok = 0.0, True
        for k in (s, s + 1, s + 2):
            body = (c[k] - o[k]) if bull else (o[k] - c[k])
            rng = h[k] - l[k]
            if body <= 0 or rng <= 0 or body < cfg.disp_body_min_atr * a or body / rng < cfg.disp_body_ratio_min:
                ok = False
                break
            total += body
        if not ok or total < cfg.disp_total_min_atr * a:
            continue
        if bull and not (c[s + 1] > c[s] and c[s + 2] > c[s + 1]):
            continue
        if not bull and not (c[s + 1] < c[s] and c[s + 2] < c[s + 1]):
            continue
        f = make_fvg(df, s + 2, cfg.fvg_min_atr * a)
        if f is None or f.direction != direction:
            continue
        return Displacement(direction, s, s + 2, float(total / a), assess_fvg(f, df))
    return None
