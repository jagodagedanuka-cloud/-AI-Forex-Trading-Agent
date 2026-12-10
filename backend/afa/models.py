from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Optional

import numpy as np
import pandas as pd


@dataclass
class SymbolSpec:
    name: str                 # broker symbol incl. suffix, e.g. EURUSD.a
    base: str                 # EURUSD
    digits: int
    point: float
    tick_size: float
    tick_value: float         # account-currency value of one tick for 1 lot
    contract_size: float
    volume_min: float
    volume_max: float
    volume_step: float
    stops_level: int = 0      # points
    currency_profit: str = "USD"

    @property
    def pip(self) -> float:
        return self.point * 10


@dataclass
class Tick:
    bid: float
    ask: float
    time: datetime            # UTC


@dataclass
class Snapshot:
    symbol: str
    spec: SymbolSpec
    frames: dict              # tf -> DataFrame of CLOSED candles only (time is naive UTC open time)
    tick: Optional[Tick]
    now: datetime             # UTC
    issues: list = field(default_factory=list)   # data-health problems => no signals
    equity: Optional[float] = None
    account_mode: str = "demo"
    commission_per_lot: float = 0.0
    spread_points_median: Optional[float] = None


def to_jsonable(o: Any) -> Any:
    if dataclasses.is_dataclass(o) and not isinstance(o, type):
        return {f.name: to_jsonable(getattr(o, f.name)) for f in dataclasses.fields(o)}
    if isinstance(o, dict):
        return {str(k): to_jsonable(v) for k, v in o.items()}
    if isinstance(o, (list, tuple, set)):
        return [to_jsonable(v) for v in o]
    if isinstance(o, (np.floating,)):
        return None if np.isnan(o) else float(o)
    if isinstance(o, float):
        return None if o != o else o
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, np.bool_):
        return bool(o)
    if isinstance(o, (pd.Timestamp, datetime)):
        return pd.Timestamp(o).strftime("%Y-%m-%dT%H:%M:%SZ")
    return o
