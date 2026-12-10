import numpy as np
import pandas as pd
import pytest

from afa.config import StrategyConfig
from afa.displacement import find_displacement
from afa.fvg import assess_fvg, detect_fvgs, make_fvg, premium_discount
from afa.liquidity import LiquidityLevel, detect_sweeps, equal_levels
from afa.risk import calc_lot, round_down_step
from afa.structure import analyze_structure, atr, find_swings

from .helpers import EURUSD, df_from_closes, df_from_ohlc

CFG = StrategyConfig()


# ---------------- market structure ----------------
UP = [10, 11, 12, 11, 10.5, 11.5, 13, 12, 11.2, 12.5, 14, 13, 12.2, 13.5, 15, 14, 13.8]


def test_swings_and_labels_uptrend():
    df = df_from_closes(UP)
    sw = find_swings(df, 2)
    highs = [s for s in sw if s.kind == "H"]
    lows = [s for s in sw if s.kind == "L"]
    assert [s.label for s in highs[1:]] == ["HH"] * (len(highs) - 1)
    assert [s.label for s in lows[1:]] == ["HL"] * (len(lows) - 1)
    assert all(s.confirmed_idx == s.idx + 2 for s in sw)


def test_bos_and_bullish_bias():
    st = analyze_structure(df_from_closes(UP), 2)
    assert st.trend == "bull" and st.bias == "BULLISH"
    assert all(e.direction == "bull" and e.kind == "BOS" for e in st.events)


def test_choch_then_bearish():
    closes = UP + [12.0, 11.0, 10.0, 11.0, 9.0, 8.5]
    st = analyze_structure(df_from_closes(closes), 2)
    kinds = [(e.kind, e.direction) for e in st.events]
    assert ("CHOCH", "bear") in kinds
    assert st.trend == "bear"


def test_neutral_when_no_structure():
    st = analyze_structure(df_from_closes([10, 10.1, 10.0, 10.1, 10.0, 10.1]), 2)
    assert st.bias == "NEUTRAL"


def test_structure_is_non_repainting():
    rng = np.random.default_rng(3)
    closes = list(10 + np.cumsum(rng.normal(0, 0.4, 300)))
    full = analyze_structure(df_from_closes(closes), 2)
    for k in (80, 150, 220):
        part = analyze_structure(df_from_closes(closes[:k]), 2)
        assert part.events == [e for e in full.events if e.idx < k]
        assert part.swings == [s for s in full.swings if s.confirmed_idx < k]


# ---------------- FVG ----------------
def test_bullish_and_bearish_fvg_definition():
    bull = df_from_ohlc([(1.0, 1.1, 0.9, 1.05), (1.05, 1.4, 1.05, 1.35), (1.35, 1.5, 1.2, 1.45)])
    f = make_fvg(bull, 2)
    assert f.direction == "bull" and f.low == pytest.approx(1.1) and f.high == pytest.approx(1.2)
    bear = df_from_ohlc([(2.0, 2.1, 1.9, 1.95), (1.95, 1.95, 1.6, 1.65), (1.65, 1.8, 1.5, 1.55)])
    f = make_fvg(bear, 2)
    assert f.direction == "bear" and f.low == pytest.approx(1.8) and f.high == pytest.approx(1.9)
    none = df_from_ohlc([(1.0, 1.1, 0.9, 1.05), (1.05, 1.2, 1.0, 1.15), (1.15, 1.25, 1.05, 1.2)])
    assert make_fvg(none, 2) is None


def test_fvg_mitigation_and_freshness():
    rows = [(1.0, 1.1, 0.9, 1.05), (1.05, 1.4, 1.05, 1.35), (1.35, 1.5, 1.2, 1.45),
            (1.45, 1.5, 1.15, 1.2)]                           # partial fill: low 1.15 -> inside 1.1-1.2
    f = assess_fvg(make_fvg(df_from_ohlc(rows), 2), df_from_ohlc(rows))
    assert not f.mitigated and 0 < f.fill_pct < 1 and f.age_bars == 1
    rows.append((1.2, 1.25, 1.05, 1.1))                       # trades through the whole gap
    d = df_from_ohlc(rows)
    assert assess_fvg(make_fvg(d, 2), d).mitigated
    assert detect_fvgs(d, only_valid=True) == []


def test_premium_discount():
    assert premium_discount(1.2, 1.0, 2.0) == "discount"
    assert premium_discount(1.8, 1.0, 2.0) == "premium"


# ---------------- three-candle displacement ----------------
def _base(n=30):
    return [(1.0, 1.001, 0.999, 1.0)] * n


def test_displacement_bull_detected():
    rows = _base() + [(1.000, 1.0062, 0.9999, 1.006), (1.006, 1.0125, 1.0059, 1.012), (1.012, 1.0185, 1.0118, 1.018)]
    df = df_from_ohlc(rows)
    a = atr(df, 14).to_numpy()
    d = find_displacement(df, a, "bull", 25, CFG)
    assert d is not None and d.start_idx == 30 and d.fvg.direction == "bull"
    assert d.strength_atr > CFG.disp_total_min_atr


def test_displacement_rejects_weak_and_nonconsecutive():
    weak = _base() + [(1.0, 1.0006, 0.9999, 1.0005), (1.0005, 1.001, 1.0004, 1.0009), (1.0009, 1.0016, 1.0008, 1.0015)]
    df = df_from_ohlc(weak)
    assert find_displacement(df, atr(df, 14).to_numpy(), "bull", 25, CFG) is None
    mixed = _base() + [(1.000, 1.0062, 0.9999, 1.006), (1.006, 1.0065, 1.0, 1.001), (1.001, 1.0185, 1.0008, 1.018)]
    df = df_from_ohlc(mixed)
    assert find_displacement(df, atr(df, 14).to_numpy(), "bull", 25, CFG) is None


def test_displacement_requires_fvg():
    # strong candles but overlapping wicks -> no gap between candle 1 high and candle 3 low
    rows = _base() + [(1.000, 1.0075, 0.9999, 1.006), (1.006, 1.0135, 1.0059, 1.012), (1.012, 1.0185, 1.0070, 1.018)]
    df = df_from_ohlc(rows)
    assert find_displacement(df, atr(df, 14).to_numpy(), "bull", 25, CFG) is None


def test_displacement_bear_detected():
    rows = _base() + [(1.000, 1.0001, 0.9938, 0.994), (0.994, 0.9941, 0.9875, 0.988), (0.988, 0.9882, 0.9815, 0.982)]
    df = df_from_ohlc(rows)
    d = find_displacement(df, atr(df, 14).to_numpy(), "bear", 25, CFG)
    assert d is not None and d.fvg.direction == "bear"


# ---------------- liquidity sweep vs breakout ----------------
def _sweep_df(closes_after, lows_after):
    rows = [(1.0, 1.001, 0.999, 1.0)] * 30
    for c, lo in zip(closes_after, lows_after):
        rows.append((1.0, 1.001, lo, c))
    return df_from_ohlc(rows)


def _level(df, price=0.9985, side="SSL"):
    return LiquidityLevel(price, side, "TEST", "internal", df["time"].iat[0] + pd.Timedelta(minutes=5))


def test_valid_sell_side_sweep_reclaim():
    df = _sweep_df([1.0, 0.9992, 1.0003], [0.9990, 0.9970, 0.9990])
    sw, bo, pe = detect_sweeps(df, [_level(df)], atr(df, 14).to_numpy(), CFG)
    assert len(sw) == 1 and sw[0].direction == "BUY" and sw[0].extreme == pytest.approx(0.9970)
    assert sw[0].reclaim_idx == sw[0].pen_idx and not bo


def test_breakout_is_not_a_sweep():
    df = _sweep_df([0.9980, 0.9975, 0.9972, 0.9970, 0.9968], [0.9975, 0.9970, 0.9968, 0.9966, 0.9964])
    sw, bo, pe = detect_sweeps(df, [_level(df)], atr(df, 14).to_numpy(), CFG)
    assert not sw and len(bo) == 1


def test_pending_reclaim_is_not_confirmed():
    df = _sweep_df([0.9980], [0.9975])
    sw, bo, pe = detect_sweeps(df, [_level(df)], atr(df, 14).to_numpy(), CFG)
    assert not sw and not bo and len(pe) == 1


def test_sweep_needs_real_penetration():
    df = _sweep_df([1.0], [0.99849])           # pokes 0.00001 below: < 0.05 ATR
    sw, bo, pe = detect_sweeps(df, [_level(df)], atr(df, 14).to_numpy(), CFG)
    assert not sw and not pe


def test_buy_side_sweep():
    rows = [(1.0, 1.001, 0.999, 1.0)] * 30 + [(1.0, 1.0030, 0.9995, 1.0008)]
    df = df_from_ohlc(rows)
    lv = LiquidityLevel(1.0015, "BSL", "TEST", "internal", df["time"].iat[0] + pd.Timedelta(minutes=5))
    sw, _, _ = detect_sweeps(df, [lv], atr(df, 14).to_numpy(), CFG)
    assert len(sw) == 1 and sw[0].direction == "SELL" and sw[0].extreme == pytest.approx(1.0030)


def test_equal_lows_cluster():
    closes = [10, 9, 8, 9, 10, 9, 8.02, 9, 10, 11, 10]
    df = df_from_closes(closes, wick=0.0)
    st = analyze_structure(df, 2)
    eq = equal_levels(df, st, "M5", tol=0.1)
    assert any(l.source == "EQL" and abs(l.price - 8.0) < 0.05 for l in eq)


# ---------------- lot size ----------------
def test_lot_size_exact_and_never_exceeds_risk():
    r = calc_lot(EURUSD, 10000, 0.5, 1.10000, 1.09900, 0.0)    # 10 pips SL, $50 risk, $10/pip/lot
    assert r.ok and r.lot == pytest.approx(0.5) and r.risk_amount_actual == pytest.approx(50.0)
    r = calc_lot(EURUSD, 10000, 0.5, 1.10000, 1.09900, 7.0)    # commission included
    assert r.ok and r.risk_amount_actual <= 50.0 + 1e-9 and r.lot == pytest.approx(0.46)


@pytest.mark.parametrize("eq,sl", [(10000, 1.0990), (537.31, 1.0987), (25000, 1.0950), (1234.56, 1.09123)])
def test_lot_risk_cap_property(eq, sl):
    r = calc_lot(EURUSD, eq, 0.5, 1.1, sl, 7.0)
    if r.ok:
        assert r.risk_amount_actual <= eq * 0.005 + 1e-9
        assert abs(round(r.lot / 0.01) * 0.01 - r.lot) < 1e-9


def test_lot_rejects_when_min_lot_exceeds_risk():
    r = calc_lot(EURUSD, 500, 0.5, 1.1, 1.09, 0.0)             # $2.50 risk, 100 pip SL -> min lot risks $10
    assert not r.ok and "minimum lot" in r.reason


def test_volume_step_and_max_clamp():
    assert round_down_step(0.379, 0.01) == pytest.approx(0.37)
    r = calc_lot(EURUSD, 10_000_000, 0.5, 1.1, 1.0999, 0.0)
    assert r.ok and r.lot == 100
