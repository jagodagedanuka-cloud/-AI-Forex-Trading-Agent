from datetime import timedelta

import pytest

from afa.config import SettingsStore
from afa.execution import MAGIC, ExecError, ExecutionService
from afa.engine import analyze
from afa.config import StrategyConfig

from .fakes import FakeBroker, MemoryStore
from .helpers import snapshot
from .scenario import build_buy_scenario


@pytest.fixture()
def env(tmp_path):
    fr = build_buy_scenario("ready")
    snap = snapshot(fr, spread=0.00003)
    a = analyze(snap, StrategyConfig())
    setup = a.setup
    now = snap.now
    broker = FakeBroker(now, bid=setup.entry - 0.00003, ask=setup.entry)
    store = MemoryStore()
    store.save_signal(setup.__dict__.copy(), "demo")
    settings = SettingsStore(tmp_path / "s.json")
    svc = ExecutionService(broker, store, settings, now_fn=lambda: svc.clock)
    svc.clock = now
    return svc, broker, store, setup


KEY = "idem-key-00001"


def test_approve_happy_path_places_one_order_per_tp(env):
    svc, broker, store, s = env
    r = svc.approve(s.signal_id, KEY)
    assert r["status"] == "EXECUTED" and len(broker.sent) >= 1
    assert all(o["sl"] == s.sl for o in broker.sent)
    assert broker.sent[0]["tp"] == s.tp1 and all(o["comment"].startswith(f"AFA:{s.signal_id}") for o in broker.sent)
    assert sum(o["lots"] for o in broker.sent) <= s.lot + 1e-9 + 0.0   # never above computed size
    assert store.sig[s.signal_id]["status"] == "EXECUTED"
    assert ("APPROVED_EXECUTED", s.signal_id, "EURUSD", "demo") in store.journal


def test_duplicate_execution_is_impossible(env):
    svc, broker, store, s = env
    r1 = svc.approve(s.signal_id, KEY)
    n = len(broker.sent)
    r2 = svc.approve(s.signal_id, KEY)                          # same key
    r3 = svc.approve(s.signal_id, "another-key-0002")            # different key, same signal
    assert len(broker.sent) == n and r2["idempotent_replay"] and r3["idempotent_replay"]
    assert r2["status"] == r1["status"]


def test_idempotency_key_required(env):
    svc, *_ = env
    with pytest.raises(ExecError) as e:
        svc.approve(env[3].signal_id, "")
    assert e.value.code == "IDEMPOTENCY_KEY_REQUIRED"


def test_expired_signal_rejected_and_marked(env):
    svc, broker, store, s = env
    svc.clock = svc.clock + timedelta(minutes=60)
    broker.now = svc.clock
    with pytest.raises(ExecError) as e:
        svc.approve(s.signal_id, KEY)
    assert e.value.code == "EXPIRED" and store.sig[s.signal_id]["status"] == "EXPIRED" and not broker.sent


def test_unknown_signal(env):
    with pytest.raises(ExecError) as e:
        env[0].approve("nope", KEY)
    assert e.value.http == 404


@pytest.mark.parametrize("mut,code", [
    (lambda b, s: setattr(b, "ask", s.entry + 0.5 * abs(s.entry - s.sl)) or setattr(b, "bid", b.ask - 0.00003), "PRICE_MOVED"),
    (lambda b, s: setattr(b, "tick_age", 300.0), "STALE_PRICE"),
    (lambda b, s: setattr(b, "tradable", False), "MARKET_CLOSED"),
    (lambda b, s: setattr(b, "trade_ok", False), "TRADING_DISABLED"),
    (lambda b, s: setattr(b, "margin", 99999.0), "MARGIN"),
    (lambda b, s: setattr(b, "is_connected", False), "MT5_DISCONNECTED"),
    (lambda b, s: setattr(b, "equity", 100.0), "RISK"),
    (lambda b, s: setattr(b, "bid", b.ask - 0.00018), "SPREAD"),
])
def test_revalidation_blocks_and_does_not_burn_signal(env, mut, code):
    svc, broker, store, s = env
    mut(broker, s)
    with pytest.raises(ExecError) as e:
        svc.approve(s.signal_id, KEY)
    assert e.value.code == code and not broker.sent
    assert store.sig[s.signal_id]["status"] == "PENDING" and s.signal_id not in store.exec


def test_live_account_blocked_unless_enabled(env):
    svc, broker, store, s = env
    broker.mode = "live"
    with pytest.raises(ExecError) as e:
        svc.approve(s.signal_id, KEY)
    assert e.value.code == "LIVE_DISABLED" and not broker.sent
    svc.settings.update({"allow_live": True})
    assert svc.approve(s.signal_id, KEY)["account_mode"] == "live"


def test_existing_agent_position_blocks_duplicate(env):
    svc, broker, store, s = env
    broker.open_positions = [dict(symbol="EURUSD", magic=MAGIC)]
    with pytest.raises(ExecError) as e:
        svc.approve(s.signal_id, KEY)
    assert e.value.code == "DUPLICATE_POSITION"


def test_actual_mt5_error_is_returned(env):
    svc, broker, store, s = env
    err = dict(ok=False, ambiguous=False, retcode=10019, comment="No money")
    broker.script = [err, err, err]
    r = svc.approve(s.signal_id, KEY)
    assert r["status"] == "FAILED" and "10019" in r["message"] and "No money" in r["message"]
    assert store.sig[s.signal_id]["status"] == "FAILED"


def test_ambiguous_result_stops_and_is_never_resent(env):
    svc, broker, store, s = env
    broker.script = [dict(ok=False, ambiguous=True, retcode=None, comment="no response")]
    r = svc.approve(s.signal_id, KEY)
    n = len(broker.sent)
    assert r["status"] == "UNKNOWN" and n == 1
    again = svc.approve(s.signal_id, KEY)
    assert len(broker.sent) == n and again["idempotent_replay"]


def test_reject_records_journal(env):
    svc, broker, store, s = env
    svc.reject(s.signal_id, "not convinced")
    assert store.sig[s.signal_id]["status"] == "REJECTED" and not broker.sent
    with pytest.raises(ExecError):
        svc.approve(s.signal_id, KEY)
