---
name: stream-upload
description: "Upload a finished stream and its shorts to YouTube and schedule them, instead of doing each one in Studio. Reads the final, shorts, titles, descriptions, tags and thumbnail that stream-trim made, proposes publish times, and uploads only after Ryan approves the whole list. Use to upload, schedule, or publish a stream or its shorts to YouTube."
allowed-tools: Bash(python3 *) Bash(ls *) Read Write Edit
---

# Stream Upload

Input: `$ARGUMENTS` is the path to the raw recording stream-trim worked on, and optionally "shorts only". If no recording is named, ask which one.

Uploads go to @ryanwelchercodes. The channel, times, category and tag lists are in `settings.json`. **Nothing uploads until Ryan says yes to the final list in step 4.** Being asked to upload a stream isn't that yes, and neither is a yes to an earlier list.

## Steps

1. **Plan.** This only reads:
   ```bash
   python3 ${CLAUDE_SKILL_DIR}/scripts/upload.py plan "<raw>" --out "<scratchpad>/batch.json"
   ```
   Add `--shorts-only` when the full stream is already public. If he didn't say, and the plan says the stream is `already on the channel`, ask whether to plan again with it. On an `ERROR:` line:
   - `SIGN_IN`: follow **Sign-in** below, then plan again.
   - `WRONG_CHANNEL`: he picked the wrong account. Sign in again with the one that owns the channel.
   - Anything else: report it as-is and stop.

   `UPLOADED` lines are videos an earlier run already uploaded. They're left out of the batch; mention them.

2. **Show the list**, numbered, from `batch.json`. For each video: title, date and time (Toronto), tags, thumbnail, every problem, and the full description. Tell him if a short has no `studio_thumbnail`. Ask him about each problem, and never guess a missing title or description:
   - `already on the channel`: he probably uploaded it by hand. Offer to take it out of the batch.
   - `missing file` for the thumbnail: he can give another one, or go without (`"thumbnail": null`).
   - `changed since it was uploaded`: the file was rendered again after its upload. Ask which version he wants. To upload the new one, he deletes the old video in Studio first, then follow **Forgetting an upload** and plan again.
   - `make it available offline`: he right-clicks the file in Finder and chooses **Make available offline**. Wait for him to say it's done.

3. **Make his changes** in `batch.json`: any field, the order, or taking a video out. Times look like `2026-11-27T10:00:00-05:00`, with Toronto's offset on that date (`run` refuses the wrong one). When the order of the shorts changes, swap their times too. When a title or description changes, save it in `renders/youtube-description.txt` or `shorts/shorts-descriptions.txt` too, and run the em-dash and AI-ism scan on the changed text. Never rename a video file.

4. **Get the yes.** After any change, show the final list again, with full text for whatever changed. Ask: "Upload these N videos, private, with these publish times?" Wait for a clear yes. A change after that needs a new yes.

5. **Upload** with `run_in_background`:
   ```bash
   python3 -u ${CLAUDE_SKILL_DIR}/scripts/upload.py run "<scratchpad>/batch.json"
   ```
   Tell him the Mac has to stay awake. When it exits:
   - `ERROR: TOO_SOON` or `ERROR: PROBLEMS`: nothing was uploaded in this run. For `TOO_SOON`, plan again and go back to step 2. For `PROBLEMS`, sort them out with him and go back to step 4.
   - `ERROR: RUNNING`: an earlier run is still going. Wait for it, never start a second one another way.
   - `FAILED ... ran out of time`: that video wasn't uploaded, and neither were the ones after it. Plan again and go back to step 2.
   - `ERROR: SIGN_IN`: sign in, then run the same batch again. It skips what's done and carries on with the rest.
   - Otherwise report every `DONE`, `NOTE` and `FAILED` line as-is. Running the same batch again retries only the failed ones. If a line says to check Studio first, have him do that before you run it again, because the video may be there.

6. **What's left in Studio.** List each short's `studio_thumbnail` path, then related videos for the shorts and the end screen for the full stream. The skill doesn't do these.

## Sign-in

Run this with `run_in_background`, then give him the `URL` line from its output in case no tab opens:
```bash
python3 -u ${CLAUDE_SKILL_DIR}/scripts/upload.py signin
```
He picks the account that **owns** the channel (a manager account may not work), on this Mac, within 10 minutes. `SIGNED IN` means the channel was checked too.

If it says there's no `client_secret.json`, he needs the one-time Google setup, with the account that owns the channel:
1. Create a project: https://console.cloud.google.com/projectcreate
2. Enable the YouTube Data API v3 in that project: https://console.cloud.google.com/apis/library/youtube.googleapis.com. It can take a few minutes to work.
3. Set up the sign-in screen with the **Internal** audience: https://console.cloud.google.com/auth/overview
4. Create a **Desktop app** client and download its JSON: https://console.cloud.google.com/auth/clients
5. Move it into place himself:
   ```
   ! mkdir -p ~/.config/stream-upload && mv ~/Downloads/client_secret_*.json ~/.config/stream-upload/client_secret.json && chmod 600 ~/.config/stream-upload/client_secret.json
   ```

Never print, read out or commit anything in `~/.config/stream-upload/`. `uploads.json` there holds upload sessions, which work like passwords.

## Forgetting an upload

Only when Ryan says he deleted the video in Studio (or that it was never there) and wants the file uploaded again. Otherwise it makes a duplicate. Never edit `uploads.json` by hand.
```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/upload.py forget "<video file>"
```

## Notes

- Times: the full stream at 10:00 on the weekday after the stream, the first short 30 minutes later, every other short at 10:00, one per weekday, skipping days that already have something scheduled. Shorts only: from the next free weekday at 10:00. If the stream's usual day has passed, it takes the next free weekday.
- Shorts thumbnails are left for Studio because custom ones were Studio only when this was built. It hasn't been tested through the API.
- `uploads.json` remembers each file's upload by its path. A file that was re-rendered after its upload stops the run, so it can't go up twice by accident.
- `videos.update` replaces a video's whole `status`. The scripts never edit a video after upload; if you ever do, send back every status field.
