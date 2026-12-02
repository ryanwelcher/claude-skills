# stream-upload

Status: approved by Ryan, 2026-12-02. The upload test passed (see Tests done first).

## Intent

Today Ryan uploads each video in YouTube Studio, pastes the title, description and tags, then schedules it. He does this for the full stream and every short. `stream-upload` replaces that session: he reviews one list, says yes, and the whole batch is uploaded and scheduled.

## Goals

- One review, one yes, for the full stream and all its shorts.
- Runs at the end of stream-trim, or on its own days later for an older stream.
- The file YouTube gets is the rendered file, untouched.
- Running it again after an interruption never uploads a video twice.

## Non-goals

- Playlists, end screens and a Short's related video. The last two have no field in the API.
- An Upload tab on the stream-trim page. It could be added later on top of this.
- Other platforms.
- Writing titles, descriptions or thumbnails. stream-trim already does that.

## Anti-goals

- Anything uploaded before Ryan has approved the list.
- A video going public early, or on the wrong channel.
- The client secret or sign-in token in the repo, the chat or a log.

## Approaches

- **A. Separate skill, uploads through vidIQ.** Almost no code and no setup, but files go through vidIQ's storage, with a 4 GB limit.
- **B. Upload tab on the stream-trim page.** Nicest to look at, the most to build, and the page has to be running.
- **C. Separate skill, uploads through the YouTube Data API (picked).** Files go straight from the Mac to YouTube, up to 256 GB, free, 100 uploads a day. It needs a one-time Google project and sign-in, and a small script to maintain. Google's current docs say uploads from unaudited projects are not restricted to private. Ryan picked this once that was checked.

## Decided by Ryan

- Separate skill, YouTube API.
- The first short goes public 30 minutes after the full stream, every time.
- Shorts only, with the full stream already public: they all start from the next free weekday at 10:00.

## Design

Everything below is a proposal unless it's listed above.

### Files

- `devrel/skills/stream-upload/SKILL.md`
- `devrel/skills/stream-upload/scripts/upload.py`: sign-in, channel check, schedule, upload. Python standard library only, like the test script.
- `devrel/skills/stream-upload/settings.json`: channel ID, time zone, times, category, and the stream and shorts tag lists. Tags and category are copied from Ryan's recent uploads when this is built.
- `~/.config/stream-upload/` (never in the repo): `client_secret.json`, `token.json` (mode 600) and `uploads.json`.
- stream-trim's SKILL.md gets one last step: offer `stream-upload` for this recording. It never starts an upload by itself.

### What it reads

Found from the raw recording's path, with stream-trim's `streams.py` for the final:

| | Full stream | Each short |
|---|---|---|
| Video | the final, from the cache's `edit.json` | `shorts/<file>` for each clip in `shorts/shorts.json` |
| Title, description | `renders/youtube-description.txt` | its entry in `shorts/shorts-descriptions.txt` |
| Thumbnail | `<video name>.jpg` next to it | `<video name>.jpg` next to it, set in Studio (below) |

The title comes from the description file, not the file name. On Nov 26 Ryan changed the title there after the final was named, and the changed one is what went live. A missing item is shown in the review, not guessed.

### Schedule

Toronto time, sent to YouTube in UTC:

- Full stream: 10:00 on the next weekday after the stream.
- Short 1: 30 minutes after the full stream.
- Every other short: 10:00, one per weekday, skipping days that already have something scheduled. The channel's scheduled videos are read through the API.
- Shorts only: all from the next free weekday at 10:00.
- Shorts go in `shorts.json` order. Ryan can reorder them in the review.
- If the stream's usual date has passed, the next free weekday is used.

### Review

Claude shows one numbered list: title, date and time, tags, thumbnail, and the full description of each. Ryan changes anything in plain words. Edited titles and descriptions are saved back to their files, with the em-dash and AI-ism scan run on changed text. Nothing uploads until he says yes to the final list.

### Upload

1. Check the signed-in channel matches `settings.json`. Stop if it doesn't.
2. Check every time is at least 15 minutes away, since YouTube may publish a past time right away. If one isn't, go back to the review.
3. Upload each file with a resumable upload, `privacyStatus: private` plus `publishAt`, not made for kids, subscriber notifications left at YouTube's default. Files are read in chunks, since finals are over 1 GB.
4. Save the upload session before sending and the video ID right after, in `uploads.json`, keyed by file path. A rerun asks the saved session what happened first, so it resumes or skips instead of uploading again.
5. Set the full stream's thumbnail (under 2 MB).
6. Read each video back, and report its Studio link, publish time and anything that failed. One failed video doesn't stop the rest.

A cloud-only file is reported before anything starts, as in stream-trim.

### Left for Studio

The report ends with what's left to do by hand: shorts thumbnails, related videos and end screens. The thumbnails spec (2026-11-26) says custom Shorts thumbnails are desktop Studio only, so the skill doesn't send them. This hasn't been tested through the API.

### Sign-in

The first run opens Google's sign-in page. Ryan uses the account that owns the channel. The Google app is Internal to his Workspace, so the 7-day expiry for External apps in Testing shouldn't apply. If the token stops working, the skill opens the page again.

## Tests done first (2026-12-02, throwaway script)

A 30-second 4K clip, uploaded private with a publish time:

- Sign-in worked, and the channel check found the right channel.
- YouTube reported the original file: 3840x2160 HEVC, same size in bytes.
- The publish time and custom thumbnail were accepted.
- It was scheduled for 11:02 and was public when checked at 11:02:31. A signed-out check (yt-dlp) saw it as public, with 2160p available. It was then set back to private.
- `videos.update` replaces the whole `status` part: setting the clip private with only two fields also turned off `embeddable` and `publicStatsViewable`. Any later edit must send back every status field it read.
- **Not shown yet:** the sign-in lasting past 7 days, and a full-size final (over 1 GB).

## Left to the builder

- Script layout and commands, and chunk size and retries.
- Tests cover the schedule rules, parsing both description files, and resume and skip, all without touching the network.
