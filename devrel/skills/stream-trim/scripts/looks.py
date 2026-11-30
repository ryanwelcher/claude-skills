"""Caption looks for shorts: font, size, text and glow colours, and a colour
for the word being spoken. stream-shorts ships a few in caption-looks.json;
each person adds their own in ~/.config/stream-trim/caption-looks.json.

A look: {"label", "font": {"name", "file"}, "size": 80-180, "text": "#RRGGBB",
"glow": "#RRGGBB", "highlight": "#RRGGBB" or null}. Fonts must be static
files: libass draws a variable font at its default weight."""
import json
import os
import re
import subprocess

import profiles

HERE = os.path.dirname(os.path.abspath(__file__))
BUILTIN = os.path.join(HERE, "..", "..", "stream-shorts", "scripts", "caption-looks.json")
SETTINGS = ("font", "size", "text", "glow", "highlight")
ID = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")
COLOUR = re.compile(r"#[0-9A-Fa-f]{6}")


class LookError(Exception):
    def __init__(self, msg, code=400):
        super().__init__(msg)
        self.code = code


def personal_path():
    return os.path.join(profiles.config_dir(), "caption-looks.json")


def fonts(run=subprocess.run):
    """Installed static fonts: [{"name", "file", "path"}], sorted by name."""
    try:
        r = run(["fc-list", "-f", "%{file}|%{variable}|%{fullname[0]}|%{family[0]}|%{style[0]}\n"],
                capture_output=True, text=True)
    except OSError:
        return []
    rows = [line.split("|") for line in r.stdout.splitlines() if line.count("|") == 4]
    variable = {path for path, var, *_ in rows if var == "True"}
    out = {}
    for path, _, full, family, style in rows:
        name = full or f"{family} {style}".strip()
        if path in variable or not name:
            continue
        out.setdefault((name, os.path.basename(path)), path)
    return [{"name": n, "file": f, "path": p} for (n, f), p in sorted(out.items())]


def installed(file, font_list):
    return any(f["file"] == file for f in font_list)


def validate(look, font_list, check_font=True):
    """A cleaned copy of the look, or LookError (400). check_font=False skips
    the installed check (a saved look whose font was since removed still loads;
    rendering then says the font is missing)."""
    if not isinstance(look, dict):
        raise LookError("a look must be an object")
    label = look.get("label")
    if not isinstance(label, str) or not label.strip():
        raise LookError("a look needs a name")
    font = look.get("font")
    if not isinstance(font, dict) or not all(isinstance(font.get(k), str) and font[k] for k in ("name", "file")):
        raise LookError('font must be {"name", "file"}')
    if check_font and not installed(font["file"], font_list):
        raise LookError(f"{font['file']} isn't an installed static font")
    size = look.get("size")
    if isinstance(size, bool) or not isinstance(size, int) or not 80 <= size <= 180:
        raise LookError("size must be a whole number from 80 to 180")
    for k in ("text", "glow"):
        if not isinstance(look.get(k), str) or not COLOUR.fullmatch(look[k]):
            raise LookError(f"{k} must be a #RRGGBB colour")
    hl = look.get("highlight")
    if hl is not None and (not isinstance(hl, str) or not COLOUR.fullmatch(hl)):
        raise LookError("highlight must be a #RRGGBB colour or null")
    return {"label": label.strip(), "font": {"name": font["name"], "file": font["file"]}, "size": size,
            "text": look["text"].upper(), "glow": look["glow"].upper(), "highlight": hl and hl.upper()}


def _builtins(font_list):
    with open(BUILTIN) as f:
        data = json.load(f)["looks"]
    out = {}
    for key, look in data.items():
        look = dict(look)
        fallback = look.pop("fallback_font", None)
        if fallback and not installed(look["font"]["file"], font_list):
            look["font"] = fallback
        out[key] = {**look, "builtin": True}
    return out


def _personal():
    """(looks, error)."""
    path = personal_path()
    try:
        with open(path) as f:
            data = json.load(f)
        if not isinstance(data, dict) or not isinstance(data.get("looks", {}), dict):
            raise ValueError('expected {"looks": {...}}')
        return data.get("looks", {}), None
    except FileNotFoundError:
        return {}, None
    except (OSError, ValueError) as e:
        return {}, f"{path} can't be read, so your own looks are left out: {e}"


def load(profile, font_list):
    """{"looks": {id: look + "builtin"}, "default": id, "error": text or None}."""
    looks = _builtins(font_list)
    white = looks["jost-white"]
    looks["profile"] = {**{k: white[k] for k in SETTINGS}, "font": dict(profile["caption_font"]),
                        "label": f"Profile default ({profile['caption_font']['name']})", "builtin": True}
    personal, error = _personal()
    skipped = []
    for key, look in personal.items():
        if key in looks:
            skipped.append(f"{key} (a built-in look has that name)")
            continue
        try:
            looks[key] = {**validate(look, font_list, check_font=False), "builtin": False}
        except LookError as e:
            skipped.append(f"{key} ({e})")
    if skipped and not error:
        error = f"{personal_path()}: left out " + "; ".join(skipped)
    default = profile.get("caption_look")
    return {"looks": looks, "default": default if default in looks else "profile", "error": error}


def resolve(look_id, loaded):
    """(id, settings) for a look id; an unknown or missing id gives the default."""
    key = look_id if look_id in loaded["looks"] else loaded["default"]
    look = loaded["looks"][key]
    return key, {k: look.get(k) for k in SETTINGS}


def _write(looks):
    path = personal_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump({"looks": looks}, f, indent=2)
    os.replace(tmp, path)


def save(look_id, look, overwrite, font_list):
    if not isinstance(look_id, str) or not ID.fullmatch(look_id):
        raise LookError("a look's id is lower case letters, digits and dashes")
    clean = validate(look, font_list)
    if look_id == "profile" or look_id in _builtins(font_list):
        raise LookError(f"{look_id} is a built-in look; pick another name", 409)
    personal, error = _personal()
    if error:
        raise LookError(error, 409)
    if look_id in personal and not overwrite:
        raise LookError(f"you already have a look called {look_id}", 409)
    personal[look_id] = clean
    _write(personal)


def delete(look_id):
    personal, error = _personal()
    if error or look_id not in personal:
        raise LookError(f"{look_id} isn't one of your looks", 404)
    del personal[look_id]
    _write(personal)
