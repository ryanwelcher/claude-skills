import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(HERE, "..", "scripts")
CAPTIONS = os.path.join(SCRIPTS, "make-captions.py")
LOOKS = os.path.join(SCRIPTS, "caption-looks.json")
WORDS = os.path.join(HERE, "fixtures", "caption-words.json")
TODAY = os.path.join(HERE, "fixtures", "captions-today.ass")


def look(**kw):
    base = {"label": "T", "font": {"name": "Inter 18pt Black", "file": "Inter_18pt-Black.ttf"},
            "size": 100, "text": "#FFFFFF", "glow": "#102030", "highlight": None}
    base.update(kw)
    return base


class CaptionLooksTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def run_captions(self, *flags):
        out = os.path.join(self.tmp.name, "c.ass")
        r = subprocess.run([sys.executable, CAPTIONS, *flags, WORDS, "0.8", "4.4", out],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(out, encoding="utf-8") as f:
            return f.read()

    def face_lines(self, ass):
        return [l for l in ass.splitlines() if l.startswith("Dialogue: 1,")]

    def test_no_look_unchanged(self):
        with open(TODAY, encoding="utf-8") as f:
            self.assertEqual(self.run_captions(), f.read())

    def test_jost_white_byte_identical(self):
        with open(LOOKS) as f:
            white = json.load(f)["looks"]["jost-white"]
        self.assertEqual(self.run_captions("--look", json.dumps(white)), self.run_captions())

    def test_builtin_looks(self):
        with open(LOOKS) as f:
            got = json.load(f)["looks"]
        self.assertEqual(sorted(got), ["inter-punch", "jost-white", "jost-yellow"])
        self.assertIsNone(got["jost-white"]["highlight"])
        self.assertEqual(got["jost-yellow"]["highlight"], "#FFD400")

    def test_look_styles(self):
        ass = self.run_captions("--look", json.dumps(look(text="#FFD400")))
        self.assertIn("Style: Glow,Inter 18pt Black,100,&H00302010,&H00302010,&H40302010,", ass)
        self.assertIn("Style: Face,Inter 18pt Black,100,&H0000D4FF,&H0000D4FF,&H0000D4FF,", ass)

    def test_highlight_per_word(self):
        ass = self.run_captions("--look", json.dumps(look(highlight="#00FF00")))
        face = self.face_lines(ass)[0]
        self.assertEqual(face.count("\\t(") - 2, 6)  # two whips, then two changes per word
        self.assertEqual(face.count("\\1c&H0000FF00&\\3c&H0000FF00&"), 3)
        # libass reads \t(0,0,...) as "fade over the whole event", so a word that starts the
        # event switches at 1 ms instead.
        self.assertNotIn("\\t(0,0,", face)
        self.assertIn("\\t(1,1,\\1c&H0000FF00&\\3c&H0000FF00&)", face)      # HELLO starts the event
        self.assertIn("\\t(400,400,\\1c&H00FFFFFF&\\3c&H00FFFFFF&)", face)  # and ends 400 ms later
        self.assertIn("\\t(500,500,\\1c&H0000FF00&", face)                  # WORLD at 1.5 s
        glow = [l for l in ass.splitlines() if l.startswith("Dialogue: 0,")][0]
        self.assertNotIn("\\1c", glow)

    def test_highlight_null_writes_none(self):
        self.assertNotIn("\\1c", self.run_captions("--look", json.dumps(look())))

    def test_highlight_escapes_words(self):
        ass = self.run_captions("--look", json.dumps(look(highlight="#00FF00")))
        last = self.face_lines(ass)[-1]
        self.assertTrue(last.endswith("}(X)"), last)

    def test_bad_look(self):
        out = os.path.join(self.tmp.name, "c.ass")
        r = subprocess.run([sys.executable, CAPTIONS, "--look", '{"size": 128}', WORDS, "0.8", "4.4", out],
                           capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("ERROR: --look", r.stderr)


if __name__ == "__main__":
    unittest.main()
