"""
Data validation for rate messages.

Checks that incoming messages have valid structure and reasonable values.
All timestamps are expected to be in UTC (either aware or naive).
"""
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Optional

from src.logger import get_logger

log = get_logger(__name__)

# Reasonable bounds for exchange rates
RATE_BOUNDS = {
    ("USD", "RUB"): (50, 200),
    ("EUR", "RUB"): (50, 250),
    ("CNY", "RUB"): (5, 30),
}

# Default bounds for unknown pairs
DEFAULT_MIN_RATE = Decimal("0.0001")
DEFAULT_MAX_RATE = Decimal("1000000")

REQUIRED_FIELDS = ["timestamp", "base_currency", "quote_currency", "rate", "source"]


def _to_utc_naive(ts: datetime) -> datetime:
    """Convert any datetime to a naive UTC datetime for comparison.

    - If aware (has tzinfo) → convert to UTC, strip tzinfo
    - If naive → assume already UTC
    """
    if ts.tzinfo is not None:
        ts = ts.astimezone(timezone.utc).replace(tzinfo=None)
    return ts


def validate_message(message: dict) -> Optional[str]:
    """Validate a rate message.

    Returns None if valid, or an error string if invalid.
    """
    # Check required fields
    for field in REQUIRED_FIELDS:
        if field not in message or message[field] is None:
            return f"missing_field:{field}"

    # Validate rate is a valid number
    try:
        rate = Decimal(str(message["rate"]))
    except (InvalidOperation, TypeError, ValueError):
        return f"invalid_rate:{message.get('rate')}"

    if rate <= 0:
        return f"non_positive_rate:{rate}"

    # Check rate bounds
    pair = (message["base_currency"], message["quote_currency"])
    bounds = RATE_BOUNDS.get(pair)
    if bounds:
        min_rate, max_rate = bounds
        if rate < min_rate or rate > max_rate:
            log.warning(
                "rate_out_of_bounds",
                pair=f"{pair[0]}/{pair[1]}",
                rate=str(rate),
                bounds=f"{min_rate}-{max_rate}",
            )
            return f"rate_out_of_bounds:{rate}:expected:{min_rate}-{max_rate}"
    else:
        if rate < DEFAULT_MIN_RATE or rate > DEFAULT_MAX_RATE:
            return f"rate_extreme:{rate}"

    # Validate timestamp
    try:
        ts = message["timestamp"]
        if isinstance(ts, str):
            ts = datetime.fromisoformat(ts)

        # Normalize to naive UTC for comparison
        ts_utc = _to_utc_naive(ts)
        now_utc = datetime.utcnow()

        # Reject data more than 1h in the future or more than 72h old
        if ts_utc > now_utc + timedelta(hours=1):
            return f"timestamp_future:{ts_utc.isoformat()}Z"
        if ts_utc < now_utc - timedelta(hours=72):
            return f"timestamp_too_old:{ts_utc.isoformat()}Z"
    except (ValueError, TypeError):
        return f"invalid_timestamp:{message.get('timestamp')}"

    # Validate currency codes (3 letters)
    for field in ["base_currency", "quote_currency"]:
        val = message[field]
        if not isinstance(val, str) or len(val) < 2 or len(val) > 10:
            return f"invalid_currency:{field}={val}"

    return None
