"""
PostgreSQL repository for metadata operations.
"""
from datetime import datetime
from typing import Optional
from uuid import UUID

import psycopg2
from psycopg2.extras import RealDictCursor

from src.config import settings
from src.logger import get_logger
from src.models import CurrencyPair

log = get_logger(__name__)


class MetadataRepository:
    """Reads active pairs and manages ingestion jobs in PostgreSQL."""

    def __init__(self):
        self._conn = None

    def connect(self) -> None:
        """Establish connection to PostgreSQL."""
        self._conn = psycopg2.connect(
            host=settings.postgres_host,
            port=settings.postgres_port,
            user=settings.postgres_user,
            password=settings.postgres_password,
            database=settings.postgres_db,
        )
        self._conn.autocommit = True
        log.info("postgres_connected")

    def close(self) -> None:
        """Close connection."""
        if self._conn and not self._conn.closed:
            self._conn.close()
            log.info("postgres_disconnected")

    def _ensure_connected(self) -> None:
        """Reconnect if connection is lost."""
        if self._conn is None or self._conn.closed:
            self.connect()

    def get_active_pairs(self) -> list[CurrencyPair]:
        """Fetch active currency pairs from metadata.currency_pairs."""
        self._ensure_connected()
        with self._conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("""
                SELECT id::text, base_currency, quote_currency
                FROM metadata.currency_pairs
                WHERE is_active = true
                ORDER BY base_currency, quote_currency
            """)
            rows = cur.fetchall()

        pairs = [CurrencyPair(**row) for row in rows]
        log.info("fetched_active_pairs", count=len(pairs))
        return pairs

    def create_job(self, source_id: UUID) -> UUID:
        """Create a new ingestion job record, return its ID."""
        self._ensure_connected()
        with self._conn.cursor() as cur:
            cur.execute("""
                INSERT INTO metadata.ingestion_jobs
                    (source_id, status, started_at)
                VALUES (%s, 'running', %s)
                RETURNING id
            """, (str(source_id), datetime.utcnow()))
            job_id = cur.fetchone()[0]

        log.info("job_created", job_id=str(job_id))
        return job_id

    def complete_job(
        self, job_id: UUID, records: int, error: Optional[str] = None
    ) -> None:
        """Mark job as completed or failed."""
        self._ensure_connected()
        status = "failed" if error else "completed"
        with self._conn.cursor() as cur:
            cur.execute("""
                UPDATE metadata.ingestion_jobs
                SET status = %s,
                    completed_at = %s,
                    records_processed = %s,
                    error_message = %s
                WHERE id = %s
            """, (status, datetime.utcnow(), records, error, str(job_id)))

        log.info("job_completed", job_id=str(job_id), status=status, records=records)

    def get_moex_source_id(self) -> UUID:
        """Get or create the MOEX data source, return its ID."""
        self._ensure_connected()
        with self._conn.cursor() as cur:
            cur.execute("""
                INSERT INTO metadata.data_sources (name, type, base_url)
                VALUES ('moex_iss', 'exchange', 'https://iss.moex.com/iss')
                ON CONFLICT (name) DO UPDATE SET updated_at = CURRENT_TIMESTAMP
                RETURNING id
            """)
            return cur.fetchone()[0]
