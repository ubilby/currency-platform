"""
Data models for currency rates and messages.
"""
from datetime import datetime
from decimal import Decimal
from typing import Optional

from pydantic import BaseModel, Field


class CurrencyPair(BaseModel):
    """Active currency pair from PostgreSQL."""
    id: str
    base_currency: str
    quote_currency: str


class MoexTicker(BaseModel):
    """Mapping between currency pair and MOEX security ID."""
    secid: str
    base_currency: str
    quote_currency: str

    @classmethod
    def from_pair(cls, pair: CurrencyPair) -> Optional["MoexTicker"]:
        """Map currency pair to MOEX ticker.

        Returns None if pair is not available on MOEX.
        """
        key = f"{pair.base_currency}/{pair.quote_currency}"
        mapping = {
            "USD/RUB": "USD000UTSTOM",
            "EUR/RUB": "EUR_RUB__TOM",
            "CNY/RUB": "CNYRUB_TOM",
        }
        secid = mapping.get(key)
        if secid is None:
            return None
        return cls(
            secid=secid,
            base_currency=pair.base_currency,
            quote_currency=pair.quote_currency,
        )


class RateMessage(BaseModel):
    """Message published to RabbitMQ for a single rate observation."""
    timestamp: datetime
    base_currency: str
    quote_currency: str
    rate: Decimal = Field(decimal_places=8)
    volume: Optional[Decimal] = None
    source: str = "moex"
    source_id: str = ""
    is_interpolated: int = 0

    def routing_key(self) -> str:
        """Generate RabbitMQ routing key."""
        return f"rates.{self.source}.{self.base_currency}.{self.quote_currency}"
