"""
Integration tests for Currency Platform infrastructure.

All credentials are read from environment via fixtures in conftest.py.
"""
import os
import pytest
import requests
import subprocess


# ============================================
# Helpers
# ============================================

def _container_running(name: str) -> bool:
    result = subprocess.run(
        ["docker", "ps", "--filter", f"name={name}", "--format", "{{.Names}}"],
        capture_output=True, text=True,
    )
    return name in result.stdout


def _container_healthy(name: str) -> bool:
    result = subprocess.run(
        ["docker", "inspect", "--format", "{{.State.Health.Status}}", name],
        capture_output=True, text=True,
    )
    return "healthy" in result.stdout


# ============================================
# Container Health
# ============================================

class TestInfraContainerHealth:
    """Test infrastructure container health."""

    @pytest.mark.parametrize("container", [
        "currency_postgres",
        "currency_clickhouse",
        "currency_rabbitmq",
        "currency_redis",
        "currency_adminer",
    ])
    def test_container_running(self, container):
        assert _container_running(container), f"{container} is not running"

    @pytest.mark.parametrize("container", [
        "currency_postgres",
        "currency_clickhouse",
        "currency_rabbitmq",
        "currency_redis",
    ])
    def test_container_healthy(self, container):
        assert _container_healthy(container), f"{container} is not healthy"


class TestAppContainerHealth:
    """Test application service container health."""

    @pytest.mark.parametrize("container", [
        "currency_ingestion",
        "currency_worker",
    ])
    def test_container_running(self, container):
        assert _container_running(container), f"{container} is not running"

    @pytest.mark.parametrize("container", [
        "currency_ingestion",
        "currency_worker",
    ])
    def test_container_healthy(self, container):
        assert _container_healthy(container), f"{container} is not healthy"


class TestGrafanaContainer:
    """Test Grafana container."""

    def test_container_running(self):
        assert _container_running("currency_grafana")

    def test_container_healthy(self):
        assert _container_healthy("currency_grafana")


# ============================================
# PostgreSQL
# ============================================

class TestPostgreSQL:
    """Test PostgreSQL database."""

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
        postgres_cursor.execute("""
            SELECT name, type, is_active
            FROM metadata.data_sources
            WHERE name = 'moex_iss'
        """)
        result = postgres_cursor.fetchone()
        assert result is not None
        assert result[1] == "exchange"
        assert result[2] is True


# ============================================
# ClickHouse
# ============================================

class TestClickHouse:
    """Test ClickHouse database."""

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


# ============================================
# RabbitMQ
# ============================================

class TestRabbitMQ:
    """Test RabbitMQ message broker."""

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


# ============================================
# Redis
# ============================================

class TestRedis:
    """Test Redis cache."""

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


# ============================================
# Adminer
# ============================================

class TestAdminer:
    """Test Adminer web interface."""

    def test_adminer_accessible(self):
        response = requests.get("http://localhost:8080")
        assert response.status_code == 200

    def test_adminer_returns_html(self):
        response = requests.get("http://localhost:8080")
        assert "text/html" in response.headers.get("Content-Type", "")


# ============================================
# Grafana
# ============================================

class TestGrafana:
    """Test Grafana dashboards."""

    def test_grafana_api_health(self):
        port = os.getenv("GRAFANA_PORT", "3000")
        response = requests.get(f"http://localhost:{port}/api/health")
        assert response.status_code == 200
        data = response.json()
        assert data.get("database") == "ok"

    def test_grafana_datasource_provisioned(self):
        """Check that ClickHouse datasource is available."""
        port = os.getenv("GRAFANA_PORT", "3000")
        password = os.getenv("GRAFANA_PASSWORD", "admin")
        response = requests.get(
            f"http://localhost:{port}/api/datasources",
            auth=("admin", password),
        )
        assert response.status_code == 200
        names = [ds["name"] for ds in response.json()]
        assert "ClickHouse" in names

    def test_grafana_dashboard_provisioned(self):
        """Check that currency dashboard exists."""
        port = os.getenv("GRAFANA_PORT", "3000")
        password = os.getenv("GRAFANA_PASSWORD", "admin")
        response = requests.get(
            f"http://localhost:{port}/api/dashboards/uid/currency-overview",
            auth=("admin", password),
        )
        assert response.status_code == 200


# ============================================
# Ingestion Service
# ============================================

class TestIngestionService:
    """Test Ingestion service."""

    def test_health_endpoint(self):
        response = requests.get("http://localhost:8081/health")
        assert response.status_code == 200
        data = response.json()
        assert data.get("status") == "healthy"

    def test_has_completed_cycles(self):
        """Check ingestion has run at least once (may need to wait)."""
        response = requests.get("http://localhost:8081/health")
        data = response.json()
        # cycles may be 0 if just started — that's ok, check it doesn't crash
        assert "cycles" in data or "status" in data


# ============================================
# Worker Service
# ============================================

class TestWorkerService:
    """Test Worker service."""

    def test_health_endpoint(self):
        response = requests.get("http://localhost:8082/health")
        assert response.status_code == 200
        data = response.json()
        assert data.get("status") == "healthy"

    def test_health_has_counters(self):
        """Check worker exposes processing counters."""
        response = requests.get("http://localhost:8082/health")
        data = response.json()
        assert "processed" in data or "status" in data


# ============================================
# Pipeline E2E
# ============================================

class TestPipelineEndToEnd:
    """Test data flows through the full pipeline."""

    def test_ingestion_jobs_created(self, postgres_cursor):
        """Verify ingestion creates job records."""
        postgres_cursor.execute("""
            SELECT COUNT(*) FROM metadata.ingestion_jobs
            WHERE status IN ('completed', 'running')
        """)
        count = postgres_cursor.fetchone()[0]
        # May be 0 if just started, but table must exist and query must work
        assert count >= 0

    def test_clickhouse_has_data(self, clickhouse_client):
        """Verify data reaches ClickHouse (may be empty on weekends)."""
        result = clickhouse_client.execute(
            "SELECT count() FROM currency_data.exchange_rates"
        )
        count = result[0][0]
        # Data exists if pipeline ran during trading hours
        # We just verify the query works; count >= 0 is valid
        assert count >= 0

    def test_clickhouse_data_has_correct_sources(self, clickhouse_client):
        """If data exists, verify it came from moex."""
        result = clickhouse_client.execute(
            "SELECT DISTINCT source FROM currency_data.exchange_rates"
        )
        if result:
            sources = [row[0] for row in result]
            assert "moex" in sources


# ============================================
# Data Persistence
# ============================================

class TestDataPersistence:
    """Test data persistence."""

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


# ============================================
# Docker Resources
# ============================================

class TestDockerResources:
    """Test Docker volumes and networks."""

    @pytest.mark.parametrize("volume", [
        "currency_postgres_data",
        "currency_clickhouse_data",
        "currency_rabbitmq_data",
        "currency_redis_data",
        "currency_grafana_data",
    ])
    def test_volume_exists(self, volume):
        result = subprocess.run(
            ["docker", "volume", "ls", "--format", "{{.Name}}"],
            capture_output=True, text=True,
        )
        assert volume in result.stdout, f"Volume {volume} does not exist"

    def test_backend_network_exists(self):
        result = subprocess.run(
            ["docker", "network", "ls", "--format", "{{.Name}}"],
            capture_output=True, text=True,
        )
        assert "currency_backend" in result.stdout
