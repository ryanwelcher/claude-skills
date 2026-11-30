import json
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "scripts"))

import looks  # noqa: E402
import profiles  # noqa: E402

JOST = {"name": "Jost SemiBold", "file": "Jost-SemiBold.ttf", "path": "/f/Jost-SemiBold.ttf"}
INTER = {"name": "Inter 18pt Black", "file": "Inter_18pt-Black.ttf", "path": "/f/Inter_18pt-Black.ttf"}
FONTS = [INTER, JOST]


def mine(**kw):
    base = {"label": "Mine", "font": {"name": "Jost SemiBold", "file": "Jost-SemiBold.ttf"},
            "size": 110, "text": "#FFFFFF", "glow": "#000000", "highlight": "#FF0000"}
    base.update(kw)
    return base


class LooksTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = mock.patch.dict(os.environ, {"STREAM_TRIM_CONFIG": self.tmp.name})
        env.start()
        self.addCleanup(env.stop)
        self.ryan = profiles.load("ryan-obs")

    def test_fonts_static_only(self):
        out = ("/f/Jost-Var.ttf|False|Jost Regular|Jost|Regular\n"
               "/f/Jost-Var.ttf|True||Jost|\n"
               "/f/Jost-SemiBold.ttf|False|Jost SemiBold|Jost|SemiBold\n"
               "/f/Odd.ttf|False||Odd|Bold\n"
               "/f/Inter_18pt-Black.ttf|False|Inter 18pt Black|Inter 18pt|Black\n")
        got = looks.fonts(run=lambda *a, **k: SimpleNamespace(stdout=out, returncode=0))
        self.assertEqual([f["name"] for f in got], ["Inter 18pt Black", "Jost SemiBold", "Odd Bold"])
        self.assertEqual(got[1], JOST)

    def test_builtins_load(self):
        got = looks.load(self.ryan, FONTS)
        for k in ("jost-white", "jost-yellow", "inter-punch", "profile"):
            self.assertTrue(got["looks"][k]["builtin"], k)
        self.assertIsNone(got["error"])

    def test_profile_default(self):
        got = looks.load(self.ryan, FONTS)
        self.assertEqual(got["default"], "profile")
        p, w = got["looks"]["profile"], got["looks"]["jost-white"]
        self.assertEqual(p["label"], "Profile default (Jost SemiBold)")
        for k in ("font", "size", "text", "glow", "highlight"):
            self.assertEqual(p[k], w[k], k)

    def test_profile_caption_look(self):
        self.assertEqual(looks.load({**self.ryan, "caption_look": "jost-yellow"}, FONTS)["default"], "jost-yellow")
        self.assertEqual(looks.load({**self.ryan, "caption_look": "gone"}, FONTS)["default"], "profile")

    def test_personal_merge(self):
        looks.save("mine", mine(), False, FONTS)
        got = looks.load(self.ryan, FONTS)
        self.assertFalse(got["looks"]["mine"]["builtin"])
        self.assertEqual(got["looks"]["mine"]["highlight"], "#FF0000")

    def test_personal_bad_file(self):
        with open(looks.personal_path(), "w") as f:
            f.write("{nope")
        got = looks.load(self.ryan, FONTS)
        self.assertIn("jost-white", got["looks"])
        self.assertIn("caption-looks.json", got["error"])

    def test_personal_bad_entries_named(self):
        # Hand-edited looks with missing fields or a built-in's id are left out, and named.
        with open(looks.personal_path(), "w") as f:
            json.dump({"looks": {"good": mine(), "no-text": {k: v for k, v in mine().items() if k != "text"},
                                 "jost-white": mine(), "gone-font": mine(font={"name": "X", "file": "X.ttf"})}}, f)
        got = looks.load(self.ryan, FONTS)
        self.assertIn("good", got["looks"])
        self.assertNotIn("no-text", got["looks"])
        self.assertEqual(got["looks"]["jost-white"]["builtin"], True)
        # A font that isn't installed still loads; rendering says the font is missing.
        self.assertIn("gone-font", got["looks"])
        self.assertIn("no-text", got["error"])
        self.assertIn("jost-white", got["error"])

    def test_reuse_builtin_refused(self):
        for key in ("jost-white", "profile"):
            with self.assertRaises(looks.LookError) as e:
                looks.save(key, mine(), True, FONTS)
            self.assertEqual(e.exception.code, 409)

    def test_save_exists(self):
        looks.save("mine", mine(), False, FONTS)
        with self.assertRaises(looks.LookError) as e:
            looks.save("mine", mine(size=120), False, FONTS)
        self.assertEqual(e.exception.code, 409)
        looks.save("mine", mine(size=120), True, FONTS)
        self.assertEqual(looks.load(self.ryan, FONTS)["looks"]["mine"]["size"], 120)

    def test_validate(self):
        bad = [("mine", mine(text="#FFF")), ("mine", mine(size=79)), ("mine", mine(size=181)),
               ("mine", mine(font={"name": "Nope", "file": "Nope.ttf"})), ("My Look", mine()),
               ("mine", mine(label="")), ("mine", mine(highlight="red"))]
        for key, look in bad:
            with self.assertRaises(looks.LookError, msg=(key, look)) as e:
                looks.save(key, look, False, FONTS)
            self.assertEqual(e.exception.code, 400)
        self.assertEqual(looks.validate(mine(highlight=None), FONTS)["highlight"], None)

    def test_fallback_font(self):
        got = looks.load(self.ryan, [JOST])
        self.assertEqual(got["looks"]["inter-punch"]["font"], {"name": "Jost SemiBold", "file": "Jost-SemiBold.ttf"})
        got = looks.load(self.ryan, FONTS)
        self.assertEqual(got["looks"]["inter-punch"]["font"]["file"], "Inter_18pt-Black.ttf")

    def test_delete(self):
        looks.save("mine", mine(), False, FONTS)
        looks.delete("mine")
        self.assertNotIn("mine", looks.load(self.ryan, FONTS)["looks"])
        with self.assertRaises(looks.LookError) as e:
            looks.delete("jost-white")
        self.assertEqual(e.exception.code, 404)

    def test_resolve(self):
        loaded = looks.load(self.ryan, FONTS)
        self.assertEqual(looks.resolve("gone", loaded)[0], "profile")
        self.assertEqual(looks.resolve(None, loaded)[0], "profile")
        key, look = looks.resolve("jost-yellow", loaded)
        self.assertEqual((key, look["highlight"]), ("jost-yellow", "#FFD400"))
        self.assertEqual(sorted(look), ["font", "glow", "highlight", "size", "text"])


if __name__ == "__main__":
    unittest.main()
