"""The version, and the release notes built from it.

A version bumped in one place and not the other is the failure that looks like
nothing at all: everything imports, every test passes, and the docs and the tag
quietly disagree about what you are running. So the two are tied together here.
"""
import os, re, subprocess, sys, unittest

import fleet
from tests.support import APP

CHANGELOG = os.path.join(APP, "CHANGELOG.md")
sys.path.insert(0, os.path.join(APP, "scripts"))
from changelog_notes import notes


def released_versions():
    """Every `## [x.y.z] - date` heading, newest first, as written."""
    with open(CHANGELOG) as f:
        return re.findall(r"^## \[(\d+\.\d+\.\d+[^\]]*)\] - (\d{4}-\d{2}-\d{2})\s*$",
                          f.read(), re.M)


class Version(unittest.TestCase):
    def test_version_is_a_semantic_version(self):
        self.assertRegex(fleet.__version__, r"^\d+\.\d+\.\d+([-.][0-9A-Za-z.]+)?$")

    def test_it_matches_the_newest_released_entry(self):
        """Before the first release there is no entry to match, and __version__
        must say so rather than naming a version nobody can check out."""
        rel = released_versions()
        if not rel:
            self.assertEqual(fleet.__version__, "0.0.0",
                             "no released entry in CHANGELOG.md, so __version__ "
                             "must still be the unreleased 0.0.0")
            return
        self.assertEqual(fleet.__version__, rel[0][0],
                         "fleet.__version__ and the newest CHANGELOG entry disagree; "
                         "scripts/release.sh writes both, so one was edited by hand")

    def test_the_changelog_still_has_an_unreleased_section(self):
        with open(CHANGELOG) as f:
            self.assertIn("## [Unreleased]", f.read(),
                          "release.sh needs it, and without it the next release "
                          "has nowhere to put its notes")

    def test_docs_take_the_version_from_the_one_place_it_is_written(self):
        conf = os.path.join(APP, "docs", "source", "conf.py")
        with open(conf) as f:
            text = f.read()
        self.assertIn("fleet.__version__", text)
        self.assertNotRegex(text, r"^release\s*=\s*['\"]\d",
                            "a literal version in conf.py is a second copy that rots")


class ChangelogNotes(unittest.TestCase):
    SAMPLE = (
        "# Changelog\n\npreamble\n\n"
        "## [Unreleased]\n\n"
        "## [0.2.0] - 2026-10-01\n\n### Added\n- a thing\n\n"
        "## [0.1.0] - 2026-09-23\n\n### Fixed\n- an older thing\n\n"
        "[0.2.0]: https://example.invalid/v0.2.0\n"
        "[0.1.0]: https://example.invalid/v0.1.0\n")

    def test_extracts_one_section_and_stops_at_the_next(self):
        self.assertEqual(notes(self.SAMPLE, "0.2.0"), "### Added\n- a thing")

    def test_the_last_section_does_not_swallow_the_link_footer(self):
        # Link references are not headings, so a naive "read to the next ## or EOF"
        # appends them to the oldest release's notes.
        self.assertEqual(notes(self.SAMPLE, "0.1.0"), "### Fixed\n- an older thing")

    def test_an_empty_section_is_empty_not_missing(self):
        self.assertEqual(notes(self.SAMPLE, "Unreleased"), "")

    def test_an_unknown_version_is_none(self):
        self.assertIsNone(notes(self.SAMPLE, "9.9.9"))

    def test_the_script_refuses_rather_than_printing_nothing(self):
        """An empty extraction would become a release body with no notes, which
        reads as a release that changed nothing rather than a broken script."""
        script = os.path.join(APP, "scripts", "changelog_notes.py")
        r = subprocess.run([sys.executable, script, "9.9.9", CHANGELOG],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)
        self.assertIn("no section", r.stderr)

    def test_the_real_changelog_has_notes_for_whatever_comes_next(self):
        """Whichever section the next release will publish must be non-empty --
        the released one if there is one, otherwise [Unreleased]."""
        rel = released_versions()
        which = rel[0][0] if rel else "Unreleased"
        r = subprocess.run([sys.executable,
                            os.path.join(APP, "scripts", "changelog_notes.py"),
                            which, CHANGELOG], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(r.stdout.strip())


class BumpKind(unittest.TestCase):
    """`release.sh` names the bump beside the pending entries before asking you to
    confirm it. v0.1.1 was chosen by arguing "it is 0.x, so anything may move",
    which is a reason to ignore the rule rather than an application of it."""

    def setUp(self):
        sys.path.insert(0, os.path.join(APP, "scripts"))
        from bump_kind import kind
        self.kind = kind

    def test_each_component(self):
        self.assertEqual(self.kind("0.1.1", "1.0.0"), "MAJOR")
        self.assertEqual(self.kind("0.1.1", "0.2.0"), "MINOR")
        self.assertEqual(self.kind("0.1.1", "0.1.2"), "PATCH")
        self.assertEqual(self.kind("0.1.1", "0.1.1"), "SAME")

    def test_the_first_release_from_nothing_is_a_minor(self):
        self.assertEqual(self.kind("0.0.0", "0.1.0"), "MINOR")

    def test_a_prerelease_suffix_does_not_confuse_it(self):
        self.assertEqual(self.kind("0.1.1", "0.2.0-rc1"), "MINOR")

    def test_a_short_version_is_padded_not_rejected(self):
        self.assertEqual(self.kind("0.1", "0.2"), "MINOR")


class ReleaseRules(unittest.TestCase):
    def test_the_changelog_states_how_to_choose(self):
        """The rule has to live where the entries are, or it is re-derived every
        time -- which is how it was decided for the first two releases."""
        with open(CHANGELOG) as f:
            text = f.read()
        self.assertIn("Which number to bump", text)
        for word in ("arguments", "exit codes", "--json", "where it writes"):
            self.assertIn(word, text)

    def test_the_script_refuses_to_confirm_without_a_terminal(self):
        """A confirmation that defaults to yes when nothing can answer is
        decorative. --yes is the deliberate way past it."""
        with open(os.path.join(APP, "scripts", "release.sh")) as f:
            src = f.read()
        self.assertIn("! -t 0", src)
        self.assertIn("ASSUME_YES", src)
        i, j = src.index("Pending entries"), src.index("Running the test suite")
        self.assertLess(i, j, "the entries must be shown BEFORE the tests run, "
                              "so a stop costs nothing")


class EveryNetworkCallIsBounded(unittest.TestCase):
    """`set -e` does not catch a hang: a hang is not a nonzero exit, it is a
    script that never returns. The push at the end of `release.sh` did exactly
    that during the release that shipped the same fix for `fleetmail`
    (2026-12-23), and `fleetmail`'s own hang before that sat 78 minutes having
    printed nothing.

    The bounds themselves are tested in `tests/test_sshkeep.py`. What is tested
    here is that this script USES them -- for every call, including one added
    later by somebody who did not read this file.
    """

    def src(self):
        with open(os.path.join(APP, "scripts", "release.sh")) as f:
            return f.read()

    def commands(self):
        """The lines that RUN something.

        Comments are dropped, and so is anything starting `echo`: the failure
        paths deliberately print `git push origin main` as the command a human
        should re-run, and a scan that could not tell a printed command from an
        executed one would have to choose between flagging the help text and
        missing the real thing.
        """
        out = []
        for line in self.src().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and not line.startswith("echo "):
                out.append(line)
        return out

    NETWORK = ("fetch", "push", "pull", "clone", "ls-remote")

    def test_no_call_to_origin_bypasses_the_wrapper(self):
        bare = [l for l in self.commands()
                if re.search(r"\bgit\s+(%s)\b" % "|".join(self.NETWORK), l)]
        self.assertEqual(bare, [], "these reach the network as a bare git call; "
                                   "route them through net() so they are bounded")

    def test_the_scan_is_looking_at_a_real_script(self):
        """A scan over an empty list passes. This one has to find the local
        calls it is NOT complaining about, and the wrapped ones it wants."""
        cmds = self.commands()
        self.assertTrue(any(l.startswith("git commit") for l in cmds), cmds[:5])
        for verb in ("fetch --quiet origin main", "push origin main",
                     'push origin "v$VERSION"', 'ls-remote --tags origin'):
            self.assertTrue(any(l.startswith("net " + verb) or
                                ("net " + verb) in l for l in cmds),
                            f"no wrapped `net {verb}` in the script")

    def test_the_wrapper_bounds_the_wall_clock_too(self):
        """Keepalives cannot see a peer that answers but never finishes."""
        src = self.src()
        i = src.index("net() {")
        body = src[i:src.index("\n}", i)]
        self.assertIn("timeout", body)
        self.assertIn("-k", body, "something that ignores TERM must still die")
        self.assertIn("$NET_TIMEOUT", body, "the bound comes from fleet.sshkeep")
        self.assertNotIn("--foreground", body,
                         "--foreground stops timeout signalling the process "
                         "GROUP, which is what kills the ssh git spawned")

    def test_an_empty_answer_from_the_module_sets_nothing(self):
        """An empty `GIT_SSH_COMMAND` is not 'unset' to git, so exporting what
        the module printed would override the wrapper it meant to defer to."""
        self.assertIn('[ -n "$KEEP" ]', self.src())

    def test_the_remote_tag_check_cannot_read_silence_as_absence(self):
        """It was `ls-remote | grep -q .`, which could not tell "origin says
        there is no such tag" from "origin did not answer" -- and inside an `if`
        condition `set -e` is off, so a failed call read as permission to
        release over a tag that already existed."""
        for line in self.commands():
            if "ls-remote" in line:
                self.assertNotIn("grep", line, line)
        self.assertIn('REMOTE_TAG', self.src())

    def test_a_push_that_does_not_land_says_how_to_finish(self):
        """Everything before the push is local and undoable. After it the commit
        and the tag exist here whatever happened on origin, so the failure has
        to leave behind the command that finishes the job."""
        src = self.src()
        self.assertIn("git push origin v$VERSION", src)
        self.assertIn("has NOT published", src)
        i, j = src.index("net push origin main"), src.index("Done. release.yaml")
        self.assertIn("git ls-remote origin main", src[i:j],
                      "a killed push may or may not have landed; say how to look")


if __name__ == "__main__":
    unittest.main()
