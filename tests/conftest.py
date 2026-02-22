"""
Pytest configuration and fixtures for integration tests.

All credentials are read from environment variables.
Copy .env.example to .env and set your values before running tests.
"""
import os
import pytest
import psycopg2
import redis
from clickhouse_driver import Client as ClickHouseClient
from dotenv import load_dotenv

# Load environment variables
load_dotenv()


def _require_env(key: str) -> str:
    """Get env var or fail with clear message."""
    value = os.getenv(key)
    if not value:
        pytest.skip(f"Environment variable {key} is not set. Copy .env.example to .env")
    return value


@pytest.fixture(scope="session")
def postgres_connection():
    """PostgreSQL connection fixture"""
    conn = psycopg2.connect(
        host=os.getenv("POSTGRES_HOST", "localhost"),
        port=int(os.getenv("POSTGRES_PORT", "5432")),
        user=os.getenv("POSTGRES_USER", "currency_user"),
        password=_require_env("POSTGRES_PASSWORD"),
        database=os.getenv("POSTGRES_DB", "currency_platform"),
    )
    yield conn
    conn.close()


@pytest.fixture(scope="function")
def postgres_cursor(postgres_connection):
    """PostgreSQL cursor fixture (function scope for each test)"""
    cursor = postgres_connection.cursor()
    yield cursor
    postgres_connection.commit()
    cursor.close()


@pytest.fixture(scope="session")
def clickhouse_client():
    """ClickHouse client fixture"""
    client = ClickHouseClient(
        host=os.getenv("CLICKHOUSE_HOST", "localhost"),
        port=int(os.getenv("CLICKHOUSE_NATIVE_PORT", "9000")),
        user=os.getenv("CLICKHOUSE_USER", "default"),
        password=os.getenv("CLICKHOUSE_PASSWORD", ""),
        database="default",
    )
    yield client
    client.disconnect()


@pytest.fixture(scope="session")
def redis_client():
    """Redis client fixture"""
    client = redis.Redis(
        host=os.getenv("REDIS_HOST", "localhost"),
        port=int(os.getenv("REDIS_PORT", "6379")),
        password=_require_env("REDIS_PASSWORD"),
        decode_responses=True,
    )
    yield client
    client.close()


@pytest.fixture(scope="session")
def rabbitmq_auth():
    """RabbitMQ Management API auth tuple."""
    user = os.getenv("RABBITMQ_DEFAULT_USER", "currency_user")
    password = _require_env("RABBITMQ_DEFAULT_PASS")
    return (user, password)
