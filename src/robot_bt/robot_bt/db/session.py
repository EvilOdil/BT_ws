"""Database engine and session factory."""

from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from robot_bt.db.models import Base


def create_db_session(config: dict) -> sessionmaker[Session]:
    """Create a SQLAlchemy session factory from config.

    Args:
        config: Database config dict with 'url' key.

    Returns:
        A sessionmaker bound to the engine.
    """
    engine = create_engine(config["url"], pool_pre_ping=True)
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)
