"""Load the explicit PostgreSQL connection configuration."""

import os
from pathlib import Path

from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError


def database_url(variable: str = "DATABASE_URL") -> URL:
    value = os.environ.get(variable)
    file_variable = f"{variable}_FILE"
    secret_file = os.environ.get(file_variable)
    if value is not None and secret_file is not None:
        raise RuntimeError(f"configure one of {variable} and {file_variable}")
    if secret_file is not None:
        try:
            value = Path(secret_file).read_text(encoding="utf-8").strip()
        except (OSError, UnicodeError):
            raise RuntimeError(f"cannot read {file_variable}") from None
    if not value:
        raise RuntimeError(f"set {variable} or {file_variable}")

    try:
        url = make_url(value)
    except (ArgumentError, ValueError):
        raise RuntimeError(f"invalid {variable}") from None
    if url.drivername != "postgresql+psycopg" or not url.database:
        raise RuntimeError("configure a postgresql+psycopg URL with a database")
    return url
