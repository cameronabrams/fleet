"""Which nudge records are a delivery hole -- one rule, two readers.

`fleetwatch` reports holes and `fleetnudge --delivered` clears one, and they have
to agree exactly: a tool offering to clear a line must show the same lines the
report shows, or its dry run lies about what it is about to silence. The first
version restated the rule in the clearing tool and listed thirty ordinary retry
records as though each were a hole, when the report flagged two.

The gap all of this fills: a nudge that gave up stayed an alarm until it aged out
of the window, with no way to say the news had in fact arrived. `fleetmail` got
both halves on 2026-10-15 -- a record that the content reached its reader another
way, and a retry -- and nudges got neither.
"""
import datetime
import json
import os
import tempfile
import unittest

from fleet import nudgelog


def at(mins_ago, **kw):
    t = (datetime.datetime.now(datetime.timezone.utc).astimezone()
         - datetime.timedelta(minutes=mins_ago))
    r = {"time": t.strftime("%Y-%m-%dT%H:%M:%S%z"), "session": "alpha", "job": "111"}
    r.update(kw)
    return r


class WhatCountsAsStillOpen(unittest.TestCase):
    def open_(self, *recs, **kw):
        return nudgelog.open_trouble(list(recs), **kw)

    def test_a_give_up_is_open(self):
        r = at(60, outcome="not delivered", reason="still not typeable")
        self.assertEqual(self.open_(r), [r])

    def test_an_in_session_decline_is_not(self):
        """It was never lost: the session is told by the task running the nudge."""
        r = at(60, outcome="not delivered", notified_otherwise=True)
        self.assertEqual(self.open_(r), [])

    def test_only_the_last_waiting_counts_and_only_when_old(self):
        """The dozens of ordinary retry lines before a give-up are not trouble.
        Listing them made two flagged rows look like thirty in the clearing
        tool's dry run, which is the whole reason this rule lives in one place."""
        early = at(200, outcome="waiting", reason="mid-turn")
        last = at(190, outcome="waiting", reason="mid-turn")
        self.assertEqual(self.open_(early, last), [last])

    def test_a_waiting_that_is_still_retrying_is_not_trouble(self):
        """A retry loop still going looks exactly like one that was killed; only
        age separates them."""
        r = at(5, outcome="waiting", reason="mid-turn")
        self.assertEqual(self.open_(r), [])

    def test_a_waiting_followed_by_an_outcome_is_not_dangling(self):
        w = at(200, outcome="waiting", reason="mid-turn")
        done = at(190, outcome="delivered")
        self.assertEqual(self.open_(w, done), [])

    def test_filters_by_session_and_job(self):
        mine = at(60, outcome="not delivered", reason="x")
        other = at(60, outcome="not delivered", reason="x", session="beta")
        job2 = at(60, outcome="not delivered", reason="x", job="222")
        self.assertEqual(self.open_(mine, other, job2, session="alpha", job="111"),
                         [mine])


class AnAssertionThatTheNewsArrived(unittest.TestCase):
    """`informed` is an outcome only a human or a session writes. It suppresses,
    where a later ordinary delivery only annotates -- a later nudge about the
    same job is a DIFFERENT message, and treating it as proof would make the
    check fail toward fine."""

    def test_it_clears_a_give_up(self):
        bad = at(60, outcome="not delivered", reason="still not typeable")
        ok = at(30, outcome="informed", notified_otherwise=True, reason="told me")
        self.assertEqual(nudgelog.open_trouble([bad, ok]), [])

    def test_it_clears_a_dangling_waiting(self):
        w = at(200, outcome="waiting", reason="mid-turn")
        ok = at(30, outcome="informed", notified_otherwise=True, reason="told me")
        self.assertEqual(nudgelog.open_trouble([w, ok]), [])

    def test_an_assertion_before_the_trouble_clears_nothing(self):
        """A claim recorded before a nudge failed says nothing about that
        failure, and reading it as cover would silence every later hole for that
        session and job forever."""
        ok = at(200, outcome="informed", notified_otherwise=True, reason="told me")
        bad = at(60, outcome="not delivered", reason="still not typeable")
        self.assertEqual(nudgelog.open_trouble([ok, bad]), [bad])

    def test_it_is_scoped_to_one_session_and_job(self):
        bad = at(60, outcome="not delivered", reason="x", job="222")
        ok = at(30, outcome="informed", notified_otherwise=True, job="111")
        self.assertEqual(nudgelog.open_trouble([bad, ok]), [bad])


class ARetryThatFinallyLandsIsNotAHole(unittest.TestCase):
    """A row is one ATTEMPT; a hole is one MESSAGE.

    `fleetmail` re-runs a nudge every fifteen minutes until it lands, and each
    run writes its own give-up. On 2026-12-14 the live log held 75 rows that
    read as undelivered nudges and 69 of them were retries of messages that
    arrived -- one line chased for six hours left 21 give-ups and one delivery.

    The identity of a message is (session, job, text), and the text is the part
    that was missing. `job` is a message id for relayed mail but a SLURM job id
    for a watcher, and a campaign sends several different lines about one job:
    31 of the live log's 136 (session, job) pairs carry more than one text.
    Keying on the pair alone would have cut that 75 to 5 and taken three real
    holes with it, the 2026-09-17 one this module's comments cite included.
    """
    def test_a_give_up_whose_own_line_landed_later_is_not_open(self):
        bad = at(60, outcome="not delivered", reason="mid-turn", text="job 111 done")
        ok = at(30, outcome="delivered", text="job 111 done")
        self.assertEqual(nudgelog.open_trouble([bad, ok]), [])

    def test_every_retry_of_that_line_goes_with_it(self):
        """Not just the last one. Twenty-one give-ups for one message that
        arrived is twenty-one rows a clearing tool would otherwise offer."""
        rows = [at(400 - 10 * i, outcome="not delivered", reason="mid-turn",
                   text="job 111 done") for i in range(21)]
        rows.append(at(30, outcome="delivered", text="job 111 done"))
        self.assertEqual(nudgelog.open_trouble(rows), [])

    def test_a_delivery_of_a_DIFFERENT_line_about_the_same_job_clears_nothing(self):
        """The case this module already refused to get wrong, now pinned by the
        field that distinguishes it. A second message about a job is not the
        first one arriving, and reading it as proof fails toward fine."""
        bad = at(60, outcome="not delivered", reason="mid-turn",
                 text="all 8 tasks terminal: 8 COMPLETED;")
        ok = at(30, outcome="delivered",
                text="job 111 is terminal: 8/8 COMPLETED (the 13:22 nudge did not land)")
        self.assertEqual(nudgelog.open_trouble([bad, ok]), [bad])

    def test_a_delivery_BEFORE_the_give_up_clears_nothing(self):
        """Same shape as `informed`: a success recorded before the failure says
        nothing about it, and reading it as cover would silence the hole that
        comes after every delivery forever."""
        ok = at(90, outcome="delivered", text="job 111 done")
        bad = at(60, outcome="not delivered", reason="mid-turn", text="job 111 done")
        self.assertEqual(nudgelog.open_trouble([ok, bad]), [bad])

    def test_the_same_line_to_another_session_clears_nothing(self):
        bad = at(60, outcome="not delivered", reason="mid-turn", text="job 111 done")
        ok = at(30, outcome="delivered", text="job 111 done", session="beta")
        self.assertEqual(nudgelog.open_trouble([bad, ok]), [bad])

    def test_whitespace_is_not_a_different_message(self):
        bad = at(60, outcome="not delivered", reason="mid-turn", text="job 111  done")
        ok = at(30, outcome="delivered", text="job 111 done")
        self.assertEqual(nudgelog.open_trouble([bad, ok]), [])

    def test_a_row_with_no_text_is_never_the_same_message_as_another(self):
        """Absence is not sameness. Two rows the log cannot identify must not be
        matched to each other -- that would read an empty field as a fact, and
        in the direction that hides a hole."""
        self.assertIsNone(nudgelog.message_key(at(60, outcome="delivered")))
        self.assertIsNone(nudgelog.message_key(at(60, outcome="delivered", text="  ")))
        bad = at(60, outcome="not delivered", reason="mid-turn")
        ok = at(30, outcome="delivered")
        self.assertEqual(nudgelog.open_trouble([bad, ok]), [bad])


class ReadingTheLog(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "nudges.log")

    def test_an_absent_log_is_none_not_empty(self):
        """None, so a caller can say "could not read" rather than draw a quiet
        fleet. Empty would mean "nothing ever went wrong"."""
        recs, bad = nudgelog.read(self.path)
        self.assertIsNone(recs)

    def test_bad_lines_are_counted_not_silently_dropped(self):
        with open(self.path, "w") as f:
            f.write(json.dumps(at(10, outcome="delivered")) + "\n")
            f.write("{not json\n")
            f.write(json.dumps({"session": "x", "outcome": "delivered"}) + "\n")  # no time
        recs, bad = nudgelog.read(self.path)
        self.assertEqual(len(recs), 1)
        self.assertEqual(bad, 2)


class AnAssertionIsNotTheLastNudgeWord(unittest.TestCase):
    """`informed` records are assertions ABOUT a nudge, not outcomes OF one.

    Letting one count as the last word has two effects, and the second is the
    dangerous one: a cleared `waiting` stops being recognizable as the kind of
    hole it was, so the report under-counts what was cleared by hand; and a
    genuine dangling that arrives AFTER an assertion is masked by it. Seen on the
    first real use -- two records cleared, one counted.
    """
    def test_a_cleared_dangling_is_still_recognized_as_one(self):
        w = at(200, outcome="waiting", reason="mid-turn")
        ok = at(30, outcome="informed", notified_otherwise=True, reason="told me")
        self.assertIs(nudgelog.last_nudge_word([w, ok])[("alpha", "111")], w)

    def test_a_dangling_after_an_assertion_is_not_masked(self):
        """The direction that matters. An assertion covers the trouble that came
        before it, never the trouble that comes after."""
        ok = at(200, outcome="informed", notified_otherwise=True, reason="told me")
        w = at(190, outcome="waiting", reason="mid-turn")
        self.assertEqual(nudgelog.open_trouble([ok, w]), [w])
