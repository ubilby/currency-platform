"""
RabbitMQ publisher for rate messages.
"""
import json
from datetime import datetime
from decimal import Decimal

import pika
from pika.exceptions import AMQPConnectionError

from src.config import settings
from src.logger import get_logger
from src.models import RateMessage

log = get_logger(__name__)


class DecimalEncoder(json.JSONEncoder):
    """JSON encoder that handles Decimal and datetime types."""

    def default(self, obj):
        if isinstance(obj, Decimal):
            return str(obj)
        if isinstance(obj, datetime):
            return obj.isoformat()
        return super().default(obj)


class RabbitPublisher:
    """Publishes rate messages to RabbitMQ exchange."""

    def __init__(self):
        self._connection = None
        self._channel = None

    def connect(self) -> None:
        """Establish connection to RabbitMQ."""
        credentials = pika.PlainCredentials(
            settings.rabbitmq_default_user,
            settings.rabbitmq_default_pass,
        )
        params = pika.ConnectionParameters(
            host=settings.rabbitmq_host,
            port=settings.rabbitmq_port,
            credentials=credentials,
            heartbeat=600,
            blocked_connection_timeout=300,
        )
        self._connection = pika.BlockingConnection(params)
        self._channel = self._connection.channel()

        # Confirm that exchange exists (declared in definitions.json)
        self._channel.exchange_declare(
            exchange=settings.rabbitmq_exchange,
            exchange_type="topic",
            durable=True,
            passive=True,
        )
        log.info("rabbitmq_connected")

    def close(self) -> None:
        """Close connection."""
        if self._connection and self._connection.is_open:
            self._connection.close()
            log.info("rabbitmq_disconnected")

    def _ensure_connected(self) -> None:
        """Reconnect if connection is lost."""
        if (
            self._connection is None
            or self._connection.is_closed
            or self._channel is None
            or self._channel.is_closed
        ):
            self.connect()

    def publish(self, message: RateMessage) -> None:
        """Publish a single rate message to the exchange."""
        self._ensure_connected()

        body = json.dumps(message.model_dump(), cls=DecimalEncoder)
        routing_key = message.routing_key()

        self._channel.basic_publish(
            exchange=settings.rabbitmq_exchange,
            routing_key=routing_key,
            body=body.encode("utf-8"),
            properties=pika.BasicProperties(
                content_type="application/json",
                delivery_mode=2,  # persistent
                timestamp=int(message.timestamp.timestamp()),
            ),
        )
        log.debug(
            "message_published",
            routing_key=routing_key,
            rate=str(message.rate),
        )

    def publish_batch(self, messages: list[RateMessage]) -> int:
        """Publish a batch of messages. Returns count of published."""
        published = 0
        for msg in messages:
            try:
                self.publish(msg)
                published += 1
            except AMQPConnectionError:
                log.error("rabbitmq_publish_failed", reconnecting=True)
                self.connect()
                # Retry this message once after reconnect
                try:
                    self.publish(msg)
                    published += 1
                except Exception as e:
                    log.error("rabbitmq_publish_retry_failed", error=str(e))

        log.info("batch_published", total=len(messages), published=published)
        return published
