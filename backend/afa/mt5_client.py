"""Real MetaTrader 5 integration (Windows only: the MetaTrader5 package needs a local MT5 terminal)."""
from __future__ import annotations

import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Optional

import pandas as pd

from .broker import Broker, BrokerError
from .models import SymbolSpec, Tick

try:                                    # pragma: no cover - only importable on Windows with MT5 installed
    import MetaTrader5 as mt5
except Exception:                       # noqa: BLE001
    mt5 = None

TF = {"D1": "TIMEFRAME_D1", "H4": "TIMEFRAME_H4", "H1": "TIMEFRAME_H1", "M30": "TIMEFRAME_M30",
      "M15": "TIMEFRAME_M15", "M5": "TIMEFRAME_M5"}


class MT5Broker(Broker):                # pragma: no cover - needs a live terminal; see tests/test_mt5_contract.py
    def __init__(self, path: str | None = None, login: int | None = None, password: str | None = None,
                 server: str | None = None):
        self._lock = threading.RLock()
        self._cfg = dict(path=path, login=login, password=password, server=server)
        self._sym: dict = {}
        self._offset_h = 0.0
        self._init_error = None

    # ---- lifecycle -------------------------------------------------------------------------------
    def _ensure(self) -> bool:
        if mt5 is None:
            self._init_error = "MetaTrader5 Python package not available (needs Windows + MT5 terminal)"
            return False
        with self._lock:
            ti = mt5.terminal_info()
            if ti is not None and ti.connected:
                return True
            kw = {k: v for k, v in self._cfg.items() if v}
            if not mt5.initialize(**kw):
                self._init_error = f"initialize failed: {mt5.last_error()}"
                return False
            ti = mt5.terminal_info()
            ok = bool(ti and ti.connected)
            self._init_error = None if ok else "terminal not connected to broker server"
            return ok

    def connected(self) -> bool:
        return self._ensure()

    @property
    def last_error(self) -> Optional[str]:
        return self._init_error

    def _need(self):
        if not self._ensure():
            raise BrokerError(self._init_error or "MT5 disconnected")

    # ---- account ---------------------------------------------------------------------------------
    def account(self) -> dict:
        self._need()
        with self._lock:
            a = mt5.account_info()
            if a is None:
                raise BrokerError(f"account_info failed: {mt5.last_error()}")
            mode = {mt5.ACCOUNT_TRADE_MODE_DEMO: "demo", mt5.ACCOUNT_TRADE_MODE_CONTEST: "contest",
                    mt5.ACCOUNT_TRADE_MODE_REAL: "live"}.get(a.trade_mode, "live")
            ti = mt5.terminal_info()
            return dict(login=a.login, server=a.server, name=a.name, currency=a.currency, balance=a.balance,
                        equity=a.equity, margin=a.margin, free_margin=a.margin_free, leverage=a.leverage, mode=mode,
                        trade_allowed=bool(a.trade_allowed and ti.trade_allowed), company=a.company)

    # ---- symbols ---------------------------------------------------------------------------------
    def resolve_symbol(self, base: str) -> str:
        if base in self._sym:
            return self._sym[base]
        self._need()
        with self._lock:
            names = [s.name for s in (mt5.symbols_get() or [])]
            cands = [n for n in names if n.upper().startswith(base.upper()) and len(n) - len(base) <= 4]
            if not cands:
                raise BrokerError(f"symbol {base} (or a suffixed variant) is not offered by this broker account")
            cands.sort(key=lambda n: (n.upper() != base.upper(), len(n)))
            name = cands[0]
            if not mt5.symbol_select(name, True):
                raise BrokerError(f"could not add {name} to Market Watch: {mt5.last_error()}")
            self._sym[base] = name
            return name

    def symbol_spec(self, base: str) -> SymbolSpec:
        name = self.resolve_symbol(base)
        with self._lock:
            i = mt5.symbol_info(name)
        if i is None:
            raise BrokerError(f"symbol_info({name}) failed: {mt5.last_error()}")
        tv = getattr(i, "trade_tick_value_loss", 0) or i.trade_tick_value
        return SymbolSpec(name=name, base=base, digits=i.digits, point=i.point, tick_size=i.trade_tick_size,
                          tick_value=tv, contract_size=i.trade_contract_size, volume_min=i.volume_min,
                          volume_max=i.volume_max, volume_step=i.volume_step, stops_level=i.trade_stops_level,
                          currency_profit=i.currency_profit)

    def trade_allowed(self, base: str) -> bool:
        name = self.resolve_symbol(base)
        with self._lock:
            i = mt5.symbol_info(name)
        return bool(i and i.trade_mode == mt5.SYMBOL_TRADE_MODE_FULL)

    # ---- market data -----------------------------------------------------------------------------
    def _update_offset(self, server_ts: float):
        raw = server_ts - time.time()
        off = round(raw / 3600)
        if abs(raw - off * 3600) < 300:          # tick is fresh => offset is trustworthy
            self._offset_h = float(off)

    def _to_utc(self, server_epoch: float) -> datetime:
        return datetime.fromtimestamp(server_epoch - self._offset_h * 3600, tz=timezone.utc).replace(tzinfo=None)

    def tick(self, base: str) -> Optional[Tick]:
        name = self.resolve_symbol(base)
        with self._lock:
            t = mt5.symbol_info_tick(name)
        if t is None or not t.bid or not t.ask:
            return None
        self._update_offset(t.time_msc / 1000.0 if getattr(t, "time_msc", 0) else t.time)
        ts = (t.time_msc / 1000.0) if getattr(t, "time_msc", 0) else float(t.time)
        return Tick(float(t.bid), float(t.ask), self._to_utc(ts))

    def rates(self, base: str, tf: str, count: int) -> pd.DataFrame:
        name = self.resolve_symbol(base)
        with self._lock:
            arr = mt5.copy_rates_from_pos(name, getattr(mt5, TF[tf]), 0, count + 1)
        if arr is None or len(arr) < 2:
            raise BrokerError(f"no {tf} history for {name}: {mt5.last_error()}")
        df = pd.DataFrame(arr)
        df = df.iloc[:-1]                                   # position 0 is the FORMING candle: never use it
        df["time"] = pd.to_datetime(df["time"] - self._offset_h * 3600, unit="s")
        return df[["time", "open", "high", "low", "close", "tick_volume", "spread"]].reset_index(drop=True)

    def margin_required(self, base, direction, lots, price):
        name = self.resolve_symbol(base)
        with self._lock:
            return mt5.order_calc_margin(mt5.ORDER_TYPE_BUY if direction == "BUY" else mt5.ORDER_TYPE_SELL,
                                         name, lots, price)

    # ---- positions / history ---------------------------------------------------------------------
    def positions(self) -> list:
        self._need()
        with self._lock:
            ps = mt5.positions_get() or []
        return [dict(ticket=p.ticket, symbol=p.symbol, direction="BUY" if p.type == 0 else "SELL", volume=p.volume,
                     price_open=p.price_open, price_current=p.price_current, sl=p.sl, tp=p.tp, profit=p.profit,
                     swap=p.swap, magic=p.magic, comment=p.comment,
                     time=self._to_utc(p.time).strftime("%Y-%m-%dT%H:%M:%SZ")) for p in ps]

    def deals(self, days: int) -> list:
        self._need()
        now = datetime.now() + timedelta(days=2)
        with self._lock:
            ds = mt5.history_deals_get(now - timedelta(days=days + 2), now) or []
        return [dict(ticket=d.ticket, position_id=d.position_id, time=self._to_utc(d.time), type=d.type, entry=d.entry,
                     symbol=d.symbol, volume=d.volume, price=d.price, profit=d.profit, commission=d.commission,
                     swap=d.swap, magic=d.magic, comment=d.comment) for d in ds if d.type in (0, 1)]

    def pending_orders(self) -> list:
        self._need()
        with self._lock:
            os_ = mt5.orders_get() or []
        return [dict(ticket=o.ticket, symbol=o.symbol, type=o.type, volume=o.volume_current, price=o.price_open,
                     sl=o.sl, tp=o.tp, comment=o.comment, magic=o.magic) for o in os_]

    def cancel_order(self, ticket: int) -> dict:
        self._need()
        with self._lock:
            r = mt5.order_send({"action": mt5.TRADE_ACTION_REMOVE, "order": int(ticket)})
        if r is None:
            return dict(ok=False, ambiguous=True, retcode=None, comment=str(mt5.last_error()))
        return dict(ok=r.retcode == mt5.TRADE_RETCODE_DONE, retcode=r.retcode, comment=r.comment, ambiguous=False)

    # ---- execution -------------------------------------------------------------------------------
    def send_market(self, base, direction, lots, sl, tp, comment, magic, deviation=20) -> dict:
        name = self.resolve_symbol(base)
        with self._lock:
            info = mt5.symbol_info(name)
            tick = mt5.symbol_info_tick(name)
            if info is None or tick is None:
                return dict(ok=False, ambiguous=False, retcode=None, comment=f"no symbol info/tick: {mt5.last_error()}")
            fm = info.filling_mode
            filling = mt5.ORDER_FILLING_IOC if fm & 2 else mt5.ORDER_FILLING_FOK if fm & 1 else mt5.ORDER_FILLING_RETURN
            buy = direction == "BUY"
            req = {"action": mt5.TRADE_ACTION_DEAL, "symbol": name, "volume": float(lots),
                   "type": mt5.ORDER_TYPE_BUY if buy else mt5.ORDER_TYPE_SELL,
                   "price": tick.ask if buy else tick.bid, "sl": float(sl), "tp": float(tp) if tp else 0.0,
                   "deviation": deviation, "magic": magic, "comment": comment[:31],
                   "type_time": mt5.ORDER_TIME_GTC, "type_filling": filling}
            chk = mt5.order_check(req)
            if chk is None or chk.retcode not in (0, mt5.TRADE_RETCODE_DONE):
                code = None if chk is None else chk.retcode
                msg = str(mt5.last_error()) if chk is None else chk.comment
                return dict(ok=False, ambiguous=False, retcode=code, comment=f"order_check rejected: {msg}")
            r = mt5.order_send(req)
        if r is None:
            return dict(ok=False, ambiguous=True, retcode=None, comment=f"no response from terminal: {mt5.last_error()}")
        ok = r.retcode in (mt5.TRADE_RETCODE_DONE, mt5.TRADE_RETCODE_PLACED)
        return dict(ok=ok, ambiguous=False, retcode=r.retcode, comment=r.comment, order=r.order, deal=r.deal,
                    price=r.price, volume=r.volume)
