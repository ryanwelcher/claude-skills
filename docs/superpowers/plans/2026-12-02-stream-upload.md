# stream-upload Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** One reviewed list, one yes, and a stream's final and shorts are uploaded to YouTube and scheduled.

**Architecture:** `batch.py` finds the files and their text, `schedule.py` works out the times, `youtube.py` talks to Google, and `upload.py` is the command line that joins them. `upload.py plan` writes a `batch.json` that Claude and Ryan review and edit; `upload.py run` uploads exactly what's in it. SKILL.md holds the review and the approval.

**Tech Stack:** Python 3 standard library (`http.client`, `urllib`, `zoneinfo`), YouTube Data API v3, unittest.

**Spec:** `docs/superpowers/specs/2026-12-02-stream-upload-design.md`

## Global Constraints

- Python standard library only. Tests never touch the network.
- Secrets live in `~/.config/stream-upload/` (`client_secret.json`, `token.json`, both mode 600), never in the repo, output or logs. Session URLs in `uploads.json` count as secrets: mode 600, never printed.
- Nothing uploads before Ryan says yes to the final list. stream-trim only offers the skill.
- Channel `UC_kRIqFHtN8ccB_mTmHyGDg`; stop before any upload if the signed-in channel isn't it.
- Every upload: `privacyStatus: private` plus `publishAt` (UTC), `selfDeclaredMadeForKids: false`, `embeddable: true`, `publicStatsViewable: true`, `license: youtube`. `notifySubscribers` is left out, so it's YouTube's default.
- Toronto time (`America/Toronto`): stream 10:00, short 1 30 minutes later, other shorts 10:00. Every time at least 15 minutes away.
- Shorts thumbnails, related videos and end screens are left for Studio.
- No em-dashes or AI-isms in user-facing copy. Push to trunk; no branches.
- Run tests from `devrel/skills/stream-upload` with `python3 -m unittest discover tests -v`.

## Review Focus

1. A video already on the channel (older streams were uploaded by hand): the plan must flag it, and `run` must refuse it. Task 1 `test_already_on_channel`, Task 4 `test_run_refuses_flagged`.
2. An upload that finished, but the script died before saving the video ID: a rerun must get the ID from the saved session, not upload again. Task 3 `test_resume_finished_session`.
3. A batch reviewed in the morning and approved after a publish time has passed: `run` must stop before uploading anything. Task 4 `test_run_refuses_past_time`.
4. A title over 100 characters, a description over 5000 bytes, or `<` or `>` in either: reported in the plan, not by a failed upload. Task 1 `test_limits`.
5. Shorts scheduled across a clock change: still 10:00 in Toronto. Task 2 `test_dst`.

---

### Task 1: Find the batch

**Files:**
- Create: `devrel/skills/stream-upload/settings.json`, `devrel/skills/stream-upload/scripts/batch.py`
- Test: `devrel/skills/stream-upload/tests/test_batch.py`

**Interfaces:**
- Consumes: stream-trim's `streams.list_streams(root=None)` (each has `raw`, `folder`, `final`, `description`) and `profiles.cloud_only(path)`. Add `../../stream-trim/scripts` to `sys.path`, relative to the real path of `batch.py`.
- Produces:
  - `batch.load_settings() -> dict`
  - `batch.parse_final(text: str) -> dict` with `title`, `description`
  - `batch.parse_shorts(text: str) -> dict[str, dict]`, keyed by the short's file name, same values
  - `batch.collect(raw: str, settings: dict, shorts_only: bool = False, root: str | None = None) -> list[dict]`. Each item: `kind` (`"stream"` or `"short"`), `file`, `title`, `description`, `tags`, `thumbnail` (path or None), `studio_thumbnail` (path or None, shorts only), `publish_at` (None), `problems` (list of str). Stream first, then shorts in `shorts.json` order.
  - `batch.flag_existing(items: list[dict], titles: set[str]) -> None`
  - `batch.check(item: dict) -> list[str]`, the problems for one item

- [ ] **Step 1: Write `settings.json`.** Values read from Ryan's uploads on 2026-12-02:
  - `channel_id` as above, `timezone` `America/Toronto`, `time` `10:00`, `first_short_minutes` `30`, `category_id` `28`, `language` `en`, `audio_language` `en-US`
  - `stream_tags`: wordpress, wordpress development, wordpress developer, wordpress tutorial, gutenberg, wordpress gutenberg, gutenberg blocks, gutenberg block development, custom blocks, block editor, wordpress plugins, wordpress plugin development, live coding, coding live stream, coding stream, web development, javascript, react, php, ryan welcher, automattic, wordpress live stream
  - `short_tags`: shorts, funny shorts, shorts videos, #highlights, #highlightreel, #recap, #gutenberg blocks, #gutenberg development, #viral, #for you, #FYP, block developer cookbook, gutenberg blocks, gutenberg, gutenberg wordpress, custom block deprecation, wordpress gutenberg blocks, gutenberg block development tutorial
- [ ] **Step 2: Write the failing tests**, on a temp folder laid out like a stream (raw, `renders/`, `shorts/`, a cache with `analysis.json` and `edit.json`):
  - `test_parse_final`: `"Title:\nA: B\n\nDescription:\nOne\n\nTitle: not a header\n"` gives title `A: B` and description `One\n\nTitle: not a header`.
  - `test_parse_shorts`: two entries in the `stream-shorts` format (file line, `Title:`, `Description:` with blank lines and hashtags) give two keys, with neither description containing the other's file line.
  - `test_collect`: stream first, then shorts in `shorts.json` order even when numbered `12, 02`. The stream's title is the one in `youtube-description.txt`, not its file name. `thumbnail` is the stream's `.jpg`; a short has `thumbnail` None and `studio_thumbnail` set.
  - `test_collect_shorts_only`: no stream item.
  - `test_missing_parts`: no final, no description entry or no stream `.jpg` each give a `problems` entry naming the missing file, and nothing raises. An unknown raw raises `ValueError` naming it.
  - `test_cloud_only`: with `profiles.cloud_only` patched to True, the item has a problem saying to make it available offline.
  - `test_limits`: a title of 101 characters, a description of 5001 UTF-8 bytes, `<` in a title, tags over 500 characters in all (a tag with a space counts 2 more, for YouTube's quotes, plus 1 per comma), and a stream thumbnail over 2 MB give one problem each. A title of exactly 100 gives none.
  - `test_already_on_channel`: `flag_existing` adds a problem starting `already on the channel` when titles match, ignoring case and surrounding spaces.
- [ ] **Step 3: Run them.** Expected: ImportError, no module `batch`.
- [ ] **Step 4: Write `batch.py`.** In `parse_shorts`, an entry starts at a line ending `.mp4` whose next non-blank line is `Title:`.
- [ ] **Step 5: Run the tests.** Expected: all pass.
- [ ] **Step 6: Commit** `stream-upload: find a stream's videos, text and thumbnails`.

### Task 2: Schedule

**Files:**
- Create: `devrel/skills/stream-upload/scripts/schedule.py`
- Test: `devrel/skills/stream-upload/tests/test_schedule.py`

**Interfaces:**
- Produces:
  - `schedule.stream_date(raw: str) -> datetime.date`: from a name starting `YYYY-MM-DD`, otherwise the file's modified date
  - `schedule.assign(items: list[dict], streamed: date, busy: set[date], now: datetime, settings: dict) -> None`: sets each `publish_at` to an ISO string with the Toronto offset. `busy` holds Toronto dates with a scheduled video; `now` is timezone-aware.
  - `schedule.too_soon(publish_at: str, now: datetime) -> bool`: under 15 minutes away

- [ ] **Step 1: Write the failing tests:**
  - `test_thursday_stream`: streamed 2026-11-26, now 2026-11-26 14:00, 4 shorts: `2026-11-27T10:00:00-05:00`, then `11-27T10:30`, `11-30T10:00`, `12-01T10:00`, `12-02T10:00`.
  - `test_friday_stream`: streamed 2026-11-27: the stream goes on 2026-11-30.
  - `test_skips_busy_days`: 11-30 busy moves the second short to 12-01. 11-27 busy moves neither the stream nor short 1.
  - `test_late`: streamed 2026-11-26, now 2026-12-02 11:00, 12-03 busy: the stream is 12-04 10:00, short 1 is 12-04 10:30, short 2 is 12-07 10:00.
  - `test_shorts_only`: no stream item, now Wed 2026-12-02 08:00, 12-03 busy: shorts on 12-04 and 12-07, all at 10:00, none at 10:30.
  - `test_dst`: shorts either side of 2027-03-14 are `10:00:00-05:00` and `10:00:00-04:00`.
  - `test_too_soon`: 14 minutes away is True, 15 is False, the past is True.
- [ ] **Step 2: Run them.** Expected: ImportError, no module `schedule`.
- [ ] **Step 3: Write `schedule.py`.** The usual date is the first weekday after `streamed`, kept even if busy. If its 10:00 is too soon, use the first weekday after today that isn't busy. Later shorts take weekdays after the stream's date that aren't busy. Shorts only starts after today.
- [ ] **Step 4: Run the tests.** Expected: all pass.
- [ ] **Step 5: Commit** `stream-upload: schedule rules`.

### Task 3: YouTube

**Files:**
- Create: `devrel/skills/stream-upload/scripts/youtube.py`
- Test: `devrel/skills/stream-upload/tests/test_youtube.py`

**Interfaces:**
- Produces:
  - `youtube.ApiError(Exception)` with `status: int` and `reason: str`; its text never includes a token or session URL
  - `youtube.sign_in() -> None`: the test script's flow (loopback address, PKCE, state check, scope `https://www.googleapis.com/auth/youtube`). Prints the URL as well as opening it, stops after 10 minutes, and writes `token.json` at mode 600.
  - `youtube.Client()` with:
    - `channel_ids() -> list[str]`
    - `uploads() -> list[dict]`: `id`, `title`, `privacy`, `publish_at` for the newest 200 videos, from the uploads playlist then `videos.list` in groups of 50
    - `start(meta: dict, size: int) -> str`, the session URL
    - `send(session: str, path: str, progress) -> str`, the video ID
    - `set_thumbnail(video_id: str, path: str) -> None`
    - `video(video_id: str) -> dict`
  - `youtube.SignInNeeded(Exception)`: no token, or Google answered `invalid_grant`

- [ ] **Step 1: Write the failing tests** against a local `http.server` that plays YouTube, with the module's base URLs patched:
  - `test_send_chunks`: a 20 MB file goes in 8 MiB chunks with the right `Content-Range`, and returns the ID.
  - `test_resume_partial`: the session says `308` with `Range: bytes=0-8388607`; the next byte sent is 8388608.
  - `test_resume_finished_session`: the session query answers 200 with a video; `send` returns its ID and sends no file bytes.
  - `test_retry_500`: a 503 on one chunk asks the session where it is, then carries on (delays patched to 0).
  - `test_session_gone`: a 404 raises `ApiError` with `status` 404.
  - `test_sign_in_needed`: a missing `token.json`, and an `invalid_grant` answer, both raise `SignInNeeded`.
  - `test_token_mode`: the saved token file is mode 600, even when an existing file was 644.
  - `test_error_hides_secrets`: the text of an `ApiError` from a session URL contains neither the URL nor the token.
- [ ] **Step 2: Run them.** Expected: ImportError, no module `youtube`.
- [ ] **Step 3: Write `youtube.py`.** `send` always starts by asking the session where it is (`Content-Range: bytes */<size>`), and reads the file one chunk at a time. Use `http.client` for session requests: `urllib` treats 308 as a redirect. Retry network errors and 5xx up to 5 times, waiting 2, 4, 8, 16 and 32 seconds. Refresh the access token when it's within 5 minutes of expiring.
- [ ] **Step 4: Run the tests.** Expected: all pass.
- [ ] **Step 5: Commit** `stream-upload: YouTube sign-in and resumable upload`.

### Task 4: Command line

**Files:**
- Create: `devrel/skills/stream-upload/scripts/upload.py`
- Test: `devrel/skills/stream-upload/tests/test_upload.py`

**Interfaces:**
- Consumes: everything Tasks 1 to 3 produce.
- Produces:
  - `upload.py signin`
  - `upload.py plan "<raw>" --out <batch.json> [--shorts-only]`: checks the channel, collects, flags existing titles, assigns times, writes `{"raw", "items"}` and prints the list
  - `upload.py run <batch.json>`: prints one line per finished video (`DONE <title> <Studio link> <publish time>`) or `FAILED <title>: <reason>`; exits 1 if any failed
  - Errors print `ERROR: <CODE> <message>`, with codes `SIGN_IN`, `WRONG_CHANNEL`, `PROBLEMS`, `TOO_SOON`, `API`
  - `uploads.json`: `{"<abs file path>": {"size", "session", "video_id"}}`, written through a temp file and rename, mode 600

- [ ] **Step 1: Write the failing tests** with a fake `Client`:
  - `test_wrong_channel`: `plan` and `run` both stop with `WRONG_CHANNEL`, and `start` is never called.
  - `test_run_refuses_flagged`: `run` collects problems again from the edited batch (limits, files, existing titles), and any problem stops the whole run before the first upload.
  - `test_run_refuses_past_time`: one item too soon stops everything with `TOO_SOON`.
  - `test_run_metadata`: the body for an item has every field in Global Constraints, with `publishAt` `2026-11-27T15:00:00Z` for `2026-11-27T10:00:00-05:00`.
  - `test_session_saved_first`: the session is in `uploads.json` before `send` is called.
  - `test_rerun_skips_done`: an item with a `video_id` isn't uploaded again, isn't flagged as already on the channel or too soon, and is printed as `DONE`.
  - `test_changed_file`: a file whose size differs from its `uploads.json` entry stops with `PROBLEMS`, saying it changed since it was uploaded.
  - `test_session_expired`: a 404 from `send` clears the saved session and reports `FAILED`, without starting a new one. Ryan checks Studio before rerunning.
  - `test_one_failure`: the second of three fails; the third still uploads and the exit code is 1.
  - `test_thumbnail_failure`: the video stays `DONE`, with a line saying the thumbnail wasn't set.
- [ ] **Step 2: Run them.** Expected: ImportError, no module `upload`.
- [ ] **Step 3: Write `upload.py`.** `busy` comes from `uploads()` entries that are private with a `publish_at`. Read each video back with `video()` before printing `DONE`, and report any difference in `publishAt` or privacy.
- [ ] **Step 4: Run the tests.** Expected: all pass, in all four files.
- [ ] **Step 5: Commit** `stream-upload: plan and run commands`.

### Task 5: The skill, and the step in stream-trim

**Files:**
- Create: `devrel/skills/stream-upload/SKILL.md`
- Modify: `devrel/skills/stream-trim/SKILL.md` (Steps), `devrel/skills/stream-trim/SETUP.md` ("Nothing is uploaded anywhere"), `README.md` (devrel row and skill table), `devrel/.claude-plugin/plugin.json` and `.claude-plugin/marketplace.json` (devrel 1.61.0 to 1.62.0)

**Interfaces:**
- Consumes: the Task 4 commands and error codes.

- [ ] **Step 1: Write SKILL.md.** Quoted `description`, triggered by uploading, scheduling or publishing a stream or its shorts to YouTube. Steps:
  1. `plan` into the scratchpad. On `SIGN_IN`, run `signin` in the background and give Ryan the URL: pick the account that owns the channel. Without `client_secret.json`, give the Google setup: create a project, enable YouTube Data API v3, Internal audience, Desktop app client, download the JSON, move it into place at mode 600.
  2. Show the numbered list with every field and every problem, and the full descriptions. Ask about a problem; never guess a missing title or description.
  3. Make his changes in `batch.json`. Save changed titles and descriptions back to their text files too, and run the em-dash and AI-ism scan on the changed text. Never rename a video.
  4. Show the final list and wait for a clear yes to that list. A change after that needs a new yes.
  5. `run` with `run_in_background`. On `TOO_SOON`, plan again and go back to 2. Report every `DONE` and `FAILED` line as-is.
  6. List what's left in Studio: each short's thumbnail path, related videos, end screens.
- [ ] **Step 2: Edit stream-trim.** A new step 11: when the final, the shorts and their thumbnails are done, ask whether to upload them with `stream-upload`, and invoke it only on a yes. Ryan's `ryan-obs` profile only, since the channel is his. SETUP.md says uploading is a separate skill that only runs when asked.
- [ ] **Step 3: Update the README and both versions.** Check with `grep -n 1.62.0 devrel/.claude-plugin/plugin.json .claude-plugin/marketplace.json README.md`. Expected: one line each.
- [ ] **Step 4: Link it.** Run `bin/link-skills`. Expected: `linked: stream-upload`.
- [ ] **Step 5: Check for secrets.** Run `git grep -nE 'GOCSPX|apps\.googleusercontent|refresh_token": "1//'`. Expected: no output.
- [ ] **Step 6: Commit and push** `stream-upload: skill, and the offer at the end of stream-trim (1.62.0)`.

### Task 6: Check it for real

Nothing here uploads without Ryan's yes.

- [ ] **Step 1: Sign in.** `upload.py signin` with Ryan. Expected: `token.json` at mode 600. Then delete `~/.config/stream-upload/spike-token.json`.
- [ ] **Step 2: Plan Nov 26.** Run `plan` on the Nov 26 raw. Expected: the final and 4 shorts, with a problem on each video whose title is already on the channel. Compare the titles and descriptions with the live ones.
- [ ] **Step 3: First real stream.** With Ryan, on the next stream: review, yes, `run`. Check each video in Studio: title, description, tags, schedule, the stream's thumbnail, and 4K. This is also the first upload over 1 GB.
