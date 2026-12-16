"""Hard publication fence for current-day, post-start source material.

The source's own timestamp is required. Discovery/processing time cannot make an
old Telegram/RSS post new. The operator's local calendar day is authoritative.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime


def _aware(value: str) -> datetime | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except (ValueError, TypeError):
        try:
            parsed = parsedate_to_datetime(raw)
        except (ValueError, TypeError, IndexError, OverflowError):
            return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc)


def source_freshness_rejection(
    source_published_at: str,
    runtime_started_at: str,
    *,
    now: datetime | None = None,
) -> str:
    """Return a durable rejection code or empty string when source is eligible.

    Use a timezone-aware 'now' only in tests; the live Windows operator's local
    timezone determines the publishing calendar day. A missing or uncertain source
    date fails closed. Runtime start is an absolute timestamp, not discovery time.
    """
    current = now if now is not None else datetime.now().astimezone()
    if current.tzinfo is None:
        return "CLOCK_UNVERIFIED"
    source = _aware(source_published_at)
    started = _aware(runtime_started_at)
    if started is None:
        return "RUNTIME_START_UNVERIFIED"
    if source is None:
        return "SOURCE_DATE_UNVERIFIED"
    if source > current.astimezone(timezone.utc) + timedelta(minutes=2):
        return "SOURCE_DATE_IN_FUTURE"
    if source.astimezone(current.tzinfo).date() != current.date():
        return "SOURCE_NOT_CURRENT_DAY"
    if source < started:
        return "SOURCE_PREDATES_RUNTIME_START"
    return ""



def restart_source_rejection(
    source_published_at: str,
    runtime_started_at: str,
    source_last_successful_check_at: str,
    *,
    discovered_at: str | None = None,
    now: datetime | None = None,
    rolling_window_hours: int = 0,
) -> str:
    """v2.2.60: bounded continuation of a previously polled source.

    A documented source timestamp from the gap since its last successful poll
    can be considered on the CURRENT local day, even if the operator upgraded
    in between. It must be a new DB discovery after THIS runtime started, not
    an old READY row or a Telegram delivery with uncertain outcome.

    Missing, future, previous-day, long-downtime and unverified source dates
    keep the original fail-closed RC241 behaviour. Calling at ingest without
    discovered_at checks time only; storage identity and delivery preflight are
    independently mandatory.
    """
    # v2.3.21: editorial-only rolling freshness, opt-in from runtime.
    # Preserve the old day fence by default for monitoring / external callers.
    # Historical backlog remains protected by runtime-start and checkpoint rules.
    if rolling_window_hours:
        current = now if now is not None else datetime.now().astimezone()
        if current.tzinfo is None:
            return "CLOCK_UNVERIFIED"
        published = _aware(source_published_at)
        started = _aware(runtime_started_at)
        if started is None:
            return "RUNTIME_START_UNVERIFIED"
        if published is None:
            return "SOURCE_DATE_UNVERIFIED"
        current_utc = current.astimezone(timezone.utc)
        if published > current_utc + timedelta(minutes=2):
            return "SOURCE_DATE_IN_FUTURE"
        max_hours = max(1, min(48, int(rolling_window_hours)))
        if published < current_utc - timedelta(hours=max_hours):
            return "SOURCE_TOO_OLD_2321"
        if published >= started:
            if discovered_at is not None:
                discovered = _aware(discovered_at)
                if not discovered or discovered < started or discovered > current_utc + timedelta(minutes=2):
                    return "SOURCE_DISCOVERY_UNVERIFIED_2321"
            return ""
        checkpoint = _aware(source_last_successful_check_at)
        if not checkpoint or not (checkpoint < started and
                                  timedelta(0) <= started - checkpoint <= timedelta(hours=2)):
            return "SOURCE_PREDATES_RUNTIME_START"
        if not (checkpoint <= published < started):
            return "SOURCE_PREDATES_RUNTIME_START"
        if discovered_at is not None:
            discovered = _aware(discovered_at)
            if not discovered or discovered < started or discovered > current_utc + timedelta(minutes=2):
                return "SOURCE_DISCOVERY_UNVERIFIED_2321"
        return ""
    reason = source_freshness_rejection(
        source_published_at, runtime_started_at, now=now
    )
    if reason != "SOURCE_PREDATES_RUNTIME_START":
        return reason
    published = _aware(source_published_at)
    started = _aware(runtime_started_at)
    checkpoint = _aware(source_last_successful_check_at)
    if not (published and started and checkpoint):
        return reason
    # No replay across a long offline period and no untrusted future checkpoint.
    if not (checkpoint < started and timedelta(0) <= started - checkpoint <= timedelta(hours=2)):
        return reason
    if not (checkpoint <= published < started):
        return reason
    current = now if now is not None else datetime.now().astimezone()
    if current.tzinfo is None or checkpoint.astimezone(current.tzinfo).date() != current.date():
        return reason
    if discovered_at is not None:
        discovered = _aware(discovered_at)
        if not discovered or discovered < started or discovered > current.astimezone(timezone.utc) + timedelta(minutes=2):
            return reason
    return ""


def strict_runtime_source_rejection_2367(
    source_published_at: str, runtime_started_at: str,
    source_last_successful_check_at: str = "", *,
    discovered_at: str | None = None, now: datetime | None = None,
    rolling_window_hours: int = 0, allow_prestart: bool = False, current_day_only: bool = False,
) -> str:
    """Owner 2.3.67: no restart gap or inherited pre-start news.

    The legacy checkpoint argument is deliberately ignored. Existing source
    date, age, day, and discovery checks remain in force.
    """
    source = _aware(source_published_at)
    started = _aware(runtime_started_at)
    if allow_prestart and rolling_window_hours:
        # 2.3.85 creative-only continuation: real age, verified timestamps,
        # no delivery bypass. Discovery may precede a software restart.
        current = now if now is not None else datetime.now().astimezone()
        if current.tzinfo is None: return "CLOCK_UNVERIFIED"
        if started is None: return "RUNTIME_START_UNVERIFIED"
        if source is None: return "SOURCE_DATE_UNVERIFIED"
        current_utc=current.astimezone(timezone.utc)
        if source > current_utc+timedelta(minutes=2): return "SOURCE_DATE_IN_FUTURE"
        if current_day_only and source.astimezone(current.tzinfo).date() != current.date(): return "SOURCE_NOT_CURRENT_DAY"
        if source < current_utc-timedelta(hours=max(1,min(24,int(rolling_window_hours)))): return "SOURCE_TOO_OLD_2321"
        if discovered_at is not None:
            discovered=_aware(discovered_at)
            if not discovered or discovered>current_utc+timedelta(minutes=2): return "SOURCE_DISCOVERY_UNVERIFIED_2321"
        return ""
    if source is not None and started is not None and source < started:
        return "SOURCE_PREDATES_RUNTIME_START"
    return restart_source_rejection(source_published_at, runtime_started_at, "",
        discovered_at=discovered_at, now=now, rolling_window_hours=rolling_window_hours)
