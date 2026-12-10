"""Performance statistics + conversion of MT5 deals into closed trades (with R multiples)."""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from typing import Optional


def session_of(ts: datetime) -> str:
    h = ts.hour
    if 12 <= h < 16:
        return "OVERLAP"
    if 7 <= h < 12:
        return "LONDON"
    if 16 <= h < 21:
        return "NEW_YORK"
    if 0 <= h < 7:
        return "ASIA"
    return "OFF_HOURS"


def compute_stats(trades: list) -> dict:
    """trades: dicts with profit, r (or None), closed_at (datetime), symbol."""
    trades = sorted(trades, key=lambda t: t["closed_at"])
    n = len(trades)
    if n == 0:
        return {"count": 0, "win_rate": None, "profit_factor": None, "max_drawdown": 0.0, "avg_r": None, "net_profit": 0.0,
                "by_symbol": {}, "by_session": {}, "daily": {}, "weekly": {}}
    wins = [t for t in trades if t["profit"] > 0]
    gp = sum(t["profit"] for t in wins)
    gl = -sum(t["profit"] for t in trades if t["profit"] < 0)
    eq = peak = dd = 0.0
    for t in trades:
        eq += t["profit"]
        peak = max(peak, eq)
        dd = max(dd, peak - eq)
    rs = [t["r"] for t in trades if t.get("r") is not None]

    def group(keyf):
        g = defaultdict(lambda: {"count": 0, "net": 0.0, "wins": 0})
        for t in trades:
            x = g[keyf(t)]
            x["count"] += 1
            x["net"] += t["profit"]
            x["wins"] += t["profit"] > 0
        return {k: {"count": v["count"], "net": round(v["net"], 2), "win_rate": round(v["wins"] / v["count"], 3)}
                for k, v in g.items()}

    return {"count": n, "win_rate": round(len(wins) / n, 3),
            "profit_factor": None if gl == 0 else round(gp / gl, 2),
            "max_drawdown": round(dd, 2), "avg_r": round(sum(rs) / len(rs), 2) if rs else None,
            "net_profit": round(sum(t["profit"] for t in trades), 2),
            "by_symbol": group(lambda t: t["symbol"]), "by_session": group(lambda t: session_of(t["closed_at"])),
            "daily": group(lambda t: t["closed_at"].strftime("%Y-%m-%d")),
            "weekly": group(lambda t: t["closed_at"].strftime("%G-W%V"))}


def build_closed_trades(deals: list, magic: int, risk_by_signal: Optional[dict] = None) -> list:
    """Group MT5 deals by position. profit = profit + commission + swap (all OUT/IN deals).
    Our orders carry comment 'AFA:<signal_id>:<leg>' => risk_by_signal[signal_id] gives the per-leg risk for R."""
    risk_by_signal = risk_by_signal or {}
    pos = defaultdict(list)
    for d in deals:
        if d["magic"] == magic:
            pos[d["position_id"]].append(d)
    out = []
    for pid, ds in pos.items():
        ins = [d for d in ds if d["entry"] == 0]
        outs = [d for d in ds if d["entry"] in (1, 3)]
        if not ins or not outs:
            continue                                   # still open
        if sum(d["volume"] for d in outs) + 1e-9 < sum(d["volume"] for d in ins):
            continue                                   # partially closed
        profit = sum(d["profit"] + d["commission"] + d["swap"] for d in ds)
        c = ins[0]["comment"] or ""
        parts = c.split(":")
        sid = parts[1] if len(parts) >= 3 and parts[0] == "AFA" else None
        risk = None
        if sid and sid in risk_by_signal:
            r = risk_by_signal[sid]
            risk = r["risk_amount"] * (sum(d["volume"] for d in ins) / r["lot"]) if r["lot"] else None
        out.append({"position_id": pid, "signal_id": sid, "symbol": ins[0]["symbol"],
                    "direction": "BUY" if ins[0]["type"] == 0 else "SELL", "volume": sum(d["volume"] for d in ins),
                    "open_time": min(d["time"] for d in ins), "closed_at": max(d["time"] for d in outs),
                    "entry": ins[0]["price"], "exit": outs[-1]["price"], "profit": round(profit, 2),
                    "r": round(profit / risk, 2) if risk else None})
    return sorted(out, key=lambda t: t["closed_at"])
