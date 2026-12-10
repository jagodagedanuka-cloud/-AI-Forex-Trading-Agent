"""Market structure: swings, HH/HL/LH/LL, BOS, CHoCH, MSS, bias.

Non-repainting: a swing at index i is only reported once i+n candles have CLOSED after it, and
every break is evaluated on candle CLOSES. Appending candles never changes earlier output.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Optional

import numpy as np
import pandas as pd


def atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    pc = df["close"].shift(1)
    tr = pd.concat([df["high"] - df["low"], (df["high"] - pc).abs(), (df["low"] - pc).abs()], axis=1).max(axis=1)
    return tr.rolling(period, min_periods=period).mean()


def atr_at(a: np.ndarray, i: int) -> Optional[float]:
    i = min(i, len(a) - 1)
    while i >= 0:
        if np.isfinite(a[i]) and a[i] > 0:
            return float(a[i])
        i -= 1
    return None


@dataclass(frozen=True)
class Swing:
    idx: int
    kind: str            # "H" | "L"
    price: float
    confirmed_idx: int
    label: str = ""      # HH, LH, EQH, HL, LL, EQL


@dataclass(frozen=True)
class StructureEvent:
    idx: int
    kind: str            # "BOS" | "CHOCH"
    direction: str       # "bull" | "bear"
    level: float
    mss: bool            # CHoCH carried by a displacement-sized candle


@dataclass
class StructureResult:
    swings: list = field(default_factory=list)
    events: list = field(default_factory=list)
    trend: Optional[str] = None
    bias: str = "NEUTRAL"

    @property
    def last_high(self) -> Optional[Swing]:
        hs = [s for s in self.swings if s.kind == "H"]
        return hs[-1] if hs else None

    @property
    def last_low(self) -> Optional[Swing]:
        ls = [s for s in self.swings if s.kind == "L"]
        return ls[-1] if ls else None


def find_swings(df: pd.DataFrame, n: int = 2) -> list:
    h = df["high"].to_numpy()
    l = df["low"].to_numpy()
    raw = []
    for i in range(n, len(df) - n):
        if h[i] > h[i - n:i].max() and h[i] >= h[i + 1:i + n + 1].max():
            raw.append(Swing(i, "H", float(h[i]), i + n))
        if l[i] < l[i - n:i].min() and l[i] <= l[i + 1:i + n + 1].min():
            raw.append(Swing(i, "L", float(l[i]), i + n))
    raw.sort(key=lambda s: (s.idx, s.kind))
    last_h = last_l = None
    out = []
    for s in raw:
        lab = ""
        if s.kind == "H":
            if last_h is not None:
                lab = "EQH" if np.isclose(s.price, last_h) else ("HH" if s.price > last_h else "LH")
            last_h = s.price
        else:
            if last_l is not None:
                lab = "EQL" if np.isclose(s.price, last_l) else ("HL" if s.price > last_l else "LL")
            last_l = s.price
        out.append(replace(s, label=lab))
    return out


def analyze_structure(df: pd.DataFrame, n: int = 2, atr_period: int = 14, mss_body_atr: float = 0.5) -> StructureResult:
    swings = find_swings(df, n)
    by_conf: dict = {}
    for s in swings:
        by_conf.setdefault(s.confirmed_idx, []).append(s)
    a = atr(df, atr_period).to_numpy()
    o = df["open"].to_numpy()
    c = df["close"].to_numpy()
    trend = None
    lh = ll = None
    lh_broken = ll_broken = False
    events = []
    for i in range(len(df)):
        for s in by_conf.get(i, []):
            if s.kind == "H":
                lh, lh_broken = s, False
            else:
                ll, ll_broken = s, False
        if lh is not None and not lh_broken and c[i] > lh.price:
            kind = "CHOCH" if trend == "bear" else "BOS"
            mss = kind == "CHOCH" and np.isfinite(a[i]) and abs(c[i] - o[i]) >= mss_body_atr * a[i]
            events.append(StructureEvent(i, kind, "bull", lh.price, bool(mss)))
            trend, lh_broken = "bull", True
        elif ll is not None and not ll_broken and c[i] < ll.price:
            kind = "CHOCH" if trend == "bull" else "BOS"
            mss = kind == "CHOCH" and np.isfinite(a[i]) and abs(c[i] - o[i]) >= mss_body_atr * a[i]
            events.append(StructureEvent(i, kind, "bear", ll.price, bool(mss)))
            trend, ll_broken = "bear", True
    highs = [s for s in swings if s.kind == "H"]
    lows = [s for s in swings if s.kind == "L"]
    bias = "NEUTRAL"
    if trend == "bull" and lows and lows[-1].label == "HL":
        bias = "BULLISH"
    elif trend == "bear" and highs and highs[-1].label == "LH":
        bias = "BEARISH"
    return StructureResult(swings, events, trend, bias)
