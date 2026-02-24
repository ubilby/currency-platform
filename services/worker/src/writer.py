"""
ClickHouse writer for currency exchange rates.
"""
from datetime import datetime, timezone
from decimal import Decimal

from clickhouse_driver import Client

from src.config import settings
from src.logger import get_logger

log = get_logger(__name__)


class ClickHouseWriter:
    """Writes validated rate records to ClickHouse."""

    def __init__(self):
        self._client = None

    def connect(self) -> None:
        self._client = Client(
            host=settings.clickhouse_host,
            port=settings.clickhouse_native_port,
            user=settings.clickhouse_user,
            password=settings.clickhouse_password,
            database=settings.clickhouse_db,
        )
        # Test connection
        result = self._client.execute("SELECT 1")
        assert result == [(1,)]
        log.info("clickhouse_connected")

    def close(self) -> None:
        if self._client:
            self._client.disconnect()
            log.info("clickhouse_disconnected")

    def insert_rate(self, message: dict) -> None:
        """Insert a single rate record into exchange_rates.

        Timestamps are expected in UTC. If timezone-aware,
        we convert to UTC and strip tzinfo for ClickHouse
        (which stores DateTime64 as UTC internally).
        """
        ts = message["timestamp"]
        if isinstance(ts, str):
            ts = datetime.fromisoformat(ts)

        # Normalize to naive UTC for ClickHouse
        if ts.tzinfo is not None:
            ts = ts.astimezone(timezone.utc).replace(tzinfo=None)

        rate = Decimal(str(message["rate"]))
        volume = None
        if message.get("volume") is not None:
            volume = Decimal(str(message["volume"]))

        self._client.execute(
            """
            INSERT INTO exchange_rates (
                timestamp, base_currency, quote_currency,
                rate, volume, source, source_id, is_interpolated
            ) VALUES
            """,
            [{
                "timestamp": ts,
                "base_currency": message["base_currency"],
                "quote_currency": message["quote_currency"],
                "rate": rate,
                "volume": volume,
                "source": message.get("source", "unknown"),
                "source_id": message.get("source_id", ""),
                "is_interpolated": message.get("is_interpolated", 0),
            }],
        )
        log.debug(
            "rate_inserted",
            pair=f"{message['base_currency']}/{message['quote_currency']}",
            rate=str(rate),
        )
