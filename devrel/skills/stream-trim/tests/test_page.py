import os
import re
import unittest

PAGE = os.path.join(os.path.dirname(__file__), "..", "scripts", "page.html")


class PageTest(unittest.TestCase):
    def test_page_static(self):
        with open(PAGE, encoding="utf-8") as f:
            page = f.read()
        self.assertNotIn("—", page)
        self.assertEqual(re.findall(r'(?:src|href)\s*=\s*["\']https?:', page), [])
        for ref in ("/api/state", "/api/render", "/api/stop", "/proxy.mp4", "/api/shorts",
                    "/api/shorts/preview", "/api/shorts/draft", "/api/shorts/captions", "/api/shorts/render"):
            self.assertIn(ref, page)
        # Shorts render progress: per clip and overall.
        self.assertIn('id="shorts-progress"', page)
        self.assertIn("st.percent", page)
        self.assertIn("Making the audio", page)
        # Streams tab and Show in Finder.
        for ref in ('id="tab-streams"', 'id="streams-view"', "/api/streams", "/api/reveal",
                    "Show in Finder", "navigator.clipboard", 'id="reveal-final"', 'id="reveal-shorts"'):
            self.assertIn(ref, page)
        # Title picker, early shorts, finding progress.
        for ref in ("/api/title", "SH.titles", 'id="finding"', 'id="final-title"', "Use this title",
                    "Outside your trim", "Transcribing"):
            self.assertIn(ref, page)
        self.assertNotIn('id="tab-shorts" disabled', page)
        # Thumbnail picker for the final and each short.
        for ref in ('id="final-thumbs"', "thumb-box", "Use this thumbnail", "Polish with vidIQ",
                    "Ask for a change", "Waiting for Claude", "/api/thumb", "/thumb?path="):
            self.assertIn(ref, page)
        # Per-card layout switch (Code + me / Just me).
        for ref in ('class="layouts"', "k.layout", "layout: k.layout"):
            self.assertIn(ref, page)
        # The overhauled Shorts tab: sections by state, dismiss, re-render.
        for ref in ('id="sec-pick"', 'id="sec-list"', 'id="sec-done"', 'id="sec-gone"', "/api/shorts/dismiss",
                    "Not this one", "Re-render", "Changed since render", "/shorts/file/"):
            self.assertIn(ref, page)
        # List + editor: a compact row per short on the left, one editor for the selected short on the right.
        for ref in ('id="short-list"', 'id="editor"', 'class="row', "selected", "Add to render", "Remove from render",
                    "k.pickBox", "already rendered as"):
            self.assertIn(ref, page)
        # The old folded cards are gone: every short edits in the one editor.
        for ref in (".card.collapsed", "k.open"):
            self.assertNotIn(ref, page)
        # The "Claude needs you in the terminal" banner.
        for ref in ("/api/attention", 'id="attention"', "document.title"):
            self.assertIn(ref, page)
        # The profile name shows next to the recording.
        self.assertIn('id="profile"', page)
        self.assertIn("S.profile", page)
        # Suggested caption fixes start ticked and applied.
        # (a rendered short reopens with the fixes it was rendered with)
        self.assertIn('class="sugg" data-i="${i}" ${h in k.accepted ? \'checked\' : \'\'}', page)
        self.assertIn("accepted: Object.fromEntries(sugg)", page)
        # Caption looks: a switch per short and the builder.
        for ref in ('class="look"', 'aria-label="Captions"', "caption_look: k.look", "/api/shorts/still",
                    'id="open-looks"', "Caption looks", 'id="looks-panel"', "/api/looks", "/api/fonts",
                    'type="color"', "No highlight", "Save as look", "Use on this short", "/api/looks/delete"):
            self.assertIn(ref, page)
        # The panel's image and video set display, so hidden needs its own rule to win.
        self.assertIn("#looks-panel [hidden] { display: none; }", page)
        # A personal looks file that can't be read says so on the page.
        self.assertIn("SH.looks_error", page)
        # Caption looks only: /#looks opens the Shorts tab with the builder open.
        self.assertIn("location.hash === '#looks'", page)
        self.assertIn("openLooksOnLoad", page)
        # Make the look in the builder the profile's default.
        for ref in ('id="lk-default"', "Make this my default", "/api/looks/default"):
            self.assertIn(ref, page)
        # Cuts: marked with C/V, removed with X, listed, skipped while playing, sent with Render.
        for ref in ('id="cuts"', "<kbd>C</kbd>", "<kbd>V</kbd>", "<kbd>X</kbd>", "skipCuts", "tidyCuts",
                    "in: inT, out: outT, cuts", "S.edit.cuts", 'id="cut-t"'):
            self.assertIn(ref, page)
        # A short that overlaps a cut is outside the edit.
        self.assertIn("!cuts.some(", page)
        # No blocking dialogs: they stop browser automation.
        self.assertNotIn("confirm(", page)


if __name__ == "__main__":
    unittest.main()
