import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

from test_mix_audio import FONT, LIBASS, RENDER, SHORTS, make_mp4

LOOK = {"label": "T", "font": {"name": "Inter Bold", "file": "Jost-SemiBold.ttf"},
        "size": 101, "text": "#FFFFFF", "glow": "#102030", "highlight": "#FFD400"}
NO_LAG = ["--mic-track", "1", "--mic-lag-frames", "0", "--transcript-lag-frames", "0"]


@unittest.skipUnless(FONT and LIBASS, "needs the Jost font and an ffmpeg with libass")
class LookFlagsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = cls.tmp.name
        cls.two = os.path.join(d, "two.mp4")
        make_mp4(cls.two, 2, 6)
        cls.words = os.path.join(d, "words.json")
        with open(cls.words, "w") as f:
            json.dump([[1.0, 1.4, "hello"], [1.5, 2.0, "world"]], f)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def dry(self, *flags, out="01-x.mp4"):
        r = subprocess.run(["bash", RENDER, "--dry-run", *NO_LAG, *flags, self.two, self.words, "1", "3",
                            os.path.join(self.tmp.name, out)], capture_output=True, text=True)
        r.stdout = r.stdout.replace("\\", "")
        return r

    def captions_of(self, text):
        with open(re.search(r"ass=(\S+?/captions\.ass)", text).group(1)) as f:
            return f.read()

    def test_look_reaches_captions(self):
        r = self.dry("--look", json.dumps(LOOK))
        self.assertEqual(r.returncode, 0, r.stderr)
        ass = self.captions_of(r.stdout)
        self.assertIn("Style: Face,Inter Bold,101,", ass)
        self.assertIn("\\1c&H0000D4FF&", ass)

    def test_still_dry_run(self):
        r = self.dry("--still", "1.5", "--look", json.dumps(LOOK), out="01-x.still.jpg")
        self.assertEqual(r.returncode, 0, r.stderr)
        ff = [l for l in r.stdout.splitlines() if l.startswith("ffmpeg")]
        self.assertEqual(len(ff), 1)
        self.assertIn("-frames:v 1", ff[0])
        self.assertIn("-ss 1.5 ", ff[0])                        # S = 0.8, so 0.7 s into the clip
        self.assertIn("setpts=PTS-STARTPTS+0.7/TB,ass=", ff[0])
        self.assertNotIn("-map [a]", ff[0])
        self.assertIn("Style: Face,Inter Bold,101,", self.captions_of(r.stdout))

    def test_first_word_lit_by_libass(self):
        # A real libass frame 0.3 s into a group whose first word is being spoken.
        captions = os.path.join(os.path.dirname(RENDER), "make-captions.py")
        ass = os.path.join(self.tmp.name, "lit.ass")
        look = {**LOOK, "font": {"name": "Jost SemiBold", "file": "Jost-SemiBold.ttf"}, "highlight": "#FF0000"}
        subprocess.run([sys.executable, captions, "--look", json.dumps(look), self.words, "1.0", "3.0", ass], check=True)
        raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=black:s=1080x1920:d=1",
                              "-vf", f"ass={ass}", "-ss", "0.3", "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                             capture_output=True, check=True).stdout
        red = sum(1 for i in range(0, len(raw), 3) if raw[i] > 200 and raw[i + 1] < 60 and raw[i + 2] < 60)
        self.assertGreater(red, 500)

    def test_font_missing(self):
        look = {**LOOK, "font": {"name": "Nope Bold", "file": "Nope-Bold.ttf"}}
        r = self.dry("--look", json.dumps(look))
        self.assertEqual(r.returncode, 1)
        self.assertIn("caption font missing", r.stderr)
        self.assertIn("Nope-Bold.ttf", r.stderr)

    def manifest(self, name, clip):
        d = os.path.join(self.tmp.name, name)
        os.makedirs(d, exist_ok=True)
        path = os.path.join(d, "shorts.json")
        with open(path, "w") as f:
            json.dump({"recording": self.two, "words": self.words, "mic_track": 1, "mic_lag_frames": 0,
                       "transcript_lag_frames": 0,
                       "caption_font": {"name": "Jost SemiBold", "file": "Jost-SemiBold.ttf"},
                       "clips": [{"file": "01-x.mp4", "start": 1, "end": 3, **clip}]}, f)
        return path

    def test_shorts_py_passes_look(self):
        m = self.manifest("look", {"caption_look": "t", "look": LOOK})
        r = subprocess.run([sys.executable, SHORTS, "--dry-run", m, "1"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Style: Face,Inter Bold,101,", self.captions_of(r.stdout.replace("\\", "")))

    def test_shorts_py_still(self):
        m = self.manifest("still", {})
        r = subprocess.run([sys.executable, SHORTS, "--still", "1.5", "--dry-run", m, "1"],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        ff = next(l for l in r.stdout.replace("\\", "").splitlines() if l.startswith("ffmpeg"))
        self.assertTrue(ff.rstrip().endswith("01-x.still.jpg"), ff)


if __name__ == "__main__":
    unittest.main()
