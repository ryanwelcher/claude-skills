#!/usr/bin/env python3
"""Upload a stream's final and shorts to YouTube, private with a publish time.

  upload.py signin
  upload.py plan "<raw>" --out <batch.json> [--shorts-only]
  upload.py run <batch.json>

plan only reads. run uploads exactly what's in the batch file, so it must only
run after Ryan has approved that list. uploads.json remembers each file's
upload session and video ID, so a rerun resumes or skips."""
import argparse
import json
import os
import sys
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import batch
import schedule
import youtube


class Stop(Exception):
    def __init__(self, code, message):
        super().__init__(f"ERROR: {code} {message}")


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


def _time_problem(item):
    try:
        when = datetime.fromisoformat(item["publish_at"])
    except (TypeError, ValueError):
        when = None
    if when is None or when.tzinfo is None:
        return [f"publish time must look like 2026-11-27T10:00:00-05:00, not {item['publish_at']}"]
    return []


def _size(path):
    return os.path.getsize(path) if path and os.path.exists(path) else None


def plan(args, client, now):
    settings = batch.load_settings()
    _check_channel(client, settings)
    uploads = _load_uploads()
    items = []
    for item in batch.collect(args.raw, settings, args.shorts_only):
        entry = uploads.get(item["file"], {})
        if entry.get("video_id") and entry["size"] == _size(item["file"]):
            print(f"UPLOADED {item['title']} https://studio.youtube.com/video/{entry['video_id']}/edit")
        else:
            items.append(item)
    existing = client.uploads()
    batch.flag_existing(items, {v["title"] for v in existing})
    zone = ZoneInfo(settings["timezone"])
    busy = {datetime.fromisoformat(v["publish_at"]).astimezone(zone).date()
            for v in existing if v["privacy"] == "private" and v["publish_at"]}
    schedule.assign(items, schedule.stream_date(args.raw), busy, now, settings)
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
        if not entry["video_id"] and not _time_problem(item) and entry["meta"] != _meta(item, settings):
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


def run(args, client, now):
    settings = batch.load_settings()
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
        item["problems"] = batch.check(item) + _time_problem(item)
    if pending:
        batch.flag_existing(pending, {v["title"] for v in client.uploads()})
    problems = [f"{i['title']}: {p}" for i in pending for p in i["problems"]]
    if problems:
        raise Stop("PROBLEMS", "nothing was uploaded\n" + "\n".join(problems))
    soon = [i["title"] for i in pending if schedule.too_soon(i["publish_at"], now)]
    if soon:
        raise Stop("TOO_SOON", "nothing was uploaded, these are under 15 minutes away or past: " + ", ".join(soon))

    failed = False
    for item in items:
        path, title = item["file"], item["title"]
        if path in expired:
            failed = True
            print(f"FAILED {title}: its earlier upload expired, check Studio before running this again", flush=True)
            continue
        try:
            if not uploads.get(path, {}).get("video_id"):
                if path not in uploads:
                    meta, size = _meta(item, settings), os.path.getsize(path)
                    uploads[path] = {"size": size, "meta": meta, "session": client.start(meta, size), "video_id": None}
                    _save_uploads(uploads)
                uploads[path]["video_id"] = client.send(
                    uploads[path]["session"], path, lambda pct: print(f"   {title}: {pct}%", flush=True))
                _save_uploads(uploads)
        except (youtube.ApiError, OSError) as e:
            failed = True
            if getattr(e, "status", None) in (404, 410) and path in uploads:
                del uploads[path]
                _save_uploads(uploads)
            print(f"FAILED {title}: {e}", flush=True)
            continue
        _report(item, uploads[path], client, now)
        _save_uploads(uploads)
    return int(failed)


def main(argv, client=None, now=None):
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("signin")
    p = commands.add_parser("plan")
    p.add_argument("raw")
    p.add_argument("--out", required=True)
    p.add_argument("--shorts-only", action="store_true")
    commands.add_parser("run").add_argument("batch")
    args = parser.parse_args(argv)
    client = client or youtube.Client()
    now = now or datetime.now(timezone.utc)
    try:
        if args.command == "signin":
            youtube.sign_in()
            _check_channel(client, batch.load_settings())
            print("SIGNED IN")
            return 0
        return (plan if args.command == "plan" else run)(args, client, now)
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
