"""
Application configuration from environment variables.
"""
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    # PostgreSQL
    postgres_host: str = "postgres"
    postgres_port: int = 5432
    postgres_user: str = "currency_user"
    postgres_password: str  # Required — no default
    postgres_db: str = "currency_platform"

    # RabbitMQ
    rabbitmq_host: str = "rabbitmq"
    rabbitmq_port: int = 5672
    rabbitmq_default_user: str = "currency_user"
    rabbitmq_default_pass: str  # Required — no default
    rabbitmq_exchange: str = "currency.exchange"

    # MOEX ISS API
    moex_base_url: str = "https://iss.moex.com/iss"
    moex_board: str = "CETS"
    moex_engine: str = "currency"
    moex_market: str = "selt"

    # Ingestion settings
    ingestion_interval_seconds: int = 60
    request_timeout_seconds: int = 10
    health_port: int = 8081

    # Logging
    log_level: str = "INFO"

    class Config:
        env_file = ".env"
        extra = "ignore"


settings = Settings()
