from contextlib import contextmanager
from datetime import datetime, timezone
import os
from threading import RLock
from sqlalchemy import create_engine, inspect, String, Integer, Float, JSON, Index, select
from sqlalchemy.engine import URL
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker
from .config import settings

LOCK = RLock()

class Base(DeclarativeBase):
    pass

class User(Base):
    __tablename__ = 'app_user'
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(80), unique=True)
    password: Mapped[str] = mapped_column(String(256))
    role: Mapped[str] = mapped_column(String(30), default='operator')
    org_id: Mapped[int | None] = mapped_column(nullable=True)  # None means global scope (admin).
    display_name: Mapped[str | None] = mapped_column(String(80), nullable=True)
    disabled: Mapped[bool] = mapped_column(default=False)

class LoginSession(Base):
    __tablename__ = 'login_session'
    id: Mapped[int] = mapped_column(primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    user_id: Mapped[int]
    expires: Mapped[float]

class Batch(Base):
    __tablename__ = 'batch'
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(80), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    room: Mapped[str] = mapped_column(String(120))
    stage: Mapped[str] = mapped_column(String(40), default='培育期')
    source: Mapped[str] = mapped_column(String(20), default='simulated')
    scenario: Mapped[str] = mapped_column(String(30), default='NORMAL')
    mode: Mapped[str] = mapped_column(String(20), default='PAUSED')
    archived: Mapped[bool] = mapped_column(default=False)
    org_id: Mapped[int | None] = mapped_column(nullable=True)
    room_id: Mapped[int | None] = mapped_column(nullable=True)
    state: Mapped[dict] = mapped_column(JSON, default=dict)

class Record(Base):
    """Typed journal: telemetry/alarm/command/inference/document/model/job/report/recipe.
    Payloads are validated at API boundaries; batch_id and kind are indexed.
    """
    __tablename__ = 'record'
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(32), index=True)
    batch_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    key: Mapped[str | None] = mapped_column(String(190), unique=True, nullable=True)
    at: Mapped[float] = mapped_column(Float(53), index=True)
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    __table_args__ = (Index('ix_record_batch_kind_at', 'batch_id', 'kind', 'at'),)

_engine = None
Session = None

def initialize(url=None):
    global _engine, Session
    cfg = settings()
    url = url or os.getenv('MUSHROOM_TEST_DB') or URL.create(
        'mysql+pymysql', username=cfg['db_user'], password=cfg['db_password'],
        host=cfg.get('mysql_host', '127.0.0.1'), port=cfg['mysql_port'], database=cfg['database'], query={'charset': 'utf8mb4'})
    options = {'pool_pre_ping': True}
    if str(url).startswith('sqlite'):
        options['connect_args'] = {'check_same_thread': False}
    _engine = create_engine(url, **options)
    Session = sessionmaker(_engine, expire_on_commit=False)
    if _engine.dialect.name == 'sqlite':
        Base.metadata.create_all(_engine)  # Isolated unit-test databases only.
    else:
        schema = inspect(_engine)
        expected = {table.name for table in Base.metadata.sorted_tables} | {'alembic_version'}
        if not expected.issubset(set(schema.get_table_names())):
            raise RuntimeError('数据库未迁移，请停应用后运行 scripts/manage.py migrate；日常账户不执行DDL')

@contextmanager
def transaction():
    if Session is None:
        raise RuntimeError('数据库未初始化')
    with LOCK, Session.begin() as session:
        yield session

def records(session, kind, batch_id=None, limit=200):
    stmt = select(Record).where(Record.kind == kind)
    if batch_id is not None:
        stmt = stmt.where(Record.batch_id == batch_id)
    return list(session.scalars(stmt.order_by(Record.id.desc()).limit(limit)))

def public(row):
    if isinstance(row, Record):
        return row.data | {'id': row.id, 'batch_id': row.batch_id, 'at': row.at, 'kind': row.kind}
    return {col.name: getattr(row, col.name) for col in row.__table__.columns if col.name != 'password'}
