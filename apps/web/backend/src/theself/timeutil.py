"""Time helpers shared by routers and background jobs.

Datetimes are stored and exchanged as naive UTC. Calendar days ("today",
"overdue", "completed today") are the days of the person a request is made
for: the time zone of the user (of the grant's owner, for an agent), or
`DEFAULT_TIMEZONE` while the user has none.
"""

from datetime import date, datetime, time, timedelta, timezone
from functools import lru_cache
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, available_timezones

from .config import settings


def utcnow() -> datetime:
    """Current time as naive UTC, the representation stored in the database."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def to_naive_utc(value: datetime) -> datetime:
    """Convert a client-supplied datetime to naive UTC; naive input is taken as UTC."""
    if value.tzinfo is None:
        return value
    return value.astimezone(timezone.utc).replace(tzinfo=None)


@lru_cache(maxsize=1)
def _known_zones() -> frozenset[str]:
    return frozenset(available_timezones())


def is_time_zone(name: str) -> bool:
    """An IANA time zone name, such as "Europe/Berlin" or "UTC"."""
    return name in _known_zones()


def zone(name: str | None) -> ZoneInfo:
    """The time zone of this name; DEFAULT_TIMEZONE for none (or an unknown one)."""
    for candidate in (name, settings.default_timezone, "UTC"):
        if candidate and is_time_zone(candidate):
            try:
                return ZoneInfo(candidate)
            except ZoneInfoNotFoundError:
                continue
    return ZoneInfo("UTC")


def zone_of(user) -> ZoneInfo:
    """The time zone whose calendar days count for this user."""
    return zone(getattr(user, "timezone", None))


def today(tz: ZoneInfo) -> date:
    return datetime.now(tz).date()


def day_start_utc(day: date, tz: ZoneInfo) -> datetime:
    """Naive UTC instant at which the given calendar day starts in this time zone."""
    local_start = datetime.combine(day, time.min, tzinfo=tz)
    return local_start.astimezone(timezone.utc).replace(tzinfo=None)


def day_bounds_utc(day: date, tz: ZoneInfo) -> tuple[datetime, datetime]:
    """Half-open [start, end) naive UTC range covering the given calendar day in this time zone."""
    return day_start_utc(day, tz), day_start_utc(day + timedelta(days=1), tz)
