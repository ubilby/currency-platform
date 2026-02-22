.PHONY: help up down build rebuild logs ps restart clean db-init health \
        test test-python test-all smoke check-env \
        logs-postgres logs-clickhouse logs-rabbitmq logs-redis logs-ingestion logs-worker

# Colors
GREEN  := \033[0;32m
YELLOW := \033[0;33m
RED    := \033[0;31m
NC     := \033[0m

# Docker Compose command with project files
DC := docker compose -f docker/docker-compose.yml --env-file .env

help: ## Show available commands
	@echo "$(GREEN)Currency Platform - Available Commands:$(NC)"
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | \
		awk 'BEGIN {FS = ":.*?## "}; {printf "  $(YELLOW)%-18s$(NC) %s\n", $$1, $$2}'

check-env: ## Check if .env file exists, create from example if missing
	@if [ ! -f .env ]; then \
		echo "$(YELLOW).env file not found! Copying from .env.example...$(NC)"; \
		cp .env.example .env; \
		echo "$(GREEN)Created .env — review and edit before running$(NC)"; \
	fi

build: check-env ## Build ingestion and worker Docker images
	@echo "$(GREEN)Building service images...$(NC)"
	$(DC) build ingestion worker
	@echo "$(GREEN)Build complete!$(NC)"

up: check-env ## Start all services (infra only, without building app services)
	@echo "$(GREEN)Starting Currency Platform...$(NC)"
	$(DC) up -d
	@echo "$(GREEN)Services started! Check status with 'make ps' or 'make health'$(NC)"

up-infra: check-env ## Start infrastructure only (postgres, clickhouse, rabbitmq, redis, adminer)
	@echo "$(GREEN)Starting infrastructure services...$(NC)"
	$(DC) up -d postgres clickhouse rabbitmq redis adminer
	@echo "$(GREEN)Infrastructure started!$(NC)"

up-app: check-env ## Start app services only (ingestion + worker), requires infra running
	@echo "$(GREEN)Starting application services...$(NC)"
	$(DC) up -d ingestion worker
	@echo "$(GREEN)Application services started!$(NC)"

down: ## Stop all services
	@echo "$(YELLOW)Stopping services...$(NC)"
	$(DC) down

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

ps: ## Show container status
	@echo "$(GREEN)Services Status:$(NC)"
	@$(DC) ps

health: ## Check health of all services
	@echo "$(GREEN)Checking services health...$(NC)"
	@docker ps --filter "name=currency_" --format "table {{.Names}}\t{{.Status}}\t{{.Ports}}"

restart: down up ## Restart all services

rebuild: ## Rebuild and restart app services (ingestion + worker)
	@echo "$(GREEN)Rebuilding application services...$(NC)"
	$(DC) build ingestion worker
	$(DC) up -d --force-recreate ingestion worker
	@echo "$(GREEN)Rebuild complete!$(NC)"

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

test: ## Run bash smoke tests (infra only)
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