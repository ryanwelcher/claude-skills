"""Finding a stream's videos, their titles, descriptions and thumbnails."""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "scripts"))

import batch  # noqa: E402

SHORTS_TEXT = """12 - Second.mp4

Title:
Second: the sequel

Description:
Line one.

Line two.

#wordpress #shorts

02 - First.mp4

Title:
First

Description:
Other text.

#php
"""


def write(path, data="x"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(data if isinstance(data, str) else json.dumps(data))


class ParseTest(unittest.TestCase):
    def test_parse_final(self):
        got = batch.parse_final("Title:\nA: B\n\nDescription:\nOne\n\nTitle: not a header\n")
        self.assertEqual(got, {"title": "A: B", "description": "One\n\nTitle: not a header"})

    def test_parse_shorts(self):
        got = batch.parse_shorts(SHORTS_TEXT)
        self.assertEqual(got, {
            "12 - Second.mp4": {"title": "Second: the sequel",
                                "description": "Line one.\n\nLine two.\n\n#wordpress #shorts"},
            "02 - First.mp4": {"title": "First", "description": "Other text.\n\n#php"},
        })


class CollectTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = os.path.join(tmp.name, "Nov 26")
        self.root = os.path.join(tmp.name, "caches")
        self.raw = os.path.join(self.folder, "2026-11-26 10-25-59.mp4")
        self.final = self.path("renders", "File Name.mp4")
        for p in (self.raw, self.final, self.path("renders", "File Name.jpg"),
                  self.path("shorts", "12 - Second.mp4"), self.path("shorts", "12 - Second.jpg"),
                  self.path("shorts", "02 - First.mp4"), self.path("shorts", "02 - First.jpg")):
            write(p)
        write(self.path("renders", "youtube-description.txt"), "Title:\nReal: title\n\nDescription:\nHook\n")
        write(self.path("shorts", "shorts-descriptions.txt"), SHORTS_TEXT)
        write(self.path("shorts", "shorts.json"),
              {"clips": [{"file": "12 - Second.mp4"}, {"file": "02 - First.mp4"}]})
        write(os.path.join(self.root, "c1", "analysis.json"), {"raw": self.raw})
        write(os.path.join(self.root, "c1", "edit.json"), {"output": self.final})
        self.settings = batch.load_settings()

    def path(self, *parts):
        return os.path.join(self.folder, *parts)

    def collect(self, **kw):
        return batch.collect(self.raw, self.settings, root=self.root, **kw)

    def test_collect(self):
        items = self.collect()
        self.assertEqual([i["kind"] for i in items], ["stream", "short", "short"])
        self.assertEqual([i["title"] for i in items], ["Real: title", "Second: the sequel", "First"])
        self.assertEqual([i["problems"] for i in items], [[], [], []])
        self.assertEqual([i["publish_at"] for i in items], [None] * 3)
        self.assertEqual(items[0]["file"], self.final)
        self.assertEqual(items[0]["description"], "Hook")
        self.assertEqual(items[0]["thumbnail"], self.path("renders", "File Name.jpg"))
        self.assertIn("live coding", items[0]["tags"])
        self.assertIsNone(items[1]["thumbnail"])
        self.assertEqual(items[1]["studio_thumbnail"], self.path("shorts", "12 - Second.jpg"))
        self.assertIn("funny shorts", items[1]["tags"])

    def test_collect_shorts_only(self):
        self.assertEqual([i["kind"] for i in self.collect(shorts_only=True)], ["short", "short"])

    def test_missing_final(self):
        os.remove(self.final)
        self.assertIn("no rendered final", self.collect()[0]["problems"][0])

    def test_missing_stream_description(self):
        os.remove(self.path("renders", "youtube-description.txt"))
        self.assertIn("youtube-description.txt", " ".join(self.collect()[0]["problems"]))

    def test_missing_stream_thumbnail(self):
        os.remove(self.path("renders", "File Name.jpg"))
        self.assertIn("File Name.jpg", " ".join(self.collect()[0]["problems"]))

    def test_missing_short_entry_and_file(self):
        write(self.path("shorts", "shorts-descriptions.txt"), SHORTS_TEXT.split("02 - First.mp4")[0])
        os.remove(self.path("shorts", "12 - Second.mp4"))
        _, second, first = self.collect()
        self.assertIn("12 - Second.mp4", " ".join(second["problems"]))
        self.assertIn("shorts-descriptions.txt", " ".join(first["problems"]))

    def test_no_shorts(self):
        os.remove(self.path("shorts", "shorts.json"))
        self.assertEqual([i["kind"] for i in self.collect()], ["stream"])

    def test_unknown_raw(self):
        with self.assertRaisesRegex(ValueError, "nope.mp4"):
            batch.collect("/x/nope.mp4", self.settings, root=self.root)

    def test_cloud_only(self):
        with mock.patch("profiles.cloud_only", return_value=True):
            items = self.collect()
        for i in items:
            self.assertIn("available offline", " ".join(i["problems"]))


class CheckTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file = os.path.join(tmp.name, "v.mp4")
        self.thumb = os.path.join(tmp.name, "v.jpg")
        write(self.file)
        write(self.thumb)

    def check(self, **kw):
        return batch.check({"kind": "stream", "file": self.file, "title": "T", "description": "D",
                            "tags": ["a"], "thumbnail": self.thumb, **kw})

    def test_limits(self):
        self.assertEqual(self.check(title="x" * 100), [])
        self.assertEqual(len(self.check(title="x" * 101)), 1)
        self.assertEqual(self.check(description="é" * 2500), [])
        self.assertEqual(len(self.check(description="é" * 2500 + "x")), 1)
        self.assertEqual(len(self.check(title="a < b")), 1)
        self.assertEqual(len(self.check(description="a > b")), 1)
        self.assertEqual(len(self.check(title="  ")), 1)

    def test_tag_length(self):
        # 250 + comma + 249 = 500; a space adds 2 for the quotes
        self.assertEqual(self.check(tags=["x" * 250, "y" * 249]), [])
        self.assertEqual(len(self.check(tags=["x" * 250, "y" * 250])), 1)
        self.assertEqual(len(self.check(tags=["x" * 250, "y" * 247 + " y"])), 1)

    def test_thumbnail_size(self):
        write(self.thumb, "x" * (2 * 1024 * 1024 + 1))
        self.assertEqual(len(self.check()), 1)

    def test_no_thumbnail_on_purpose(self):
        self.assertEqual(self.check(thumbnail=None), [])

    def test_own_tags_fit(self):
        s = batch.load_settings()
        self.assertEqual(self.check(tags=s["stream_tags"]), [])
        self.assertEqual(self.check(tags=s["short_tags"]), [])

    def test_already_on_channel(self):
        items = [{"title": " My Title", "problems": []}, {"title": "New", "problems": []}]
        batch.flag_existing(items, {"my title "})
        self.assertTrue(items[0]["problems"][0].startswith("already on the channel"))
        self.assertEqual(items[1]["problems"], [])


if __name__ == "__main__":
    unittest.main()
