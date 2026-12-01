import pytest

from packages.database.connection import database_url


def test_load_database_url_file(monkeypatch, tmp_path):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    secret = tmp_path / "database-url"
    secret.write_text("postgresql+psycopg://pn_test@127.0.0.1/pn_test\n")
    monkeypatch.setenv("DATABASE_URL_FILE", str(secret))

    assert database_url().database == "pn_test"


def test_reject_ambiguous_and_unsupported_config(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///test.db")
    monkeypatch.setenv("DATABASE_URL_FILE", "ignored")

    with pytest.raises(RuntimeError, match="configure one"):
        database_url()
    monkeypatch.delenv("DATABASE_URL_FILE")
    with pytest.raises(RuntimeError, match="postgresql"):
        database_url()
