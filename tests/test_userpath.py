import os
import unittest
from unittest import mock

from fleet import userpath
from tests.support import BASE_TOML, FakeConfig, load_tool

MINE = os.path.expanduser("~/.local/bin")
# What a systemd user unit actually gets, read off this machine 2026-12-23.
UNIT_PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin"


class TheUserBinComesBack(unittest.TestCase):
    def test_a_unit_path_gains_it_in_front(self):
        env = {"PATH": UNIT_PATH}
        userpath.ensure(env)
        self.assertEqual(env["PATH"].split(os.pathsep)[0], MINE)
        self.assertIn("/usr/bin", env["PATH"])

    def test_the_rest_of_the_path_is_kept_in_order(self):
        """Prepending, not replacing: everything a unit does have still works."""
        env = {"PATH": UNIT_PATH}
        userpath.ensure(env)
        self.assertEqual(env["PATH"].split(os.pathsep)[1:], UNIT_PATH.split(os.pathsep))

    def test_calling_it_twice_does_not_grow_the_path(self):
        env = {"PATH": UNIT_PATH}
        once = userpath.ensure(env)
        self.assertEqual(userpath.ensure(env), once)

    def test_an_entry_further_down_is_moved_up_not_duplicated(self):
        env = {"PATH": os.pathsep.join(["/usr/bin", MINE, "/bin"])}
        userpath.ensure(env)
        self.assertEqual(env["PATH"].split(os.pathsep).count(MINE), 1)
        self.assertEqual(env["PATH"].split(os.pathsep)[0], MINE)

    def test_an_absent_path_does_not_crash_or_wipe(self):
        env = {}
        userpath.ensure(env)
        self.assertEqual(env["PATH"].split(os.pathsep)[0], MINE)
        self.assertIn("/usr/bin", env["PATH"])

    def test_it_edits_the_process_environment_by_default(self):
        with mock.patch.dict(os.environ, {"PATH": UNIT_PATH}):
            userpath.ensure()
            self.assertEqual(os.environ["PATH"].split(os.pathsep)[0], MINE)


class BothToolsUseIt(unittest.TestCase):
    """`claude` is resolved from PATH; the sibling tools never are.

    One of these was a line inside `bin/fleetnudge` from 2026-09-16 until the
    same failure reached `fleetboard` on 2026-12-23 and the fix had to exist in
    two places or in neither.
    """

    def tools(self):
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        return {n: os.path.join(here, "bin", n) for n in ("fleetboard", "fleetnudge")}

    def test_importing_each_tool_fixes_the_path(self):
        """Behavior, not a substring.

        This was `assertIn("userpath.ensure()", src)` for about an hour, and a
        breakroom run commenting the call out -- `pass  # userpath.ensure()` --
        left the guard green: the text it looked for was still in the file, on a
        line that no longer did anything. Loading the tool with a unit's PATH
        and looking at the result cannot be fooled that way.
        """
        for name in self.tools():
            with self.subTest(tool=name):
                cfg = FakeConfig(toml=BASE_TOML, briefs=())
                self.addCleanup(cfg.close)
                with mock.patch.dict(os.environ, {"PATH": UNIT_PATH}):
                    load_tool(name)
                    self.assertEqual(os.environ["PATH"].split(os.pathsep)[0], MINE)

    def test_neither_keeps_its_own_copy_of_the_prepend(self):
        for name, path in self.tools().items():
            with self.subTest(tool=name):
                with open(path, encoding="utf-8") as f:
                    src = f.read()
                self.assertNotIn('os.environ["PATH"] = ', src)

    def test_the_files_being_scanned_are_really_there(self):
        """A scan over a missing file passes. Family A of
        docs/checks-that-reassure.md."""
        for name, path in self.tools().items():
            with self.subTest(tool=name):
                self.assertTrue(os.path.exists(path))
