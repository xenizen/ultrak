"""The server's clock.

Every board timestamp (column exits, due dates, risk periods, notes) comes from `now()`,
never from the client, so tests can jump the clock days ahead with `set_now`.
"""

from datetime import UTC, datetime

_fixed: datetime | None = None


def now() -> datetime:
    return _fixed if _fixed is not None else datetime.now(UTC)


def set_now(value: datetime | None) -> None:
    """Freeze the clock at `value` (timezone-aware), or pass None to use real time again."""
    global _fixed
    if value is not None and value.tzinfo is None:
        raise ValueError("set_now needs a timezone-aware datetime")
    _fixed = value
