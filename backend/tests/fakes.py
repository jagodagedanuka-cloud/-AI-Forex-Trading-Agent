"""TEST DOUBLES ONLY (never imported by production code): scripted broker + in-memory store."""
from __future__ import annotations

from datetime import datetime

from afa.broker import Broker, BrokerError
from afa.models import SymbolSpec, Tick
from .helpers import EURUSD


class FakeBroker(Broker):
    def __init__(self, now, bid=1.10000, ask=1.10003, equity=10000.0, mode="demo"):
        self.now, self.bid, self.ask, self.equity, self.mode = now, bid, ask, equity, mode
        self.is_connected, self.trade_ok, self.tradable, self.free_margin = True, True, True, 9000.0
        self.margin = 100.0
        self.sent, self.script, self.open_positions = [], [], []
        self.tick_age = 0.0

    def connected(self): return self.is_connected
    def account(self):
        if not self.is_connected:
            raise BrokerError("terminal disconnected")
        return dict(login=1, server="ICMarketsSC-Demo", name="t", currency="USD", balance=self.equity, equity=self.equity,
                    margin=0, free_margin=self.free_margin, leverage=500, mode=self.mode, trade_allowed=self.trade_ok)
    def resolve_symbol(self, base): return base
    def symbol_spec(self, base): return EURUSD
    def tick(self, base):
        from datetime import timedelta
        return Tick(self.bid, self.ask, self.now - timedelta(seconds=self.tick_age))
    def rates(self, base, tf, count): raise NotImplementedError
    def trade_allowed(self, base): return self.tradable
    def margin_required(self, base, direction, lots, price): return self.margin
    def positions(self): return self.open_positions
    def deals(self, days): return []
    def pending_orders(self): return []
    def cancel_order(self, ticket): return dict(ok=True)
    def send_market(self, base, direction, lots, sl, tp, comment, magic, deviation=20):
        self.sent.append(dict(base=base, direction=direction, lots=lots, sl=sl, tp=tp, comment=comment))
        if self.script:
            r = self.script.pop(0)
            return r(len(self.sent)) if callable(r) else r
        return dict(ok=True, ambiguous=False, retcode=10009, comment="Request executed", order=len(self.sent), deal=len(self.sent),
                    price=self.ask, volume=lots)


class MemoryStore:
    def __init__(self):
        self.sig, self.exec, self.journal = {}, {}, []
    def save_signal(self, s, mode):
        if s["signal_id"] in self.sig: return False
        from afa.models import to_jsonable
        self.sig[s["signal_id"]] = dict(id=s["signal_id"], symbol=s["symbol"], direction=s["direction"], status="PENDING",
                                        account_mode=mode, payload=to_jsonable(s)); return True
    def get_signal(self, i): return self.sig.get(i)
    def set_status(self, i, st): self.sig[i]["status"] = st
    def claim_execution(self, sid, key, mode):
        if sid in self.exec or any(e["key"] == key for e in self.exec.values()): return False
        self.exec[sid] = dict(key=key, status="SENDING", result={}); return True
    def get_execution(self, sid): return self.exec.get(sid)
    def finish_execution(self, sid, status, result): self.exec[sid].update(status=status, result=result)
    def journal_add(self, event, sid, sym, mode, data): self.journal.append((event, sid, sym, mode))
    def expire_pending(self, now): return 0
    def ok(self): return True
