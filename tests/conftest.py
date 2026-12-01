"""Database fixture for isolated PostgreSQL tests."""
import os
from pathlib import Path

import pytest
import psycopg2
from dotenv import load_dotenv

# Read TEST_DATABASE_URL from .env so a plain `pytest` runs the database tests instead of skipping them.
load_dotenv(Path(__file__).resolve().parents[1] / ".env")


@pytest.fixture
def cursor():
    """Use a dedicated test database and roll every test's changes back."""
    dsn = os.getenv("TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("Set TEST_DATABASE_URL to a separate database loaded with schema and seed data.")
    if os.getenv("DATABASE_URL") and dsn == os.getenv("DATABASE_URL"):
        pytest.fail("TEST_DATABASE_URL must point to a database separate from DATABASE_URL.")
    conn = psycopg2.connect(dsn)
    try:
        with conn.cursor() as cur:
            yield cur
    finally:
        conn.rollback()
        conn.close()


@pytest.fixture
def app_db(monkeypatch):
    """Point the app's own connections at the test database.

    Only for code that opens its own connections and always rolls back (sandbox, ledger demos, console).
    """
    dsn = os.getenv("TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("Set TEST_DATABASE_URL to a separate database loaded with schema and seed data.")
    monkeypatch.setenv("DATABASE_URL", dsn)
    monkeypatch.delenv("READONLY_DATABASE_URL", raising=False)
