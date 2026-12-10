"""Authentication: API key (PBKDF2-hashed in .env) -> short-lived JWT. No secrets in code."""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
import time
from collections import defaultdict, deque

import jwt

ITER = 240_000


def hash_api_key(key: str, salt: bytes | None = None) -> str:
    salt = salt or os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", key.encode(), salt, ITER)
    return f"pbkdf2${ITER}${base64.b64encode(salt).decode()}${base64.b64encode(dk).decode()}"


def verify_api_key(key: str, stored: str) -> bool:
    try:
        _, it, salt, dk = stored.split("$")
        calc = hashlib.pbkdf2_hmac("sha256", key.encode(), base64.b64decode(salt), int(it))
        return hmac.compare_digest(calc, base64.b64decode(dk))
    except Exception:                  # noqa: BLE001
        return False


def new_api_key() -> str:
    return secrets.token_urlsafe(32)


class TokenService:
    def __init__(self, secret: str, ttl_seconds: int = 12 * 3600):
        if not secret or len(secret) < 32:
            raise ValueError("JWT_SECRET must be set and at least 32 characters")
        self.secret, self.ttl = secret, ttl_seconds

    def issue(self, sub: str = "owner") -> str:
        now = int(time.time())
        return jwt.encode({"sub": sub, "iat": now, "exp": now + self.ttl}, self.secret, algorithm="HS256")

    def verify(self, token: str) -> dict:
        return jwt.decode(token, self.secret, algorithms=["HS256"])


class RateLimiter:
    def __init__(self, limit: int, window: float, clock=time.monotonic):
        self.limit, self.window, self.clock = limit, window, clock
        self.hits = defaultdict(deque)

    def allow(self, key: str) -> bool:
        now = self.clock()
        q = self.hits[key]
        while q and now - q[0] > self.window:
            q.popleft()
        if len(q) >= self.limit:
            return False
        q.append(now)
        return True
