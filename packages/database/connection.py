"""Load the explicit PostgreSQL connection configuration."""

import os
from pathlib import Path

from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError


def database_url() -> URL:
    value = os.environ.get("DATABASE_URL")
    secret_file = os.environ.get("DATABASE_URL_FILE")
    if value is not None and secret_file is not None:
        raise RuntimeError("configure one of DATABASE_URL and DATABASE_URL_FILE")
    if secret_file is not None:
        try:
            value = Path(secret_file).read_text(encoding="utf-8").strip()
        except (OSError, UnicodeError):
            raise RuntimeError("cannot read DATABASE_URL_FILE") from None
    if not value:
        raise RuntimeError("set DATABASE_URL or DATABASE_URL_FILE")

    try:
        url = make_url(value)
    except (ArgumentError, ValueError):
        raise RuntimeError("invalid DATABASE_URL") from None
    if url.drivername != "postgresql+psycopg" or not url.database:
        raise RuntimeError("configure a postgresql+psycopg URL with a database")
    return url
