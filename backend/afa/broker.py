"""Broker abstraction. The only production implementation is MT5Broker (real MetaTrader 5 terminal).
There is deliberately NO simulated/fake broker in production code: a missing terminal is reported as
disconnected, never faked."""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Optional

import pandas as pd

from .models import SymbolSpec, Tick


class BrokerError(Exception):
    pass


class Broker(ABC):
    @abstractmethod
    def connected(self) -> bool: ...
    @abstractmethod
    def account(self) -> dict:
        """login, server, name, currency, balance, equity, margin, free_margin, leverage, mode(demo|live|contest), trade_allowed"""
    @abstractmethod
    def resolve_symbol(self, base: str) -> str: ...
    @abstractmethod
    def symbol_spec(self, base: str) -> SymbolSpec: ...
    @abstractmethod
    def tick(self, base: str) -> Optional[Tick]: ...
    @abstractmethod
    def rates(self, base: str, tf: str, count: int) -> pd.DataFrame:
        """CLOSED candles only, naive-UTC `time` column (candle open time)."""
    @abstractmethod
    def trade_allowed(self, base: str) -> bool: ...
    @abstractmethod
    def margin_required(self, base: str, direction: str, lots: float, price: float) -> Optional[float]: ...
    @abstractmethod
    def positions(self) -> list: ...
    @abstractmethod
    def deals(self, days: int) -> list: ...
    @abstractmethod
    def pending_orders(self) -> list: ...
    @abstractmethod
    def cancel_order(self, ticket: int) -> dict: ...
    @abstractmethod
    def send_market(self, base: str, direction: str, lots: float, sl: float, tp: Optional[float],
                    comment: str, magic: int, deviation: int = 20) -> dict:
        """-> {ok, retcode, comment, order, deal, price, volume, ambiguous}. ambiguous=True means MT5 gave no answer:
        the order may or may not exist and MUST NOT be re-sent automatically."""
