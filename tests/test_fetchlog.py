"""The failure history `fleetmail` keeps for itself.

systemd keeps no consecutive-failure count for a timer-driven oneshot, so one
failed fetch and a hundred in a row read identically off the unit. These tests
pin the two distinctions that make the count worth having, and both of them are
about a number that must NOT be produced: a streak cleared by the wrong kind of
run, and a zero invented out of an absent file.
"""
import json, os, tempfile, unittest

from fleet import fetchlog


class AnAbsentHistoryIsNotAHistoryOfSuccesses(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def test_no_file_reads_as_unknown_not_as_empty(self):
        self.assertEqual(fetchlog.read(self.d), (None, None))

    def test_no_file_gives_no_streak_rather_than_a_streak_of_zero(self):
        """Zero would say "this is the first failure", which is a claim. The
        file's absence supports no claim at all."""
        runs, err = fetchlog.read(self.d)
        self.assertEqual(fetchlog.streak(runs), (None, None))

    def test_an_unreadable_history_says_so_instead_of_reading_as_absent(self):
        with open(fetchlog.path(self.d), "w") as f:
            f.write("{not json")
        runs, err = fetchlog.read(self.d)
        self.assertIsNone(runs)
        self.assertIsNotNone(err)

    def test_a_file_without_a_runs_list_is_an_error_not_an_empty_history(self):
        with open(fetchlog.path(self.d), "w") as f:
            json.dump({"something": "else"}, f)
        runs, err = fetchlog.read(self.d)
        self.assertIsNone(runs)
        self.assertIn("no 'runs' list", err)


class AHandRunDoesNotClearTheTimersStreak(unittest.TestCase):
    """The guard that matters most.

    The first thing a human does when the board says the fetch failed is run it
    by hand to see what happens. If that run counted, looking at the problem
    would erase the evidence of it, and a fetcher broken for a day would report
    a clean streak to everyone who checked.
    """
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def rec(self, code, at, unattended):
        fetchlog.record(self.d, code, now=at,
                        env={"INVOCATION_ID": "x"} if unattended else {})

    def runs(self):
        return fetchlog.read(self.d)[0]

    def test_a_successful_hand_run_leaves_the_streak_standing(self):
        self.rec(4, 100, True)
        self.rec(4, 200, True)
        self.rec(0, 250, False)          # the human runs it by hand; it works
        self.assertEqual(fetchlog.streak(self.runs()), (2, 100))

    def test_a_successful_unattended_run_does_clear_it(self):
        self.rec(4, 100, True)
        self.rec(4, 200, True)
        self.rec(0, 300, True)
        self.assertEqual(fetchlog.streak(self.runs()), (0, None))

    def test_the_streak_dates_from_its_first_failure_not_its_last(self):
        self.rec(0, 50, True)
        self.rec(4, 100, True)
        self.rec(6, 200, True)
        self.rec(4, 300, True)
        self.assertEqual(fetchlog.streak(self.runs()), (3, 100))

    def test_only_hand_runs_on_record_gives_no_streak(self):
        """Attended runs say nothing about whether the timer is working."""
        self.rec(4, 100, False)
        self.rec(4, 200, False)
        self.assertEqual(fetchlog.streak(self.runs()), (None, None))

    def test_systemd_sets_the_variable_that_tells_the_two_apart(self):
        self.assertTrue(fetchlog.unattended({"INVOCATION_ID": "abc"}))
        self.assertFalse(fetchlog.unattended({}))
        self.assertFalse(fetchlog.unattended({"INVOCATION_ID": ""}))


class TheHistoryIsBounded(unittest.TestCase):
    def test_it_does_not_grow_without_limit(self):
        """A file that only grows is the defect this fleet keeps finding. The
        ring is what keeps the count cheap enough to read on every board draw."""
        d = tempfile.mkdtemp()
        for i in range(fetchlog.MAX_RUNS + 25):
            fetchlog.record(d, 0, now=i, env={"INVOCATION_ID": "x"})
        runs, _ = fetchlog.read(d)
        self.assertEqual(len(runs), fetchlog.MAX_RUNS)
        self.assertEqual(runs[-1]["at"], fetchlog.MAX_RUNS + 24)   # newest kept

    def test_a_corrupt_history_is_restarted_rather_than_losing_the_run(self):
        d = tempfile.mkdtemp()
        with open(fetchlog.path(d), "w") as f:
            f.write("{not json")
        self.assertIsNone(fetchlog.record(d, 4, now=10, env={"INVOCATION_ID": "x"}))
        runs, err = fetchlog.read(d)
        self.assertIsNone(err)
        self.assertEqual([r["code"] for r in runs], [4])

    def test_a_write_that_fails_is_reported_and_does_not_raise(self):
        """A fetch that worked must not be reported as failed because its
        bookkeeping could not be written."""
        err = fetchlog.record("/proc/nonexistent-and-unwritable", 0, now=1)
        self.assertIsNotNone(err)


if __name__ == "__main__":
    unittest.main()
