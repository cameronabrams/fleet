import html as _html
import os
import re
import unittest

from fleet import ansihtml
from fleet.panes import strip_escapes

CLEAR = "\033[2J\033[H"


def text_of(fragment):
    """The characters a browser would show, with the markup taken back off."""
    return _html.unescape(re.sub(r"<[^>]+>", "", fragment))


class TheCharactersSurvive(unittest.TestCase):
    """The page must show what the pane shows. Markup may be added around the
    text; nothing may be added to, dropped from or reordered within it."""

    SAMPLES = (
        "",
        "plain text",
        "\033[1mtestfleet\033[0m  2026-12-23 10:15 EST",
        "\033[31mupdates: 2 updates\033[0m\033[2m - checked 3h ago\033[0m",
        CLEAR + "\033[2mcluster + context as of 8m ago\033[0m\n",
        "ampersand & less < greater > quote \" apostrophe '",
        "\033[2m?\033[0m  a source that could not answer",
        "\033[1;36mbold cyan by one code\033[0m",
        "\033[999mcode this tool never emits\033[0m",
    )

    def test_the_text_matches_fleetboard_s_own_stripper(self):
        """Checked against `fleet.panes.strip_escapes`, which is what the fleet
        already uses to answer "what does this line actually say". Two renderers
        of one fact is the thing this module exists to avoid, so the one here is
        pinned to the one that was already right."""
        for s in self.SAMPLES:
            with self.subTest(s=s):
                self.assertEqual(text_of(ansihtml.to_html(s)), strip_escapes(s))

    def test_html_metacharacters_are_escaped(self):
        out = ansihtml.to_html("a < b & c > d")
        self.assertIn("&lt;", out)
        self.assertIn("&amp;", out)
        self.assertNotIn("<b", out)

    def test_every_span_is_closed(self):
        for s in self.SAMPLES:
            with self.subTest(s=s):
                out = ansihtml.to_html(s)
                self.assertEqual(out.count("<span"), out.count("</span>"))


class ColorBecomesAClass(unittest.TestCase):
    def test_the_codes_fleetboard_emits(self):
        for code, cls in ansihtml.SGR.items():
            with self.subTest(code=code):
                out = ansihtml.to_html(f"\033[{code}mx\033[0m")
                self.assertIn(f'class="{cls}"', out)

    def test_weight_and_color_combine(self):
        self.assertIn('class="b cyn"', ansihtml.to_html("\033[1m\033[36mx\033[0m"))

    def test_a_code_it_does_not_know_is_ignored_not_guessed(self):
        """A wrong color is a wrong claim about who must act; no color is
        visibly plain."""
        self.assertEqual(ansihtml.to_html("\033[95mx\033[0m"), "x")

    def test_reset_ends_the_run(self):
        self.assertEqual(ansihtml.to_html("\033[31ma\033[0mb"),
                         '<span class="red">a</span>b')

    def test_the_page_classes_are_published(self):
        """`fleetserve`'s stylesheet has to define exactly these."""
        self.assertEqual(set(ansihtml.CLASSES), set(ansihtml.SGR.values()))


class ScreenControlIsDroppedNotPrinted(unittest.TestCase):
    def test_the_frame_boundary_leaves_no_trace(self):
        """`fleetboard --watch` opens each frame with this. Printed instead of
        dropped it lands on the page as a literal `[2J` -- the renderer looking
        like it works while the screen is quietly wrong."""
        self.assertEqual(ansihtml.to_html(CLEAR + "hello"), "hello")

    def test_cursor_moves_are_dropped(self):
        self.assertEqual(ansihtml.to_html("a\033[5Cb\033[Kc"), "abc")

    def test_an_operating_system_command_is_dropped_whole(self):
        self.assertEqual(ansihtml.to_html("a\033]0;a title\007b"), "ab")

    def test_a_lone_escape_at_the_end_does_not_stall(self):
        """It matches no sequence, so the loop has to step past it by hand.

        **The one input where this module and `strip_escapes` disagree**, and
        the disagreement is deliberate rather than a drift between two copies:
        a truncated sequence is still a sequence to a terminal, which will eat
        whatever arrives next, but on a page it is one invisible byte with
        nothing to join. Kept out of the equality samples above so that the
        agreement they assert stays exact instead of approximate.
        """
        self.assertEqual(ansihtml.to_html("done\033"), "done")
        self.assertEqual(strip_escapes("done\033"), "done\033")
