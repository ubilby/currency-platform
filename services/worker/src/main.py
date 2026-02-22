"""
Worker service entrypoint.

Consumes rate messages from RabbitMQ, validates,
deduplicates via Redis, and writes to ClickHouse.
"""
import signal
import sys
import time

from src.config import settings
from src.consumer import WorkerConsumer
from src.dedup import DeduplicationService
from src.health import start_health_server
from src.logger import setup_logging, get_logger
from src.writer import ClickHouseWriter


def main():
    setup_logging()
    log = get_logger("main")
    log.info("starting_worker_service")

    # Start health server
    start_health_server()

    # Initialize components
    writer = ClickHouseWriter()
    dedup = DeduplicationService()
    consumer = WorkerConsumer(writer, dedup)

    # Wait for dependencies
    max_retries = 30
    for attempt in range(1, max_retries + 1):
        try:
            writer.connect()
            dedup.connect()
            consumer.connect()
            break
        except Exception as e:
            log.warning(
                "waiting_for_dependencies",
                attempt=attempt,
                max=max_retries,
                error=str(e),
            )
            if attempt == max_retries:
                log.error("dependencies_unavailable")
                sys.exit(1)
            time.sleep(2)

    # Graceful shutdown
    def shutdown(signum, frame):
        log.info(
            "shutdown",
            signal=signum,
            processed=consumer.processed,
            duplicates=consumer.duplicates,
            invalid=consumer.invalid,
            errors=consumer.errors,
        )
        consumer.close()
        writer.close()
        dedup.close()
        sys.exit(0)

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)

    # Consume with auto-reconnect
    log.info("worker_service_running")
    while True:
        try:
            consumer.start_consuming()
        except KeyboardInterrupt:
            shutdown(None, None)
        except Exception as e:
            log.error("consumer_connection_lost", error=str(e))
            time.sleep(5)
            try:
                consumer.connect()
            except Exception as reconnect_error:
                log.error("reconnect_failed", error=str(reconnect_error))
                time.sleep(10)


if __name__ == "__main__":
    main()
