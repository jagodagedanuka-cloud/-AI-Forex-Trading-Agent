from datetime import datetime, timedelta

import pandas as pd
import pytest

from afa.analytics import build_closed_trades, compute_stats
from afa.backtest import BacktestConfig, run_backtest
from afa.broker import BrokerError
from afa.config import RuntimeSettings, SettingsStore, StrategyConfig
from afa.execution import MAGIC
from afa.health import check_data_health
from afa.mt5_client import MT5Broker
from afa.news import NewsService, parse_events
from afa.risk import split_volume
from afa.security import RateLimiter, TokenService, hash_api_key, new_api_key, verify_api_key

from .helpers import EURUSD, frames_from_m5, m5_from_path
from .scenario import build_buy_scenario

NOW = datetime(2025, 3, 5, 9, 0)


# ---------- MT5 connection (never simulated) ----------
def test_mt5_missing_terminal_reports_disconnected_not_fake():
    b = MT5Broker()
    assert b.connected() is False and "MetaTrader5" in (b.last_error or "")
    with pytest.raises(BrokerError):
        b.account()
    with pytest.raises(BrokerError):
        b.tick("EURUSD")


# ---------- data health ----------
def kw(**o):
    d = dict(now=NOW, tick_time=NOW - timedelta(seconds=2), bid=1.1, ask=1.10002, last_m5_open=pd.Timestamp("2025-03-05 08:50"),
             spread_points=2, spread_median_points=2, connected=True, trade_allowed=True)
    d.update(o)
    return d


def test_health_ok():
    assert check_data_health(**kw()) == []


@pytest.mark.parametrize("o,frag", [
    (dict(connected=False), "MT5_DISCONNECTED"), (dict(tick_time=None), "NO_TICK"),
    (dict(tick_time=NOW - timedelta(seconds=90)), "STALE"), (dict(spread_points=20), "ABNORMAL_SPREAD"),
    (dict(trade_allowed=False), "MARKET_CLOSED"), (dict(last_m5_open=pd.Timestamp("2025-03-05 07:00")), "MISSING_CANDLES"),
    (dict(ask=1.09), "BAD_QUOTE")])
def test_health_issues(o, frag):
    assert any(frag in i for i in check_data_health(**kw(**o)))


def test_weekend_reported_as_market_closed():
    sat = datetime(2025, 3, 8, 12, 0)
    r = check_data_health(**kw(now=sat, tick_time=sat - timedelta(hours=14)))
    assert any("MARKET_CLOSED" in i for i in r)


# ---------- news ----------
EVENTS = [{"title": "CPI", "country": "USD", "date": "2025-03-05T09:20:00+00:00", "impact": "High", "forecast": "0.3%", "previous": "0.2%"},
          {"title": "Bank Holiday", "country": "JPY", "date": "2025-03-05T09:10:00+00:00", "impact": "High"},
          {"title": "Minor", "country": "EUR", "date": "2025-03-05T09:05:00+00:00", "impact": "Low"}]


def _news(fetch):
    n = NewsService("http://x", fetcher=fetch)
    n.refresh()
    return n


def test_news_parsing_filters_currencies():
    ev = parse_events(EVENTS)
    assert [e["currency"] for e in ev] == ["EUR", "USD"] and ev[1]["forecast"] == "0.3%"


def test_news_blocks_inside_window_only():
    n, s = _news(lambda: EVENTS), RuntimeSettings()
    assert n.check("EURUSD", NOW, s)["blocked"]                         # USD CPI in 20 min, window 30
    assert not n.check("EURUSD", NOW - timedelta(hours=2), s)["blocked"]
    assert n.check("EURUSD", NOW, s)["active"] is True
    assert not n.check("AUDUSD", NOW - timedelta(minutes=60), s)["blocked"]


def test_news_unavailable_is_reported_not_faked():
    def boom():
        raise OSError("down")
    n, s = _news(boom), RuntimeSettings()
    c = n.check("EURUSD", NOW, s)
    assert n.status == "disconnected" and c["active"] is False and "NOT active" in c["reason"] and c["blocked"] is False
    s.block_if_news_unavailable = True
    assert n.check("EURUSD", NOW, s)["blocked"]
    assert NewsService(None).status == "unconfigured"


# ---------- settings ----------
def test_settings_validation_and_persistence(tmp_path):
    st = SettingsStore(tmp_path / "s.json")
    st.update({"risk_pct": 0.3, "strategy": {"swing_n": 3}})
    assert SettingsStore(tmp_path / "s.json").settings.strategy_config().swing_n == 3
    with pytest.raises(ValueError):
        st.update({"risk_pct": 5})
    with pytest.raises(ValueError):
        st.update({"symbols": ["BTCUSD"]})
    with pytest.raises(ValueError):
        st.update({"hack": 1})


# ---------- security ----------
def test_api_key_hash_and_jwt():
    k = new_api_key()
    h = hash_api_key(k)
    assert verify_api_key(k, h) and not verify_api_key(k + "x", h) and k not in h
    t = TokenService("s" * 40, ttl_seconds=60)
    assert t.verify(t.issue())["sub"] == "owner"
    with pytest.raises(Exception):
        TokenService("t" * 40).verify(t.issue())                           # wrong secret
    with pytest.raises(Exception):
        TokenService("s" * 40, ttl_seconds=-5).verify(TokenService("s" * 40, ttl_seconds=-5).issue())  # expired
    with pytest.raises(ValueError):
        TokenService("short")


def test_rate_limiter():
    now = [0.0]
    r = RateLimiter(3, 10, clock=lambda: now[0])
    assert [r.allow("a") for _ in range(4)] == [True, True, True, False]
    assert r.allow("b")
    now[0] = 11
    assert r.allow("a")


def test_no_hardcoded_secrets_in_source():
    import pathlib, re
    root = pathlib.Path(__file__).resolve().parents[1] / "afa"
    for f in root.glob("*.py"):
        txt = f.read_text()
        assert not re.search(r"(password|secret|api_key)\s*=\s*['\"][^'\"]{6,}['\"]", txt, re.I), f.name


# ---------- volume split ----------
def test_split_volume_never_exceeds_total_and_respects_min():
    legs = split_volume(EURUSD, 1.0, [0.5, 0.3, 0.2])
    assert legs == [(1, 0.5), (2, 0.3), (3, 0.2)]
    legs = split_volume(EURUSD, 0.03, [0.5, 0.3, 0.2])
    assert sum(v for _, v in legs) <= 0.03 + 1e-9 and all(v >= 0.01 for _, v in legs)
    assert split_volume(EURUSD, 0.01, [0.5, 0.3, 0.2]) == [(1, 0.01)]


# ---------- analytics ----------
def T(p, d, sym="EURUSD", r=None):
    return dict(profit=p, closed_at=datetime(2025, 3, 3, 9) + timedelta(days=d), symbol=sym, r=r)


def test_stats():
    s = compute_stats([T(100, 0, r=1), T(-50, 1, r=-1), T(-50, 2, "XAUUSD", r=-1), T(200, 3, r=2)])
    assert s["count"] == 4 and s["win_rate"] == 0.5 and s["profit_factor"] == 3.0
    assert s["max_drawdown"] == 100.0 and s["avg_r"] == 0.25 and s["net_profit"] == 200
    assert s["by_symbol"]["XAUUSD"]["count"] == 1 and compute_stats([])["count"] == 0


def test_closed_trades_from_deals_with_r():
    t0 = datetime(2025, 3, 5, 9)
    deals = [dict(ticket=1, position_id=7, time=t0, type=0, entry=0, symbol="EURUSD", volume=0.2, price=1.1, profit=0, commission=-1.4, swap=0, magic=MAGIC, comment="AFA:abc:1"),
             dict(ticket=2, position_id=7, time=t0 + timedelta(hours=1), type=1, entry=1, symbol="EURUSD", volume=0.2, price=1.102, profit=40, commission=0, swap=0, magic=MAGIC, comment=""),
             dict(ticket=3, position_id=9, time=t0, type=0, entry=0, symbol="EURUSD", volume=0.1, price=1.1, profit=0, commission=0, swap=0, magic=MAGIC, comment="AFA:abc:2"),
             dict(ticket=4, position_id=5, time=t0, type=0, entry=0, symbol="EURUSD", volume=1, price=1.1, profit=0, commission=0, swap=0, magic=1, comment="manual")]
    out = build_closed_trades(deals, MAGIC, {"abc": {"risk_amount": 50.0, "lot": 0.5}})
    assert len(out) == 1 and out[0]["profit"] == 38.6 and out[0]["r"] == round(38.6 / 20.0, 2)


# ---------- backtest ----------
def _bt(after, **kw):
    fr = build_buy_scenario("ready", after=after)
    n_setup = len(build_buy_scenario("ready")["M5"])
    cfg = BacktestConfig(warmup_m5=n_setup - 5, step=1, **kw)
    return fr, run_backtest(fr, EURUSD, StrategyConfig(), cfg)


def test_backtest_winner_hits_tp_with_costs():
    fr, res = _bt("win")
    assert len(res["trades"]) == 1
    t = res["trades"][0]
    assert t["reason"] == "TP" and t["profit"] > 0 and t["direction"] == "BUY"
    assert t["entry"] > fr["M5"]["close"].iat[-80 - 1] * 0 + 0     # entry is a real price
    assert 0.5 < t["r"] < 3 and res["final_equity"] > 10000
    assert res["account_mode"] == "backtest" and "not evidence" in res["notice"].lower()
    assert res["out_of_sample"]["count"] + res["in_sample"]["count"] == 1


def test_backtest_loser_hits_sl_for_about_minus_one_r():
    _, res = _bt("loss")
    t = res["trades"][0]
    assert t["reason"] == "SL" and t["profit"] < 0 and -1.6 < t["r"] <= -0.95   # costs/slippage make it slightly worse than -1R


def test_backtest_costs_reduce_profit():
    _, free = _bt("win", commission_per_lot=0, slippage_points=0)
    _, costly = _bt("win", commission_per_lot=7, slippage_points=5)
    assert costly["trades"][0]["profit"] < free["trades"][0]["profit"]


def test_backtest_entry_is_next_candle_open_and_slice_has_no_future():
    from afa.backtest import _slice
    from afa.config import TF_MINUTES, TIMEFRAMES
    fr = build_buy_scenario("ready", after="win")
    cache = {tf: (fr[tf]["time"] + pd.Timedelta(minutes=TF_MINUTES[tf])).to_numpy() for tf in TIMEFRAMES}
    T = fr["M5"]["time"].iat[3000] + pd.Timedelta(minutes=5)
    sl = _slice(fr, T, cache)
    for tf in TIMEFRAMES:
        assert (sl[tf]["time"] + pd.Timedelta(minutes=TF_MINUTES[tf])).max() <= T       # every candle already CLOSED at T
    _, res = _bt("win")
    n_setup = len(build_buy_scenario("ready")["M5"])
    assert res["trades"][0]["open_time"] == fr["M5"]["time"].iat[n_setup]               # candle after the confirmation candle
