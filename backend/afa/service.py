"""Orchestration: data fetching, health checks, scanning all symbols, signal persistence."""
from __future__ import annotations

import threading
import time
from datetime import datetime
from typing import Callable, Optional

import pandas as pd

from .analytics import session_of
from .broker import Broker, BrokerError
from .config import SYMBOLS, TIMEFRAMES, SettingsStore
from .engine import Analysis, analyze
from .health import check_data_health
from .models import Snapshot

COUNTS = {"D1": 200, "H4": 300, "H1": 400, "M30": 400, "M15": 500, "M5": 600}
TTL = {"D1": 300, "H4": 120, "H1": 90, "M30": 60, "M15": 30, "M5": 8}


class AgentService:
    def __init__(self, broker: Broker, store, settings: SettingsStore, news, now_fn: Callable[[], datetime] = datetime.utcnow):
        self.broker, self.store, self.settings, self.news, self.now = broker, store, settings, news, now_fn
        self.analyses: dict = {}
        self.cache: dict = {}
        self.last_scan: Optional[datetime] = None
        self.last_error: Optional[str] = None
        self.lock = threading.Lock()

    # ---- data -------------------------------------------------------------------------------------
    def frames(self, symbol: str, tfs=None) -> dict:
        out, t = {}, time.monotonic()
        for tf in tfs or TIMEFRAMES:
            hit = self.cache.get((symbol, tf))
            if hit and t - hit[0] < TTL[tf]:
                out[tf] = hit[1]
                continue
            df = self.broker.rates(symbol, tf, COUNTS[tf])
            self.cache[(symbol, tf)] = (t, df)
            out[tf] = df
        return out

    def snapshot(self, symbol: str) -> Snapshot:
        s = self.settings.settings
        now = self.now()
        acct = self.broker.account()
        spec = self.broker.symbol_spec(symbol)
        tick = self.broker.tick(symbol)
        frames = self.frames(symbol)
        med = float(frames["M5"]["spread"].tail(200).median()) if "spread" in frames["M5"] else None
        issues = check_data_health(
            now=now, tick_time=tick.time if tick else None, bid=tick.bid if tick else None, ask=tick.ask if tick else None,
            last_m5_open=frames["M5"]["time"].iat[-1], spread_points=((tick.ask - tick.bid) / spec.point) if tick else None,
            spread_median_points=med, stale_seconds=s.stale_tick_seconds, abnormal_spread_mult=s.abnormal_spread_mult,
            trade_allowed=self.broker.trade_allowed(symbol), connected=True)
        if s.restrict_to_sessions:
            sess = session_of(now)
            ok = sess == "OVERLAP" and any(x in s.sessions_enabled for x in ("LONDON", "NEW_YORK")) or sess in s.sessions_enabled
            if not ok:
                issues.append(f"SESSION: {sess} is not an enabled trading session")
        return Snapshot(symbol=symbol, spec=spec, frames=frames, tick=tick, now=now, issues=issues,
                        equity=acct["equity"], account_mode=acct["mode"], commission_per_lot=s.commission_per_lot,
                        spread_points_median=med)

    # ---- scanning ---------------------------------------------------------------------------------
    def scan_symbol(self, symbol: str) -> Analysis:
        s = self.settings.settings
        try:
            snap = self.snapshot(symbol)
            a = analyze(snap, s.strategy_config(), s.risk_pct, self.news.check(symbol, snap.now, s))
        except BrokerError as e:
            a = Analysis(symbol=symbol, time=pd.Timestamp(self.now()), status="NO_TRADE",
                         data_issues=[f"MT5_DISCONNECTED: {e}"], reasons=["Backend cannot reach MT5 - no signals"])
            self.last_error = str(e)
        self.analyses[symbol] = a
        return a

    def scan_all(self) -> list:
        """Returns the list of NEW pending signals created by this scan."""
        s = self.settings.settings
        new = []
        with self.lock:
            self.store.expire_pending(self.now())
            for sym in s.symbols:
                a = self.scan_symbol(sym)
                if a.setup is not None:
                    try:
                        mode = self.broker.account()["mode"]
                    except BrokerError:
                        continue
                    sd = a.setup.__dict__.copy()
                    if self.store.save_signal(sd, mode):
                        self.store.journal_add("SETUP_GENERATED", a.setup.signal_id, sym, mode, a.to_dict())
                        new.append(a.setup)
            self.last_scan = self.now()
        return new

    # ---- views ------------------------------------------------------------------------------------
    def overview(self) -> list:
        out = []
        for sym in self.settings.settings.symbols:
            try:
                spec = self.broker.symbol_spec(sym)
                t = self.broker.tick(sym)
                d1 = self.frames(sym, ["D1"])["D1"]
                prev = float(d1["close"].iat[-1])
                mid = (t.bid + t.ask) / 2 if t else None
                out.append({"symbol": sym, "broker_symbol": spec.name, "bid": t.bid if t else None, "ask": t.ask if t else None,
                            "spread_pips": round((t.ask - t.bid) / spec.pip, 1) if t else None, "digits": spec.digits,
                            "tick_time": t.time if t else None,
                            "change_pct": round((mid - prev) / prev * 100, 2) if mid else None,
                            "status": self.analyses[sym].status if sym in self.analyses else "WAIT"})
            except BrokerError as e:
                out.append({"symbol": sym, "error": str(e)})
        return out

    def system_status(self, ws_clients: int = 0) -> dict:
        now = self.now()
        try:
            mt5_ok = self.broker.connected()
            acct = self.broker.account() if mt5_ok else None
        except BrokerError:
            mt5_ok, acct = False, None
        feed = {}
        for sym in self.settings.settings.symbols:
            try:
                t = self.broker.tick(sym) if mt5_ok else None
                feed[sym] = None if t is None else round((now - t.time).total_seconds(), 1)
            except BrokerError:
                feed[sym] = None
        age = None if self.last_scan is None else (now - self.last_scan).total_seconds()
        stale = self.settings.settings.stale_tick_seconds
        return {
            "backend": {"ok": True, "time": now},
            "mt5": {"ok": mt5_ok, "account_mode": acct and acct["mode"], "server": acct and acct["server"],
                    "login": acct and acct["login"], "trade_allowed": acct and acct["trade_allowed"]},
            "data_feed": {"ok": bool(feed) and all(v is not None and v <= stale for v in feed.values()), "tick_age_seconds": feed},
            "strategy_engine": {"ok": age is not None and age < 5 * self.settings.settings.scan_interval_seconds + 30,
                                "last_scan_age_seconds": age, "last_error": self.last_error},
            "economic_calendar": self.news.info(),
            "database": {"ok": self.store.ok()},
            "websocket": {"clients": ws_clients},
        }
