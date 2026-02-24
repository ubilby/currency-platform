"""
MOEX ISS API client for fetching currency exchange rates.

API docs: https://iss.moex.com/iss/reference/
Board CETS tickers:
  - USD000UTSTOM  → USD/RUB
  - EUR_RUB__TOM  → EUR/RUB
  - CNYRUB_TOM    → CNY/RUB

IMPORTANT: MOEX returns timestamps in Moscow time (UTC+3)
without timezone info. We convert everything to UTC before
publishing to RabbitMQ.
"""
from datetime import datetime, timezone, timedelta
from decimal import Decimal, InvalidOperation
from typing import Optional

import httpx
from tenacity import (
    retry,
    stop_after_attempt,
    wait_exponential,
    retry_if_exception_type,
)

from src.config import settings
from src.logger import get_logger
from src.models import MoexTicker, RateMessage

log = get_logger(__name__)

# Moscow timezone (UTC+3), used by MOEX ISS API
MSK = timezone(timedelta(hours=3))


class MoexApiError(Exception):
    """Raised when MOEX API returns unexpected response."""


class MoexClient:
    """HTTP client for MOEX ISS API."""

    def __init__(self):
        self._client = httpx.Client(
            base_url=settings.moex_base_url,
            timeout=settings.request_timeout_seconds,
            headers={"Accept": "application/json"},
        )

    def close(self) -> None:
        self._client.close()

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=1, max=10),
        retry=retry_if_exception_type((httpx.HTTPError, MoexApiError)),
    )
    def fetch_rate(self, ticker: MoexTicker) -> Optional[RateMessage]:
        """Fetch current market data for a single ticker.

        Uses the securities endpoint on CETS board to get LAST price,
        volume, and update time.
        """
        path = (
            f"/engines/{settings.moex_engine}"
            f"/markets/{settings.moex_market}"
            f"/boards/{settings.moex_board}"
            f"/securities/{ticker.secid}.json"
        )
        params = {
            "iss.meta": "off",
            "iss.only": "marketdata",
            "marketdata.columns": (
                "SECID,LAST,OPEN,HIGH,LOW,VOLTODAY,UPDATETIME,SYSTIME"
            ),
        }

        log.debug("moex_request", path=path, secid=ticker.secid)
        resp = self._client.get(path, params=params)
        resp.raise_for_status()

        data = resp.json()
        return self._parse_marketdata(data, ticker)

    def fetch_rates_bulk(
        self, tickers: list[MoexTicker]
    ) -> list[RateMessage]:
        """Fetch current rates for all tickers in a single API call.

        More efficient than individual calls — one HTTP request
        for all securities on the CETS board.
        """
        path = (
            f"/engines/{settings.moex_engine}"
            f"/markets/{settings.moex_market}"
            f"/boards/{settings.moex_board}"
            f"/securities.json"
        )
        params = {
            "iss.meta": "off",
            "iss.only": "marketdata",
            "marketdata.columns": (
                "SECID,LAST,OPEN,HIGH,LOW,VOLTODAY,UPDATETIME,SYSTIME"
            ),
        }

        log.debug("moex_bulk_request", ticker_count=len(tickers))
        resp = self._client.get(path, params=params)
        resp.raise_for_status()

        data = resp.json()
        secid_to_ticker = {t.secid: t for t in tickers}
        messages = []

        columns = data.get("marketdata", {}).get("columns", [])
        rows = data.get("marketdata", {}).get("data", [])

        for row in rows:
            row_dict = dict(zip(columns, row))
            secid = row_dict.get("SECID")
            if secid not in secid_to_ticker:
                continue

            ticker = secid_to_ticker[secid]
            msg = self._row_to_message(row_dict, ticker)
            if msg:
                messages.append(msg)

        log.info("moex_bulk_fetched", total_rows=len(rows), matched=len(messages))
        return messages

    def _parse_marketdata(
        self, data: dict, ticker: MoexTicker
    ) -> Optional[RateMessage]:
        """Parse single-security marketdata response."""
        columns = data.get("marketdata", {}).get("columns", [])
        rows = data.get("marketdata", {}).get("data", [])

        if not rows:
            log.warning("moex_no_data", secid=ticker.secid)
            return None

        row_dict = dict(zip(columns, rows[0]))
        return self._row_to_message(row_dict, ticker)

    def _row_to_message(
        self, row: dict, ticker: MoexTicker
    ) -> Optional[RateMessage]:
        """Convert a row dict to RateMessage.

        MOEX SYSTIME and UPDATETIME are in Moscow time (UTC+3).
        We attach MSK timezone info, then convert to UTC.
        """
        last = row.get("LAST")
        if last is None:
            log.warning("moex_null_rate", secid=ticker.secid)
            return None

        try:
            rate = Decimal(str(last))
        except (InvalidOperation, TypeError):
            log.warning("moex_invalid_rate", secid=ticker.secid, raw=last)
            return None

        # Parse timestamp: MOEX returns Moscow time (UTC+3) without tzinfo
        systime = row.get("SYSTIME") or row.get("UPDATETIME")
        if systime:
            try:
                naive = datetime.fromisoformat(str(systime))
                # Attach Moscow timezone, then convert to UTC
                msk_aware = naive.replace(tzinfo=MSK)
                ts = msk_aware.astimezone(timezone.utc)
            except ValueError:
                ts = datetime.now(timezone.utc)
        else:
            ts = datetime.now(timezone.utc)

        volume = None
        vol_raw = row.get("VOLTODAY")
        if vol_raw is not None:
            try:
                volume = Decimal(str(vol_raw))
            except (InvalidOperation, TypeError):
                pass

        return RateMessage(
            timestamp=ts,
            base_currency=ticker.base_currency,
            quote_currency=ticker.quote_currency,
            rate=rate,
            volume=volume,
            source="moex",
            source_id=ticker.secid,
        )
