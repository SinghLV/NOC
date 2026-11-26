"""Database fixture for isolated PostgreSQL tests."""
import os
import pytest
import psycopg2


@pytest.fixture
def cursor():
    """Use a dedicated test database and roll every test's changes back."""
    dsn = os.getenv("TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("Set TEST_DATABASE_URL to a separate database loaded with schema and seed data.")
    conn = psycopg2.connect(dsn)
    try:
        with conn.cursor() as cur:
            yield cur
    finally:
        conn.rollback()
        conn.close()
