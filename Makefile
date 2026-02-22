.PHONY: help up down logs ps restart clean db-init health test test-python test-all smoke check-env

# Colors
GREEN  := \033[0;32m
YELLOW := \033[0;33m
NC     := \033[0m # No Color

help: ## Show available commands
	@echo "$(GREEN)Currency Platform - Available Commands:$(NC)"
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | \
		awk 'BEGIN {FS = ":.*?## "}; {printf "  $(YELLOW)%-15s$(NC) %s\n", $$1, $$2}'

up: ## Start all services
	@echo "$(GREEN)Starting Currency Platform...$(NC)"
	docker-compose -f docker/docker-compose.yml --env-file .env up -d
	@echo "$(GREEN)Services started! Check with 'make ps'$(NC)"

down: ## Stop all services
	@echo "$(YELLOW)Stopping services...$(NC)"
	docker-compose -f docker/docker-compose.yml --env-file .env down

logs: ## Show logs from all services
	docker-compose -f docker/docker-compose.yml --env-file .env logs -f

logs-%: ## Show logs for specific service (e.g.: make logs-postgres)
	docker-compose -f docker/docker-compose.yml --env-file .env logs -f $*

ps: ## Show container status
	@echo "$(GREEN)Services Status:$(NC)"
	@docker-compose -f docker/docker-compose.yml --env-file .env ps

restart: down up ## Restart all services

health: ## Check health of all services
	@echo "$(GREEN)Checking services health...$(NC)"
	@docker ps --filter "name=currency_*" --format "table {{.Names}}\t{{.Status}}\t{{.Ports}}"

db-init: ## Reinitialize DB (DELETES DATA!)
	@echo "$(YELLOW)WARNING: This will delete all data!$(NC)"
	@read -p "Are you sure? [y/N] " -n 1 -r; \
	echo; \
	if [[ $$REPLY =~ ^[Yy]$$ ]]; then \
		$(MAKE) down; \
		docker volume rm currency_postgres_data currency_clickhouse_data || true; \
		$(MAKE) up; \
		echo "$(GREEN)Database reinitialized!$(NC)"; \
	fi

clean: ## Remove all containers and volumes (CAUTION!)
	@echo "$(YELLOW)WARNING: This will delete ALL data and containers!$(NC)"
	@read -p "Are you sure? [y/N] " -n 1 -r; \
	echo; \
	if [[ $$REPLY =~ ^[Yy]$$ ]]; then \
		docker-compose -f docker/docker-compose.yml --env-file .env down -v; \
		echo "$(GREEN)All cleaned up!$(NC)"; \
	fi

test: ## Run smoke tests
	@echo "$(GREEN)Running smoke tests...$(NC)"
	@bash scripts/smoke-test.sh

test-python: ## Run Python integration tests
	@echo "$(GREEN)Running Python integration tests...$(NC)"
	@cd tests && pytest -v integration/

test-all: test test-python ## Run all tests

smoke: test ## Alias for smoke tests

check-env: ## Check if .env file exists
	@if [ ! -f .env ]; then \
		echo "$(YELLOW).env file not found! Copying from .env.example...$(NC)"; \
		cp .env.example .env; \
		echo "$(GREEN)Please edit .env file with your settings$(NC)"; \
	fi
