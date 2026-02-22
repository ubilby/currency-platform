"""
Integration tests for Currency Platform infrastructure.

All credentials are read from environment via fixtures in conftest.py.
"""
import pytest
import requests
import subprocess


class TestContainerHealth:
    """Test Docker container health"""

    def test_postgres_container_running(self):
        result = subprocess.run(
            ["docker", "ps", "--filter", "name=currency_postgres", "--format", "{{.Names}}"],
            capture_output=True, text=True,
        )
        assert "currency_postgres" in result.stdout

    def test_clickhouse_container_running(self):
        result = subprocess.run(
            ["docker", "ps", "--filter", "name=currency_clickhouse", "--format", "{{.Names}}"],
            capture_output=True, text=True,
        )
        assert "currency_clickhouse" in result.stdout

    def test_rabbitmq_container_running(self):
        result = subprocess.run(
            ["docker", "ps", "--filter", "name=currency_rabbitmq", "--format", "{{.Names}}"],
            capture_output=True, text=True,
        )
        assert "currency_rabbitmq" in result.stdout

    def test_redis_container_running(self):
        result = subprocess.run(
            ["docker", "ps", "--filter", "name=currency_redis", "--format", "{{.Names}}"],
            capture_output=True, text=True,
        )
        assert "currency_redis" in result.stdout

    def test_adminer_container_running(self):
        result = subprocess.run(
            ["docker", "ps", "--filter", "name=currency_adminer", "--format", "{{.Names}}"],
            capture_output=True, text=True,
        )
        assert "currency_adminer" in result.stdout

    def test_postgres_is_healthy(self):
        result = subprocess.run(
            ["docker", "inspect", "--format", "{{.State.Health.Status}}", "currency_postgres"],
            capture_output=True, text=True,
        )
        assert "healthy" in result.stdout

    def test_clickhouse_is_healthy(self):
        result = subprocess.run(
            ["docker", "inspect", "--format", "{{.State.Health.Status}}", "currency_clickhouse"],
            capture_output=True, text=True,
        )
        assert "healthy" in result.stdout

    def test_rabbitmq_is_healthy(self):
        result = subprocess.run(
            ["docker", "inspect", "--format", "{{.State.Health.Status}}", "currency_rabbitmq"],
            capture_output=True, text=True,
        )
        assert "healthy" in result.stdout

    def test_redis_is_healthy(self):
        result = subprocess.run(
            ["docker", "inspect", "--format", "{{.State.Health.Status}}", "currency_redis"],
            capture_output=True, text=True,
        )
        assert "healthy" in result.stdout


class TestPostgreSQL:
    """Test PostgreSQL database"""

    def test_connection(self, postgres_connection):
        assert postgres_connection is not None
        assert not postgres_connection.closed

    def test_schemas_exist(self, postgres_cursor):
        postgres_cursor.execute("""
            SELECT schema_name
            FROM information_schema.schemata
            WHERE schema_name IN ('metadata', 'config')
        """)
        schemas = [row[0] for row in postgres_cursor.fetchall()]
        assert "metadata" in schemas
        assert "config" in schemas

    def test_metadata_tables_exist(self, postgres_cursor):
        postgres_cursor.execute("""
            SELECT table_name
            FROM information_schema.tables
            WHERE table_schema = 'metadata'
        """)
        tables = [row[0] for row in postgres_cursor.fetchall()]
        assert "data_sources" in tables
        assert "currency_pairs" in tables
        assert "ingestion_jobs" in tables

    def test_config_table_exists(self, postgres_cursor):
        postgres_cursor.execute("""
            SELECT table_name
            FROM information_schema.tables
            WHERE table_schema = 'config' AND table_name = 'settings'
        """)
        result = postgres_cursor.fetchone()
        assert result is not None

    def test_config_has_default_settings(self, postgres_cursor):
        postgres_cursor.execute("SELECT COUNT(*) FROM config.settings")
        count = postgres_cursor.fetchone()[0]
        assert count >= 3, f"Expected at least 3 settings, got {count}"

    def test_uuid_extension_loaded(self, postgres_cursor):
        postgres_cursor.execute("""
            SELECT COUNT(*)
            FROM pg_extension
            WHERE extname = 'uuid-ossp'
        """)
        count = postgres_cursor.fetchone()[0]
        assert count == 1

    def test_seed_currency_pairs_exist(self, postgres_cursor):
        """Test that seed currency pairs were inserted."""
        postgres_cursor.execute("""
            SELECT base_currency, quote_currency
            FROM metadata.currency_pairs
            WHERE is_active = true
            ORDER BY base_currency
        """)
        pairs = [(r[0], r[1]) for r in postgres_cursor.fetchall()]
        assert ("CNY", "RUB") in pairs
        assert ("EUR", "RUB") in pairs
        assert ("USD", "RUB") in pairs

    def test_moex_data_source_exists(self, postgres_cursor):
        """Test that MOEX data source was seeded."""
        postgres_cursor.execute("""
            SELECT name, type, is_active
            FROM metadata.data_sources
            WHERE name = 'moex_iss'
        """)
        result = postgres_cursor.fetchone()
        assert result is not None
        assert result[1] == "exchange"
        assert result[2] is True


class TestClickHouse:
    """Test ClickHouse database"""

    def test_http_ping(self):
        response = requests.get("http://localhost:8123/ping")
        assert response.status_code == 200
        assert response.text.strip() == "Ok."

    def test_connection(self, clickhouse_client):
        result = clickhouse_client.execute("SELECT 1")
        assert result == [(1,)]

    def test_currency_data_database_exists(self, clickhouse_client):
        result = clickhouse_client.execute("SHOW DATABASES")
        databases = [row[0] for row in result]
        assert "currency_data" in databases

    def test_exchange_rates_table_exists(self, clickhouse_client):
        result = clickhouse_client.execute(
            "SELECT name FROM system.tables WHERE database='currency_data' AND name='exchange_rates'"
        )
        assert len(result) == 1
        assert result[0][0] == "exchange_rates"

    def test_daily_rates_mv_exists(self, clickhouse_client):
        result = clickhouse_client.execute(
            "SELECT name FROM system.tables WHERE database='currency_data' AND name='daily_rates_mv'"
        )
        assert len(result) == 1

    def test_data_quality_metrics_exists(self, clickhouse_client):
        result = clickhouse_client.execute(
            "SELECT name FROM system.tables WHERE database='currency_data' AND name='data_quality_metrics'"
        )
        assert len(result) == 1

    def test_exchange_rates_schema(self, clickhouse_client):
        result = clickhouse_client.execute("DESCRIBE currency_data.exchange_rates")
        columns = [row[0] for row in result]
        assert "timestamp" in columns
        assert "base_currency" in columns
        assert "quote_currency" in columns
        assert "rate" in columns
        assert "source" in columns


class TestRabbitMQ:
    """Test RabbitMQ message broker"""

    def test_management_api_accessible(self, rabbitmq_auth):
        response = requests.get(
            "http://localhost:15672/api/overview",
            auth=rabbitmq_auth,
        )
        assert response.status_code == 200

    def test_exchange_exists(self, rabbitmq_auth):
        response = requests.get(
            "http://localhost:15672/api/exchanges/%2F/currency.exchange",
            auth=rabbitmq_auth,
        )
        assert response.status_code == 200
        data = response.json()
        assert data["type"] == "topic"
        assert data["durable"] is True

    def test_dlx_exchange_exists(self, rabbitmq_auth):
        response = requests.get(
            "http://localhost:15672/api/exchanges/%2F/currency.dlx",
            auth=rabbitmq_auth,
        )
        assert response.status_code == 200

    def test_ingest_queue_exists(self, rabbitmq_auth):
        response = requests.get(
            "http://localhost:15672/api/queues/%2F/currency.rates.ingest",
            auth=rabbitmq_auth,
        )
        assert response.status_code == 200
        data = response.json()
        assert data["durable"] is True
        args = data.get("arguments", {})
        assert args.get("x-dead-letter-exchange") == "currency.dlx"

    def test_failed_queue_exists(self, rabbitmq_auth):
        response = requests.get(
            "http://localhost:15672/api/queues/%2F/currency.rates.failed",
            auth=rabbitmq_auth,
        )
        assert response.status_code == 200


class TestRedis:
    """Test Redis cache"""

    def test_connection(self, redis_client):
        assert redis_client.ping() is True

    def test_read_write(self, redis_client):
        redis_client.set("test:integration", "hello", ex=10)
        value = redis_client.get("test:integration")
        assert value == "hello"
        redis_client.delete("test:integration")

    def test_ttl(self, redis_client):
        redis_client.set("test:ttl", "value", ex=60)
        ttl = redis_client.ttl("test:ttl")
        assert 0 < ttl <= 60
        redis_client.delete("test:ttl")

    def test_maxmemory_policy(self, redis_client):
        config = redis_client.config_get("maxmemory-policy")
        assert config["maxmemory-policy"] == "allkeys-lru"


class TestAdminer:
    """Test Adminer web interface"""

    def test_adminer_accessible(self):
        response = requests.get("http://localhost:8080")
        assert response.status_code == 200

    def test_adminer_returns_html(self):
        response = requests.get("http://localhost:8080")
        assert "text/html" in response.headers.get("Content-Type", "")


class TestDataPersistence:
    """Test data persistence"""

    @pytest.mark.timeout(60)
    def test_postgres_data_persists(self, postgres_cursor):
        test_key = "test_persistence"
        test_value = "test_value_123"

        postgres_cursor.execute("""
            INSERT INTO config.settings (key, value, description)
            VALUES (%s, %s, 'Test persistence')
            ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value
        """, (test_key, test_value))
        postgres_cursor.connection.commit()

        postgres_cursor.execute(
            "SELECT value FROM config.settings WHERE key = %s",
            (test_key,)
        )
        result = postgres_cursor.fetchone()
        assert result is not None
        assert result[0] == test_value

        postgres_cursor.execute(
            "DELETE FROM config.settings WHERE key = %s",
            (test_key,)
        )
        postgres_cursor.connection.commit()


class TestDockerResources:
    """Test Docker volumes and networks"""

    def test_postgres_volume_exists(self):
        result = subprocess.run(
            ["docker", "volume", "ls", "--format", "{{.Name}}"],
            capture_output=True, text=True,
        )
        assert "currency_postgres_data" in result.stdout

    def test_clickhouse_volume_exists(self):
        result = subprocess.run(
            ["docker", "volume", "ls", "--format", "{{.Name}}"],
            capture_output=True, text=True,
        )
        assert "currency_clickhouse_data" in result.stdout

    def test_rabbitmq_volume_exists(self):
        result = subprocess.run(
            ["docker", "volume", "ls", "--format", "{{.Name}}"],
            capture_output=True, text=True,
        )
        assert "currency_rabbitmq_data" in result.stdout

    def test_redis_volume_exists(self):
        result = subprocess.run(
            ["docker", "volume", "ls", "--format", "{{.Name}}"],
            capture_output=True, text=True,
        )
        assert "currency_redis_data" in result.stdout

    def test_backend_network_exists(self):
        result = subprocess.run(
            ["docker", "network", "ls", "--format", "{{.Name}}"],
            capture_output=True, text=True,
        )
        assert "currency_backend" in result.stdout
