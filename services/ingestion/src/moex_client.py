"""
MOEX ISS API client for fetching currency exchange rates.

API docs: https://iss.moex.com/iss/reference/
Board CETS tickers:
  - USD000UTSTOM  → USD/RUB
  - EUR_RUB__TOM  → EUR/RUB
  - CNYRUB_TOM    → CNY/RUB
"""
from datetime import datetime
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
        """Convert a row dict to RateMessage."""
        last = row.get("LAST")
        if last is None:
            log.warning("moex_null_rate", secid=ticker.secid)
            return None

        try:
            rate = Decimal(str(last))
        except (InvalidOperation, TypeError):
            log.warning("moex_invalid_rate", secid=ticker.secid, raw=last)
            return None

        # Parse timestamp from SYSTIME (server time) or UPDATETIME
        systime = row.get("SYSTIME") or row.get("UPDATETIME")
        if systime:
            try:
                ts = datetime.fromisoformat(str(systime))
            except ValueError:
                ts = datetime.utcnow()
        else:
            ts = datetime.utcnow()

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
