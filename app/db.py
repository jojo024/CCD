import os
from sqlmodel import SQLModel, Session, create_engine
from sqlalchemy import event as _sa_event, text as _sa_text

from app.config import BASE_DIR

_DB_PATH = os.path.join(BASE_DIR, "ccd.db")
_DB_URL = f"sqlite:///{_DB_PATH}"

engine = create_engine(_DB_URL, echo=False, connect_args={"check_same_thread": False})

# Item 12: WAL mode — allows concurrent reads while writes are in progress
@_sa_event.listens_for(engine, "connect")
def _set_wal(dbapi_conn, _record):
    cur = dbapi_conn.cursor()
    cur.execute("PRAGMA journal_mode=WAL")
    cur.close()


def init_db() -> None:
    """Create all tables if they don't exist, then apply column migrations."""
    SQLModel.metadata.create_all(engine)
    _migrate()


def _migrate() -> None:
    """Add columns introduced after the initial schema without dropping existing data."""
    migrations = [
        ("camera",       "maintenance",   "ALTER TABLE camera ADD COLUMN maintenance BOOLEAN NOT NULL DEFAULT 0"),
        ("camera",       "auth_token",    "ALTER TABLE camera ADD COLUMN auth_token TEXT NOT NULL DEFAULT ''"),
        ("camera",       "username",      "ALTER TABLE camera ADD COLUMN username TEXT NOT NULL DEFAULT ''"),
        ("camera",       "password",      "ALTER TABLE camera ADD COLUMN password TEXT NOT NULL DEFAULT ''"),
        ("cameraevent",  "extra",         "ALTER TABLE cameraevent ADD COLUMN extra TEXT NOT NULL DEFAULT ''"),
        ("user",         "allowed_pages", 'ALTER TABLE "user" ADD COLUMN allowed_pages TEXT NOT NULL DEFAULT \'["dashboard","heatmap","monitoring"]\''),
    ]
    with engine.connect() as conn:
        for table, column, sql in migrations:
            rows = conn.execute(
                _sa_text(f"PRAGMA table_info({table})")
            ).fetchall()
            existing = {r[1] for r in rows}
            if column not in existing:
                conn.execute(_sa_text(sql))

        # Idempotent data fix: normalise all camera hostnames to lowercase.
        # nginx on Sony FR7 does a case-sensitive Referer vs Host comparison —
        # mixed-case hostnames in the DB caused 403s on every request.
        conn.execute(_sa_text(
            "UPDATE camera SET ip = LOWER(ip) WHERE ip != LOWER(ip)"
        ))
        conn.commit()


def get_session() -> Session:
    """Return a new database session. Caller is responsible for closing it."""
    return Session(engine)
