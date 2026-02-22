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
# Test 1: Check if containers are running
# ============================================
print_test "Checking if all containers are running..."

CONTAINERS=("currency_postgres" "currency_clickhouse" "currency_rabbitmq" "currency_redis" "currency_adminer")
for container in "${CONTAINERS[@]}"; do
    if docker ps --format '{{.Names}}' | grep -q "^${container}$"; then
        pass "Container ${container} is running"
    else
        fail "Container ${container} is NOT running"
    fi
done

# ============================================
# Test 2: Check container health status
# ============================================
print_test "Checking container health status..."

for container in "${CONTAINERS[@]}"; do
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
# Test 3: PostgreSQL connectivity
# ============================================
print_test "Testing PostgreSQL connectivity..."

if docker exec currency_postgres pg_isready -U "${POSTGRES_USER:-currency_user}" -d "${POSTGRES_DB:-currency_platform}" > /dev/null 2>&1; then
    pass "PostgreSQL is accepting connections"
else
    fail "PostgreSQL is NOT accepting connections"
fi

# ============================================
# Test 4: PostgreSQL schemas
# ============================================
print_test "Checking PostgreSQL schemas..."

SCHEMAS=$(docker exec currency_postgres psql -U "${POSTGRES_USER:-currency_user}" -d "${POSTGRES_DB:-currency_platform}" -t -c "SELECT schema_name FROM information_schema.schemata WHERE schema_name IN ('metadata', 'config');" 2>/dev/null | tr -d '[:space:]')

if [[ "$SCHEMAS" == *"metadata"* ]] && [[ "$SCHEMAS" == *"config"* ]]; then
    pass "PostgreSQL schemas (metadata, config) exist"
else
    fail "PostgreSQL schemas are missing. Found: ${SCHEMAS}"
fi

# ============================================
# Test 5: PostgreSQL tables
# ============================================
print_test "Checking PostgreSQL tables..."

TABLES=$(docker exec currency_postgres psql -U "${POSTGRES_USER:-currency_user}" -d "${POSTGRES_DB:-currency_platform}" -t -c "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema IN ('metadata', 'config');" 2>/dev/null | tr -d '[:space:]')

if [ "$TABLES" -ge "4" ]; then
    pass "PostgreSQL has ${TABLES} tables in metadata/config schemas"
else
    fail "PostgreSQL expected 4+ tables, found: ${TABLES}"
fi

# ============================================
# Test 6: ClickHouse connectivity (HTTP)
# ============================================
print_test "Testing ClickHouse HTTP connectivity..."

if curl -s http://localhost:8123/ping | grep -q "Ok"; then
    pass "ClickHouse HTTP API is responding"
else
    fail "ClickHouse HTTP API is NOT responding"
fi

# ============================================
# Test 7: ClickHouse connectivity (Native)
# ============================================
print_test "Testing ClickHouse native protocol..."

if docker exec currency_clickhouse clickhouse-client --query "SELECT 1" > /dev/null 2>&1; then
    pass "ClickHouse native protocol is working"
else
    fail "ClickHouse native protocol is NOT working"
fi

# ============================================
# Test 8: ClickHouse database
# ============================================
print_test "Checking ClickHouse database..."

if docker exec currency_clickhouse clickhouse-client --query "SHOW DATABASES" 2>/dev/null | grep -q "currency_data"; then
    pass "ClickHouse database 'currency_data' exists"
else
    fail "ClickHouse database 'currency_data' does NOT exist"
fi

# ============================================
# Test 9: ClickHouse tables
# ============================================
print_test "Checking ClickHouse tables..."

TABLES_COUNT=$(docker exec currency_clickhouse clickhouse-client --query "SELECT count() FROM system.tables WHERE database='currency_data'" 2>/dev/null)

if [ "$TABLES_COUNT" -ge "3" ]; then
    pass "ClickHouse has ${TABLES_COUNT} tables in currency_data"
else
    fail "ClickHouse expected 3+ tables, found: ${TABLES_COUNT}"
fi

# ============================================
# Test 10: RabbitMQ connectivity
# ============================================
print_test "Testing RabbitMQ connectivity..."

if docker exec currency_rabbitmq rabbitmq-diagnostics -q ping > /dev/null 2>&1; then
    pass "RabbitMQ is responding to ping"
else
    fail "RabbitMQ is NOT responding"
fi

# ============================================
# Test 11: RabbitMQ Management API
# ============================================
print_test "Testing RabbitMQ Management API..."

HTTP_CODE=$(curl -s -o /dev/null -w "%{http_code}" -u "${RABBITMQ_USER}:${RABBITMQ_PASS}" http://localhost:15672/api/overview)

if [ "$HTTP_CODE" = "200" ]; then
    pass "RabbitMQ Management API is accessible (HTTP 200)"
else
    fail "RabbitMQ Management API returned HTTP ${HTTP_CODE}"
fi

# ============================================
# Test 12: RabbitMQ exchanges and queues
# ============================================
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
# Test 13: Redis connectivity
# ============================================
print_test "Testing Redis connectivity..."

REDIS_PONG=$(docker exec currency_redis redis-cli -a "${REDIS_PASS}" ping 2>/dev/null)

if [ "$REDIS_PONG" = "PONG" ]; then
    pass "Redis is responding to PING"
else
    fail "Redis is NOT responding. Got: ${REDIS_PONG}"
fi

# ============================================
# Test 14: Redis read/write
# ============================================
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
# Test 15: Adminer accessibility
# ============================================
print_test "Testing Adminer web interface..."

HTTP_CODE=$(curl -s -o /dev/null -w "%{http_code}" http://localhost:8080)

if [ "$HTTP_CODE" = "200" ]; then
    pass "Adminer is accessible (HTTP 200)"
else
    fail "Adminer returned HTTP ${HTTP_CODE}"
fi

# ============================================
# Test 16: Docker volumes
# ============================================
print_test "Checking Docker volumes..."

VOLUMES=("currency_postgres_data" "currency_clickhouse_data" "currency_clickhouse_logs" "currency_rabbitmq_data" "currency_redis_data")
for volume in "${VOLUMES[@]}"; do
    if docker volume ls --format '{{.Name}}' | grep -q "^${volume}$"; then
        pass "Volume ${volume} exists"
    else
        fail "Volume ${volume} does NOT exist"
    fi
done

# ============================================
# Test 17: Docker network
# ============================================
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
