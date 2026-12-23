"""Reconciling tags against GitHub Releases.

The question "`v0.5.0` and `v0.18.0` are tags with no Release object" sat open
for six weeks because answering it took thirty-odd API calls by hand. Both had
failed their tests; the gate had done its job and the tags are the record of
that. The same reading turned up a third tag nobody had asked about -- v0.18.1,
red run, real release, because GitHub returned HTTP 500 one second after
creating it.

The joining is pure, so it is tested here with no network at all. What `gh`
answered is the argument.
"""
import os, subprocess, sys, unittest

from tests.support import APP

sys.path.insert(0, os.path.join(APP, "scripts"))
from release_status import DESPITE, LOST, REFUSED, RELEASED, reconcile, report, verdict


class WhatAPairMeans(unittest.TestCase):
    """Four combinations, four different things to do about them. A check that
    reported "missing release" for all of them would send a reader to look at
    the gate every time the gate had already answered."""

    def test_a_release_and_a_green_run_is_just_released(self):
        self.assertEqual(verdict(True, "success"), RELEASED)

    def test_no_release_and_a_red_run_is_the_gate_working(self):
        """v0.5.0 and v0.18.0. The tag is pushed BEFORE the tests run -- pushing
        it is what starts them -- so a refused version always leaves one."""
        self.assertEqual(verdict(False, "failure"), REFUSED)

    def test_no_release_and_a_green_run_is_a_lost_release(self):
        """The only pair that needs anybody. Indistinguishable from the one
        above by looking at the tag list, which is the whole problem."""
        self.assertEqual(verdict(False, "success"), LOST)

    def test_a_release_with_a_red_run_is_reported_rather_than_ignored(self):
        """v0.18.1: HTTP 500 at 17:08:19, release published 17:08:18. Nothing
        is broken and nothing needs doing, but a reader who sees the red run
        and no explanation goes looking for a missing release that is there."""
        self.assertEqual(verdict(True, "failure"), DESPITE)

    def test_the_four_verdicts_are_four_different_strings(self):
        """Without this, a typo that gave two pairs the same text would leave
        every test above passing and the report unable to tell them apart."""
        seen = {verdict(True, "success"), verdict(True, "failure"),
                verdict(False, "success"), verdict(False, "failure")}
        self.assertEqual(len(seen), 4, seen)


class AnAbsentRunIsUnknown(unittest.TestCase):
    """Runs age out of retention. `None` is not `"failure"`, and rendering it as
    one would turn "this repository cannot tell you" into "the gate refused
    it" -- a confident answer built out of nothing."""

    def test_no_run_is_not_read_as_a_failure(self):
        self.assertNotIn(verdict(False, None), (REFUSED, LOST))
        self.assertIn("no run on record", verdict(False, None))

    def test_no_run_is_not_read_as_a_pass_either(self):
        self.assertNotEqual(verdict(True, None), RELEASED)
        self.assertIn("no run on record", verdict(True, None))

    def test_an_unknown_run_does_not_make_the_command_fail(self):
        """It would fail forever on tags old enough to have aged out, and a
        check that is always red is a check somebody turns off."""
        rows = reconcile(["v1.0.0"], set(), {})
        _, needs = report(rows)
        self.assertFalse(needs)


class TheReport(unittest.TestCase):

    def rows(self, **tags):
        """`tags` as name -> (has_release, conclusion), underscores for dots."""
        names = [t.replace("_", ".") for t in tags]
        releases = {t.replace("_", ".") for t, (r, _) in tags.items() if r}
        runs = {t.replace("_", "."): c for t, (_, c) in tags.items()}
        return reconcile(names, releases, runs)

    def test_a_healthy_repository_says_so_in_one_line(self):
        lines, needs = self.report(self.rows(v1_0_0=(True, "success"),
                                             v1_0_1=(True, "success")))
        self.assertFalse(needs)
        self.assertIn("2 tags, 2 released.", lines[0])
        self.assertTrue(any("every tag has a release" in l for l in lines))

    def test_an_ordinary_release_is_not_listed(self):
        """Thirty-nine healthy rows would bury the three that say anything."""
        lines, _ = self.report(self.rows(v1_0_0=(True, "success"),
                                         v1_0_1=(False, "failure")))
        self.assertFalse(any("v1.0.0" in l for l in lines), lines)
        self.assertTrue(any("v1.0.1" in l for l in lines), lines)

    def test_a_lost_release_is_marked_and_fails_the_command(self):
        lines, needs = self.report(self.rows(v1_0_0=(False, "success")))
        self.assertTrue(needs)
        self.assertTrue(any(l.strip().startswith("!!") for l in lines), lines)
        self.assertTrue(any("A release was lost" in l for l in lines), lines)

    def test_a_refused_tag_is_listed_but_needs_nobody(self):
        lines, needs = self.report(self.rows(v1_0_0=(False, "failure")))
        self.assertFalse(needs)
        self.assertTrue(any("v1.0.0" in l for l in lines), lines)
        self.assertTrue(any("Nothing needs you" in l for l in lines), lines)

    def test_the_lost_one_is_marked_and_the_refused_one_is_not(self):
        """Both are "a tag with no release". The mark is the only thing that
        separates the one to act on from the one to leave alone."""
        lines, _ = self.report(self.rows(v1_0_0=(False, "failure"),
                                         v1_0_1=(False, "success")))
        marked = [l for l in lines if l.strip().startswith("!!")]
        self.assertEqual(len(marked), 1, lines)
        self.assertIn("v1.0.1", marked[0])

    def report(self, rows):
        return report(rows)


class ItRunsAgainstThisRepository(unittest.TestCase):
    """Imports and argument handling, without asking GitHub anything."""

    def test_it_refuses_outside_a_repository_rather_than_reporting_nothing(self):
        """`git tag` in a directory with no tags prints nothing and exits 0, so
        a version of this that trusted it would report "0 tags, 0 released" and
        a clean bill of health for a repository it never read."""
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            r = subprocess.run([sys.executable,
                                os.path.join(APP, "scripts", "release_status.py")],
                               cwd=d, capture_output=True, text=True, timeout=120)
            self.assertEqual(r.returncode, 1)
            self.assertIn("no tags here", r.stderr)


if __name__ == "__main__":
    unittest.main()
