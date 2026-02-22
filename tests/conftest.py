"""
Pytest configuration and fixtures for integration tests
"""
import os
import pytest
import psycopg2
import redis
from clickhouse_driver import Client as ClickHouseClient
from dotenv import load_dotenv

# Load environment variables
load_dotenv()


@pytest.fixture(scope="session")
def postgres_connection():
    """PostgreSQL connection fixture"""
    conn = psycopg2.connect(
        host=os.getenv("POSTGRES_HOST", "localhost"),
        port=int(os.getenv("POSTGRES_PORT", "5432")),
        user=os.getenv("POSTGRES_USER", "currency_user"),
        password=os.getenv("POSTGRES_PASSWORD", "change_me_in_production"),
        database=os.getenv("POSTGRES_DB", "currency_platform")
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
        database="default"
    )
    yield client
    client.disconnect()


@pytest.fixture(scope="session")
def redis_client():
    """Redis client fixture"""
    client = redis.Redis(
        host=os.getenv("REDIS_HOST", "localhost"),
        port=int(os.getenv("REDIS_PORT", "6379")),
        password=os.getenv("REDIS_PASSWORD", "change_me_in_production"),
        decode_responses=True
    )
    yield client
    client.close()
