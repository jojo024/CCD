import os
from sqlmodel import SQLModel, Session, create_engine
from sqlalchemy import event as _sa_event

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
    """Create all tables if they don't exist."""
    SQLModel.metadata.create_all(engine)


def get_session() -> Session:
    """Return a new database session. Caller is responsible for closing it."""
    return Session(engine)
