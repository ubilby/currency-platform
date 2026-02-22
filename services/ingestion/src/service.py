"""
Ingestion service - fetches rates from MOEX and publishes to RabbitMQ.
"""
from src.logger import get_logger
from src.models import MoexTicker
from src.moex_client import MoexClient
from src.publisher import RabbitPublisher
from src.repository import MetadataRepository

log = get_logger(__name__)


class IngestionService:
    """Orchestrates the ingestion pipeline:
    1. Read active pairs from PostgreSQL
    2. Map pairs to MOEX tickers
    3. Fetch rates from MOEX ISS API
    4. Publish messages to RabbitMQ
    5. Track job status in PostgreSQL
    """

    def __init__(
        self,
        repo: MetadataRepository,
        moex: MoexClient,
        publisher: RabbitPublisher,
    ):
        self._repo = repo
        self._moex = moex
        self._publisher = publisher
        self._source_id = None

    def init(self) -> None:
        """Initialize connections and register data source."""
        self._repo.connect()
        self._publisher.connect()
        self._source_id = self._repo.get_moex_source_id()
        log.info("ingestion_service_initialized", source_id=str(self._source_id))

    def close(self) -> None:
        """Clean up connections."""
        self._moex.close()
        self._publisher.close()
        self._repo.close()
        log.info("ingestion_service_stopped")

    def run_cycle(self) -> None:
        """Execute one ingestion cycle.

        Called by the scheduler at each interval.
        """
        log.info("ingestion_cycle_start")
        job_id = self._repo.create_job(self._source_id)

        try:
            # 1. Get active pairs
            pairs = self._repo.get_active_pairs()
            if not pairs:
                log.warning("no_active_pairs")
                self._repo.complete_job(job_id, records=0)
                return

            # 2. Map to MOEX tickers (skip pairs unavailable on MOEX)
            tickers = []
            for pair in pairs:
                ticker = MoexTicker.from_pair(pair)
                if ticker:
                    tickers.append(ticker)
                else:
                    log.debug(
                        "pair_not_on_moex",
                        pair=f"{pair.base_currency}/{pair.quote_currency}",
                    )

            if not tickers:
                log.warning("no_moex_tickers_mapped")
                self._repo.complete_job(job_id, records=0)
                return

            # 3. Fetch rates (bulk request - single API call)
            messages = self._moex.fetch_rates_bulk(tickers)

            if not messages:
                log.warning("no_rates_fetched")
                self._repo.complete_job(job_id, records=0)
                return

            # 4. Publish to RabbitMQ
            published = self._publisher.publish_batch(messages)

            # 5. Track result
            self._repo.complete_job(job_id, records=published)
            log.info(
                "ingestion_cycle_complete",
                pairs=len(tickers),
                rates=len(messages),
                published=published,
            )

        except Exception as e:
            log.error("ingestion_cycle_failed", error=str(e))
            self._repo.complete_job(job_id, records=0, error=str(e))
