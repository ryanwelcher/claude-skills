"""Google sign-in and resumable uploads, against a local server that plays YouTube."""
import contextlib
import http.server
import io
import json
import os
import stat
import sys
import tempfile
import threading
import unittest
import urllib.parse
import urllib.request
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "scripts"))

import youtube  # noqa: E402

MB = 1024 * 1024
CHUNK = 8 * MB


class Fake(http.server.BaseHTTPRequestHandler):
    """Answers from server.replies (a list of (status, headers, body)) in order,
    and logs each request as (method, path, headers, body)."""

    def handle_any(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if self.path.startswith("/token"):
            status, headers, reply = self.server.token_reply
        else:
            self.server.log.append((self.command, self.path, dict(self.headers), body))
            status, headers, reply = self.server.replies.pop(0)
        data = json.dumps(reply).encode()
        self.send_response(status)
        for k, v in headers.items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_GET = do_POST = do_PUT = handle_any

    def log_message(self, *a):
        pass


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Fake)
        self.server.log, self.server.replies = [], []
        self.server.token_reply = (200, {}, {"access_token": "ACCESS-SECRET", "expires_in": 3600,
                                             "refresh_token": "REFRESH-SECRET"})
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.base = f"http://127.0.0.1:{self.server.server_port}"
        for name, value in {"API": self.base + "/api", "UPLOAD": self.base + "/upload",
                            "TOKEN_URL": self.base + "/token", "CONFIG": self.dir, "WAITS": (0,) * 5}.items():
            p = mock.patch.object(youtube, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.write("client_secret.json", {"installed": {"client_id": "ID", "client_secret": "CLIENT-SECRET"}})
        self.write("token.json", {"refresh_token": "REFRESH-SECRET"})
        self.session = self.base + "/session?upload_id=SESSION-SECRET"

    def write(self, name, data):
        with open(os.path.join(self.dir, name), "w") as f:
            json.dump(data, f)

    def video(self, size):
        path = os.path.join(self.dir, "v.mp4")
        with open(path, "wb") as f:
            f.write(os.urandom(size))
        return path

    def send(self, path, *replies):
        self.server.replies[:] = replies
        seen = []
        vid = youtube.Client().send(self.session, path, seen.append)
        self.assertEqual(self.server.replies, [], "not every reply was used")
        return vid, seen


class SendTest(Case):
    def ranges(self):
        return [r[2]["Content-Range"] for r in self.server.log]

    def test_send_chunks(self):
        path = self.video(20 * MB)
        vid, seen = self.send(path, (308, {}, {}), (308, {"Range": f"bytes=0-{CHUNK - 1}"}, {}),
                              (308, {"Range": f"bytes=0-{2 * CHUNK - 1}"}, {}), (200, {}, {"id": "VID"}))
        self.assertEqual(vid, "VID")
        self.assertEqual(self.ranges(), ["bytes */20971520", "bytes 0-8388607/20971520",
                                         "bytes 8388608-16777215/20971520", "bytes 16777216-20971519/20971520"])
        with open(path, "rb") as f:
            self.assertEqual(b"".join(r[3] for r in self.server.log), f.read())
        self.assertEqual(seen[-1], 100)

    def test_resume_partial(self):
        self.send(self.video(10 * MB), (308, {"Range": "bytes=0-8388607"}, {}), (201, {}, {"id": "VID"}))
        self.assertEqual(self.ranges()[1], "bytes 8388608-10485759/10485760")

    def test_resume_finished_session(self):
        vid, _ = self.send(self.video(MB), (200, {}, {"id": "VID"}))
        self.assertEqual(vid, "VID")
        self.assertEqual([r[3] for r in self.server.log], [b""])

    def test_retry_500(self):
        vid, _ = self.send(self.video(10 * MB), (308, {}, {}), (503, {}, {}),
                           (308, {"Range": "bytes=0-1048575"}, {}), (200, {}, {"id": "VID"}))
        self.assertEqual(vid, "VID")
        self.assertEqual(self.ranges()[2:], ["bytes */10485760", "bytes 1048576-9437183/10485760"])

    def test_gives_up_after_5_retries(self):
        with self.assertRaises(youtube.ApiError):
            self.send(self.video(MB), *[(503, {}, {})] * 6)
        self.assertEqual(len(self.server.log), 6)

    def test_session_gone(self):
        with self.assertRaises(youtube.ApiError) as e:
            self.send(self.video(MB), (404, {}, {}))
        self.assertEqual(e.exception.status, 404)

    def test_error_hides_secrets(self):
        with self.assertRaises(youtube.ApiError) as e:
            self.send(self.video(MB), (403, {}, {"error": {"message": f"bad {self.session} ACCESS-SECRET",
                                                           "errors": [{"reason": "quotaExceeded"}]}}))
        self.assertEqual(e.exception.reason, "quotaExceeded")
        self.assertNotIn("SECRET", str(e.exception))


    def test_finished(self):
        client = youtube.Client()
        self.server.replies[:] = [(308, {}, {}), (200, {}, {"id": "VID"}), (404, {}, {})]
        self.assertIsNone(client.finished(self.session, 5))
        self.assertEqual(client.finished(self.session, 5), "VID")
        with self.assertRaises(youtube.ApiError):
            client.finished(self.session, 5)
        self.assertEqual(self.ranges(), ["bytes */5"] * 3)


class ApiTest(Case):
    def test_channel_ids(self):
        self.server.replies[:] = [(200, {}, {"items": [{"id": "UC1"}]})]
        self.assertEqual(youtube.Client().channel_ids(), ["UC1"])
        self.assertEqual(self.server.log[0][2]["Authorization"], "Bearer ACCESS-SECRET")

    def test_uploads(self):
        def page(a, b, **kw):
            return (200, {}, {"items": [{"contentDetails": {"videoId": f"v{i}"}} for i in range(a, b)], **kw})

        def videos(a, b):
            return (200, {}, {"items": [{"id": f"v{i}", "snippet": {"title": f"T{i}"}, "status": {
                "privacyStatus": "private", "publishAt": "2026-12-03T15:00:00Z"}} for i in range(a, b)]})

        self.server.replies[:] = [
            (200, {}, {"items": [{"contentDetails": {"relatedPlaylists": {"uploads": "UU1"}}}]}),
            page(0, 50, nextPageToken="P2"), videos(0, 50), page(50, 60), videos(50, 60)]
        got = youtube.Client().uploads()
        self.assertEqual(len(got), 60)
        self.assertEqual(got[59], {"id": "v59", "title": "T59", "privacy": "private",
                                   "publish_at": "2026-12-03T15:00:00Z"})
        self.assertIn("pageToken=P2", self.server.log[3][1])

    def test_start(self):
        self.server.replies[:] = [(200, {"Location": self.session}, {})]
        meta = {"snippet": {"title": "T"}, "status": {"privacyStatus": "private"}}
        self.assertEqual(youtube.Client().start(meta, 123), self.session)
        method, path, headers, body = self.server.log[0]
        self.assertEqual((method, json.loads(body), headers["X-Upload-Content-Length"]), ("POST", meta, "123"))
        self.assertIn("uploadType=resumable", path)
        self.assertNotIn("notifySubscribers", path)

    def test_set_thumbnail(self):
        jpg = os.path.join(self.dir, "t.jpg")
        with open(jpg, "wb") as f:
            f.write(b"JPEG")
        self.server.replies[:] = [(200, {}, {})]
        youtube.Client().set_thumbnail("VID", jpg)
        self.assertIn("videoId=VID", self.server.log[0][1])
        self.assertEqual(self.server.log[0][3], b"JPEG")

    def test_video(self):
        self.server.replies[:] = [(200, {}, {"items": [{"id": "VID"}]})]
        self.assertEqual(youtube.Client().video("VID")["id"], "VID")

    def test_video_missing(self):
        self.server.replies[:] = [(200, {}, {"items": []})]
        with self.assertRaises(youtube.ApiError):
            youtube.Client().video("VID")

    def test_api_error(self):
        self.server.replies[:] = [(403, {}, {"error": {"message": "no", "errors": [{"reason": "forbidden"}]}})]
        with self.assertRaises(youtube.ApiError) as e:
            youtube.Client().channel_ids()
        self.assertEqual((e.exception.status, e.exception.reason), (403, "forbidden"))


class SignInTest(Case):
    def test_sign_in_needed(self):
        self.server.token_reply = (400, {}, {"error": "invalid_grant"})
        with self.assertRaises(youtube.SignInNeeded):
            youtube.Client().channel_ids()
        os.remove(os.path.join(self.dir, "token.json"))
        with self.assertRaises(youtube.SignInNeeded):
            youtube.Client().channel_ids()

    def sign_in(self, state=None):
        """Play the browser: follow the consent URL's redirect with a code."""
        def browser(args, **kw):
            q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(args[-1]).query))
            answer = urllib.parse.urlencode({"code": "CODE", "state": state or q["state"]})
            threading.Thread(target=lambda: urllib.request.urlopen(q["redirect_uri"] + "/?" + answer).read()).start()
            return mock.Mock(returncode=0)

        out = io.StringIO()
        with mock.patch("subprocess.run", browser), contextlib.redirect_stdout(out):
            youtube.sign_in()
        return out.getvalue()

    def test_token_mode(self):
        token = os.path.join(self.dir, "token.json")
        os.chmod(token, 0o644)
        self.server.token_reply = (200, {}, {"access_token": "A", "expires_in": 3600, "refresh_token": "NEW-SECRET"})
        out = self.sign_in()
        self.assertEqual(stat.S_IMODE(os.stat(token).st_mode), 0o600)
        with open(token) as f:
            self.assertEqual(json.load(f)["refresh_token"], "NEW-SECRET")
        self.assertIn("https://accounts.google.com/", out)
        self.assertNotIn("SECRET", out)

    def test_wrong_state(self):
        with self.assertRaises(youtube.SignInNeeded):
            self.sign_in(state="forged")
        with open(os.path.join(self.dir, "token.json")) as f:
            self.assertEqual(json.load(f)["refresh_token"], "REFRESH-SECRET")


if __name__ == "__main__":
    unittest.main()
