from collections.abc import Generator
from datetime import datetime, timezone

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import settings


def utc_now_naive() -> datetime:
    """Return current UTC timestamp without tzinfo for consistent SQLite comparison."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def to_utc_naive(dt: datetime) -> datetime:
    """Normalize aware or naive datetimes to UTC naive datetimes."""
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


class Base(DeclarativeBase):
    """Base class for all SQLAlchemy ORM models."""


def create_db_engine(database_url: str):
    """Create SQLAlchemy engine with SQLite foreign-key enforcement."""
    connect_args = {"check_same_thread": False} if database_url.startswith("sqlite") else {}
    eng = create_engine(database_url, connect_args=connect_args, future=True)

    if database_url.startswith("sqlite"):
        @event.listens_for(eng, "connect")
        def _set_sqlite_pragmas(dbapi_connection, _connection_record):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON;")
            if ":memory:" not in database_url:
                cursor.execute("PRAGMA journal_mode=WAL;")
            cursor.close()

    return eng


engine = create_db_engine(settings.database_url)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def init_db() -> None:
    """Create all database tables if they do not yet exist."""
    import app.models  # noqa: F401  Ensure all models are registered on Base.metadata

    Base.metadata.create_all(bind=engine)
    if settings.database_url.startswith("sqlite"):
        with engine.begin() as conn:
            cols = {
                row[1]
                for row in conn.exec_driver_sql("PRAGMA table_info(bookings)").fetchall()
            }
            if "equipment_issue" not in cols:
                conn.exec_driver_sql(
                    "ALTER TABLE bookings ADD COLUMN equipment_issue VARCHAR(32)"
                )
            if "equipment_issue_notes" not in cols:
                conn.exec_driver_sql(
                    "ALTER TABLE bookings ADD COLUMN equipment_issue_notes VARCHAR(300)"
                )


def get_db() -> Generator[Session, None, None]:
    """Provide a transactional database session per request."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
