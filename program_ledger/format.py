"""Small deterministic formatting and time helpers (standard library only)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP


def parse_ts(value: str) -> datetime:
    """Parse an ISO 8601 timestamp into an aware UTC datetime.

    Accepts ``Z`` or numeric offsets. A timestamp without an offset is read as UTC
    (Hevy emits UTC timestamps). Raises ValueError on anything else.
    """
    if not isinstance(value, str) or not value.strip():
        raise ValueError("timestamp must be a non-empty ISO 8601 string")
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def iso(dt: datetime) -> str:
    """Format an aware datetime as a UTC ISO 8601 string with a trailing Z."""
    if dt.tzinfo is None:
        raise ValueError("iso() needs an aware datetime")
    dt = dt.astimezone(timezone.utc)
    if dt.microsecond:
        return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def add_days(dt: datetime, days: float) -> datetime:
    return dt + timedelta(days=days)


def round_half_up(value: float, digits: int = 1) -> float:
    """Round half away from zero on the decimal representation (no binary surprises)."""
    quant = Decimal(1).scaleb(-digits)
    result = Decimal(str(value)).quantize(quant, rounding=ROUND_HALF_UP)
    if result == 0:
        return 0.0
    return float(result)


def fmt_num(value) -> str:
    """Human number: integers without a decimal point, otherwise up to 3 decimals."""
    if value is None:
        return "n/a"
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, int):
        return str(value)
    d = Decimal(str(value)).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP).normalize()
    if d == d.to_integral_value():
        return str(int(d))
    return format(d, "f")


def fmt_signed(value: float, digits: int = 1) -> str:
    """Signed percentage or delta, e.g. +4.2% / −1.0%."""
    if value is None:
        return "n/a"
    rounded = round_half_up(value, digits)
    sign = "+" if rounded > 0 else ("−" if rounded < 0 else "")
    return f"{sign}{fmt_num(abs(rounded))}%"


def occurrence_title(title: str, occurrence: int = 0) -> str:
    """Display name for an exercise occurrence.

    The first occurrence (ordinal 0) keeps the plain title. Repeated templates
    are numbered from the second occurrence on, matching the zero-based
    ``(exercise_template_id, occurrence)`` alignment key used by the diff.
    """
    if occurrence:
        return f"{title} (occurrence {occurrence + 1})"
    return title


def median(values) -> float | None:
    """Median with the standard rule: odd count -> middle; even count -> mean of the two middle values."""
    items = sorted(v for v in values if v is not None)
    n = len(items)
    if n == 0:
        return None
    if n % 2 == 1:
        return items[n // 2]
    return (items[n // 2 - 1] + items[n // 2]) / 2.0


KG_TO_LB = 2.20462262


def kg_to_lb(kg: float) -> float:
    return round_half_up(kg * KG_TO_LB, 1)
