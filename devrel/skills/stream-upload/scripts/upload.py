#!/usr/bin/env python3
"""Upload a stream's final and shorts to YouTube, private with a publish time.

  upload.py signin
  upload.py plan "<raw>" --out <batch.json> [--shorts-only]
  upload.py run <batch.json>
  upload.py forget <video file>

plan only reads. run uploads exactly what's in the batch file, so it must only
run after Ryan has approved that list. uploads.json remembers each file's
upload session and video ID, so a rerun resumes or skips."""
import argparse
import contextlib
import fcntl
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import batch
import schedule
import youtube


class Stop(Exception):
    def __init__(self, code, message):
        super().__init__(f"ERROR: {code} {message}")


class Late(Exception):
    pass


@contextlib.contextmanager
def _lock():
    """One run at a time: two would upload the same files twice."""
    with open(os.path.join(youtube.CONFIG, "lock"), "w") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Stop("RUNNING", "another upload is still going") from None
        yield


def _load_uploads():
    try:
        with open(os.path.join(youtube.CONFIG, "uploads.json")) as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


def _save_uploads(uploads):
    youtube.write_private("uploads.json", uploads)


def _check_channel(client, settings):
    ids = client.channel_ids()
    if settings["channel_id"] not in ids:
        raise Stop("WRONG_CHANNEL", f"signed in to {', '.join(ids) or 'no channel'}, not {settings['channel_id']}")


def _utc(text):
    return datetime.fromisoformat(text).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _meta(item, settings):
    return {
        "snippet": {"title": item["title"], "description": item["description"], "tags": item["tags"],
                    "categoryId": settings["category_id"], "defaultLanguage": settings["language"],
                    "defaultAudioLanguage": settings["audio_language"]},
        "status": {"privacyStatus": "private", "publishAt": _utc(item["publish_at"]),
                   "selfDeclaredMadeForKids": False, "embeddable": True, "publicStatsViewable": True,
                   "license": "youtube"}}


def _time_problem(item, settings):
    try:
        when = datetime.fromisoformat(item["publish_at"])
    except (TypeError, ValueError):
        when = None
    if when is None or when.tzinfo is None:
        return [f"publish time must look like 2026-11-27T10:00:00-05:00, not {item['publish_at']}"]
    local = when.astimezone(ZoneInfo(settings["timezone"]))
    if when.utcoffset() != local.utcoffset():
        return [f"{item['publish_at']} has the wrong offset for that date, it would go out at {local:%H:%M}"]
    return []


def _size(path):
    return os.path.getsize(path) if path and os.path.exists(path) else None


def plan(args, client, now):
    settings = batch.load_settings()
    _check_channel(client, settings)
    uploads = _load_uploads()
    items, stream_at = [], None
    for item in batch.collect(args.raw, settings, args.shorts_only):
        entry = uploads.get(item["file"], {})
        if entry.get("video_id") and entry["size"] == _size(item["file"]):
            print(f"UPLOADED {item['title']} https://studio.youtube.com/video/{entry['video_id']}/edit")
            if item["kind"] == "stream":
                stream_at = datetime.fromisoformat(entry["meta"]["status"]["publishAt"])
            continue
        if entry and entry["size"] != _size(item["file"]):
            item["problems"].append("changed since it was uploaded" + (
                f" as https://studio.youtube.com/video/{entry['video_id']}/edit" if entry.get("video_id") else ""))
        items.append(item)
    existing = client.uploads()
    batch.flag_existing(items, {v["title"] for v in existing})
    zone = ZoneInfo(settings["timezone"])
    scheduled = {datetime.fromisoformat(v["publish_at"]) for v in existing
                 if v["privacy"] == "private" and v["publish_at"]}
    first_taken = bool(stream_at) and stream_at + timedelta(minutes=settings["first_short_minutes"]) in scheduled
    schedule.assign(items, schedule.stream_date(args.raw), {t.astimezone(zone).date() for t in scheduled}, now,
                    settings, stream_at, first_taken)
    with open(args.out, "w") as f:
        json.dump({"raw": os.path.abspath(args.raw), "items": items}, f, indent=1, ensure_ascii=False)
    for n, item in enumerate(items, 1):
        when = datetime.fromisoformat(item["publish_at"]).strftime("%a %b %d %Y, %H:%M")
        print(f"{n}. [{item['kind']}] {item['title'] or '(no title)'} | {when}")
        for problem in item["problems"]:
            print(f"   PROBLEM {problem}")
    return 0


def _settle_sessions(items, uploads, client, settings):
    """Ask each saved session whether it finished. An unfinished one whose
    details have changed since is dropped: it carries the old publish time, and
    an upload that never finished never becomes a video. Returns the files
    whose session YouTube no longer knows."""
    expired = set()
    for item in items:
        entry = uploads.get(item["file"])
        if not entry or entry.get("video_id"):
            continue
        try:
            entry["video_id"] = client.finished(entry["session"], entry["size"])
        except youtube.ApiError as e:
            if e.status not in (404, 410):
                raise
            expired.add(item["file"])
            del uploads[item["file"]]
            continue
        if not entry["video_id"] and not _time_problem(item, settings) and entry["meta"] != _meta(item, settings):
            del uploads[item["file"]]
    _save_uploads(uploads)
    return expired


def _report(item, entry, client, now):
    """Set the thumbnail if it isn't yet, read the video back, print the result."""
    video_id = entry["video_id"]
    notes = []
    if item.get("thumbnail") and not entry.get("thumbnail"):
        try:
            client.set_thumbnail(video_id, item["thumbnail"])
            entry["thumbnail"] = True
        except (youtube.ApiError, OSError) as e:
            notes.append(f"the thumbnail wasn't set: {e}")
    try:
        status = client.video(video_id)["status"]
        want = _utc(item["publish_at"])
        published = status["privacyStatus"] == "public" and datetime.fromisoformat(item["publish_at"]) <= now
        if not published and (status["privacyStatus"], status.get("publishAt")) != ("private", want):
            notes.append(f"YouTube has it as {status['privacyStatus']}, publishing {status.get('publishAt')}, "
                         f"not private, publishing {want}")
    except youtube.ApiError as e:
        notes.append(f"couldn't read it back: {e}")
    print(f"DONE {item['title']} https://studio.youtube.com/video/{video_id}/edit {item['publish_at']}", flush=True)
    for note in notes:
        print(f"   NOTE {note}", flush=True)


def run(args, client, clock):
    now, settings = clock(), batch.load_settings()
    with open(args.batch) as f:
        items = json.load(f)["items"]
    _check_channel(client, settings)
    uploads = _load_uploads()
    changed = [i["file"] for i in items if i["file"] in uploads and uploads[i["file"]]["size"] != _size(i["file"])]
    if changed:
        raise Stop("PROBLEMS", "changed since it was uploaded: " + ", ".join(changed))
    expired = _settle_sessions(items, uploads, client, settings)

    pending = [i for i in items if not uploads.get(i["file"], {}).get("video_id") and i["file"] not in expired]
    for item in pending:
        item["problems"] = batch.check(item) + _time_problem(item, settings)
    if pending:
        batch.flag_existing(pending, {v["title"] for v in client.uploads()})
    problems = [f"{i['title']}: {p}" for i in pending for p in i["problems"]]
    if problems:
        raise Stop("PROBLEMS", "nothing was uploaded\n" + "\n".join(problems))
    soon = [i["title"] for i in pending if schedule.too_soon(i["publish_at"], now)]
    if soon:
        raise Stop("TOO_SOON", "nothing was uploaded, these are under 15 minutes away or past: " + ", ".join(soon))

    failed = late = False
    for item in items:
        path, title = item["file"], item["title"]
        if path in expired:
            failed = True
            print(f"FAILED {title}: its earlier upload expired, check Studio before running this again", flush=True)
            continue
        def progress(pct):
            # Stopping before the last chunk means no video: past its time, it would go public at once
            if pct < 100 and datetime.fromisoformat(item["publish_at"]) <= clock():
                raise Late
            print(f"   {title}: {pct}%", flush=True)

        try:
            if not uploads.get(path, {}).get("video_id"):
                if late or schedule.too_soon(item["publish_at"], clock()):
                    raise Late
                if path not in uploads:
                    meta, size = _meta(item, settings), os.path.getsize(path)
                    uploads[path] = {"size": size, "meta": meta, "session": client.start(meta, size), "video_id": None}
                    _save_uploads(uploads)
                uploads[path]["video_id"] = client.send(
                    uploads[path]["session"], path, progress)
                _save_uploads(uploads)
        except Late:
            failed = late = True
            if uploads.pop(path, None):
                _save_uploads(uploads)
            print(f"FAILED {title}: ran out of time before its publish time, plan again for the rest", flush=True)
            continue
        except (youtube.ApiError, OSError) as e:
            failed = True
            if getattr(e, "status", None) in (404, 410) and path in uploads:
                del uploads[path]
                _save_uploads(uploads)
            print(f"FAILED {title}: {e}", flush=True)
            continue
        _report(item, uploads[path], client, clock())
        _save_uploads(uploads)
    return int(failed)


def forget(args):
    uploads = _load_uploads()
    if uploads.pop(os.path.abspath(args.file), None) is None:
        raise Stop("PROBLEMS", f"no upload remembered for {args.file}")
    _save_uploads(uploads)
    print(f"FORGOT {args.file}")
    return 0


def main(argv, client=None, clock=None):
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("signin")
    p = commands.add_parser("plan")
    p.add_argument("raw")
    p.add_argument("--out", required=True)
    p.add_argument("--shorts-only", action="store_true")
    commands.add_parser("run").add_argument("batch")
    commands.add_parser("forget").add_argument("file")
    args = parser.parse_args(argv)
    client = client or youtube.Client()
    clock = clock or (lambda: datetime.now(timezone.utc))
    try:
        if args.command == "signin":
            youtube.sign_in()
            _check_channel(client, batch.load_settings())
            print("SIGNED IN")
            return 0
        if args.command == "plan":
            return plan(args, client, clock())
        with _lock():
            return forget(args) if args.command == "forget" else run(args, client, clock)
    except Stop as e:
        print(e)
    except youtube.SignInNeeded as e:
        print(f"ERROR: SIGN_IN {e}")
    except youtube.ApiError as e:
        print(f"ERROR: API {e}")
    except (ValueError, OSError) as e:
        print(f"ERROR: PROBLEMS {e}")
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
