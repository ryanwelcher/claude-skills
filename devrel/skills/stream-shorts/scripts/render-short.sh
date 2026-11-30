#!/usr/bin/env bash
# Render one vertical short (1080x1920) from a stream recording: facecam band
# on top, screen crop below, word-by-word captions burned in, mic audio only.
#
# Usage:
#   render-short.sh [options] <recording> <words.json> <start> <end> <out>
#
#   <start> <end>  seconds or HH:MM:SS(.ss) on the transcript clock (the times
#                  sentences.py prints). Padding is added here.
#   <out>          the .mp4 to write, or with --preview a .jpg of the layout at
#                  the middle of the clip (no captions, no audio, fast).
#
#   --layout NAME  a layout from layouts.json (default: its "default").
#   --pan-x PX     left edge of the layout's panning band, in 1920-wide pixels
#                  (range per layout; coding-rebrand: 0-882, default 200).
#                  --screen-x is the old name and still works.
#   --fixes JSON   per-clip caption fixes, {"heard": "meant"}, on top of
#                  glossary.json.
#   --mix-audio SCRIPT
#                  use SCRIPT (stream-trim's short_audio.py) to render the
#                  audio: the stream-trim mix and voice chain instead of the
#                  mic track alone. Raw OBS recordings only. Render mode only.
#   --mic-track N, --mic-lag-frames F, --transcript-lag-frames F
#                  the recording setup, from a stream-trim profile: the mic's
#                  OBS track (1-based), how many frames late the mic runs, and
#                  how late the track the transcript came from runs. Without
#                  them: the raw OBS layout (mic on track 2, both 9 frames)
#                  for 6+ tracks, else mic on track 1 and no lag.
#   --font-name NAME, --font-file FILE
#                  caption font (default Jost SemiBold, Jost-SemiBold.ttf).
#   --look JSON    a caption look (font, size, colours, highlight; see
#                  make-captions.py). Its font replaces --font-name/--font-file.
#   --still SECS   write one full-size frame at SECS (transcript clock) with
#                  the layout and captions to <out> (a .jpg).
#   --draft        a quick look at the clip: 540x960, mic audio only (ignores
#                  --mix-audio), same cut, crop and captions.
#   --preview      write the layout frame instead of the clip.
#   --captions     print the caption text instead of rendering (no ffmpeg).
#   --dry-run      print the ffmpeg command instead of running it.
#
# Works on either file:
#   - the raw OBS recording (6 audio tracks). The mic is OBS track 2, which
#     runs 9 frames late; so does the Full Mix the transcript was made from.
#     The video is cut that much earlier so voice, captions and picture line up.
#   - stream-prep's <name>-edit.mp4 (4 tracks). The mic is the first track and
#     already in sync.
#
# Crop boxes and caption height come from layouts.json (see layout.py).

set -euo pipefail

LAYOUT_NAME=""
PAN_X=""
FIXES="{}"
MIX_AUDIO=""
MIC_TRACK=""
MIC_LAG=""
TRANSCRIPT_LAG=""
FONT_NAME=""
FONT_FILE="Jost-SemiBold.ttf"
LOOK=""
STILL=""
DRAFT=0
MODE=render
DRY=0
while [ $# -gt 0 ]; do
  case "$1" in
    --layout) LAYOUT_NAME="$2"; shift 2 ;;
    --pan-x|--screen-x) PAN_X="$2"; shift 2 ;;
    --fixes) FIXES="$2"; shift 2 ;;
    --mix-audio) MIX_AUDIO="$2"; shift 2 ;;
    --mic-track) MIC_TRACK="$2"; shift 2 ;;
    --mic-lag-frames) MIC_LAG="$2"; shift 2 ;;
    --transcript-lag-frames) TRANSCRIPT_LAG="$2"; shift 2 ;;
    --font-name) FONT_NAME="$2"; shift 2 ;;
    --font-file) FONT_FILE="$2"; shift 2 ;;
    --look) LOOK="$2"; shift 2 ;;
    --still) STILL="$2"; MODE=still; shift 2 ;;
    --draft) DRAFT=1; shift ;;
    --preview) MODE=preview; shift ;;
    --captions) MODE=captions; shift ;;
    --dry-run) DRY=1; shift ;;
    *) break ;;
  esac
done

if [ $# -ne 5 ]; then
  echo "ERROR: usage: render-short.sh [--layout NAME] [--pan-x PX] [--fixes JSON] [--mix-audio SCRIPT] [--draft|--preview|--captions] [--dry-run] <recording> <words.json> <start> <end> <out>" >&2
  exit 1
fi
IN="$1"; WORDS="$2"; OUT="$5"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

[ -f "$IN" ] || [ "$MODE" = captions ] || { echo "ERROR: recording not found: $IN" >&2; exit 1; }
[ -f "$WORDS" ] || { echo "ERROR: words.json not found: $WORDS" >&2; exit 1; }

to_secs() {
  echo "$1" | awk -F: '{ s = 0; for (i = 1; i <= NF; i++) s = s * 60 + $i; print s }'
}
START="$(to_secs "$3")"
END="$(to_secs "$4")"

# A little air before the first word and after the last.
S="$(awk -v s="$START" 'BEGIN { s -= 0.2; print (s < 0 ? 0 : s) }')"
E="$(awk -v e="$END" 'BEGIN { print e + 0.4 }')"
DUR="$(awk -v s="$S" -v e="$E" 'BEGIN { print e - s }')"
# A very quick fade in and out, so a cut close to a word doesn't click.
FADE=0.05
FADES="afade=t=in:d=$FADE,afade=t=out:st=$(awk -v d="$DUR" -v f="$FADE" 'BEGIN { print d - f }'):d=$FADE"

# Layout first: a bad name or pan value should fail before any slow work.
LAYOUT_OUT="$(python3 "$SCRIPT_DIR/layout.py" "$LAYOUT_NAME" "$PAN_X")"
LAYOUT="$(sed -n 1p <<< "$LAYOUT_OUT")"
CAPTION_Y="$(sed -n 2p <<< "$LAYOUT_OUT")"

LOOK_ARGS=()
if [ -n "$LOOK" ]; then
  LOOK_ARGS=(--look "$LOOK")
  FONT_FILE="$(python3 -c 'import json, sys; print(json.loads(sys.argv[1])["font"]["file"])' "$LOOK")" \
    || { echo "ERROR: --look is not a caption look" >&2; exit 1; }
fi

if [ "$MODE" = captions ]; then
  python3 "$SCRIPT_DIR/make-captions.py" --text --caption-y "$CAPTION_Y" --fixes "$FIXES" "$WORDS" "$S" "$E" -
  exit 0
fi

# Print a command, or run it.
run() {
  if [ "$DRY" -eq 1 ]; then printf '%q ' "$@"; echo; else "$@"; fi
}

AUDIO_TRACKS="$(ffprobe -v error -select_streams a -show_entries stream=index -of csv=p=0 "$IN" | wc -l | tr -d ' ')"
FPS="$(ffprobe -v error -select_streams v:0 -show_entries stream=r_frame_rate -of csv=p=0 "$IN")"
if [ "$AUDIO_TRACKS" -ge 6 ]; then
  MIC=1
  DEFAULT_LAG=9
else
  MIC=0
  DEFAULT_LAG=0
fi
[ -z "$MIC_TRACK" ] || MIC=$((MIC_TRACK - 1))
TRANSCRIPT_LAG="${TRANSCRIPT_LAG:-$DEFAULT_LAG}"
MIC_LAG="${MIC_LAG:-$DEFAULT_LAG}"
frames() { awk -v r="$FPS" -v n="$1" 'BEGIN { split(r, f, "/"); print n * f[2] / f[1] }'; }
# Transcript times are on the clock of the track the transcript came from;
# the video is cut that much earlier.
OFFSET="$(frames "$TRANSCRIPT_LAG")"
VS="$(awk -v s="$S" -v o="$OFFSET" 'BEGIN { v = s - o; print (v < 0 ? 0 : v) }')"
# The mic plays MIC_LAG frames after the picture, so its cut starts that much
# after the video's. With the same lag as the transcript that's S itself.
if [ "$MIC_LAG" = "$TRANSCRIPT_LAG" ]; then
  AS="$S"
else
  AS="$(awk -v v="$VS" -v l="$(frames "$MIC_LAG")" 'BEGIN { printf "%.6f", v + l }')"
fi

if [ "$MODE" = preview ]; then
  MID="$(awk -v v="$VS" -v d="$DUR" 'BEGIN { print v + d / 2 }')"
  run ffmpeg -nostdin -loglevel error -y -ss "$MID" -i "$IN" -frames:v 1 \
    -filter_complex "${LAYOUT}[v]" -map "[v]" -q:v 3 "$OUT"
  [ "$DRY" -eq 1 ] || echo "PREVIEW: $OUT"
  exit 0
fi

# Read the whole list first: under pipefail, grep -q exiting early would kill
# ffmpeg with SIGPIPE and fail the check even when the filter is there.
FILTERS="$(ffmpeg -hide_banner -filters 2>/dev/null)"
if ! grep -qw ass <<< "$FILTERS"; then
  echo "ERROR: this ffmpeg can't burn in captions (no libass). Install the homebrew-ffmpeg build:" >&2
  echo "  brew uninstall ffmpeg && brew tap homebrew-ffmpeg/ffmpeg && brew install homebrew-ffmpeg/ffmpeg/ffmpeg" >&2
  exit 1
fi

# Without the font libass silently swaps in another one. Fontconfig finds
# fonts wherever they're installed, including the system's.
FONTS="$(fc-list -f '%{file}\n' 2>/dev/null || true)"
if ! awk -v f="/$FONT_FILE" 'substr($0, length($0) - length(f) + 1) == f { found = 1 } END { exit !found }' <<< "$FONTS"; then
  if [ "$FONT_FILE" = "Jost-SemiBold.ttf" ]; then
    echo "ERROR: caption font missing. Install the static Jost-SemiBold.ttf (Google Fonts, Jost) into ~/Library/Fonts." >&2
  else
    echo "ERROR: caption font missing. Install $FONT_FILE into ~/Library/Fonts." >&2
  fi
  exit 1
fi

# ffmpeg's filter syntax chokes on spaces, quotes and colons in a path, and
# recordings live under "My Drive", so the captions go in a plain temp path.
TMP="$(mktemp -d)"
# A dry run keeps the captions file so the printed command can be checked.
[ "$DRY" -eq 1 ] || trap 'rm -rf "$TMP"' EXIT
FONT_ARGS=()
[ -z "$FONT_NAME" ] || FONT_ARGS=(--font "$FONT_NAME")
python3 "$SCRIPT_DIR/make-captions.py" --caption-y "$CAPTION_Y" --fixes "$FIXES" ${FONT_ARGS[@]+"${FONT_ARGS[@]}"} ${LOOK_ARGS[@]+"${LOOK_ARGS[@]}"} "$WORDS" "$S" "$E" "$TMP/captions.ass"

if [ "$MODE" = still ]; then
  # Captions are timed from S, so the frame is stamped with its time in the clip.
  REL="$(awk -v t="$(to_secs "$STILL")" -v s="$S" 'BEGIN { r = t - s; print (r < 0 ? 0 : r) }')"
  AT="$(awk -v v="$VS" -v r="$REL" 'BEGIN { print v + r }')"
  mkdir -p "$(dirname "$OUT")"
  run ffmpeg -nostdin -loglevel error -y -ss "$AT" -i "$IN" -frames:v 1 \
    -filter_complex "${LAYOUT},setpts=PTS-STARTPTS+${REL}/TB,ass=$TMP/captions.ass[v]" -map "[v]" -q:v 3 "$OUT"
  [ "$DRY" -eq 1 ] || echo "STILL: $OUT"
  exit 0
fi

mkdir -p "$(dirname "$OUT")"
VSCALE=""
VRATE=12M
if [ "$DRAFT" -eq 1 ]; then
  MIX_AUDIO=""
  VSCALE=",scale=540:960"
  VRATE=3M
fi
if [ -n "$MIX_AUDIO" ]; then
  # With a profile's --mic-track, short_audio.py checks the tracks itself.
  if [ -z "$MIC_TRACK" ] && [ "$AUDIO_TRACKS" -lt 6 ]; then
    echo "ERROR: --mix-audio needs the raw OBS recording (6 audio tracks)" >&2
    exit 1
  fi
  # The WAV starts at the video cut, so it needs no offset of its own.
  run python3 "$MIX_AUDIO" "$IN" "$VS" "$DUR" "$TMP/audio.wav"
  run ffmpeg -nostdin -loglevel error -stats -y \
    -ss "$VS" -t "$DUR" -i "$IN" \
    -i "$TMP/audio.wav" \
    -filter_complex "${LAYOUT},ass=$TMP/captions.ass[v];[1:a]${FADES}[a]" \
    -map "[v]" -map "[a]" \
    -c:v h264_videotoolbox -b:v 12M -profile:v high \
    -c:a aac -b:a 192k -ar 48000 \
    -movflags +faststart "$OUT"
  [ "$DRY" -eq 1 ] || echo "SHORT: $OUT"
  exit 0
fi
run ffmpeg -nostdin -loglevel error -stats -y \
  -ss "$VS" -t "$DUR" -i "$IN" \
  -ss "$AS" -t "$DUR" -i "$IN" \
  -filter_complex "${LAYOUT},ass=$TMP/captions.ass${VSCALE}[v];[1:a:${MIC}]loudnorm=I=-14:TP=-1.5:LRA=11,${FADES}[a]" \
  -map "[v]" -map "[a]" \
  -c:v h264_videotoolbox -b:v "$VRATE" -profile:v high \
  -c:a aac -b:a 192k -ar 48000 \
  -movflags +faststart "$OUT"

[ "$DRY" -eq 1 ] || echo "SHORT: $OUT"
