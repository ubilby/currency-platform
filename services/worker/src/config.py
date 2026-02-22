"""
Worker configuration from environment variables.
"""
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Worker settings loaded from environment variables."""

    # RabbitMQ
    rabbitmq_host: str = "rabbitmq"
    rabbitmq_port: int = 5672
    rabbitmq_default_user: str = "currency_user"
    rabbitmq_default_pass: str  # Required
    rabbitmq_queue: str = "currency.rates.ingest"
    rabbitmq_prefetch_count: int = 10

    # ClickHouse
    clickhouse_host: str = "clickhouse"
    clickhouse_native_port: int = 9000
    clickhouse_user: str = "default"
    clickhouse_password: str = ""
    clickhouse_db: str = "currency_data"

    # Redis (idempotency)
    redis_host: str = "redis"
    redis_port: int = 6379
    redis_password: str  # Required
    redis_dedup_ttl_seconds: int = 3600  # 1 hour dedup window

    # Health
    health_port: int = 8082

    # Logging
    log_level: str = "INFO"

    class Config:
        env_file = ".env"
        extra = "ignore"


settings = Settings()
