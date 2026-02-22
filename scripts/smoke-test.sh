#!/bin/bash
set -e

# Colors
GREEN='\033[0;32m'
RED='\033[0;31m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

# Load credentials from .env
if [ -f .env ]; then
    export $(grep -v '^#' .env | xargs)
fi

RABBITMQ_USER="${RABBITMQ_DEFAULT_USER:-currency_user}"
RABBITMQ_PASS="${RABBITMQ_DEFAULT_PASS}"
REDIS_PASS="${REDIS_PASSWORD}"

# Test counters
PASSED=0
FAILED=0

print_test() {
    echo -e "${YELLOW}[TEST]${NC} $1"
}

pass() {
    echo -e "${GREEN}✓ PASS${NC} $1"
    ((PASSED++)) || true
}

fail() {
    echo -e "${RED}✗ FAIL${NC} $1"
    ((FAILED++)) || true
}

echo "======================================"
echo "Currency Platform - Smoke Tests"
echo "======================================"
echo ""

# ============================================
# Section 1: Infrastructure containers
# ============================================
echo -e "${YELLOW}--- Infrastructure Containers ---${NC}"

INFRA_CONTAINERS=("currency_postgres" "currency_clickhouse" "currency_rabbitmq" "currency_redis" "currency_adminer")
for container in "${INFRA_CONTAINERS[@]}"; do
    if docker ps --format '{{.Names}}' | grep -q "^${container}$"; then
        pass "Container ${container} is running"
    else
        fail "Container ${container} is NOT running"
    fi
done

echo ""
echo -e "${YELLOW}--- Infrastructure Health ---${NC}"

for container in "${INFRA_CONTAINERS[@]}"; do
    HEALTH=$(docker inspect --format='{{.State.Health.Status}}' ${container} 2>/dev/null || echo "no-health-check")

    if [ "$HEALTH" = "healthy" ]; then
        pass "Container ${container} is healthy"
    elif [ "$HEALTH" = "no-health-check" ]; then
        fail "Container ${container} has no health check configured"
    else
        fail "Container ${container} health status: ${HEALTH}"
    fi
done

# ============================================
# Section 2: Application containers
# ============================================
echo ""
echo -e "${YELLOW}--- Application Containers ---${NC}"

APP_CONTAINERS=("currency_ingestion" "currency_worker")
for container in "${APP_CONTAINERS[@]}"; do
    if docker ps --format '{{.Names}}' | grep -q "^${container}$"; then
        pass "Container ${container} is running"
    else
        fail "Container ${container} is NOT running"
    fi
done

for container in "${APP_CONTAINERS[@]}"; do
    HEALTH=$(docker inspect --format='{{.State.Health.Status}}' ${container} 2>/dev/null || echo "no-health-check")

    if [ "$HEALTH" = "healthy" ]; then
        pass "Container ${container} is healthy"
    elif [ "$HEALTH" = "no-health-check" ]; then
        fail "Container ${container} has no health check"
    else
        fail "Container ${container} health status: ${HEALTH}"
    fi
done

# ============================================
# Section 3: Ingestion service health endpoint
# ============================================
echo ""
echo -e "${YELLOW}--- Ingestion Service ---${NC}"

print_test "Testing ingestion health endpoint..."

INGESTION_HEALTH=$(curl -s -o /dev/null -w "%{http_code}" http://localhost:8081/health 2>/dev/null)
if [ "$INGESTION_HEALTH" = "200" ]; then
    pass "Ingestion /health returns 200"
    CYCLES=$(curl -s http://localhost:8081/health 2>/dev/null | python3 -c "import sys,json; print(json.load(sys.stdin).get('cycles',0))" 2>/dev/null || echo "?")
    pass "Ingestion has completed ${CYCLES} cycle(s)"
else
    fail "Ingestion /health returned HTTP ${INGESTION_HEALTH}"
fi

# ============================================
# Section 4: Worker service health endpoint
# ============================================
echo ""
echo -e "${YELLOW}--- Worker Service ---${NC}"

print_test "Testing worker health endpoint..."

WORKER_HEALTH=$(curl -s -o /dev/null -w "%{http_code}" http://localhost:8082/health 2>/dev/null)
if [ "$WORKER_HEALTH" = "200" ]; then
    pass "Worker /health returns 200"
    PROCESSED=$(curl -s http://localhost:8082/health 2>/dev/null | python3 -c "import sys,json; print(json.load(sys.stdin).get('processed',0))" 2>/dev/null || echo "?")
    pass "Worker has processed ${PROCESSED} message(s)"
else
    fail "Worker /health returned HTTP ${WORKER_HEALTH}"
fi

# ============================================
# Section 5: PostgreSQL
# ============================================
echo ""
echo -e "${YELLOW}--- PostgreSQL ---${NC}"

print_test "Testing PostgreSQL connectivity..."

if docker exec currency_postgres pg_isready -U "${POSTGRES_USER:-currency_user}" -d "${POSTGRES_DB:-currency_platform}" > /dev/null 2>&1; then
    pass "PostgreSQL is accepting connections"
else
    fail "PostgreSQL is NOT accepting connections"
fi

print_test "Checking PostgreSQL schemas..."

SCHEMAS=$(docker exec currency_postgres psql -U "${POSTGRES_USER:-currency_user}" -d "${POSTGRES_DB:-currency_platform}" -t -c "SELECT schema_name FROM information_schema.schemata WHERE schema_name IN ('metadata', 'config');" 2>/dev/null | tr -d '[:space:]')

if [[ "$SCHEMAS" == *"metadata"* ]] && [[ "$SCHEMAS" == *"config"* ]]; then
    pass "PostgreSQL schemas (metadata, config) exist"
else
    fail "PostgreSQL schemas are missing. Found: ${SCHEMAS}"
fi

print_test "Checking PostgreSQL tables..."

TABLES=$(docker exec currency_postgres psql -U "${POSTGRES_USER:-currency_user}" -d "${POSTGRES_DB:-currency_platform}" -t -c "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema IN ('metadata', 'config');" 2>/dev/null | tr -d '[:space:]')

if [ "$TABLES" -ge "4" ]; then
    pass "PostgreSQL has ${TABLES} tables in metadata/config schemas"
else
    fail "PostgreSQL expected 4+ tables, found: ${TABLES}"
fi

# ============================================
# Section 6: ClickHouse
# ============================================
echo ""
echo -e "${YELLOW}--- ClickHouse ---${NC}"

print_test "Testing ClickHouse HTTP connectivity..."

if curl -s http://localhost:8123/ping | grep -q "Ok"; then
    pass "ClickHouse HTTP API is responding"
else
    fail "ClickHouse HTTP API is NOT responding"
fi

print_test "Testing ClickHouse native protocol..."

if docker exec currency_clickhouse clickhouse-client --query "SELECT 1" > /dev/null 2>&1; then
    pass "ClickHouse native protocol is working"
else
    fail "ClickHouse native protocol is NOT working"
fi

print_test "Checking ClickHouse database..."

if docker exec currency_clickhouse clickhouse-client --query "SHOW DATABASES" 2>/dev/null | grep -q "currency_data"; then
    pass "ClickHouse database 'currency_data' exists"
else
    fail "ClickHouse database 'currency_data' does NOT exist"
fi

print_test "Checking ClickHouse tables..."

TABLES_COUNT=$(docker exec currency_clickhouse clickhouse-client --query "SELECT count() FROM system.tables WHERE database='currency_data'" 2>/dev/null)

if [ "$TABLES_COUNT" -ge "3" ]; then
    pass "ClickHouse has ${TABLES_COUNT} tables in currency_data"
else
    fail "ClickHouse expected 3+ tables, found: ${TABLES_COUNT}"
fi

# ============================================
# Section 7: RabbitMQ
# ============================================
echo ""
echo -e "${YELLOW}--- RabbitMQ ---${NC}"

print_test "Testing RabbitMQ connectivity..."

if docker exec currency_rabbitmq rabbitmq-diagnostics -q ping > /dev/null 2>&1; then
    pass "RabbitMQ is responding to ping"
else
    fail "RabbitMQ is NOT responding"
fi

print_test "Testing RabbitMQ Management API..."

HTTP_CODE=$(curl -s -o /dev/null -w "%{http_code}" -u "${RABBITMQ_USER}:${RABBITMQ_PASS}" http://localhost:15672/api/overview)

if [ "$HTTP_CODE" = "200" ]; then
    pass "RabbitMQ Management API is accessible (HTTP 200)"
else
    fail "RabbitMQ Management API returned HTTP ${HTTP_CODE}"
fi

print_test "Checking RabbitMQ exchanges..."

EXCHANGES=$(curl -s -u "${RABBITMQ_USER}:${RABBITMQ_PASS}" http://localhost:15672/api/exchanges/%2F 2>/dev/null)

if echo "$EXCHANGES" | grep -q "currency.exchange"; then
    pass "RabbitMQ exchange 'currency.exchange' exists"
else
    fail "RabbitMQ exchange 'currency.exchange' does NOT exist"
fi

print_test "Checking RabbitMQ queues..."

QUEUES=$(curl -s -u "${RABBITMQ_USER}:${RABBITMQ_PASS}" http://localhost:15672/api/queues/%2F 2>/dev/null)

if echo "$QUEUES" | grep -q "currency.rates.ingest"; then
    pass "RabbitMQ queue 'currency.rates.ingest' exists"
else
    fail "RabbitMQ queue 'currency.rates.ingest' does NOT exist"
fi

if echo "$QUEUES" | grep -q "currency.rates.failed"; then
    pass "RabbitMQ queue 'currency.rates.failed' (DLQ) exists"
else
    fail "RabbitMQ queue 'currency.rates.failed' (DLQ) does NOT exist"
fi

# ============================================
# Section 8: Redis
# ============================================
echo ""
echo -e "${YELLOW}--- Redis ---${NC}"

print_test "Testing Redis connectivity..."

REDIS_PONG=$(docker exec currency_redis redis-cli -a "${REDIS_PASS}" ping 2>/dev/null)

if [ "$REDIS_PONG" = "PONG" ]; then
    pass "Redis is responding to PING"
else
    fail "Redis is NOT responding. Got: ${REDIS_PONG}"
fi

print_test "Testing Redis read/write..."

docker exec currency_redis redis-cli -a "${REDIS_PASS}" SET smoke_test "ok" > /dev/null 2>&1
REDIS_VALUE=$(docker exec currency_redis redis-cli -a "${REDIS_PASS}" GET smoke_test 2>/dev/null)
docker exec currency_redis redis-cli -a "${REDIS_PASS}" DEL smoke_test > /dev/null 2>&1

if [ "$REDIS_VALUE" = "ok" ]; then
    pass "Redis read/write works"
else
    fail "Redis read/write failed. Got: ${REDIS_VALUE}"
fi

# ============================================
# Section 9: Grafana
# ============================================
echo ""
echo -e "${YELLOW}--- Grafana ---${NC}"

print_test "Checking Grafana container..."

if docker ps --format '{{.Names}}' | grep -q "^currency_grafana$"; then
    pass "Container currency_grafana is running"
else
    fail "Container currency_grafana is NOT running"
fi

HEALTH=$(docker inspect --format='{{.State.Health.Status}}' currency_grafana 2>/dev/null || echo "not-found")
if [ "$HEALTH" = "healthy" ]; then
    pass "Container currency_grafana is healthy"
else
    fail "Container currency_grafana health status: ${HEALTH}"
fi

print_test "Testing Grafana API..."

GRAFANA_CODE=$(curl -s -o /dev/null -w "%{http_code}" http://localhost:${GRAFANA_PORT:-3000}/api/health)

if [ "$GRAFANA_CODE" = "200" ]; then
    pass "Grafana API is accessible (HTTP 200)"
else
    fail "Grafana API returned HTTP ${GRAFANA_CODE}"
fi

# ============================================
# Section 10: Adminer
# ============================================
echo ""
echo -e "${YELLOW}--- Adminer ---${NC}"

print_test "Testing Adminer web interface..."

HTTP_CODE=$(curl -s -o /dev/null -w "%{http_code}" http://localhost:8080)

if [ "$HTTP_CODE" = "200" ]; then
    pass "Adminer is accessible (HTTP 200)"
else
    fail "Adminer returned HTTP ${HTTP_CODE}"
fi

# ============================================
# Section 11: End-to-end pipeline check
# ============================================
echo ""
echo -e "${YELLOW}--- Pipeline E2E ---${NC}"

print_test "Checking if data exists in ClickHouse..."

ROW_COUNT=$(docker exec currency_clickhouse clickhouse-client --query "SELECT count() FROM currency_data.exchange_rates" 2>/dev/null || echo "0")

if [ "$ROW_COUNT" -gt "0" ]; then
    pass "ClickHouse has ${ROW_COUNT} exchange rate record(s)"

    LATEST=$(docker exec currency_clickhouse clickhouse-client --query "SELECT base_currency || '/' || quote_currency || ' = ' || toString(rate) || ' (' || toString(timestamp) || ')' FROM currency_data.exchange_rates ORDER BY ingestion_timestamp DESC LIMIT 3" 2>/dev/null)
    echo -e "      Latest records:"
    while IFS= read -r line; do
        echo -e "        $line"
    done <<< "$LATEST"
else
    fail "ClickHouse has 0 records — pipeline may not be running yet"
fi

# ============================================
# Section 12: Docker volumes and network
# ============================================
echo ""
echo -e "${YELLOW}--- Docker Resources ---${NC}"

print_test "Checking Docker volumes..."

VOLUMES=("currency_postgres_data" "currency_clickhouse_data" "currency_clickhouse_logs" "currency_rabbitmq_data" "currency_redis_data" "currency_grafana_data")
for volume in "${VOLUMES[@]}"; do
    if docker volume ls --format '{{.Name}}' | grep -q "^${volume}$"; then
        pass "Volume ${volume} exists"
    else
        fail "Volume ${volume} does NOT exist"
    fi
done

print_test "Checking Docker network..."

if docker network ls --format '{{.Name}}' | grep -q "^currency_backend$"; then
    pass "Network currency_backend exists"
else
    fail "Network currency_backend does NOT exist"
fi

# ============================================
# Summary
# ============================================
echo ""
echo "======================================"
echo "Test Summary"
echo "======================================"
echo -e "${GREEN}Passed: ${PASSED}${NC}"
echo -e "${RED}Failed: ${FAILED}${NC}"
echo ""

if [ $FAILED -eq 0 ]; then
    echo -e "${GREEN}✓ All tests passed!${NC}"
    exit 0
else
    echo -e "${RED}✗ Some tests failed!${NC}"
    exit 1
fi
