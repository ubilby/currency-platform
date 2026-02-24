.PHONY: help up down build rebuild logs ps restart clean db-init health \
        test test-python test-all smoke check-env test-services \
        up-infra up-app down-airflow logs-airflow airflow-shell \
        logs-postgres logs-clickhouse logs-rabbitmq logs-redis logs-ingestion logs-worker

# Colors
GREEN  := \033[0;32m
YELLOW := \033[0;33m
RED    := \033[0;31m
NC     := \033[0m

# Single compose command — always includes both files
DC := docker compose -f docker/docker-compose.yml -f docker/airflow/docker-compose.airflow.yml --env-file .env

help: ## Show available commands
	@echo "$(GREEN)Currency Platform - Available Commands:$(NC)"
	@echo ""
	@echo "$(YELLOW)Startup:$(NC)"
	@echo "  $(GREEN)up                $(NC) Start entire platform (infra + app + airflow)"
	@echo "  $(GREEN)down              $(NC) Stop everything"
	@echo "  $(GREEN)restart           $(NC) Restart everything"
	@echo "  $(GREEN)up-infra          $(NC) Start infrastructure only"
	@echo "  $(GREEN)up-app            $(NC) Start ingestion + worker only"
	@echo "  $(GREEN)build             $(NC) Build all service images"
	@echo "  $(GREEN)rebuild           $(NC) Rebuild and restart app services"
	@echo ""
	@echo "$(YELLOW)Airflow:$(NC)"
	@echo "  $(GREEN)logs-airflow      $(NC) Follow Airflow logs"
	@echo "  $(GREEN)airflow-shell     $(NC) Open Airflow CLI shell"
	@echo ""
	@echo "$(YELLOW)Monitoring:$(NC)"
	@echo "  $(GREEN)ps                $(NC) Show container status"
	@echo "  $(GREEN)health            $(NC) Check health of all services"
	@echo "  $(GREEN)logs              $(NC) Follow all logs"
	@echo "  $(GREEN)test-services     $(NC) Check ingestion & worker health"
	@echo ""
	@echo "$(YELLOW)Testing:$(NC)"
	@echo "  $(GREEN)test              $(NC) Run smoke tests"
	@echo "  $(GREEN)test-python       $(NC) Run Python integration tests"
	@echo "  $(GREEN)test-all          $(NC) Run all tests"
	@echo ""
	@echo "$(YELLOW)Maintenance:$(NC)"
	@echo "  $(GREEN)db-init           $(NC) Reinitialize databases (DELETES DATA!)"
	@echo "  $(GREEN)clean             $(NC) Remove everything (DESTRUCTIVE!)"
	@echo "  $(GREEN)check-env         $(NC) Verify .env exists"
	@echo ""
	@echo "$(YELLOW)Service logs:$(NC)  make logs-{postgres|clickhouse|rabbitmq|redis|ingestion|worker|airflow}"

# ============================================
# Environment
# ============================================

check-env: ## Check if .env file exists, create from example if missing
	@if [ ! -f .env ]; then \
		echo "$(YELLOW).env file not found! Copying from .env.example...$(NC)"; \
		cp .env.example .env; \
		echo "$(GREEN)Created .env — review and edit before running$(NC)"; \
	fi

# ============================================
# Startup & Shutdown
# ============================================

build: check-env ## Build all service images (ingestion, worker, airflow)
	@echo "$(GREEN)Building service images...$(NC)"
	$(DC) build ingestion worker airflow-init
	@echo "$(GREEN)Build complete!$(NC)"

up: check-env ## Start entire platform with one command
	@echo "$(GREEN)Starting Currency Platform...$(NC)"
	$(DC) up -d --build
	@echo ""
	@echo "$(GREEN)All services starting! Startup order:$(NC)"
	@echo "  1. postgres, clickhouse, rabbitmq, redis  (infra)"
	@echo "  2. airflow-postgres                       (airflow db)"
	@echo "  3. airflow-init                           (db migration)"
	@echo "  4. ingestion, worker, grafana, adminer    (app)"
	@echo "  5. airflow-webserver, airflow-scheduler   (orchestration)"
	@echo ""
	@echo "$(YELLOW)First start takes ~60s for Airflow init.$(NC)"
	@echo "Run $(GREEN)make ps$(NC) to check progress."
	@echo ""
	@echo "$(GREEN)Access points:$(NC)"
	@echo "  Grafana:    http://localhost:$${GRAFANA_PORT:-3000}   (admin / $${GRAFANA_PASSWORD:-admin})"
	@echo "  Airflow:    http://localhost:$${AIRFLOW_PORT:-8085}   (admin / admin)"
	@echo "  RabbitMQ:   http://localhost:$${RABBITMQ_MANAGEMENT_PORT:-15672}"
	@echo "  Adminer:    http://localhost:$${ADMINER_PORT:-8080}"

up-infra: check-env ## Start infrastructure only (postgres, clickhouse, rabbitmq, redis, adminer)
	@echo "$(GREEN)Starting infrastructure services...$(NC)"
	$(DC) up -d postgres clickhouse rabbitmq redis adminer
	@echo "$(GREEN)Infrastructure started!$(NC)"

up-app: check-env ## Start app services only (ingestion + worker), requires infra running
	@echo "$(GREEN)Starting application services...$(NC)"
	$(DC) up -d --build ingestion worker
	@echo "$(GREEN)Application services started!$(NC)"

down: ## Stop everything
	@echo "$(YELLOW)Stopping all services...$(NC)"
	$(DC) down
	@echo "$(GREEN)All stopped.$(NC)"

restart: down up ## Restart everything

rebuild: ## Rebuild and restart app services (ingestion + worker)
	@echo "$(GREEN)Rebuilding application services...$(NC)"
	$(DC) build ingestion worker
	$(DC) up -d --force-recreate ingestion worker
	@echo "$(GREEN)Rebuild complete!$(NC)"

# ============================================
# Airflow
# ============================================

logs-airflow: ## Follow Airflow scheduler + webserver logs
	$(DC) logs -f airflow-scheduler airflow-webserver

airflow-shell: ## Open Airflow CLI shell
	@echo "$(GREEN)Opening Airflow shell...$(NC)"
	@echo "  Try: airflow dags list"
	@echo "  Try: airflow dags backfill backfill_moex --start-date 2026-02-01 --end-date 2026-02-22"
	$(DC) exec airflow-scheduler bash

# ============================================
# Monitoring
# ============================================

logs: ## Follow logs from all services
	$(DC) logs -f

logs-postgres: ## Follow PostgreSQL logs
	$(DC) logs -f postgres

logs-clickhouse: ## Follow ClickHouse logs
	$(DC) logs -f clickhouse

logs-rabbitmq: ## Follow RabbitMQ logs
	$(DC) logs -f rabbitmq

logs-redis: ## Follow Redis logs
	$(DC) logs -f redis

logs-ingestion: ## Follow ingestion service logs
	$(DC) logs -f ingestion

logs-worker: ## Follow worker service logs
	$(DC) logs -f worker

logs-%: ## Follow logs for any service (e.g.: make logs-postgres)
	$(DC) logs -f $*

ps: ## Show all container status
	@echo "$(GREEN)Services Status:$(NC)"
	@docker ps --filter "name=currency_" --format "table {{.Names}}\t{{.Status}}\t{{.Ports}}" | (head -1; sort)

health: ## Check health of all services
	@echo "$(GREEN)Checking services health...$(NC)"
	@docker ps --filter "name=currency_" --format "table {{.Names}}\t{{.Status}}\t{{.Ports}}" | (head -1; sort)

# ============================================
# Testing
# ============================================

test: ## Run bash smoke tests
	@echo "$(GREEN)Running smoke tests...$(NC)"
	@bash scripts/smoke-test.sh

test-python: ## Run Python integration tests
	@echo "$(GREEN)Running Python integration tests...$(NC)"
	@cd tests && pip install -q -r requirements.txt && pytest -v integration/

test-services: ## Run service health checks (ingestion + worker)
	@echo "$(GREEN)Checking application service health...$(NC)"
	@echo "Ingestion health:"
	@curl -s http://localhost:8081/health | python3 -m json.tool || echo "$(RED)Ingestion not responding$(NC)"
	@echo ""
	@echo "Worker health:"
	@curl -s http://localhost:8082/health | python3 -m json.tool || echo "$(RED)Worker not responding$(NC)"

test-all: test test-python ## Run all tests (smoke + Python integration)

smoke: test ## Alias for smoke tests

# ============================================
# Maintenance
# ============================================

db-init: ## Reinitialize databases only (DELETES DATA!)
	@echo "$(RED)WARNING: This will delete all database data!$(NC)"
	@read -p "Are you sure? [y/N] " -n 1 -r; \
	echo; \
	if [[ $$REPLY =~ ^[Yy]$$ ]]; then \
		$(DC) stop postgres clickhouse; \
		docker volume rm currency_postgres_data currency_clickhouse_data || true; \
		$(DC) up -d postgres clickhouse; \
		echo "$(GREEN)Databases reinitialized!$(NC)"; \
	fi

clean: ## Remove all containers and volumes (CAUTION: ALL DATA LOST!)
	@echo "$(RED)WARNING: This will delete ALL data, containers, and volumes!$(NC)"
	@read -p "Are you sure? [y/N] " -n 1 -r; \
	echo; \
	if [[ $$REPLY =~ ^[Yy]$$ ]]; then \
		$(DC) down -v --remove-orphans; \
		docker rmi currency_ingestion:latest currency_worker:latest 2>/dev/null || true; \
		echo "$(GREEN)All cleaned up!$(NC)"; \
	fi
