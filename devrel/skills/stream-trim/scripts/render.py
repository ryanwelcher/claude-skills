"""Render the final video: frame-accurate In/Out and cuts on the raw OBS file, 4K
HEVC (software x265), the stream-trim mix and voice chain, two-pass loudness on the whole
mix. Writes renders/<name>-final.mp4 next to the recording, never over an existing one."""
import os
import subprocess
import tempfile

import audio_chain
import measure
import profiles

# x265 beat VideoToolbox in a test on the Nov 12 stream: SSIM 0.997 at 1.9 Mbps,
# against 0.995 at 5.5 Mbps for h264_videotoolbox, at about 2.5x realtime.
VIDEO = ["-c:v", "libx265", "-preset", "fast", "-crf", "24", "-tag:v", "hvc1",
         "-x265-params", "log-level=error"]
AUDIO = ["-c:a", "aac", "-b:a", "320k", "-ar", "48000"]


def final_path(raw):
    folder, name = os.path.split(raw)
    return os.path.join(folder, "renders", os.path.splitext(name)[0] + "-final.mp4")


def parse_progress(line, total_s):
    key, _, value = line.strip().partition("=")
    if key != "out_time_us" or not value.isdigit() or total_s <= 0:
        return None
    return min(100.0, int(value) / 1e6 / total_s * 100)


def _run(args, total_s, phase, progress, stop):
    """Run ffmpeg with -progress, report percent, kill it if stop is set.
    Returns stderr."""
    with tempfile.TemporaryFile(mode="w+") as err:
        p = subprocess.Popen(["ffmpeg", "-nostdin", "-hide_banner", "-nostats",
                              "-progress", "pipe:1", *args],
                             stdout=subprocess.PIPE, stderr=err, text=True)
        if progress:
            progress(0.0, phase)
        for line in p.stdout:
            if stop is not None and stop.is_set():
                p.kill()
                break
            pct = parse_progress(line, total_s)
            if pct is not None and progress:
                progress(pct, phase)
        p.wait()
        err.seek(0)
        stderr = err.read()
    if stop is not None and stop.is_set():
        raise RuntimeError("stopped")
    if p.returncode != 0:
        tail = "\n".join(stderr.strip().splitlines()[-20:])
        raise RuntimeError(f"ffmpeg failed:\n{tail}")
    return stderr


def snap_range(in_s, out_s, fps, duration):
    """In/Out on the frame grid. With -ss on the input, audio starts exactly
    at in_s but video at the next frame, so an off-grid In would put the
    video up to a frame early against the audio."""
    return round(in_s * fps) / fps, min(duration, round(out_s * fps) / fps)


def normalize_cuts(in_s, out_s, cuts, fps, duration):
    """Cuts (raw seconds, video clock) on the frame grid, clipped to In/Out,
    sorted, with overlapping or touching ones merged. Empty ones are dropped."""
    in_s, out_s = snap_range(in_s, out_s, fps, duration)
    spans = []
    for a, b in cuts or ():
        a, b = snap_range(max(a, in_s), min(b, out_s), fps, duration)
        if b > a:
            spans.append([a, b])
    spans.sort()
    merged = []
    for a, b in spans:
        if merged and a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    return merged


def keep_ranges(in_s, out_s, cuts):
    """The pieces of In..Out that normalized cuts leave, in order."""
    kept, at = [], in_s
    for a, b in cuts:
        if a > at:
            kept.append((at, a))
        at = max(at, b)
    if out_s > at:
        kept.append((at, out_s))
    return kept


def final_time(t, in_s, cuts):
    """Raw time `t` (video clock) on the final's clock: seconds from In, less
    the cut time before it. A time inside a cut maps to where the cut was."""
    before = sum(min(b, t) - a for a, b in cuts if a < t)
    return max(0.0, t - in_s - before)


# Each join fades the audio out and back in over this long, so a cut never clicks.
JOIN_FADE = 0.01


def _pieces(kept, start, fps, with_video):
    """Filters that cut [mix] (and [0:v]) into the `kept` pieces and join them
    into [cut] (and [v]). `kept` is in raw seconds; the input starts at `start`."""
    n = len(kept)
    parts = [f"[mix]asplit={n}" + "".join(f"[m{i}]" for i in range(n))]
    if with_video:
        parts.append(f"[0:v]split={n}" + "".join(f"[s{i}]" for i in range(n)))
    joins = ""
    for i, (a, b) in enumerate(kept):
        rel_a, rel_b = a - start, b - start
        fades = ""
        if i > 0:
            fades += f",afade=t=in:st=0:d={JOIN_FADE}"
        if i < n - 1:
            fades += f",afade=t=out:st={max(0.0, rel_b - rel_a - JOIN_FADE)}:d={JOIN_FADE}"
        parts.append(f"[m{i}]atrim=start={rel_a}:end={rel_b},asetpts=PTS-STARTPTS{fades}[a{i}]")
        if with_video:
            # Frame numbers, not seconds: the pieces sit on the frame grid.
            parts.append(f"[s{i}]trim=start_frame={round(rel_a * fps)}:end_frame={round(rel_b * fps)},"
                         f"setpts=PTS-STARTPTS[t{i}]")
            joins += f"[t{i}][a{i}]"
        else:
            joins += f"[a{i}]"
    parts.append(joins + (f"concat=n={n}:v=1:a=1[v][cut]" if with_video else f"concat=n={n}:v=0:a=1[cut]"))
    return ";" + ";".join(parts)


def render_final(raw, in_s, out_s, profile, progress=None, stop=None, cuts=None):
    out = final_path(raw)
    if os.path.exists(out):
        raise FileExistsError(f"{out} already exists")
    tracks, duration, fps = audio_chain.probe(raw)
    profiles.check_recording(profile, tracks)
    chain = profile["chain"]
    if not (0 <= in_s < out_s <= duration):
        raise ValueError(f"bad In/Out {in_s}/{out_s} for a {duration:.2f} s recording")

    cuts = normalize_cuts(in_s, out_s, cuts, fps, duration)
    in_s, out_s = snap_range(in_s, out_s, fps, duration)
    if out_s <= in_s:
        raise ValueError(f"In/Out {in_s}/{out_s} are less than a frame apart")
    kept = keep_ranges(in_s, out_s, cuts)
    if not kept:
        raise ValueError("the cuts remove everything between In and Out")
    # A cut that touches In or Out just moves it.
    in_s, out_s = kept[0][0], kept[-1][1]

    graph, shift = audio_chain.mix_graph(profile, fps)
    span = out_s - in_s
    length = sum(b - a for a, b in kept)
    if len(kept) == 1:
        measure_graph = graph + f";[mix]atrim=duration={length}[cut]"
        encode_graph = measure_graph + f";[0:v]trim=duration={length},setpts=PTS-STARTPTS[v]"
    else:
        measure_graph = graph + _pieces(kept, in_s, fps, with_video=False)
        encode_graph = graph + _pieces(kept, in_s, fps, with_video=True)
    # The mic needs `shift` more seconds of input than the edit spans, but never
    # past the end of the file.
    src = ["-ss", str(in_s), "-t", str(min(span + shift, duration - in_s)), "-i", raw]

    first = measure.parse_loudnorm(_run(
        src + ["-vn", "-filter_complex",
               measure_graph + f";[cut]loudnorm={audio_chain.loudness_target(chain)}:print_format=json[a]",
               "-map", "[a]", "-f", "null", "-"], length, "measuring", progress, stop))

    partial = out.replace("-final.mp4", "-final.partial.mp4")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    try:
        _run(src + ["-filter_complex",
                    encode_graph + f";[cut]{audio_chain.second_pass(chain, first)},atrim=duration={length}[a]",
                    "-map", "[v]", "-map", "[a]", *VIDEO, *AUDIO,
                    "-movflags", "+faststart", "-y", partial],
             length, "encoding", progress, stop)
        if stop is not None and stop.is_set():
            raise RuntimeError("stopped")
        os.replace(partial, out)
    finally:
        if os.path.exists(partial):
            os.remove(partial)
    return out
