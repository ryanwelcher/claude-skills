"""When each video goes public."""
import os
import sys
import tempfile
import unittest
from datetime import date, datetime
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "scripts"))

import schedule  # noqa: E402

TORONTO = ZoneInfo("America/Toronto")
SETTINGS = {"timezone": "America/Toronto", "time": "10:00", "first_short_minutes": 30}


def at(text):
    return datetime.fromisoformat(text).replace(tzinfo=TORONTO)


def times(streamed, now, shorts, busy=(), stream=True):
    items = [{"kind": "stream"}] * stream + [{"kind": "short"} for _ in range(shorts)]
    items = [dict(i) for i in items]
    schedule.assign(items, date.fromisoformat(streamed), {date.fromisoformat(b) for b in busy}, at(now), SETTINGS)
    return [i["publish_at"] for i in items]


class AssignTest(unittest.TestCase):
    def test_thursday_stream(self):
        self.assertEqual(times("2026-11-26", "2026-11-26T14:00", 4), [
            "2026-11-27T10:00:00-05:00", "2026-11-27T10:30:00-05:00", "2026-11-30T10:00:00-05:00",
            "2026-12-01T10:00:00-05:00", "2026-12-02T10:00:00-05:00"])

    def test_friday_stream(self):
        self.assertEqual(times("2026-11-27", "2026-11-27T14:00", 0), ["2026-11-30T10:00:00-05:00"])

    def test_skips_busy_days(self):
        self.assertEqual(times("2026-11-26", "2026-11-26T14:00", 2, busy=["2026-11-27", "2026-11-30"]), [
            "2026-11-27T10:00:00-05:00", "2026-11-27T10:30:00-05:00", "2026-12-01T10:00:00-05:00"])

    def test_late(self):
        self.assertEqual(times("2026-11-26", "2026-12-02T11:00", 2, busy=["2026-12-03"]), [
            "2026-12-04T10:00:00-05:00", "2026-12-04T10:30:00-05:00", "2026-12-07T10:00:00-05:00"])

    def test_usual_day_but_too_late_in_the_morning(self):
        self.assertEqual(times("2026-11-26", "2026-11-27T09:50", 0), ["2026-11-30T10:00:00-05:00"])

    def test_shorts_only(self):
        self.assertEqual(times("2026-11-26", "2026-12-02T08:00", 2, busy=["2026-12-03"], stream=False), [
            "2026-12-04T10:00:00-05:00", "2026-12-07T10:00:00-05:00"])

    def test_dst(self):
        self.assertEqual(times("2027-03-10", "2027-03-10T14:00", 3), [
            "2027-03-11T10:00:00-05:00", "2027-03-11T10:30:00-05:00",
            "2027-03-12T10:00:00-05:00", "2027-03-15T10:00:00-04:00"])

    def test_now_in_another_timezone(self):
        # 03:00 UTC on Dec 3 is still Dec 2 in Toronto
        items = [{"kind": "short"}]
        schedule.assign(items, date(2026, 11, 26), set(), datetime.fromisoformat("2026-12-03T03:00+00:00"), SETTINGS)
        self.assertEqual(items[0]["publish_at"], "2026-12-03T10:00:00-05:00")


class HelpersTest(unittest.TestCase):
    def test_too_soon(self):
        for now, want in (("2026-11-27T09:46", True), ("2026-11-27T09:45", False), ("2026-11-27T10:05", True)):
            self.assertIs(schedule.too_soon("2026-11-27T10:00:00-05:00", at(now)), want, now)

    def test_stream_date_from_name(self):
        self.assertEqual(schedule.stream_date("/x/2026-11-26 10-25-59.mp4"), date(2026, 11, 26))

    def test_stream_date_from_file(self):
        with tempfile.NamedTemporaryFile(prefix="stream") as f:
            os.utime(f.name, (1795708800, 1795708800))  # 2026-11-26 16:00 UTC
            self.assertEqual(schedule.stream_date(f.name), date(2026, 11, 26))


if __name__ == "__main__":
    unittest.main()
