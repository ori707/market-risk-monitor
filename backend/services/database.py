from collections.abc import Iterator

from fastapi import HTTPException
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.engine import Connection


def get_connection() -> Iterator[Connection]:
    try:
        from db.connection import engine
    except (ImportError, RuntimeError, SQLAlchemyError, ValueError):
        raise HTTPException(503, "Database is not configured") from None

    try:
        with engine.connect() as connection:
            yield connection
    except SQLAlchemyError:
        raise HTTPException(503, "Database is unavailable") from None
