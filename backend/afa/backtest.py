"""Event-driven backtester over historical candles.

No look-ahead: at every M5 close the engine only sees candles whose CLOSE time <= that moment, and a trade
enters at the NEXT M5 open. Costs: per-candle spread, commission per lot, adverse slippage. When SL and TP are
both inside one candle the SL is assumed hit first (conservative). Candle data only - tick-level replay is not
implemented. Out-of-sample: trades are split chronologically at `oos_fraction` and reported separately.
This module reports what the rules did on the supplied data; it makes no claim of future profitability."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

import numpy as np
import pandas as pd

from .analytics import compute_stats
from .config import TF_MINUTES, TIMEFRAMES, StrategyConfig
from .engine import analyze
from .models import Snapshot, SymbolSpec, Tick
from .risk import calc_lot


@dataclass
class BacktestConfig:
    equity: float = 10000.0
    risk_pct: float = 0.5
    commission_per_lot: float = 7.0
    slippage_points: float = 2.0
    step: int = 1                 # evaluate every N M5 candles (speed vs. fidelity)
    warmup_m5: int = 600
    target: str = "tp1"           # exit full position at tp1 | tp2 | tp3 (falls back to tp1 if missing)
    oos_fraction: float = 0.3
    max_hold_bars: int = 288


def _slice(frames: dict, T: pd.Timestamp, cache: dict) -> dict:
    out = {}
    for tf in TIMEFRAMES:
        ct = cache[tf]
        k = int(np.searchsorted(ct, T.to_datetime64(), side="right"))
        out[tf] = frames[tf].iloc[:k]
    return out


def run_backtest(frames: dict, spec: SymbolSpec, cfg: StrategyConfig, bt: BacktestConfig) -> dict:
    cache = {tf: (frames[tf]["time"] + pd.Timedelta(minutes=TF_MINUTES[tf])).to_numpy() for tf in TIMEFRAMES}
    m5 = frames["M5"].reset_index(drop=True)
    o, h, l, c = (m5[k].to_numpy() for k in ("open", "high", "low", "close"))
    spr = (m5["spread"].to_numpy() if "spread" in m5 else np.full(len(m5), 10)) * spec.point
    trades, seen = [], set()
    equity = bt.equity
    i = bt.warmup_m5
    while i < len(m5) - 2:
        T = m5["time"].iat[i] + pd.Timedelta(minutes=5)         # moment candle i has closed
        fr = _slice(frames, T, cache)
        bid = c[i]
        ask = bid + spr[i]
        snap = Snapshot(symbol=spec.base, spec=spec, frames=fr, tick=Tick(bid, ask, T.to_pydatetime()),
                        now=T.to_pydatetime(), equity=equity, commission_per_lot=bt.commission_per_lot)
        a = analyze(snap, cfg, bt.risk_pct)
        if a.setup is None or a.setup.signal_id in seen:
            i += bt.step
            continue
        s = a.setup
        seen.add(s.signal_id)
        buy = s.direction == "BUY"
        j = i + 1
        slip = bt.slippage_points * spec.point
        entry = (o[j] + spr[j] + slip) if buy else (o[j] - slip)
        risk_dist = abs(entry - s.sl)
        lot = calc_lot(spec, equity, bt.risk_pct, entry, s.sl, bt.commission_per_lot)
        if not lot.ok or risk_dist <= 0 or abs(s.tp1 - entry) / risk_dist < cfg.min_rr_tp1 or \
                (buy and entry >= s.tp1) or (not buy and entry <= s.tp1):
            i += bt.step
            continue
        tp = {"tp1": s.tp1, "tp2": s.tp2 or s.tp1, "tp3": s.tp3 or s.tp2 or s.tp1}[bt.target]
        exit_px, reason, k = None, "timeout", j
        for k in range(j, min(j + bt.max_hold_bars, len(m5))):
            if buy:
                if l[k] <= s.sl:
                    exit_px, reason = s.sl - slip, "SL"
                elif h[k] >= tp:
                    exit_px, reason = tp, "TP"
            else:
                if h[k] + spr[k] >= s.sl:
                    exit_px, reason = s.sl + slip, "SL"
                elif l[k] + spr[k] <= tp:
                    exit_px, reason = tp + spr[k], "TP"
            if exit_px is not None:
                break
        if exit_px is None:
            exit_px = c[k] if buy else c[k] + spr[k]
        move = (exit_px - entry) if buy else (entry - exit_px)
        profit = move / spec.tick_size * spec.tick_value * lot.lot - bt.commission_per_lot * lot.lot
        risk_amt = lot.risk_amount_actual
        equity += profit
        trades.append({"signal_id": s.signal_id, "symbol": spec.base, "direction": s.direction,
                       "open_time": m5["time"].iat[j], "closed_at": (m5["time"].iat[k] + pd.Timedelta(minutes=5)).to_pydatetime(),
                       "entry": entry, "exit": exit_px, "sl": s.sl, "tp": tp, "lot": lot.lot, "profit": round(profit, 2),
                       "r": round(profit / risk_amt, 2) if risk_amt else None, "reason": reason})
        i = max(k + 1, i + bt.step)
    split = int(len(trades) * (1 - bt.oos_fraction))
    return {"account_mode": "backtest", "config": bt.__dict__, "trades": trades, "final_equity": round(equity, 2),
            "all": compute_stats(trades), "in_sample": compute_stats(trades[:split]),
            "out_of_sample": compute_stats(trades[split:]),
            "notice": "Historical simulation on candle data. Not evidence of future profitability."}
