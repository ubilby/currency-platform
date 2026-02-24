"""
Shared library for ingestion DAG tasks.

Contains the same logic as services/ingestion/src but packaged
for Airflow. Functions accept explicit parameters instead of
reading from pydantic Settings, so they can be tested and
configured per-task.

IMPORTANT: All timestamps are converted to UTC before publishing.
MOEX ISS API returns timestamps in Moscow time (UTC+3).
"""
import hashlib
import json
import logging
from datetime import datetime, timezone, timedelta
from decimal import Decimal, InvalidOperation
from typing import Optional
from uuid import UUID

import httpx
import pika
import psycopg2
from psycopg2.extras import RealDictCursor

log = logging.getLogger("airflow.task.ingestion")

# Moscow timezone (UTC+3), used by MOEX ISS API
MSK = timezone(timedelta(hours=3))


# ============================================
# JSON encoder for Decimal/datetime
# ============================================

class DecimalEncoder(json.JSONEncoder):
    def default(self, obj):
        if isinstance(obj, Decimal):
            return str(obj)
        if isinstance(obj, datetime):
            return obj.isoformat()
        return super().default(obj)


# ============================================
# MOEX ticker mapping
# ============================================

MOEX_TICKER_MAP = {
    "USD/RUB": "USD000UTSTOM",
    "EUR/RUB": "EUR_RUB__TOM",
    "CNY/RUB": "CNYRUB_TOM",
}


def map_pair_to_ticker(base: str, quote: str) -> Optional[str]:
    """Map currency pair to MOEX security ID."""
    return MOEX_TICKER_MAP.get(f"{base}/{quote}")


# ============================================
# Timestamp helpers
# ============================================

def moex_ts_to_utc(raw: str) -> datetime:
    """Parse MOEX timestamp (Moscow time) and convert to UTC.

    MOEX returns naive timestamps in MSK (UTC+3).
    We attach MSK tzinfo, then convert to UTC.
    """
    try:
        naive = datetime.fromisoformat(str(raw))
        msk_aware = naive.replace(tzinfo=MSK)
        return msk_aware.astimezone(timezone.utc)
    except (ValueError, TypeError):
        return datetime.now(timezone.utc)


# ============================================
# PostgreSQL operations
# ============================================

def get_pg_connection(host, port, user, password, db):
    conn = psycopg2.connect(
        host=host, port=port, user=user, password=password, database=db,
    )
    conn.autocommit = True
    return conn


def get_active_pairs(conn) -> list[dict]:
    """Fetch active pairs from metadata.currency_pairs."""
    with conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("""
            SELECT id::text, base_currency, quote_currency
            FROM metadata.currency_pairs
            WHERE is_active = true
            ORDER BY base_currency, quote_currency
        """)
        return [dict(row) for row in cur.fetchall()]


def get_moex_source_id(conn) -> str:
    """Get MOEX data source ID."""
    with conn.cursor() as cur:
        cur.execute("""
            INSERT INTO metadata.data_sources (name, type, base_url)
            VALUES ('moex_iss', 'exchange', 'https://iss.moex.com/iss')
            ON CONFLICT (name) DO UPDATE SET updated_at = CURRENT_TIMESTAMP
            RETURNING id
        """)
        return str(cur.fetchone()[0])


def create_job(conn, source_id: str) -> str:
    """Create ingestion job, return job_id."""
    with conn.cursor() as cur:
        cur.execute("""
            INSERT INTO metadata.ingestion_jobs (source_id, status, started_at)
            VALUES (%s, 'running', %s)
            RETURNING id
        """, (source_id, datetime.now(timezone.utc)))
        return str(cur.fetchone()[0])


def complete_job(conn, job_id: str, records: int, error: Optional[str] = None):
    """Mark job as completed or failed."""
    status = "failed" if error else "completed"
    with conn.cursor() as cur:
        cur.execute("""
            UPDATE metadata.ingestion_jobs
            SET status = %s, completed_at = %s, records_processed = %s, error_message = %s
            WHERE id = %s
        """, (status, datetime.now(timezone.utc), records, error, job_id))


# ============================================
# MOEX ISS API
# ============================================

def fetch_moex_rates(
    base_url: str,
    tickers: list[dict],
    timeout: int = 10,
) -> list[dict]:
    """Fetch current rates from MOEX ISS API (bulk).

    Args:
        base_url: MOEX ISS base URL
        tickers: list of {"secid": ..., "base_currency": ..., "quote_currency": ...}
        timeout: HTTP timeout in seconds

    Returns:
        List of rate message dicts ready for RabbitMQ.
        All timestamps are in UTC.
    """
    path = "/engines/currency/markets/selt/boards/CETS/securities.json"
    params = {
        "iss.meta": "off",
        "iss.only": "marketdata",
        "marketdata.columns": "SECID,LAST,OPEN,HIGH,LOW,VOLTODAY,UPDATETIME,SYSTIME",
    }

    with httpx.Client(base_url=base_url, timeout=timeout) as client:
        resp = client.get(path, params=params)
        resp.raise_for_status()

    data = resp.json()
    secid_map = {t["secid"]: t for t in tickers}
    messages = []

    columns = data.get("marketdata", {}).get("columns", [])
    rows = data.get("marketdata", {}).get("data", [])

    for row in rows:
        row_dict = dict(zip(columns, row))
        secid = row_dict.get("SECID")
        if secid not in secid_map:
            continue

        ticker = secid_map[secid]
        msg = _row_to_message(row_dict, ticker)
        if msg:
            messages.append(msg)

    log.info(f"MOEX bulk fetch: {len(rows)} rows, {len(messages)} matched")
    return messages


def _row_to_message(row: dict, ticker: dict) -> Optional[dict]:
    """Convert a MOEX API row to a rate message dict.

    Timestamps are converted from Moscow time (UTC+3) to UTC.
    """
    last = row.get("LAST")
    if last is None:
        log.warning(f"Null rate for {ticker['secid']}")
        return None

    try:
        rate = Decimal(str(last))
    except (InvalidOperation, TypeError):
        return None

    # Convert MOEX timestamp (MSK) to UTC
    systime = row.get("SYSTIME") or row.get("UPDATETIME")
    if systime:
        ts = moex_ts_to_utc(systime)
    else:
        ts = datetime.now(timezone.utc)

    volume = None
    vol_raw = row.get("VOLTODAY")
    if vol_raw is not None:
        try:
            volume = Decimal(str(vol_raw))
        except (InvalidOperation, TypeError):
            pass

    return {
        "timestamp": ts,
        "base_currency": ticker["base_currency"],
        "quote_currency": ticker["quote_currency"],
        "rate": rate,
        "volume": volume,
        "source": "moex",
        "source_id": ticker["secid"],
        "is_interpolated": 0,
    }


# ============================================
# RabbitMQ publishing
# ============================================

def publish_rates(
    host: str,
    port: int,
    user: str,
    password: str,
    exchange: str,
    messages: list[dict],
) -> int:
    """Publish rate messages to RabbitMQ.

    Returns number of successfully published messages.
    """
    credentials = pika.PlainCredentials(user, password)
    params = pika.ConnectionParameters(
        host=host, port=port, credentials=credentials,
        heartbeat=600, blocked_connection_timeout=300,
    )
    connection = pika.BlockingConnection(params)
    channel = connection.channel()

    channel.exchange_declare(
        exchange=exchange, exchange_type="topic", durable=True, passive=True,
    )

    published = 0
    for msg in messages:
        routing_key = f"rates.{msg['source']}.{msg['base_currency']}.{msg['quote_currency']}"
        body = json.dumps(msg, cls=DecimalEncoder).encode("utf-8")

        channel.basic_publish(
            exchange=exchange,
            routing_key=routing_key,
            body=body,
            properties=pika.BasicProperties(
                content_type="application/json",
                delivery_mode=2,
            ),
        )
        published += 1

    connection.close()
    log.info(f"Published {published}/{len(messages)} messages to RabbitMQ")
    return published
