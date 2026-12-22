import re
import contextlib, datetime, io, json, os, subprocess, sys, unittest
from unittest import mock
from tests.support import FakeConfig, load_tool

class Base(unittest.TestCase):
    def setUp(self):
        self.cfg = FakeConfig()
        self.w = load_tool("fleetwatch")

    def tearDown(self):
        self.cfg.close()


class Owners(Base):
    def test_first_match_wins(self):
        self.assertEqual(self.w.owner_of("/scratch/proj-a-sweep/run1"), "alpha-runs")
        self.assertEqual(self.w.owner_of("/scratch/proj-a/build"), "alpha")

    def test_unmatched_is_never_guessed(self):
        self.assertEqual(self.w.owner_of("/scratch/other"), "UNATTRIBUTED")


SQUEUE_OK = """\
23225789|PENDING|JobHeldUser|2
23330046|RUNNING|None|3
23330046|PENDING|Priority|4
--WD--
23225789|/scratch/proj-a-sweep/ex17
23330046|/scratch/elsewhere
--END--
"""

class LiveJobs(Base):
    def jobs(self, out):
        with mock.patch.object(self.w, "sh", return_value=out):
            return self.w.live_jobs()

    def test_parses_tasks_states_owner_and_held(self):
        jobs, ok, _res = self.jobs(SQUEUE_OK)
        self.assertTrue(ok)
        self.assertEqual(jobs["23225789"]["tasks"], 2)
        self.assertTrue(jobs["23225789"]["held"])
        self.assertEqual(jobs["23225789"]["owner"], "alpha-runs")
        j = jobs["23330046"]
        self.assertEqual((j["tasks"], j["states"]), (7, {"RUNNING": 3, "PENDING": 4}))
        self.assertFalse(j["held"])          # Priority starts on its own: needs a watcher
        self.assertEqual(j["owner"], "UNATTRIBUTED")

    def test_failed_ssh_is_not_no_work(self):
        # a banner and nothing else: must read as a FAILED query, not an empty queue
        jobs, ok, _res = self.jobs("Welcome to the cluster\n")
        self.assertEqual(jobs, {})
        self.assertFalse(ok)

    def test_empty_queue_is_ok(self):
        self.assertEqual(self.jobs("--WD--\n--END--\n"), ({}, True, ""))

    def test_final_states(self):
        with mock.patch.object(self.w, "sh", return_value="1|COMPLETED,\n2|\n--END--\n"):
            self.assertEqual(self.w.final_states({"1", "2"}), {"1": {"COMPLETED"}, "2": set()})
        with mock.patch.object(self.w, "sh", return_value=""):
            self.assertIsNone(self.w.final_states({"1"}))
        self.assertEqual(self.w.final_states(set()), {})


class APendingArrayIsCountedTaskByTask(Base):
    """SLURM collapses a contiguous, not-yet-started array range onto ONE line.

    `squeue -h -o '%F|%T|%r'` prints `7001_[0-3]` as a single row, so the
    `sort | uniq -c` that follows counts it as one task instead of four. Started
    tasks, and pending ones whose range is no longer contiguous, are printed one
    per line and have always counted correctly -- which is why this survived from
    the first version of the query: it is right on most rows.

    The stand-in below behaves like SLURM rather than replaying a fixture,
    because the difference lives in the COMMAND, not in the parser. A fixture of
    already-expanded text passes before and after the flag goes in, and says
    nothing. Measured on the cluster 2026-12-22, reported by two other sessions.
    """

    # One collapsed 4-task range and one expanded 3-task range, in one queue.
    COLLAPSED = "7001|PENDING|Dependency|1"
    EXPANDED = "7001|PENDING|Dependency|4"
    CONTROL = "7002|PENDING|Dependency|3"
    TAIL = ("--WD--\n"
            "7001|/scratch/proj-a-sweep/ex17\n"
            "7002|/scratch/proj-a-sweep/ex18\n"
            "--RES--\n--END--\n")

    def slurm(self, *args):
        """Answer the way squeue would, given the command actually sent."""
        remote = args[-1]
        counting = re.match(r"^squeue(.*?) \| sort", remote)
        self.assertIsNotNone(counting, "the counting squeue is no longer first")
        expanded = " -r " in counting.group(1) + " "
        head = self.EXPANDED if expanded else self.COLLAPSED
        return head + "\n" + self.CONTROL + "\n" + self.TAIL

    def jobs(self):
        with mock.patch.object(self.w, "sh", side_effect=self.slurm):
            j, ok, _res = self.w.live_jobs()
        self.assertTrue(ok)
        return j

    def test_every_task_of_a_collapsed_range_is_counted(self):
        self.assertEqual(self.jobs()["7001"]["tasks"], 4)

    def test_the_states_agree_with_the_count(self):
        self.assertEqual(self.jobs()["7001"]["states"], {"PENDING": 4})

    def test_an_already_expanded_range_is_unchanged(self):
        """The control, and the reason nobody noticed: this row was always right."""
        self.assertEqual(self.jobs()["7002"]["tasks"], 3)

    def test_the_stand_in_really_collapses_without_the_flag(self):
        """A stand-in that expands either way makes the test above vacuous.

        Family A of docs/checks-that-reassure.md: the check must be able to fail.
        """
        plain = self.slurm("ssh", "h", "squeue -u u -h -o '%F|%T|%r' | sort | uniq -c")
        self.assertIn(self.COLLAPSED, plain)
        self.assertNotIn(self.EXPANDED, plain)

    def test_the_workdir_query_is_unaffected(self):
        """The second squeue takes `-o '%F' | sort -u`, so `-r` cannot move it.

        Its job ids, and the owner derived from them, must survive the change.
        """
        self.assertEqual(self.jobs()["7001"]["owner"], "alpha-runs")


def starttime(pid):
    raw = open(f"/proc/{pid}/stat").read()
    return raw[raw.rindex(")") + 2:].split()[19]

class Alive(Base):
    def test_live_process_with_matching_identity(self):
        me = os.getpid()
        self.assertTrue(self.w.alive(me))
        self.assertTrue(self.w.alive(me, starttime(me)))

    def test_reused_pid_is_not_alive(self):
        self.assertFalse(self.w.alive(os.getpid(), "1"))

    def test_gone_pid(self):
        p = subprocess.Popen([sys.executable, "-c", "pass"]); p.wait()
        self.assertFalse(self.w.alive(p.pid))

    def test_zombie_is_not_alive(self):
        # kill -0 succeeds on a zombie; alive() must not
        p = subprocess.Popen([sys.executable, "-c", "pass"])
        for _ in range(100):
            try:
                if open(f"/proc/{p.pid}/stat").read().rsplit(")", 1)[1].split()[0] == "Z":
                    break
            except OSError:
                break
            import time; time.sleep(0.02)
        os.kill(p.pid, 0)                       # addressable ...
        self.assertFalse(self.w.alive(p.pid))  # ... but not alive
        p.wait()


class Registered(Base):
    def reg(self, **r):
        d = os.path.join(self.cfg.state, "watchers"); os.makedirs(d, exist_ok=True)
        path = os.path.join(d, f"{r['session']}-{r['job']}-{r['pid']}.json")
        json.dump(r, open(path, "w"))
        return path

    def test_live_dead_and_legacy(self):
        me = os.getpid()
        self.reg(session="alpha", job="111111", pid=me, starttime=starttime(me))
        self.reg(session="beta", job="222222", pid=me, starttime="1")         # reused pid
        self.reg(session="gamma", job="333333", pid=me)                       # no starttime
        live, dead, _, _ = self.w.registered()
        self.assertEqual(live, {"alpha": {"111111"}})
        self.assertEqual(sorted(r["session"] for r in dead), ["beta", "gamma"])


class AWatcherPartWayThroughItsSet(Base):
    """One watcher, several jobs. The first to finish must not read as a fault.

    A registration is one file per (session, job, pid), so a watcher polling three
    jobs is three rows sharing a pid -- the registry models this correctly. The
    stale check did not: it asked only "is this job in squeue", so the first job of
    a set to finish produced

        !! WATCHER ON WORK THAT IS NO LONGER LIVE -- the monitor will not exit
           if its completion test cannot close. Check it.

    while the watcher was alive and legitimately polling the other two. The
    diagnosis is wrong in both halves: the monitor WILL exit, and there is nothing
    to check. Observed 2026-10-06 on sweep-session, pid 645241 over
    26433958/59/60, after 26433960 completed.

    The advice is worse than the alarm. `fleetregister --clear` refuses while the
    pid is alive -- correctly -- and says "stop the watcher first", which here
    would forfeit the nudge for the two jobs still running. The one remedy named
    is the one thing nobody should do.
    """
    def reg(self, **r):
        d = os.path.join(self.cfg.state, "watchers"); os.makedirs(d, exist_ok=True)
        json.dump(r, open(os.path.join(
            d, f"{r['session']}-{r['job']}-{r['pid']}.json"), "w"))

    def setUp(self):
        super().setUp()
        me = os.getpid()
        for j in ("111111", "222222", "333333"):
            self.reg(session="sweep", job=j, pid=me, starttime=starttime(me))
        self.me = me

    def test_the_pid_behind_each_registration_is_available(self):
        """The stale check could not have known: `registered()` returned
        session -> {jobs} and dropped the pid, so "same watcher" was not a
        question it was able to ask."""
        live, dead, by_job, _ = self.w.registered()
        self.assertEqual(live, {"sweep": {"111111", "222222", "333333"}})
        self.assertEqual(by_job[("sweep", "111111")], self.me)
        self.assertEqual(by_job[("sweep", "333333")], self.me)

    def test_a_finished_job_whose_watcher_still_has_live_work_is_not_stale(self):
        live, dead, by_job, _ = self.w.registered()
        jobs = {"111111": {}, "222222": {}}          # 333333 has completed
        stale, partway, offcluster = self.w.split_stale(live, by_job, jobs)
        self.assertEqual(stale, [], "a watcher mid-set is not a fault")
        self.assertEqual(len(partway), 1)
        self.assertEqual(partway[0]["job"], "333333")
        self.assertEqual(sorted(partway[0]["still_watching"]), ["111111", "222222"])

    def test_the_last_job_of_the_set_is_stale_again(self):
        """When nothing the watcher covers is live any more, the original alarm is
        the right one: that is a monitor whose completion test may not close."""
        live, dead, by_job, _ = self.w.registered()
        stale, partway, offcluster = self.w.split_stale(live, by_job, {})
        self.assertEqual(partway, [])
        self.assertEqual(sorted(x["job"] for x in stale),
                         ["111111", "222222", "333333"])

    def test_two_watchers_of_one_session_do_not_cover_for_each_other(self):
        """`still_watching` is keyed on the PID, not the session. A session with a
        healthy watcher on job B and a dead-ended one on job A would otherwise
        have its real problem hidden by the healthy one.

        The second watcher must be genuinely LIVE on a LIVE job. The first version
        of this test registered it against a dead pid, which `registered()` drops
        before `split_stale` ever sees it -- so the session-wide-vouching bug it
        was written to catch passed it. It asserted the right thing about a case
        that could not produce the bug.
        """
        import subprocess, sys as _sys
        other = subprocess.Popen([_sys.executable, "-c", "import time; time.sleep(60)"])
        self.addCleanup(lambda: (other.kill(), other.wait()))
        self.reg(session="sweep", job="444444", pid=other.pid,
                 starttime=starttime(other.pid))
        live, dead, by_job, _ = self.w.registered()
        self.assertEqual(by_job[("sweep", "444444")], other.pid,
                         "the second watcher must be live, or this proves nothing")
        stale, partway, offcluster = self.w.split_stale(live, by_job, {"444444": {}})
        self.assertEqual(partway, [], "a different pid is a different watcher")
        self.assertEqual(len(stale), 3)


class Watchers(Base):
    def test_one_shot_mention_is_not_a_watcher(self):
        # Evidence of a poll LOOP is required: a command that merely names the job is not.
        loop = "bash -c while true; do sacct -j 23472564; sleep 300; done"
        once = "bash -c sacct -j 23472564 -X"
        self.assertEqual(self.w.polled_jobs(loop), {"23472564"})
        self.assertEqual(self.w.polled_jobs(once), set())
        self.assertEqual(self.w.polled_jobs("sleep 60"), set())

class Delivery(Base):
    """The delivery half: nudges that never reached a session.

    Every test here is written so that it fails when the guard is removed. The
    ones that matter most are the two about ABSENCE -- an unreadable log and an
    unparseable line -- because those are the paths on which "no rows" would
    otherwise be produced by the check breaking rather than by nothing being wrong.
    """
    def write(self, *recs):
        path = os.path.join(self.cfg.state, "nudges.log")
        with open(path, "w") as f:
            for r in recs:
                f.write((r if isinstance(r, str) else json.dumps(r)) + "\n")
        return path

    def rec(self, ago_h=1, **kw):
        t = (datetime.datetime.now(datetime.timezone.utc).astimezone()
             - datetime.timedelta(hours=ago_h))
        r = dict(time=t.strftime("%Y-%m-%dT%H:%M:%S%z"), session="alpha",
                 job="111111", text="job done")
        r.update(kw)
        return r

    def test_absent_log_is_quiet(self):
        # no nudge was ever sent: fleetnudge creates the log on first use
        h = self.w.nudge_holes()
        self.assertEqual((h["silent"], h["pushed"], h["unreadable"]), ([], [], None))

    def test_muted_push_is_the_alarm_and_a_sent_push_is_not(self):
        self.write(self.rec(outcome="not delivered", reason="pane busy",
                            push="push muted (/home/x/ntfy-off exists)"),
                   self.rec(job="222222", outcome="not delivered", reason="pane busy",
                            push="push sent (HTTP 200)"))
        h = self.w.nudge_holes()
        self.assertEqual([r["job"] for r in h["silent"]], ["111111"])
        self.assertEqual([r["job"] for r in h["pushed"]], ["222222"])

    def test_delivered_and_waiting_are_not_holes(self):
        self.write(self.rec(outcome="delivered", pane="%1"),
                   self.rec(outcome="waiting", reason="mid-turn"),
                   self.rec(outcome="delivered", pane="%1"))
        h = self.w.nudge_holes()
        self.assertEqual((h["silent"], h["pushed"], h["dangling"]), ([], [], []))

    def test_unrecorded_push_reads_as_nobody_told(self):
        # a record with no push field at all: unknown must fail toward the alarm
        self.write(self.rec(outcome="not delivered", reason="pane busy"))
        self.assertEqual(len(self.w.nudge_holes()["silent"]), 1)
        self.assertFalse(self.w._reached_phone({"push": "push FAILED: timed out"}))
        self.assertFalse(self.w._reached_phone({"push": "push sent (HTTP 503)"}))
        self.assertTrue(self.w._reached_phone({"push": "push sent (HTTP 200)"}))

    def test_a_later_delivery_of_a_DIFFERENT_line_annotates_but_does_not_suppress(self):
        # 2026-09-17: 13:22 lost, 14:44 re-sent and delivered. The two texts are
        # the real ones, and they differ -- which is the whole point. The lost
        # line carried its own message, so it stays listed, with the later one
        # named. The fixture used to reuse one text for both rows and so could
        # not tell this case from the retry case below.
        self.write(self.rec(ago_h=3, outcome="not delivered", reason="corrupt input line",
                            text="all 8 tasks terminal: 8 COMPLETED;",
                            push="push muted (x exists)"),
                   self.rec(ago_h=2, outcome="delivered", pane="%1",
                            text="job 111111 is terminal: 8/8 COMPLETED "
                                 "(the 13:22 nudge did not land)"))
        h = self.w.nudge_holes()
        self.assertEqual(len(h["silent"]), 1)
        self.assertTrue(h["silent"][0]["_later"])
        # and a hole with nothing after it is not annotated
        self.write(self.rec(ago_h=3, outcome="not delivered", reason="x",
                            push="push muted (x exists)"))
        self.assertIsNone(self.w.nudge_holes()["silent"][0]["_later"])

    # A ROW IS ONE ATTEMPT; A HOLE IS ONE MESSAGE. `fleetmail` re-runs a nudge
    # every fifteen minutes until it lands, so one line that took six hours to
    # get through wrote 21 give-ups and then a delivery. This counted the rows.
    # Live, 2026-12-14: 75 "undelivered nudges", 69 of them retries of messages
    # that arrived, and the session the line named as holding 66 of them had no
    # hole at all. The wrong number was survivable; naming the wrong session is
    # what a reader acts on.

    def test_retries_of_one_line_that_landed_are_not_holes(self):
        """The live shape: twenty-one give-ups, then it got through."""
        rows = [self.rec(ago_h=6 - i * 0.25, outcome="not delivered",
                         reason="alpha is mid-turn", push="push muted (y)")
                for i in range(21)]
        rows.append(self.rec(ago_h=0.5, outcome="delivered", pane="%1"))
        self.write(*rows)
        h = self.w.nudge_holes()
        self.assertEqual((h["silent"], h["pushed"], h["older"]), ([], [], 0))

    def test_retries_of_one_line_that_never_landed_count_once(self):
        """Suppression and collapsing are separate fixes and both are needed:
        without this, a line still being chased reads as twenty lost messages."""
        self.write(*[self.rec(ago_h=6 - i * 0.25, outcome="not delivered",
                              reason="alpha is mid-turn", push="push muted (y)")
                     for i in range(21)])
        h = self.w.nudge_holes()
        self.assertEqual(len(h["silent"]), 1)
        self.assertEqual(h["silent"][0]["_attempts"], 21)

    def test_a_hole_says_how_many_attempts_it_was(self):
        self.write(*[self.rec(ago_h=6 - i, outcome="not delivered",
                              reason="alpha is mid-turn", push="push muted (y)")
                     for i in range(4)])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.w.print_delivery(self.w.nudge_holes())
        self.assertIn("4 attempts, first", out.getvalue())
        self.assertIn("all of this one line", out.getvalue())

    def test_the_older_count_is_messages_not_attempts(self):
        self.write(*[self.rec(ago_h=24 * 30 + i, outcome="not delivered",
                              reason="x", push="push muted (y)") for i in range(9)])
        self.assertEqual(self.w.nudge_holes()["older"], 1)

    def test_a_messages_age_is_its_FIRST_attempt(self):
        """When the news was ready and did not arrive. Dating a message from the
        last retry instead would make one chased for ten days look ten days
        younger, and the span is the clause that tells an archive from a
        backlog -- so it would quietly shrink the only part of the line a reader
        uses to decide this is old news."""
        self.write(self.rec(ago_h=24 * 30, outcome="not delivered", reason="x",
                            push="push muted (y)"),
                   self.rec(ago_h=24 * 20, outcome="not delivered", reason="x",
                            push="push muted (y)"))
        h = self.w.nudge_holes()
        self.assertEqual((h["older"], h["older_oldest_d"], h["older_newest_d"]),
                         (1, 30, 30))

    def test_an_older_line_that_landed_later_is_not_counted_at_all(self):
        """`older` is the count a reader uses to decide whether the quiet window
        is quiet, and it is the one that cannot go down -- so a row that never
        should have entered it stays there forever."""
        self.write(self.rec(ago_h=24 * 30, outcome="not delivered", reason="x",
                            push="push muted (y)"),
                   self.rec(ago_h=24 * 29, outcome="delivered", pane="%1"))
        self.assertEqual(self.w.nudge_holes()["older"], 0)

    def test_a_push_on_any_attempt_means_the_human_was_told(self):
        """The push is a fallback channel to the human. Once it has gone out, a
        later retry that could not push does not untell them -- so the bucket is
        decided over the attempts, not by whichever one happens to be last."""
        self.write(self.rec(ago_h=3, outcome="not delivered", reason="mid-turn",
                            push="push sent (HTTP 200)"),
                   self.rec(ago_h=2, outcome="not delivered", reason="mid-turn",
                            push="push muted (x exists)"))
        h = self.w.nudge_holes()
        self.assertEqual((len(h["pushed"]), h["silent"]), (1, []))

    def test_dangling_waiting_only_when_old_enough(self):
        # a retry loop still going logs 'waiting' and is perfectly healthy
        self.write(self.rec(ago_h=0, outcome="waiting", reason="alpha is mid-turn"))
        self.assertEqual(self.w.nudge_holes()["dangling"], [])
        # one this old was killed before it could deliver, give up, or push
        self.write(self.rec(ago_h=5, outcome="waiting", reason="alpha is mid-turn"))
        self.assertEqual(len(self.w.nudge_holes()["dangling"]), 1)
        # unless an outcome followed it
        self.write(self.rec(ago_h=5, outcome="waiting", reason="alpha is mid-turn"),
                   self.rec(ago_h=4, outcome="delivered", pane="%1"))
        self.assertEqual(self.w.nudge_holes()["dangling"], [])

    def test_unreadable_log_is_reported_not_treated_as_clean(self):
        path = self.write(self.rec(outcome="not delivered", reason="x", push="push muted (y)"))
        os.chmod(path, 0o000)
        try:
            h = self.w.nudge_holes()
        finally:
            os.chmod(path, 0o644)
        if os.geteuid() == 0:
            self.skipTest("running as root: chmod cannot make a file unreadable")
        self.assertIsNotNone(h["unreadable"])
        self.assertEqual(h["silent"], [])          # and the section says so out loud

    def test_unparseable_lines_are_counted_not_skipped(self):
        self.write("{not json", json.dumps({"session": "alpha", "outcome": "not delivered"}),
                   self.rec(outcome="delivered", pane="%1"))
        h = self.w.nudge_holes()
        self.assertEqual(h["bad_lines"], 2)        # the junk, and the one with no time

    def test_window_hides_nothing_silently(self):
        self.write(self.rec(ago_h=24 * 30, outcome="not delivered", reason="old",
                            push="push muted (x)"))
        h = self.w.nudge_holes()
        self.assertEqual((h["silent"], h["older"]), ([], 1))

    # `older` is a count that cannot reach zero: nothing retires a row from it,
    # because a nudge from eleven weeks ago can never be delivered now. The
    # repository already named that defect for `mail_stuck` one function above
    # -- "a count that cannot reach zero is a count a reader learns to skip" --
    # and this one had it unnoticed. It cannot be fixed by making the number go
    # down, so it is fixed by making the number SAY WHAT IT IS.

    def test_the_older_count_says_how_old_its_oldest_is(self):
        """A bare growing number reads as "N things are wrong right now". The
        span is what distinguishes an archive from a backlog, so it is printed."""
        # Two DISTINCT messages: the span is over messages, so one line chased
        # for eleven weeks is one entry at its FIRST attempt's age, not two.
        self.write(self.rec(ago_h=24 * 9, outcome="not delivered", reason="x",
                            job="111111", text="the recent one", push="push muted (y)"),
                   self.rec(ago_h=24 * 83, outcome="not delivered", reason="x",
                            job="222222", text="the old one", push="push muted (y)"))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.w.print_delivery(self.w.nudge_holes())
        self.assertIn("9 to 83 days old", out.getvalue())

    def test_the_older_count_names_the_session_it_is_concentrated_in(self):
        """Sixty losses against one stuck session is one story; sixty spread
        across the fleet is a different one. The count alone cannot tell them
        apart, and the difference is the whole of what a reader would act on."""
        # Three DISTINCT messages, not one line repeated: a hole is a message,
        # and three retries of one line are one hole.
        self.write(*[self.rec(ago_h=24 * 20, outcome="not delivered", reason="x",
                              job="11111%d" % i, text="job %d done" % i,
                              push="push muted (y)") for i in range(3)],
                   self.rec(ago_h=24 * 20, session="beta", outcome="not delivered",
                            reason="x", push="push muted (y)"))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.w.print_delivery(self.w.nudge_holes())
        self.assertIn("3 of them alpha", out.getvalue())

    def test_a_scattered_older_count_does_not_claim_a_concentration(self):
        """Naming a leader that holds half or less would assert a pattern the
        data does not show -- the same failure as rendering absence as a value,
        one level up. At or below half it reports the spread instead."""
        self.write(self.rec(ago_h=24 * 20, outcome="not delivered", reason="x",
                            push="push muted (y)"),
                   self.rec(ago_h=24 * 20, session="beta", outcome="not delivered",
                            reason="x", push="push muted (y)"))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.w.print_delivery(self.w.nudge_holes())
        self.assertIn("across 2 session(s)", out.getvalue())
        self.assertNotIn("of them alpha", out.getvalue())
        self.assertNotIn("of them beta", out.getvalue())

    def test_the_older_count_says_it_cannot_go_down(self):
        """Without this, a reader waits for a number to clear that never will,
        and learns to skip the line -- which costs the real hole that turns up
        inside it later."""
        self.write(self.rec(ago_h=24 * 30, outcome="not delivered", reason="x",
                            push="push muted (y)"))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.w.print_delivery(self.w.nudge_holes())
        self.assertIn("only grows", out.getvalue())
        self.assertIn("history, not a backlog", out.getvalue())

    def test_session_filter(self):
        self.write(self.rec(outcome="not delivered", reason="x", push="push muted (y)"),
                   self.rec(session="beta", outcome="not delivered", reason="x",
                            push="push muted (y)"))
        self.assertEqual([r["session"] for r in self.w.nudge_holes("alpha")["silent"]], ["alpha"])
        self.assertEqual(len(self.w.nudge_holes()["silent"]), 2)

    def test_quarantined_mail_is_counted_so_an_empty_section_is_not_all_clear(self):
        # mail that never became a nudge cannot appear in nudges.log at all
        with open(os.path.join(self.cfg.state, "mail-delivered.json"), "w") as f:
            json.dump({"mail/a.md": {"outcome": "quarantined", "reason": "asks for a push"},
                       "mail/b.md": {"outcome": "delivered", "nudged": False},
                       "mail/c.md": {"outcome": "delivered", "nudged": True}}, f)
        self.assertEqual(self.w.nudge_holes()["mail_stuck"], 2)

    def test_mail_from_is_shown_on_a_hole(self):
        self.write(self.rec(outcome="not delivered", reason="x", push="push muted (y)",
                            mail_from="other-fleet/coord"))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.w.print_delivery(self.w.nudge_holes())
        self.assertIn("mail from other-fleet/coord", out.getvalue())
        self.assertIn("NUDGE NEVER ARRIVED", out.getvalue())


class ANudgeNotDeliveredIsNotAlwaysNewsLost(Base):
    """"A nudge never arrived and no push went out" was 2/3 false on 2026-10-15.

    The classifier bucketed on `outcome` alone. Two of the three rows driving it
    were `fleetnudge` DECLINING because it was running inside the session it would
    have typed into -- an in-session task that already notifies it. Nothing was
    lost; the board called it a delivery hole, and a board that invents holes gets
    read past, which costs the real ones.

    **Exit code cannot carry the distinction.** The decline is code 2, shared with
    caller errors that genuinely lose the news (a line over the 200-character
    limit, 2026-09-30; a malformed job id, 2026-10-04). Bucketing on the code would
    trade this defect for its mirror image, and the mirror image is the one that
    matters: a real hole rendered as fine.

    So `fleetnudge` records it as a field, and this reads the field. Reported by
    coord, who read the classifier rather than the symptom.
    """
    def test_the_field_decides(self):
        self.assertFalse(self.w.lost_the_news(
            {"outcome": "not delivered", "notified_otherwise": True}))
        self.assertTrue(self.w.lost_the_news(
            {"outcome": "not delivered", "notified_otherwise": False}))

    def test_an_absent_field_with_an_unknown_reason_is_a_hole(self):
        """The direction that keeps a real one visible. A record this cannot
        interpret is not a record saying everything is fine."""
        self.assertTrue(self.w.lost_the_news({"outcome": "not delivered"}))
        self.assertTrue(self.w.lost_the_news(
            {"outcome": "not delivered", "reason": "TEXT is 229 characters"}))

    def test_a_record_predating_the_field_is_read_from_its_reason(self):
        """LEGACY, and it is a parse of prose -- said here as plainly as in the
        code. It exists because records written before 2026-10-15 carry only the
        sentence, and `NUDGE_DAYS` is 7, so it becomes dead on 2026-10-22."""
        self.assertFalse(self.w.lost_the_news(
            {"outcome": "not delivered", "reason": self.w.INFORMED_LEGACY}))

    def test_the_legacy_sentence_is_the_one_fleetnudge_writes(self):
        """The guard that makes a prose match defensible rather than a guess.

        Matching a sentence another program emits is a dependency with nothing
        holding it together, and this repository keeps finding that family: two
        derivations of one fact, agreeing for a reason nobody wrote down. If the
        refusal is reworded, this fails here instead of silently turning two benign
        rows back into delivery holes.
        """
        import ast
        src = open(os.path.join(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))), "bin", "fleetnudge")).read()
        # Parsed, not grepped: the sentence is split across two source lines, and
        # a regex that reassembles it is a second guess about the thing being
        # pinned. ast gives the value the program actually builds.
        emitted = [t.elts[1].value for t in ast.walk(ast.parse(src))
                   if isinstance(t, ast.Tuple) and len(t.elts) == 2
                   and isinstance(t.elts[0], ast.Constant) and t.elts[0].value == "informed"
                   and isinstance(t.elts[1], ast.Constant)]
        self.assertEqual(len(emitted), 1,
                         "expected exactly one `informed` refusal in fleetnudge")
        self.assertEqual(emitted[0], self.w.INFORMED_LEGACY,
                         "fleetnudge's wording moved; update INFORMED_LEGACY or drop it")


class InformedRowsLeaveTheHoleReport(Delivery):
    """The bucketing, end to end, because `lost_the_news` being right is not the
    same as it being called."""
    def test_an_informed_row_is_in_neither_bucket(self):
        self.write(self.rec(outcome="not delivered", reason="in-session",
                            notified_otherwise=True, push="push sent (HTTP 200)"),
                   self.rec(job="222222", outcome="not delivered", reason="pane busy",
                            notified_otherwise=False, push="push sent (HTTP 200)"))
        h = self.w.nudge_holes()
        rows = h["silent"] + h["pushed"]
        self.assertEqual([r["job"] for r in rows], ["222222"],
                         "an informed decline was reported as a delivery hole")

    def test_an_informed_row_is_not_counted_as_an_older_one_either(self):
        """The same lie, one line up: `older` is the count a reader uses to decide
        whether the quiet window is quiet."""
        self.write(self.rec(ago_h=24 * 30, outcome="not delivered",
                            reason="in-session", notified_otherwise=True),
                   self.rec(ago_h=24 * 30, job="222222", outcome="not delivered",
                            reason="pane busy", notified_otherwise=False))
        self.assertEqual(self.w.nudge_holes()["older"], 1)

    def test_a_code_2_caller_error_is_still_a_hole(self):
        self.write(self.rec(outcome="not delivered", code=2,
                            reason="TEXT is 229 characters; the limit is 200",
                            notified_otherwise=False))
        h = self.w.nudge_holes()
        self.assertEqual(len(h["silent"] + h["pushed"]), 1)


class TheMailCountIsAskedOfMailstatRatherThanRecomputed(Base):
    """One predicate for "this mail needs a human", owned by `fleet/mailstat.py`.

    This function kept its own copy of it, and the copy drifted: it tested
    `nudged is False` without `mailstat`'s `and not v.get("acked")`, so a message
    a session had already acknowledged stayed counted forever. Measured
    2026-12-01 against the live index -- this tool said 1, the board said 0, the
    same twenty-five records. The stale number is the smaller cost: a count that
    cannot reach zero is one a reader learns to skip, and the quarantine it
    exists to surface goes past with it.

    Two derivations of one fact, which is the family this repository keeps
    finding -- here in the predicate rather than in the data.
    """
    def index(self, recs):
        with open(os.path.join(self.cfg.state, "mail-delivered.json"), "w") as f:
            json.dump(recs, f)

    def test_an_acked_message_is_not_counted_forever(self):
        """The drift itself. The record is the live one, with its names removed:
        a nudge correctly refused because the fetch ran inside the recipient
        session, then acked by hand."""
        self.index({"mail/a.md": {"outcome": "delivered", "nudged": False,
                                  "detail": "NOT DELIVERED: running inside the"
                                            " session itself",
                                  "acked": True}})
        self.assertEqual(self.w.nudge_holes()["mail_stuck"], 0)

    def test_an_unacked_undelivered_message_still_counts(self):
        """The other half, so the fix above cannot be "count nothing"."""
        self.index({"mail/a.md": {"outcome": "delivered", "nudged": False}})
        self.assertEqual(self.w.nudge_holes()["mail_stuck"], 1)

    def test_the_count_comes_from_mailstat_and_is_not_recomputed_here(self):
        """Structural, because a second implementation that happens to agree
        today is exactly what this was before today."""
        with mock.patch.object(self.w.mailstat, "needs_human",
                               return_value=[1, 2, 3]) as m:
            self.index({"mail/a.md": {"outcome": "delivered", "nudged": True}})
            self.assertEqual(self.w.nudge_holes()["mail_stuck"], 3)
        self.assertTrue(m.called, "nudge_holes answered without asking mailstat")

    def test_a_missing_index_is_not_an_error(self):
        """A fleet that has never received mail has no file, and that is ordinary."""
        h = self.w.nudge_holes()
        self.assertEqual((h["mail_stuck"], h["mail_error"]), (0, None))

    def test_an_unreadable_index_is_reported_not_counted_as_zero(self):
        path = os.path.join(self.cfg.state, "mail-delivered.json")
        with open(path, "w") as f:
            f.write("{not json")
        h = self.w.nudge_holes()
        self.assertEqual(h["mail_stuck"], 0)
        self.assertIsNotNone(h["mail_error"], "a file it could not read read as no mail")

    def test_the_error_line_names_the_file_once(self):
        """`mailstat`'s message already carries the path; the printer adding its
        own produced `cannot read X (cannot read X (...))`."""
        path = os.path.join(self.cfg.state, "mail-delivered.json")
        with open(path, "w") as f:
            f.write("{not json")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.w.print_delivery(self.w.nudge_holes())
        self.assertEqual(out.getvalue().count(path), 1, out.getvalue())


class TheAdviceNamesACommandThatExists(Base):
    """`run \`fleetmail status\`` was printed at the moment something needed a
    human, and argparse rejected it: there is no `status` subcommand. Advice
    given on a warning screen is the one place a wrong command costs most, so
    the test runs the command rather than matching its spelling.
    """
    def advice(self):
        holes = dict(NO_HOLES, mail_stuck=1)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.w.print_delivery(holes)
        return out.getvalue()

    def test_the_named_subcommand_is_one_fleetmail_accepts(self):
        import subprocess
        from tests.support import APP
        m = re.search(r"`fleetmail ([a-z]+)`", self.advice())
        self.assertIsNotNone(m, "the mail line no longer points anywhere")
        r = subprocess.run([sys.executable, os.path.join(APP, "bin", "fleetmail"),
                            m.group(1), "-h"],
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0,
                         "fleetwatch sends a reader to `fleetmail %s`: %s"
                         % (m.group(1), r.stderr.strip()))

    def test_the_comment_above_the_count_names_the_same_command(self):
        """Both said `status`; fixing only the printed one leaves the name alive
        in the file for the next reader to copy."""
        with open(os.path.join(os.path.dirname(os.path.dirname(
                os.path.abspath(__file__))), "bin", "fleetwatch")) as f:
            self.assertNotIn("fleetmail status", f.read())


class Clients(Base):
    """Who is attached to the tmux server -- the question the fleet's owner asked on
    2026-09-23: someone who logs in as him and runs `tmux a -d` has every pane.

    This REPORTS; it does not guard. Whoever can attach can equally read the
    Claude credentials, the gh token and the ssh key from the same account
    without tmux, so authenticating this one door would defend nothing.
    """
    LISTED = ("/dev/pts/0\tcfa\t1790163444\t1790178714\n"
              "/dev/pts/9\tcfa\t1790170000\t1790170001\n")
    WHO = ("u      pts/0        2026-09-23 07:37 (198.51.100.23)\n"
           "u      seat0        2026-09-18 10:16\n"
           "u      tty3         2026-09-18 10:16\n")

    def test_origin_comes_from_who_and_the_tty_names_are_reconciled(self):
        # tmux says /dev/pts/0; who says pts/0
        cs = self.w.parse_clients(self.LISTED, self.WHO)
        self.assertEqual([c["tty"] for c in cs], ["/dev/pts/0", "/dev/pts/9"])
        self.assertEqual(cs[0]["origin"], "198.51.100.23")
        self.assertEqual(cs[0]["created"], 1790163444)
        # a client `who` says nothing about is unknown, never assumed local
        self.assertEqual(cs[1]["origin"], "unknown")

    def test_a_local_console_login_is_not_a_remote_host(self):
        cs = self.w.parse_clients("/dev/seat0\tcfa\t1\t2\n", self.WHO)
        self.assertEqual(cs[0]["origin"], "local console")

    def test_blank_and_short_lines_are_skipped(self):
        self.assertEqual(self.w.parse_clients("\n\nbroken\n", self.WHO), [])

    def test_a_failed_query_is_an_error_not_an_empty_list(self):
        """The whole point: no rows must never be produced by the check failing.
        An unattached server and a broken tmux look identical from here."""
        class R:
            returncode, stdout, stderr = 1, "", "no server running on /tmp/x"
        with mock.patch.object(self.w.subprocess, "run", return_value=R()):
            cs, err = self.w.clients()
        self.assertEqual(cs, [])
        self.assertIsNotNone(err)
        self.assertIn("no server", err)

        with mock.patch.object(self.w.subprocess, "run", side_effect=OSError("tmux gone")):
            cs, err = self.w.clients()
        self.assertEqual((cs, "tmux gone"), ([], "tmux gone"))

    def out(self, *a):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.w.print_clients(*a)
        return buf.getvalue()

    def test_an_error_never_prints_as_nobody_attached(self):
        text = self.out([], "boom")
        self.assertIn("NOT", text)
        self.assertNotIn("no tmux client attached", text)

    def test_one_client_is_quiet_and_two_are_not(self):
        one = self.out(self.w.parse_clients("/dev/pts/0\tcfa\t1790163444\t1790178714\n",
                                            self.WHO), None)
        self.assertNotIn("!!", one)
        self.assertIn("198.51.100.23", one)

        two = self.out(self.w.parse_clients(self.LISTED, self.WHO), None)
        self.assertIn("!! MORE THAN ONE CLIENT", two)
        self.assertIn("rotate", two)          # says what to do, not just that it happened

    def test_times_are_labeled_with_a_zone(self):
        """An unlabeled time in the wrong zone reads as right."""
        self.assertRegex(self.w._stamp_epoch(1790163444),
                         r"\d{4}-\d{2}-\d{2} \d{2}:\d{2} \S+$")
        self.assertEqual(self.w._stamp_epoch(None), "?")


class Arguments(Base):
    """`fleetwatch list` -- an invented subcommand -- was taken as a session
    filter, matched nothing, and printed "no live cluster work" with exit 0 while
    a live 8-task array was running. Reported 2026-09-25 after that line was
    quoted as this tool's verdict.

    The failure this tool exists to catch, committed by the tool itself for the
    second time. A false all-clear is worse than an error: nobody investigates a
    reassurance.
    """
    def parse(self, *argv, known=("alpha", "beta", "alpha-runs")):
        return self.w.parse_args(list(argv), set(known))

    def refused(self, *argv):
        with self.assertRaises(SystemExit) as e:
            self.parse(*argv)
        self.assertEqual(e.exception.code, 2)
        return e.exception

    def test_an_invented_subcommand_is_refused_not_answered(self):
        self.refused("list")
        self.refused("status")
        self.refused("--json", "list")      # refused even on the machine-readable path

    def test_a_known_session_still_filters(self):
        self.assertEqual(self.parse("alpha"), ("alpha", False))
        self.assertEqual(self.parse("alpha", "--json"), ("alpha", True))
        self.assertEqual(self.parse("--json", "alpha"), ("alpha", True))

    def test_no_arguments_is_the_whole_fleet(self):
        self.assertEqual(self.parse(), (None, False))
        self.assertEqual(self.parse("--json"), (None, True))

    def test_an_unknown_option_is_refused(self):
        self.refused("--jsonn")             # a typo used to be ignored silently
        self.refused("-x")

    def test_a_second_session_is_refused_rather_than_ignored(self):
        self.refused("alpha", "beta")

    def test_help_exits_zero(self):
        with contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit) as e:
                self.parse("--help")
        self.assertEqual(e.exception.code, 0)

    def test_the_refusal_says_what_is_known(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            with self.assertRaises(SystemExit):
                self.parse("list")
        text = err.getvalue()
        self.assertIn("alpha", text)        # so a typo is recoverable from the message
        self.assertIn("no arguments", text)

    def test_known_sessions_comes_from_colors_owners_and_registrations(self):
        d = os.path.join(self.cfg.state, "watchers")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "w.json"), "w") as f:
            json.dump({"session": "watcher-only", "job": "111111", "pid": 1}, f)
        known = self.w.known_sessions()
        self.assertIn("alpha", known)            # [colors]
        self.assertIn("beta", known)             # [colors]
        self.assertIn("alpha-runs", known)       # [owners]
        self.assertIn("watcher-only", known)     # a registration, with no other trace
        self.assertNotIn("UNATTRIBUTED", known)  # never a filterable name


if __name__ == "__main__":
    unittest.main()


class HowLongTheClusterHasBeenDown(Base):
    """The line that was missing. "CLUSTER QUERY FAILED" is honest and carries no
    duration, so a blip and a maintenance window read identically -- and so does a
    cluster nobody ever reached. The cluster was down on the morning of 2026-10-22 and
    nothing in the fleet could say when it had started."""

    def test_a_duration_is_coarse_on_purpose(self):
        """Nobody acts on the seconds of a two-day outage, and a bare count of
        them has to be divided by the reader."""
        self.assertEqual(self.w.duration(45), "45s")
        self.assertEqual(self.w.duration(600), "10m")
        self.assertEqual(self.w.duration(4800), "1h 20m")
        self.assertEqual(self.w.duration(200000), "2d 7h")

    def test_never_recorded_says_so_rather_than_giving_a_duration(self):
        """Absence is not zero: a state directory created a moment ago has not
        observed a cluster that has been down for no time at all."""
        line = self.w.down_line(None, {"last_good": None})
        self.assertIn("no successful query", line)
        self.assertNotIn("unreachable for", line)

    def test_a_recorded_outage_names_its_length_and_its_last_good_read(self):
        import time as _t
        last = _t.time() - 4800
        line = self.w.down_line(4800.0, {"last_good": last})
        self.assertIn("unreachable for 1h 20m", line)
        self.assertIn("last good", line)

    def test_the_absolute_time_carries_a_zone(self):
        """An unlabeled time in the wrong zone reads as right -- the rule this
        repository applies to every timestamp a person reads."""
        import re as _re, time as _t
        line = self.w.down_line(600.0, {"last_good": _t.time() - 600})
        self.assertTrue(_re.search(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2} \S+$", line),
                        "expected a trailing zone label, got %r" % line)


class TheReservationTableRidesTheSameRoundTrip(Base):
    """coord proposed one ssh call on a schedule that already exists; folding it
    into the call already being made is cheaper, and it cannot add a failure mode
    -- it sits before the `--END--` marker, so a cluster that cannot run
    `scontrol` still produces the marker that says the query worked."""

    def jobs(self, out):
        with mock.patch.object(self.w, "sh", return_value=out):
            return self.w.live_jobs()

    def test_the_table_comes_back_with_the_jobs(self):
        out = ("23225789|RUNNING|None|2\n--WD--\n23225789|/w\n"
               "--RES--\nReservationName=maint Flags=MAINT\n--END--\n")
        jobs, ok, res = self.jobs(out)
        self.assertTrue(ok)
        self.assertIn("23225789", jobs)
        self.assertIn("Flags=MAINT", res)

    def test_reservation_lines_are_not_mistaken_for_jobs(self):
        """The row parser splits on `|`, and reservation output contains them."""
        out = ("--WD--\n--RES--\nReservationName=a|b|c|d\n--END--\n")
        jobs, ok, res = self.jobs(out)
        self.assertTrue(ok)
        self.assertEqual(jobs, {})
        self.assertIn("a|b|c|d", res)

    def test_a_cluster_without_scontrol_still_reports_its_jobs(self):
        out = ("23225789|RUNNING|None|2\n--WD--\n23225789|/w\n"
               "--RES--\nbash: scontrol: command not found\n--END--\n")
        jobs, ok, res = self.jobs(out)
        self.assertTrue(ok, "a scontrol failure must not read as a failed query")
        self.assertIn("23225789", jobs)
        self.assertIn("command not found", res)

    def test_a_failed_ssh_yields_no_reservation_text(self):
        """An empty string is not an observation that the table was empty."""
        jobs, ok, res = self.jobs("Welcome to the cluster\n")
        self.assertFalse(ok)
        self.assertEqual(res, "")


# The empty shape `nudge_holes` returns, named once. Spelled out rather than
# `{}` because `main` indexes it, and a short dict fails with a KeyError that
# looks like a bug in the tool rather than in the fixture.
NO_HOLES = {"silent": [], "pushed": [], "dangling": [], "older": 0, "resolved": 0,
            "bad_lines": 0, "unreadable": None, "days": 7, "mail_stuck": 0,
            "mail_error": None, "log": "/dev/null"}


class TheOutageLineReachesTheReport(Base):
    """`down_line` being right is not the same as it being PRINTED.

    Breaking the call in the failure branch left this suite green on
    2026-10-22: every test exercised the function directly and none drove the
    report that is supposed to carry it. Same shape as a membership rule imported
    by one tool and nothing else -- a correct answer nowhere anybody reads it.
    """

    def report(self, out, seeded_last_good=None):
        import io, contextlib
        if seeded_last_good is not None:
            self.w.reach.record(self.w.REACHFILE, self.w.CLUSTER_NAME, True,
                                now=seeded_last_good)
        buf = io.StringIO()
        with mock.patch.object(self.w, "sh", return_value=out), \
             mock.patch.object(self.w, "known_sessions", return_value=set()), \
             mock.patch.object(self.w, "watchers", return_value={}), \
             mock.patch.object(self.w, "registered", return_value=({}, [], {}, {})), \
             mock.patch.object(self.w, "final_states", return_value={}), \
             mock.patch.object(self.w, "nudge_holes", return_value=NO_HOLES), \
             mock.patch.object(self.w, "clients", return_value=([], None)), \
             mock.patch.object(self.w.sys, "argv", ["fleetwatch"]), \
             contextlib.redirect_stdout(buf):
            try:
                self.w.main()
            except SystemExit:
                pass
        return buf.getvalue()

    def test_a_failed_query_prints_the_duration(self):
        import time as _t
        out = self.report("Welcome to the cluster\n", seeded_last_good=_t.time() - 4800)
        self.assertIn("CLUSTER QUERY FAILED", out)
        self.assertIn("unreachable for 1h 20m", out)

    def test_a_failed_query_with_no_history_says_there_is_no_duration(self):
        out = self.report("Welcome to the cluster\n")
        self.assertIn("CLUSTER QUERY FAILED", out)
        self.assertIn("no successful query", out)

    def test_a_working_query_prints_no_outage_line(self):
        out = self.report("--WD--\n--RES--\nNo reservations in the system\n--END--\n")
        self.assertNotIn("CLUSTER QUERY FAILED", out)
        self.assertNotIn("unreachable for", out)

    def test_the_reservation_table_is_recorded_only_when_readable(self):
        self.report("--WD--\n--RES--\nNo reservations in the system\n--END--\n")
        self.assertIn("No reservations",
                      open(self.w.RESFILE).read())
        before = open(self.w.RESFILE).read()
        self.report("Welcome to the cluster\n")     # failed query, no output
        self.assertEqual(open(self.w.RESFILE).read(), before,
                         "a failed ssh is not an observation of an empty table")

    def test_a_truncated_response_does_not_record_a_partial_table(self):
        """The case the `cluster_ok` guard is actually for. An ssh that dies after
        the reservation lines but before `--END--` yields real text AND a failed
        query -- so the emptiness check in `fleet.reach` does not catch it, and
        without this guard a half-read table would be recorded as what the
        cluster said. Found by breaking the guard and watching nothing fail."""
        self.report("--WD--\n--RES--\nNo reservations in the system\n--END--\n")
        before = open(self.w.RESFILE).read()
        self.report("--WD--\n--RES--\nReservationName=half Flags=MAI")   # cut off
        self.assertEqual(open(self.w.RESFILE).read(), before,
                         "a truncated read is not an observation")


class NoClusterConfigured(unittest.TestCase):
    """No `[cluster.<name>]` is a configuration, not a failure.

    It raised at import until 2026-10-25, taking the whole report with it --
    watcher liveness, nudge delivery, attached clients, none of which needs a
    cluster. Every consumer read the traceback as "runtime unknown":
    `fleetupgrade` refused every session on such a machine, and so did the
    `fleetroll` that asks it."""

    def setUp(self):
        from tests.support import BASE_TOML
        self.cfg = FakeConfig(toml=re.sub(
            r"\[cluster\.testcluster\]\n(?:[^\[\n].*\n|\n)*", "", BASE_TOML))
        self.w = load_tool("fleetwatch")

    def tearDown(self):
        self.cfg.close()

    def no_ssh(self, *a, **k):
        raise AssertionError("no cluster configured, yet something ran: %r" % (a,))

    def report(self, *args, registered=({}, [], {}, {})):
        buf = io.StringIO()
        with mock.patch.object(self.w, "sh", self.no_ssh), \
             mock.patch.object(self.w, "known_sessions", return_value=set()), \
             mock.patch.object(self.w, "watchers", return_value={}), \
             mock.patch.object(self.w, "registered", return_value=registered), \
             mock.patch.object(self.w, "nudge_holes", return_value=NO_HOLES), \
             mock.patch.object(self.w, "clients", return_value=([], None)), \
             mock.patch.object(self.w.sys, "argv", ["fleetwatch", *args]), \
             contextlib.redirect_stdout(buf):
            self.w.main()
        return buf.getvalue()

    def test_no_jobs_is_a_good_answer_and_asks_nobody(self):
        with mock.patch.object(self.w, "sh", self.no_ssh):
            self.assertEqual(self.w.live_jobs(), ({}, True, ""))

    def test_json_says_the_empty_job_list_can_be_trusted_and_why(self):
        """`cluster_ok` is what `fleetupgrade`, `fleetretire` and the board
        branch on, and the job list behind it is truthfully empty."""
        d = json.loads(self.report("--json"))
        self.assertTrue(d["cluster_ok"])
        self.assertFalse(d["cluster_configured"])
        self.assertEqual(d["jobs"], [])
        self.assertIsNone(d["cluster_down_for_s"])
        self.assertIn("delivery", d, "the local half of the report still runs")

    def test_fleetupgrade_reads_it_as_no_runtime_not_unknown(self):
        """The refusal that started this, checked at the seam rather than by
        trusting the field name: `runtime_owners` None is the refusal."""
        u = load_tool("fleetupgrade")
        self.assertEqual(u.runtime_owners(json.loads(self.report("--json"))), set())

    def test_the_report_says_there_is_no_cluster_rather_than_failure(self):
        out = self.report()
        self.assertIn("no [cluster] configured", out)
        self.assertNotIn("CLUSTER QUERY FAILED", out)

    def test_no_reachability_is_recorded_for_a_cluster_that_does_not_exist(self):
        self.report("--json")
        self.assertFalse(os.path.exists(self.w.REACHFILE))
        self.assertFalse(os.path.exists(self.w.RESFILE))

    def test_a_dead_registration_is_kept_not_called_finished(self):
        dead = [{"session": "alpha", "job": "123456", "pid": 1}]
        d = json.loads(self.report("--json", registered=({}, dead, {}, {})))
        self.assertEqual(d["finished_watchers"], [])
        self.assertEqual(len(d["dead_watchers"]), 1)
        self.assertIn("no cluster configured", d["dead_watchers"][0]["_why"])

    def test_no_job_ids_are_read_out_of_command_lines(self):
        self.assertEqual(self.w.polled_jobs("while sleep 60; do sacct -j 123456; done"),
                         set())


class AConfiguredClusterSaysSo(Base):
    def test_cluster_configured_is_true(self):
        buf = io.StringIO()
        with mock.patch.object(self.w, "sh", return_value="--WD--\n--END--\n"), \
             mock.patch.object(self.w, "known_sessions", return_value=set()), \
             mock.patch.object(self.w, "watchers", return_value={}), \
             mock.patch.object(self.w, "registered", return_value=({}, [], {}, {})), \
             mock.patch.object(self.w, "nudge_holes", return_value=NO_HOLES), \
             mock.patch.object(self.w, "clients", return_value=([], None)), \
             mock.patch.object(self.w.sys, "argv", ["fleetwatch", "--json"]), \
             contextlib.redirect_stdout(buf):
            self.w.main()
        self.assertTrue(json.loads(buf.getvalue())["cluster_configured"])


class AWatchOnLocalWorkIsNotClusterWork(Base):
    """A registration whose job is not a job of the configured cluster.

    `split_stale` asked one question of every registration -- "is this job still
    in squeue" -- so a watch on a LOCAL process was always "not in squeue" and
    printed

        !! WATCHER ON WORK THAT IS NO LONGER LIVE -- the monitor will not exit
           if its completion test cannot close. Check it.
           alpha watches crawl, which is not in squeue

    while the process was alive and healthy. Reported 2026-10-27 by a coordinator
    that had relayed the warning as a finding before the owning session corrected
    it. The check could not have come out any other way: `jobs` is keyed by
    `squeue -o %F`, so a name that is not a job id of that cluster can never be
    found there, and its absence is evidence of nothing -- family C of
    docs/checks-that-reassure.md, pointing at alarm rather than at reassurance.

    The discriminator is configured, not guessed: `[cluster.<name>].job_id_re`
    already declares what a job id looks like on this cluster.
    """
    def reg(self, **r):
        d = os.path.join(self.cfg.state, "watchers"); os.makedirs(d, exist_ok=True)
        json.dump(r, open(os.path.join(
            d, f"{r['session']}-{r['job']}-{r['pid']}.json"), "w"))

    def setUp(self):
        super().setUp()
        self.me = os.getpid()

    def test_a_registration_marked_local_is_not_stale_for_being_absent_from_squeue(self):
        self.reg(session="alpha", job="crawl", pid=self.me,
                 starttime=starttime(self.me), work="local")
        live, dead, by_job, kinds = self.w.registered()
        self.assertEqual(kinds[("alpha", "crawl")], "local")
        stale, partway, offcluster = self.w.split_stale(live, by_job, {}, kinds)
        self.assertEqual(stale, [], "squeue was never asked about local work")

    def test_an_unmarked_job_that_cannot_be_a_job_id_is_not_called_dead_work(self):
        """The registration in the field carried no `work` field, because the
        field did not exist. The alarm must stop for it too, or the fix reaches
        nothing already written."""
        self.reg(session="alpha", job="crawl", pid=self.me,
                 starttime=starttime(self.me))
        live, dead, by_job, kinds = self.w.registered()
        self.assertEqual(kinds[("alpha", "crawl")], "unclassified")
        stale, partway, offcluster = self.w.split_stale(live, by_job, {}, kinds)
        self.assertEqual(stale, [])

    def test_a_job_id_of_this_cluster_is_still_stale_when_it_leaves_the_queue(self):
        """The guard against fixing this too broadly. `job_id_re` here is
        `[0-9]{6,9}`, so this one IS a job of the cluster and its absence from
        squeue means what it always meant."""
        self.reg(session="alpha", job="111111", pid=self.me,
                 starttime=starttime(self.me))
        live, dead, by_job, kinds = self.w.registered()
        self.assertEqual(kinds[("alpha", "111111")], "cluster")
        stale, partway, offcluster = self.w.split_stale(live, by_job, {}, kinds)
        self.assertEqual([s["job"] for s in stale], ["111111"])

    def test_a_partial_match_is_not_a_job_id(self):
        """`job_id_re` is used elsewhere with `\\b...\\b` to pull an id OUT of a
        command line. Deciding whether a whole registration IS one needs the
        whole string to match, or `crawl-111111` would be read as cluster work
        and sent to sacct under a name it has never heard."""
        self.reg(session="alpha", job="crawl-111111", pid=self.me,
                 starttime=starttime(self.me))
        _, _, _, kinds = self.w.registered()
        self.assertEqual(kinds[("alpha", "crawl-111111")], "unclassified")

    def report(self, *args, registered=None):
        buf = io.StringIO()
        with mock.patch.object(self.w, "sh", return_value="--WD--\n--RES--\n--END--\n"), \
             mock.patch.object(self.w, "known_sessions", return_value=set()), \
             mock.patch.object(self.w, "watchers", return_value={}), \
             mock.patch.object(self.w, "nudge_holes", return_value=NO_HOLES), \
             mock.patch.object(self.w, "clients", return_value=([], None)), \
             mock.patch.object(self.w.sys, "argv", ["fleetwatch", *args]), \
             contextlib.redirect_stdout(buf):
            if registered is not None:
                with mock.patch.object(self.w, "registered", return_value=registered):
                    self.w.main()
            else:
                self.w.main()
        return buf.getvalue()

    def test_the_alarm_does_not_print_for_live_local_work(self):
        self.reg(session="alpha", job="crawl", pid=self.me,
                 starttime=starttime(self.me), work="local")
        out = self.report()
        self.assertNotIn("NO LONGER LIVE", out)
        self.assertIn("local work, not cluster work", out)
        self.assertIn("alpha / crawl", out)

    def test_an_undeclared_one_says_nothing_here_knows(self):
        """Quiet, but not silent, and not an all-clear: the fleet cannot tell
        whether that work is running, and cannot-tell is not clear."""
        self.reg(session="alpha", job="crawl", pid=self.me,
                 starttime=starttime(self.me))
        out = self.report()
        self.assertNotIn("NO LONGER LIVE", out)
        self.assertIn("NOTHING HERE KNOWS", out)
        self.assertIn("fleetregister --local alpha crawl %s" % self.me, out)
        self.assertNotIn("All live work is watched", out)

    def test_a_dead_local_registration_is_not_a_dead_watcher_alarm(self):
        dead = [{"session": "alpha", "job": "crawl", "pid": 1, "_kind": "local",
                 "_file": "/dev/null"}]
        out = self.report(registered=({}, dead, {}, {}))
        self.assertNotIn("REGISTERED WATCHER IS DEAD", out)
        self.assertIn("local work whose process has exited", out)
        self.assertIn("fleetregister --clear alpha crawl", out)

    def test_an_exited_local_process_is_not_called_successful(self):
        """There is no sacct for a local job, so "it ended" is the whole claim.
        The cluster bucket next to it says sacct PROVED the job ended; this one
        must not borrow that word."""
        dead = [{"session": "alpha", "job": "crawl", "pid": 1, "_kind": "local",
                 "_file": "/dev/null"}]
        d = json.loads(self.report("--json", registered=({}, dead, {}, {})))
        self.assertEqual(len(d["ended_local"]), 1)
        self.assertEqual(d["finished_watchers"], [],
                         "finished means the scheduler said so; nothing did here")

    def test_a_dead_undeclared_registration_blames_no_typo(self):
        """The old sentence read `wrong id in the registration?` for a
        registration whose id was never meant to be one -- it came back from
        asking sacct about a name that could not be a job. Both readings are
        named now, and neither is stated as the fact."""
        dead = [{"session": "alpha", "job": "crawl", "pid": 1,
                 "_kind": "unclassified", "_file": "/dev/null"}]
        out = self.report(registered=({}, dead, {}, {}))
        self.assertIn("--local", out)
        self.assertNotIn("wrong id in the registration", out)
        self.assertIn("/dev/null", out, "the file to go and look at")

    def test_sacct_is_never_asked_about_something_that_is_not_a_job_id(self):
        """`final_states` interpolates each id into a remote shell command, so
        the old path sent `sacct -j crawl` to the cluster and read the inevitable
        answer back as evidence."""
        dead = [{"session": "alpha", "job": "crawl", "pid": 1,
                 "_kind": "unclassified", "_file": "/dev/null"}]
        asked = []
        with mock.patch.object(self.w, "final_states",
                               side_effect=lambda ids: asked.append(ids) or {}):
            self.report(registered=({}, dead, {}, {}))
        # `final_states` is still reached, with nothing in it -- it short-circuits
        # on an empty set without an ssh. What matters is that `crawl` is not in
        # what it was handed.
        self.assertEqual(sorted(j for call in asked for j in call), [],
                         "no id was sent to the scheduler")

    def test_json_names_what_squeue_was_not_asked_about(self):
        self.reg(session="alpha", job="crawl", pid=self.me,
                 starttime=starttime(self.me), work="local")
        d = json.loads(self.report("--json"))
        self.assertEqual(d["stale_watchers"], [])
        self.assertEqual([(r["job"], r["kind"]) for r in d["watchers_offcluster"]],
                         [("crawl", "local")])

    def test_a_dead_undeclared_registration_is_not_in_the_alarm_block(self):
        """Settled 2026-10-27, after a peer found the first version of this
        reporting it as `!!`.

        The `!!` block means live work may be going unwatched right now. An
        unclassified registration cannot be that: the test that classified it
        said its job is not an id of this cluster, so there is no cluster work
        behind it to be going unwatched. What is left is a record to tidy -- by
        far most often local work whose owner forgot `--local` -- and firing the
        fleet's loudest alarm on a forgotten flag rebuilds, one transition later,
        the exact false positive this change removed.

        It is still not an all-clear, and both remedies are named, because the
        other reading -- a cluster job id written down wrong -- is real and would
        mean work running with nobody watching it.
        """
        dead = [{"session": "alpha", "job": "crawl", "pid": 1,
                 "_kind": "unclassified", "_file": "/dev/null"}]
        out = self.report(registered=({}, dead, {}, {}))
        self.assertNotIn("!!", out)
        self.assertIn("nothing here can account for", out)
        self.assertIn("fleetregister --local", out, "the local reading")
        self.assertIn("fleetregister --clear", out, "and the way to end it")
        self.assertNotIn("All live work is watched", out)


class ASettledRegistrationIsSweptRatherThanReported(Base):
    """The condition this removes is not a bug in the report -- the report was
    right. It is that the report had no owner, so it reached the only reader
    there is. A registration whose watcher has exited over a job sacct calls
    COMPLETED has nothing in it for anyone to decide: it was kept, listed with
    the command that removes it, and a human was eventually asked to relay that
    command to a session. The cost is not the keystroke. It is that the line
    looked exactly like the ones that do need a person."""

    def reg(self, tmp, session, job, states, pid=1):
        f = os.path.join(tmp, "%s-%s-%s.json" % (session, job, pid))
        with open(f, "w") as fh:
            json.dump({"session": session, "job": job, "pid": pid}, fh)
        return {"session": session, "job": job, "pid": pid,
                "_file": f, "_states": states}

    @contextlib.contextmanager
    def dir(self):
        import tempfile
        d = tempfile.mkdtemp()
        try:
            yield d
        finally:
            import shutil; shutil.rmtree(d, ignore_errors=True)

    def test_a_completed_job_takes_its_registration_with_it(self):
        with self.dir() as d:
            r = self.reg(d, "alpha", "1", "COMPLETED")
            swept, kept = self.w.sweep_finished([r], watchdir=d)
            self.assertEqual([x["job"] for x in swept], ["1"])
            self.assertEqual(kept, [])
            self.assertFalse(os.path.exists(r["_file"]))

    def test_a_job_that_ended_any_other_way_is_kept_and_still_reported(self):
        """Sweeping on "terminal" rather than on the one good state would erase
        precisely the rows the report exists to raise, and would do it
        silently."""
        for st in ("TIMEOUT", "FAILED", "CANCELLED", "OUT_OF_MEMORY", "NODE_FAIL"):
            with self.subTest(st), self.dir() as d:
                r = self.reg(d, "alpha", "1", st)
                swept, kept = self.w.sweep_finished([r], watchdir=d)
                self.assertEqual(swept, [], st)
                self.assertEqual([x["job"] for x in kept], ["1"], st)
                self.assertTrue(os.path.exists(r["_file"]), st)

    def test_a_mixed_job_is_not_a_completed_one(self):
        """`_states` is a joined SET. A job whose tasks ended differently reads
        `COMPLETED,TIMEOUT`, and the half that failed is the half that matters --
        a prefix or substring test on COMPLETED would throw it away."""
        with self.dir() as d:
            r = self.reg(d, "alpha", "1", "COMPLETED,TIMEOUT")
            swept, kept = self.w.sweep_finished([r], watchdir=d)
            self.assertEqual(swept, [])
            self.assertTrue(os.path.exists(r["_file"]))

    def test_a_file_outside_the_watcher_directory_is_never_unlinked(self):
        """`_file` arrives from a reader of JSON on disk. It cannot be wrong
        today, and an unlink driven by it is still the one place where confining
        the path costs one comparison."""
        with self.dir() as d, self.dir() as other:
            r = self.reg(other, "alpha", "1", "COMPLETED")
            swept, kept = self.w.sweep_finished([r], watchdir=d)
            self.assertEqual(swept, [])
            self.assertEqual(kept, [r])
            self.assertTrue(os.path.exists(r["_file"]))

    def test_a_row_with_no_file_is_kept_rather_than_counted_as_swept(self):
        with self.dir() as d:
            r = {"session": "alpha", "job": "1", "_states": "COMPLETED"}
            swept, kept = self.w.sweep_finished([r], watchdir=d)
            self.assertEqual((swept, kept), ([], [r]))

    def test_a_removal_that_failed_is_not_reported_as_a_removal(self):
        """A sweep that could not sweep leaves the row where it was, with the
        reason attached. Reporting it as swept would be a claim about the
        filesystem this did not get to make -- and the registration would then
        be invisible to every later run while still sitting on disk."""
        with self.dir() as d:
            r = self.reg(d, "alpha", "1", "COMPLETED")
            with mock.patch.object(os, "remove",
                                   side_effect=OSError(13, "Permission denied")):
                swept, kept = self.w.sweep_finished([r], watchdir=d)
            self.assertEqual(swept, [])
            self.assertEqual(kept, [r])
            self.assertIn("Permission denied", kept[0]["_why"])
            self.assertTrue(os.path.exists(r["_file"]))

    def test_the_good_and_the_bad_are_sorted_in_one_pass(self):
        with self.dir() as d:
            rows = [self.reg(d, "alpha", "1", "COMPLETED", pid=11),
                    self.reg(d, "beta", "2", "TIMEOUT", pid=12),
                    self.reg(d, "gamma", "3", "COMPLETED", pid=13)]
            swept, kept = self.w.sweep_finished(rows, watchdir=d)
            self.assertEqual([x["session"] for x in swept], ["alpha", "gamma"])
            self.assertEqual([x["session"] for x in kept], ["beta"])
            self.assertTrue(os.path.exists(rows[1]["_file"]))

    def test_an_empty_list_sweeps_nothing_and_says_so(self):
        """The shape a failed cluster query produces: `finished` is empty unless
        the scheduler answered, so an unreachable cluster must sweep nothing."""
        with self.dir() as d:
            self.assertEqual(self.w.sweep_finished([], watchdir=d), ([], []))


class APartwayRowIsNotRemovedByItsWatcher(Base):
    """The "part way through a set" block told the reader the registration
    "clears itself when the watcher exits", and `split_stale`'s docstring said
    the same in other words. Neither is true, and this report is the tool that
    makes it untrue: `sweep_finished` removes a row only once the watcher is
    gone AND sacct calls the job an unmixed COMPLETED. A job that TIMEOUTs,
    FAILs, is CANCELLED or ends mixed is KEPT on purpose, because the row is how
    the news stays on the board until somebody has read it.

    So the block is right that there is nothing to do NOW and wrong that there
    will be nothing to do later -- and it is read by the same person
    `fleetregister` just refused. Found 2026-12-14 beside that refusal.
    """
    SQUEUE = ("111111|RUNNING|None|1\n"
              "--WD--\n"
              "111111|/scratch/proj-a/run\n"
              "--END--\n")

    def report(self):
        live = {"alpha": {"111111", "222222"}}
        by_job = {("alpha", "111111"): 4242, ("alpha", "222222"): 4242}
        buf = io.StringIO()
        with mock.patch.object(self.w, "sh", return_value=self.SQUEUE), \
             mock.patch.object(self.w, "known_sessions", return_value={"alpha"}), \
             mock.patch.object(self.w, "watchers", return_value={}), \
             mock.patch.object(self.w, "registered",
                               return_value=(live, [], by_job, {})), \
             mock.patch.object(self.w, "nudge_holes", return_value=NO_HOLES), \
             mock.patch.object(self.w, "clients", return_value=([], None)), \
             mock.patch.object(self.w.sys, "argv", ["fleetwatch"]), \
             contextlib.redirect_stdout(buf):
            self.w.main()
        return buf.getvalue()

    def test_the_fixture_really_is_a_partway_row(self):
        """If the block never printed, every assertion below would pass on an
        empty string. Family A of docs/checks-that-reassure.md."""
        self.assertIn("part way through a set", self.report())

    def test_the_block_does_not_claim_the_row_clears_itself(self):
        out = self.report()
        self.assertNotIn("clears itself", out)
        self.assertNotIn("registration goes when", out)

    def test_both_endings_are_named_so_later_is_not_read_as_handled(self):
        out = self.report()
        self.assertIn("unmixed\n   COMPLETED", out)
        self.assertIn("KEEPS it as news", out)

    def test_it_still_says_there_is_nothing_to_do_now(self):
        """The correction must not turn a quiet row into an alarm: the watcher
        is healthy and the clear would be refused."""
        out = self.report()
        self.assertIn("nothing to do", out)
        self.assertIn("Do NOT `fleetregister --clear` these", out)

    def test_the_sibling_still_being_watched_is_named(self):
        self.assertIn("222222 done; pid 4242 still watches 111111", self.report())

    def test_the_json_contract_entry_matches_what_is_printed(self):
        """Two renderings of one fact, which is the family this repository keeps
        finding: the rst row said "the registration goes when the watcher exits"
        while the code swept on COMPLETED alone."""
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(here, "docs", "source", "tools", "fleetwatch.rst"),
                  encoding="utf-8") as fh:
            rst = fh.read()
        i = rst.index("``watchers_partway``")
        entry = rst[i:rst.index("``watchers_offcluster``", i)]
        self.assertIn("does not go", entry)
        self.assertIn("COMPLETED", entry)
