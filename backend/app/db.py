import json
from datetime import UTC, datetime

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import settings


class Base(DeclarativeBase):
    pass


def utcnow() -> datetime:
    """Naive UTC; SQLite drops tzinfo, so every stored timestamp is naive UTC."""
    return datetime.now(UTC).replace(tzinfo=None)


SessionLocal = sessionmaker(expire_on_commit=False)
_engine: Engine | None = None


def _json_dumps(value) -> str:
    return json.dumps(value, default=str, ensure_ascii=False)


def get_engine() -> Engine:
    global _engine
    if _engine is None:
        _engine = create_engine(
            settings.database_url,
            connect_args={"check_same_thread": False, "timeout": 15},
            json_serializer=_json_dumps,
        )
        if _engine.dialect.name == "sqlite":
            event.listen(_engine, "connect", _on_connect)
            event.listen(_engine, "begin", _on_begin)
    return _engine


def _on_connect(dbapi_conn, _record) -> None:
    # Let SQLAlchemy emit BEGIN itself so savepoints and BEGIN IMMEDIATE work.
    dbapi_conn.isolation_level = None
    cur = dbapi_conn.cursor()
    for pragma in (
        "journal_mode=WAL",
        "synchronous=NORMAL",
        "foreign_keys=ON",
        "busy_timeout=15000",
    ):
        cur.execute(f"PRAGMA {pragma}")
    cur.close()


def _on_begin(conn) -> None:
    # A deferred txn that reads, then writes after another commit fails instantly in WAL.
    immediate = conn.get_execution_options().get("sqlite_immediate")
    conn.exec_driver_sql("BEGIN IMMEDIATE" if immediate else "BEGIN")


def session() -> Session:
    return SessionLocal(bind=get_engine())


def write_session() -> Session:
    """Session that takes the write lock up front; use for request-wide or job-wide writes."""
    return SessionLocal(bind=get_engine().execution_options(sqlite_immediate=True))


def init_db() -> None:
    from app import models  # noqa: F401  registers tables

    settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
    (settings.DATA_DIR / "uploads").mkdir(exist_ok=True)
    Base.metadata.create_all(get_engine())


def dispose_engine() -> None:
    global _engine
    if _engine is not None:
        _engine.dispose()
    _engine = None
