"""API + DB tests. Skipped automatically where fastapi/sqlalchemy/httpx are not installed (they run in CI)."""
import pytest

pytest.importorskip("fastapi")
pytest.importorskip("sqlalchemy")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402

from afa.db import SqlStore  # noqa: E402
from afa.security import hash_api_key  # noqa: E402

from .fakes import FakeBroker  # noqa: E402


@pytest.fixture()
def client(tmp_path, monkeypatch):
    from datetime import datetime
    import afa.main as m
    monkeypatch.setenv("JWT_SECRET", "j" * 48)
    monkeypatch.setenv("AFA_API_KEY_HASH", hash_api_key("k" * 40))
    monkeypatch.setenv("SETTINGS_FILE", str(tmp_path / "s.json"))
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path}/t.db")
    monkeypatch.setattr(m, "MT5Broker", lambda *a, **k: FakeBroker(datetime.utcnow()))
    with TestClient(m.app) as c:
        yield c


def tok(c):
    return {"Authorization": "Bearer " + c.post("/api/v1/auth/login", json={"api_key": "k" * 40}).json()["token"]}


def test_health_public_everything_else_needs_token(client):
    assert client.get("/api/v1/health").json() == {"ok": True}
    for path in ["/api/v1/account", "/api/v1/signals", "/api/v1/positions", "/api/v1/settings", "/api/v1/status"]:
        assert client.get(path).status_code == 401
    assert client.post("/api/v1/signals/x/approve", headers={"Idempotency-Key": "12345678"}).status_code == 401
    assert client.get("/api/v1/account", headers={"Authorization": "Bearer junk"}).status_code == 401


def test_login_rejects_bad_key_and_rate_limits(client):
    assert client.post("/api/v1/auth/login", json={"api_key": "w" * 40}).status_code == 401
    codes = [client.post("/api/v1/auth/login", json={"api_key": "w" * 40}).status_code for _ in range(8)]
    assert 429 in codes


def test_settings_roundtrip_and_validation(client):
    h = tok(client)
    assert client.put("/api/v1/settings", json={"risk_pct": 0.3}, headers=h).json()["risk_pct"] == 0.3
    assert client.put("/api/v1/settings", json={"risk_pct": 9}, headers=h).status_code == 422


def test_approve_unknown_signal_404(client):
    r = client.post("/api/v1/signals/nope/approve", headers={**tok(client), "Idempotency-Key": "abcdefgh12"})
    assert r.status_code == 404


def test_store_claim_is_atomic(tmp_path):
    s = SqlStore(f"sqlite:///{tmp_path}/a.db")
    assert s.claim_execution("sig1", "key-aaaa1", "demo")
    assert not s.claim_execution("sig1", "key-bbbb2", "demo")      # same signal, other key
    assert not s.claim_execution("sig2", "key-aaaa1", "demo")      # same key, other signal
