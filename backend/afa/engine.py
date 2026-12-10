"""Multi-timeframe analysis + the final entry engine.

Workflow (stage numbers are reported to the app):
 1 D1/H4  major direction            5 M5  FVG validation + MSS/BOS confirmation
 2 H1/M30 structure & liquidity      6 M5  wait for retracement + confirmation candle
 3 M15    monitor liquidity sweeps   7 M5  setup built (SL/TP/risk)
 4 M5     wait for displacement      8 -   READY (BUY/SELL) - otherwise WAIT / NO_TRADE
Every mandatory condition must pass, otherwise the status is WAIT or NO_TRADE. Nothing is invented:
if no genuine target exists above/below entry, there is no setup.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Optional

import numpy as np
import pandas as pd

from .config import TF_MINUTES, TIMEFRAMES, StrategyConfig
from .displacement import find_displacement
from .fvg import premium_discount
from .liquidity import (HTF_SOURCES, LiquidityLevel, Sweep, detect_sweeps, equal_levels, period_levels,
                        swing_levels)
from .models import Snapshot, to_jsonable
from .risk import calc_lot
from .structure import analyze_structure, atr, atr_at

STAGE_NAMES = {
    1: ("D1/H4", "Major direction"), 2: ("H1/M30", "Structure & liquidity"),
    3: ("M15", "Monitoring for liquidity sweep"), 4: ("M5", "Waiting for displacement"),
    5: ("M5", "FVG validation / MSS confirmation"), 6: ("M5", "Waiting for retracement & confirmation"),
    7: ("M5", "Building trade setup"), 8: ("M5", "Setup ready"),
}


@dataclass
class TradeSetup:
    signal_id: str
    symbol: str
    direction: str
    created_at: pd.Timestamp
    expires_at: pd.Timestamp
    entry: float
    sl: float
    tp1: float
    tp2: Optional[float]
    tp3: Optional[float]
    rr1: float
    rr2: Optional[float]
    rr3: Optional[float]
    lot: float
    risk_pct: float
    risk_amount: float
    sl_pips: float
    spread: float
    commission_estimate: float
    htf_bias: str
    htf_reason: str
    sweep: dict
    displacement: dict
    fvg: dict
    structure: dict
    explanation: list


@dataclass
class Analysis:
    symbol: str
    time: pd.Timestamp
    status: str = "WAIT"                 # BUY | SELL | WAIT | NO_TRADE
    stage: int = 1
    stage_tf: str = "D1/H4"
    stage_name: str = ""
    htf_bias: str = "NEUTRAL"
    timeframes: dict = field(default_factory=dict)
    levels: list = field(default_factory=list)
    sweep: Optional[dict] = None
    displacement: Optional[dict] = None
    fvg: Optional[dict] = None
    structure_confirm: Optional[dict] = None
    reasons: list = field(default_factory=list)
    data_issues: list = field(default_factory=list)
    news: Optional[dict] = None
    setup: Optional[TradeSetup] = None

    def to_dict(self) -> dict:
        return to_jsonable(self)


def _set_stage(a: Analysis, stage: int):
    a.stage = stage
    a.stage_tf, a.stage_name = STAGE_NAMES[stage]


def _tf_summary(df: pd.DataFrame, st) -> dict:
    ev = st.events[-1] if st.events else None
    return {
        "bias": st.bias, "trend": st.trend,
        "labels": [f"{s.label or s.kind}" for s in st.swings[-6:]],
        "last_high": st.last_high.price if st.last_high else None,
        "last_low": st.last_low.price if st.last_low else None,
        "last_event": None if ev is None else {
            "kind": ev.kind, "direction": ev.direction, "level": ev.level, "mss": ev.mss,
            "time": df["time"].iat[ev.idx], "bars_ago": len(df) - 1 - ev.idx},
        "last_close": float(df["close"].iat[-1]),
        "candles": len(df),
    }


def htf_bias(structs: dict) -> str:
    d1, h4 = structs["D1"].bias, structs["H4"].bias
    if d1 == h4:
        return d1
    if d1 == "NEUTRAL":
        return h4
    if h4 == "NEUTRAL":
        return d1
    return "NEUTRAL"      # direct conflict: do not force a bias


def htf_alignment(direction: str, structs: dict, frames: dict, cfg: StrategyConfig):
    want_bias = "BULLISH" if direction == "BUY" else "BEARISH"
    want_dir = "bull" if direction == "BUY" else "bear"
    d1, h4 = structs["D1"].bias, structs["H4"].bias
    if (h4 == want_bias and d1 in (want_bias, "NEUTRAL")) or (d1 == want_bias and h4 == "NEUTRAL"):
        return True, f"HTF bias {want_bias} (D1 {d1}, H4 {h4})"
    n4 = len(frames["H4"])
    for e in structs["H4"].events:
        if e.kind == "CHOCH" and e.direction == want_dir and n4 - 1 - e.idx <= cfg.reversal_lookback_h4:
            return True, f"Confirmed H4 reversal ({e.kind} {e.direction}{' + MSS' if e.mss else ''}) vs D1 {d1}"
    return False, f"HTF not aligned for {direction} (D1 {d1}, H4 {h4}, no recent H4 CHoCH)"


def collect_levels(frames: dict, structs: dict, atrs: dict, cfg: StrategyConfig) -> list:
    levels = []
    for tf in ("M15", "M30", "H1", "H4"):
        scope = "internal" if tf in ("M15", "M30") else "external"
        levels += swing_levels(frames[tf], structs[tf], tf, scope)
    for tf in ("M15", "M30", "H1"):
        a = atr_at(atrs[tf], len(frames[tf]) - 1)
        if a:
            levels += equal_levels(frames[tf], structs[tf], tf, cfg.eq_tol_atr * a)
    levels += period_levels(frames["M15"], "M15")
    return levels


def _pick_targets(direction: str, entry: float, risk: float, levels: list, structs: dict, a15: float,
                  cfg: StrategyConfig):
    buy = direction == "BUY"
    sgn = 1 if buy else -1
    beyond = lambda p, ref: (p - ref) * sgn > 0
    # TP1: nearest relevant opposing swing (M15/M30/H1) that offers at least min RR
    swing_prices = []
    for tf in ("M15", "M30", "H1"):
        for s in structs[tf].swings:
            if (s.kind == "H") == buy and beyond(s.price, entry):
                swing_prices.append(s.price)
    swing_prices = sorted(set(swing_prices), key=lambda p: abs(p - entry))
    tp1 = next((p for p in swing_prices if abs(p - entry) / risk >= cfg.min_rr_tp1), None)
    if tp1 is None:
        return None, None, None
    side = "BSL" if buy else "SSL"
    margin = 0.25 * a15
    liq = sorted({lv.price for lv in levels if lv.side == side and beyond(lv.price, tp1 + sgn * margin)},
                 key=lambda p: abs(p - entry))
    tp2 = liq[0] if liq else None
    ref = tp2 if tp2 is not None else tp1
    htf = sorted({lv.price for lv in levels
                  if lv.side == side and (lv.tf in ("H4",) or lv.source in HTF_SOURCES)
                  and beyond(lv.price, ref + sgn * margin)}, key=lambda p: abs(p - entry))
    d1 = [s.price for s in structs["D1"].swings if (s.kind == "H") == buy and beyond(s.price, ref + sgn * margin)]
    htf = sorted(set(htf) | set(d1), key=lambda p: abs(p - entry))
    tp3 = htf[0] if htf else None
    return tp1, tp2, tp3


def _evaluate(direction: str, sw: Sweep, snap: Snapshot, frames: dict, structs: dict, atrs: dict,
              levels: list, cfg: StrategyConfig, htf_reason: str):
    """Walk stages 4..8 for one sweep candidate. Returns (stage, status, reasons, extras, setup)."""
    bull = direction == "BUY"
    want = "bull" if bull else "bear"
    m5, m15 = frames["M5"], frames["M15"]
    reasons, extras = [], {}
    t5 = m5["time"].to_numpy()
    sweep_close = m15["time"].iat[sw.reclaim_idx] + pd.Timedelta(minutes=TF_MINUTES["M15"])
    end5 = int(np.searchsorted(t5, sweep_close.to_datetime64()))
    pen5 = int(np.searchsorted(t5, m15["time"].iat[sw.pen_idx].to_datetime64()))
    L = len(m5) - 1
    seg = m5["low"].iloc[pen5:end5] if bull else m5["high"].iloc[pen5:end5]
    if seg.empty:
        return 4, "WAIT", ["Sweep confirmed on M15; waiting for M5 data after the sweep"], extras, None
    # displacement may only start at/after the M5 candle that printed the sweep extreme
    start5 = pen5 + int(np.argmin(seg.to_numpy()) if bull else np.argmax(seg.to_numpy()))
    extreme = min(sw.extreme, float(m5["low"].iloc[pen5:].min())) if bull else \
        max(sw.extreme, float(m5["high"].iloc[pen5:].max()))
    extras["sweep_extreme"] = extreme

    disp = find_displacement(m5, atrs["M5"], want, start5, cfg)
    if disp is None:
        return 4, "WAIT", ["No qualifying 3-candle displacement on M5 after the sweep yet"], extras, None
    extras["displacement"] = {"direction": want, "start": m5["time"].iat[disp.start_idx],
                              "end": m5["time"].iat[disp.end_idx], "strength_atr": round(disp.strength_atr, 2)}
    from .fvg import assess_fvg
    fvg = assess_fvg(disp.fvg, m5)
    extras["fvg"] = {"direction": fvg.direction, "low": fvg.low, "high": fvg.high, "size": fvg.size,
                     "fill_pct": round(fvg.fill_pct, 2), "mitigated": fvg.mitigated, "age_bars": fvg.age_bars,
                     "time": m5["time"].iat[fvg.start_idx]}
    if fvg.mitigated:
        return 5, "NO_TRADE", ["FVG fully mitigated - setup invalidated"], extras, None
    if L - disp.end_idx > cfg.max_retrace_bars:
        return 5, "NO_TRADE", ["Displacement is too old without a valid retracement entry - setup expired"], extras, None
    # swing range for premium/discount
    rng_lo = extreme if bull else float(m5["low"].iloc[disp.start_idx:].min())
    rng_hi = float(m5["high"].iloc[disp.start_idx:].max()) if bull else extreme
    pd_zone = premium_discount(fvg.mid, rng_lo, rng_hi)
    extras["fvg"]["zone"] = pd_zone
    if cfg.require_discount_premium and ((bull and pd_zone != "discount") or (not bull and pd_zone != "premium")):
        return 5, "NO_TRADE", [f"FVG sits in {pd_zone}; configuration requires {'discount' if bull else 'premium'}"], extras, None

    ev = [e for e in structs["M5"].events
          if e.direction == want and disp.start_idx <= e.idx <= disp.end_idx + cfg.mss_window_bars]
    if not ev:
        return 5, "WAIT", ["Displacement has no accompanying M5 BOS/MSS close yet"], extras, None
    e = ev[0]
    extras["structure_confirm"] = {"kind": "MSS" if e.mss else e.kind, "direction": want, "level": e.level,
                                   "time": m5["time"].iat[e.idx]}

    if L <= disp.end_idx:
        return 6, "WAIT", ["FVG valid - waiting for price to retrace into it"], extras, None
    lo5, hi5, op5, cl5 = (m5[k].to_numpy() for k in ("low", "high", "open", "close"))
    window = range(max(disp.end_idx + 1, L - 2), L + 1)
    if bull:
        touched = any(lo5[k] <= fvg.high for k in window)
        confirmed = cl5[L] > op5[L] and cl5[L] > fvg.low
    else:
        touched = any(hi5[k] >= fvg.low for k in window)
        confirmed = cl5[L] < op5[L] and cl5[L] < fvg.high
    if not touched:
        return 6, "WAIT", ["FVG valid - price has not retraced into the entry area"], extras, None
    if not confirmed:
        return 6, "WAIT", ["Price is in the entry area - waiting for a confirming M5 close"], extras, None

    # ---- stage 7: build the setup ----
    tick = snap.tick
    spread = tick.ask - tick.bid
    entry = tick.ask if bull else tick.bid
    a5 = atr_at(atrs["M5"], L)
    a15 = atr_at(atrs["M15"], len(m15) - 1)
    if not a5 or not a15:
        return 7, "NO_TRADE", ["ATR unavailable"], extras, None
    buf = max(cfg.sl_buffer_atr * a5, cfg.sl_buffer_spread_mult * spread)
    sl = extreme - buf if bull else extreme + buf
    risk = (entry - sl) if bull else (sl - entry)
    if risk <= 0:
        return 7, "NO_TRADE", ["Price already beyond structural stop level"], extras, None
    if risk > cfg.max_sl_atr_m15 * a15:
        return 7, "NO_TRADE", [f"Structural SL distance {risk / snap.spec.pip:.1f} pips exceeds {cfg.max_sl_atr_m15} x M15 ATR"], extras, None
    if spread > cfg.max_spread_frac_of_sl * risk:
        return 7, "NO_TRADE", [f"Spread {spread / snap.spec.pip:.1f} pips is too large relative to SL"], extras, None
    tp1, tp2, tp3 = _pick_targets(direction, entry, risk, levels, structs, a15, cfg)
    if tp1 is None:
        return 7, "NO_TRADE", [f"No relevant opposing swing offering >= {cfg.min_rr_tp1}R - no target, no trade"], extras, None
    return 7, "READY", [], dict(extras, entry=entry, sl=sl, risk=risk, tp=(tp1, tp2, tp3), spread=spread,
                                htf_reason=htf_reason, disp=disp, fvg_obj=fvg, struct_event=e), None


def analyze(snap: Snapshot, cfg: StrategyConfig, risk_pct: float = 0.5, news: Optional[dict] = None) -> Analysis:
    frames = snap.frames
    now = pd.Timestamp(snap.now.replace(tzinfo=None))
    res = Analysis(symbol=snap.symbol, time=now, data_issues=list(snap.issues), news=news)
    for tf in TIMEFRAMES:
        if tf not in frames or len(frames[tf]) < 30:
            res.status = "NO_TRADE"
            res.reasons.append(f"Insufficient {tf} history ({len(frames.get(tf, []))} candles)")
            _set_stage(res, 1)
            return res
    structs = {tf: analyze_structure(frames[tf], cfg.swing_n, cfg.atr_period, cfg.mss_body_atr) for tf in TIMEFRAMES}
    atrs = {tf: atr(frames[tf], cfg.atr_period).to_numpy() for tf in TIMEFRAMES}
    res.timeframes = {tf: _tf_summary(frames[tf], structs[tf]) for tf in TIMEFRAMES}
    res.htf_bias = htf_bias(structs)
    levels = collect_levels(frames, structs, atrs, cfg)
    last_t = frames["M15"]["time"].iat[-1]
    last_close = float(frames["M5"]["close"].iat[-1])
    res.levels = sorted(
        [{"price": lv.price, "side": lv.side, "source": lv.source, "scope": lv.scope}
         for lv in levels if lv.since <= last_t and
         abs(lv.price - last_close) <= 6 * (atr_at(atrs["M15"], len(frames["M15"]) - 1) or 0)],
        key=lambda d: abs(d["price"] - last_close))[:40]
    _set_stage(res, 1)

    blocked = []
    blocked += snap.issues
    if news and news.get("blocked"):
        blocked.append("NEWS: " + news.get("reason", "high-impact news window"))
    if snap.tick is None:
        blocked.append("NO_TICK: cannot price a setup")

    sweeps, breakouts, pending = detect_sweeps(frames["M15"], levels, atrs["M15"], cfg)
    n15 = len(frames["M15"])
    recent = [s for s in sweeps if n15 - 1 - s.reclaim_idx <= cfg.sweep_max_age_bars_m15]
    recent.sort(key=lambda s: s.reclaim_idx, reverse=True)
    if recent:
        s0 = recent[0]
        res.sweep = {"side": s0.side, "direction": s0.direction, "level": s0.level.price, "source": s0.level.source,
                     "scope": s0.level.scope, "time": frames["M15"]["time"].iat[s0.pen_idx],
                     "extreme": s0.extreme, "status": "CONFIRMED"}
    elif pending:
        lv, k = pending[0]
        res.sweep = {"side": lv.side, "level": lv.price, "source": lv.source,
                     "time": frames["M15"]["time"].iat[k], "status": "PENETRATING (reclaim pending)"}
    rb = [b for b in breakouts if n15 - 1 - b.idx <= cfg.sweep_max_age_bars_m15]
    if rb and res.sweep is None:
        res.sweep = {"side": rb[0].side, "level": rb[0].level.price, "source": rb[0].level.source,
                     "status": "BREAKOUT (no reclaim) - not a sweep"}

    if res.htf_bias == "NEUTRAL" and not any(
            htf_alignment(d, structs, frames, cfg)[0] for d in ("BUY", "SELL")):
        res.status = "NO_TRADE"
        res.reasons.append("No higher-timeframe directional bias or confirmed reversal")
        res.reasons += blocked
        return res
    _set_stage(res, 2)
    _set_stage(res, 3)

    candidates = []
    for sw in recent:
        direction = sw.direction
        ok, why = htf_alignment(direction, structs, frames, cfg)
        if not ok:
            candidates.append((3, "WAIT", [f"Sweep {sw.side} ignored: {why}"], {}, None, sw, direction, why))
            continue
        stage, status, reasons, extras, _ = _evaluate(direction, sw, snap, frames, structs, atrs, levels, cfg, why)
        candidates.append((stage, status, reasons, extras, None, sw, direction, why))
    if not candidates:
        res.reasons.append("No confirmed liquidity sweep on M15 yet")
        res.reasons += blocked
        res.status = "NO_TRADE" if blocked else "WAIT"
        return res

    best = max(candidates, key=lambda c: (c[1] == "READY", c[0], c[5].reclaim_idx))
    stage, status, reasons, extras, _, sw, direction, why = best
    _set_stage(res, stage)
    res.displacement = extras.get("displacement")
    res.fvg = extras.get("fvg")
    res.structure_confirm = extras.get("structure_confirm")
    res.sweep = {"side": sw.side, "direction": sw.direction, "level": sw.level.price, "source": sw.level.source,
                 "scope": sw.level.scope, "time": frames["M15"]["time"].iat[sw.pen_idx],
                 "extreme": extras.get("sweep_extreme", sw.extreme), "status": "CONFIRMED"}
    res.reasons = list(reasons)

    if status != "READY":
        res.status = status
        res.reasons += blocked
        if blocked:
            res.status = "NO_TRADE"
        return res

    # READY: apply the hard gates, then size the trade
    if blocked:
        res.status = "NO_TRADE"
        res.reasons = ["Setup conditions met but trading is blocked:"] + blocked
        _set_stage(res, 7)
        return res
    entry, sl, risk = extras["entry"], extras["sl"], extras["risk"]
    equity = snap.equity
    if not equity:
        res.status = "NO_TRADE"
        res.reasons = ["Account equity unavailable - cannot size position"]
        return res
    lot = calc_lot(snap.spec, equity, risk_pct, entry, sl, snap.commission_per_lot)
    if not lot.ok:
        res.status = "NO_TRADE"
        res.reasons = [lot.reason]
        return res
    tp1, tp2, tp3 = extras["tp"]
    rr = lambda p: None if p is None else round(abs(p - entry) / risk, 2)
    disp, fvg = extras["disp"], extras["fvg_obj"]
    m5 = frames["M5"]
    sid = hashlib.sha1(f"{snap.symbol}|{direction}|{extras['sweep_extreme']:.6f}|{m5['time'].iat[fvg.start_idx]}".encode()).hexdigest()[:16]
    d = "bullish" if direction == "BUY" else "bearish"
    explanation = [
        f"HTF: {why}.",
        f"Liquidity: {'sell' if sw.side == 'SSL' else 'buy'}-side liquidity at {sw.level.price:.{snap.spec.digits}f} "
        f"({sw.level.source}, {sw.level.scope}) swept, price closed back through it (reclaim).",
        f"Displacement: 3-candle {d} displacement on M5, strength {disp.strength_atr:.2f} x ATR.",
        f"FVG: {d} gap {fvg.low:.{snap.spec.digits}f}-{fvg.high:.{snap.spec.digits}f}, fill {fvg.fill_pct:.0%}, "
        f"zone {extras['fvg']['zone']}.",
        f"Structure: {extras['structure_confirm']['kind']} {d} confirmed by close above/below "
        f"{extras['structure_confirm']['level']:.{snap.spec.digits}f}.",
        f"Entry: price retraced into the FVG and an M5 {d} candle closed.",
        f"SL: beyond sweep {'low' if direction == 'BUY' else 'high'} {extras['sweep_extreme']:.{snap.spec.digits}f} "
        f"plus buffer (structure-based, {lot.sl_pips:.1f} pips).",
        f"TP1 = nearest opposing swing; TP2 = next {'buy' if direction == 'BUY' else 'sell'}-side liquidity"
        f"{'' if tp2 is not None else ' (none found)'}; TP3 = HTF liquidity{'' if tp3 is not None else ' (none found)'}.",
    ]
    res.setup = TradeSetup(
        signal_id=sid, symbol=snap.symbol, direction=direction, created_at=now,
        expires_at=now + timedelta(minutes=cfg.setup_ttl_minutes), entry=entry, sl=sl, tp1=tp1, tp2=tp2, tp3=tp3,
        rr1=rr(tp1), rr2=rr(tp2), rr3=rr(tp3), lot=lot.lot, risk_pct=risk_pct, risk_amount=round(lot.risk_amount_actual, 2),
        sl_pips=round(lot.sl_pips, 1), spread=extras["spread"], commission_estimate=round(lot.lot * snap.commission_per_lot, 2),
        htf_bias=res.htf_bias, htf_reason=why, sweep=res.sweep, displacement=res.displacement, fvg=res.fvg,
        structure=res.structure_confirm, explanation=explanation)
    res.status = direction
    _set_stage(res, 8)
    res.reasons = []
    return res
