"""
Deduplication using Redis.

Prevents writing the same rate observation twice.
Key format: dedup:{source}:{base}:{quote}:{timestamp}
"""
import hashlib

import redis

from src.config import settings
from src.logger import get_logger

log = get_logger(__name__)


class DeduplicationService:
    """Check and mark messages as processed using Redis."""

    def __init__(self):
        self._client = None

    def connect(self) -> None:
        self._client = redis.Redis(
            host=settings.redis_host,
            port=settings.redis_port,
            password=settings.redis_password,
            decode_responses=True,
        )
        self._client.ping()
        log.info("redis_connected")

    def close(self) -> None:
        if self._client:
            self._client.close()
            log.info("redis_disconnected")

    def is_duplicate(self, message: dict) -> bool:
        """Check if this message was already processed.

        Returns True if duplicate (should skip).
        """
        key = self._make_key(message)
        exists = self._client.exists(key)
        if exists:
            log.debug("duplicate_detected", key=key)
        return bool(exists)

    def mark_processed(self, message: dict) -> None:
        """Mark message as processed with TTL."""
        key = self._make_key(message)
        self._client.setex(key, settings.redis_dedup_ttl_seconds, "1")

    def _make_key(self, message: dict) -> str:
        """Build dedup key from message content."""
        source = message.get("source", "unknown")
        base = message.get("base_currency", "")
        quote = message.get("quote_currency", "")
        ts = message.get("timestamp", "")
        rate = message.get("rate", "")

        raw = f"{source}:{base}:{quote}:{ts}:{rate}"
        short_hash = hashlib.md5(raw.encode()).hexdigest()[:12]
        return f"dedup:{source}:{base}:{quote}:{short_hash}"
