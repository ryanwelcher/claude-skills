"""When each video goes public. The rules are in the stream-upload spec."""
import os
import re
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

MARGIN = timedelta(minutes=15)


def stream_date(raw):
    match = re.match(r"\d{4}-\d{2}-\d{2}", os.path.basename(raw))
    return date.fromisoformat(match[0]) if match else date.fromtimestamp(os.path.getmtime(raw))


def too_soon(publish_at, now):
    return datetime.fromisoformat(publish_at) - now < MARGIN


def _next_weekday(day, busy=frozenset()):
    day += timedelta(days=1)
    while day.weekday() > 4 or day in busy:
        day += timedelta(days=1)
    return day


def assign(items, streamed, busy, now, settings, stream_at=None, first_taken=False):
    """Set each item's publish_at. stream_at is for a stream that's already
    uploaded but not public yet: its shorts still follow it, and the first one
    still goes 30 minutes after it unless one is there already (first_taken)."""
    zone = ZoneInfo(settings["timezone"])
    hour = time.fromisoformat(settings["time"])
    today = now.astimezone(zone).date()

    def at(day):
        return datetime.combine(day, hour, zone)

    day = today
    shorts = [i for i in items if i["kind"] == "short"]
    for stream in (i for i in items if i["kind"] == "stream"):
        day = _next_weekday(streamed)  # his usual day, even if something else is on it
        if too_soon(at(day).isoformat(), now):
            day = _next_weekday(today, busy)
        stream["publish_at"] = at(day).isoformat()
        if shorts:
            first = at(day) + timedelta(minutes=settings["first_short_minutes"])
            shorts.pop(0)["publish_at"] = first.isoformat()
    if stream_at and stream_at > now and day == today:
        stream_at = stream_at.astimezone(zone)
        day = stream_at.date()
        first = stream_at + timedelta(minutes=settings["first_short_minutes"])
        if shorts and not first_taken and not too_soon(first.isoformat(), now):
            shorts.pop(0)["publish_at"] = first.isoformat()
    for short in shorts:
        day = _next_weekday(day, busy)
        short["publish_at"] = at(day).isoformat()
