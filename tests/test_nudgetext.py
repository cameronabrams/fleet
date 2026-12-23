"""The ceiling on a nudge line, named once.

`fleetmail` kept its own copy of `fleetnudge`'s limit -- `NUDGE_MAX = 190`, with
a comment saying the real one was 200. Two derivations of one fact, and this
pair had the property that moving the ceiling would not move the copy: the
composer would go on cutting to a number its own comment had stopped describing.

The second rule here is about WHICH END gets cut. A nudge is one line: a
headline plus a pointer to where the whole result is. Cutting from the end takes
the pointer and leaves a line that reads complete and leads nowhere.
"""
import os
import unittest

from fleet import nudgetext
from tests.support import BASE_TOML, FakeConfig, load_tool

BIN = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin")


class TheCeilingIsNamedOnce(unittest.TestCase):
    def test_fleetnudge_enforces_the_shared_number(self):
        """Loaded against a THROWAWAY configuration. The first version of this
        test called `load_tool` bare, which made `fleetnudge` read the real
        `~/.config/fleet` at import -- green on this workstation and an error
        anywhere else, which is the rule in CLAUDE.md and the shape of the bug
        that put v0.18.0 on a tag with red CI. `load_tool` refuses that now
        (`tests/support.py`); this stays because the fixture is still needed."""
        cfg = FakeConfig(toml=BASE_TOML, briefs=())
        self.addCleanup(cfg.close)
        self.assertEqual(load_tool("fleetnudge").MAX_TEXT, nudgetext.MAX_TEXT)

    def test_no_tool_writes_the_ceiling_down_itself(self):
        """A literal here is how the copy got in last time, and a comment naming
        the number is how it stayed wrong without looking wrong.

        The forbidden strings are built from `MAX_TEXT` rather than typed. They
        used to be literals -- `"= 200"`, `"limit is 200"` -- which guarded the
        number they were written beside and nothing else: the day the ceiling
        moved to 240, this test would have gone on passing while permitting a
        fresh copy of 240 in either tool. A guard pinned to a value the code no
        longer uses is the quietest of the checks that reassure, because it
        keeps passing for the whole time it is useless.
        """
        n = str(nudgetext.MAX_TEXT)
        for name in ("fleetnudge", "fleetmail"):
            with open(os.path.join(BIN, name)) as f:
                src = f.read()
            for bad in ("NUDGE_MAX", "= " + n, "limit is " + n, "most " + n):
                self.assertNotIn(bad, src,
                                 f"bin/{name} writes the nudge ceiling down itself ({bad!r}); "
                                 f"import it from fleet.nudgetext")


class TheTailIsWhatSurvives(unittest.TestCase):
    def test_the_news_is_shortened_and_the_pointer_is_kept_whole(self):
        tail = "; read drops/mail-20260918T1200-south-coord-hits.md"
        line = nudgetext.fit("N" * 500, tail)
        self.assertTrue(line.endswith(tail), "the pointer was cut")
        self.assertLessEqual(len(line), nudgetext.MAX_TEXT)

    def test_a_line_that_already_fits_is_untouched(self):
        self.assertEqual(nudgetext.fit("short news", "; read drops/x.md"),
                         "short news; read drops/x.md")

    def test_the_result_is_always_acceptable_to_fleetnudge(self):
        for news in ("", "x", "N" * 1000):
            for tail in ("", "; read drops/x.md", "; read drops/" + "y" * 80 + ".md"):
                self.assertLessEqual(len(nudgetext.fit(news, tail)), nudgetext.MAX_TEXT,
                                     (len(news), len(tail)))

    def test_a_tail_over_the_ceiling_is_returned_whole_not_cut(self):
        """A pointer with characters missing is not a shorter pointer, it is a
        wrong one. A refusal the caller can see beats a line that leads nowhere."""
        tail = "; read drops/" + "z" * 300 + ".md"
        line = nudgetext.fit("the news", tail)
        self.assertEqual(line, tail)
        self.assertGreater(len(line), nudgetext.MAX_TEXT)

    def test_the_margin_leaves_room_under_the_ceiling(self):
        self.assertLess(nudgetext.SAFE, nudgetext.MAX_TEXT)
        self.assertEqual(nudgetext.SAFE, nudgetext.MAX_TEXT - nudgetext.MARGIN)
