"""Find what to upload for a stream: the final and its shorts, with the titles,
descriptions, tags and thumbnails stream-trim left next to them.

A missing piece is listed in the item's problems, never guessed."""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.append(os.path.join(HERE, "..", "..", "stream-trim", "scripts"))

import profiles  # noqa: E402
import streams  # noqa: E402

MAX_THUMBNAIL = 2 * 1024 * 1024
SHORT_ENTRY = re.compile(r"^(?P<file>[^\n]+\.mp4)[ \t]*\n\s*Title:[ \t]*\n(?P<title>[^\n]*)\n\s*"
                         r"Description:[ \t]*\n(?P<description>.*?)"
                         r"(?=^[^\n]+\.mp4[ \t]*\n\s*Title:|\Z)", re.M | re.S)
FINAL = re.compile(r"\A\s*Title:[ \t]*\n(?P<title>[^\n]*)\n\s*Description:[ \t]*\n(?P<description>.*)\Z", re.S)


def load_settings():
    with open(os.path.join(HERE, "..", "settings.json")) as f:
        return json.load(f)


def _text(match):
    return {"title": match["title"].strip(), "description": match["description"].strip()}


def parse_final(text):
    match = FINAL.match(text)
    return _text(match) if match else {"title": "", "description": ""}


def parse_shorts(text):
    return {m["file"].strip(): _text(m) for m in SHORT_ENTRY.finditer(text)}


def _read(path):
    try:
        with open(path) as f:
            return f.read()
    except FileNotFoundError:
        return ""


def _file_problem(path):
    if not os.path.exists(path):
        return f"missing file: {path}"
    if profiles.cloud_only(path):
        return f"only in Google Drive, make it available offline: {path}"
    return None


def check(item):
    """What would stop this item from uploading cleanly. A stream with
    "thumbnail": null goes up without one on purpose."""
    problems = []
    if item["file"]:
        problems.append(_file_problem(item["file"]))
    else:
        problems.append("no rendered final")
    title, description = item["title"], item["description"]
    if not title.strip():
        problems.append("no title")
    if len(title) > 100:
        problems.append(f"title is {len(title)} characters, the limit is 100")
    size = len(description.encode())
    if size > 5000:
        problems.append(f"description is {size} bytes, the limit is 5000")
    for name, text in (("title", title), ("description", description)):
        if "<" in text or ">" in text:
            problems.append(f"{name} has < or >, which YouTube refuses")
    # YouTube counts the commas between tags, and quotes around tags with spaces
    tags = item["tags"]
    length = sum(len(t) + (2 if " " in t else 0) for t in tags) + max(0, len(tags) - 1)
    if length > 500:
        problems.append(f"tags come to {length} characters, the limit is 500")
    thumbnail = item.get("thumbnail")
    if thumbnail:
        problem = _file_problem(thumbnail)
        if not problem and os.path.getsize(thumbnail) > MAX_THUMBNAIL:
            problem = f"thumbnail is over 2 MB: {thumbnail}"
        problems.append(problem)
    return [p for p in problems if p]


def _item(kind, file, text, source, tags):
    jpg = os.path.splitext(file)[0] + ".jpg" if file else None
    item = {"kind": kind, "file": file, **(text or {"title": "", "description": ""}), "tags": list(tags),
            "thumbnail": jpg if kind == "stream" else None,
            "studio_thumbnail": jpg if kind == "short" and os.path.exists(jpg) else None,
            "publish_at": None}
    item["problems"] = check(item)
    if not (text and text["title"] and text["description"]):
        item["problems"].append(f"no title and description for it in {source}")
    return item


def collect(raw, settings, shorts_only=False, root=None):
    raw = os.path.abspath(raw)
    stream = next((s for s in streams.list_streams(root) if os.path.realpath(s["raw"]) == os.path.realpath(raw)), None)
    if stream is None:
        raise ValueError(f"stream-trim has no record of {raw}")
    folder = stream["folder"]
    items = []
    if not shorts_only:
        source = os.path.join(folder, "renders", "youtube-description.txt")
        items.append(_item("stream", stream["final"], parse_final(_read(source)), source, settings["stream_tags"]))
    shorts = os.path.join(folder, "shorts")
    source = os.path.join(shorts, "shorts-descriptions.txt")
    texts = parse_shorts(_read(source))
    for clip in json.loads(_read(os.path.join(shorts, "shorts.json")) or "{}").get("clips", []):
        items.append(_item("short", os.path.join(shorts, clip["file"]), texts.get(clip["file"]), source,
                           settings["short_tags"]))
    return items


def flag_existing(items, titles):
    known = {t.strip().casefold() for t in titles}
    for item in items:
        if item["title"].strip().casefold() in known:
            item["problems"].append(f"already on the channel: {item['title'].strip()}")
