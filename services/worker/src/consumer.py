"""
RabbitMQ consumer — the core worker loop.

For each message:
1. Parse JSON
2. Validate data
3. Check dedup in Redis
4. Write to ClickHouse
5. Ack or Nack
"""
import json

import pika
from pika.exceptions import AMQPConnectionError

from src.config import settings
from src.dedup import DeduplicationService
from src.logger import get_logger
from src.health import update_status
from src.validator import validate_message
from src.writer import ClickHouseWriter

log = get_logger(__name__)


class WorkerConsumer:
    """Consumes rate messages from RabbitMQ and writes to ClickHouse."""

    def __init__(
        self,
        writer: ClickHouseWriter,
        dedup: DeduplicationService,
    ):
        self._writer = writer
        self._dedup = dedup
        self._connection = None
        self._channel = None

        # Counters
        self.processed = 0
        self.duplicates = 0
        self.invalid = 0
        self.errors = 0

    def connect(self) -> None:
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
        self._channel.basic_qos(prefetch_count=settings.rabbitmq_prefetch_count)
        log.info("rabbitmq_consumer_connected")

    def close(self) -> None:
        if self._connection and self._connection.is_open:
            self._connection.close()
            log.info("rabbitmq_consumer_disconnected")

    def start_consuming(self) -> None:
        """Start blocking consume loop."""
        self._channel.basic_consume(
            queue=settings.rabbitmq_queue,
            on_message_callback=self._on_message,
            auto_ack=False,
        )
        log.info("worker_consuming", queue=settings.rabbitmq_queue)
        self._channel.start_consuming()

    def _on_message(self, channel, method, properties, body):
        """Callback for each message from RabbitMQ."""
        try:
            # 1. Parse
            message = json.loads(body)
            log.debug(
                "message_received",
                routing_key=method.routing_key,
                pair=f"{message.get('base_currency')}/{message.get('quote_currency')}",
            )

            # 2. Validate
            error = validate_message(message)
            if error:
                log.warning("message_invalid", error=error)
                self.invalid += 1
                # Ack invalid messages — don't retry bad data
                channel.basic_ack(delivery_tag=method.delivery_tag)
                update_status(success=True)
                return

            # 3. Dedup check
            if self._dedup.is_duplicate(message):
                self.duplicates += 1
                channel.basic_ack(delivery_tag=method.delivery_tag)
                update_status(success=True)
                return

            # 4. Write to ClickHouse
            self._writer.insert_rate(message)

            # 5. Mark as processed in Redis
            self._dedup.mark_processed(message)

            # 6. Ack
            channel.basic_ack(delivery_tag=method.delivery_tag)
            self.processed += 1
            update_status(success=True)

            if self.processed % 10 == 0:
                log.info(
                    "worker_stats",
                    processed=self.processed,
                    duplicates=self.duplicates,
                    invalid=self.invalid,
                    errors=self.errors,
                )

        except json.JSONDecodeError as e:
            log.error("json_decode_error", error=str(e))
            self.invalid += 1
            # Ack — don't retry unparseable messages
            channel.basic_ack(delivery_tag=method.delivery_tag)
            update_status(success=False)

        except Exception as e:
            log.error("processing_error", error=str(e))
            self.errors += 1
            # Nack with requeue=False — sends to DLQ
            channel.basic_nack(delivery_tag=method.delivery_tag, requeue=False)
            update_status(success=False)
