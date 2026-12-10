"""Economic calendar through a configurable HTTP JSON API. If unavailable: status says so, protection is NOT active."""
from __future__ import annotations

import json
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional

from .config import SYMBOL_CURRENCIES, RuntimeSettings

TRACKED = {"USD", "GBP", "EUR", "AUD"}


def _parse_time(v) -> Optional[datetime]:
    if v is None or v == "":
        return None
    try:
        if isinstance(v, (int, float)):
            return datetime.fromtimestamp(v, tz=timezone.utc).replace(tzinfo=None)
        d = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
        return d.astimezone(timezone.utc).replace(tzinfo=None) if d.tzinfo else d
    except ValueError:
        return None


def parse_events(raw) -> list:
    """Tolerant mapper. Default matches the public Forex-Factory-style weekly JSON; other providers work if they
    expose similar keys (title|event, country|currency, date|time|timestamp, impact, forecast, previous, actual)."""
    if isinstance(raw, dict):
        raw = raw.get("events") or raw.get("data") or raw.get("result") or []
    out = []
    for e in raw:
        cur = str(e.get("country") or e.get("currency") or "").upper()
        t = _parse_time(e.get("date") or e.get("time") or e.get("timestamp"))
        if cur not in TRACKED or t is None:
            continue
        imp = str(e.get("impact") or "").strip().capitalize()
        out.append({"event": e.get("title") or e.get("event") or "", "currency": cur, "impact": imp,
                    "forecast": e.get("forecast"), "previous": e.get("previous"), "actual": e.get("actual"),
                    "time": t})
    return sorted(out, key=lambda x: x["time"])


class NewsService:
    def __init__(self, url: str | None, api_key: str | None = None, key_header: str = "Authorization",
                 fetcher: Callable | None = None):
        self.url, self.api_key, self.key_header = url, api_key, key_header
        self._fetch = fetcher or self._http
        self.events: list = []
        self.status = "unconfigured" if not url else "disconnected"
        self.error: Optional[str] = None
        self.updated: Optional[datetime] = None

    def _http(self):
        req = urllib.request.Request(self.url, headers={"User-Agent": "AI-Forex-Agent/1.0"})
        if self.api_key:
            req.add_header(self.key_header, self.api_key)
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.loads(r.read().decode())

    def refresh(self, now: datetime | None = None) -> str:
        if not self.url:
            self.status, self.error = "unconfigured", "NEWS_API_URL is not set"
            return self.status
        try:
            self.events = parse_events(self._fetch())
            self.status, self.error = "connected", None
            self.updated = now or datetime.now(timezone.utc).replace(tzinfo=None)
        except Exception as e:           # noqa: BLE001 - any failure => honest disconnected state
            self.status, self.error = "disconnected", f"{type(e).__name__}: {e}"
        return self.status

    def info(self) -> dict:
        return {"status": self.status, "error": self.error, "updated": self.updated, "url_configured": bool(self.url)}

    def upcoming(self, now: datetime, hours: int = 48, currencies=None) -> list:
        end = now + timedelta(hours=hours)
        return [e for e in self.events if now - timedelta(hours=2) <= e["time"] <= end
                and (not currencies or e["currency"] in currencies)]

    def check(self, symbol: str, now: datetime, s: RuntimeSettings) -> dict:
        if not s.news_filter_enabled:
            return {"active": False, "blocked": False, "reason": "News filter disabled in settings"}
        if self.status != "connected":
            return {"active": False, "blocked": bool(s.block_if_news_unavailable),
                    "reason": f"Economic calendar {self.status}: news protection is NOT active"}
        cur = set(SYMBOL_CURRENCIES.get(symbol, []))
        before, after = timedelta(minutes=s.news_block_minutes_before), timedelta(minutes=s.news_block_minutes_after)
        for e in self.events:
            if e["currency"] in cur and e["impact"] in s.news_impacts and e["time"] - before <= now <= e["time"] + after:
                return {"active": True, "blocked": True,
                        "reason": f"{e['impact']}-impact {e['currency']} {e['event']} at {e['time']:%H:%M} UTC"}
        return {"active": True, "blocked": False, "reason": "No restricted news window"}
