"""Position sizing from MT5 symbol specification. Never exceeds the configured risk."""
from __future__ import annotations

import math
from dataclasses import dataclass

from .models import SymbolSpec


@dataclass
class LotResult:
    ok: bool
    lot: float = 0.0
    risk_amount_target: float = 0.0
    risk_amount_actual: float = 0.0
    sl_distance: float = 0.0
    sl_pips: float = 0.0
    loss_per_lot: float = 0.0
    commission: float = 0.0
    reason: str = ""


def round_down_step(volume: float, step: float) -> float:
    if step <= 0:
        return volume
    decimals = max(0, -int(math.floor(math.log10(step)))) + 2
    return round(math.floor(volume / step + 1e-9) * step, decimals)


def loss_per_lot(spec: SymbolSpec, distance: float) -> float:
    return distance / spec.tick_size * spec.tick_value


def calc_lot(spec: SymbolSpec, equity: float, risk_pct: float, entry: float, sl: float,
             commission_per_lot: float = 0.0) -> LotResult:
    dist = abs(entry - sl)
    if equity <= 0 or dist <= 0 or spec.tick_size <= 0 or spec.tick_value <= 0:
        return LotResult(False, reason="invalid equity/price/symbol specification")
    target = equity * risk_pct / 100.0
    lpl = loss_per_lot(spec, dist)
    per_lot_total = lpl + commission_per_lot
    raw = target / per_lot_total
    lot = round_down_step(min(raw, spec.volume_max), spec.volume_step)
    r = LotResult(False, 0.0, target, 0.0, dist, dist / spec.pip, lpl, commission_per_lot)
    if lot < spec.volume_min - 1e-12:
        min_risk = spec.volume_min * per_lot_total
        r.reason = (f"minimum lot {spec.volume_min} would risk {min_risk:.2f} which exceeds the allowed "
                    f"{target:.2f}; stop loss too wide for configured risk")
        return r
    r.ok = True
    r.lot = lot
    r.risk_amount_actual = lot * per_lot_total
    return r


def split_volume(spec: SymbolSpec, total: float, weights: list) -> list:
    """Split a total volume across TP legs. Returns [(leg_index_from_1, volume)], never exceeding `total`.
    Legs below the broker minimum are merged into leg 1; if even leg 1 would be below minimum -> single leg."""
    w = [x for x in weights if x > 0]
    s = sum(w)
    vols = [round_down_step(total * x / s, spec.volume_step) for x in w]
    vols[0] = round_down_step(vols[0] + (round_down_step(total, spec.volume_step) - sum(vols)), spec.volume_step)
    merged = vols[0]
    out = []
    for i in range(1, len(vols)):
        if vols[i] >= spec.volume_min - 1e-12:
            out.append((i + 1, vols[i]))
        else:
            merged += vols[i]
    merged = round_down_step(merged, spec.volume_step)
    return [(1, merged)] + out
