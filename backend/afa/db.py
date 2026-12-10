"""Persistence (SQLAlchemy 2.x; SQLite by default, PostgreSQL via DATABASE_URL)."""
from __future__ import annotations

import json
from datetime import datetime
from typing import Optional

from sqlalchemy import JSON, DateTime, Float, Integer, String, UniqueConstraint, create_engine, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from .models import to_jsonable


class Base(DeclarativeBase):
    pass


class SignalRow(Base):
    __tablename__ = "signals"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    symbol: Mapped[str] = mapped_column(String(16), index=True)
    direction: Mapped[str] = mapped_column(String(8))
    status: Mapped[str] = mapped_column(String(16), index=True)   # PENDING|EXPIRED|REJECTED|EXECUTED|FAILED|UNKNOWN
    account_mode: Mapped[str] = mapped_column(String(10), default="demo")
    created_at: Mapped[datetime] = mapped_column(DateTime)
    payload: Mapped[dict] = mapped_column(JSON)


class ExecutionRow(Base):
    __tablename__ = "executions"
    __table_args__ = (UniqueConstraint("signal_id"), UniqueConstraint("idem_key"))
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    signal_id: Mapped[str] = mapped_column(String(40))
    idem_key: Mapped[str] = mapped_column(String(80))
    status: Mapped[str] = mapped_column(String(16), default="SENDING")
    account_mode: Mapped[str] = mapped_column(String(10), default="demo")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    result: Mapped[dict] = mapped_column(JSON, default=dict)


class JournalRow(Base):
    __tablename__ = "journal"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ts: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    event: Mapped[str] = mapped_column(String(40))
    signal_id: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    symbol: Mapped[str] = mapped_column(String(16), default="")
    account_mode: Mapped[str] = mapped_column(String(10), default="")
    data: Mapped[dict] = mapped_column(JSON, default=dict)


class BacktestRow(Base):
    __tablename__ = "backtests"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ts: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    symbol: Mapped[str] = mapped_column(String(16))
    result: Mapped[dict] = mapped_column(JSON)


class SqlStore:
    def __init__(self, url: str = "sqlite:///afa.db"):
        kw = {"connect_args": {"check_same_thread": False}} if url.startswith("sqlite") else {}
        self.engine = create_engine(url, future=True, **kw)
        Base.metadata.create_all(self.engine)
        self.S = sessionmaker(self.engine, expire_on_commit=False)

    def ok(self) -> bool:
        try:
            with self.engine.connect() as c:
                c.execute(text("select 1"))
            return True
        except Exception:            # noqa: BLE001
            return False

    # signals ------------------------------------------------------------------------------------
    def save_signal(self, sig: dict, account_mode: str) -> bool:
        with self.S.begin() as s:
            if s.get(SignalRow, sig["signal_id"]):
                return False
            s.add(SignalRow(id=sig["signal_id"], symbol=sig["symbol"], direction=sig["direction"], status="PENDING",
                            account_mode=account_mode, created_at=datetime.utcnow(), payload=json.loads(json.dumps(to_jsonable(sig)))))
        return True

    @staticmethod
    def _sig(r: SignalRow) -> dict:
        return {"id": r.id, "symbol": r.symbol, "direction": r.direction, "status": r.status,
                "account_mode": r.account_mode, "created_at": r.created_at, "payload": r.payload}

    def get_signal(self, sid: str) -> Optional[dict]:
        with self.S() as s:
            r = s.get(SignalRow, sid)
            return self._sig(r) if r else None

    def list_signals(self, status: str | None = None, limit: int = 100) -> list:
        with self.S() as s:
            q = select(SignalRow).order_by(SignalRow.created_at.desc()).limit(limit)
            if status:
                q = q.where(SignalRow.status == status)
            return [self._sig(r) for r in s.scalars(q)]

    def set_status(self, sid: str, status: str):
        with self.S.begin() as s:
            r = s.get(SignalRow, sid)
            if r:
                r.status = status

    def expire_pending(self, now: datetime) -> int:
        n = 0
        with self.S.begin() as s:
            for r in s.scalars(select(SignalRow).where(SignalRow.status == "PENDING")):
                if datetime.fromisoformat(r.payload["expires_at"].replace("Z", "")) < now:
                    r.status = "EXPIRED"
                    n += 1
        return n

    # executions ---------------------------------------------------------------------------------
    def claim_execution(self, signal_id: str, idem_key: str, mode: str) -> bool:
        try:
            with self.S.begin() as s:
                s.add(ExecutionRow(signal_id=signal_id, idem_key=idem_key, account_mode=mode))
            return True
        except IntegrityError:
            return False

    def get_execution(self, signal_id: str) -> Optional[dict]:
        with self.S() as s:
            r = s.scalars(select(ExecutionRow).where(ExecutionRow.signal_id == signal_id)).first()
            return {"status": r.status, "result": r.result or {}} if r else None

    def finish_execution(self, signal_id: str, status: str, result: dict):
        with self.S.begin() as s:
            r = s.scalars(select(ExecutionRow).where(ExecutionRow.signal_id == signal_id)).first()
            if r:
                r.status, r.result = status, json.loads(json.dumps(to_jsonable(result)))

    # journal ------------------------------------------------------------------------------------
    def journal_add(self, event: str, signal_id: Optional[str], symbol: str, mode: str, data: dict):
        with self.S.begin() as s:
            s.add(JournalRow(event=event, signal_id=signal_id, symbol=symbol, account_mode=mode,
                             data=json.loads(json.dumps(to_jsonable(data)))))

    def journal_list(self, limit: int = 200, mode: str | None = None) -> list:
        with self.S() as s:
            q = select(JournalRow).order_by(JournalRow.ts.desc()).limit(limit)
            if mode:
                q = q.where(JournalRow.account_mode == mode)
            return [{"id": r.id, "ts": to_jsonable(r.ts), "event": r.event, "signal_id": r.signal_id, "symbol": r.symbol,
                     "account_mode": r.account_mode, "data": r.data} for r in s.scalars(q)]

    def save_backtest(self, symbol: str, result: dict) -> int:
        with self.S.begin() as s:
            row = BacktestRow(symbol=symbol, result=json.loads(json.dumps(to_jsonable(result))))
            s.add(row)
            s.flush()
            return row.id
