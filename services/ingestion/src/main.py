"""
Ingestion service entrypoint.

Starts the scheduler that periodically fetches currency rates
from MOEX ISS API and publishes them to RabbitMQ.
"""
import signal
import sys
import time

from apscheduler.schedulers.background import BackgroundScheduler

from src.config import settings
from src.health import start_health_server, update_status
from src.logger import setup_logging, get_logger
from src.moex_client import MoexClient
from src.publisher import RabbitPublisher
from src.repository import MetadataRepository
from src.service import IngestionService


def main():
    setup_logging()
    log = get_logger("main")
    log.info(
        "starting_ingestion_service",
        interval=settings.ingestion_interval_seconds,
    )

    # Start health server
    start_health_server()

    # Initialize components
    repo = MetadataRepository()
    moex = MoexClient()
    publisher = RabbitPublisher()
    service = IngestionService(repo, moex, publisher)

    # Wait for dependencies to be ready (RabbitMQ, PostgreSQL)
    max_retries = 30
    for attempt in range(1, max_retries + 1):
        try:
            service.init()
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

    # Scheduler
    scheduler = BackgroundScheduler()

    def scheduled_cycle():
        try:
            service.run_cycle()
            update_status(success=True)
        except Exception as e:
            log.error("scheduled_cycle_error", error=str(e))
            update_status(success=False)

    scheduler.add_job(
        scheduled_cycle,
        "interval",
        seconds=settings.ingestion_interval_seconds,
        id="ingestion_cycle",
        max_instances=1,
    )
    scheduler.start()

    # Run first cycle immediately
    scheduled_cycle()

    # Graceful shutdown
    def shutdown(signum, frame):
        log.info("shutdown_signal_received", signal=signum)
        scheduler.shutdown(wait=False)
        service.close()
        sys.exit(0)

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)

    # Keep main thread alive
    log.info("ingestion_service_running")
    try:
        while True:
            time.sleep(1)
    except (KeyboardInterrupt, SystemExit):
        shutdown(None, None)


if __name__ == "__main__":
    main()
