# Caption looks for shorts

Status: approved by Ryan, 2026-11-30.

## Intent

Today every short gets the same captions: white letters, a navy glow, size 128, in the profile's font. Ryan wants:

1. **Teammates to make their own look** (their font and colours) instead of inheriting his.
2. **A look picked per short**, so different shorts can look different.

A look is: **font, text colour, glow colour, size, and a highlight colour for the word being spoken**. Looks are made in a builder on the stream-trim page that previews with the real caption renderer, so what you see is what renders.

## Goals

- Named caption looks, saved to a file; stream-shorts ships a few, each person adds their own.
- A **Captions** switch in each short's editor, next to the layout switch. The still, the Play draft and the render all use the picked look.
- A look builder on the page: font picker, three colour pickers, a "no highlight" option, a size slider, a live still and the Play draft, and **Save as look**.
- The current word lights up in the highlight colour while it's spoken, then goes back to the text colour.
- Ryan's shorts render exactly as today unless he picks another look.

## Non-goals

- Changing motion or grouping: words per group (3), all caps, and the whip-in/whip-out blur stay as they are for every look.
- Caption position: each layout's `caption_y` still decides it.
- Boxes behind text, emoji, per-word sizes, other animations.
- Fonts that aren't installed. The builder lists installed fonts; installing one is up to the person.

## Anti-goals

- A preview that doesn't match the render. Previews must go through the same `make-captions.py` and libass path as the render.
- Any change to Ryan's existing output. The golden test (`stream-trim/tests/test_golden.py`) must pass unchanged.

## Constraints

- Captions are ASS subtitles drawn by libass in ffmpeg. Colours in ASS are `&HAABBGGRR`; the looks file uses `#RRGGBB` and the code converts.
- libass ignores the weight axis of variable fonts and draws their default weight, so a look's font must be a static file. Fontconfig (`fc-list`, installed with the homebrew ffmpeg) knows which installed fonts are variable; the builder lists static ones only.
- `render-short.sh` today checks the font file is in `~/Library/Fonts` or `/Library/Fonts`. It will check through `fc-list` instead, so any font fontconfig can find works, including system fonts.
- macOS only, like the rest of stream-trim.

## Approaches

- **A. Builder inside the stream-trim page, previews through the real renderer (picked).** Exact previews, reuses the page's frames, Play drafts and per-short switches. Only works with a stream open, which every user has.
- **B. Standalone page with browser-drawn previews.** Instant, no recording needed, but the browser draws glow, outline and weight differently from libass, so looks would render differently from how they were tuned.
- **C. No builder; describe the look to Claude.** Cheapest, but teammates can't tune by eye.

Ryan picked A.

## Design

### The look

```json
"jost-white": {
  "label": "Jost white",
  "font": {"name": "Jost SemiBold", "file": "Jost-SemiBold.ttf"},
  "size": 128,
  "text": "#FFFFFF",
  "glow": "#2D2B55",
  "highlight": null
}
```

- `size`: 80 to 180 (caption font size in the 1080x1920 frame).
- `highlight`: a colour, or `null` for none.
- The key is the look's id (lower case, letters, digits and dashes).

### Where looks live

- **Built-in:** `stream-shorts/scripts/caption-looks.json`. Ships `jost-white` (today's look, exactly), plus two starting points with a highlight: `jost-yellow` (white text, yellow `#FFD400` highlight) and `inter-punch` (Inter Black if installed, else Jost; white text, dark glow, green highlight). *(My call: the starters, so the switch has something to show on day one.)*
- **Personal:** `~/.config/stream-trim/caption-looks.json`, same shape. Personal looks are added to the built-ins; a personal look can't reuse a built-in id. Saving never touches the built-in file.
- **Profile:** new optional key `caption_look` (a look id) is the default for new shorts. When it's missing, the default is a look with the id `profile`, labelled "Profile default (<font name>)": `jost-white`'s colours and size with the profile's `caption_font`, so existing teammate profiles keep their font. It shows in `/api/looks` (as `"builtin": true`, not editable) and in the Captions switch like any other look; picking "Jost white" instead really gives Jost. `caption_font` stays required for now. Ryan's `ryan-obs` gets no `caption_look`, so his default resolves to today's look exactly. *(My call, from the builder check.)*

### Per short

- A clip in `candidates.json` / `shorts.json` can have `"caption_look": "<id>"`. Missing means the profile default. A rendered clip in `shorts.json` also stores the resolved look it was rendered with (`"look": {...}`), so **Re-render** appears when either the clip's look id changes or that look's settings were changed since (for example a personal look overwritten in the builder). *(My call.)*
- The editor gets a **Captions** switch (a select of every look's label) beside the layout switch. The editor's normal still stays layout-only, so the crop slider stays fast. Changing the Captions switch shows a still with captions in that look (the `--still` below), which stays up until the next crop or layout change brings the plain still back. *(My call: captions on every slider move would make it slow.)*
- `shorts.py` resolves the clip's look to its full settings and passes them to `render-short.sh`, which passes them to `make-captions.py` as `--look <json>`. Without `--look`, `make-captions.py` writes exactly today's file.

### Highlight

Within a group, each word's run of text gets its own colour override: it starts in the text colour, switches to the highlight colour at the word's start, and back to the text colour at its end (`\t` colour changes on the Face layer, times relative to the event). The whole word changes, letters and outline both (`\1c` and `\3c` together), so the highlighted word looks as heavy as its neighbours. *(Ryan's call.)* The Glow layer doesn't change. With `highlight: null` no overrides are written, so the file matches today's.

### Still with captions

The editor's still today shows the layout only. A new `render-short.sh --still <seconds>` mode (and `shorts.py --still`) draws one frame at that time with the layout and captions burned in, at full size. The server picks a time in the middle of a word that's mid-group, so a highlighted word is visible.

### The builder

- **Open it:** a **Caption looks** button in the Shorts bar. It opens a panel over the editor, using the selected short (or the first one) for its preview.
- **Controls:** start from an existing look (select), font (a select of installed static fonts by family and style, from `GET /api/fonts`), text colour, glow colour, highlight colour with a **No highlight** checkbox, size slider. Native `<input type="color">` pickers.
- **Preview:** the still with captions, redrawn about half a second after the last change (one render at a time; a newer request replaces a waiting one). **Play** makes the usual 540x960 draft with this look so the highlight can be seen moving.
- **Save as look:** asks for a name, makes the id from it, writes it to the personal file (409 if the id is a built-in or already exists, unless it's the person's own look and they confirm overwriting it). A personal look can also be deleted from the builder. Built-ins can't be changed or deleted.
- **Use on this short:** sets the short's look to the one being built (after saving).

### Server API

- `GET /api/looks`: `{"looks": {id: look + "builtin": bool}, "default": id}`.
- `POST /api/looks`: `{"id", "look", "overwrite": bool}` saves a personal look. Validates every field.
- `DELETE`-style `POST /api/looks/delete`: `{"id"}`, personal only.
- `GET /api/fonts`: `[{"name": family + style, "file": file name, "path"}]`, static fonts only, sorted.
- `POST /api/shorts/still`: `{"n", "look": {...} | "id"}` renders the caption still and returns its URL; same single-worker queue as previews.
- `/api/shorts` includes each clip's `caption_look` and the resolved default.

### First-run setup

The builder previews on a short, and shorts only exist once the shortlist is written (step 7), after first-run setup is over. So the look step happens then: when the shortlist is in and the profile has no `caption_look`, Claude tells the person they can make their own caption look with **Caption looks** in the Shorts bar, and when they save one, asks whether to make it their default and writes `caption_look` to their profile file. Until then their shorts use the profile default. *(My call, from the builder check.)*

### Tests

- `make-captions.py`: no `--look` gives byte-identical output to today; `--look` sets font, size and both colours in the styles (BGR conversion checked on a known colour); a highlight writes one override per word (letters and outline) with times matching the words; `highlight: null` writes none.
- Looks: built-in file loads; personal looks merge; a personal look reusing a built-in id is refused; validation (bad colour, size out of range, missing font) refused; profile default resolution with and without `caption_look`.
- `render-short.sh`: `--still` dry run prints one frame with layout and `ass=`; the font check uses fontconfig and errors clearly when the font isn't found.
- Server: looks, fonts, still and save/delete endpoints; per-clip `caption_look` reaches the render command.
- Golden test unchanged.
- `test_page.py`: Captions switch, builder controls, Save as look.

## Left to the builder

- Panel styling within the page's look.
- How the still time is chosen when a short has no mid-group word (fall back to its middle).
- Font list details (grouping, search box if the list is long).
