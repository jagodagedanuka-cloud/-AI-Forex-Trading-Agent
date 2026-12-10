"""Manual-approval execution. Nothing is ever sent without an explicit approve() call, and a signal can be
sent at most once (atomic claim + idempotency key). Every MT5 result is surfaced verbatim."""
from __future__ import annotations

from datetime import datetime
from typing import Callable

import pandas as pd

from .broker import Broker, BrokerError
from .config import SettingsStore
from .risk import calc_lot, split_volume

MAGIC = 26120401


class ExecError(Exception):
    def __init__(self, code: str, message: str, http: int = 409):
        super().__init__(message)
        self.code, self.message, self.http = code, message, http


class ExecutionService:
    def __init__(self, broker: Broker, store, settings: SettingsStore, now_fn: Callable[[], datetime] = datetime.utcnow):
        self.broker, self.store, self.settings, self.now = broker, store, settings, now_fn

    # ------------------------------------------------------------------------------------------------
    def reject(self, signal_id: str, reason: str = "") -> dict:
        sig = self.store.get_signal(signal_id)
        if not sig:
            raise ExecError("UNKNOWN_SIGNAL", "Unknown signal", 404)
        if sig["status"] != "PENDING":
            raise ExecError("NOT_PENDING", f"Signal is {sig['status']}, cannot reject")
        self.store.set_status(signal_id, "REJECTED")
        self.store.journal_add("REJECTED", signal_id, sig["symbol"], sig.get("account_mode", ""), {"reason": reason})
        return {"status": "REJECTED", "signal_id": signal_id}

    def approve(self, signal_id: str, idempotency_key: str) -> dict:
        if not idempotency_key or len(idempotency_key) < 8:
            raise ExecError("IDEMPOTENCY_KEY_REQUIRED", "Idempotency-Key header (>= 8 chars) is required", 400)
        s = self.settings.settings
        cfg = s.strategy_config()
        # 1. validate signal id
        sig = self.store.get_signal(signal_id)
        if not sig:
            raise ExecError("UNKNOWN_SIGNAL", "Unknown signal id", 404)
        prior = self.store.get_execution(signal_id)
        if prior:                                   # idempotent replay: NEVER re-send
            return {**prior["result"], "status": prior["status"], "idempotent_replay": True}
        if sig["status"] != "PENDING":
            raise ExecError("NOT_PENDING", f"Signal is {sig['status']}")
        setup = sig["payload"]
        now = self.now()
        # 2. expiry
        exp = pd.Timestamp(setup["expires_at"]).to_pydatetime().replace(tzinfo=None)
        if now > exp:
            self.store.set_status(signal_id, "EXPIRED")
            raise ExecError("EXPIRED", "Signal expired - wait for a fresh setup")
        # connection / account / demo-live separation
        try:
            acct = self.broker.account()
        except BrokerError as e:
            raise ExecError("MT5_DISCONNECTED", str(e), 503)
        if not acct["trade_allowed"]:
            raise ExecError("TRADING_DISABLED", "Algo/auto trading is disabled in the MT5 terminal or account", 403)
        if acct["mode"] == "live" and not s.allow_live:
            raise ExecError("LIVE_DISABLED", "Live account detected but live execution is disabled in settings", 403)
        base, direction = setup["symbol"], setup["direction"]
        buy = direction == "BUY"
        spec = self.broker.symbol_spec(base)
        # 3. current market price (+ 8. market conditions)
        tick = self.broker.tick(base)
        if tick is None:
            raise ExecError("NO_TICK", "No live price available")
        if (now - tick.time).total_seconds() > s.stale_tick_seconds:
            raise ExecError("STALE_PRICE", "Market data is stale (market closed or feed interrupted)")
        if not self.broker.trade_allowed(base):
            raise ExecError("MARKET_CLOSED", f"{spec.name} is not tradable right now")
        price = tick.ask if buy else tick.bid
        sl, tp = setup["sl"], [setup["tp1"], setup.get("tp2"), setup.get("tp3")]
        orig_risk = abs(setup["entry"] - sl)
        # 5. revalidate SL / TP
        if abs(price - setup["entry"]) > s.max_entry_drift_frac_of_sl * orig_risk:
            raise ExecError("PRICE_MOVED", f"Price moved {abs(price - setup['entry']) / spec.pip:.1f} pips from the setup entry")
        if (buy and not (sl < tick.bid and tp[0] > tick.ask)) or (not buy and not (sl > tick.ask and tp[0] < tick.bid)):
            raise ExecError("LEVELS_INVALID", "Price is beyond the stop loss or first target - setup is invalid")
        if abs(price - sl) < spec.stops_level * spec.point:
            raise ExecError("STOPS_LEVEL", "Stop loss is closer than the broker's minimum stop distance")
        risk = abs(price - sl)
        if abs(tp[0] - price) / risk < cfg.min_rr_tp1:
            raise ExecError("RR_TOO_LOW", "Risk-to-reward at the current price is below the minimum")
        # 6. spread
        spread = tick.ask - tick.bid
        if spread > cfg.max_spread_frac_of_sl * risk:
            raise ExecError("SPREAD", f"Spread {spread / spec.pip:.1f} pips is too wide for this stop")
        # 4. recalculate lot size on current equity & price
        lot = calc_lot(spec, acct["equity"], min(setup["risk_pct"], s.risk_pct), price, sl, s.commission_per_lot)
        if not lot.ok:
            raise ExecError("RISK", lot.reason)
        # duplicate-position guard
        if not s.allow_multiple_per_symbol:
            if any(p["symbol"] == spec.name and p["magic"] == MAGIC for p in self.broker.positions()):
                raise ExecError("DUPLICATE_POSITION", f"An agent position on {spec.name} is already open")
        # 7. margin
        margin = self.broker.margin_required(base, direction, lot.lot, price)
        if margin is None:
            raise ExecError("MARGIN_UNKNOWN", "MT5 could not calculate required margin")
        if margin > acct["free_margin"] * s.margin_use_cap:
            raise ExecError("MARGIN", f"Required margin {margin:.2f} exceeds {s.margin_use_cap:.0%} of free margin {acct['free_margin']:.2f}")
        # atomic claim: after this point a second request can NEVER send
        if not self.store.claim_execution(signal_id, idempotency_key, acct["mode"]):
            prior = self.store.get_execution(signal_id)
            return {**(prior["result"] if prior else {}), "status": prior["status"] if prior else "SENDING",
                    "idempotent_replay": True}
        # 9. submit - one order per available TP so TP1/TP2/TP3 are real broker-side targets
        avail = [(i, t) for i, t in enumerate(tp) if t]
        legs = split_volume(spec, lot.lot, [cfg.tp_split[i] for i, _ in avail])
        results, ambiguous = [], False
        for (leg_no, vol) in legs:
            tp_price = avail[leg_no - 1][1]
            r = self.broker.send_market(base, direction, vol, sl, tp_price, f"AFA:{signal_id}:{leg_no}", MAGIC)
            r.update(leg=leg_no, requested_volume=vol, tp=tp_price)
            results.append(r)
            if r.get("ambiguous"):
                ambiguous = True
                break                               # never keep sending after an unknown outcome
        ok = [r for r in results if r["ok"]]
        # 10. verify actual result
        if ambiguous:
            status = "UNKNOWN"
        elif len(ok) == len(legs):
            status = "EXECUTED"
        elif ok:
            status = "PARTIAL"
        else:
            status = "FAILED"
        errors = [f"leg {r['leg']}: retcode={r['retcode']} {r['comment']}" for r in results if not r["ok"]]
        out = {"signal_id": signal_id, "status": status, "lot_total": lot.lot, "risk_amount": round(lot.risk_amount_actual, 2),
               "account_mode": acct["mode"], "orders": results, "mt5_errors": errors,
               "message": "Order(s) accepted by MT5" if status == "EXECUTED" else
                          ("Outcome unknown - check MT5 positions before doing anything else" if status == "UNKNOWN"
                           else "; ".join(errors))}
        # 11. persist
        self.store.finish_execution(signal_id, status, out)
        self.store.set_status(signal_id, {"EXECUTED": "EXECUTED", "PARTIAL": "EXECUTED"}.get(status, status))
        self.store.journal_add("APPROVED_" + status, signal_id, base, acct["mode"], out)
        return out
