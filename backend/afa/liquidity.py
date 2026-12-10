"""Liquidity levels (BSL/SSL, equal H/L, PDH/PDL, PWH/PWL, sessions) and sweep-vs-breakout detection."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import numpy as np
import pandas as pd

from .config import DEFAULT_SESSIONS, TF_MINUTES, StrategyConfig
from .structure import StructureResult, atr_at

HTF_SOURCES = {"PWH", "PWL", "PDH", "PDL"}


@dataclass(frozen=True)
class LiquidityLevel:
    price: float
    side: str                 # "BSL" (above, buy-side) | "SSL" (below, sell-side)
    source: str               # SWING_M15, EQH, PDH, ASIA_H, ...
    scope: str                # "internal" | "external"
    since: pd.Timestamp       # level is only knowable/sweepable after this time
    tf: str = ""


@dataclass(frozen=True)
class Sweep:
    side: str                 # liquidity swept: "SSL" | "BSL"
    direction: str            # expected reversal: "BUY" | "SELL"
    level: LiquidityLevel
    pen_idx: int              # candle that first penetrated the level
    reclaim_idx: int          # candle that CLOSED back through the level
    extreme: float            # lowest low (SSL) / highest high (BSL) of the sweep leg


@dataclass(frozen=True)
class Breakout:
    side: str
    level: LiquidityLevel
    idx: int


def swing_levels(df: pd.DataFrame, st: StructureResult, tf: str, scope: str, max_swings: int = 40) -> list:
    out = []
    step = pd.Timedelta(minutes=TF_MINUTES[tf])
    for s in st.swings[-max_swings:]:
        since = df["time"].iat[s.confirmed_idx]
        out.append(LiquidityLevel(s.price, "BSL" if s.kind == "H" else "SSL", f"SWING_{tf}", scope, since, tf))
    return out


def equal_levels(df: pd.DataFrame, st: StructureResult, tf: str, tol: float, max_swings: int = 30) -> list:
    out = []
    for kind, side, src in (("H", "BSL", "EQH"), ("L", "SSL", "EQL")):
        sw = [s for s in st.swings if s.kind == kind][-max_swings:]
        used = set()
        for i, a in enumerate(sw):
            grp = [a] + [b for b in sw[i + 1:] if abs(b.price - a.price) <= tol and b.idx not in used]
            if len(grp) >= 2:
                used.update(g.idx for g in grp)
                price = max(g.price for g in grp) if kind == "H" else min(g.price for g in grp)
                since = df["time"].iat[max(g.confirmed_idx for g in grp)]
                out.append(LiquidityLevel(price, side, src, "internal", since, tf))
    return out


def period_levels(df: pd.DataFrame, tf: str, sessions: dict = None) -> list:
    """Previous day/week and session highs/lows from a lower-timeframe frame (UTC times)."""
    sessions = sessions or DEFAULT_SESSIONS
    out = []
    if df.empty:
        return out
    t = df["time"]
    now = t.iat[-1] + pd.Timedelta(minutes=TF_MINUTES[tf])
    day = t.dt.floor("D")
    last_day = day.iat[-1]
    prev_days = sorted(d for d in day.unique() if d < last_day)
    if prev_days:
        d = pd.Timestamp(prev_days[-1])
        sub = df[day == d]
        since = d + pd.Timedelta(days=1)
        out += [LiquidityLevel(float(sub["high"].max()), "BSL", "PDH", "external", since, tf),
                LiquidityLevel(float(sub["low"].min()), "SSL", "PDL", "external", since, tf)]
    wk = (t - pd.to_timedelta(t.dt.dayofweek, unit="D")).dt.floor("D")
    last_wk = wk.iat[-1]
    prev_wks = sorted(w for w in wk.unique() if w < last_wk)
    if prev_wks:
        w = pd.Timestamp(prev_wks[-1])
        sub = df[wk == w]
        since = w + pd.Timedelta(days=7)
        out += [LiquidityLevel(float(sub["high"].max()), "BSL", "PWH", "external", since, tf),
                LiquidityLevel(float(sub["low"].min()), "SSL", "PWL", "external", since, tf)]
    for d in sorted(day.unique())[-2:]:
        d = pd.Timestamp(d)
        for name, (s, e) in sessions.items():
            ws, we = d + pd.Timedelta(hours=s), d + pd.Timedelta(hours=e)
            if now < we:
                continue
            sub = df[(t >= ws) & (t < we)]
            if sub.empty:
                continue
            out += [LiquidityLevel(float(sub["high"].max()), "BSL", f"{name}_H", "external", we, tf),
                    LiquidityLevel(float(sub["low"].min()), "SSL", f"{name}_L", "external", we, tf)]
    return out


def detect_sweeps(df: pd.DataFrame, levels: list, atr_s: np.ndarray, cfg: StrategyConfig):
    """Return (sweeps, breakouts, pending).

    A sweep needs: existing untouched level -> penetration beyond a minimum ATR fraction -> a candle
    CLOSE back on the original side within `sweep_reclaim_bars`. Penetration that closes beyond the
    level and never reclaims is a BREAKOUT, not a sweep. Penetration whose reclaim window is still
    open is PENDING (never a confirmed sweep).
    """
    times = df["time"].to_numpy()
    hi, lo, cl = df["high"].to_numpy(), df["low"].to_numpy(), df["close"].to_numpy()
    n = len(df)
    sweeps, breakouts, pending = [], [], []
    for lv in levels:
        start = int(np.searchsorted(times, lv.since.to_datetime64(), side="right"))
        for k in range(start, n):
            a = atr_s[k] if np.isfinite(atr_s[k]) else 0.0
            min_pen = cfg.sweep_min_pen_atr * a
            if lv.side == "SSL":
                if lv.price - lo[k] <= min_pen or lo[k] >= lv.price:
                    continue
                j = next((j for j in range(k, min(k + cfg.sweep_reclaim_bars, n - 1) + 1) if cl[j] > lv.price), None)
                if j is not None:
                    sweeps.append(Sweep("SSL", "BUY", lv, k, j, float(lo[k:j + 1].min())))
                elif k + cfg.sweep_reclaim_bars <= n - 1:
                    breakouts.append(Breakout("SSL", lv, k))
                else:
                    pending.append((lv, k))
                break
            else:
                if hi[k] - lv.price <= min_pen or hi[k] <= lv.price:
                    continue
                j = next((j for j in range(k, min(k + cfg.sweep_reclaim_bars, n - 1) + 1) if cl[j] < lv.price), None)
                if j is not None:
                    sweeps.append(Sweep("BSL", "SELL", lv, k, j, float(hi[k:j + 1].max())))
                elif k + cfg.sweep_reclaim_bars <= n - 1:
                    breakouts.append(Breakout("BSL", lv, k))
                else:
                    pending.append((lv, k))
                break
    # de-duplicate sweeps sharing the same penetration candle & side (keep most meaningful source)
    seen, uniq = {}, []
    for s in sorted(sweeps, key=lambda s: (s.reclaim_idx, s.level.scope != "external")):
        key = (s.side, s.pen_idx)
        if key not in seen:
            seen[key] = s
            uniq.append(s)
    return uniq, breakouts, pending
