"""The test harness itself, where a mistake is invisible by construction.

A tool reads `fleet.toml` AT IMPORT TIME. So a test that forgets its
`FakeConfig` does not fail -- it imports the tool against the developer's own
`~/.config/fleet`, reads a real fleet's sessions, clusters and colors, and
passes. Nothing in the output says which configuration answered. Three slips of
that shape landed in one day (2026-12-14), and what found them was the suite
being run a second way hours later, reporting somewhere else entirely.

`load_tool` refuses now. These are the tests of the refusal, and they are worth
more than they look: the guard fires on nothing in the current suite, which is
exactly the position a check is in when it has quietly stopped working.
"""
import os, tempfile, unittest
from unittest import mock

from tests import support
from tests.support import BASE_TOML, FakeConfig, load_tool


class TheHarnessRefusesTheRealFleet(unittest.TestCase):

    def setUp(self):
        self.env = mock.patch.dict(os.environ)
        self.env.start()
        self.addCleanup(self.env.stop)

    def config_dir(self, toml):
        """A config directory holding exactly the given fleet.toml, or none."""
        d = tempfile.TemporaryDirectory(prefix="fleet-harness-test-")
        self.addCleanup(d.cleanup)
        if toml is not None:
            with open(os.path.join(d.name, "fleet.toml"), "w") as f:
                f.write(toml)
        os.environ["FLEET_CONFIG"] = d.name
        return d.name

    def refusal(self, phrase):
        """The REASON, asserted on its own, plus the raise it causes.

        Not `assertIn(phrase, str(exception))`. The exception ends with a fixed
        two-line tail quoting CLAUDE.md -- "...the real configuration or the
        real state directory" -- and a scan over the whole message is satisfied
        by that tail whatever the reason says. Written that way first, and the
        breakroom proved it: deleting the real-directory check outright left
        this file green, because the words were still in the boilerplate.
        """
        why = support.why_this_is_not_a_fixture()
        self.assertIsNotNone(why, "nothing was refused")
        self.assertIn(phrase, why)
        with self.assertRaises(RuntimeError) as e:
            load_tool("fleetboard")
        self.assertIn("fleetboard", str(e.exception), "say which import it was")
        return why

    def test_an_unset_fleet_config_is_refused(self):
        """The commonest spelling of the mistake, and the one that reads as no
        mistake at all in the source: a setUp with no FakeConfig in it."""
        os.environ.pop("FLEET_CONFIG", None)
        self.refusal("FLEET_CONFIG is not set")

    def test_pointing_it_at_the_real_directory_is_refused_too(self):
        """Unset and 'set to the real one' are the same mistake with different
        spellings. Checking only that the variable has a value would pass the
        more deliberate of the two."""
        os.environ["FLEET_CONFIG"] = "~/.config/fleet"
        self.refusal("points at the real configuration")

    def test_a_fixture_that_leaves_the_state_directory_real_is_refused(self):
        """Half a fixture is the version that looks right while writing real
        files. `paths.state` defaults to ~/.local/state/fleet, so a fleet.toml
        without it gives a throwaway config directory and a live state one --
        where the registrations, the nudge log and the pending results are."""
        self.config_dir("[fleet]\nname = \"testfleet\"\n")
        self.refusal("sets no paths.state")

    def test_naming_the_real_state_directory_outright_is_refused(self):
        self.config_dir('[paths]\nstate = "~/.local/state/fleet"\n')
        self.refusal("points paths.state at the real state directory")

    def test_each_refusal_says_something_different(self):
        """Four reasons, four remedies. A guard that gave one message for all of
        them would send the reader to the wrong line."""
        seen = set()
        os.environ.pop("FLEET_CONFIG", None)
        seen.add(support.why_this_is_not_a_fixture())
        os.environ["FLEET_CONFIG"] = "~/.config/fleet"
        seen.add(support.why_this_is_not_a_fixture())
        self.config_dir("[fleet]\nname = \"testfleet\"\n")
        seen.add(support.why_this_is_not_a_fixture())
        self.config_dir('[paths]\nstate = "~/.local/state/fleet"\n')
        seen.add(support.why_this_is_not_a_fixture())
        self.assertEqual(len(seen), 4, seen)

    def test_a_missing_fleet_toml_is_still_a_fixture(self):
        """A directory with no configuration in it is what the tests of "no
        configuration" need. Refusing it would make the harness refuse the one
        case it exists to let through."""
        self.config_dir(None)
        self.assertIsNone(support.why_this_is_not_a_fixture())

    def test_an_unreadable_fleet_toml_is_still_a_fixture(self):
        """A fixture deliberately malformed is the TOOL's error to report. The
        config directory is already proven throwaway by this point, so there is
        nothing left here to protect."""
        self.config_dir("[paths\nthis is not toml")
        self.assertIsNone(support.why_this_is_not_a_fixture())

    def test_a_real_fixture_passes(self):
        """Without this, every test above is satisfied by a guard that refuses
        everything -- and the suite would be red rather than reassuring, but
        these tests would still be green."""
        cfg = FakeConfig(toml=BASE_TOML, briefs=())
        self.addCleanup(cfg.close)
        self.assertIsNone(support.why_this_is_not_a_fixture())
        self.assertTrue(hasattr(load_tool("fleetboard"), "draw"))

    def test_the_two_real_paths_are_the_ones_the_tools_would_use(self):
        """These are compared against, so they have to be derived the way
        `fleet.config` derives them rather than typed out a second time."""
        from fleet import config as fc
        with mock.patch.dict(os.environ):
            os.environ.pop("FLEET_CONFIG", None)
            self.assertEqual(support.REAL_CONFIG, os.path.realpath(fc.config_dir()))
            self.assertEqual(support.REAL_STATE,
                             os.path.realpath(fc.state_dir({})))


if __name__ == "__main__":
    unittest.main()
