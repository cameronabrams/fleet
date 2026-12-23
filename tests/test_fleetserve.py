import json
import os
import subprocess
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from unittest import mock

from tests.support import APP, BASE_TOML, FakeConfig, load_tool

TOOL = os.path.join(APP, "bin", "fleetserve")


class Base(unittest.TestCase):
    def setUp(self):
        self.cfg = FakeConfig(toml=BASE_TOML, briefs=())
        self.s = load_tool("fleetserve")

    def tearDown(self):
        self.cfg.close()


class ADrawIsAWholeProcess(Base):
    """A frame may be stale. It may never be partial.

    The first version of this tool read `fleetboard --watch` through a pipe and
    called a frame finished when the output had been quiet for 0.4s. Measured on
    2026-12-23 before any of it shipped: the gaps WITHIN one draw reach 0.33s, so
    the settle window that makes the page appear promptly is inside the pause
    that makes it wrong -- and wrong exactly when the machine is busy, which is
    when somebody is looking. An exited process needs no such guess.
    """

    def board(self, **kw):
        return self.s.Board(every=kw.pop("every", 15), columns=kw.pop("columns", 120))

    def run_draw(self, returncode=0, stdout="a frame\n", raises=None):
        b = self.board()
        with mock.patch.object(self.s.subprocess, "run") as run:
            if raises:
                run.side_effect = raises
            else:
                run.return_value = mock.Mock(returncode=returncode, stdout=stdout)
            b._draw(1000.0)
        return b

    def test_a_clean_draw_is_published_with_the_time_it_began(self):
        b = self.run_draw()
        frame, at, trouble = b.current()
        self.assertEqual((frame, at, trouble), ("a frame\n", 1000.0, None))

    def test_the_command_is_fleetboard_auto_and_nothing_else(self):
        """`--auto` is the refresh policy, and it belongs to the board. A tool
        that decided here when the cluster sources are too old would be a second
        copy of `REFRESH` and of the condition beside it."""
        b = self.board()
        with mock.patch.object(self.s.subprocess, "run") as run:
            run.return_value = mock.Mock(returncode=0, stdout="x")
            b._draw(1.0)
        cmd = run.call_args[0][0]
        self.assertEqual(os.path.basename(cmd[0]), "fleetboard")
        self.assertEqual(cmd[1:], ["--auto"])

    def test_a_failed_draw_is_recorded_and_the_good_frame_stays(self):
        """Still the best picture anyone has -- but the page has to say that a
        newer draw failed, or it is a stale board passing for a current one."""
        b = self.run_draw()
        with mock.patch.object(self.s.subprocess, "run") as run:
            run.return_value = mock.Mock(returncode=3, stdout="")
            b._draw(2000.0)
        frame, at, trouble = b.current()
        self.assertEqual((frame, at), ("a frame\n", 1000.0))
        self.assertIn("exited 3", trouble[1])

    def test_a_draw_that_hangs_is_bounded_and_reported(self):
        b = self.run_draw(raises=subprocess.TimeoutExpired("fleetboard", 180))
        self.assertIn("did not finish", b.current()[2][1])

    def test_a_board_that_cannot_be_run_at_all_is_reported(self):
        b = self.run_draw(raises=OSError("no such file"))
        self.assertIn("could not be run", b.current()[2][1])

    def test_empty_output_is_a_failure_not_a_blank_board(self):
        """A board that printed nothing is a board that did not run. Published
        as a frame it would be an empty screen reading as a quiet fleet."""
        b = self.run_draw(stdout="   \n")
        self.assertIsNone(b.current()[0])
        self.assertIn("printed nothing", b.current()[2][1])


class TheChildIsToldWhatItCannotSee(Base):
    def test_the_width_and_the_colors_are_set(self):
        """A pipe is not a terminal, so the board would take 80 columns from the
        fallback and drop color entirely -- and the color is which of red `!`,
        a session name and dim `?` a line is."""
        env = self.s.Board(every=15, columns=137).env()
        self.assertEqual(env["COLUMNS"], "137")
        self.assertEqual(env["FORCE_COLOR"], "1")
        self.assertTrue(int(env["LINES"]) > 24)

    def test_fleetboard_really_honors_them(self):
        """Pinned across the two files, because the board could stop reading
        either one and nothing here would notice."""
        with open(os.path.join(APP, "bin", "fleetboard"), encoding="utf-8") as f:
            src = f.read()
        self.assertIn("FORCE_COLOR", src)
        self.assertIn("get_terminal_size", src)


class WhatThePageSays(Base):
    def test_a_frame_is_shown_with_its_age(self):
        with mock.patch.object(self.s.time, "time", return_value=1000.0):
            line = self.s.age_line(993.0, None)
        self.assertIn("7s ago", line)

    def test_a_failed_draw_is_named_in_the_age_line(self):
        with mock.patch.object(self.s.time, "time", return_value=1000.0):
            line = self.s.age_line(900.0, (990.0, "fleetboard exited 3"))
        self.assertIn("FAILED", line)
        self.assertIn("exited 3", line)
        self.assertIn("older than it looks", line)

    def test_the_stylesheet_defines_every_class_the_converter_can_emit(self):
        """A class the page does not style is a color the reader does not see,
        and the board's colors are its argument about who must act."""
        from fleet import ansihtml
        for cls in ansihtml.CLASSES:
            with self.subTest(cls=cls):
                self.assertIn("." + cls + " ", self.s.PAGE)

    def test_the_page_says_so_when_it_cannot_reach_the_server(self):
        self.assertIn("NOT REACHABLE", self.s.PAGE)


class ItServesOnLoopbackOnly(Base):
    def test_the_bind_address_is_loopback(self):
        self.assertEqual(self.s.HOST, "127.0.0.1")

    def test_there_is_no_flag_to_change_it(self):
        """The board carries session names, working directories and job ids. An
        option is correct until the day somebody is in a hurry; an ssh tunnel is
        one flag on a command that is already being typed."""
        with open(TOOL, encoding="utf-8") as f:
            src = f.read()
        self.assertNotIn('"--host"', src)
        self.assertNotIn('"--bind"', src)
        self.assertNotIn("0.0.0.0", src)

    def test_the_file_being_scanned_is_really_the_tool(self):
        """A scan over a file that is not there passes. Family A of
        docs/checks-that-reassure.md."""
        with open(TOOL, encoding="utf-8") as f:
            src = f.read()
        self.assertIn("ThreadingHTTPServer", src)
        self.assertIn("--port", src)


class OverHttp(Base):
    """One real request each, against a real socket on an ephemeral port."""

    class FakeBoard:
        def __init__(self, frame, at, trouble=None):
            self._v = (frame, at, trouble)

        def current(self):
            return self._v

    def serve(self, board):
        self.s.Handler.board = board
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), self.s.Handler)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.shutdown)
        self.addCleanup(httpd.server_close)
        return "http://127.0.0.1:%d" % httpd.server_address[1]

    def get(self, url):
        with urllib.request.urlopen(url, timeout=10) as r:
            return r.status, r.read().decode()

    def test_the_page_is_served(self):
        url = self.serve(self.FakeBoard("x", 1.0))
        code, body = self.get(url + "/")
        self.assertEqual(code, 200)
        self.assertIn("<pre id=\"board\">", body)

    def test_the_frame_is_served_as_markup(self):
        url = self.serve(self.FakeBoard("\033[31mred\033[0m plain", 1.0))
        _code, body = self.get(url + "/frame")
        d = json.loads(body)
        self.assertIn('<span class="red">red</span>', d["html"])
        self.assertFalse(d["trouble"])

    def test_before_the_first_draw_it_says_so_rather_than_serving_blank(self):
        url = self.serve(self.FakeBoard(None, None))
        d = json.loads(self.get(url + "/frame")[1])
        self.assertEqual(d["html"], "")
        self.assertIn("waiting", d["age"])

    def test_a_first_draw_that_failed_says_why(self):
        url = self.serve(self.FakeBoard(None, None, (1.0, "fleetboard exited 3")))
        d = json.loads(self.get(url + "/frame")[1])
        self.assertIn("exited 3", d["age"])
        self.assertTrue(d["trouble"])

    def test_anything_else_is_404(self):
        url = self.serve(self.FakeBoard("x", 1.0))
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.get(url + "/etc/passwd")
        self.assertEqual(e.exception.code, 404)
