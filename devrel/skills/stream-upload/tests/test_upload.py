"""The plan and run commands, with a stand-in for YouTube."""
import contextlib
import io
import json
import os
import stat
import sys
import tempfile
import unittest
from datetime import datetime
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "scripts"))

import batch  # noqa: E402
import upload  # noqa: E402
import youtube  # noqa: E402

CHANNEL = "UC_kRIqFHtN8ccB_mTmHyGDg"
NOW = datetime.fromisoformat("2026-11-26T14:00:00-05:00")


class FakeClient:
    """YouTube, as far as upload.py can tell. Keeps what was uploaded."""

    def __init__(self):
        self.channels, self.existing = [CHANNEL], []
        self.started, self.sent, self.thumbs, self.videos = [], [], [], {}
        self.send_errors, self.thumb_error, self.on_send = {}, None, None
        self.sessions = {}  # session -> finished video id, None, or an exception

    def channel_ids(self):
        return self.channels

    def uploads(self):
        return self.existing

    def start(self, meta, size):
        self.started.append(meta)
        return f"SESSION-{meta['snippet']['title']}"

    def finished(self, session, size):
        got = self.sessions.get(session)
        if isinstance(got, Exception):
            raise got
        return got

    def send(self, session, path, progress):
        if self.on_send:
            self.on_send()
        self.sent.append(os.path.basename(path))
        if path in self.send_errors:
            raise self.send_errors[path]
        progress(100)
        vid = "ID-" + os.path.basename(path)
        self.videos[vid] = {"id": vid, "status": dict(self.started[-1]["status"]) if self.started else {}}
        return vid

    def set_thumbnail(self, video_id, path):
        if self.thumb_error:
            raise self.thumb_error
        self.thumbs.append(video_id)

    def video(self, video_id):
        return self.videos[video_id]


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        p = mock.patch.object(youtube, "CONFIG", os.path.join(self.dir, "config"))
        p.start()
        self.addCleanup(p.stop)
        os.mkdir(youtube.CONFIG)
        self.client = FakeClient()
        self.clock = None
        self.batch = os.path.join(self.dir, "batch.json")
        self.items = [self.item("stream", "a.mp4", "A", "2026-11-27T10:00:00-05:00"),
                      self.item("short", "b.mp4", "B", "2026-11-27T10:30:00-05:00"),
                      self.item("short", "c.mp4", "C", "2026-11-30T10:00:00-05:00")]

    def file(self, name, data="x"):
        path = os.path.join(self.dir, name)
        with open(path, "w") as f:
            f.write(data)
        return path

    def item(self, kind, name, title, when):
        return {"kind": kind, "file": self.file(name), "title": title, "description": "D", "tags": ["t"],
                "thumbnail": self.file("a.jpg") if kind == "stream" else None, "studio_thumbnail": None,
                "publish_at": when, "problems": []}

    def saved(self):
        with open(os.path.join(youtube.CONFIG, "uploads.json")) as f:
            return json.load(f)

    def call(self, *args, now=NOW):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = upload.main(list(args), self.client, self.clock or (lambda: now))
        return code, out.getvalue()

    def run_batch(self, now=NOW):
        with open(self.batch, "w") as f:
            json.dump({"raw": "/raw.mp4", "items": self.items}, f)
        return self.call("run", self.batch, now=now)


class RunTest(Case):
    def assertStopped(self, result, code):
        self.assertEqual(result[0], 1)
        self.assertIn(f"ERROR: {code}", result[1])
        self.assertEqual((self.client.started, self.client.sent), ([], []))

    def test_uploads_everything(self):
        code, out = self.run_batch()
        self.assertEqual(code, 0)
        self.assertEqual(self.client.sent, ["a.mp4", "b.mp4", "c.mp4"])
        self.assertEqual(self.client.thumbs, ["ID-a.mp4"])
        self.assertEqual(out.count("DONE"), 3)
        self.assertIn("https://studio.youtube.com/video/ID-a.mp4/edit", out)
        self.assertNotIn("NOTE", out)
        self.assertNotIn("SESSION", out)

    def test_wrong_channel(self):
        self.client.channels = ["UCother"]
        self.assertStopped(self.run_batch(), "WRONG_CHANNEL")

    def test_run_refuses_flagged(self):
        self.client.existing = [{"id": "x", "title": "c", "privacy": "public", "publish_at": None}]
        self.assertStopped(self.run_batch(), "PROBLEMS")

    def test_run_checks_the_edited_batch(self):
        self.items[2]["title"] = "x" * 101
        self.assertStopped(self.run_batch(), "PROBLEMS")

    def test_run_refuses_bad_time(self):
        for bad in (None, "soon", "2026-11-30T10:00:00"):
            self.items[2]["publish_at"] = bad
            self.assertStopped(self.run_batch(), "PROBLEMS")

    def test_run_refuses_past_time(self):
        self.assertStopped(self.run_batch(now=datetime.fromisoformat("2026-11-27T10:20:00-05:00")), "TOO_SOON")

    def test_run_metadata(self):
        self.run_batch()
        self.assertEqual(self.client.started[0], {
            "snippet": {"title": "A", "description": "D", "tags": ["t"], "categoryId": "28",
                        "defaultLanguage": "en", "defaultAudioLanguage": "en-US"},
            "status": {"privacyStatus": "private", "publishAt": "2026-11-27T15:00:00Z",
                       "selfDeclaredMadeForKids": False, "embeddable": True, "publicStatsViewable": True,
                       "license": "youtube"}})

    def test_session_saved_first(self):
        seen = []
        self.client.on_send = lambda: seen.append(self.saved())
        self.run_batch()
        self.assertEqual(seen[0][self.items[0]["file"]]["session"], "SESSION-A")
        path = os.path.join(youtube.CONFIG, "uploads.json")
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)

    def test_rerun_skips_done(self):
        self.run_batch()
        self.client.existing = [{"id": "x", "title": t, "privacy": "private", "publish_at": None} for t in "ABC"]
        code, out = self.run_batch(now=datetime.fromisoformat("2026-11-27T10:20:00-05:00"))
        self.assertEqual((code, len(self.client.sent), out.count("DONE")), (0, 3, 3))
        self.assertEqual(self.client.thumbs, ["ID-a.mp4"])

    def test_changed_file(self):
        self.run_batch()
        self.client.started, self.client.sent = [], []
        self.file("a.mp4", "longer")
        result = self.run_batch()
        self.assertStopped(result, "PROBLEMS")
        self.assertIn("changed since it was uploaded", result[1])

    def interrupted(self):
        """A run that died while sending the only video."""
        self.items = self.items[:1]
        self.client.send_errors = {self.items[0]["file"]: KeyboardInterrupt()}
        with self.assertRaises(KeyboardInterrupt):
            self.run_batch()
        self.client.send_errors = {}

    def test_resumes_saved_session(self):
        self.interrupted()
        code, _ = self.run_batch()
        self.assertEqual((code, len(self.client.started), len(self.client.sent)), (0, 1, 2))

    def test_finished_session_is_kept(self):
        self.interrupted()
        self.client.sessions = {"SESSION-A": "ID-done"}
        self.client.videos["ID-done"] = {"status": self.client.started[0]["status"]}
        self.client.existing = [{"id": "ID-done", "title": "A", "privacy": "private", "publish_at": None}]
        code, out = self.run_batch()
        self.assertEqual((code, len(self.client.sent)), (0, 1))
        self.assertIn("DONE", out)
        self.assertEqual(self.client.thumbs, ["ID-done"])

    def test_changed_time_starts_a_new_session(self):
        self.interrupted()
        self.items[0]["publish_at"] = "2026-12-01T10:00:00-05:00"
        self.run_batch()
        self.assertEqual([m["status"]["publishAt"] for m in self.client.started],
                         ["2026-11-27T15:00:00Z", "2026-12-01T15:00:00Z"])

    def test_session_expired(self):
        self.interrupted()
        self.client.sessions = {"SESSION-A": youtube.ApiError(404, "notFound")}
        code, out = self.run_batch()
        self.assertEqual((code, len(self.client.started), len(self.client.sent)), (1, 1, 1))
        self.assertIn("FAILED", out)
        self.assertNotIn(self.items[0]["file"], self.saved())

    def test_session_expires_while_sending(self):
        self.items = self.items[:1]
        self.client.send_errors = {self.items[0]["file"]: youtube.ApiError(404, "notFound")}
        code, out = self.run_batch()
        self.assertEqual((code, self.saved()), (1, {}))
        self.assertIn("FAILED", out)

    def test_one_failure(self):
        self.client.send_errors = {self.items[1]["file"]: youtube.ApiError(403, "quotaExceeded")}
        code, out = self.run_batch()
        self.assertEqual(code, 1)
        self.assertEqual(self.client.sent, ["a.mp4", "b.mp4", "c.mp4"])
        self.assertIn("quotaExceeded", out)
        self.assertEqual((out.count("DONE"), out.count("FAILED")), (2, 1))

    def test_thumbnail_failure(self):
        self.client.thumb_error = youtube.ApiError(403, "forbidden")
        code, out = self.run_batch()
        self.assertEqual((code, out.count("DONE")), (0, 3))
        self.assertIn("thumbnail wasn't set", out)

    def test_second_run_refused_while_one_is_going(self):
        inner = []
        self.client.on_send = lambda: inner.append(self.run_batch()) if not inner else None
        code, out = self.run_batch()
        self.assertIn("ERROR: RUNNING", inner[0][1])
        self.assertEqual((code, len(self.client.started)), (0, 3))

    def test_run_refuses_wrong_offset(self):
        self.items[2]["publish_at"] = "2027-03-15T10:00:00-05:00"  # Toronto is -04:00 by then
        self.assertStopped(self.run_batch(), "PROBLEMS")

    def test_time_runs_out_before_a_start(self):
        times = {"now": NOW}
        self.clock = lambda: times["now"]
        self.client.on_send = lambda: times.update(now=datetime.fromisoformat("2026-11-27T10:20:00-05:00"))
        self.items[0]["publish_at"] = "2026-11-30T11:00:00-05:00"
        code, out = self.run_batch()
        self.assertEqual((code, self.client.sent), (1, ["a.mp4"]))  # b is late, and c waits for a new plan
        self.assertEqual(out.count("FAILED"), 2)

    def test_time_runs_out_while_sending(self):
        times = {"now": NOW}
        self.clock = lambda: times["now"]
        self.items = self.items[:1]

        def send(session, path, progress):
            times["now"] = datetime.fromisoformat("2026-11-27T10:00:00-05:00")
            progress(50)
            self.fail("sent the last chunk after the publish time")

        self.client.send = send
        code, out = self.run_batch()
        self.assertEqual((code, self.saved()), (1, {}))
        self.assertIn("FAILED", out)

    def test_forget(self):
        self.run_batch()
        path = self.items[0]["file"]
        code, out = self.call("forget", path)
        self.assertEqual(code, 0)
        self.assertNotIn(path, self.saved())
        self.assertEqual(len(self.saved()), 2)
        self.assertEqual(self.call("forget", path)[0], 1)

    def test_reports_different_schedule(self):
        self.items = self.items[:1]
        self.client.video = lambda v: {"status": {"privacyStatus": "private", "publishAt": "2026-11-28T15:00:00Z"}}
        self.assertIn("NOTE", self.run_batch()[1])

    def test_reports_public_too_early(self):
        self.items = self.items[:1]
        self.client.video = lambda v: {"status": {"privacyStatus": "public"}}
        self.assertIn("NOTE", self.run_batch()[1])
        later = datetime.fromisoformat("2026-11-27T10:05:00-05:00")
        self.assertNotIn("NOTE", self.run_batch(now=later)[1])

    def test_sign_in_needed(self):
        self.client.channel_ids = mock.Mock(side_effect=youtube.SignInNeeded("no token.json"))
        self.assertStopped(self.run_batch(), "SIGN_IN")


class PlanTest(Case):
    def plan(self):
        with mock.patch.object(batch, "collect", return_value=self.items):
            code, out = self.call("plan", "/x/2026-11-26 10-25-59.mp4", "--out", self.batch)
        if not os.path.exists(self.batch):
            return code, out, None
        with open(self.batch) as f:
            return code, out, json.load(f)["items"]

    def test_plan(self):
        self.client.existing = [
            {"id": "1", "title": "b", "privacy": "public", "publish_at": None},
            # 02:00 UTC on Dec 1 is Nov 30 in Toronto
            {"id": "2", "title": "Other", "privacy": "private", "publish_at": "2026-12-01T02:00:00Z"}]
        code, out, items = self.plan()
        self.assertEqual(code, 0)
        self.assertEqual([i["publish_at"] for i in items], [
            "2026-11-27T10:00:00-05:00", "2026-11-27T10:30:00-05:00", "2026-12-01T10:00:00-05:00"])
        self.assertIn("already on the channel", items[1]["problems"][0])
        self.assertIn("already on the channel", out)

    def test_plan_leaves_out_uploaded(self):
        self.items = self.items[:2]
        self.run_batch()
        self.items.append(self.item("short", "c.mp4", "C", None))
        _, out, items = self.plan()
        self.assertEqual([i["title"] for i in items], ["C"])
        self.assertEqual(out.count("UPLOADED"), 2)

    def test_plan_flags_changed_file(self):
        self.items = self.items[:1]
        self.run_batch()
        self.file("a.mp4", "longer")
        _, out, items = self.plan()
        self.assertIn("changed since it was uploaded", items[0]["problems"][0])

    def test_replan_keeps_first_short_30_minutes_after(self):
        everything, self.items = self.items, self.items[:1]
        self.run_batch()
        self.items = everything
        self.assertEqual([i["publish_at"] for i in self.plan()[2]],
                         ["2026-11-27T10:30:00-05:00", "2026-11-30T10:00:00-05:00"])

    def test_replan_when_first_short_is_already_up(self):
        everything, self.items = self.items, self.items[:2]
        self.run_batch()
        self.items = everything
        self.client.existing = [
            {"id": "1", "title": "A", "privacy": "private", "publish_at": "2026-11-27T15:00:00Z"},
            {"id": "2", "title": "B", "privacy": "private", "publish_at": "2026-11-27T15:30:00Z"}]
        self.assertEqual([i["publish_at"] for i in self.plan()[2]], ["2026-11-30T10:00:00-05:00"])

    def test_plan_wrong_channel(self):
        self.client.channels = []
        code, out, items = self.plan()
        self.assertEqual((code, items), (1, None))
        self.assertIn("ERROR: WRONG_CHANNEL", out)

    def test_plan_unknown_raw(self):
        with mock.patch.object(batch, "collect", side_effect=ValueError("no record of it")):
            code, out = self.call("plan", "/x/2026-11-26.mp4", "--out", self.batch)
        self.assertEqual(code, 1)
        self.assertIn("ERROR: PROBLEMS no record of it", out)


if __name__ == "__main__":
    unittest.main()
