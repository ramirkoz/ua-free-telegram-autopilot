"""Predict the next CTRL+UA slot without changing delivery state or cadence."""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from .freshness_fence_241 import _aware


def next_slot(channel, last="", *, now=None, ahead=0):
    from .publisher import _inside_window, _parse_time, dt_time
    local = ZoneInfo("Europe/Kyiv")
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        raise ValueError("CLOCK_UNVERIFIED")
    slot = current.astimezone(timezone.utc)
    gap = timedelta(minutes=max(0, int(channel.min_publish_interval_minutes)))
    previous = _aware(last)
    if previous:
        slot = max(slot, previous + gap)
    for index in range(ahead + 1):
        if index:
            slot += gap
        wall = slot.astimezone(local)
        if not channel.publish_24h and not _inside_window(channel.publish_start, channel.publish_end, wall):
            opening = _parse_time(channel.publish_start, dt_time(7, 0))
            start = datetime.combine(wall.date(), opening, local)
            if start <= wall:
                start += timedelta(days=1)
            slot = start.astimezone(timezone.utc)
    return slot


def fits(channel, stamp, slot):
    published = _aware(stamp)
    hours = min(24, max(1, int(channel.max_age_hours or 24)))
    return bool(published and published + timedelta(hours=hours) >= slot)


def capacity(store, channel, *, now=None):
    """Count only READY rows which can be delivered before source expiry."""
    current = now or datetime.now(timezone.utc)
    last = store.last_published_at(1)
    count = 0
    for row in store.ready_articles(1):
        if row['blocked_by'] != 'NONE':
            continue
        stamp = row['source_published_at']
        instant = _aware(stamp)
        if not instant or instant > current.astimezone(timezone.utc) + timedelta(minutes=2):
            continue
        if fits(channel, stamp, next_slot(channel, last, now=current, ahead=count)):
            count += 1
            if count >= 2:
                break
    return count
