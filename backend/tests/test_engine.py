import copy
import json

import pandas as pd
import pytest

from afa.config import StrategyConfig
from afa.engine import analyze
from afa.risk import calc_lot

from .helpers import snapshot
from .scenario import CTX, build_buy_scenario

CFG = StrategyConfig()
SP = 0.00003


def run(upto="ready", mirror=False, **kw):
    fr = build_buy_scenario(upto, mirror)
    return fr, analyze(snapshot(fr, spread=SP, **kw), CFG)


def test_full_buy_setup_is_generated_with_structure_based_sl():
    fr, a = run()
    s = a.setup
    assert a.status == "BUY" and a.stage == 8 and s is not None
    sweep_extreme = a.sweep["extreme"]
    assert s.sl < sweep_extreme                                    # SL beyond the sweep low, with buffer
    assert s.sl == pytest.approx(sweep_extreme - max(CFG.sl_buffer_atr * CTX["a5"], 2 * SP), rel=0.2, abs=5e-5)
    assert s.entry > s.sl and s.tp1 > s.entry
    assert s.rr1 == pytest.approx((s.tp1 - s.entry) / (s.entry - s.sl), abs=0.01)
    assert s.rr1 >= CFG.min_rr_tp1
    assert s.risk_amount <= 10000 * 0.005 + 1e-6                   # never above 0.5 %
    assert a.sweep["side"] == "SSL" and a.displacement["strength_atr"] >= CFG.disp_total_min_atr
    assert a.fvg["mitigated"] is False and a.structure_confirm["direction"] == "bull"
    assert len(s.explanation) >= 7
    json.dumps(a.to_dict())                                        # API-serialisable


def test_full_sell_setup_mirror():
    fr, a = run(mirror=True)
    s = a.setup
    assert a.status == "SELL" and s is not None
    assert s.sl > a.sweep["extreme"] and s.entry < s.sl and s.tp1 < s.entry
    assert a.sweep["side"] == "BSL" and a.fvg["direction"] == "bear"


@pytest.mark.parametrize("upto,stage", [("displacement", 6), ("no_confirm", 6), ("no_retrace", 6)])
def test_missing_conditions_never_produce_a_signal(upto, stage):
    _, a = run(upto)
    assert a.setup is None and a.status in ("WAIT", "NO_TRADE") and a.stage == stage


def test_no_sweep_no_trade():
    fr = build_buy_scenario("ready")
    base = {tf: df.iloc[:-60 // {"M5": 1, "M15": 3, "M30": 6, "H1": 12, "H4": 48, "D1": 288}[tf] or None] if False else df
            for tf, df in fr.items()}
    # cut the last 1.5 hours off every frame => the sweep / displacement have not happened yet
    cut = fr["M5"]["time"].iat[-1] - pd.Timedelta(minutes=90)
    cutf = {tf: df[df["time"] + pd.Timedelta(minutes={"M5": 5, "M15": 15, "M30": 30, "H1": 60, "H4": 240, "D1": 1440}[tf]) <= cut + pd.Timedelta(minutes=5)].reset_index(drop=True)
            for tf, df in fr.items()}
    a = analyze(snapshot(cutf, spread=SP), CFG)
    assert a.setup is None and a.status in ("WAIT", "NO_TRADE")


def test_htf_misalignment_blocks_buy():
    fr = build_buy_scenario("ready")
    bear = build_buy_scenario("ready", mirror=True)
    mixed = dict(fr)
    mixed["D1"], mixed["H4"] = bear["D1"], bear["H4"]
    a = analyze(snapshot(mixed, spread=SP), CFG)
    assert a.setup is None


@pytest.mark.parametrize("issue", ["STALE_DATA: last tick 120s old", "MARKET_CLOSED: weekend / no ticks",
                                   "ABNORMAL_SPREAD: 90 pts vs median 10", "MT5_DISCONNECTED: x"])
def test_data_health_issue_blocks_confirmed_signal(issue):
    _, a = run(issues=[issue])
    assert a.setup is None and a.status == "NO_TRADE"


def test_news_block_prevents_signal():
    fr = build_buy_scenario("ready")
    a = analyze(snapshot(fr, spread=SP), CFG, news={"blocked": True, "reason": "USD CPI in 10 min", "active": True})
    assert a.setup is None and a.status == "NO_TRADE"


def test_wide_spread_rejected():
    fr = build_buy_scenario("ready")
    a = analyze(snapshot(fr, spread=0.0015), CFG)
    assert a.setup is None


def test_sl_too_wide_for_risk_rejected_by_min_lot():
    _, a = run(equity=120.0)               # 0.5% of 120 = $0.60; min lot would exceed it
    assert a.setup is None and a.status == "NO_TRADE"
    assert "minimum lot" in " ".join(a.reasons)


def test_missing_equity_blocks():
    _, a = run(equity=None)
    assert a.setup is None


def test_signal_id_is_stable_across_rescans():
    _, a1 = run()
    _, a2 = run()
    assert a1.setup.signal_id == a2.setup.signal_id


def test_lot_matches_independent_calculation():
    _, a = run()
    s = a.setup
    ref = calc_lot(snapshot(build_buy_scenario("ready")).spec, 10000, 0.5, s.entry, s.sl, 7.0)
    assert s.lot == ref.lot
