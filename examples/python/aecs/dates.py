"""RFC 5322 ``Date`` parsing and UTC instants (AECS-1 §6, §6.1)."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Optional, Tuple

from .headers import remove_comments, unfold

MONTHS = {name: index + 1 for index, name in enumerate(
    "jan feb mar apr may jun jul aug sep oct nov dec".split())}

# §6.1: obsolete zones. Any other alphabetic zone, military letters included, is +0000.
ZONES = {"ut": 0, "gmt": 0, "z": 0, "est": -300, "edt": -240, "cst": -360, "cdt": -300,
         "mst": -420, "mdt": -360, "pst": -480, "pdt": -420}

_RFC5322 = re.compile(
    r"(?:[A-Za-z]+[ \t]*,[ \t]*)?(\d{1,2})[ \t]+([A-Za-z]{3})[ \t]+(\d{2,4})[ \t]+"
    r"(\d{1,2})[ \t]*:[ \t]*(\d{1,2})(?:[ \t]*:[ \t]*(\d{1,2}))?[ \t]*([+-]\d{4}|[A-Za-z]+)",
    re.ASCII,
)
_ISO = re.compile(
    r"(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::(\d{2})(?:\.\d+)?)?(Z|[+-]\d{2}:?\d{2})",
    re.ASCII,
)
_WSP = re.compile(r"[ \t\r\n]+")

_EPOCH_DAYS = 719163  # date(1970, 1, 1).toordinal()

NullDate = Tuple[None, None]


def parse_date(value: Optional[str]) -> Tuple[Optional[str], Optional[int]]:
    """Return ``(metadata.date, metadata.timestamp)`` for a raw ``Date`` value.

    Unparseable, absent or out-of-range input gives ``(None, None)``. Never raises.
    """
    if not isinstance(value, str) or not value:
        return None, None
    try:
        return _parse(value)
    except (ValueError, OverflowError, TypeError):
        return None, None


def _parse(value: str) -> Tuple[Optional[str], Optional[int]]:
    text = _WSP.sub(" ", remove_comments(unfold(value))).strip()

    iso = _ISO.fullmatch(text)
    if iso:
        year, month, day, hour, minute, second, zone = iso.groups()
        offset = 0 if zone == "Z" else _numeric_offset(zone.replace(":", ""))
        return _from_parts(int(year), int(month), int(day), int(hour), int(minute),
                           int(second or 0), offset, clamp_leap_second=False)

    match = _RFC5322.fullmatch(text)
    if not match:
        return None, None
    day, month_name, year_text, hour, minute, second, zone = match.groups()
    month = MONTHS.get(month_name.lower())
    if month is None:
        return None, None
    year = int(year_text)
    if len(year_text) == 2:
        year += 2000 if year < 50 else 1900
    elif len(year_text) == 3:
        year += 1900
    if zone[0] in "+-":
        offset = _numeric_offset(zone)
    else:
        offset = ZONES.get(zone.lower(), 0)
    return _from_parts(year, month, int(day), int(hour), int(minute), int(second or 0),
                       offset, clamp_leap_second=True)


def _numeric_offset(zone: str) -> int:
    minutes = int(zone[1:3]) * 60 + int(zone[3:5])
    return -minutes if zone[0] == "-" else minutes


def _days_in_month(year: int, month: int) -> int:
    if month == 2:
        return 29 if (year % 4 == 0 and year % 100 != 0) or year % 400 == 0 else 28
    return 30 if month in (4, 6, 9, 11) else 31


def _from_parts(year: int, month: int, day: int, hour: int, minute: int, second: int,
                offset_minutes: int, clamp_leap_second: bool):
    if clamp_leap_second and second == 60:
        second = 59
    if year < 1 or year > 9999 or not 1 <= month <= 12:
        return None, None
    if hour > 23 or minute > 59 or second > 59:
        return None, None
    if day < 1 or day > _days_in_month(year, month):
        return None, None
    # Integer arithmetic, so offsets beyond what datetime.timezone allows still apply exactly.
    days = datetime(year, month, day).toordinal() - _EPOCH_DAYS
    timestamp = days * 86400 + hour * 3600 + minute * 60 + second - offset_minutes * 60
    iso = format_instant(timestamp)
    if iso is None:
        return None, None
    return iso, timestamp


def format_instant(timestamp: int) -> Optional[str]:
    """``YYYY-MM-DDTHH:MM:SSZ`` for an epoch second, or ``None`` outside years 1 to 9999."""
    days, seconds = divmod(timestamp, 86400)
    ordinal = days + _EPOCH_DAYS
    if ordinal < 1 or ordinal > datetime(9999, 12, 31).toordinal():
        return None
    day = datetime.fromordinal(ordinal)
    hour, rest = divmod(seconds, 3600)
    minute, second = divmod(rest, 60)
    return f"{day.year:04d}-{day.month:02d}-{day.day:02d}T{hour:02d}:{minute:02d}:{second:02d}Z"


def now_instant() -> str:
    """The current time as a §6 instant."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
