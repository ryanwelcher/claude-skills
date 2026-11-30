# Caption looks Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Named caption looks (font, text, glow and highlight colours, size), picked per short with a Captions switch and made in a builder on the stream-trim page that previews through the real renderer.

**Architecture:** `make-captions.py` learns `--look <json>` (styles + per-word highlight). `render-short.sh` passes it through, checks fonts with fontconfig, and gains a `--still` mode. A new `stream-trim/scripts/looks.py` owns loading, validating, resolving and saving looks and listing static fonts. The server resolves each clip's look into the clip (`caption_look` id + `look` settings), adds looks/fonts/still endpoints, and the page adds the switch and the builder panel.

**Tech Stack:** Python 3 stdlib, bash, ffmpeg + libass, fontconfig (`fc-list`), vanilla JS in `page.html`, unittest.

**Spec:** `docs/superpowers/specs/2026-11-30-caption-looks-design.md`

## Global Constraints

- The golden test (`devrel/skills/stream-trim/tests/test_golden.py`) must pass with no change to `golden/ryan-obs-commands.json`. Never run it with `GOLDEN_WRITE=1`.
- `make-captions.py` without `--look` writes byte-identical output to today. With the `jost-white` look it also writes byte-identical output.
- Look schema: `{"label": str, "font": {"name": str, "file": str}, "size": int 80..180, "text": "#RRGGBB", "glow": "#RRGGBB", "highlight": "#RRGGBB" | null}`. Ids match `^[a-z0-9]+(-[a-z0-9]+)*$`.
- ASS colours are `&HAABBGGRR`. `#2D2B55` becomes `&H00552B2D`; the Glow outline keeps alpha `40` (`&H40552B2D`).
- Built-in looks: `devrel/skills/stream-shorts/scripts/caption-looks.json`. Personal looks: `~/.config/stream-trim/caption-looks.json` (`profiles.config_dir()`). Saving never writes the built-in file.
- Synthetic default look id `profile`, label `Profile default (<caption_font name>)`, `jost-white`'s colours and size with the profile's `caption_font`. Built-in, not editable.
- Fonts offered and accepted: static only. A file is variable if any fontconfig entry for it has `variable` True.
- No em-dashes anywhere in page copy, docs or code comments (test_page checks the page).
- Push directly to trunk. No branches or worktrees.
- Prose added to SKILL.md / SETUP.md goes through the em-dash and AI-ism scan.

## Review Focus

- A personal looks file that's missing, empty or invalid JSON: the page and server still start; looks load as built-ins only and `/api/looks` reports the file's error instead of crashing.
- A look whose font isn't installed (a teammate's built-in `inter-punch` with no Inter, or a personal look after uninstalling a font): render/still fails with a clear "caption font missing" line naming the font, not a silent swap.
- A short rendered before this change (no `look` in shorts.json): it must not show Re-render just because looks exist.
- Words with ASS-special characters (`{`, `}`, `\`) inside a highlighted group: escaping still applies per word.
- A clip whose `caption_look` names a look that was since deleted: falls back to the profile default instead of failing the preview.

---

### Task 1: Looks in make-captions.py, plus the built-in looks file

**Files:**
- Modify: `devrel/skills/stream-shorts/scripts/make-captions.py`
- Create: `devrel/skills/stream-shorts/scripts/caption-looks.json`
- Test: `devrel/skills/stream-shorts/tests/test_caption_looks.py`

**Interfaces:**
- Produces: `make-captions.py --look '<look json>'`. Uses `font.name`, `size`, `text`, `glow`, `highlight` from it; `--font` is ignored when `--look` is given.
- Produces: `caption-looks.json` = `{"looks": {id: look}}` with `jost-white`, `jost-yellow`, `inter-punch`. `inter-punch` may carry `"fallback_font": {"name": "Jost SemiBold", "file": "Jost-SemiBold.ttf"}` (used by Task 3 when its font isn't installed).

Looks:
- `jost-white`: label "Jost white", Jost SemiBold / Jost-SemiBold.ttf, 128, text `#FFFFFF`, glow `#2D2B55`, highlight null.
- `jost-yellow`: label "Jost yellow highlight", same as jost-white with highlight `#FFD400`.
- `inter-punch`: label "Inter punch", Inter 18pt Black / Inter_18pt-Black.ttf, 120, text `#FFFFFF`, glow `#111111`, highlight `#3CCF8E`, fallback_font Jost.

- [ ] **Step 1: Write the failing tests** (run `make-captions.py` as a subprocess on a temp words.json `[[1.0,1.4,"hello"],[1.5,2.0,"world"],[2.1,2.5,"again."]]`, start 0.8, end 3.0)

```python
def test_no_look_unchanged(self):        # compare to a golden string built from today's template:
    # Style lines exactly as today (Jost SemiBold, 128, &H00552B2D..., &H00FFFFFF...)
def test_jost_white_byte_identical(self):  # --look <jost-white from caption-looks.json> == no --look output
def test_look_styles(self):              # look font "Inter 18pt Black", size 100, text #FFD400, glow #102030
    self.assertIn("Style: Glow,Inter 18pt Black,100,&H00302010,&H00302010,&H40302010,", ass)
    self.assertIn("Style: Face,Inter 18pt Black,100,&H0000D4FF,&H0000D4FF,&H0000D4FF,", ass)
def test_highlight_per_word(self):       # highlight #00FF00, text #FFFFFF
    face = [l for l in ass.splitlines() if l.startswith("Dialogue: 1,")][0]
    # one override per word, letters and outline both, at the word's own times (ms from event start)
    self.assertEqual(face.count("\\1c&H0000FF00&\\3c&H0000FF00&"), 3)
    self.assertIn("\\t(0,0,\\1c&H0000FF00&\\3c&H0000FF00&)", face)      # hello starts at the event start
    self.assertIn("\\t(400,400,\\1c&H00FFFFFF&\\3c&H00FFFFFF&)", face)  # hello ends 400 ms later
    glow = [l for l in ass.splitlines() if l.startswith("Dialogue: 0,")][0]
    self.assertNotIn("\\1c", glow)
def test_highlight_null_writes_none(self):  # no "\\1c" anywhere
def test_highlight_escapes_words(self):  # a word "{x}" still becomes "(X)"
def test_bad_look(self):                 # --look '{"size": 128}' exits non-zero with "ERROR: --look"
```

- [ ] **Step 2: Run them to see them fail**

Run: `cd devrel/skills/stream-shorts && python3 -m unittest tests.test_caption_looks -v`
Expected: FAIL (`--look` unknown, file missing).

- [ ] **Step 3: Implement**

- `caption-looks.json` as above.
- `make-captions.py`: `--look` (JSON string). Helper `ass_colour("#RRGGBB", alpha="00") -> "&HAABBGGRR"`. Style values come from the look when given, else from today's constants, keeping today's format string exactly. Face outline colour = text colour.
- Highlight: when `highlight` is set, the Face event's text is built per word: `{\1c<T>\3c<T>\t(a,a,\1c<H>\3c<H>)\t(b,b,\1c<T>\3c<T>)}WORD`, joined by spaces, upper-cased words escaped with `esc()` before the tag is added. `a`/`b` are the word's start/end minus the group's start, in ms, clamped to the event's duration. The whip tags stay at the front of the line as today. The Glow event is unchanged.

- [ ] **Step 4: Run the tests and the existing stream-shorts tests**

Run: `cd devrel/skills/stream-shorts && python3 -m unittest discover -s tests -v`
Expected: all PASS (font/libass tests may skip where those are missing).

- [ ] **Step 5: Commit** `stream-shorts: caption looks in make-captions`

---

### Task 2: render-short.sh and shorts.py: look, fontconfig check, still

**Files:**
- Modify: `devrel/skills/stream-shorts/scripts/render-short.sh`, `devrel/skills/stream-shorts/scripts/shorts.py`
- Test: `devrel/skills/stream-shorts/tests/test_look_flags.py` (same fixtures as `test_profile_flags.py`, same skip)

**Interfaces:**
- Consumes: `make-captions.py --look` (Task 1).
- Produces:
  - `render-short.sh --look JSON` passed to make-captions in every mode that writes captions; the font check uses the look's `font.file` when given.
  - `render-short.sh --still SECS ... <out.jpg>`: SECS is on the transcript clock. Writes one full-size frame with layout and captions at that time. Prints `STILL: <out>`.
  - `shorts.py --still SECS`: output `<stem>.still.jpg` next to the manifest. A clip with `"look"` gets `--look <json> --font-name <look.font.name> --font-file <look.font.file>` (after SETUP, so it wins).

- [ ] **Step 1: Write the failing tests**

```python
def test_look_reaches_captions(self):      # dry run with --look <inter-punch-like json>: the kept captions.ass has "Style: Face,<name>,<size>,"
def test_still_dry_run(self):              # --still 1.5 --dry-run: one ffmpeg line with "-frames:v 1", "ass=", and setpts shifting to 1.5 - S
def test_font_missing(self):               # --font-file Nope-Bold.ttf: exit 1, stderr "caption font missing" and "Nope-Bold.ttf"
def test_shorts_py_passes_look(self):      # manifest clip with "look": shorts.py --dry-run output's captions use the look's font
def test_shorts_py_still(self):            # shorts.py --still 1.5 --dry-run: out path ends ".still.jpg"
```

- [ ] **Step 2: Run them to see them fail**

Run: `python3 -m unittest tests.test_look_flags -v` (in stream-shorts)
Expected: FAIL.

- [ ] **Step 3: Implement**

- Font check: `fc-list -f '%{file}\n'` (read into a variable first, as with FILTERS, because of pipefail) and match a line ending in `/$FONT_FILE`. Keep today's two error messages.
- `--still`: same captions step as render, then `ffmpeg -ss <VS + (SECS - S)> -i IN -frames:v 1 -filter_complex "${LAYOUT},setpts=PTS-STARTPTS+<SECS - S>/TB,ass=$TMP/captions.ass[v]" -map "[v]" -q:v 3 OUT`. Needs the libass and font checks, no audio.
- shorts.py: parse `--still SECS` (value flag); mode output path `.still.jpg`.

- [ ] **Step 4: Run all stream-shorts tests and the golden test**

Run: `cd devrel/skills && python3 -m unittest discover -s stream-shorts/tests && python3 -m unittest discover -s stream-trim/tests -p 'test_golden.py' -v`
Expected: PASS, golden unchanged (`git diff --stat` shows no golden file).

- [ ] **Step 5: Commit** `stream-shorts: --look, --still and fontconfig font check`

---

### Task 3: looks.py and the caption_look profile key

**Files:**
- Create: `devrel/skills/stream-trim/scripts/looks.py`
- Modify: `devrel/skills/stream-trim/scripts/profiles.py` (optional `caption_look`: non-empty string)
- Test: `devrel/skills/stream-trim/tests/test_looks.py`, `tests/test_profiles.py`

**Interfaces:**
- Produces (all paths overridable for tests via module constants `BUILTIN`, `personal_path()`):
  - `fonts(run=subprocess.run) -> list[{"name", "file", "path"}]`: static fonts only, sorted by name, one entry per (name, file). Name = fontconfig `fullname[0]`, else `family[0] + " " + style[0]`.
  - `installed(file, font_list) -> bool`
  - `load(profile, font_list) -> {"looks": {id: look + {"builtin": bool}}, "default": id, "error": str | None}`. Includes the synthetic `profile` look. A built-in with `fallback_font` whose font file isn't installed uses the fallback. `error` carries a personal-file read problem (then personal looks are skipped).
  - `validate(look, font_list) -> look` (cleaned: label, font, size, text, glow, highlight) or raises `LookError(msg)`.
  - `resolve(look_id, loaded) -> (id, look)`: unknown or None id gives the default.
  - `save(look_id, look, overwrite, font_list) -> None`; raises `LookError` with `.code` 400 (invalid), 409 (built-in id, or exists and not overwrite).
  - `delete(look_id) -> None`; `LookError` 404 if not a personal look.
  - `LookError(Exception)` with `code`.

- [ ] **Step 1: Write the failing tests**

```python
test_fonts_static_only      # fake fc-list output: a variable file with one True entry is dropped entirely; static kept, sorted
test_builtins_load          # jost-white, jost-yellow, inter-punch present, builtin True
test_profile_default        # ryan-obs (no caption_look): default "profile", label "Profile default (Jost SemiBold)", colours == jost-white
test_profile_caption_look   # profile with caption_look "jost-yellow": default "jost-yellow"; unknown id falls back to "profile"
test_personal_merge         # personal file adds "mine"; builtin False
test_personal_bad_file      # invalid JSON: built-ins still load, error mentions the file
test_reuse_builtin_refused  # save("jost-white", ...) -> code 409; save("profile", ...) -> 409
test_save_exists            # second save without overwrite -> 409; with overwrite -> ok
test_validate               # bad colour "#FFF", size 79 and 181, font not installed, bad id "My Look" -> 400
test_fallback_font          # inter-punch with Inter missing from the font list resolves to Jost
test_delete                 # personal deleted; built-in -> 404
test_resolve_unknown        # resolve("gone", loaded) -> default
```
and in `test_profiles.py`: `caption_look` 123 is refused; "jost-yellow" accepted.

- [ ] **Step 2: Run them to see them fail** (`python3 -m unittest tests.test_looks -v` in stream-trim): FAIL.

- [ ] **Step 3: Implement `looks.py` and the profiles check.** Personal file writes go through a tmp file + `os.replace`.

- [ ] **Step 4: Run stream-trim tests**: `python3 -m unittest discover -s tests` → PASS.

- [ ] **Step 5: Commit** `stream-trim: looks.py and caption_look`

---

### Task 4: Server: looks on clips, endpoints, still

**Files:**
- Modify: `devrel/skills/stream-trim/scripts/server.py`
- Test: `devrel/skills/stream-trim/tests/test_server.py` (patch `looks.fonts` to a fixed list and `looks.personal_path` to a temp file in `setUp`)

**Interfaces:**
- Consumes: `looks.*` (Task 3), `shorts.py --still` (Task 2).
- Produces:
  - `build_clip(pick)`: accepts `pick["caption_look"]` (id or null) and, for the builder, `pick["look"]` (a dict, validated). Sets `clip["caption_look"]` (resolved id) and `clip["look"]` (only `font`, `size`, `text`, `glow`, `highlight`, with any fallback font already applied). A `look` dict wins over the id; its clip gets `caption_look: null`.
  - `rendered()` also returns `caption_look` and `look`.
  - `shorts_state()` adds `"looks"` and `"default_look"`.
  - `GET /api/looks` → `{"looks", "default", "error"}`; `POST /api/looks` `{"id","look","overwrite"}`; `POST /api/looks/delete` `{"id"}`; `GET /api/fonts` → list (cached on the server after the first call).
  - `POST /api/shorts/still` → `{"url": "/shorts/still/<n>.jpg?v=<mtime>"}`. Time: the middle of the word nearest the clip's middle (words from the candidates' words.json, inside start..end); the clip's middle if none. Runs under `work_lock` like previews.
  - `GET /shorts/still/<n>.jpg`.

- [ ] **Step 1: Write the failing tests**

```python
test_looks_endpoint          # GET /api/looks: default "profile", jost-white builtin
test_save_and_delete_look    # POST /api/looks then GET shows it; built-in id -> 409; delete -> gone
test_fonts_endpoint          # returns the patched list
test_clip_gets_look          # preview with caption_look "jost-yellow": the stub's manifest clip has caption_look and look.highlight "#FFD400"
test_clip_default_look       # no caption_look: clip caption_look "profile"
test_unknown_look_falls_back # caption_look "gone": clip caption_look "profile", 200
test_still                   # POST /api/shorts/still: stub called with "--still" and a time inside the clip; GET of the url is 200 image/jpeg
test_rendered_has_look       # after a render, /api/shorts rendered[n] has caption_look and look
```
(The STUB shorts.py in test_server.py needs to write `<stem>.still.jpg` for `--still`; extend it.)

- [ ] **Step 2: Run to see them fail**: FAIL.

- [ ] **Step 3: Implement.**

- [ ] **Step 4: Run all stream-trim tests incl. golden**: PASS.

- [ ] **Step 5: Commit** `stream-trim: caption looks on the server`

---

### Task 5: The page: Captions switch, Re-render, builder

**Files:**
- Modify: `devrel/skills/stream-trim/scripts/page.html`
- Test: `devrel/skills/stream-trim/tests/test_page.py`

**Interfaces:**
- Consumes: `SH.looks`, `SH.default_look`, `rendered[n].caption_look/look`, the Task 4 endpoints.
- Produces (page only):
  - Card state `k.look` (id): from the rendered clip, else the candidate's `caption_look`, else `SH.default_look`. `body(k)` sends `caption_look: k.look`.
  - Editor: `<select class="look" aria-label="Captions">` beside the layout switch, one option per look label. Change → `k.look = value`, then `stillFor(k)` (posts `/api/shorts/still`, sets the `.pv` image). Crop or layout changes go back to `refresh()` as today.
  - `changedSince`: also changed when `(r.caption_look || SH.default_look) !== k.look`, or when `r.look` exists and differs (JSON of font, size, text, glow, highlight) from `SH.looks[k.look]`.
  - Shorts bar: `<button id="open-looks">Caption looks</button>`. Panel `#looks-panel` (hidden by default): start-from select, font select (from `/api/fonts`, fetched on first open), text, glow and highlight `<input type="color">`, `No highlight` checkbox, size range 80..180, still image, Play (draft with the look), name input + `Save as look`, `Delete` (personal looks only), `Use on this short`, Close. Still redraws 500 ms after the last change; while one runs, only the newest waiting request is kept. Save: id from the name (lower case, non-alphanumerics to dashes, trimmed); on 409 for an existing personal look, `confirm()` is NOT used (it blocks automation); show "That name is taken. Save again to overwrite." and send `overwrite: true` on the next press.
  - Previews and drafts in the panel post the selected short's `body(k)` plus `look: {...}`.

- [ ] **Step 1: Add the failing page assertions**

```python
for ref in ('class="look"', 'aria-label="Captions"', "caption_look: k.look", "/api/shorts/still",
            'id="open-looks"', "Caption looks", 'id="looks-panel"', "/api/looks", "/api/fonts",
            'type="color"', "No highlight", "Save as look", "Use on this short", "/api/looks/delete"):
    self.assertIn(ref, page)
self.assertNotIn("confirm(", page)
```

- [ ] **Step 2: Run to see it fail**: FAIL.

- [ ] **Step 3: Implement** in the page's existing style (panel uses `var(--panel)`, buttons like the Shorts bar's).

- [ ] **Step 4: Run test_page and a real check.** Start the server on the Nov 26 stream's cache (no raw download: check the raw is local first with `profiles.py check`; if cloud-only, use a stream whose raw is local or stop and say so), open the page in Chrome, switch a short's Captions to `jost-yellow`, open Caption looks, change colours and size, Save as look, Use on this short, press Play. Screenshot the captioned still.

- [ ] **Step 5: Commit** `stream-trim: Captions switch and look builder on the page`

---

### Task 6: Skill docs, version, memory

**Files:**
- Modify: `devrel/skills/stream-trim/SKILL.md` (step 7's editor sentence gains the Captions switch and Caption looks; First-run setup gains the look step from the spec's "First-run setup"; Notes: looks live in `~/.config/stream-trim/caption-looks.json`, `caption_look` in the profile), `devrel/skills/stream-trim/SETUP.md` (where looks live), `devrel/skills/stream-shorts/scripts/shorts.py` docstring (`caption_look`, `look`, `--still`), `devrel/.claude-plugin/plugin.json` and `.claude-plugin/marketplace.json` version 1.58.0 → 1.59.0.
- Test: `tests/test_skill_doc.py` adds: SKILL.md mentions "Caption looks" and `caption_look`.

- [ ] **Step 1:** Add the test, see it fail.
- [ ] **Step 2:** Write the docs; em-dash and AI-ism scan on the added lines.
- [ ] **Step 3:** Full suite: `cd devrel/skills && python3 -m unittest discover -s stream-shorts/tests && python3 -m unittest discover -s stream-trim/tests` → PASS; `git status` shows no golden change.
- [ ] **Step 4:** Commit `stream-trim: caption looks docs, 1.59.0` and push.
- [ ] **Step 5:** Update memory `project_stream_trim.md` with one line on caption looks.
