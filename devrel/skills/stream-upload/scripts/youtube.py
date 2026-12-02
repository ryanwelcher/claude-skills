"""The YouTube Data API: sign-in, reading the channel, and resumable uploads.

Standard library only. The client secret and token live in CONFIG, never in
the repo. Errors carry Google's status and reason only, because its messages
can repeat the session URL, which works like a password for that upload."""
import base64
import hashlib
import http.client
import http.server
import json
import os
import secrets
import subprocess
import time
import urllib.parse

API = "https://www.googleapis.com/youtube/v3"
UPLOAD = "https://www.googleapis.com/upload/youtube/v3"
TOKEN_URL = "https://oauth2.googleapis.com/token"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
SCOPE = "https://www.googleapis.com/auth/youtube"
CONFIG = os.path.expanduser("~/.config/stream-upload")
CHUNK = 8 * 1024 * 1024  # must be a multiple of 256 KiB
WAITS = (2, 4, 8, 16, 32)
SIGN_IN_SECONDS = 600


class ApiError(Exception):
    def __init__(self, status, reason):
        super().__init__(f"YouTube answered {status} ({reason})" if status else f"could not reach YouTube ({reason})")
        self.status = status
        self.reason = reason


class SignInNeeded(Exception):
    pass


def _http(method, url, headers=None, body=b""):
    """One request, never following redirects (urllib would treat a resumable
    upload's 308 as one). Returns status, headers and the parsed JSON."""
    u = urllib.parse.urlsplit(url)
    kind = http.client.HTTPSConnection if u.scheme == "https" else http.client.HTTPConnection
    conn = kind(u.netloc, timeout=120)
    try:
        conn.request(method, u.path + ("?" + u.query if u.query else ""), body, headers or {})
        r = conn.getresponse()
        data = r.read()
    finally:
        conn.close()
    try:
        parsed = json.loads(data) if data else {}
    except ValueError:
        parsed = {}
    return r.status, r.headers, parsed if isinstance(parsed, dict) else {}


def _reason(body):
    error = body.get("error")
    if isinstance(error, dict):
        return next((e["reason"] for e in error.get("errors", []) if e.get("reason")), error.get("status", "unknown"))
    return error or "unknown"


def _call(method, url, headers=None, body=b""):
    try:
        status, got, data = _http(method, url, headers, body)
    except (OSError, http.client.HTTPException) as e:
        raise ApiError(0, type(e).__name__) from None
    if status >= 300:
        raise ApiError(status, _reason(data))
    return got, data


def _load(name):
    try:
        with open(os.path.join(CONFIG, name)) as f:
            return json.load(f)
    except FileNotFoundError:
        raise SignInNeeded(f"no {name} in {CONFIG}") from None


def write_private(name, data):
    """Replace a file in CONFIG in one step, readable only by its owner."""
    path = os.path.join(CONFIG, name)
    tmp = path + ".tmp"
    if os.path.exists(tmp):
        os.remove(tmp)
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, path)


def _token(**fields):
    client = _load("client_secret.json")["installed"]
    fields.update(client_id=client["client_id"], client_secret=client["client_secret"])
    try:
        return _call("POST", TOKEN_URL, {"Content-Type": "application/x-www-form-urlencoded"},
                     urllib.parse.urlencode(fields).encode())[1]
    except ApiError as e:
        if e.reason == "invalid_grant":
            raise SignInNeeded("the sign-in has expired") from None
        raise


def sign_in():
    answer = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query))
            if "code" in q or "error" in q:
                answer.update(q)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"Done. Go back to the terminal.")

        def log_message(self, *a):
            pass

    client = _load("client_secret.json")["installed"]
    state, verifier = secrets.token_urlsafe(16), secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    with http.server.HTTPServer(("127.0.0.1", 0), Handler) as server:
        redirect = f"http://127.0.0.1:{server.server_port}"
        url = AUTH_URL + "?" + urllib.parse.urlencode({
            "client_id": client["client_id"], "redirect_uri": redirect, "response_type": "code", "scope": SCOPE,
            "access_type": "offline", "prompt": "consent select_account", "state": state,
            "code_challenge": challenge, "code_challenge_method": "S256"})
        print("URL", url, flush=True)
        subprocess.run(["open", url])
        deadline = time.monotonic() + SIGN_IN_SECONDS
        while not answer and time.monotonic() < deadline:
            server.timeout = max(0.1, deadline - time.monotonic())
            server.handle_request()
    if not answer:
        raise SignInNeeded("nobody approved the sign-in within 10 minutes")
    if "error" in answer or answer.get("state") != state:
        raise SignInNeeded(f"the sign-in was refused ({answer.get('error', 'wrong state')})")
    token = _token(grant_type="authorization_code", code=answer["code"], code_verifier=verifier, redirect_uri=redirect)
    if "refresh_token" not in token:
        raise SignInNeeded("Google sent no refresh token")
    write_private("token.json", {"refresh_token": token["refresh_token"]})


class Client:
    def __init__(self):
        self._access, self._expires = None, 0

    def _auth(self):
        if time.time() > self._expires - 300:
            token = _token(grant_type="refresh_token", refresh_token=_load("token.json")["refresh_token"])
            self._access, self._expires = token["access_token"], time.time() + token["expires_in"]
        return {"Authorization": "Bearer " + self._access}

    def _get(self, path, **query):
        return _call("GET", f"{API}/{path}?{urllib.parse.urlencode(query)}", self._auth())[1]

    def channel_ids(self):
        return [c["id"] for c in self._get("channels", part="id", mine="true").get("items", [])]

    def uploads(self):
        """The newest 200 videos, scheduled and private ones included."""
        channel = self._get("channels", part="contentDetails", mine="true")["items"][0]
        playlist = channel["contentDetails"]["relatedPlaylists"]["uploads"]
        out, page = [], {}
        for _ in range(4):
            got = self._get("playlistItems", part="contentDetails", playlistId=playlist, maxResults=50, **page)
            ids = [i["contentDetails"]["videoId"] for i in got.get("items", [])]
            if ids:
                for v in self._get("videos", part="snippet,status", id=",".join(ids), maxResults=50)["items"]:
                    out.append({"id": v["id"], "title": v["snippet"]["title"], "privacy": v["status"]["privacyStatus"],
                                "publish_at": v["status"].get("publishAt")})
            if "nextPageToken" not in got:
                break
            page = {"pageToken": got["nextPageToken"]}
        return out

    def video(self, video_id):
        items = self._get("videos", part="snippet,status", id=video_id).get("items")
        if not items:
            raise ApiError(404, "videoNotFound")
        return items[0]

    def start(self, meta, size):
        headers = {**self._auth(), "Content-Type": "application/json; charset=UTF-8",
                   "X-Upload-Content-Type": "video/mp4", "X-Upload-Content-Length": str(size)}
        return _call("POST", f"{UPLOAD}/videos?uploadType=resumable&part=snippet,status", headers,
                     json.dumps(meta).encode())[0]["Location"]

    def finished(self, session, size):
        """The video ID if this session's upload completed, None if it hasn't."""
        try:
            status, _, body = _http("PUT", session, {**self._auth(), "Content-Range": f"bytes */{size}"})
        except (OSError, http.client.HTTPException) as e:
            raise ApiError(0, type(e).__name__) from None
        if status == 308:
            return None
        if status not in (200, 201):
            raise ApiError(status, _reason(body))
        return body["id"]

    def send(self, session, path, progress):
        """Send the file, or the rest of it. Always asks the session how much
        it has first, so a finished upload is never sent twice."""
        size = os.path.getsize(path)
        offset, best, fails = None, 0, 0
        with open(path, "rb") as f:
            while True:
                if offset is None:
                    span, data = f"bytes */{size}", b""
                else:
                    f.seek(offset)
                    data = f.read(CHUNK)
                    span = f"bytes {offset}-{offset + len(data) - 1}/{size}"
                try:
                    status, headers, body = _http("PUT", session, {**self._auth(), "Content-Range": span}, data)
                except (OSError, http.client.HTTPException) as e:
                    status, headers, body = 0, {}, {"error": type(e).__name__}
                if status in (200, 201):
                    progress(100)
                    return body["id"]
                if status == 308:
                    got = headers.get("Range")
                    offset = int(got.rsplit("-", 1)[1]) + 1 if got else 0
                    if offset > best:
                        best, fails = offset, 0
                        progress(min(99, offset * 100 // size))
                        continue
                    if not data:
                        continue
                elif status and status < 500:
                    raise ApiError(status, _reason(body))
                if fails >= len(WAITS):
                    raise ApiError(status, _reason(body))
                time.sleep(WAITS[fails])
                fails += 1
                offset = None

    def set_thumbnail(self, video_id, path):
        with open(path, "rb") as f:
            _call("POST", f"{UPLOAD}/thumbnails/set?videoId={video_id}",
                  {**self._auth(), "Content-Type": "image/jpeg"}, f.read())
