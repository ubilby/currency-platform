# Currency Data Platform

> Production-grade platform for collecting and analyzing currency exchange rates with event-driven architecture

[![MIT License](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Docker](https://img.shields.io/badge/docker-compose-2496ED.svg)](https://www.docker.com/)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-336791.svg)](https://www.postgresql.org/)
[![ClickHouse](https://img.shields.io/badge/ClickHouse-24-FFCC01.svg)](https://clickhouse.com/)
[![Python](https://img.shields.io/badge/Python-3.12-3776AB.svg)](https://www.python.org/)

## Project Status

**Month 1: Infrastructure Foundation** ✅ Complete  
**Month 2: Data Ingestion Pipeline** ✅ Complete

## Architecture

```
                          ┌─────────────────────────────────────────────────────────┐
                          │                   Docker Network                        │
                          │                                                         │
  MOEX ISS API ──HTTP──▶  │  ┌──────────┐    ┌──────────┐    ┌──────────────────┐  │
  (currency rates)        │  │ Ingestion │───▶│ RabbitMQ │───▶│     Worker       │  │
                          │  │ Service   │    │ (Queue)  │    │ (Consumer)       │  │
                          │  └─────┬─────┘    └──────────┘    └────────┬─────────┘  │
                          │        │                                   │            │
                          │        │ pairs/jobs                  rates │            │
                          │        ▼                                   ▼            │
                          │  ┌──────────┐    ┌───────┐    ┌──────────────────┐     │
                          │  │PostgreSQL│    │ Redis │    │   ClickHouse     │     │
                          │  │(metadata)│    │(dedup)│    │  (time-series)   │     │
                          │  └──────────┘    └───────┘    └────────┬─────────┘     │
                          │                                        │               │
                          │  ┌──────────┐              ┌───────────┘               │
                          │  │ Adminer  │              │                            │
                          │  │ (DB UI)  │              ▼                            │
                          │  └──────────┘        ┌──────────┐                      │
                          │                      │ Grafana  │                      │
                          │                      │(dashboards)                     │
                          └──────────────────────┴──────────┴──────────────────────┘
```

### Data Pipeline

1. **Ingestion Service** polls MOEX ISS API every 60s for active currency pairs
2. Rate messages are published to **RabbitMQ** (`currency.exchange` → `currency.rates.ingest`)
3. **Worker Service** consumes messages, validates data, checks duplicates via **Redis**, writes to **ClickHouse**
4. Failed messages go to dead-letter queue (`currency.rates.failed`) for analysis
5. Job metadata is tracked in **PostgreSQL** (`metadata.ingestion_jobs`)
6. **Grafana** visualizes rates and pipeline health from ClickHouse

### Technology Stack

| Component | Technology | Purpose |
|-----------|-----------|---------|
| Metadata store | PostgreSQL 16 | Currency pairs, data sources, job tracking |
| Time-series store | ClickHouse 24 | Exchange rates (partitioned by month, TTL 365d) |
| Message broker | RabbitMQ 3.13 | Event-driven pipeline with DLQ |
| Cache / dedup | Redis 7 | Idempotency checks (1h TTL) |
| Ingestion | Python 3.12 | MOEX ISS API client, scheduler |
| Worker | Python 3.12 | Queue consumer, validator, CH writer |
| Dashboards | Grafana 11 | Rate visualization, pipeline metrics |
| DB admin | Adminer | Web UI for PostgreSQL |

## Quick Start

### Prerequisites

- Docker Desktop (with Docker Compose)
- Make (comes with macOS/Linux)
- 4GB+ RAM available

### Installation

```bash
# 1. Clone repository
git clone https://github.com/YOUR_USERNAME/currency-platform.git
cd currency-platform

# 2. Setup environment
cp .env.example .env
# Edit .env with your settings (optional for development)

# 3. Start everything
make up

# 4. Check status
make health
```

### Access Points

| Service | URL | Credentials |
|---------|-----|-------------|
| Grafana | http://localhost:3000 | admin / `$GRAFANA_PASSWORD` |
| RabbitMQ Management | http://localhost:15672 | `$RABBITMQ_DEFAULT_USER` / `$RABBITMQ_DEFAULT_PASS` |
| Adminer | http://localhost:8080 | See `.env` for PostgreSQL creds |
| ClickHouse HTTP | http://localhost:8123/ping | — |
| Ingestion health | http://localhost:8081/health | — |
| Worker health | http://localhost:8082/health | — |

## Available Commands

```
Startup:
  make up              Start all services (build if needed)
  make down            Stop all services
  make restart         Restart all services
  make up-infra        Start infrastructure only
  make up-app          Start ingestion + worker only
  make build           Build service images
  make rebuild         Rebuild and restart app services

Monitoring:
  make ps              Show container status
  make health          Check health of all services
  make logs            Follow all logs
  make logs-ingestion  Follow ingestion service logs
  make logs-worker     Follow worker service logs
  make test-services   Check ingestion & worker health endpoints

Testing:
  make test            Run smoke tests
  make test-python     Run Python integration tests
  make test-all        Run all tests

Maintenance:
  make db-init         Reinitialize databases (DELETES DATA!)
  make clean           Remove everything (DESTRUCTIVE!)
  make check-env       Verify .env exists
```

## Database Schemas

### PostgreSQL — Metadata

**Schema: `metadata`**
- `data_sources` — External data source configurations (MOEX ISS seeded by default)
- `currency_pairs` — Active currency pair tracking (USD/RUB, EUR/RUB, CNY/RUB seeded)
- `ingestion_jobs` — Job execution history with status tracking

**Schema: `config`**
- `settings` — Platform configuration (key-value store)

### ClickHouse — Time-Series Data

**Database: `currency_data`**
- `exchange_rates` — Main table for currency rates (partitioned by month, TTL 365 days)
- `daily_rates_mv` — Materialized view with daily OHLC aggregation (TTL 730 days)
- `data_quality_metrics` — Pipeline quality metrics (TTL 90 days)

## Configuration

### Managing Currency Pairs

Pairs are configured in PostgreSQL. The ingestion service reads active pairs on each cycle.

```bash
# Connect to PostgreSQL
docker exec -it currency_postgres psql -U currency_user -d currency_platform

# View active pairs
SELECT base_currency, quote_currency, is_active FROM metadata.currency_pairs;

# Disable a pair
UPDATE metadata.currency_pairs SET is_active = false
WHERE base_currency = 'CNY' AND quote_currency = 'RUB';

# Add a new pair (picked up on next cycle)
INSERT INTO metadata.currency_pairs (base_currency, quote_currency)
VALUES ('EUR', 'USD');
```

Note: only pairs available on MOEX CETS board (USD/RUB, EUR/RUB, CNY/RUB) are fetched. Other pairs are silently skipped until additional data sources are added.

### Environment Variables

All configuration is in `.env`. See `.env.example` for the full list with descriptions.

Key variables:
- `INGESTION_INTERVAL_SECONDS` — how often to poll MOEX (default: 60)
- `LOG_LEVEL` — logging verbosity: DEBUG, INFO, WARNING, ERROR
- `GRAFANA_PASSWORD` — Grafana admin password

### RabbitMQ Definitions

Exchanges, queues, and bindings are pre-configured in `docker/rabbitmq/definitions.json`. This file also contains the RabbitMQ user password — if you change `RABBITMQ_DEFAULT_PASS` in `.env`, update `definitions.json` as well.

## Security Notes

**Development setup** — default passwords are in `.env.example`. Change all passwords before any non-local deployment.

**ClickHouse** uses the `default` user with an empty password (configured in `users.xml`). The `analytics` user has read-only access with a separate password.

**Secrets in code** — service configurations (`config.py`) require passwords from environment variables and will fail to start without them. No default passwords in application code.

## Resource Requirements

### Minimum (Development)
- RAM: 4GB available
- CPU: 2 cores
- Disk: 10GB free

### Docker Memory Limits
| Service | Limit | Reserved |
|---------|-------|----------|
| PostgreSQL | 512MB | 256MB |
| ClickHouse | 2GB | 1GB |
| RabbitMQ | 512MB | 256MB |
| Redis | 256MB | 128MB |
| Ingestion | 256MB | 128MB |
| Worker | 256MB | 128MB |
| Grafana | 256MB | 128MB |
| Adminer | 128MB | 64MB |

## Project Structure

```
currency-platform/
├── docker/
│   ├── docker-compose.yml          # All services
│   ├── postgres/
│   │   └── init.sql                # Schemas, tables, seed data
│   ├── clickhouse/
│   │   ├── init.sql                # Time-series tables, materialized views
│   │   ├── config.xml              # Server config (compression, logging)
│   │   └── users.xml               # User profiles and quotas
│   ├── rabbitmq/
│   │   ├── rabbitmq.conf           # Server config
│   │   └── definitions.json        # Exchanges, queues, bindings, user
│   └── grafana/
│       ├── dashboards/
│       │   └── currency.json       # Pre-built dashboard
│       └── provisioning/
│           ├── dashboards/         # Dashboard auto-provisioning
│           └── datasources/        # ClickHouse datasource
├── services/
│   ├── ingestion/                  # MOEX rate fetcher
│   │   ├── Dockerfile
│   │   ├── requirements.txt
│   │   └── src/
│   │       ├── config.py           # Pydantic settings
│   │       ├── moex_client.py      # MOEX ISS API client with retry
│   │       ├── publisher.py        # RabbitMQ publisher
│   │       ├── repository.py       # PostgreSQL metadata ops
│   │       ├── service.py          # Ingestion orchestrator
│   │       ├── health.py           # HTTP /health endpoint
│   │       └── main.py             # Entrypoint with APScheduler
│   └── worker/                     # Queue consumer → ClickHouse writer
│       ├── Dockerfile
│       ├── requirements.txt
│       └── src/
│           ├── config.py           # Pydantic settings
│           ├── consumer.py         # RabbitMQ consumer loop
│           ├── validator.py        # Rate validation (bounds, freshness)
│           ├── dedup.py            # Redis deduplication
│           ├── writer.py           # ClickHouse inserter
│           ├── health.py           # HTTP /health endpoint
│           └── main.py             # Entrypoint with auto-reconnect
├── tests/
│   ├── conftest.py                 # Pytest fixtures (all creds from env)
│   ├── requirements.txt
│   └── integration/
│       └── test_infrastructure.py  # Infra + pipeline tests
├── scripts/
│   └── smoke-test.sh               # Bash smoke tests
├── .env.example                    # Environment template
├── .gitignore
├── Makefile                        # Task automation
├── LICENSE
└── README.md
```

## Roadmap

### Month 1: Infrastructure Foundation ✅
- [x] Docker Compose with health checks
- [x] PostgreSQL with metadata schemas and seed data
- [x] ClickHouse with time-series tables and materialized views
- [x] RabbitMQ with pre-configured topology and DLQ
- [x] Redis with LRU eviction and AOF persistence
- [x] Adminer database UI
- [x] Smoke tests and integration tests

### Month 2: Data Ingestion Pipeline ✅
- [x] MOEX ISS API integration (bulk endpoint)
- [x] Ingestion service with APScheduler
- [x] Worker service with RabbitMQ consumer
- [x] Data validation (rate bounds, timestamp freshness)
- [x] Redis-based idempotency (deduplication)
- [x] Structured logging (structlog, JSON format)
- [x] Health check endpoints for all services
- [x] Grafana with ClickHouse datasource and dashboard

### Month 3: Orchestration & Backfill (Planned)
- [ ] Airflow/Prefect for DAG orchestration
- [ ] Historical data backfill from MOEX
- [ ] Alembic migrations for PostgreSQL
- [ ] Cross-rate calculation (EUR/USD from EUR/RUB ÷ USD/RUB)

### Month 4: Monitoring & Observability (Planned)
- [ ] Prometheus metrics from all services
- [ ] Grafana alerting (pipeline lag, missing data)
- [ ] Data quality dashboards
- [ ] Structured error tracking

### Month 5: Analytics API (Planned)
- [ ] FastAPI REST API over ClickHouse
- [ ] Rate endpoints (latest, historical, OHLC)
- [ ] Volatility and moving average calculations

### Month 6: Hardening & Second Source (Planned)
- [ ] ECB data source (demonstrates extensibility)
- [ ] CI/CD with GitHub Actions
- [ ] Documentation and ADRs
- [ ] Performance testing

## License

This project is licensed under the MIT License — see the [LICENSE](LICENSE) file for details.
