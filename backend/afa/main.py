"""FastAPI application. Every endpoint except /health and /auth/login requires a Bearer token."""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import uuid
from dataclasses import asdict
from datetime import datetime, timedelta

from fastapi import Depends, FastAPI, Header, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from . import analytics
from .backtest import BacktestConfig, run_backtest
from .broker import BrokerError
from .config import SYMBOLS, TIMEFRAMES, SettingsStore
from .db import SqlStore
from .execution import MAGIC, ExecError, ExecutionService
from .fvg import detect_fvgs
from .models import to_jsonable
from .mt5_client import MT5Broker
from .news import NewsService
from .security import RateLimiter, TokenService, verify_api_key
from .service import AgentService
from .structure import analyze_structure, atr

log = logging.getLogger("afa")

try:                                                   # optional .env loading
    from dotenv import load_dotenv
    load_dotenv()
except Exception:                                      # noqa: BLE001
    pass


class LoginBody(BaseModel):
    api_key: str = Field(min_length=16, max_length=256)


class RejectBody(BaseModel):
    reason: str = Field(default="", max_length=200)


class BacktestBody(BaseModel):
    symbol: str
    m5_bars: int = Field(default=20000, ge=3000, le=100000)
    risk_pct: float = Field(default=0.5, gt=0, le=1.0)
    step: int = Field(default=3, ge=1, le=24)
    target: str = Field(default="tp1", pattern="^tp[123]$")


class State:
    pass


S = State()


def _mkstate():
    S.tokens = TokenService(os.environ.get("JWT_SECRET", ""))
    S.key_hash = os.environ.get("AFA_API_KEY_HASH", "")
    if not S.key_hash:
        raise RuntimeError("AFA_API_KEY_HASH not set - run scripts/set_api_key.py")
    S.settings = SettingsStore(os.environ.get("SETTINGS_FILE", "settings.json"))
    S.store = SqlStore(os.environ.get("DATABASE_URL", "sqlite:///afa.db"))
    S.broker = MT5Broker(os.environ.get("MT5_PATH") or None,
                         int(os.environ["MT5_LOGIN"]) if os.environ.get("MT5_LOGIN") else None,
                         os.environ.get("MT5_PASSWORD") or None, os.environ.get("MT5_SERVER") or None)
    S.news = NewsService(os.environ.get("NEWS_API_URL") or None, os.environ.get("NEWS_API_KEY") or None,
                         os.environ.get("NEWS_API_KEY_HEADER", "Authorization"))
    S.svc = AgentService(S.broker, S.store, S.settings, S.news)
    S.exec = ExecutionService(S.broker, S.store, S.settings)
    S.limiter = RateLimiter(120, 60)
    S.login_limiter = RateLimiter(5, 60)
    S.clients = set()


async def broadcast(msg: dict):
    data = json.dumps(to_jsonable(msg))
    for ws in list(S.clients):
        try:
            await ws.send_text(data)
        except Exception:                              # noqa: BLE001
            S.clients.discard(ws)


async def scanner():
    while True:
        try:
            new = await asyncio.to_thread(S.svc.scan_all)
            for sym, a in S.svc.analyses.items():
                await broadcast({"type": "analysis", "symbol": sym, "data": a.to_dict()})
            for setup in new:
                await broadcast({"type": "signal", "data": setup.__dict__})
        except Exception as e:                         # noqa: BLE001
            S.svc.last_error = f"{type(e).__name__}: {e}"
            log.exception("scan failed")
        await asyncio.sleep(S.settings.settings.scan_interval_seconds)


async def news_loop():
    while True:
        await asyncio.to_thread(S.news.refresh)
        await asyncio.sleep(900)


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI):
    _mkstate()
    tasks = [asyncio.create_task(scanner()), asyncio.create_task(news_loop())]
    yield
    for t in tasks:
        t.cancel()


app = FastAPI(title="AI Forex Trading Agent", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
if os.environ.get("ALLOW_ORIGINS"):
    app.add_middleware(CORSMiddleware, allow_origins=os.environ["ALLOW_ORIGINS"].split(","), allow_headers=["*"],
                       allow_methods=["*"])


@app.middleware("http")
async def rate_limit(request: Request, call_next):
    ip = request.client.host if request.client else "?"
    lim = S.login_limiter if request.url.path.endswith("/auth/login") else S.limiter
    if not lim.allow(ip):
        return JSONResponse({"detail": "rate limit exceeded"}, status_code=429)
    return await call_next(request)


@app.exception_handler(ExecError)
async def exec_error(_, e: ExecError):
    return JSONResponse({"error": e.code, "message": e.message}, status_code=e.http)


@app.exception_handler(BrokerError)
async def broker_error(_, e: BrokerError):
    return JSONResponse({"error": "MT5_ERROR", "message": str(e)}, status_code=503)


def auth(authorization: str = Header(default="")):
    if not authorization.startswith("Bearer "):
        raise HTTPException(401, "missing bearer token")
    try:
        return S.tokens.verify(authorization[7:])
    except Exception:                                  # noqa: BLE001
        raise HTTPException(401, "invalid or expired token")


def J(x):
    return JSONResponse(to_jsonable(x))


# ---------------------------------------------------------------------------------------------- public
@app.get("/api/v1/health")
async def health():
    return {"ok": True}


@app.post("/api/v1/auth/login")
async def login(body: LoginBody):
    if not verify_api_key(body.api_key, S.key_hash):
        raise HTTPException(401, "invalid API key")
    return {"token": S.tokens.issue(), "expires_in": S.tokens.ttl}


# ------------------------------------------------------------------------------------------ protected
@app.get("/api/v1/status", dependencies=[Depends(auth)])
async def status():
    return J(await asyncio.to_thread(S.svc.system_status, len(S.clients)))


@app.get("/api/v1/account", dependencies=[Depends(auth)])
async def account():
    a = await asyncio.to_thread(S.broker.account)
    a["session"] = analytics.session_of(datetime.utcnow())
    a["execution_mode"] = "MANUAL_APPROVAL"
    a["live_execution_enabled"] = S.settings.settings.allow_live
    return J(a)


@app.get("/api/v1/overview", dependencies=[Depends(auth)])
async def overview():
    return J(await asyncio.to_thread(S.svc.overview))


@app.get("/api/v1/symbols", dependencies=[Depends(auth)])
async def symbols():
    def go():
        out = []
        for s in SYMBOLS:
            try:
                sp = S.broker.symbol_spec(s)
                out.append({"symbol": s, "available": True, **asdict(sp), "tradable": S.broker.trade_allowed(s)})
            except BrokerError as e:
                out.append({"symbol": s, "available": False, "error": str(e)})
        return out
    return J(await asyncio.to_thread(go))


@app.get("/api/v1/analysis", dependencies=[Depends(auth)])
async def analysis_all():
    return J({k: v.to_dict() for k, v in S.svc.analyses.items()})


@app.get("/api/v1/analysis/{symbol}", dependencies=[Depends(auth)])
async def analysis_one(symbol: str):
    if symbol not in SYMBOLS:
        raise HTTPException(404, "unsupported symbol")
    a = S.svc.analyses.get(symbol) or await asyncio.to_thread(S.svc.scan_symbol, symbol)
    return J(a.to_dict())


@app.get("/api/v1/candles/{symbol}/{tf}", dependencies=[Depends(auth)])
async def candles(symbol: str, tf: str, count: int = 150):
    if symbol not in SYMBOLS or tf not in TIMEFRAMES:
        raise HTTPException(404, "unsupported symbol/timeframe")
    count = max(30, min(count, 500))

    def go():
        df = S.svc.frames(symbol, [tf])[tf]
        cfg = S.settings.settings.strategy_config()
        st = analyze_structure(df, cfg.swing_n, cfg.atr_period, cfg.mss_body_atr)
        a = atr(df, cfg.atr_period).to_numpy()
        off = max(0, len(df) - count)
        tail = df.iloc[off:]
        fv = [f for f in detect_fvgs(df.iloc[-300:].reset_index(drop=True), 0.1 * float(a[-1]) if a[-1] == a[-1] else 0.0)][-8:]
        an = S.svc.analyses.get(symbol)
        return {
            "symbol": symbol, "tf": tf,
            "candles": [[r.time, r.open, r.high, r.low, r.close] for r in tail.itertuples()],
            "swings": [{"i": s.idx - off, "kind": s.kind, "price": s.price, "label": s.label} for s in st.swings if s.idx >= off],
            "events": [{"i": e.idx - off, "kind": "MSS" if e.mss else e.kind, "direction": e.direction, "level": e.level}
                       for e in st.events if e.idx >= off],
            "fvgs": [{"i": f.start_idx + len(df) - len(df.iloc[-300:]) - off, "low": f.low, "high": f.high, "direction": f.direction,
                      "fill_pct": f.fill_pct} for f in fv],
            "levels": an.levels if an else [],
            "setup": an.setup.__dict__ if an and an.setup else None,
        }
    return J(await asyncio.to_thread(go))


@app.get("/api/v1/signals", dependencies=[Depends(auth)])
async def signals(status: str | None = None, limit: int = 100):
    rows = await asyncio.to_thread(S.store.list_signals, status, min(limit, 500))
    return J(rows)


@app.post("/api/v1/signals/{sid}/approve", dependencies=[Depends(auth)])
async def approve(sid: str, idempotency_key: str = Header(default="", alias="Idempotency-Key")):
    res = await asyncio.to_thread(S.exec.approve, sid, idempotency_key)
    await broadcast({"type": "execution", "data": res})
    return J(res)


@app.post("/api/v1/signals/{sid}/reject", dependencies=[Depends(auth)])
async def reject(sid: str, body: RejectBody):
    return J(await asyncio.to_thread(S.exec.reject, sid, body.reason))


@app.get("/api/v1/positions", dependencies=[Depends(auth)])
async def positions():
    return J(await asyncio.to_thread(S.broker.positions))


@app.get("/api/v1/orders", dependencies=[Depends(auth)])
async def orders():
    return J(await asyncio.to_thread(S.broker.pending_orders))


@app.delete("/api/v1/orders/{ticket}", dependencies=[Depends(auth)])
async def cancel(ticket: int):
    return J(await asyncio.to_thread(S.broker.cancel_order, ticket))


def _closed(days: int):
    deals = S.broker.deals(days)
    risk = {}
    for r in S.store.list_signals(limit=500):
        p = r["payload"]
        risk[r["id"]] = {"risk_amount": p["risk_amount"], "lot": p["lot"]}
    return analytics.build_closed_trades(deals, MAGIC, risk)


@app.get("/api/v1/history", dependencies=[Depends(auth)])
async def history(days: int = 30):
    return J(await asyncio.to_thread(_closed, min(days, 365)))


@app.get("/api/v1/analytics", dependencies=[Depends(auth)])
async def stats(days: int = 90):
    def go():
        mode = S.broker.account()["mode"]
        return {"account_mode": mode, **analytics.compute_stats(_closed(min(days, 365)))}
    return J(await asyncio.to_thread(go))


@app.get("/api/v1/journal", dependencies=[Depends(auth)])
async def journal(limit: int = 200, mode: str | None = None):
    return J(await asyncio.to_thread(S.store.journal_list, min(limit, 1000), mode))


@app.get("/api/v1/news", dependencies=[Depends(auth)])
async def news():
    now = datetime.utcnow()
    return J({"info": S.news.info(), "events": S.news.upcoming(now, 72)})


@app.get("/api/v1/settings", dependencies=[Depends(auth)])
async def get_settings():
    return J(asdict(S.settings.settings))


@app.put("/api/v1/settings", dependencies=[Depends(auth)])
async def put_settings(patch: dict):
    try:
        return J(asdict(S.settings.update(patch)))
    except ValueError as e:
        raise HTTPException(422, str(e))


@app.post("/api/v1/backtest", dependencies=[Depends(auth)])
async def backtest(body: BacktestBody):
    if body.symbol not in SYMBOLS:
        raise HTTPException(422, "unsupported symbol")

    def go():
        from .config import TF_MINUTES
        spec = S.broker.symbol_spec(body.symbol)
        mult = {tf: max(60, body.m5_bars * 5 // TF_MINUTES[tf]) for tf in TIMEFRAMES}
        frames = {tf: S.broker.rates(body.symbol, tf, mult[tf] + 250) for tf in TIMEFRAMES}
        bt = BacktestConfig(risk_pct=body.risk_pct, step=body.step, target=body.target,
                            commission_per_lot=S.settings.settings.commission_per_lot)
        res = run_backtest(frames, spec, S.settings.settings.strategy_config(), bt)
        res["id"] = S.store.save_backtest(body.symbol, res)
        return res
    return J(await asyncio.to_thread(go))


@app.websocket("/ws")
async def ws(websocket: WebSocket):
    await websocket.accept()
    try:
        first = json.loads(await asyncio.wait_for(websocket.receive_text(), 5))
        S.tokens.verify(first.get("token", ""))
    except Exception:                                  # noqa: BLE001
        await websocket.close(code=4401)
        return
    S.clients.add(websocket)
    try:
        await websocket.send_text(json.dumps({"type": "hello"}))
        while True:
            await websocket.receive_text()             # client pings keep the socket alive
    except WebSocketDisconnect:
        pass
    finally:
        S.clients.discard(websocket)
