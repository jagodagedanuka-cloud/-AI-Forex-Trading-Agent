"""Strategy + runtime configuration. No secrets live here; secrets come from the environment / .env."""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

TIMEFRAMES = ["D1", "H4", "H1", "M30", "M15", "M5"]
TF_MINUTES = {"D1": 1440, "H4": 240, "H1": 60, "M30": 30, "M15": 15, "M5": 5}
SYMBOLS = ["XAUUSD", "GBPUSD", "EURUSD", "AUDUSD"]
SYMBOL_CURRENCIES = {
    "XAUUSD": ["USD"],
    "GBPUSD": ["GBP", "USD"],
    "EURUSD": ["EUR", "USD"],
    "AUDUSD": ["AUD", "USD"],
}
# UTC hour windows (broker-independent). Editable through settings.
DEFAULT_SESSIONS = {"ASIA": (0, 8), "LONDON": (7, 16), "NEW_YORK": (12, 21)}


@dataclass
class StrategyConfig:
    swing_n: int = 2
    atr_period: int = 14
    mss_body_atr: float = 0.5
    eq_tol_atr: float = 0.15
    sweep_min_pen_atr: float = 0.05
    sweep_reclaim_bars: int = 3
    sweep_max_age_bars_m15: int = 16
    disp_body_min_atr: float = 0.35
    disp_total_min_atr: float = 1.2
    disp_body_ratio_min: float = 0.55
    fvg_min_atr: float = 0.1
    mss_window_bars: int = 3
    max_retrace_bars: int = 36
    require_discount_premium: bool = False
    reversal_lookback_h4: int = 6
    sl_buffer_atr: float = 0.25
    sl_buffer_spread_mult: float = 2.0
    max_sl_atr_m15: float = 3.5
    max_spread_frac_of_sl: float = 0.15
    min_rr_tp1: float = 1.0
    setup_ttl_minutes: int = 20
    tp_split: tuple = (0.5, 0.3, 0.2)


@dataclass
class RuntimeSettings:
    """User-editable settings (persisted to settings.json, editable from the app)."""
    symbols: list = field(default_factory=lambda: list(SYMBOLS))
    timeframes: list = field(default_factory=lambda: list(TIMEFRAMES))
    risk_pct: float = 0.5
    max_risk_pct: float = 1.0                      # hard cap, request above is refused
    commission_per_lot: float = 7.0                # round-turn USD per lot (IC Markets Raw ~7)
    allow_live: bool = False                       # live execution must be enabled explicitly
    allow_multiple_per_symbol: bool = False
    news_filter_enabled: bool = True
    news_block_minutes_before: int = 30
    news_block_minutes_after: int = 30
    news_impacts: list = field(default_factory=lambda: ["High"])
    block_if_news_unavailable: bool = False
    sessions_enabled: list = field(default_factory=lambda: ["LONDON", "NEW_YORK"])
    restrict_to_sessions: bool = False
    notifications: bool = True
    max_entry_drift_frac_of_sl: float = 0.25
    margin_use_cap: float = 0.8
    stale_tick_seconds: int = 30
    abnormal_spread_mult: float = 3.0
    scan_interval_seconds: int = 10
    strategy: dict = field(default_factory=lambda: asdict(StrategyConfig()))

    def strategy_config(self) -> StrategyConfig:
        names = {f.name for f in fields(StrategyConfig)}
        kw = {k: v for k, v in self.strategy.items() if k in names}
        if "tp_split" in kw:
            kw["tp_split"] = tuple(kw["tp_split"])
        return StrategyConfig(**kw)

    def validate(self) -> None:
        if not (0 < self.risk_pct <= self.max_risk_pct):
            raise ValueError(f"risk_pct must be in (0, {self.max_risk_pct}]")
        bad = [s for s in self.symbols if s not in SYMBOLS]
        if bad:
            raise ValueError(f"unsupported symbols: {bad}")
        badtf = [t for t in self.timeframes if t not in TIMEFRAMES]
        if badtf:
            raise ValueError(f"unsupported timeframes: {badtf}")
        if self.commission_per_lot < 0:
            raise ValueError("commission_per_lot must be >= 0")


class SettingsStore:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.settings = RuntimeSettings()
        if self.path.exists():
            self.settings = self._from_dict(json.loads(self.path.read_text()))

    @staticmethod
    def _from_dict(d: dict) -> RuntimeSettings:
        names = {f.name for f in fields(RuntimeSettings)}
        s = RuntimeSettings(**{k: v for k, v in d.items() if k in names})
        s.validate()
        return s

    def update(self, patch: dict) -> RuntimeSettings:
        merged = asdict(self.settings)
        for k, v in patch.items():
            if k not in merged:
                raise ValueError(f"unknown setting: {k}")
            if k == "strategy":
                merged["strategy"] = {**merged["strategy"], **v}
            else:
                merged[k] = v
        new = self._from_dict(merged)
        self.settings = new
        self.path.write_text(json.dumps(asdict(new), indent=2))
        return new


def env(name: str, default: str | None = None) -> str | None:
    return os.environ.get(name, default)
