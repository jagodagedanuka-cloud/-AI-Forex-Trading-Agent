"""Deterministic synthetic scenario (TEST FIXTURE ONLY) that walks the whole chain on aligned M5->D1 data.

BUY chain: 30-day uptrend -> pullback below the last M15 swing low (sell-side sweep, M15 closes back above)
-> 3-candle bullish M5 displacement with FVG + BOS -> retrace into FVG -> bullish confirmation candle.
"""
import numpy as np
import pandas as pd

from afa.liquidity import swing_levels
from afa.structure import analyze_structure, atr
from .helpers import df_from_ohlc, frames_from_m5, m5_from_path, resample

CTX = {}


def _candle(o, c, wick):
    return (o, max(o, c) + wick, min(o, c) - wick, c)


def build_buy_scenario(upto="ready", mirror=False, after=None):
    n = 288 * 45
    i = np.arange(n)
    path = 1.1000 + 0.0000085 * i + 0.0032 * np.sin(2 * np.pi * i / 700) + 0.0009 * np.sin(2 * np.pi * i / 90)
    window = [k for k in range(n - 1040, n) if k % 3 == 0]
    cut = max(window, key=lambda k: path[k - 1])
    base = m5_from_path(path[:cut])
    m15 = resample(base, "M15")
    st15 = analyze_structure(m15, 2)
    a15 = float(atr(m15, 14).iat[-1])
    a5 = float(atr(base, 14).iat[-1])
    L0 = st15.last_low.price                      # last confirmed M15 swing low (sell-side liquidity)
    last = float(base["close"].iat[-1])
    wick = 0.00003
    # --- down leg (zig-zag so M5 swing highs exist) ending with penetration candle P (3 M5 candles) ---
    low_target = L0 - 0.5 * a15
    step = 0.7 * a5
    rows, px = [], last
    # leave 3 candles for P; descend until close of the leg is near the target
    while px > low_target + 4 * step:
        for d in (-step, -step, -step, +0.9 * step, +0.9 * step):
            o, h, l, c = _candle(px, px + d, wick)
            rows.append((o, h + (2 * wick if d > 0 else 0), l, c)); px += d
    # pad so len(rows) is a multiple of 3 (P must complete an M15 candle)
    while len(rows) % 3 != 0:
        rows.append(_candle(px, px - 0.3 * step, wick)); px -= 0.3 * step
    # P: three candles down to the target
    for target in (px - (px - low_target) * 0.4, px - (px - low_target) * 0.8, low_target + 0.1 * a5):
        rows.append(_candle(px, target, wick)); px = target
    # R: reclaim M15 candle = 3 strong bullish M5 candles (the displacement), closing above L0
    body = max(1.6 * a5, ((L0 + 0.25 * a15) - px) / 3)
    for _ in range(3):
        rows.append((px - 0.00001, px + body + 0.00001, px - 0.00001 - 0.00001, px + body)); px += body
    disp_end = px
    rows[-3:] = [(r[0], r[1], r[2], r[3]) for r in rows[-3:]]
    c1_high = rows[-3][1]
    c3_low = rows[-1][2]
    if upto == "no_retrace":
        rows.append((px, px + 0.5 * a5 + 0.00002, px - 0.00001, px + 0.5 * a5))   # keeps running, never retraces
    elif upto != "displacement":
        fvg_mid = (c1_high + c3_low) / 2
        a_close = fvg_mid
        rows.append((px, px + 0.00002, a_close - 0.00001, a_close)); px = a_close
        if upto == "ready":
            b_close = a_close + 0.5 * a5
            rows.append((px, b_close + 0.00002, px - 0.00001, b_close))
        elif upto == "no_confirm":
            rows.append((px, px + 0.00001, px - 0.00003, px - 0.00002))   # bearish candle in the zone
    if after in ("win", "loss"):
        sgn = 1 if after == "win" else -1
        for k in range(80):                       # steady 0.0060 move over 80 candles
            nxt = px + sgn * 0.0060 / 80
            rows.append(_candle(px, nxt, 0.00004)); px = nxt
    tail = df_from_ohlc(rows, "M5", str(base["time"].iat[-1] + pd.Timedelta(minutes=5)))
    m5 = pd.concat([base, tail], ignore_index=True)
    if mirror:
        C = 2.2
        m5["open"], m5["close"] = C - m5["open"], C - m5["close"]
        hi, lo = C - m5["low"], C - m5["high"]
        m5["high"], m5["low"] = hi, lo
    CTX.update(L0=L0, a5=a5, a15=a15)
    return frames_from_m5(m5)
