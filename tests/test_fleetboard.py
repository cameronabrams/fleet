"""fleetboard renders derived state, and must never render a failure as a pass.

The board was written outside this repository and moved in on 2026-10-04. It had
no tests, and the dependency it most needed one for crossed a repository
boundary: on 2026-10-03 `fleetsnap`'s housekeeping renamed its cache and the
board went blind, with CI on only one side of the seam.

Both regressions pinned here are of one kind -- a source that fails must reach
the screen as unknown. That is the board's own stated rule, and it was broken in
two places on arrival.
"""
import contextlib, datetime, io, json, os, sys, tempfile, textwrap, time, unittest
from unittest import mock
from fleet import fetchlog
from fleet import mailstat
from tests.support import APP, BASE_TOML, FakeConfig, load_tool


class SourceFailureIsNeverAPass(unittest.TestCase):
    """The rule the board states in its own docstring, tested on both sources."""

    def setUp(self):
        self.cfg = FakeConfig()
        self.b = load_tool("fleetboard")

    def tearDown(self):
        self.cfg.close()

    def watch_json(self, payload):
        """Stand in for `fleetwatch --json`, leaving fleetcontext unreadable."""
        def run_json(cmd, timeout=120):
            if "fleetwatch" in cmd[0]:
                return payload
            return None
        return mock.patch.object(self.b, "run_json", run_json)

    def test_a_failed_cluster_query_is_unknown_work_not_no_work(self):
        """The defect the move was worth doing for, and it needed nobody to
        change anything -- it was wrong whenever the cluster was unreachable.

        `fleetwatch` prints a banner and exits 0 when its ssh query fails. The
        board used to read the DISPLAY table by column, found no rows that began
        with a digit, and recorded an empty job list. An unreachable cluster drew
        as a blank work column for every session: a calm fleet. `cluster_ok` is a
        field in `--json`; a banner is not."""
        with self.watch_json({"cluster_ok": False, "jobs": []}):
            jobs, _watchers, notes = self.b.jobs_and_notes()
        self.assertIsNone(jobs, "a failed cluster query must be UNKNOWN, not []")
        self.assertTrue(any("UNKNOWN" in n["text"] for n in notes), notes)
        self.assertEqual([n["level"] for n in notes], [self.b.UNKNOWN],
                         "an outage nobody here can end is an unknown, not a job")

    def test_live_work_with_no_watcher_is_still_reported(self):
        with self.watch_json({"cluster_ok": True,
                              "jobs": [{"job": "1", "tasks": 4, "owner": "a",
                                        "watched_by": []}]}):
            jobs, _watchers, notes = self.b.jobs_and_notes()
        self.assertEqual(jobs, [{"job": "1", "tasks": 4, "owner": "a",
                                       "watched_by": [], "watched": False}])
        self.assertEqual(notes, [{"text": "live work with no watcher",
                                  "level": self.b.FLEET, "who": "a"}],
                         "the owner arms the watcher, so the note names the owner")

    def test_a_job_that_ended_badly_is_surfaced(self):
        """It is over, so it holds no watcher and appears in no live row. The
        only trace is `finished_watchers`, and `_states` is part of that
        contract -- prefixed to stay out of the registration file's own key
        namespace, not because it is private."""
        with self.watch_json({"cluster_ok": True, "jobs": [],
                              "finished_watchers": [{"session": "s", "job": "9",
                                                     "_states": "FAILED"}]}):
            _, _watchers, notes = self.b.jobs_and_notes()
        self.assertEqual(notes, [{"text": "job 9 ended FAILED",
                                  "level": self.b.FLEET, "who": "s"}], notes)

    def test_a_completed_job_is_not_an_alarm(self):
        """Crying about every finished campaign trains everyone to ignore it."""
        with self.watch_json({"cluster_ok": True, "jobs": [],
                              "finished_watchers": [{"session": "s", "job": "9",
                                                     "_states": "COMPLETED"}]}):
            _, _watchers, notes = self.b.jobs_and_notes()
        self.assertEqual(notes, [])

    def test_an_unreadable_source_is_unknown(self):
        with mock.patch.object(self.b, "run_json", lambda *a, **k: None):
            jobs, _watchers, notes = self.b.jobs_and_notes()
            self.assertIsNone(jobs)
            self.assertIsNone(self.b.context())


class ColorIsNotOnlyATerminalQuestion(unittest.TestCase):
    """Three sources decide, and `isatty` is the weakest of them.

    This board is read through `less -R`, captured into files and pasted into
    messages by people who never touch its configuration. Until 2026-12-01 the
    only question asked was whether stdout was a terminal, so NO_COLOR -- which
    the reader sets once, for every tool they own -- did nothing here, and
    keeping the codes through a pipe was impossible. A tool that needs its own
    setting for what the environment already says is a tool whose output gets
    piped through `sed`.
    """

    def board(self, toml_extra="", **env):
        """A freshly imported board, so module-level color is recomputed."""
        self.cfg = FakeConfig(toml=BASE_TOML + toml_extra)
        self._env = {}
        for k, v in env.items():
            self._env[k] = os.environ.get(k)
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        return load_tool("fleetboard")

    def tearDown(self):
        for k, v in getattr(self, "_env", {}).items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        if hasattr(self, "cfg"):
            self.cfg.close()

    def test_a_pipe_is_still_plain_by_default(self):
        b = self.board(NO_COLOR=None)
        self.assertEqual(b.C["red"], "")

    def test_no_color_is_honored(self):
        """Set and non-empty, per no-color.org.

        Asserted against a PRETEND TERMINAL, and the first draft of this test was
        not: the suite's stdout is never a tty, so `auto` returns plain whether
        this check exists or not. It passed, and went on passing in the breakroom
        with the NO_COLOR branch deleted. A test whose subject is "something
        other than isatty decided this" has to arrange for isatty to say yes, or
        it is testing isatty.
        """
        b = self.board(NO_COLOR=None)
        with mock.patch("sys.stdout.isatty", lambda: True):
            self.assertTrue(b._colored(), "a terminal with nothing set is colored")
            os.environ["NO_COLOR"] = "1"
            self.assertFalse(b._colored())

    def test_an_explicit_setting_outranks_the_environment(self):
        """NO_COLOR is a default for someone who has not said otherwise here."""
        b = self.board('\n[board]\ncolor = "always"\n', NO_COLOR="1")
        self.assertNotEqual(b.C["red"], "")

    def test_an_empty_no_color_is_not_set(self):
        b = self.board('\n[board]\ncolor = "auto"\n', NO_COLOR="")
        self.assertEqual(b.C["red"], "")   # a pipe, so plain either way
        self.assertTrue(b.BOARD["color"] == "auto")

    def test_always_keeps_the_codes_through_a_pipe(self):
        b = self.board('\n[board]\ncolor = "always"\n', NO_COLOR=None)
        self.assertEqual(b.C["red"], "\033[31m")
        self.assertEqual(b.C["r"], "\033[0m")

    def test_never_strips_them_on_a_terminal(self):
        """The one case `isatty` alone could never express."""
        b = self.board('\n[board]\ncolor = "never"\n', NO_COLOR=None)
        with mock.patch("sys.stdout.isatty", lambda: True):
            self.assertFalse(b._colored())


class OneSetOfFactsFeedsEveryView(unittest.TestCase):
    """`session_facts` exists so that two renderings cannot disagree.

    What is `?` and what is blank is the board's whole doctrine, and it is
    decided once, here, rather than per view -- a compact view that called the
    sources again would be the same two-derivations-of-one-fact defect this
    repository keeps finding, with the disagreement on screen.
    """

    def setUp(self):
        self.cfg = FakeConfig()
        self.b = load_tool("fleetboard")

    def tearDown(self):
        self.cfg.close()

    def facts(self, names, p=None, a=None, ctx=None, jobs_by=None,
              jobs_known=True, tgt="2.0.0"):
        return {f["name"]: f for f in
                self.b.session_facts(names, p or {}, a or {}, ctx,
                                     jobs_by or {}, jobs_known, tgt)}

    def test_a_session_the_agent_listing_missed_is_unknown_not_absent(self):
        f = self.facts(["alpha"], p={"alpha": {"win": "1", "winname": "w",
                                               "current": False}})["alpha"]
        self.assertEqual(f["state"], "?")
        self.assertEqual(f["ctx"], "?")
        # cwd is the exception and it is deliberate: `?` is this board's word for
        # a source that failed, and `state` has already said so for this row.
        self.assertEqual(f["cwd"], "")

    def test_a_failed_cluster_query_is_none_and_not_an_empty_list(self):
        """None and [] must stay apart all the way to the renderer. Collapsing
        them is how a board shows green because a source died."""
        self.assertIsNone(self.facts(["alpha"], jobs_known=False)["alpha"]["jobs"])
        self.assertEqual(self.facts(["alpha"], jobs_known=True)["alpha"]["jobs"], [])

    def test_the_work_phrase_separates_unknown_from_nothing_running(self):
        unknown = self.facts(["alpha"], jobs_known=False)["alpha"]
        quiet = self.facts(["alpha"], jobs_known=True)["alpha"]
        self.assertIn("?", self.b.work_phrase(unknown))
        self.assertEqual(self.b.work_phrase(quiet), "")

    def test_it_carries_the_pid_for_later_lookups(self):
        """The compact view ranks by last activity, and the only source for a
        session's pid is the same `claude agents` call this already read."""
        f = self.facts(["alpha"], a={"alpha": {"status": "idle", "pid": 4242,
                                               "cwd": "/home/u/repo"}})["alpha"]
        self.assertEqual(f["pid"], 4242)


class CacheIsEvidenceNotTruth(unittest.TestCase):
    """The regression coord asked to see pinned first: a cache that is missing or
    unreadable renders `?` and never a pass."""

    def setUp(self):
        self.cfg = FakeConfig()
        self.b = load_tool("fleetboard")

    def tearDown(self):
        self.cfg.close()

    def test_a_missing_cache_loads_as_none(self):
        self.assertIsNone(self.b.load_cache())

    def test_an_unreadable_cache_loads_as_none_not_empty(self):
        """`{}` would mean "asked and there is nothing"; None means "did not
        ask". Only the second is true here, and only the second draws `?`."""
        os.makedirs(os.path.dirname(self.b.CACHE), exist_ok=True)
        with open(self.b.CACHE, "w") as f:
            f.write("{not json")
        self.assertIsNone(self.b.load_cache())

    def test_the_cache_is_under_a_subdirectory_it_owns(self):
        """The state directory root is shared. The cache sat in it until
        2026-10-03, when another tool's housekeeping renamed it."""
        self.assertEqual(os.path.basename(os.path.dirname(self.b.CACHE)), "cache")
        self.assertTrue(self.b.CACHE.startswith(self.cfg.state))

    def test_a_watched_board_refreshes_a_cache_older_than_the_window(self):
        """A watched display that ages one measurement forever survives its own
        data loss -- which is how the 2026-10-03 blinding went an hour without
        being noticed. It re-runs the slow sources instead."""
        self.assertLessEqual(self.b.REFRESH, 900)
        os.makedirs(os.path.dirname(self.b.CACHE), exist_ok=True)
        with open(self.b.CACHE, "w") as f:
            json.dump({"at": time.time() - (self.b.REFRESH + 60),
                       "jobs": [], "ctx": {}, "notes": []}, f)
        called = []
        with mock.patch.object(self.b, "refresh_cache",
                               lambda: called.append(1) or {"at": time.time(), "jobs": [],
                                                            "ctx": {}, "notes": []}), \
             mock.patch.object(self.b, "panes", lambda: {}), \
             mock.patch.object(self.b, "agents", lambda: {}):
            self.b.draw(refresh=False, auto=True)
        self.assertEqual(called, [1], "a stale cache under --watch must be refreshed")


class ItDeclaresNothing(unittest.TestCase):
    """The board renders state the fleet already derives. A design where sessions
    declare and register their own status was refused on 2026-10-03, and moving
    this tool into the app must not become a way back to it."""

    def test_it_only_reads(self):
        src = open(os.path.join(APP, "bin", "fleetboard")).read()
        # Its own cache is the one thing it writes, and that is a cache: derived,
        # stamped, and rebuilt from the sources whenever it is missing or old.
        writes = [l.strip() for l in src.splitlines()
                  if ('open(' in l and '"w"' in l) or "makedirs" in l]
        self.assertTrue(all("CACHE" in w or "os.path.dirname(CACHE)" in w for w in writes),
                        f"fleetboard may only write its own cache: {writes}")
        for forbidden in ("tmux set", "send-keys", "kill-pane", "--go"):
            self.assertNotIn(forbidden, src,
                             f"a board renders; it does not {forbidden!r}")


if __name__ == "__main__":
    unittest.main()


class TheVersionColumn(unittest.TestCase):
    """Which binary each session runs, against the one installed.

    A session keeps running the binary it started with; upgrading `claude`
    changes nothing for a session already up. There is no outward sign of that
    from inside the session, which is why it belongs on a board rather than in
    anyone's memory.
    """
    def setUp(self):
        self.cfg = FakeConfig()
        self.b = load_tool("fleetboard")
        # Named colors, so an assertion says WHICH color rather than matching
        # an escape code. The real table is empty off a tty, which would make
        # every color assertion below pass against uncolored output.
        self.b.C = dict.fromkeys(self.b.C, "")
        self.b.C.update({"yel": "<STALE>", "dim": "<DIM>", "r": "<->", "b": "",
                         "red": "<RED>"})

    def tearDown(self):
        self.cfg.close()

    def board(self, agents, installed, per_pid, target=-1):
        """Draw with every slow source absent; only versions are under test.

        `target` defaults to `installed`, which is what every test written before
        2026-10-17 assumed. The two are different every day now, and staleness is
        measured against the TARGET -- the newest release that has soaked."""
        if target == -1:
            target = installed
        panes = {n: {"win": "1", "winname": "w", "pane": "%1",
                     "quiet": False, "current": False} for n in agents}
        import io, contextlib
        with mock.patch.object(self.b, "panes", lambda: panes), \
             mock.patch.object(self.b, "agents", lambda: agents), \
             mock.patch.object(self.b, "load_cache", lambda: None), \
             mock.patch.object(self.b.versions, "installed", lambda *a, **k: installed), \
             mock.patch.object(self.b.versions, "target",
                               lambda *a, **k: (target, "/v/%s" % target)), \
             mock.patch.object(self.b.versions, "of_pid", lambda pid: per_pid.get(pid)):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.b.draw()
            return buf.getvalue()

    @staticmethod
    def plain(text):
        """The output with the color markers removed -- what a reader sees.

        Asserting on the raw string tests byte adjacency instead: the header
        renders `claude <->2.1.292<DIM> installed<->`, so a literal
        `"2.1.292 installed"` is absent from output that displays exactly that.
        """
        import re as _re
        return _re.sub(r"<[A-Za-z>-]*>", "", text)

    AGENTS = {"alpha": {"status": "idle", "pid": 11},
              "beta":  {"status": "idle", "pid": 22}}

    def test_the_installed_version_is_stated_once_at_the_top(self):
        out = self.plain(self.board(self.AGENTS, "2.1.292",
                                    {11: "2.1.292", 22: "2.1.292"}))
        self.assertIn("2.1.292 installed", out)
        self.assertEqual(out.count("installed"), 1,
                         "the installed version is stated once, not per row")

    def test_a_session_on_the_target_is_not_stale_though_it_is_behind_installed(self):
        """The whole point of the 2026-10-17 change, and the trap in it.

        The fleet runs the newest SOAKED release, so a correctly rolled session is
        behind `installed` every single day. Measuring staleness against
        `installed` would mark the entire fleet stale permanently -- a column that
        is wrong exactly when the mechanism is working.
        """
        out = self.board(self.AGENTS, "2.1.302", {11: "2.1.301", 22: "2.1.299"},
                         target="2.1.301")
        on_target = [l for l in out.splitlines() if l.strip().startswith("alpha")][0]
        behind = [l for l in out.splitlines() if l.strip().startswith("beta")][0]
        self.assertNotIn("<STALE>", on_target, on_target)
        self.assertIn("<STALE>2.1.299", behind)

    def test_the_header_names_both_numbers(self):
        """They answer different questions and neither stands in for the other.
        Printing only `installed` is how a gate that could never open stayed
        invisible for two days."""
        out = self.board(self.AGENTS, "2.1.302", {11: "2.1.301"}, target="2.1.301")
        head = out.splitlines()[1]
        self.assertIn("2.1.302", head)
        self.assertIn("2.1.301", head)
        self.assertIn("target", head)

    def test_no_target_at_all_is_said_rather_than_left_out(self):
        """The branch nothing covered. When no release has been on disk long
        enough there IS no target, and a header that printed only `installed`
        would read as "nothing to say about versions" -- which is how a gate
        that could never open stayed invisible for two days. `?` is the answer,
        with the reason beside it."""
        out = self.board(self.AGENTS, "2.1.302", {11: "2.1.301"}, target=None)
        head = out.splitlines()[1]
        self.assertIn("target", head)
        self.assertIn("?", head)
        self.assertNotIn("soaked", head,
                         "a release that has merely sat on disk was not exercised; "
                         "the word invites tuning the wait as if it bought evidence")

    def test_a_session_behind_the_installed_binary_is_colored(self):
        out = self.board(self.AGENTS, "2.1.292", {11: "2.1.291", 22: "2.1.292"})
        stale = [l for l in out.splitlines() if l.strip().startswith("alpha")][0]
        fresh = [l for l in out.splitlines() if l.strip().startswith("beta")][0]
        self.assertIn("<STALE>2.1.291", stale)
        self.assertNotIn("<STALE>", fresh)
        self.assertIn("2.1.292", fresh)

    def test_an_unknown_version_is_a_question_mark_and_not_an_alarm(self):
        """Absence is `?`, the board's rule. It is also not colored as stale:
        coloring it would send someone to upgrade a session over a source that
        failed, and the palette's red is reserved for a source that failed."""
        out = self.board(self.AGENTS, "2.1.292", {11: None, 22: "2.1.292"})
        row = [l for l in out.splitlines() if l.strip().startswith("alpha")][0]
        self.assertIn("?", row)
        self.assertNotIn("<STALE>", row)

    def test_an_unreadable_installed_version_colors_nothing_stale(self):
        """If the installed version cannot be read, every comparison is unknown.
        Marking the whole fleet stale on a failed readlink is the same class of
        error as marking it current -- a board acting on a source it did not get."""
        out = self.board(self.AGENTS, None, {11: "2.1.291", 22: "2.1.292"})
        self.assertNotIn("<STALE>", out)
        self.assertIn("? installed", self.plain(out))


PARKED_TOML = BASE_TOML + '''
[parked.old-talk]
uuid  = "aaaaaaaa-1111-4111-8111-111111111111"
since = "2026-09-22"
cwd   = "/home/u/Git/talks/old"

[retired.gone-for-good]
uuid  = "bbbbbbbb-2222-4222-8222-222222222222"
since = "2026-09-01"
cwd   = "/home/u/Git/gone"
'''


class CwdAndParked(unittest.TestCase):
    """A directory column, and the parked sessions under a rule below the table.

    Parked is a DECLARATION -- `[parked.<name>]` in the configuration -- which is
    why it can be shown for a session with no process and no pane. That also makes
    it a different kind of row from everything above the rule, and the two must
    not read as one list whose last entries happen to be quiet.
    """
    def setUp(self):
        self.cfg = FakeConfig(toml=PARKED_TOML)
        self.b = load_tool("fleetboard")
        self.b.C = dict.fromkeys(self.b.C, "")

    def tearDown(self):
        self.cfg.close()

    def board(self, agents, cols=170, show_parked=True):
        """`show_parked=True` by default HERE, because this class is about the
        parked rows themselves. The board counts them instead since 2026-10-21 --
        twelve of them were fourteen lines of a thirty-six-line board, all of it
        durable, while the rows that change sat below the fold."""
        panes = {n: {"win": "1", "winname": "w", "pane": "%1",
                     "quiet": False, "current": False} for n in agents}
        import io, contextlib
        with mock.patch.object(self.b, "panes", lambda: panes), \
             mock.patch.object(self.b, "agents", lambda: agents), \
             mock.patch.object(self.b, "load_cache", lambda: None), \
             mock.patch.object(self.b.shutil, "get_terminal_size",
                               lambda d=None: os.terminal_size((cols, 24))), \
             mock.patch.object(self.b.versions, "installed", lambda *a, **k: "2.1.0"), \
             mock.patch.object(self.b.versions, "of_pid", lambda pid: "2.1.0"):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.b.draw(show_parked=show_parked)
            return buf.getvalue()

    LIVE = {"alpha": {"status": "idle", "pid": 11, "cwd": "/home/u/Git/alpha"}}

    def test_the_cwd_column_shows_each_agents_directory(self):
        out = self.board(self.LIVE)
        # Found, not indexed. This read `splitlines()[2]` and broke the day the
        # time-sensitive lines moved above the table -- an assertion that depends
        # on how many rows happen to precede the one it means.
        self.assertTrue(any("cwd" in l and "session" in l for l in out.splitlines()),
                        "the live table's column header is missing")
        row = next(l for l in out.splitlines() if l.strip().startswith("alpha"))
        self.assertIn("/home/u/Git/alpha", row)

    def test_a_home_directory_is_abbreviated(self):
        with mock.patch.object(self.b, "HOME", "/home/u"):
            out = self.board({"alpha": {"status": "idle", "pid": 11,
                                        "cwd": "/home/u/Git/alpha"}})
        row = next(l for l in out.splitlines() if l.strip().startswith("alpha"))
        self.assertIn("~/Git/alpha", row)

    def test_a_long_path_is_cut_from_the_left(self):
        """Paths are distinctive at the end. Two sessions under one project dir
        agree in the first components and differ in the last, so a right-hand cut
        makes the column widest exactly where it stops telling them apart."""
        got = self.b.short_path("/mnt/storage1/u/research/cyanate-esters", 20)
        self.assertEqual(len(got), 20)
        self.assertTrue(got.endswith("cyanate-esters"), got)
        self.assertTrue(got.startswith("…"), got)

    def test_an_agent_with_no_reported_cwd_is_blank_not_a_question_mark(self):
        """`?` is this board's word for a source that failed, and that has already
        been said in `state` for an agent the listing does not hold. Repeating it
        here would claim a second failure."""
        out = self.board({"alpha": {"status": "idle", "pid": 11}})
        row = next(l for l in out.splitlines() if l.strip().startswith("alpha"))
        # The cwd FIELD, not the whole row: `ctx` and `work` legitimately print
        # `?` here, because no cache was loaded. Asserting over the whole row
        # caught those and said the cwd column was at fault.
        head = next(l for l in out.splitlines() if l.lstrip().startswith("session"))
        start = head.index("cwd")
        self.assertEqual(row[start:start + 42].strip(), "", repr(row))

    def test_parked_survives_another_fleets_panes_being_on_screen(self):
        """The parked ROWS live in the same block as their heading, and that block
        used to be an `elif` on a dim line about panes with no `@fleet` -- so one
        unstamped pane would have taken the whole parked section off the board,
        heading and all, for a reason that had nothing to do with parking.

        Honest about what this proves: by the time the coupling was found the
        branch above it was already unreachable, because strict membership means
        there is no "assumed ours" line left to print. This is a guard against
        putting the coupling back, not a reproduction of a live failure."""
        self.b.foreign[:] = [("stranger", "teaching"), ("nameless", "")]
        out = self.board(self.LIVE)
        self.assertIn("parked (", out)
        self.assertIn("not this fleet (2)", out)
        self.assertIn("nameless@(no @fleet)", out,
                      "an unstamped pane must not render as a fleet named ''")

    def test_parked_sessions_appear_under_a_rule(self):
        out = self.board(self.LIVE)
        lines = out.splitlines()
        rule = next(i for i, l in enumerate(lines) if set(l.strip()) == {"─"})
        head = next(i for i, l in enumerate(lines) if l.strip().startswith("parked ("))
        live = next(i for i, l in enumerate(lines) if l.strip().startswith("alpha"))
        park = next(i for i, l in enumerate(lines) if l.strip().startswith("old-talk"))
        self.assertLess(live, rule, "the rule must come after the live table")
        self.assertLess(rule, head)
        self.assertLess(head, park)
        self.assertIn("/home/u/Git/talks/old", lines[park])
        self.assertIn("2026-09-22", lines[park])

    def test_a_parked_row_claims_no_runtime(self):
        """It has none, and `?` would say it was unknown rather than absent."""
        out = self.board(self.LIVE)
        row = next(l for l in out.splitlines() if l.strip().startswith("old-talk"))
        for word in ("?", "idle", "busy", "2.1.0"):
            self.assertNotIn(word, row, f"{word!r} in {row!r}")
        # A context figure, matched as one. The first version of this looked for
        # the substring "k " and found it in "talks/old" -- a test that fails on
        # the data rather than on the behavior.
        import re as _re
        self.assertIsNone(_re.search(r"\b\d+k\b", row), row)

    def test_a_retired_session_is_not_listed(self):
        """Retired is not coming back; a board is about what might."""
        out = self.board(self.LIVE)
        self.assertNotIn("gone-for-good", out)
        self.assertIn("parked (1)", out)

    def test_a_session_both_running_and_declared_parked_is_flagged(self):
        """Two sources disagreeing. Drawing it in both places without a word would
        let an undeclared unpark look like an ordinary board."""
        out = self.board({"old-talk": {"status": "idle", "pid": 11,
                                       "cwd": "/home/u/Git/talks/old"}})
        self.assertIn("ALSO RUNNING", out)

    def test_an_unreadable_configuration_says_so(self):
        """Not an empty list. `{}` would draw as "nothing is parked", which is the
        board's own rule about a failed source read backwards."""
        with mock.patch.object(self.b.fc, "stopped",
                               mock.Mock(side_effect=OSError("boom"))):
            out = self.board(self.LIVE)
        self.assertIn("could not be read", out)
        self.assertNotIn("parked (", out)


class TheConfigurationIsReReadEachDraw(unittest.TestCase):
    """Parking is a human DECLARATION, and a watched board outlives it.

    `fleetboard --watch` redraws every N seconds for as long as it is left up.
    The configuration was read once, at import, so a session unparked after the
    board started stayed in the parked list for the life of the process. Found
    2026-10-09 on a watcher 21h50m old: `site-repo` had been unparked, was drawn
    correctly in the live table, and was still listed under `parked (10)`.

    **The `ALSO RUNNING` flag fired on it** -- which is the flag for a session
    running while declared parked, a disagreement between two sources. The
    disagreement was real and both sources were the board's: a live reading of
    tmux against a 22-hour-old reading of a file. A check that reports its own
    staleness as the fleet's is worse than no check, because it looks like
    evidence about something else.

    The slow sources here are cached ON PURPOSE and shown with their age. A
    configuration file is neither slow nor observed, so it gets neither treatment.
    """
    def setUp(self):
        self.cfg = FakeConfig(toml=PARKED_TOML)
        self.b = load_tool("fleetboard")
        self.b.C = dict.fromkeys(self.b.C, "")

    def tearDown(self):
        self.cfg.close()

    def draw(self, show_parked=True):
        """Lists the parked rows, because what this class checks is that a session
        parked WHILE a `--watch` board is running shows up on the next draw --
        which is about re-reading the configuration, not about the count."""
        import io, contextlib
        agents = {"old-talk": {"status": "idle", "pid": 11, "cwd": "/home/u/x"}}
        panes = {"old-talk": {"win": "1", "winname": "w", "pane": "%1",
                              "quiet": False, "current": False}}
        with mock.patch.object(self.b, "panes", lambda: panes), \
             mock.patch.object(self.b, "agents", lambda: agents), \
             mock.patch.object(self.b, "load_cache", lambda: None), \
             mock.patch.object(self.b.versions, "installed", lambda *a, **k: "2.1.0"), \
             mock.patch.object(self.b.versions, "of_pid", lambda pid: "2.1.0"):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.b.draw(show_parked=show_parked)
            return buf.getvalue()

    def unpark_everything(self):
        """Rewrite fleet.toml exactly as a human unparking a session would."""
        import textwrap
        path = os.path.join(self.cfg.config, "fleet.toml")
        with open(path, "w") as f:
            f.write(textwrap.dedent(BASE_TOML).format(state=self.cfg.state))

    def test_a_session_unparked_after_the_board_started_leaves_the_list(self):
        first = self.draw()
        self.assertIn("old-talk", first)
        self.assertIn("parked (1)", first)
        self.assertIn("ALSO RUNNING", first)

        self.unpark_everything()
        again = self.draw()
        self.assertNotIn("parked (", again,
                         "the parked list was not re-read from the configuration")
        self.assertNotIn("ALSO RUNNING", again,
                         "the board flagged a disagreement it had created itself")
        self.assertIn("old-talk", again, "it must still be in the live table")

    def test_a_session_parked_after_the_board_started_appears(self):
        """The other direction, which no cache would catch either."""
        self.unpark_everything()
        self.assertNotIn("parked (", self.draw())
        with open(os.path.join(self.cfg.config, "fleet.toml"), "a") as f:
            f.write('\n[parked.late-one]\n'
                    'uuid  = "cccccccc-3333-4333-8333-333333333333"\n'
                    'since = "2026-10-09"\ncwd = "/home/u/late"\n')
        out = self.draw()
        self.assertIn("parked (1)", out)
        self.assertIn("late-one", out)

    def test_a_configuration_broken_mid_edit_does_not_crash_the_watcher(self):
        """Re-reading means reading a file a human may be halfway through saving.
        A watched board must survive that and say so, not exit on a parse error
        and take the screen down with it."""
        with open(os.path.join(self.cfg.config, "fleet.toml"), "w") as f:
            f.write("[parked.broken\nthis is not toml")
        out = self.draw()
        self.assertIn("could not be read", out)
        self.assertIn("old-talk", out, "the live table must still draw")


class TheHeaderNamesTheFleet(unittest.TestCase):
    """Two fleets can share a machine -- which is why `@fleet` exists at all, after
    a second fleet's sessions counted as this one's -- and the header said only
    `FLEET`. An unnamed fleet and a configuration that would not load filter
    identically, so the screen is the only place the difference can appear."""

    def setUp(self):
        self.cfg = FakeConfig()
        self.b = load_tool("fleetboard")
        self.b.C = dict.fromkeys(self.b.C, "")

    def tearDown(self):
        self.cfg.close()

    def toml(self, text):
        with open(os.path.join(self.cfg.config, "fleet.toml"), "w") as f:
            f.write(textwrap.dedent(text).format(state=self.cfg.state))

    def draw(self):
        with mock.patch.object(self.b, "panes", lambda: {}), \
             mock.patch.object(self.b, "agents", lambda: {}), \
             mock.patch.object(self.b, "load_cache", lambda: None), \
             mock.patch.object(self.b.versions, "installed", lambda *a, **k: "2.1.0"):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.b.draw()
            return buf.getvalue()

    def head(self):
        return self.draw().splitlines()[1]

    def test_the_name_is_on_the_top_line(self):
        self.assertIn("testfleet", self.head())

    def test_the_noun_is_not_shouted_beside_it(self):
        """`FLEET abrams` shouted a word true of every row below it and of the
        tool itself, in a header that already runs long enough to wrap a narrow
        pane. A label that is never absent carries no information; bold is what
        says this is the title."""
        self.assertNotIn("FLEET", self.head())
        # The NAME first, with nothing before it. `assertNotIn("fleet ")` is not
        # the check: this fixture's fleet is called `testfleet`, so that passes
        # or fails on the name rather than on the noun.
        self.assertTrue(self.head().strip().startswith("testfleet"), self.head())

    def test_an_unnamed_fleet_says_so_rather_than_leaving_a_gap(self):
        """A bare `FLEET` is what this looked like before the name was added, so
        it reads as a board that does not mention the name rather than as a fleet
        that has none."""
        self.toml("""
            [paths]
            state = "{state}"
            [colors]
            alpha = "green"
            """)
        self.assertIn("(unnamed)", self.head())
        # The noun comes BACK here, because with no name it is the only thing
        # saying what the parenthesis is about.
        self.assertIn("fleet", self.head())

    def test_a_name_that_could_not_be_read_is_not_a_fleet_without_one(self):
        """The two filter identically -- `belongs` gets None either way and
        excludes nothing -- so a board that drew them the same would invite
        "this is the fleet with no name" about a machine that may be running
        somebody else's."""
        self.toml("[fleet\nthis is not toml")
        head = self.head()
        self.assertIn("unreadable", head, head)
        self.assertNotIn("(unnamed)", head, head)

    def test_the_name_is_read_on_the_draw_not_at_import(self):
        """The point of re-reading: a `--watch` board outlives the configuration,
        and a value computed at import looks right for as long as anyone tests it
        in a fresh process. Held still by renaming between two draws of ONE
        already-imported module, which is what `--watch` does."""
        first = self.head()
        self.toml("""
            [fleet]
            name = "renamed"
            [paths]
            state = "{state}"
            [colors]
            alpha = "green"
            """)
        second = self.head()
        self.assertIn("testfleet", first)
        self.assertIn("renamed", second, "the name was frozen at the first draw")
        self.assertNotIn("testfleet", second)

    def test_the_header_and_the_filtering_read_one_name(self):
        """They sit on the same screen and must agree. Two readers of one fact,
        each with its own fallback, is how they would quietly stop agreeing."""
        import inspect
        src = inspect.getsource(self.b.panes)
        self.assertIn("current_fleet()", src)
        self.assertNotIn("fc.fleet_name", src,
                         "panes() reads the name its own way again")


class TheStampCarriesTheDate(unittest.TestCase):
    """A clock alone cannot say whether a watched board is still drawing.

    The board is normally read on a long-lived `--watch` pane, glanced at rather
    than run. `14:22` on such a pane reads as current at 14:22 on any day, so a
    board that stopped redrawing looks exactly like one that just did -- and this
    board has frozen before (f5c7201, where a 22-hour-old read was presented as a
    live fact about the fleet).

    Two things are pinned: the date is in the stamp, and the stamp is taken on the
    draw. The second is the one that matters, and it is the same defect in a new
    place -- a value computed at import looks right for as long as anyone tests it
    in a fresh process.
    """
    def setUp(self):
        self.cfg = FakeConfig()
        self.b = load_tool("fleetboard")
        self.b.C = dict.fromkeys(self.b.C, "")

    def tearDown(self):
        self.cfg.close()

    def draw(self):
        import io, contextlib
        with mock.patch.object(self.b, "panes", lambda: {}), \
             mock.patch.object(self.b, "agents", lambda: {}), \
             mock.patch.object(self.b, "load_cache", lambda: None), \
             mock.patch.object(self.b.versions, "installed", lambda *a, **k: "2.1.0"):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.b.draw()
            return buf.getvalue()

    def test_the_header_carries_the_date(self):
        head = self.draw().splitlines()[1]
        self.assertIn(time.strftime("%Y-%m-%d"), head, head)
        self.assertIn(time.strftime("%H:%M"), head, head)

    def test_the_stamp_is_taken_on_the_draw_not_at_import(self):
        """A board left up overnight must say so. Held still here by moving the
        clock between two draws of ONE already-imported module, which is what a
        `--watch` process does and what no fresh-process test can catch."""
        stamps = iter(["2026-10-13 14:22 EDT", "2026-10-14 14:22 EDT"])
        with mock.patch.object(self.b.time, "strftime",
                               lambda *a, **k: next(stamps)):
            first, second = self.draw(), self.draw()
        self.assertIn("2026-10-13", first)
        self.assertIn("2026-10-14", second,
                      "the stamp was frozen at the value of the first draw")
        self.assertNotIn("2026-10-13", second)


class PendingUpdatesAreASourceLikeAnyOther(unittest.TestCase):
    """A file some other program derives this machine's pending updates into.

    The board reads it and declares nothing, which is the same contract it holds
    for every other source -- a design in which the producer pushes status was
    considered and refused on 2026-10-03. The PATH is configuration, because it
    names a host and this repository may not.

    Every test here is about the same thing: **no failure may render as "up to
    date."** A missing file, an unparseable one, a schema this board has not been
    taught, a check that ran and failed, a check that stopped running -- each is a
    reason the board cannot say what is pending, and a board that answers
    "nothing" because its source went away is worse than one that says it does not
    know. Requested by a peer session 2026-10-19.
    """
    def setUp(self):
        self.cfg = FakeConfig()
        self.b = load_tool("fleetboard")
        self.path = os.path.join(self.cfg.state, "status.json")
        self.addCleanup(self.cfg.close)

    def write(self, doc):
        with open(self.path, "w") as f:
            json.dump(doc, f)
        return self.path

    def read(self, doc=None, stale_hours=36, now=None):
        if doc is not None:
            self.write(doc)
        return self.b.read_updates(self.path, stale_hours, now=now)

    def fresh(self, **kw):
        d = {"schema": 1, "ok": True, "total": 0, "snapshot": "20261017",
             "checked_epoch": time.time() - 3600}
        d.update(kw)
        return d

    # -- the source failing ---------------------------------------------------

    def test_a_missing_file_is_unknown_not_up_to_date(self):
        state, data = self.b.read_updates(self.path, 36)
        self.assertEqual(state, "unknown")
        self.assertIn("cannot read", data["error"])

    def test_an_unparseable_file_is_unknown(self):
        with open(self.path, "w") as f:
            f.write("{not json")
        state, data = self.b.read_updates(self.path, 36)
        self.assertEqual(state, "unknown")
        self.assertIn("not readable JSON", data["error"])

    def test_a_file_that_is_not_an_object_is_unknown(self):
        state, _ = self.read([1, 2, 3])
        self.assertEqual(state, "unknown")

    def test_an_unknown_schema_is_unknown_not_read_anyway(self):
        """A producer this board has not been taught to read. Rendering its
        fields as "nothing pending" is the failure the whole tool is written
        against."""
        state, data = self.read(self.fresh(schema=2, total=0))
        self.assertEqual(state, "unknown")
        self.assertIn("schema 2", data["error"])

    def test_a_missing_schema_key_is_read_as_the_first_one(self):
        """The first producer's own example omits it. Treating absence as a
        mismatch would break the feature on the day it arrives, and absence here
        is a contract rather than a failed read.

        The key is REMOVED explicitly: `fresh()` supplies `schema: 1`, so a
        version of this that just called it asserted nothing and passed with
        absence treated as a mismatch.
        """
        d = self.fresh(total=4)
        d.pop("schema")
        self.assertNotIn("schema", d)
        self.assertEqual(self.read(d)[0], "ok")

    def test_a_check_that_failed_is_not_up_to_date(self):
        state, data = self.read({"schema": 1, "ok": False, "error": "repo unreachable"})
        self.assertEqual(state, "failed")
        self.assertEqual(data["error"], "repo unreachable")

    def test_no_readable_timestamp_is_unknown(self):
        """Without one there is no age, and an age is what separates a current
        answer from one that stopped being produced."""
        d = self.fresh(); d.pop("checked_epoch")
        state, _ = self.read(d)
        self.assertEqual(state, "unknown")

    # -- the check stopping, which is the quiet one ---------------------------

    def test_a_check_older_than_the_window_is_stale(self):
        now = time.time()
        self.assertEqual(self.read(self.fresh(checked_epoch=now - 50 * 3600),
                                   now=now)[0], "stale")
        self.assertEqual(self.read(self.fresh(checked_epoch=now - 2 * 3600),
                                   now=now)[0], "ok")

    def test_stale_is_said_on_the_line_not_left_to_arithmetic(self):
        out = self.draw(self.fresh(total=3, checked_epoch=time.time() - 50 * 3600))
        self.assertIn("STALE", out)

    # -- rendering -------------------------------------------------------------

    def draw(self, doc=None, kernel=("current", {"running": "7.2.11-1-default"}),
             superseded=False, rebooted=False):
        """`superseded` is PINNED for the same reason `kernel` is. Left to the
        host, `snapshot.superseded` reads the real `/etc/os-release` -- and the
        moment a fixture's `target_snapshot` happened to equal this machine's
        actual VERSION_ID, an unrelated test about counts and ages started
        getting the supersession line instead. Which is exactly how it was
        found.

        `rebooted` is PINNED for the third time for the same reason. It reads
        `/proc/stat`, so left to the host every assertion about the reboot marker
        would be decided by how long ago the machine running the suite happened
        to boot: a fixture whose `checked_epoch` is an hour old says "rebooted
        since" on a machine booted ten minutes ago and the opposite on one up for
        a week. Same shape as the two above it, and the third time this file has
        been bitten by a test reading the host instead of its fixture."""
        """`kernel` is PINNED, because the board now reads the running kernel
        live. Left to the host, every assertion about the reboot marker would be
        answered by whichever kernel the test machine happens to have booted:
        green here, and green for the wrong reason on a machine with a pending
        kernel or -- in a container with no `/lib/modules` at all -- on the
        `unknown` branch. That is the same shape as the version-store tests that
        passed in two places and failed in the only one that mattered."""
        import io, contextlib
        if doc is not None:
            self.write(doc)
            with open(os.path.join(self.cfg.config, "fleet.toml"), "a") as f:
                f.write('\n[updates]\nstatus = "%s"\n' % self.path)
        with mock.patch.object(self.b, "panes", lambda: {}), \
             mock.patch.object(self.b, "agents", lambda: {}), \
             mock.patch.object(self.b, "load_cache", lambda: None), \
             mock.patch.object(self.b.kernels, "state", lambda *a, **k: kernel), \
             mock.patch.object(self.b.snapshot, "superseded", lambda d, **k: superseded), \
             mock.patch.object(self.b.snapshot, "rebooted_since", lambda d, **k: rebooted), \
             mock.patch.object(self.b.versions, "installed", lambda *a, **k: "2.1.303"), \
             mock.patch.object(self.b.versions, "target", lambda *a, **k: ("2.1.302", "/v")):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.b.draw()
        return buf.getvalue()

    def test_no_configured_source_prints_nothing_about_updates(self):
        """The one absence here that is not a failure: it was never asked for.
        A board that nagged about updates on a machine with no checker would be
        reporting its own configuration as the machine's state."""
        self.assertNotIn("updates:", self.draw())

    def test_a_reboot_is_flagged_in_the_header(self):
        """It is true NOW and it ends every session on the machine, which makes
        it a fact about the fleet rather than about a package list."""
        out = self.draw(self.fresh(total=5, reboot_needed=True))
        head = out.splitlines()[1]
        self.assertIn("REBOOT NEEDED", head)

    def test_no_reboot_flag_when_none_is_needed(self):
        out = self.draw(self.fresh(total=5, reboot_needed=False))
        self.assertNotIn("REBOOT NEEDED", out)

    # -- the kernel, read live rather than from the daily document --------------

    def test_a_newer_installed_kernel_is_flagged_even_when_the_document_is_calm(self):
        """The gap this closes. The update document is written by a daily timer
        and says `reboot_needed: false`; a `dup` then unpacks a kernel. Measured
        on the machine this was written for: a kernel landed at 08:42 with the
        next check due 06:21 the following morning -- twenty-two hours in which a
        board reading only that document would have said nothing at all."""
        out = self.draw(self.fresh(total=5, reboot_needed=False),
                        kernel=("pending", {"running": "7.2.11-1-default",
                                            "newest": "7.2.14-1-default",
                                            "since": time.time() - 3 * 86400}))
        head = out.splitlines()[1]
        self.assertIn("REBOOT NEEDED", head)
        # Trimmed to the part that differs: the `-1-default` tail is identical and
        # this header already runs long enough to wrap a narrow pane.
        self.assertIn("kernel 7.2.11 -> 7.2.14", head)

    def test_the_header_says_how_long_the_reboot_has_been_owed(self):
        """The owner already knows a reboot is due; the number they decide on is
        how long they have been putting it off. 72h, not an epoch -- `age` takes a
        timestamp and subtracts it from now, so handing it a duration prints the
        wait as half a million hours."""
        out = self.draw(self.fresh(total=5),
                        kernel=("pending", {"running": "a", "newest": "b",
                                            "since": time.time() - 72 * 3600}))
        head = out.splitlines()[1]
        self.assertIn("waiting 72h", head)

    def test_a_pending_kernel_with_no_timestamp_still_flags(self):
        """`since` can be absent when the directory could not be stat'ed. The
        reboot is still owed, and dropping the marker for want of its age would
        withhold the fact to avoid admitting one detail is missing."""
        out = self.draw(self.fresh(total=5),
                        kernel=("pending", {"running": "a", "newest": "b"}))
        self.assertIn("REBOOT NEEDED", out)
        self.assertNotIn("waiting", out)

    def test_a_pending_kernel_flags_with_no_update_source_configured_at_all(self):
        """The reminder does not depend on the producer existing. A machine with no
        update checker configured gets `(None, None)` from `updates()` -- silence by
        choice, not a failure -- and the kernel comparison is read locally, so it
        still answers. This is the property that makes the feature portable to a
        machine that never had the daily timer."""
        out = self.draw(kernel=("pending", {"running": "7.2.11-1-default",
                                            "newest": "7.2.14-1-default",
                                            "since": time.time() - 86400}))
        self.assertNotIn("updates:", out, "no source was configured")
        head = out.splitlines()[1]
        self.assertIn("REBOOT NEEDED", head)
        self.assertIn("kernel 7.2.11 -> 7.2.14", head)

    def test_an_unreadable_kernel_state_is_a_question_mark_not_silence(self):
        """Read live and locally, so failing means something odd about the machine
        itself -- and a silent omission reads exactly like a machine with nothing
        to report. Absence is rendered `?`, never as a pass."""
        out = self.draw(self.fresh(total=5, reboot_needed=False),
                        kernel=("unknown", {"error": "no kernel image found"}))
        head = out.splitlines()[1]
        self.assertIn("kernel: ?", head)
        self.assertNotIn("REBOOT NEEDED", head)

    def test_a_pending_wsl_kernel_names_the_shutdown(self):
        """Under WSL a reboot of the distribution does not load the new kernel,
        so the header says what does."""
        out = self.draw(kernel=("pending", {"running": "9.1.2.1-microsoft-standard-WSL2",
                                            "newest": "9.1.5.1-microsoft-standard-WSL2",
                                            "since": time.time() - 86400,
                                            "wsl": True, "remedy": "wsl --shutdown"}))
        head = out.splitlines()[1]
        self.assertIn("kernel 9.1.2.1 -> 9.1.5.1", head)
        self.assertIn("; wsl --shutdown)", head)

    def test_an_unreadable_wsl_image_says_why(self):
        out = self.draw(kernel=("unknown", {"running": "9.1.2.1-microsoft-standard-WSL2",
                                            "wsl": True, "error": "unreadable"}))
        head = out.splitlines()[1]
        self.assertIn("kernel: ? (WSL kernel image unreadable)", head)

    def test_an_ordinary_unknown_kernel_does_not_blame_wsl(self):
        out = self.draw(kernel=("unknown", {"error": "no kernel image found"}))
        self.assertNotIn("WSL", out)

    def test_a_current_kernel_says_so_rather_than_saying_nothing(self):
        """Found by a reader, not by a test. Cameron checked the board for a
        pending reboot the day after this landed, saw nothing, and could not tell
        "checked, and you are on the newest kernel" from "this board does not
        report kernels" -- so he ran the comparison by hand. A silent pass is
        indistinguishable from an absent feature, which is the doctrine of
        rendering `?` seen from its other side: there the board cannot answer,
        here it can and the answer is good news."""
        out = self.draw(self.fresh(total=5, reboot_needed=False),
                        kernel=("current", {"running": "7.2.11-1-default",
                                            "newest": "7.2.11-1-default"}))
        head = out.splitlines()[1]
        self.assertIn("kernel 7.2.11-1-default", head)
        self.assertNotIn("REBOOT NEEDED", out)

    def test_the_quiet_case_is_not_dressed_as_an_alarm(self):
        """Dim, not red, and no `!`. A board that shouts good news teaches its
        reader to skim the line that will one day carry bad news -- the sibling of
        the permanent-red-line case already in the catalog."""
        out = self.draw(self.fresh(total=5, reboot_needed=False),
                        kernel=("current", {"running": "7.2.11-1-default"}))
        self.assertNotIn("REBOOT", out)
        self.assertNotIn("!", out.splitlines()[1])

    def test_a_failed_check_still_reports_a_reboot(self):
        """The opposite of what this board first did, and the fix came from
        reading the producer rather than trusting the fixture.

        `reboot_needed` is derived OUTSIDE the branch that can fail -- the
        producer computes it from the running kernel and `zypper
        needs-rebooting`, deliberately so that it survives a failed package
        preview. Suppressing it on `ok: false` hid a true, current,
        fleet-ending fact at exactly the moment the other half of the check
        broke. The earlier reasoning -- "a failed check may carry fields from
        its last good run" -- is sound about STALE data and wrong about this
        field, which is fresh every run.
        """
        out = self.draw({"schema": 1, "ok": False, "error": "repo unreachable",
                         "reboot_needed": True,
                         "reboot_reasons": ["core libraries updated"]})
        self.assertIn("REBOOT NEEDED", out)
        self.assertIn("THE CHECK FAILED", out,
                      "the failure must still be reported beside it")

    def test_a_failed_check_with_no_reboot_does_not_invent_one(self):
        out = self.draw({"schema": 1, "ok": False, "error": "repo unreachable",
                         "reboot_needed": False})
        self.assertNotIn("REBOOT NEEDED", out)

    def test_an_unknown_source_withholds_the_reboot_flag(self):
        """The one state that does, and the fixture has to be the one where the
        fields SURVIVE to the renderer.

        An unknown `schema` is rejected before the document is kept, so its
        `reboot_needed` never reaches the header and a test using it passes
        whatever the guard says. The undatable document is the discriminating
        case: well-formed, schema 1, every field present, and no timestamp -- so
        the board holds the whole document at arm's length rather than picking
        the one field it likes out of a source it has just called unknown.
        """
        d = {"schema": 1, "ok": True, "total": 3, "reboot_needed": True}
        self.assertNotIn("checked_epoch", d)
        out = self.draw(d)
        self.assertIn("UNKNOWN", out)
        self.assertNotIn("REBOOT NEEDED", out)

    def test_the_count_and_the_age_are_both_shown(self):
        out = self.draw(self.fresh(total=214, kernel_update=["kernel-default-7.2"],
                                   target_snapshot="20261021"))
        line = [l for l in out.splitlines() if "updates:" in l][0]
        self.assertIn("214 updates", line)
        self.assertIn("kernel", line)
        self.assertIn("20261021", line)
        self.assertIn("ago", line, "a count with no age reads as current")

    def test_nothing_pending_says_so_with_its_snapshot(self):
        line = [l for l in self.draw(self.fresh(total=0)).splitlines()
                if "updates:" in l][0]
        self.assertIn("up to date", line)
        self.assertIn("20261017", line)


class WhatScrollsOffIsWhatDoesNotChange(unittest.TestCase):
    """The ordering rule, after the board's most urgent line spent a day below the
    fold.

    The board was 36 lines; eight of the fleet's seventeen panes are under 40
    rows. Of those 36, fourteen were the parked list -- every entry durable, none
    of it changing between draws -- and three were the footer carrying pending
    updates, the cluster/context stamp and every `!` warning. The largest block
    was sessions that are not running; the smallest was everything time-sensitive,
    and the parked block grew each time a session was parked, pushing the footer
    further down.

    Cameron went looking for a kernel reboot warning on 2026-10-21 and ran the
    comparison by hand rather than find it here. Same family as the permanent red
    line already in the catalog, one step earlier: there a true alarm is read
    past, here it never reaches the reader at all.
    """

    # FIVE parked sessions, not the one the sibling fixture declares. With a
    # single entry the collapse saves nothing and a test of it compares two equal
    # numbers -- which is how the first version of `test_the_board_fits_a_short_pane`
    # passed on a fixture that could not show the behavior it named.
    MANY_PARKED = PARKED_TOML + "".join(
        '\n[parked.%s]\nuuid  = "cccccccc-%04d-4333-8333-333333333333"\n'
        'since = "2026-10-0%d"\ncwd   = "/home/u/Git/%s"\n' % (n, i, i, n)
        for i, n in enumerate(("beta-talk", "gamma-repo", "delta-sweep",
                               "epsilon-notes"), start=1))

    def setUp(self):
        self.cfg = FakeConfig(toml=self.MANY_PARKED)
        self.b = load_tool("fleetboard")
        self.b.C = dict.fromkeys(self.b.C, "")

    def tearDown(self):
        self.cfg.close()

    def board(self, show_parked=False, notes=(), running=True):
        import io, contextlib
        agents = {"alpha": {"status": "idle", "pid": 11, "cwd": "/home/u/a"}}
        if running:
            agents["old-talk"] = {"status": "idle", "pid": 12, "cwd": "/home/u/x"}
        panes = {n: {"win": "1", "winname": "w", "pane": "%1",
                     "quiet": False, "current": False} for n in agents}
        cache = {"at": time.time() - 120, "notes": list(notes)}
        with mock.patch.object(self.b, "panes", lambda: panes), \
             mock.patch.object(self.b, "agents", lambda: agents), \
             mock.patch.object(self.b, "load_cache", lambda: cache), \
             mock.patch.object(self.b.kernels, "state",
                               lambda *a, **k: ("current", {"running": "1.0-1-default"})), \
             mock.patch.object(self.b.versions, "installed", lambda *a, **k: "2.1.0"), \
             mock.patch.object(self.b.versions, "of_pid", lambda pid: "2.1.0"):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.b.draw(show_parked=show_parked)
            return buf.getvalue()

    @staticmethod
    def row_of(out, needle):
        return next(i for i, l in enumerate(out.splitlines()) if needle in l)

    def test_the_cluster_stamp_is_above_the_session_table(self):
        out = self.board()
        self.assertLess(self.row_of(out, "cluster + context"),
                        self.row_of(out, "cwd"))

    def test_a_red_warning_is_above_the_session_table(self):
        """The `!` notes were the LAST thing the board printed, below even the
        stamp. They are the most urgent rows on it."""
        out = self.board(notes=["a job died"])
        self.assertLess(self.row_of(out, "! a job died"),
                        self.row_of(out, "cwd"))

    def test_the_warning_stays_with_the_stamp_that_dates_it(self):
        """Above the table, but not hoisted above its own provenance: each note is
        true as of that moment and no later, and a red line with no age beside it
        invites being read as current when its source stopped hours ago."""
        out = self.board(notes=["a job died"])
        self.assertEqual(self.row_of(out, "! a job died"),
                         self.row_of(out, "cluster + context") + 1)

    def test_parked_is_counted_not_listed(self):
        out = self.board()
        self.assertIn("parked (5)", out)
        self.assertIn("--parked to list", out)
        self.assertNotIn("/home/u/Git/talks/old", out)

    def test_parked_lists_on_request(self):
        out = self.board(show_parked=True)
        self.assertIn("/home/u/Git/talks/old", out)
        self.assertNotIn("--parked to list", out)

    def test_the_collapse_still_shows_a_session_both_parked_and_running(self):
        """The one parked fact that is NOT durable, and so the one the count must
        not swallow. A session declared parked in `fleet.toml` and running at the
        same time means a human's decision and the machine disagree -- which is
        what this board is for. It survives the collapse as its own `!` line."""
        out = self.board()
        self.assertIn("parked and ALSO RUNNING: old-talk", out)

    def test_no_clash_line_when_nothing_clashes(self):
        out = self.board(running=False)
        self.assertIn("parked (5)", out)
        self.assertNotIn("ALSO RUNNING", out)

    def test_the_board_fits_a_short_pane(self):
        """The measurement that started this. Not a fixed budget -- the live
        roster is as long as the fleet is -- but the parked list must no longer
        add a line per parked session to the default draw."""
        short = len(self.board().splitlines())
        listed = len(self.board(show_parked=True).splitlines())
        self.assertEqual(listed - short, 4,
                         "five parked sessions must cost four lines more when "
                         "listed than when counted (the clash line is printed "
                         "either way)")


class AFailedClusterQueryCarriesItsLength(unittest.TestCase):
    """"cluster query failed" is honest and says nothing about duration, so a
    two-minute blip, a two-day maintenance window and a cluster nobody ever
    reached all print the same words. The cluster was down on the morning of
    2026-10-22 and nothing in the fleet could say when it had started."""

    def setUp(self):
        self.cfg = FakeConfig()
        self.b = load_tool("fleetboard")

    def tearDown(self):
        self.cfg.close()

    def notes(self, payload):
        """Just the sentences. The audience of this one note is fixed and is
        asserted on its own below, so every length case need not repeat it."""
        with mock.patch.object(self.b, "run_json", lambda *a, **k: payload):
            return [n["text"] for n in self.b.jobs_and_notes()[2]]

    def levels(self, payload):
        with mock.patch.object(self.b, "run_json", lambda *a, **k: payload):
            return [n["level"] for n in self.b.jobs_and_notes()[2]]

    def test_an_outage_is_an_unknown_and_not_an_alarm(self):
        """Nobody at this keyboard brings a cluster back, and the sentence
        already says what it is: the work column is unknown. Painting it in the
        same red as a thing to go and do is how the red stops meaning
        anything."""
        self.assertEqual(self.levels({"cluster_ok": False,
                                      "cluster_down_for_s": 4800}),
                         [self.b.UNKNOWN])

    def test_the_note_says_how_long(self):
        n = self.notes({"cluster_ok": False, "cluster_down_for_s": 4800})
        self.assertEqual(n, ["cluster query failed for 1h 20m -- live work is "
                             "UNKNOWN, not none"])

    def test_a_long_outage_reads_in_days(self):
        n = self.notes({"cluster_ok": False, "cluster_down_for_s": 200000})
        self.assertIn("2d 7h", n[0])

    def test_no_recorded_duration_says_nothing_rather_than_zero(self):
        """Absence is not zero. A fleet with no recorded good read has not
        observed an outage of no length, and "failed for 0s" would invent one."""
        n = self.notes({"cluster_ok": False, "cluster_down_for_s": None})
        self.assertEqual(n, ["cluster query failed -- live work is UNKNOWN, not none"])

    def test_an_older_fleetwatch_without_the_field_still_renders(self):
        """The board and `fleetwatch` are separately installed scripts, and a
        board reading an older one must not lose the warning over a missing key."""
        n = self.notes({"cluster_ok": False})
        self.assertEqual(n, ["cluster query failed -- live work is UNKNOWN, not none"])

    def test_a_working_cluster_gets_no_such_note(self):
        n = self.notes({"cluster_ok": True, "jobs": [], "cluster_down_for_s": None})
        self.assertNotIn("cluster query failed", " ".join(n))

    def test_the_duration_switches_to_hours_at_one_hour(self):
        """`age` below it is the age of a cached reading, where coarseness is
        right. An outage is read at the moment someone decides whether to care."""
        self.assertEqual(self.b.short_duration(3599), "59m")
        self.assertEqual(self.b.short_duration(3600), "1h 0m")


class ASupersededUpdateCountIsNotNews(unittest.TestCase):
    """The board printed `updates: 47 updates -> 20261021` for nearly seven hours
    after those 47 were installed. The age beside it was honest and the count was
    about a machine that no longer existed."""

    def setUp(self):
        self.cfg = FakeConfig()
        self.b = load_tool("fleetboard")
        self.b.C = dict.fromkeys(self.b.C, "")

    def tearDown(self):
        self.cfg.close()

    def line(self, doc, sup, now_id="20261021"):
        with mock.patch.object(self.b.snapshot, "superseded", lambda d, **k: sup), \
             mock.patch.object(self.b.snapshot, "current", lambda *a, **k: now_id):
            return self.b.updates_line("ok", dict(doc, _age_s=6 * 3600))

    DOC = {"total": 47, "snapshot": "20261020", "target_snapshot": "20261021"}

    def test_a_superseded_document_says_so_instead_of_its_count(self):
        out = self.line(self.DOC, True)
        self.assertIn("SUPERSEDED", out)
        self.assertIn("20261021", out)
        self.assertIn("the check has not re-run", out)

    def test_it_does_not_advertise_the_count_as_pending(self):
        """`47 updates -> 20261021` reads as work to do. That is the whole
        complaint: the line was not wrong about its age, it was wrong about
        what it was describing."""
        out = self.line(self.DOC, True)
        self.assertNotIn("-> 20261021", out)

    def test_a_current_document_is_unchanged(self):
        out = self.line(self.DOC, False)
        self.assertNotIn("SUPERSEDED", out)
        self.assertIn("47 updates", out)

    def test_unknown_leaves_the_line_exactly_as_it_was(self):
        """None means it could not be told. The caller keeps saying what it said
        before rather than guessing in either direction."""
        out = self.line(self.DOC, None)
        self.assertNotIn("SUPERSEDED", out)
        self.assertIn("47 updates", out)

    def test_the_age_is_still_carried(self):
        """Supersession replaces the claim, not the provenance: a reader still
        needs to know how old the thing being dismissed was."""
        self.assertIn("6h", self.line(self.DOC, True))

    def test_one_update_reads_as_one(self):
        out = self.line(dict(self.DOC, total=1), True)
        self.assertIn("1 update was pending", out)


class NoClusterConfigured(unittest.TestCase):
    """A fleet.toml with no `[cluster.<name>]` is a choice, not a failure.

    `fleetwatch` used to crash without one, and the board drew that as `?` in
    the work column of every session -- "could not tell" about a question whose
    answer is known: no cluster, so no cluster work. `fleetwatch` now says so
    itself; the board's part is the stamp, which says why the column is blank."""

    def setUp(self):
        import re
        from tests.support import BASE_TOML
        self.cfg = FakeConfig(toml=re.sub(r"\[cluster\.testcluster\]\n(?:[^\[\n].*\n|\n)*", "",
                                          BASE_TOML))
        self.b = load_tool("fleetboard")
        self.calls = []

    def tearDown(self):
        self.cfg.close()

    # What `fleetwatch --json` says with no cluster configured.
    WATCH = {"cluster_ok": True, "cluster_configured": False, "jobs": [],
             "dead_watchers": [{"session": "alpha", "job": "1"}]}

    def run_json(self, cmd, timeout=120):
        self.calls.append(os.path.basename(cmd[0]))
        return self.WATCH if "fleetwatch" in cmd[0] else None

    def draw(self):
        import io, contextlib
        panes = {"alpha": {"win": "1", "winname": "w", "pane": "%1",
                           "quiet": False, "current": False}}
        with mock.patch.object(self.b, "run_json", self.run_json), \
             mock.patch.object(self.b, "panes", lambda: panes), \
             mock.patch.object(self.b, "agents", lambda: {"alpha": {"name": "alpha"}}), \
             mock.patch.object(self.b.kernels, "state",
                               lambda *a, **k: ("current", {"running": "7.2.11-1-default"})), \
             mock.patch.object(self.b.snapshot, "superseded", lambda d, **k: False), \
             mock.patch.object(self.b.versions, "installed", lambda *a, **k: "2.1.303"), \
             mock.patch.object(self.b.versions, "target", lambda *a, **k: ("2.1.303", "/v")):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.b.draw(refresh=True)
        return buf.getvalue()

    def test_fleetwatch_is_still_asked_and_its_warnings_kept(self):
        """Skipping it would blank the work column just as well, and silently
        drop every warning that needs no cluster -- a dead watcher among them."""
        with mock.patch.object(self.b, "run_json", self.run_json):
            jobs, _watchers, notes = self.b.jobs_and_notes()
        self.assertIn("fleetwatch", self.calls)
        self.assertEqual(jobs, [], "no cluster declared: no work, not None")
        self.assertEqual([(n["text"], n["level"], n["who"]) for n in notes],
                         [("a registered watcher is dead -- its job may be "
                           "running unwatched", self.b.FLEET, "alpha")])

    def test_the_work_column_is_blank_and_the_stamp_says_why(self):
        """The row must be taken from BELOW the heading. `the first line
        containing alpha` is the note line above the table -- `alpha: a
        registered watcher is dead` -- and this test read that line for months.
        It passed because the old fixed columns put `work` past the end of that
        sentence; measuring the columns moved the offset into the middle of the
        word `dead` and the assertion finally looked at something."""
        import re
        out = re.sub(r"\x1b\[[0-9;]*m", "", self.draw())
        lines = out.splitlines()
        head = [i for i, l in enumerate(lines)
                if "session" in l and "work" in l][0]
        col = lines[head].index("work")
        row = [l for l in lines[head + 1:] if "alpha" in l][0]
        self.assertEqual(row[col:].strip(), "", row)
        self.assertIn("no [cluster] configured, so no cluster work", out)
        self.assertNotIn("cluster + context as of", out)

    def test_a_cache_from_before_the_field_keeps_the_old_stamp(self):
        """Written by a board that predates `cluster` in the cache: it says
        nothing about the cluster, so it must not be read as "none configured"."""
        lines = self.b.cache_lines({"at": time.time(), "jobs": None, "notes": []},
                                   refresh=True, auto=False)
        self.assertIn("cluster + context as of", lines[0])

    def test_a_cluster_added_under_watch_is_picked_up(self):
        """Re-read per draw: `--watch` outlives an edit to fleet.toml."""
        self.assertFalse(self.b.cluster_configured())
        with open(os.path.join(self.cfg.config, "fleet.toml"), "a") as f:
            f.write('\n[cluster.testcluster]\nssh_host = "nowhere.invalid"\n'
                    'user = "tester"\njob_id_re = "[0-9]+"\n')
        self.assertTrue(self.b.cluster_configured())


class AConfigEditedMidWatchMustNotEndTheBoard(unittest.TestCase):
    """`cluster_configured` is re-read on every draw so that `--watch` picks up
    an edit — which is exactly when the file is most likely to be half-written.

    `fc.load(required=False)` returns `{}` for a MISSING file but RAISES on a
    malformed one, and the watch loop catches only KeyboardInterrupt. `parked`
    returns None for this reason and `updates` reports that it could not read
    the configuration; this was the third sibling and the one without a guard.
    """

    def setUp(self):
        self.cfg = FakeConfig()
        self.b = load_tool("fleetboard")

    def tearDown(self):
        self.cfg.close()

    def break_config(self):
        with open(os.path.join(self.cfg.config, "fleet.toml"), "w") as f:
            f.write("[cluster.x\nthis = is not ] toml\n")

    def test_a_malformed_config_is_none_not_an_exception(self):
        self.break_config()
        self.assertIsNone(self.b.cluster_configured())

    def test_a_declared_cluster_is_still_true(self):
        self.assertIs(self.b.cluster_configured(), True)

    def test_a_missing_file_is_false_not_unknown(self):
        """A configuration that is not there declares no cluster, which is an
        answer. Only one that cannot be PARSED is unknown."""
        os.unlink(os.path.join(self.cfg.config, "fleet.toml"))
        self.assertIs(self.b.cluster_configured(), False)

    def test_unknown_keeps_the_old_stamp_wording(self):
        """`is False`, not falsy — already written that way, and this pins it:
        None must not claim "no [cluster] configured, so no cluster work"."""
        line = self.b.cache_lines({"at": 0, "cluster": None}, True, False)[0]
        self.assertIn("cluster + context", line)
        self.assertNotIn("no [cluster] configured", line)

    def test_refreshing_the_cache_survives_a_malformed_config(self):
        """The path that actually runs during `--watch`."""
        self.break_config()
        with mock.patch.object(self.b, "jobs_and_notes", lambda: (None, None, [])), \
             mock.patch.object(self.b, "context", lambda: None):
            c = self.b.refresh_cache()
        self.assertIsNone(c["cluster"])


class UndeliveredResultsOnTheBoard(unittest.TestCase):
    """The defect was a result that existed only in a log nobody opens: it sat
    finished and unreported for 7h47m and surfaced because a human asked. So the
    count goes where a human is already looking -- and UNKNOWN has to look
    different from zero, because an unreadable directory would otherwise read as
    "nothing is pending" for ever."""

    def setUp(self):
        self.cfg = FakeConfig(toml=BASE_TOML, briefs=("alpha",))
        self.b = load_tool("fleetboard")

    def tearDown(self):
        self.cfg.close()

    def test_nothing_pending_prints_no_line(self):
        self.assertIsNone(self.b.pending_line())

    def test_a_pending_result_names_the_session_and_the_tool(self):
        from fleet import pending
        pending.write(self.cfg.state, "alpha", "123456", "the result", "why", 4)
        line = self.b.pending_line()
        self.assertIn("1 undelivered result", line)
        self.assertIn("alpha", line)
        self.assertIn("fleetnudge --pending", line)

    def test_an_unreadable_directory_is_unknown_not_quiet(self):
        from fleet import pending
        d = pending.pending_dir(self.cfg.state)
        os.makedirs(d)
        os.chmod(d, 0)
        try:
            line = self.b.pending_line()
        finally:
            os.chmod(d, 0o700)
        if os.geteuid() == 0:
            self.skipTest("root reads an unreadable directory")
        self.assertIsNotNone(line, "an unreadable directory drew no line at all")
        self.assertIn("UNKNOWN", line)

    def test_an_unreadable_file_alone_still_draws_the_line(self):
        """The case the test below could not reach: with no readable record
        beside it, a board that keys on the record count alone falls silent on a
        directory that is entirely unreadable news."""
        from fleet import pending
        os.makedirs(pending.pending_dir(self.cfg.state))
        with open(os.path.join(pending.pending_dir(self.cfg.state), "junk.md"), "w") as f:
            f.write("not a record\n")
        line = self.b.pending_line()
        self.assertIsNotNone(line, "an unreadable record drew no line at all")
        self.assertIn("1 unreadable", line)

    def test_an_unreadable_file_is_not_hidden_by_a_readable_one(self):
        from fleet import pending
        pending.write(self.cfg.state, "alpha", "1", "the result", "why", 4)
        with open(os.path.join(pending.pending_dir(self.cfg.state), "junk.md"), "w") as f:
            f.write("not a record\n")
        line = self.b.pending_line()
        self.assertIn("1 undelivered result", line)
        self.assertIn("1 unreadable", line)


class TheBackupIsASourceLikeAnyOther(unittest.TestCase):
    """A nightly backup nobody sees fail.

    The producer mails its early aborts to a local mailbox nobody reads: between
    May and October 2026 that mailbox collected 18 skips and aborts, and on 15 of
    those nights no archive was made. The board is where a human is already
    looking. Requested by a peer session 2026-10-27.

    The alarm is on the age of the **last archive that actually landed**, and on
    nothing else. Two things follow, and both are tested here.

    An exit code is never read. A good night exits 1 routinely -- "file changed
    while we backed it up" is a warning -- so a board that colored on rc would be
    red most mornings and ignored on the one that mattered.

    And the file describing the latest *attempt* never decides the color. It is
    rewritten whatever became of the run, so letting it speak would put a cheerful
    outcome beside an archive two days old. It supplies the detail line once the
    alarm is already up, and only then.
    """
    TOML = BASE_TOML + '''
[backup]
label = "borg"
last_archive = "{state}/borg/last-archive.json"
last_run = "{state}/borg/last-run.json"
stale_after_h = 26
'''

    def setUp(self):
        self.cfg = FakeConfig(toml=self.TOML)
        self.dir = os.path.join(self.cfg.state, "borg")
        os.makedirs(self.dir, exist_ok=True)
        self.arch = os.path.join(self.dir, "last-archive.json")
        self.run = os.path.join(self.dir, "last-run.json")
        self.b = load_tool("fleetboard")
        # Named colors. The real table is empty off a tty, so `assertNotIn` on an
        # escape code would pass against uncolored output -- the reassuring
        # direction, and on the one assertion here that most needs to bite.
        self.b.C = dict.fromkeys(self.b.C, "")
        self.b.C.update({"red": "<RED>", "dim": "<DIM>", "r": "<->"})
        self.addCleanup(self.cfg.close)

    def write(self, path, doc):
        with open(path, "w") as f:
            json.dump(doc, f)

    def archive(self, hours_ago=2.0, **kw):
        when = datetime.datetime.now().astimezone() - datetime.timedelta(hours=hours_ago)
        d = {"time": when.isoformat(), "archive": "host-2026-10-27T02:30:01",
             "nfiles": 3003147, "deduplicated_bytes": 14396159461,
             "original_bytes": 15201599942524}
        d.update(kw)
        self.write(self.arch, d)
        return d

    # -- the source failing ---------------------------------------------------

    def test_a_missing_file_is_not_a_quiet_morning(self):
        state, data = self.b.read_backup(self.arch, 26)
        self.assertEqual(state, "missing")
        self.assertIn("does not exist", data["error"])

    def test_an_unparseable_file_is_not_a_missing_one(self):
        """Kept apart because the sentence a reader needs differs: never written
        at all, versus written in a shape this board cannot read."""
        with open(self.arch, "w") as f:
            f.write("{not json")
        state, _ = self.b.read_backup(self.arch, 26)
        self.assertEqual(state, "unreadable")

    def test_a_file_with_no_readable_time_is_unreadable(self):
        self.archive(time="the day before yesterday")
        state, data = self.b.read_backup(self.arch, 26)
        self.assertEqual(state, "unreadable")
        self.assertIn("no readable `time`", data["error"])

    def test_a_file_that_is_not_an_object_is_unreadable(self):
        self.write(self.arch, [1, 2, 3])
        self.assertEqual(self.b.read_backup(self.arch, 26)[0], "unreadable")

    # -- the age, which is the whole alarm -------------------------------------

    def test_an_archive_inside_the_window_is_ok(self):
        self.archive(hours_ago=2)
        self.assertEqual(self.b.read_backup(self.arch, 26)[0], "ok")

    def test_an_archive_past_the_window_is_stale(self):
        self.archive(hours_ago=30)
        self.assertEqual(self.b.read_backup(self.arch, 26)[0], "stale")

    def test_the_window_is_the_configured_one(self):
        """26 h and not 24: a slow night -- a new disk, so every inode is new and
        the files cache misses -- lands the archive late, and a window with no
        slack cries wolf the next morning."""
        self.archive(hours_ago=25)
        self.assertEqual(self.b.read_backup(self.arch, 26)[0], "ok")
        self.assertEqual(self.b.read_backup(self.arch, 24)[0], "stale")

    def test_the_offset_in_the_timestamp_is_honored(self):
        """`time` carries an offset and the board runs in local time. Parsing it
        as naive would shift the age by the offset -- four hours here, which is a
        sixth of the window."""
        when = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=2)
        self.write(self.arch, {"time": when.astimezone(
            datetime.timezone(datetime.timedelta(hours=9))).isoformat()})
        state, data = self.b.read_backup(self.arch, 26)
        self.assertEqual(state, "ok")
        self.assertAlmostEqual(data["_age_s"], 7200, delta=90)

    # -- what must NOT decide the color ---------------------------------------

    def test_a_nonzero_rc_on_a_good_night_is_not_an_alarm(self):
        """The producer's own contract: `archive_created` with rc 1 is a success,
        because a file changing mid-backup is a warning borg returns 1 for."""
        self.archive(hours_ago=2)
        self.write(self.run, {"outcome": "archive_created", "backup_rc": "1",
                              "prune_rc": "0", "compact_rc": "0"})
        (state, data, cfg), = self.b.backup()
        self.assertEqual(state, "ok")
        line = self.b.backup_line(state, data, cfg)
        self.assertNotIn("<RED>", line, "red on a successful night")

    def test_a_cheerful_last_run_does_not_rescue_a_stale_archive(self):
        """`last-run.json` describes the latest ATTEMPT. A run that skipped and
        exited cleanly writes a benign outcome while no archive was made."""
        self.archive(hours_ago=40)
        self.write(self.run, {"outcome": "skipped", "reason": "another borg holds the lock"})
        (state, data, cfg), = self.b.backup()
        self.assertEqual(state, "stale")
        line = self.b.backup_line(state, data, cfg)
        self.assertIn("NO ARCHIVE FOR", line)
        self.assertIn("another borg holds the lock", line, "the detail, once red")

    def test_the_rc_fields_are_never_read(self):
        """Checked at the seam rather than by reading the code: a stale archive
        beside an all-zero rc must still be red."""
        self.archive(hours_ago=40)
        self.write(self.run, {"outcome": "archive_created", "backup_rc": "0"})
        self.assertEqual(self.b.backup()[0][0], "stale")

    # -- the line -------------------------------------------------------------

    def test_a_good_night_still_prints(self):
        """A stanza that appears only on a bad morning cannot be told apart from
        one that is not running -- the defect the kernel line already had."""
        self.archive(hours_ago=2)
        line = self.b.backup_line(*self.b.backup()[0])
        self.assertIn("borg:", line)
        self.assertIn("3,003,147 files", line)
        self.assertIn("14.4 GB", line)

    def test_an_unknown_source_says_so_rather_than_nothing(self):
        line = self.b.backup_line(*self.b.backup()[0])
        self.assertIn("UNKNOWN", line)
        self.assertIn("<RED>", line, "red")

    def test_an_unreadable_last_run_does_not_take_the_alarm_with_it(self):
        """The detail is decoration on a line that is already red. If reading it
        could raise, a missed backup would print nothing at all."""
        self.archive(hours_ago=40)
        with open(self.run, "w") as f:
            f.write("{not json")
        line = self.b.backup_line(*self.b.backup()[0])
        self.assertIn("NO ARCHIVE FOR", line)

    def test_no_last_run_configured_is_not_an_error(self):
        self.cfg.close()
        self.cfg = FakeConfig(toml=self.TOML.replace(
            'last_run = "{state}/borg/last-run.json"\n', ""))
        self.dir = os.path.join(self.cfg.state, "borg")
        os.makedirs(self.dir, exist_ok=True)
        self.arch = os.path.join(self.dir, "last-archive.json")
        b = load_tool("fleetboard")
        b.C = dict(self.b.C)
        self.archive(hours_ago=40)
        line = b.backup_line(*b.backup()[0])
        self.assertIn("NO ARCHIVE FOR", line)


class ZeroPointZeroGBWasEverySmallNumber(unittest.TestCase):
    """The backup line's job is "did tonight's run store anything".

    It printed `"%.1f GB"`, so an ordinary 41.6 MB incremental, a 400 KB one,
    and a run that stored NOTHING AT ALL were the same four characters. Measured
    2026-12-14 on the live board: both nightly repos read `0.0 GB` on a clean
    night, beside 2,797,654 files and 13.9 TB of source.

    Nothing was wrong on the night that found it. That is the point -- a silent
    failure would have been printed identically, so there was no morning on
    which this line could have told anybody.
    """
    def setUp(self):
        # Against a THROWAWAY configuration: `fleetboard` reads one at import.
        # Letting it find the real `~/.config/fleet` used to be green here and an
        # error everywhere else; `load_tool` refuses it now (`tests/support.py`).
        self.cfg = FakeConfig()
        self.addCleanup(self.cfg.close)
        self.b = load_tool("fleetboard")

    def test_a_normal_incremental_is_not_zero(self):
        self.assertEqual(self.b.size(41641522), "41.6 MB")

    def test_nothing_stored_is_not_a_normal_incremental(self):
        """The two the old format could not separate, now four characters apart
        in a way a reader cannot miss."""
        self.assertEqual(self.b.size(0), "0 bytes")
        self.assertNotEqual(self.b.size(0), self.b.size(41641522))

    def test_small_is_still_a_number_not_a_rounding(self):
        self.assertEqual(self.b.size(400_000), "400.0 KB")
        self.assertEqual(self.b.size(999), "999 bytes")

    def test_large_scales_up_rather_than_growing_digits(self):
        self.assertEqual(self.b.size(13946634284275), "13.9 TB")
        self.assertEqual(self.b.size(14396159461), "14.4 GB")

    def test_not_a_number_is_none_so_the_caller_can_say_unknown(self):
        for bad in (None, "", "lots", {}):
            self.assertIsNone(self.b.size(bad), bad)

    def test_the_line_says_the_figure_is_NEW_data(self):
        """41.6 MB beside a 13.9 TB source is a healthy incremental. A reader who
        takes it for the archive's size reads a good night as a catastrophe."""
        line = self.b.backup_line("ok", {"archive": "host-1", "nfiles": 2797654,
                                         "deduplicated_bytes": 41641522,
                                         "_age_s": 60.0}, {"label": "borg"})
        self.assertIn("41.6 MB new", line)
        self.assertNotIn("0.0 GB", line)


class AnAbsentFigureIsNotAShorterLine(unittest.TestCase):
    """Both clauses were printed only when truthy.

    So a backup file with no `nfiles` produced a line that was merely shorter --
    and a shorter line reads as a fine line. It also put a count of zero in the
    same place as a count that was never written, which is the one equation this
    board exists to refuse.
    """
    def setUp(self):
        self.cfg = FakeConfig()
        self.addCleanup(self.cfg.close)
        self.b = load_tool("fleetboard")

    def line(self, **d):
        return self.b.backup_line("ok", dict({"archive": "host-1", "_age_s": 60.0}, **d),
                                  {"label": "borg"})

    def test_a_missing_file_count_says_so(self):
        self.assertIn("? files", self.line(deduplicated_bytes=41641522))

    def test_a_missing_size_says_so(self):
        self.assertIn("? new", self.line(nfiles=3))

    def test_an_unusable_file_count_says_so_rather_than_vanishing(self):
        for bad in (None, "many", {}):
            self.assertIn("? files", self.line(nfiles=bad), bad)

    def test_zero_files_is_not_the_same_as_no_field(self):
        self.assertIn("0 files", self.line(nfiles=0))
        self.assertNotIn("?", self.line(nfiles=0, deduplicated_bytes=1))

    def test_it_is_still_one_row(self):
        self.assertEqual(self.line().count("\n"), 0)


class ABackupNobodyConfiguredIsSilence(unittest.TestCase):
    """Absent configuration is the one absence here that is not a failure.

    Same contract as `[updates]`: a fleet that does not track backups is not a
    fleet whose backups are unknown, and inventing a red line on every machine
    that has not configured one would make the stanza worthless where it matters.
    """
    def setUp(self):
        self.cfg = FakeConfig()
        self.b = load_tool("fleetboard")
        self.addCleanup(self.cfg.close)

    def test_nothing_configured_draws_no_line(self):
        self.assertEqual(self.b.backup(), [])
        self.assertEqual([self.b.backup_line(*r) for r in self.b.backup()], [])

    def test_the_config_reader_says_none(self):
        from fleet import config as fc
        self.assertEqual(fc.backup(fc.load()), [])




class TheJsonDocumentIsFactsNotARendering(unittest.TestCase):
    """`--json` exists so something other than a terminal can read this board.

    What it must NOT be is a second opinion. The two views already share one
    derivation; a serializer that rebuilt the inputs its own way would move the
    disagreement up a level instead of removing it, so both come through
    `gather_facts`.

    And every age is a STAMP. A phrase like `7m ago` is computed against the
    clock of whoever reads it, and a document that travels outlives the moment
    its phrasing was true.
    """
    def setUp(self):
        self.cfg = FakeConfig()
        self.b = load_tool("fleetboard")
        # Real codes, not blanks: a colour leaking into the document has to be
        # able to fail this.
        self.b.C.update({"yel": "\x1b[33m", "dim": "\x1b[2m", "r": "\x1b[0m"})
        self.addCleanup(self.cfg.close)

    AGENTS = {"alpha": {"status": "idle", "pid": 11, "cwd": "/home/u/a",
                        "sessionId": "u-a"},
              "beta": {"status": "busy", "pid": 12, "cwd": "/home/u/b",
                       "sessionId": "u-b"}}

    def doc(self, cache=None, parked=None, agents=None):
        agents = self.AGENTS if agents is None else agents
        panes = {n: {"win": "1", "winname": "w", "pane": "%1",
                     "quiet": False, "current": False} for n in agents}
        with mock.patch.object(self.b, "panes", lambda: panes), \
             mock.patch.object(self.b, "agents", lambda: agents), \
             mock.patch.object(self.b, "load_cache", lambda: cache), \
             mock.patch.object(self.b, "refresh_cache", lambda: cache or {"at": 1.0}), \
             mock.patch.object(self.b, "parked", lambda: parked), \
             mock.patch.object(self.b, "backup", lambda: []), \
             mock.patch.object(self.b, "last_activity", lambda cwd, sid: 10.0), \
             mock.patch.object(self.b.versions, "installed", lambda *a, **k: "2.0.0"), \
             mock.patch.object(self.b.versions, "target",
                               lambda *a, **k: ("2.0.0", "/v/2.0.0")), \
             mock.patch.object(self.b.versions, "of_pid", lambda pid: "2.0.0"):
            return self.b.board_json()

    FULL = {"at": 100.0, "jobs": [], "watchers": [], "ctx": {"alpha": 21},
            "notes": []}

    def test_it_carries_no_escape_codes(self):
        """The palette is live in this test, so a rendering key reaching the
        document shows up here rather than on somebody's screen."""
        raw = json.dumps(self.doc(cache=self.FULL))
        self.assertNotIn("\u001b", raw)
        self.assertNotIn("\x1b", raw)

    def test_the_colour_keys_are_dropped_not_emitted(self):
        for sess in self.doc(cache=self.FULL)["sessions"]:
            self.assertNotIn("state_color", sess)
            self.assertNotIn("ver_color", sess)

    def test_an_unread_context_is_null_and_not_zero(self):
        """`beta` has no entry in the cache. A context that was not read is not
        an empty one, and a chart drawn from 0 would show a session that had
        just been compacted."""
        by = {s["name"]: s for s in self.doc(cache=self.FULL)["sessions"]}
        self.assertEqual((by["alpha"]["ctx"], by["alpha"]["ctx_k"]), ("21k", 21))
        self.assertEqual((by["beta"]["ctx"], by["beta"]["ctx_k"]), ("?", None))

    def test_the_number_and_its_rendering_come_from_one_place(self):
        """`ctx_k` is the source and `ctx` is how the board says it. A consumer
        parsing the `k` back off the string would be the second derivation."""
        for sess in self.doc(cache=self.FULL)["sessions"]:
            if sess["ctx_k"] is None:
                self.assertEqual(sess["ctx"], "?")
            else:
                self.assertEqual(sess["ctx"], "%dk" % sess["ctx_k"])

    def test_work_is_unknown_when_the_cache_predates_watchers(self):
        """The schema-skew rule, carried into the document: a field that was
        never written must not read as one written false."""
        old = dict(self.FULL)
        del old["watchers"]
        doc = self.doc(cache=old)
        self.assertFalse(doc["cache"]["work_known"])
        self.assertEqual({s["work"] for s in doc["sessions"]}, {"?"})

    def test_both_stamps_are_present_and_mean_different_things(self):
        """A fresh document can carry an hour-old context size, and nothing in
        the figure itself says so."""
        doc = self.doc(cache=self.FULL)
        self.assertEqual(doc["cache"]["at"], 100.0)
        self.assertGreater(doc["generated"], doc["cache"]["at"])
        self.assertAlmostEqual(doc["cache"]["age_s"],
                               doc["generated"] - 100.0, places=3)

    def test_no_age_is_written_as_a_phrase(self):
        """`7m ago` is true only against the clock that wrote it."""
        raw = json.dumps(self.doc(cache=self.FULL))
        self.assertNotIn(" ago", raw)

    def test_unreadable_parked_is_null_and_none_parked_is_empty(self):
        """Flattening those together would report configuration this could not
        read as a fleet with nothing parked."""
        self.assertIsNone(self.doc(cache=self.FULL, parked=None)["parked"])
        self.assertEqual(self.doc(cache=self.FULL, parked={})["parked"], [])

    def test_the_document_and_the_board_agree_on_every_session(self):
        """The guard that matters: one derivation, checked at the seam rather
        than by reading the code."""
        doc = self.doc(cache=self.FULL)
        agents = self.AGENTS
        panes = {n: {"win": "1", "winname": "w", "pane": "%1",
                     "quiet": False, "current": False} for n in agents}
        facts = self.b.gather_facts(panes, agents, self.FULL, "2.0.0")
        self.assertEqual([s["name"] for s in doc["sessions"]],
                         [f["name"] for f in facts])
        for s, f in zip(doc["sessions"], facts):
            for k in ("win", "state", "ctx", "ctx_k", "work", "cwd"):
                self.assertEqual(s[k], f[k], k)


class TheJsonFlagRefusesWhatItCannotMean(unittest.TestCase):
    """A flag accepted and quietly dropped is how a caller comes to believe it
    did something."""
    def setUp(self):
        self.cfg = FakeConfig()
        self.b = load_tool("fleetboard")
        self.addCleanup(self.cfg.close)

    def run_main(self, *argv):
        import sys
        err = io.StringIO()
        with mock.patch.object(sys, "argv", ["fleetboard", *argv]), \
             contextlib.redirect_stderr(err):
            with self.assertRaises(SystemExit) as e:
                self.b.main()
        return e.exception.code, err.getvalue()

    def test_json_with_a_view_is_refused(self):
        code, err = self.run_main("--json", "--compact")
        self.assertEqual(code, 2)
        self.assertIn("--view", err)

    def test_json_with_watch_is_refused(self):
        code, err = self.run_main("--json", "--watch")
        self.assertEqual(code, 2)
        self.assertIn("--watch", err)

    def test_json_with_parked_is_refused(self):
        code, _ = self.run_main("--json", "--parked")
        self.assertEqual(code, 2)


class ABoardMustKnowItIsTheOldThingInTheRoom(unittest.TestCase):
    """`--watch` re-reads the configuration every draw and never re-reads itself.

    On 2026-12-08 a board launched before `[[backup]]` was understood drew
    `could not read [backup] ('list' object has no attribute 'get')`. That reads
    as a fault in the producer, so two sessions went looking at the backup data,
    which was correct throughout. The board was the stale thing and nothing on
    the screen said so.

    The check is the version in THIS PROCESS against the version in the tree it
    was loaded from -- not file mtimes, which move on every edit and would mark
    the board permanently stale while anyone works on the repository.
    """
    def setUp(self):
        self.cfg = FakeConfig()
        self.b = load_tool("fleetboard")
        self.b.C = dict.fromkeys(self.b.C, "")
        self.b.C.update({"yel": "<YEL>", "dim": "<DIM>", "r": "<->"})
        self.addCleanup(self.cfg.close)

    def test_a_current_board_says_nothing(self):
        """Silence is the normal case and must stay silent, or the line is noise
        on every draw and read past on the one that matters."""
        with mock.patch.object(self.b, "version_on_disk",
                               lambda: (self.b.RUNNING_VERSION, None)):
            self.assertIsNone(self.b.stale_board_line())

    def test_an_older_process_names_both_versions_and_the_cure(self):
        with mock.patch.object(self.b, "version_on_disk", lambda: ("9.9.9", None)):
            line = self.b.stale_board_line()
        self.assertIn(self.b.RUNNING_VERSION, line)
        self.assertIn("9.9.9", line)
        self.assertIn("restart this pane", line)
        self.assertIn("<YEL>", line)

    def test_it_claims_the_errors_below_it(self):
        """The whole defect was a reader attributing a stale-code error to the
        data. The line has to say that is possible, not merely that a restart is
        available."""
        with mock.patch.object(self.b, "version_on_disk", lambda: ("9.9.9", None)):
            line = self.b.stale_board_line()
        self.assertIn("below", line)
        self.assertIn("not the data", line)

    def test_a_version_it_cannot_read_is_said_not_skipped(self):
        """Absence is this board's `?`, including about itself: one that could
        not check its own age must not look like one that checked and was
        current. Reachable -- the deploy worktree moves under a running board."""
        with mock.patch.object(self.b, "version_on_disk",
                               lambda: (None, "no such file or directory")):
            line = self.b.stale_board_line()
        self.assertIsNotNone(line)
        self.assertIn("cannot read its own version", line)
        self.assertIn("no such file or directory", line)

    def test_the_reason_is_held_to_one_line(self):
        """Same contract as every other foreign string on this board: what the
        source says is evidence, how much room it gets is the board's."""
        with mock.patch.object(self.b, "version_on_disk",
                               lambda: (None, "boom\n" + "x" * 400)):
            line = self.b.stale_board_line()
        self.assertEqual(len(line.splitlines()), 1)

    def test_the_real_reader_agrees_with_the_running_process(self):
        """Unmocked, against the working tree: the board is loaded from it, so
        the two must match and the live board must be quiet."""
        disk, why = self.b.version_on_disk()
        self.assertIsNone(why)
        self.assertEqual(disk, self.b.RUNNING_VERSION)
        self.assertIsNone(self.b.stale_board_line())

    def test_the_line_reaches_the_drawn_board(self):
        """Through `draw`, because a marker that is computed and not wired is
        the same as no marker."""
        agents = {"alpha": {"status": "idle", "pid": 11, "cwd": "alpha",
                            "sessionId": "u-a"}}
        panes = {"alpha": {"win": "1", "winname": "w", "pane": "%1",
                           "quiet": False, "current": False}}
        with mock.patch.object(self.b, "version_on_disk", lambda: ("9.9.9", None)), \
             mock.patch.object(self.b, "panes", lambda: panes), \
             mock.patch.object(self.b, "agents", lambda: agents), \
             mock.patch.object(self.b, "load_cache", lambda: None), \
             mock.patch.object(self.b, "last_activity", lambda cwd, sid: 10.0), \
             mock.patch.object(self.b, "terminal", lambda: (120, 40, True)), \
             mock.patch.object(self.b.versions, "installed", lambda *a, **k: "2.0.0"), \
             mock.patch.object(self.b.versions, "target",
                               lambda *a, **k: ("2.0.0", "/v/2.0.0")), \
             mock.patch.object(self.b.versions, "of_pid", lambda pid: "2.0.0"):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.b.draw(view="full")
            out = buf.getvalue()
        self.assertIn("restart this pane", out)


class TwoReposFailIndependently(unittest.TestCase):
    """A second backup repo is a second line, not a second opinion.

    This machine gained an off-machine copy on a network share on 2026-12-03,
    running nightly beside the local repo and writing the same two files under a
    `share-` prefix. The two can fail apart: the share is reached over a network
    the local disk does not need, and the local disk fills on a night the share
    is fine.

    So the rule is one line each. A single collapsed verdict would be right about
    "something is wrong" and useless about WHICH repo stopped -- and which repo
    stopped is the entire question on the morning anybody reads this line slowly.
    """
    TOML = BASE_TOML + '''
[[backup]]
label = "borg"
last_archive = "{state}/borg/last-archive.json"
last_run = "{state}/borg/last-run.json"
stale_after_h = 26

[[backup]]
label = "borg-share"
last_archive = "{state}/borg/share-last-archive.json"
last_run = "{state}/borg/share-last-run.json"
stale_after_h = 26
'''

    def setUp(self):
        self.cfg = FakeConfig(toml=self.TOML)
        self.dir = os.path.join(self.cfg.state, "borg")
        os.makedirs(self.dir, exist_ok=True)
        self.b = load_tool("fleetboard")
        self.b.C = dict.fromkeys(self.b.C, "")
        self.b.C.update({"red": "<RED>", "dim": "<DIM>", "r": "<->"})
        self.addCleanup(self.cfg.close)

    def archive(self, name, hours_ago):
        when = datetime.datetime.now().astimezone() - datetime.timedelta(hours=hours_ago)
        with open(os.path.join(self.dir, name), "w") as f:
            json.dump({"time": when.isoformat(), "archive": "host-2026-12-03T02:30:00",
                       "nfiles": 2769049, "deduplicated_bytes": 634309916}, f)

    def lines(self):
        return [ln for ln in (self.b.backup_line(*r) for r in self.b.backup()) if ln]

    def test_each_configured_repo_gets_its_own_row(self):
        self.archive("last-archive.json", 2)
        self.archive("share-last-archive.json", 2)
        self.assertEqual([r[2]["label"] for r in self.b.backup()],
                         ["borg", "borg-share"], "configuration order")

    def test_one_stale_repo_does_not_drag_the_other_red(self):
        """The guard that matters. A board reporting the worse of the two would
        say the backups are broken on a night when the local repo did exactly
        what it was asked to."""
        self.archive("last-archive.json", 2)
        self.archive("share-last-archive.json", 40)
        lines = self.lines()
        self.assertEqual(len(lines), 2)
        good = [l for l in lines if "<RED>" not in l]
        bad = [l for l in lines if "<RED>" in l]
        self.assertEqual(len(good), 1)
        self.assertEqual(len(bad), 1)
        self.assertIn("borg:", good[0])
        self.assertIn("borg-share: NO ARCHIVE FOR", bad[0])

    def test_a_healthy_repo_still_prints_beside_a_broken_one(self):
        """Same reason the single line prints when it is fine: a row that shows
        up only on a bad morning cannot be told from a row that stopped."""
        self.archive("last-archive.json", 40)
        self.archive("share-last-archive.json", 2)
        lines = self.lines()
        self.assertIn("borg: NO ARCHIVE FOR", lines[0])
        self.assertIn("borg-share:", lines[1])
        self.assertNotIn("<RED>", lines[1])

    def test_a_repo_whose_file_is_missing_is_unknown_not_absent(self):
        """One source failing must not take the other line with it, and must not
        read as a machine that configured nothing."""
        self.archive("last-archive.json", 2)
        lines = self.lines()
        self.assertEqual(len(lines), 2)
        self.assertIn("borg-share: UNKNOWN", lines[1])


    def test_both_rows_reach_the_drawn_board(self):
        """Through `draw`, because the rows being right is not the same as them
        being WIRED: the call site renders ONE line per row and used to render
        exactly one, so a loop that kept the last would still pass every
        assertion above."""
        self.archive("last-archive.json", 2)
        self.archive("share-last-archive.json", 40)
        agents = {"alpha": {"status": "idle", "pid": 11, "cwd": "alpha",
                            "sessionId": "u-a"}}
        panes = {"alpha": {"win": "1", "winname": "w", "pane": "%1",
                           "quiet": False, "current": False}}
        with mock.patch.object(self.b, "panes", lambda: panes), \
             mock.patch.object(self.b, "agents", lambda: agents), \
             mock.patch.object(self.b, "load_cache", lambda: None), \
             mock.patch.object(self.b, "last_activity", lambda cwd, sid: 10.0), \
             mock.patch.object(self.b, "terminal", lambda: (120, 40, True)), \
             mock.patch.object(self.b.versions, "installed", lambda *a, **k: "2.0.0"), \
             mock.patch.object(self.b.versions, "target",
                               lambda *a, **k: ("2.0.0", "/v/2.0.0")), \
             mock.patch.object(self.b.versions, "of_pid", lambda pid: "2.0.0"):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.b.draw(view="full")
            out = buf.getvalue()
        self.assertIn("borg:", out)
        self.assertIn("borg-share: NO ARCHIVE FOR", out)


class OneBackupTableKeepsWorking(unittest.TestCase):
    """`[backup]` and `[[backup]]` are one key with two spellings.

    The array arrived when a second repo did, and an entry that had been correct
    since October must not have to be rewritten to stay correct. TOML forbids
    mixing the two forms in one file, so the parser settles any ambiguity before
    this reader sees it.
    """
    TOML = BASE_TOML + '''
[backup]
label = "borg"
last_archive = "{state}/borg/last-archive.json"
'''

    def test_a_single_table_reads_as_a_list_of_one(self):
        cfg = FakeConfig(toml=self.TOML)
        self.addCleanup(cfg.close)
        from fleet import config as fc
        rows = fc.backup(fc.load())
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["label"], "borg")
        self.assertEqual(rows[0]["stale_after_h"], 26.0)


class AForeignStringIsNotTrustedToBeOneLine(unittest.TestCase):
    """What a status file says is evidence; how much room it gets is the board's.

    The update checker ran `zypper dup --dry-run` into a dependency conflict,
    which asks an interactive question. It could not answer, so it stored what it
    had read -- a truncated XML prompt with five `<option .../>` elements on their
    own lines -- in its `error` field. All of that was correct behavior. The board
    then interpolated the field into one row and printed it, and six lines of
    markup landed between the header and the session table, pushing the top of a
    `--watch` off the screen (2026-11-01).

    The producer was not at fault and fixing it there would not have been a fix:
    every string on this board comes from a file written by a program that does
    not know it is being read onto a fixed-shape screen, and the next one will be
    a different program. The rule belongs at the draw.

    Three things a foreign string must not be able to do, and all three are
    tested on every site that prints one:

      * make a second row (a newline, a carriage return, a tab),
      * drive the terminal (an escape sequence -- an unstripped one recolors
        every line after it, so the board's own red becomes something the source
        can switch off),
      * take the whole screen (no length at all is a length).

    And the one thing it must not be able to do by being empty: a label with
    nothing after it reads as a source with nothing wrong, which is the outcome
    every check on this board exists to prevent.
    """
    # The real field, shortened, with the host and the package names out of it.
    # The shape is what matters: a sentence, then markup on its own lines.
    NOISY = ('RuntimeError: zypper dup --dry-run rc=4: text>\n'
             '<option value="1" desc="Choose solution 1"/>\n'
             '<option value="2" desc="Choose solution 2"/>\n'
             '<option default="1" value="c" desc="Choose no solution and cancel."/>\n'
             '</prompt>\n</stream>')

    TOML = BASE_TOML + '''
[backup]
label = "borg"
last_archive = "{state}/borg/last-archive.json"
last_run = "{state}/borg/last-run.json"
stale_after_h = 26
'''

    def setUp(self):
        self.cfg = FakeConfig(toml=self.TOML)
        self.dir = os.path.join(self.cfg.state, "borg")
        os.makedirs(self.dir, exist_ok=True)
        self.b = load_tool("fleetboard")
        self.b.C = dict.fromkeys(self.b.C, "")
        self.b.C.update({"red": "<RED>", "dim": "<DIM>", "r": "<->"})
        # Pin the width. `get_terminal_size` reads COLUMNS before it asks the
        # kernel, so this decides the truncation point in CI and on a developer's
        # terminal alike -- without it the length assertions below would pass or
        # fail on the size of the window the suite happened to run in.
        self.width(100)
        self.addCleanup(self.cfg.close)

    def width(self, n):
        patch = mock.patch.dict(os.environ, {"COLUMNS": str(n), "LINES": "24"})
        patch.start()
        self.addCleanup(patch.stop)

    def backup_cfg(self, **kw):
        d = {"label": "borg", "stale_after_h": 26,
             "last_run": os.path.join(self.dir, "last-run.json")}
        d.update(kw)
        return d

    @staticmethod
    def plain(text):
        """The row without its color markers -- the width a reader sees."""
        import re as _re
        return _re.sub(r"<[A-Za-z>-]*>", "", text)

    # -- the helper itself ----------------------------------------------------

    def test_a_newline_cannot_make_a_second_row(self):
        self.assertEqual(self.b.oneline("one\ntwo\r\nthree"), "one two three")

    def test_a_tab_and_a_null_are_not_printed_either(self):
        """Not only the newline. A tab re-columns the row it lands in and a NUL
        is rendered by nothing twice the same way; neither is text."""
        self.assertEqual(self.b.oneline("a\tb\x00c"), "a b c")

    def test_an_escape_sequence_does_not_survive(self):
        """The whole sequence, not just the ESC. Stripping the introducer alone
        would leave `[31m` sitting in the sentence as literal text."""
        got = self.b.oneline("\x1b[31mred\x1b[0m and \x1b]0;title\x07done")
        self.assertEqual(got, "red and done")
        self.assertNotIn("[31m", got)
        self.assertNotIn("\x1b", got)

    def test_a_string_with_no_length_limit_of_its_own_gets_one(self):
        got = self.b.oneline("x" * 500, head="  updates: ")
        self.assertLessEqual(len(got), 100)
        self.assertTrue(got.endswith("…"), got[-20:])

    def test_the_head_is_counted_against_the_width(self):
        """`head` is the visible text the caller prints in front of it, so a
        longer label must leave the evidence less room, not overflow the row."""
        short = self.b.oneline("x" * 500, head="  a: ")
        long = self.b.oneline("x" * 500, head="  a much longer label here: ")
        self.assertLess(len(long), len(short))

    def test_whitespace_only_comes_back_empty_so_the_fallback_fires(self):
        for s in ("", "   ", "\n\n", "\x1b[0m", None):
            self.assertEqual(self.b.oneline(s), "", repr(s))

    def test_a_string_that_already_fits_is_untouched(self):
        self.assertEqual(self.b.oneline("47 updates pending"), "47 updates pending")

    # -- the sites that print one ---------------------------------------------

    def test_a_failed_update_check_is_one_row(self):
        line = self.b.updates_line("failed", {"error": self.NOISY})
        self.assertEqual(line.count("\n"), 0, "the board grew a row:\n" + line)
        self.assertIn("zypper dup --dry-run rc=4", line, "the signal survived")
        # Bounded, not sanitized. Markup inside the width is left alone: the
        # board does not read a foreign string well enough to decide which of it
        # is noise, and a renderer that edited the evidence would be the worse
        # bug. Cutting it at the width is a claim this code can actually make.
        self.assertLessEqual(len(self.plain(line)), 100, line)

    def test_an_unknown_update_check_is_one_row(self):
        line = self.b.updates_line("unknown", {"error": self.NOISY})
        self.assertEqual(line.count("\n"), 0, "the board grew a row:\n" + line)

    def test_a_failed_check_with_a_blank_reason_still_says_something(self):
        line = self.b.updates_line("failed", {"error": "\n\n"})
        self.assertIn("no reason given", line)

    def test_a_backup_error_is_one_row(self):
        line = self.b.backup_line("unreadable", {"error": self.NOISY},
                                  self.backup_cfg())
        self.assertEqual(line.count("\n"), 0, "the board grew a row:\n" + line)

    def test_an_archive_name_is_one_row_on_a_good_night_too(self):
        """The quiet path prints a foreign string as much as the loud one does,
        and it is the path nobody looks at."""
        line = self.b.backup_line("ok", {"archive": "host\n<script>", "nfiles": 3,
                                         "_age_s": 60.0}, self.backup_cfg())
        self.assertEqual(line.count("\n"), 0, "the board grew a row:\n" + line)

    def test_the_last_run_reason_is_one_row(self):
        with open(os.path.join(self.dir, "last-run.json"), "w") as f:
            json.dump({"outcome": "aborted\nx", "reason": self.NOISY}, f)
        line = self.b.backup_line("stale", {"archive": "host-1", "_age_s": 3600 * 30},
                                  self.backup_cfg())
        self.assertEqual(line.count("\n"), 0, "the board grew a row:\n" + line)

    def test_a_source_cannot_switch_off_the_boards_own_color(self):
        """The reset at the end of the row is the board's. A source that could
        emit its own would leave every line below it wearing this one's color."""
        line = self.b.updates_line("failed", {"error": "bad \x1b[0m\x1b[32m"})
        self.assertTrue(line.endswith("<->"), repr(line[-12:]))
        self.assertNotIn("\x1b", line)

    def test_a_warnings_text_is_one_row(self):
        """A note is built by the board out of another tool's JSON. Being one of
        ours is not evidence about shape: `fleetwatch` reads registration files
        that anything with the state directory can write."""
        line = self.b.note_line({"text": self.NOISY, "level": self.b.FLEET,
                                 "who": "alpha"})
        self.assertEqual(line.count("\n"), 0, "the board grew a row:\n" + line)
        self.assertLessEqual(len(self.plain(line)), 100, line)

    def test_a_warnings_session_name_is_one_row(self):
        line = self.b.note_line({"text": "job 9 ended TIMEOUT",
                                 "level": self.b.FLEET, "who": "alpha\nEVIL"})
        self.assertEqual(line.count("\n"), 0, "the board grew a row:\n" + line)
        self.assertIn("alpha EVIL", line)

    def test_a_warning_cannot_switch_off_the_boards_own_color(self):
        line = self.b.note_line({"text": "bad \x1b[0m\x1b[32m", "level": self.b.MINE})
        self.assertTrue(line.endswith("<->"), repr(line[-12:]))
        self.assertNotIn("\x1b", line)

    # -- and not before the draw ----------------------------------------------

    def test_the_reader_keeps_what_the_file_actually_said(self):
        """Flattening is the board's business, not the reader's. `read_updates`
        answers for the file, and a later caller of it -- a `--json` that does
        not exist yet, a test, a different renderer -- must get the real text
        rather than one cut to the width of today's terminal."""
        path = os.path.join(self.cfg.state, "status.json")
        with open(path, "w") as f:
            json.dump({"schema": 1, "ok": False, "error": self.NOISY}, f)
        state, data = self.b.read_updates(path, 36)
        self.assertEqual(state, "failed")
        self.assertEqual(data["error"], self.NOISY)

    def test_a_session_name_on_the_mail_line_is_one_row(self):
        """It arrives in the `to` field of a message another person's fleet
        wrote. The address is checked before delivery, so a name with a newline
        in it should not be in the record -- but "should not be there" is what
        every other field on this board was assumed to be too, and the rule is
        that the board decides the shape of what it prints."""
        got = self.b.stuck_clause([{"what": "not delivered", "why": "",
                                    "session": "beta\nEVIL", "sender": None}])
        self.assertNotIn("\n", got)
        self.assertIn("beta EVIL", got)

    def test_a_sender_on_the_mail_line_is_one_row(self):
        got = self.b.mail_line("ok", {"fetch": "ok", "fetch_info": {"age_s": 60},
                                      "stuck": [], "received": 1,
                                      "last_at": time.time() - 60, "last_age_s": 60,
                                      "last_from": "south/coord\nand more"})
        self.assertNotIn("\n", got)

    def test_an_escape_sequence_in_a_mail_reason_does_not_survive(self):
        """The board's own red must not be a thing another fleet can switch
        off, and this is the one source on the board whose text was written by
        somebody else's machine."""
        got = self.b.mail_line("unknown", {"why": "\x1b[32m" + "x" * 500})
        self.assertNotIn("\x1b", got)
        self.assertLessEqual(len(self.plain(got)), 100)

    def test_an_unreadable_mail_source_with_no_reason_still_says_something(self):
        got = self.b.mail_line("unknown", {"why": "   "})
        self.assertIn("no reason given", got)


class AnAlarmNothingCanClearIsHowATrueOneGetsMissed(unittest.TestCase):
    """The header demanded a reboot of a machine that had just had one.

    The 06:15 check on 2026-11-05 recorded ``reboot_needed: true`` with both of
    its reasons -- kernel 7.3.0 running against 7.3.1 installed, and
    ``needs-rebooting`` reporting updated core libraries. The machine was
    rebooted at 09:01 onto 7.3.1. The board went on printing REBOOT NEEDED
    beside the clock, and would have until the next morning's check, because it
    read that field and the file had no way to notice what had happened to it.

    The board already read the KERNEL half live, for the mirror-image case: a
    kernel unpacked hours after the document was written, which a document-only
    board would not mention for up to a day. This is the same fact from the
    other side, and the block that fixed the first one carried a comment saying
    so -- "it is also the direction a stale document gets WRONG in the
    reassuring sense once the reboot happens" -- while going on to trust the
    field anyway.

    **The direction matters more than the nuisance.** A reboot demanded of a
    machine that has had one is not merely wrong, it teaches the reader that the
    marker means nothing; the next one, which is true, is read as the same
    leftover. So the rule here is narrow and fails toward the alarm: only a boot
    PROVEN later than the document retires its claim, and anything unreadable --
    the timestamp, the boot clock -- leaves the alarm standing.
    """
    def setUp(self):
        self.cfg = FakeConfig()
        self.b = load_tool("fleetboard")
        self.addCleanup(self.cfg.close)

    def doc(self, **kw):
        d = {"schema": 1, "ok": True, "total": 3, "snapshot": "20261102",
             "checked_epoch": time.time() - 4 * 3600, "reboot_needed": True}
        d.update(kw)
        return d

    # -- the rule itself, against the real function ---------------------------

    def test_a_boot_after_the_check_retires_its_claim(self):
        self.assertIs(self.b.snapshot.rebooted_since(
            {"checked_epoch": 1000}, booted=2000), True)

    def test_a_boot_before_the_check_does_not(self):
        self.assertIs(self.b.snapshot.rebooted_since(
            {"checked_epoch": 2000}, booted=1000), False)

    def test_a_boot_clock_of_zero_is_unknown_not_1970(self):
        """Read as a timestamp it is older than every document ever written,
        which answers "has it rebooted since" with a confident no for ever."""
        self.assertIsNone(self.b.snapshot.rebooted_since(
            {"checked_epoch": 1000}, booted=0))

    def test_an_unreadable_timestamp_is_unknown(self):
        for doc in ({}, {"checked_epoch": None}, {"checked_epoch": "this morning"}):
            self.assertIsNone(self.b.snapshot.rebooted_since(doc, booted=2000),
                              repr(doc))

    def test_an_unreadable_boot_clock_is_unknown(self):
        """`/proc/stat` is Linux's, and this is the one fact in that module a
        container can be odd about."""
        with mock.patch.object(self.b.kernels, "booted", lambda: None):
            self.assertIsNone(self.b.snapshot.rebooted_since({"checked_epoch": 1000}))

    def test_it_asks_the_boot_clock_when_not_told_one(self):
        with mock.patch.object(self.b.kernels, "booted", lambda: 9999):
            self.assertIs(self.b.snapshot.rebooted_since({"checked_epoch": 1000}), True)

    # -- what the header does with it -----------------------------------------

    def head(self, out):
        return out.splitlines()[1]

    def draw(self, doc, kernel=("current", {"running": "7.3.1-1-default"}),
             rebooted=False):
        """Same pinning as the class above: the kernel state and the boot
        comparison are both read from the host otherwise, and both decide
        exactly what these assertions are about."""
        path = os.path.join(self.cfg.state, "status.json")
        with open(path, "w") as f:
            json.dump(doc, f)
        with open(os.path.join(self.cfg.config, "fleet.toml"), "a") as f:
            f.write('\n[updates]\nstatus = "%s"\n' % path)
        with mock.patch.object(self.b, "panes", lambda: {}), \
             mock.patch.object(self.b, "agents", lambda: {}), \
             mock.patch.object(self.b, "load_cache", lambda: None), \
             mock.patch.object(self.b.kernels, "state", lambda *a, **k: kernel), \
             mock.patch.object(self.b.snapshot, "superseded", lambda d, **k: False), \
             mock.patch.object(self.b.snapshot, "rebooted_since",
                               lambda d, **k: rebooted), \
             mock.patch.object(self.b.versions, "installed", lambda *a, **k: "2.1.303"), \
             mock.patch.object(self.b.versions, "target", lambda *a, **k: ("2.1.303", "/v")):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.b.draw()
        return buf.getvalue()

    def test_the_marker_goes_when_the_machine_has_since_rebooted(self):
        head = self.head(self.draw(self.doc(), rebooted=True))
        self.assertNotIn("REBOOT NEEDED", head, head)

    def test_and_the_live_kernel_takes_its_place(self):
        """Not silence. The release is read live and it is the evidence for
        disbelieving the document, so it is what the header shows instead."""
        head = self.head(self.draw(self.doc(), rebooted=True))
        self.assertIn("7.3.1-1-default", head)

    def test_the_disagreement_is_said_out_loud(self):
        """A reader who knows the producer still claims a reboot is owed would
        otherwise find the board simply quiet about it, with no way to tell
        which of the two to believe."""
        head = self.head(self.draw(self.doc(), rebooted=True))
        self.assertIn("rebooted since the check", head)

    def test_a_claim_not_yet_overtaken_still_stands(self):
        head = self.head(self.draw(self.doc(), rebooted=False))
        self.assertIn("REBOOT NEEDED", head, head)

    def test_an_unknown_boot_comparison_leaves_the_alarm_up(self):
        """None is not False. A reboot wrongly still demanded costs a reader a
        glance at `uname`; one wrongly retired costs them the next reboot."""
        head = self.head(self.draw(self.doc(), rebooted=None))
        self.assertIn("REBOOT NEEDED", head, head)

    def test_the_live_kernel_half_is_untouched_by_any_of_this(self):
        """A reader who rebooted into an OLDER kernel from the boot menu has
        rebooted since the check and still owes a reboot. The document's claim is
        retired; the live comparison is what tells them, and it must survive the
        retirement of the other half."""
        head = self.head(self.draw(
            self.doc(), rebooted=True,
            kernel=("pending", {"running": "7.3.0-1-default",
                                "newest": "7.3.1-1-default"})))
        self.assertIn("REBOOT NEEDED", head, head)

    def test_a_document_that_never_claimed_one_is_not_given_the_note(self):
        """The note explains a disagreement. With nothing to disagree with it
        would be a line of commentary about a file the reader cannot see."""
        head = self.head(self.draw(self.doc(reboot_needed=False), rebooted=True))
        self.assertNotIn("rebooted since the check", head)
        self.assertNotIn("REBOOT NEEDED", head)


class MailIsASourceLikeAnyOther(unittest.TestCase):
    """Cross-fleet mail on the board, and the half of it that is not optional.

    Requested 2026-11-18. The board already carries the two sources whose failure
    mode is silence -- a nightly backup that stopped, a check that stopped -- and
    inbound mail is a third: a message from another fleet is written to a file and
    then nudged into a pane, and when that nudge does not land the news exists on
    this disk and its reader does not know.

    The delivery record alone cannot say so, because it describes only mail that
    was FETCHED. A fetcher that died leaves a perfectly clean record, so a line
    reading that record alone would go quiet exactly when it stopped being true.
    Both halves are on the line, always; `fleet/mailstat.py` holds the reasoning
    and `tests/test_mailstat.py` tests the reader underneath this.
    """
    TOML = BASE_TOML + '''
[mail]
fleet = "testfleet"
repo = "git@example.invalid:someone/mailbox.git"
poll_minutes = 15
'''

    def setUp(self):
        self.cfg = FakeConfig(toml=self.TOML)
        self.b = load_tool("fleetboard")
        self.b.C = dict.fromkeys(self.b.C, "")
        self.b.C.update({"red": "<RED>", "dim": "<DIM>", "r": "<->"})
        self.width(160)
        # The default probe is replaced for EVERY test in this class, including
        # the ones that do not care: a test that reached the real `systemctl`
        # would report on this machine's own fleetmail timer, and pass or fail on
        # what that happened to be doing at the time.
        self.units = {"timer": {"LoadState": "loaded", "ActiveState": "active",
                                "LastTriggerUSec": "@%d" % int(time.time() - 300)},
                      "service": {"ExecMainStatus": "0",
                                  "ExecMainExitTimestamp": "@%d" % int(time.time() - 290)}}
        def probe(name, props, timeout=10):
            return self.units["timer" if name.endswith(".timer") else "service"]
        p = mock.patch.object(mailstat, "_systemctl", probe)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(self.cfg.close)

    def width(self, n):
        patch = mock.patch.dict(os.environ, {"COLUMNS": str(n), "LINES": "24"})
        patch.start()
        self.addCleanup(patch.stop)

    def record(self, **recs):
        with open(mailstat.delivered_path(self.cfg.state), "w") as f:
            json.dump(recs, f)

    def fine(self):
        self.record(**{"mail/testfleet/m.md": {
            "outcome": "delivered", "nudged": True, "sender": "south/coord",
            "at": datetime.datetime.now().astimezone().isoformat()}})

    def line(self):
        return self.b.mail_line(*self.b.mail())

    # -- the quiet case is still a line ---------------------------------------

    def test_a_working_mailbox_still_prints(self):
        """A stanza that appears only on a bad day cannot be told apart from one
        that is not running. The same reasoning as the backup line and the kernel
        field, and both of those were changed after a reader went looking for a
        warning and could not tell which case the silence was."""
        self.fine()
        got = self.line()
        self.assertIsNotNone(got)
        self.assertIn("fetched", got)
        self.assertIn("<DIM>", got)
        self.assertNotIn("<RED>", got)

    def test_the_quiet_line_names_who_wrote_last(self):
        self.fine()
        self.assertIn("last from south/coord", self.line())

    def test_an_empty_mailbox_says_so_rather_than_nothing(self):
        """No file at all is the ordinary state of a new correspondent. It must
        not look like the state where the file cannot be read."""
        got = self.line()
        self.assertIn("nothing received yet", got)
        self.assertIn("fetched", got)

    def test_a_record_with_no_sender_is_not_given_one(self):
        """Every record written before the producer stored the field. The name is
        in the filename, and taking it back out of there would be a second
        derivation of a fact the record already either has or does not."""
        self.record(**{"mail/testfleet/m.md": {
            "outcome": "delivered", "nudged": True,
            "at": datetime.datetime.now().astimezone().isoformat()}})
        got = self.line()
        self.assertIn("last arrived", got)
        self.assertNotIn("from", got)

    # -- the half that is not optional ----------------------------------------

    def test_a_dead_timer_is_not_a_quiet_mailbox(self):
        """The defect this line exists to make impossible. The record is clean
        because nothing has been fetched -- family A: the check cannot tell
        itself from its target."""
        self.fine()
        self.units["timer"]["LastTriggerUSec"] = "@%d" % int(time.time() - 30 * 3600)
        got = self.line()
        self.assertIn("NO FETCH FOR", got)
        self.assertIn("<RED>", got)

    def test_the_outage_is_given_a_length_not_left_to_arithmetic(self):
        self.fine()
        self.units["timer"]["LastTriggerUSec"] = "@%d" % int(time.time() - 4 * 3600 - 600)
        self.assertIn("NO FETCH FOR 4h 10m", self.line())

    def test_no_timer_at_all_names_the_tool_that_makes_one(self):
        self.units["timer"] = {"LoadState": "not-found", "ActiveState": "inactive"}
        got = self.line()
        self.assertIn("NO FETCH TIMER", got)
        self.assertIn("fleetmail timer", got)
        self.assertIn("<RED>", got)

    def test_a_stopped_timer_is_not_a_missing_one(self):
        self.units["timer"]["ActiveState"] = "inactive"
        self.assertIn("NOT ACTIVE", self.line())

    def test_a_failed_fetch_says_what_the_code_means(self):
        """`exit 4` on a board is a number somebody has to go and look up, and
        the one that matters most reads as success to anyone who assumes only 1
        is failure."""
        self.fine()
        self.units["service"]["ExecMainStatus"] = "4"
        got = self.line()
        self.assertIn("THE LAST FETCH FAILED", got)
        self.assertIn("the mailbox could not be reached", got)
        self.assertIn("<RED>", got)

    def test_a_run_of_failures_is_not_reported_as_one_failure(self):
        """A blip and an outage read identically off systemd, which keeps no
        consecutive count for a timer-driven oneshot. The first clears itself
        on the next tick; the second needs a human now. `fleetmail` keeps the
        count so this line can tell the reader which one they are looking at."""
        self.fine()
        self.units["service"]["ExecMainStatus"] = "4"
        for at in (1000, 2000, 3000):
            fetchlog.record(self.cfg.state, 4, now=at, env={"INVOCATION_ID": "x"})
        got = self.line()
        self.assertIn("3 FETCHES IN A ROW HAVE FAILED", got)
        self.assertNotIn("THE LAST FETCH FAILED", got)

    def test_with_no_history_the_line_does_not_claim_a_first_failure(self):
        """"THE LAST FETCH FAILED" is the honest wording when the count is not
        known: it says what systemd saw and asserts nothing about what came
        before it."""
        self.fine()
        self.units["service"]["ExecMainStatus"] = "4"
        got = self.line()
        self.assertIn("THE LAST FETCH FAILED", got)
        self.assertNotIn("IN A ROW", got)

    def test_a_single_recorded_failure_still_reads_as_the_last_one(self):
        self.fine()
        self.units["service"]["ExecMainStatus"] = "4"
        fetchlog.record(self.cfg.state, 4, now=3000, env={"INVOCATION_ID": "x"})
        got = self.line()
        self.assertIn("THE LAST FETCH FAILED", got)
        self.assertNotIn("IN A ROW", got)

    def test_a_timer_that_has_never_run_is_not_one_that_just_ran(self):
        self.units["timer"]["LastTriggerUSec"] = ""
        self.assertIn("has not run yet", self.line())

    def test_a_probe_that_cannot_be_asked_is_unknown_not_fine(self):
        with mock.patch.object(mailstat, "_systemctl", lambda *a, **k: None):
            got = self.line()
        self.assertIn("UNKNOWN", got)
        self.assertIn("<RED>", got)

    # -- mail that reached nobody ---------------------------------------------

    def test_an_undelivered_message_names_the_session_that_was_not_told(self):
        """A count says something is wrong; a name says who has not heard, which
        is the action the line is asking for."""
        self.record(**{"mail/testfleet/m.md": {
            "outcome": "delivered", "nudged": False, "session": "beta",
            "detail": "pane busy"}})
        got = self.line()
        self.assertIn("1 not delivered to beta", got)
        self.assertIn("fleetmail inbox", got)
        self.assertIn("<RED>", got)

    def test_a_quarantined_message_is_counted_too(self):
        self.record(**{"a.md": {"outcome": "quarantined", "reason": "unlisted fleet"},
                       "b.md": {"outcome": "delivered", "nudged": False,
                                "session": "beta"}})
        got = self.line()
        self.assertIn("1 not delivered to beta", got)
        self.assertIn("1 quarantined", got)

    def test_stuck_mail_does_not_take_the_fetch_clause_with_it(self):
        """Both halves travel. A reader looking at an undelivered message still
        needs to know whether anything is bringing more in -- and here it is
        not, which is very likely why it is stuck."""
        self.record(**{"a.md": {"outcome": "delivered", "nudged": False,
                                "session": "beta"}})
        self.units["timer"]["LastTriggerUSec"] = "@%d" % int(time.time() - 30 * 3600)
        got = self.line()
        self.assertIn("not delivered", got)
        self.assertIn("NO FETCH FOR", got)

    def test_an_unreadable_record_is_unknown_with_no_count_beside_it(self):
        """A fetch age printed next to UNKNOWN reads as reassurance about the
        question that could not be answered."""
        with open(mailstat.delivered_path(self.cfg.state), "w") as f:
            f.write("{not json")
        got = self.line()
        self.assertIn("mail: UNKNOWN", got)
        self.assertNotIn("fetched", got)
        self.assertIn("not readable JSON", got)

    # -- configuration --------------------------------------------------------

    def test_no_mailbox_configured_draws_no_line(self):
        """Silence by choice, like the backup: a fleet with no correspondents
        needs no section, and an empty line about mail it does not exchange is
        a row off the bottom of a short pane for nothing."""
        cfg = FakeConfig(toml=BASE_TOML)
        self.addCleanup(cfg.close)
        b = load_tool("fleetboard")
        self.assertEqual(b.mail(), (None, None))
        self.assertIsNone(b.mail_line(*b.mail()))

    def test_a_broken_mail_section_is_unknown_not_silence(self):
        """Unconfigured and unreadable are different sentences. Only the first
        is a reason to say nothing."""
        with open(os.path.join(self.cfg.config, "fleet.toml"), "w") as f:
            f.write(textwrap.dedent(BASE_TOML).format(state=self.cfg.state)
                    + '\n[mail]\nfleet = "NOT A FLEET NAME"\nrepo = "x"\n')
        state, data = self.b.mail()
        self.assertEqual(state, "unknown")
        self.assertIn("UNKNOWN", self.b.mail_line(state, data))

    def test_the_configuration_is_re_read_on_every_draw(self):
        """`--watch` outlives the fifteen-minute timer it reports on, and a
        mailbox configured after the board started must appear."""
        cfg = FakeConfig(toml=BASE_TOML)
        self.addCleanup(cfg.close)
        b = load_tool("fleetboard")
        self.assertEqual(b.mail(), (None, None))
        with open(os.path.join(cfg.config, "fleet.toml"), "w") as f:
            f.write(textwrap.dedent(self.TOML).format(state=cfg.state))
        state, _ = b.mail()
        self.assertIsNotNone(state)

    def test_the_line_is_above_the_session_table(self):
        """What can scroll off a short pane should be the thing that does not
        change. This one changes every fifteen minutes."""
        self.fine()
        out = io.StringIO()
        with mock.patch.object(self.b, "panes", lambda: {}), \
             mock.patch.object(self.b, "agents", lambda: {}), \
             mock.patch.object(self.b, "load_cache", lambda: None), \
             contextlib.redirect_stdout(out):
            self.b.draw()
        text = out.getvalue()
        self.assertIn("mail:", text)
        self.assertLess(text.index("mail:"), text.index("session"), text)


class AWarningIsPaintedByWhoseItIs(unittest.TestCase):
    """The complaint that produced this: "I fail to see the value of the
    bang-red warnings -- they just cause me anxiety. When they appear I just ask
    the coordinator to clear them -- why do I have to do that?"

    That is a measurement, not a mood. If the remedy for a line is to relay a
    command to somebody else, the line was never addressed to the person reading
    it. Eight conditions printed one identical red `!`, and exactly one of them
    -- a second client on the tmux server -- was the reader's to act on; the rest
    were bookkeeping with a known command and no owner, so the only reader
    became the owner by default.

    So the paint follows the AUDIENCE and nothing else. Not how alarming the
    sentence sounds, and not how bad the underlying event is: a job that ended
    FAILED is worse news than a second terminal, and it is still the owning
    session's to decide about. This is the rule already written three times in
    this repository, pointed the other way -- a line that is usually red is one
    nobody reads on the day it is true."""

    def setUp(self):
        self.cfg = FakeConfig(toml=BASE_TOML, briefs=("alpha",))
        self.b = load_tool("fleetboard")
        self.b.C = dict.fromkeys(self.b.C, "")
        self.b.C.update({"red": "<RED>", "yel": "<YEL>", "dim": "<DIM>", "r": "<->"})
        self.addCleanup(self.cfg.close)

    def test_the_readers_own_line_keeps_the_bang_and_the_red(self):
        """What is left wearing it: a second client attached to this tmux
        server. No session can close someone else's terminal and no command here
        should try."""
        line = self.b.note_line(self.b.note("more than one client is attached "
                                            "to the tmux server", self.b.MINE))
        self.assertIn("<RED>", line)
        self.assertIn("! more than one client", line)

    def test_a_sessions_line_names_the_session_and_drops_the_bang(self):
        line = self.b.note_line(self.b.note("job 9 ended TIMEOUT", self.b.FLEET,
                                            who="alpha"))
        self.assertIn("<YEL>", line)
        self.assertNotIn("<RED>", line)
        self.assertNotIn("!", line)
        self.assertIn("alpha: job 9 ended TIMEOUT", line)

    def test_an_unknown_is_dim_and_marked_with_the_boards_own_question_mark(self):
        """`?` is this board's word for a source that could not answer, used
        everywhere else on the screen. An outage nobody at this keyboard can end
        is that, not a thing to go and do."""
        line = self.b.note_line(self.b.note("cluster query failed for 2h -- live "
                                            "work is UNKNOWN, not none",
                                            self.b.UNKNOWN))
        self.assertIn("<DIM>", line)
        self.assertNotIn("<RED>", line)
        self.assertIn("? cluster query failed", line)

    def test_a_fleet_note_with_no_owner_has_no_empty_label(self):
        """A lost nudge belongs to whichever session was not told, and sometimes
        that is none of them. `: ` with nothing in front of it reads as a session
        whose name failed to render."""
        line = self.b.note_line(self.b.note("a nudge never arrived", self.b.FLEET))
        self.assertNotIn(": a nudge", line)
        self.assertIn("<YEL>a nudge never arrived", line)

    def test_a_note_from_an_older_cache_is_painted_loud(self):
        """Caches outlive the code that wrote them -- `--watch` reads one up to
        ten minutes old, and a board can be upgraded under a running one. A note
        with no audience is a note from before audiences, and the absent field is
        UNKNOWN: a board must not quieten a warning on the strength of a field
        that was not there to say it could be quietened."""
        line = self.b.note_line("a job died")
        self.assertIn("<RED>", line)
        self.assertIn("! a job died", line)

    def test_every_note_in_the_cache_goes_through_the_same_paint(self):
        cache = {"at": time.time(), "notes": [
            self.b.note("mine", self.b.MINE),
            self.b.note("theirs", self.b.FLEET, who="alpha"),
            self.b.note("nobody", self.b.UNKNOWN)]}
        out = "\n".join(self.b.cache_lines(cache, True, False))
        self.assertIn("<RED>! mine", out)
        self.assertIn("<YEL>alpha: theirs", out)
        self.assertIn("<DIM>? nobody", out)

    def test_an_undelivered_result_is_the_sessions_and_still_names_the_tool(self):
        """Naming the actor without naming the act leaves the reader where they
        were. The session is who it is for; `fleetnudge --pending` is what
        clears it."""
        from fleet import pending
        pending.write(self.cfg.state, "alpha", "123456", "the result", "why", 4)
        line = self.b.pending_line()
        self.assertIn("<YEL>alpha: 1 undelivered result", line)
        self.assertNotIn("<RED>", line)
        self.assertIn("fleetnudge --pending", line)

    def test_an_unreadable_pending_directory_is_an_unknown(self):
        from fleet import pending
        d = pending.pending_dir(self.cfg.state)
        os.makedirs(d)
        os.chmod(d, 0)
        try:
            line = self.b.pending_line()
        finally:
            os.chmod(d, 0o700)
        if os.geteuid() == 0:
            self.skipTest("root reads an unreadable directory")
        self.assertIn("<DIM>? ", line)
        self.assertIn("UNKNOWN", line)

    def test_one_session_with_three_stale_rows_is_named_once(self):
        """Three rows for one session are one session's problem. Listing it
        three times reads as three, and a reader counts names."""
        rows = [{"session": "beta"}, {"session": "alpha"}, {"session": "beta"}]
        self.assertEqual(self.b._sessions(rows), "alpha, beta")

    def test_a_row_with_no_session_contributes_no_empty_name(self):
        self.assertEqual(self.b._sessions([{"session": None}, {"session": "a"}]), "a")

    def test_a_note_that_is_not_text_at_all_still_draws_a_board(self):
        """The cache is JSON in a shared state directory. A note that is null or
        a number must not raise out of the draw: a board that cannot draw is the
        one outcome worse than a board that draws something ugly."""
        for junk in (None, 7, ["a", "b"], {"no_text_key": 1}):
            with self.subTest(junk):
                line = self.b.note_line(junk)
                self.assertEqual(line.count("\n"), 0)
                self.assertIn("<RED>", line)


class APipeIsTheAbsenceOfATerminal(unittest.TestCase):
    """`shutil.get_terminal_size` answers (80, 24) when there is no terminal,
    which is indistinguishable from a real 80x24 one -- and 24 lines is short
    enough to select the compact view. So `fleetboard > today.txt` and
    `fleetboard | less` would have been silently shortened, losing rows to a
    fold that does not exist in a file."""

    def setUp(self):
        self.cfg = FakeConfig()
        self.b = load_tool("fleetboard")

    def tearDown(self):
        self.cfg.close()

    def test_terminal_reports_whether_there_is_one(self):
        with mock.patch("sys.stdout.isatty", lambda: False):
            self.assertFalse(self.b.terminal()[2])
        with mock.patch("sys.stdout.isatty", lambda: True):
            self.assertTrue(self.b.terminal()[2])

    def test_not_a_terminal_is_always_the_full_view(self):
        """Even when the fallback size would select compact."""
        self.assertEqual(
            self.b.pick_view(None, "auto", False, needed=99, available=1), "full")

    def test_a_short_terminal_that_fits_is_still_full(self):
        """The test is "does the roster fit", not a height threshold. Six
        sessions on a 24-row pane fit."""
        self.assertEqual(
            self.b.pick_view(None, "auto", True, needed=6, available=10), "full")

    def test_a_roster_that_does_not_fit_goes_compact(self):
        self.assertEqual(
            self.b.pick_view(None, "auto", True, needed=24, available=10), "compact")

    def test_the_flag_outranks_the_configuration_and_the_size(self):
        self.assertEqual(
            self.b.pick_view("full", "compact", True, needed=99, available=1), "full")
        self.assertEqual(
            self.b.pick_view("compact", "full", True, needed=1, available=99), "compact")

    def test_the_configuration_outranks_the_size(self):
        self.assertEqual(
            self.b.pick_view(None, "compact", True, needed=1, available=99), "compact")
        self.assertEqual(
            self.b.pick_view(None, "full", True, needed=99, available=1), "full")


class TheBudgetCountsScreenRowsNotLines(unittest.TestCase):
    def setUp(self):
        self.cfg = FakeConfig()
        self.b = load_tool("fleetboard")

    def tearDown(self):
        self.cfg.close()

    def test_a_long_line_wraps_into_more_than_one_row(self):
        """The header carries the installed version, the target, the kernel and
        a reboot warning when there is one. Counting it as one row overruns the
        budget by exactly the number of warnings currently up -- worst when it
        matters most."""
        self.assertEqual(self.b.rows_used(["x" * 100], 40), 3)
        self.assertEqual(self.b.rows_used(["x" * 40], 40), 1)
        self.assertEqual(self.b.rows_used(["x" * 41], 40), 2)

    def test_an_embedded_newline_is_two_rows(self):
        """The header is built as one string that STARTS with a newline."""
        self.assertEqual(self.b.rows_used(["\nhello"], 80), 2)

    def test_escapes_are_not_width(self):
        """They are bytes in the string and no width on the screen.

        Measured at a width where it CHANGES the answer. The first draft asked
        this at 80 columns of a 3-character word, where a dozen bytes of escape
        fit under the fold either way -- it passed in the breakroom with the
        stripping removed. A test for "X is not counted" has to be taken where
        counting X would carry it past the edge."""
        painted = "\033[31m" + "x" * 8 + "\033[0m"     # 8 wide, 17 bytes
        self.assertEqual(self.b.rows_used([painted], 10), 1)
        self.assertEqual(self.b.rows_used(["x" * 8], 10), 1)

    def test_an_empty_line_still_occupies_one(self):
        self.assertEqual(self.b.rows_used([""], 80), 1)


class TheWorkByteSaysWhatIsBeingSupervised(unittest.TestCase):
    """Five states, not four. `work_kind` has a third kind -- `unclassified` --
    and the sources can fail, and neither of those is "nothing running"."""

    def setUp(self):
        self.cfg = FakeConfig()
        self.b = load_tool("fleetboard")

    def tearDown(self):
        self.cfg.close()

    def test_the_five_states(self):
        wb = self.b.work_byte
        self.assertEqual(wb(False, False, False, True), " ")
        self.assertEqual(wb(True, False, False, True), "c")
        self.assertEqual(wb(False, True, False, True), "l")
        self.assertEqual(wb(True, True, False, True), "b")
        self.assertEqual(wb(False, False, False, False), "?")

    def test_unclassified_wins_over_what_is_known(self):
        """The board cannot say whether that work is still running. A `c` beside
        it would report the half it knows and drop the half it does not."""
        self.assertEqual(self.b.work_byte(True, True, True, True), "?")

    def test_it_is_a_letter_and_not_a_shape(self):
        """`*` and a filled circle read better in a mock-up, but U+25CF and
        U+25B2 are East-Asian-Ambiguous width: the column after them lands in a
        different place depending on the terminal and the locale."""
        for a in (True, False):
            for b_ in (True, False):
                byte = self.b.work_byte(a, b_, False, True)
                self.assertEqual(len(byte), 1)
                self.assertLess(ord(byte), 128, repr(byte))


class AnOlderCacheMustNotReadAsNoWork(unittest.TestCase):
    """The schema-skew rule, applied to this board's own cache. A cache written
    before it carried `watchers` has no off-cluster half, and a field that was
    never written must not read as a field that was written false -- that is the
    defect a deploy eight releases behind wrote into the delivery index on
    2026-12-01, arriving here by the same route."""

    def setUp(self):
        self.cfg = FakeConfig()
        self.b = load_tool("fleetboard")

    def tearDown(self):
        self.cfg.close()

    def facts(self, **kw):
        kw.setdefault("jobs_known", True)
        kw.setdefault("jobs_by", {})
        kw.setdefault("watchers", [])
        return {f["name"]: f for f in self.b.session_facts(
            ["alpha"], {}, {}, None, kw["jobs_by"], kw["jobs_known"],
            "2.0.0", kw["watchers"])}

    def test_watchers_absent_is_unknown_for_every_session(self):
        self.assertEqual(self.facts(watchers=None)["alpha"]["work"], "?")

    def test_watchers_empty_is_a_real_answer(self):
        self.assertEqual(self.facts(watchers=[])["alpha"]["work"], " ")

    def test_a_failed_cluster_query_is_unknown_too(self):
        self.assertEqual(self.facts(jobs_known=False)["alpha"]["work"], "?")

    def test_a_watcher_on_someone_elses_job_still_counts(self):
        """`jobs_by` is keyed by the derived OWNER, and a watcher is not always
        the owner. A session that armed a watch on another session's job is
        supervising it, which is what the byte reports."""
        jobs = {"beta": [{"job": "1", "tasks": 1, "owner": "beta",
                          "watched_by": ["alpha"], "watched": True}]}
        self.assertEqual(self.facts(jobs_by=jobs)["alpha"]["work"], "c")

    def test_local_work_comes_from_the_offcluster_watchers(self):
        self.assertEqual(
            self.facts(watchers=[{"session": "alpha", "kind": "local"}])["alpha"]["work"],
            "l")

    def test_both_is_its_own_state(self):
        jobs = {"alpha": [{"job": "1", "tasks": 1, "owner": "alpha",
                           "watched_by": ["alpha"], "watched": True}]}
        self.assertEqual(
            self.facts(jobs_by=jobs,
                       watchers=[{"session": "alpha", "kind": "local"}])["alpha"]["work"],
            "b")


class RankingNeedsASourceThatCarriesTheTime(unittest.TestCase):
    """`claude agents --json` carries `cwd`, `kind`, `name`, `pid`, `sessionId`,
    `startedAt` and `status`, and not one of them says when the session last did
    anything. The transcript's mtime does."""

    def setUp(self):
        self.cfg = FakeConfig()
        self.b = load_tool("fleetboard")
        self.tmp = tempfile.TemporaryDirectory(prefix="fleet-tr-")
        self.p = mock.patch.object(self.b.transcripts, "PROJECTS", self.tmp.name)
        self.p.start()

    def tearDown(self):
        self.p.stop()
        self.tmp.cleanup()
        self.cfg.close()

    def write(self, cwd, uuid, mtime):
        d = os.path.join(self.tmp.name, self.b.transcripts.project_slug(cwd))
        os.makedirs(d, exist_ok=True)
        path = os.path.join(d, uuid + ".jsonl")
        with open(path, "w") as f:
            f.write("{}\n")
        os.utime(path, (mtime, mtime))

    def test_it_reads_the_mtime_of_the_transcript(self):
        self.write("/home/u/repo", "u-1", 1000.0)
        self.assertEqual(self.b.last_activity("/home/u/repo", "u-1"), 1000.0)

    def test_a_missing_transcript_is_none_and_not_zero(self):
        """Zero is the oldest possible answer, and the compact view cuts from
        the oldest end. An unknown rendered as zero is absence sorted off the
        screen -- which is the one way this board is not allowed to be wrong."""
        self.assertIsNone(self.b.last_activity("/home/u/repo", "u-missing"))
        self.assertIsNone(self.b.last_activity("", "u-1"))
        self.assertIsNone(self.b.last_activity("/home/u/repo", None))

    def test_a_dotted_working_directory_still_resolves(self):
        """`project_slug` maps every non-alphanumeric character, not just `/`.
        Mapping only slashes finds nothing for `~/.local/state/fleet`."""
        self.write("/home/u/.local/state/fleet", "u-2", 2000.0)
        self.assertEqual(
            self.b.last_activity("/home/u/.local/state/fleet", "u-2"), 2000.0)


class WhichSessionsTheCompactViewKeeps(unittest.TestCase):
    def setUp(self):
        self.cfg = FakeConfig()
        self.b = load_tool("fleetboard")

    def tearDown(self):
        self.cfg.close()

    def f(self, name, state="idle", work=" ", last=1000.0):
        return {"name": name, "state": state, "work": work, "last": last}

    def test_the_most_recent_come_first(self):
        facts = [self.f("old", last=10), self.f("new", last=90),
                 self.f("mid", last=50)]
        shown, held = self.b.compact_selection(facts, 3)
        self.assertEqual([f["name"] for f in shown], ["new", "mid", "old"])
        self.assertEqual(held, [])

    def test_the_quiet_ones_are_what_gets_held_back(self):
        facts = [self.f("old", last=10), self.f("new", last=90)]
        shown, held = self.b.compact_selection(facts, 1)
        self.assertEqual([f["name"] for f in shown], ["new"])
        self.assertEqual([f["name"] for f in held], ["old"])

    def test_a_state_this_board_does_not_know_is_pinned(self):
        """The rule asked for was "show anything waiting". Matching the string
        `waiting` would ship a check that selects nothing on a fleet where that
        status never appears -- and says nothing while it does so. There is no
        `waiting` in `claude agents --json` on this machine today."""
        facts = [self.f("busy1", state="busy", last=90),
                 self.f("ancient", state="waiting", last=1)]
        shown, _ = self.b.compact_selection(facts, 1)
        self.assertIn("ancient", [f["name"] for f in shown])

    def test_a_status_invented_tomorrow_is_pinned_too(self):
        """The guard this test exists for: `waiting` hardcoded would pass the
        test above and fail this one."""
        facts = [self.f("busy1", state="busy", last=90),
                 self.f("odd", state="rate_limited", last=1)]
        shown, _ = self.b.compact_selection(facts, 1)
        self.assertIn("odd", [f["name"] for f in shown])

    def test_known_live_work_is_pinned_however_quiet(self):
        """A sweep armed this morning and not touched since is the quietest row
        on the board and the one most worth seeing."""
        for byte in ("c", "l", "b"):
            with self.subTest(byte=byte):
                facts = [self.f("busy1", state="busy", last=90),
                         self.f("sweep", work=byte, last=1)]
                shown, _ = self.b.compact_selection(facts, 1)
                self.assertIn("sweep", [f["name"] for f in shown])

    def test_unknown_work_does_not_pin(self):
        """When the cluster query fails every session carries `?`, and a rule
        that pinned them would turn a failed source into a board that cannot be
        shortened. The note line already says the query failed."""
        facts = [self.f("busy1", state="busy", last=90),
                 self.f("quiet", work="?", last=1)]
        shown, held = self.b.compact_selection(facts, 1)
        self.assertEqual([f["name"] for f in held], ["quiet"])

    def test_an_unknown_last_activity_is_pinned_to_the_top(self):
        facts = [self.f("known", last=90), self.f("nodate", last=None)]
        shown, held = self.b.compact_selection(facts, 2)
        self.assertEqual([f["name"] for f in shown], ["nodate", "known"])
        self.assertEqual(held, [])

    def test_an_unknown_last_activity_is_never_held_back(self):
        facts = [self.f("known", last=90), self.f("nodate", last=None)]
        shown, held = self.b.compact_selection(facts, 1)
        self.assertEqual([f["name"] for f in shown], ["nodate"])

    def test_a_pin_is_a_promise_even_when_there_is_no_room(self):
        """Dropping a waiting session to respect a height is the trade this view
        exists to avoid. The board gets taller instead."""
        facts = [self.f("w%d" % i, state="waiting", last=i) for i in range(5)]
        shown, held = self.b.compact_selection(facts, 1)
        self.assertEqual(len(shown), 5)
        self.assertEqual(held, [])


class TheCompactViewSaysWhatItLeftOut(unittest.TestCase):
    """Without the line this view silently has fewer sessions than the fleet,
    which is the same defect as a source failing quietly: the reader cannot tell
    a short list from a small fleet."""

    def setUp(self):
        self.cfg = FakeConfig()
        self.b = load_tool("fleetboard")

    def tearDown(self):
        self.cfg.close()

    def test_nothing_held_back_prints_nothing(self):
        self.assertIsNone(self.b.held_line([]))

    def test_it_counts_them_and_ages_the_quietest(self):
        now = 100000.0
        line = self.b.held_line([{"name": "a", "last": now - 7200},
                                 {"name": "b", "last": now - 90000}], now=now)
        self.assertIn("+2 more", line)
        self.assertIn("quiet for", line)
        # The QUIETEST one, not the first in the list: the age that says whether
        # the omission was safe is the oldest, and 2h would read as reassuring.
        self.assertIn("25h", line)

    def test_unknown_ages_do_not_become_an_age(self):
        line = self.b.held_line([{"name": "a", "last": None}], now=100000.0)
        self.assertIn("+1 more", line)
        self.assertNotIn("quiet for", line)


class TheVersionColumnBecomesASentence(unittest.TestCase):
    """The `ver` column is dropped in compact and the fact is not. A count and
    the two numbers take one row where the column took one per session."""

    def setUp(self):
        self.cfg = FakeConfig()
        self.b = load_tool("fleetboard")

    def tearDown(self):
        self.cfg.close()

    def test_no_drift_is_no_line(self):
        self.assertIsNone(self.b.drift_line(
            [{"ver_stale": False, "ver": "2.0.0"}], "2.0.0"))

    def test_it_counts_the_sessions_and_names_both_versions(self):
        line = self.b.drift_line([{"ver_stale": True, "ver": "1.9.0"},
                                  {"ver_stale": True, "ver": "1.9.0"},
                                  {"ver_stale": False, "ver": "2.0.0"}], "2.0.0")
        self.assertIn("2 session(s)", line)
        self.assertIn("1.9.0", line)
        self.assertIn("2.0.0", line)

    def test_an_unknown_target_says_nothing_rather_than_guessing(self):
        self.assertIsNone(self.b.drift_line([{"ver_stale": True, "ver": "1.9.0"}], None))


class TheCompactViewEndToEnd(unittest.TestCase):
    """Drawn through `draw`, because the pieces being right is not the same as
    them being WIRED -- the seam between the budget and the renderer is where a
    view silently reverts to the other one."""

    def setUp(self):
        self.cfg = FakeConfig()
        self.b = load_tool("fleetboard")

    def tearDown(self):
        self.cfg.close()

    def draw(self, agents, cache=None, view="compact", lines=40, cols=100):
        panes = {n: {"win": "1", "winname": "w", "pane": "%1",
                     "quiet": False, "current": False} for n in agents}
        # `terminal` itself, not `isatty`: `draw` runs under `redirect_stdout`,
        # so by the time it asks, `sys.stdout` is the StringIO collecting the
        # output and a patch on the real stdout's `isatty` is not in the path.
        # The first draft patched `isatty` and every auto case quietly drew full.
        with mock.patch.object(self.b, "panes", lambda: panes), \
             mock.patch.object(self.b, "agents", lambda: agents), \
             mock.patch.object(self.b, "load_cache", lambda: cache), \
             mock.patch.object(self.b, "last_activity",
                               lambda cwd, sid: dict({"alpha": 90.0, "beta": 50.0,
                                                      "gamma": 10.0},
                                                     **getattr(self, "last", {})
                                                     ).get(cwd)), \
             mock.patch.object(self.b, "terminal", lambda: (cols, lines, True)), \
             mock.patch.object(self.b.versions, "installed", lambda *a, **k: "2.0.0"), \
             mock.patch.object(self.b.versions, "target",
                               lambda *a, **k: ("2.0.0", "/v/2.0.0")), \
             mock.patch.object(self.b.versions, "of_pid", lambda pid: "2.0.0"):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.b.draw(view=view)
            return buf.getvalue()

    AGENTS = {"alpha": {"status": "idle", "pid": 11, "cwd": "alpha",
                        "sessionId": "u-a"},
              "beta": {"status": "busy", "pid": 12, "cwd": "beta",
                       "sessionId": "u-b"},
              "gamma": {"status": "idle", "pid": 13, "cwd": "gamma",
                        "sessionId": "u-g"}}

    def test_it_drops_the_columns_it_said_it_would(self):
        """`win` is NOT among them. It left when this view was a 41-column
        ribbon; once the roster reflows there is width for it, and it is the
        column that says where to go."""
        out = self.draw(self.AGENTS)
        header = next(l for l in out.splitlines() if "session" in l and "state" in l)
        self.assertIn("ctx", header)
        self.assertIn("win", header)
        for gone in ("ver", "cwd", "work"):
            self.assertNotIn(gone, header, "%r survived into the compact header" % gone)

    def test_the_rows_are_in_order_of_last_activity(self):
        """Narrow enough for one column, so the ranking reads straight down."""
        out = self.draw(self.AGENTS, cols=46)
        rows = [l.split()[0] for l in out.splitlines()
                if l.startswith("   ") and l.split() and l.split()[0] in self.AGENTS]
        self.assertEqual(rows, ["alpha", "beta", "gamma"])

    def test_a_full_draw_keeps_every_column(self):
        out = self.draw(self.AGENTS, view="full")
        header = next(l for l in out.splitlines() if "session" in l and "state" in l)
        for kept in ("win", "ver", "cwd", "work"):
            self.assertIn(kept, header)

    def test_auto_picks_compact_only_when_the_roster_does_not_fit(self):
        many = {"s%02d" % i: {"status": "idle", "pid": i, "cwd": "s%02d" % i,
                              "sessionId": "u-%d" % i} for i in range(40)}
        # Every one of them rankable: a session with no readable transcript is
        # PINNED, so a fixture that leaves them all unknown pins all forty and
        # tests nothing about the budget. The first draft did exactly that.
        self.last = {n: float(40 - i) for i, n in enumerate(sorted(many))}
        short = self.draw(many, view=None, lines=20)
        self.assertIn("more", short)
        self.assertNotIn("cwd", short)
        tall = self.draw(many, view=None, lines=80)
        self.assertIn("cwd", tall)
        self.assertNotIn("more", tall)

    def test_a_waiting_session_survives_a_pane_too_short_for_it(self):
        """The whole reason the pin exists."""
        agents = dict(self.AGENTS)
        agents["delta"] = {"status": "waiting", "pid": 14, "cwd": "delta",
                           "sessionId": "u-d"}   # no last_activity: oldest there is
        out = self.draw(agents, view="compact", lines=14)
        self.assertIn("delta", out)

    def test_sessions_with_no_readable_transcript_are_said_out_loud(self):
        """Enough of them make this view exactly as tall as the full one. That
        is right -- nothing may be dropped for lack of evidence about it -- but
        silently it reads as a broken view rather than a missing source."""
        agents = {"s%02d" % i: {"status": "idle", "pid": i, "cwd": "nope%02d" % i,
                                "sessionId": "u-%d" % i} for i in range(30)}
        out = self.draw(agents, view="compact", lines=20)
        self.assertIn("no readable transcript", out)
        self.assertIn("30 session(s)", out)
        for n in agents:
            self.assertIn(n, out)

    def test_compact_rows_overrides_the_derived_count(self):
        """An escape hatch for a terminal whose reported size lies."""
        self.cfg.close()
        self.cfg = FakeConfig(toml=BASE_TOML + '\n[board]\ncompact_rows = 3\n')
        self.b = load_tool("fleetboard")
        many = {"s%02d" % i: {"status": "idle", "pid": i, "cwd": "s%02d" % i,
                              "sessionId": "u-%d" % i} for i in range(20)}
        self.last = {n: float(20 - i) for i, n in enumerate(sorted(many))}
        out = self.draw(many, view="compact", lines=80, cols=46)
        rows = [l for l in out.splitlines() if l.startswith("   s0")]
        self.assertEqual(len(rows), 3, out)
        self.assertIn("+17 more", out)

    def test_a_wide_pane_holds_nothing_back_that_the_grid_can_show(self):
        """Width gives the columns, height gives the rows, and the PRODUCT is
        how many sessions fit. Ranking only has to choose when that product is
        less than the fleet -- which on a wide pane it no longer is, and a
        capacity that counted rows alone would hold sessions back with three
        empty columns beside them."""
        many = {"s%02d" % i: {"status": "idle", "pid": i, "cwd": "s%02d" % i,
                              "sessionId": "u-%d" % i} for i in range(20)}
        self.last = {n: float(20 - i) for i, n in enumerate(sorted(many))}
        out = self.draw(many, view="compact", lines=20, cols=200)
        self.assertNotIn("more", out)
        for n in many:
            self.assertIn(n, out)

    def test_compact_rows_does_not_also_choose_the_view(self):
        """A reader who set it to steady a short pane must not find the board
        switching on them for a different reason than the one they set it for."""
        self.cfg.close()
        self.cfg = FakeConfig(toml=BASE_TOML + '\n[board]\ncompact_rows = 3\n')
        self.b = load_tool("fleetboard")
        many = {"s%02d" % i: {"status": "idle", "pid": i, "cwd": "s%02d" % i,
                              "sessionId": "u-%d" % i} for i in range(6)}
        self.last = {n: float(6 - i) for i, n in enumerate(sorted(many))}
        out = self.draw(many, view=None, lines=80)
        self.assertIn("cwd", out, "a roster that fits is still drawn in full")
        for n in many:
            self.assertIn(n, out)


class NoRowGoesOutPaddedToNothing(unittest.TestCase):
    """The last column on a line has nothing to line up with.

    The full view padded `cwd` to its full width whether or not a work phrase
    followed, and that padding sits INSIDE the dim region -- so the trailing
    `.rstrip()` reached the two separator spaces after the reset and not the
    twenty before it. Every quiet row went out with a run of trailing spaces,
    which `git diff`, `grep` and a copy-paste all keep.
    """

    def setUp(self):
        self.cfg = FakeConfig()
        self.b = load_tool("fleetboard")
        # COLORED, deliberately, and asserted on the visible text. Blanking the
        # palette is what hides this defect: with no escape codes the trailing
        # `.rstrip()` reaches the padding and every row comes out clean, so the
        # first draft of this class passed in the breakroom with the fix removed.
        self.b.C = dict(self.b.C, dim="\033[2m", r="\033[0m")

    def tearDown(self):
        self.cfg.close()

    @staticmethod
    def visible(line):
        from fleet.panes import strip_escapes
        return strip_escapes(line)

    def rows(self, jobs_by=None, jobs_known=True):
        agents = {"alpha": {"status": "idle", "pid": 11, "cwd": "/home/u/repo",
                            "sessionId": "u-a"}}
        facts = self.b.session_facts(["alpha"], {}, agents, None,
                                     jobs_by or {}, jobs_known, "2.0.0", [])
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.b.print_full(facts, "2.0.0")
        return buf.getvalue().splitlines()[1:]

    def test_a_quiet_row_does_not_end_in_spaces(self):
        for line in self.rows():
            seen = self.visible(line)
            self.assertEqual(seen, seen.rstrip(), repr(line))

    def test_the_column_is_still_padded_when_work_follows_it(self):
        """Alignment is a property of a column that has a neighbor. Dropping the
        padding outright would make the work column ragged."""
        jobs = {"alpha": [{"job": "1", "tasks": 4, "owner": "alpha",
                           "watched_by": ["alpha"], "watched": True}]}
        line = self.visible(self.rows(jobs_by=jobs)[0])
        self.assertIn("job(s)", line)
        self.assertIn("/home/u/repo ", line, "the cwd column lost its padding")

    def test_a_compact_row_does_not_end_in_spaces_either(self):
        agents = {"alpha": {"status": "idle", "pid": 11, "cwd": "/home/u/repo",
                            "sessionId": "u-a"}}
        facts = self.b.session_facts(["alpha"], {}, agents, None, {}, True,
                                     "2.0.0", [])
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.b.print_compact(facts, 10, "2.0.0")
        for line in buf.getvalue().splitlines():
            seen = self.visible(line)
            self.assertEqual(seen, seen.rstrip(), repr(line))



class TheCompactRosterReflows(unittest.TestCase):
    """Dropping columns saves WIDTH; what a short pane runs out of is HEIGHT.

    The first compact view answered the wrong axis: a 41-column ribbon in a
    171-column pane left 130 columns empty and still had to hold sessions back.
    The same cells in three columns show the whole fleet in a third of the rows.
    """

    def setUp(self):
        self.cfg = FakeConfig()
        self.b = load_tool("fleetboard")
        self.b.C = dict.fromkeys(self.b.C, "")

    def tearDown(self):
        self.cfg.close()

    def facts(self, n=12, name="s%02d", win="1:w"):
        return [{"name": name % i, "win": win, "state": "idle", "ctx": "10k",
                 "work": " ", "mark": " ", "state_color": "", "last": float(n - i)}
                for i in range(n)]

    def grid(self, facts, width):
        fields, w, cell, ncols = self.b.compact_layout(facts, width)
        return ncols, self.at(facts, ncols)

    def at(self, facts, ncols):
        """The grid at a CHOSEN column count. How many columns a width buys
        depends on how long this fixture's names happen to be, so a test about
        the fill order says the count rather than inferring it."""
        fields, w, cell, _ = self.b.compact_layout(facts, 999)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.b.print_grid(facts, fields, w, cell, ncols)
        return buf.getvalue().splitlines()

    def test_a_wide_pane_gets_more_columns(self):
        f = self.facts()
        one, _ = self.grid(f, 40)
        few, _ = self.grid(f, 90)
        many, _ = self.grid(f, 200)
        self.assertEqual(one, 1)
        self.assertGreater(few, one)
        self.assertGreater(many, few)

    def test_more_columns_means_fewer_rows(self):
        f = self.facts(12)
        _, narrow = self.grid(f, 40)
        _, wide = self.grid(f, 200)
        self.assertLess(len(wide), len(narrow))
        # Every session still drawn, in both.
        for rows in (narrow, wide):
            for x in f:
                self.assertIn(x["name"], "\n".join(rows))

    def test_it_fills_down_each_column_not_across_rows(self):
        """Column-major, so reading a column top to bottom is reading the
        ranking in order. Filling across would put the three most recent side
        by side and the fourth under the first, which is an order nobody reads.
        """
        f = self.facts(6)
        rows = self.at(f, 3)
        first = rows[1]                      # rows[0] is the header
        self.assertIn("s00", first)
        self.assertIn("s02", first)          # head of the second column
        self.assertIn("s04", first)
        self.assertIn("s01", rows[2])        # second of the FIRST column

    def test_the_widths_come_from_the_data(self):
        """A fixed width for `win` is right on a fleet with a window called
        `manuscripts` and wastes eight columns on one whose windows are
        numbered -- and the saving buys another column of sessions."""
        short = self.b.compact_layout(self.facts(win="1:w"), 120)[3]
        long_ = self.b.compact_layout(self.facts(win="7:manuscripts"), 120)[3]
        self.assertGreater(short, long_)

    def test_a_narrow_pane_drops_win_before_the_name(self):
        """`win` answers "where do I go", which only matters once you have
        decided to go. The name and the state never go."""
        wide = self.b.compact_layout(self.facts(), 120)[0]
        narrow = self.b.compact_layout(self.facts(name="a-rather-long-name-%02d"), 34)[0]
        self.assertIn("win", wide)
        self.assertNotIn("win", narrow)
        self.assertIn("name", narrow)
        self.assertIn("state", narrow)

    def test_the_last_cell_in_a_row_is_not_padded(self):
        """Padding a trailing cell puts it inside the color region, where the
        `.rstrip()` cannot reach -- the same defect the full view had."""
        rows = self.at(self.facts(7), 3)
        for line in rows:
            self.assertEqual(line, line.rstrip(), repr(line))

    def test_a_short_last_column_leaves_no_gap_to_pad_across(self):
        """Column-major filling puts the short columns LAST, so an absent cell
        is always past the end of the row."""
        f = self.facts(7)
        rows = self.at(f, 3)
        self.assertEqual(len(rows), 1 + 3)          # header + ceil(7/3)
        for x in f:
            self.assertIn(x["name"], "\n".join(rows))

    def test_the_heading_says_session_not_name(self):
        """`name` is the key because that is what `claude agents` calls it.
        Two headings for one column would be the reader's problem."""
        rows = self.at(self.facts(), 2)
        self.assertIn("session", rows[0])
        self.assertNotIn("name", rows[0])

    def test_the_cell_is_measured_once_for_both_decisions(self):
        """`print_grid` takes the widths IN. Measuring again over the shown
        subset would be two derivations of one width: the subset is narrower,
        so the cells would come out smaller than the layout that chose the
        column count."""
        import inspect
        src = inspect.getsource(self.b.print_grid)
        self.assertNotIn("column_widths", src)



class TheFullViewMeasuresItsColumnsToo(unittest.TestCase):
    """A fixed width does not truncate an over-long value; it borrows the gap.

    Observed 2026-12-10 on a 245-column pane -- no width pressure at all. A
    window named for its content made `8:documentation` 15 characters against
    a `win` column of 14, so it consumed its own separating space and printed
    `documentationidle`: two columns fused, on three rows. `name` carried the
    same bug at a fixed 21, waiting for a session named one character longer.

    The compact view had measured from the data since the day it reflowed. The
    full view keeping its own constants was the second derivation of one width,
    which is the family this repository keeps finding.
    """
    def setUp(self):
        self.cfg = FakeConfig()
        self.b = load_tool("fleetboard")
        self.b.C = dict.fromkeys(self.b.C, "")
        self.addCleanup(self.cfg.close)

    def rows(self, names, win):
        agents = {n: {"status": "idle", "pid": 11, "cwd": "/home/u/r",
                      "sessionId": "u-" + n} for n in names}
        panes = {n: {"win": win.split(":")[0], "winname": win.split(":")[1],
                     "pane": "%1", "quiet": False, "current": False}
                 for n in names}
        facts = self.b.session_facts(names, panes, agents, None, {}, True,
                                     "2.0.0", [])
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.b.print_full(facts, "2.0.0")
        return buf.getvalue().splitlines()

    def test_a_long_window_label_does_not_fuse_into_the_state(self):
        """The reported defect, exactly: 15 characters into a field of 14."""
        out = self.rows(["alpha"], "8:documentation")
        row = [l for l in out if "alpha" in l][0]
        self.assertIn("8:documentation idle", row)
        self.assertNotIn("documentationidle", row)

    def test_a_long_session_name_keeps_its_separator_too(self):
        """`name` was a fixed 21 and had the same bug waiting behind it."""
        long = "a" * 24
        row = [l for l in self.rows([long], "1:w") if long in l][0]
        self.assertIn(long + " ", row)
        self.assertNotIn(long + "1:w", row)

    def test_short_values_do_not_pay_for_absent_long_ones(self):
        """Measuring is not just widening. A fleet with numbered windows gets
        its columns back, which is the same argument the compact view makes."""
        wide = self.rows(["alpha"], "8:documentation")[0].index("state")
        narrow = self.rows(["alpha"], "1:w")[0].index("state")
        self.assertLess(narrow, wide)

    def test_the_heading_sits_over_its_own_column(self):
        """The rows spend one character on the mark and the heading does not,
        so a heading padded to the same width as the name is off by one."""
        out = self.rows(["alpha"], "8:documentation")
        self.assertEqual(out[0].index("win"), out[1].index("8:documentation"))

    def test_the_returned_width_matches_what_was_printed(self):
        """The parked block lines up against this number, so a prefix that
        drifts from the rows takes a second table with it."""
        names = ["alpha"]
        agents = {"alpha": {"status": "idle", "pid": 11, "cwd": "/home/u/r",
                            "sessionId": "u-a"}}
        panes = {"alpha": {"win": "8", "winname": "documentation", "pane": "%1",
                           "quiet": False, "current": False}}
        facts = self.b.session_facts(names, panes, agents, None, {}, True,
                                     "2.0.0", [])
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            width = self.b.print_full(facts, "2.0.0")
        head = buf.getvalue().splitlines()[0]
        self.assertEqual(width, head.index("  work"))


class TheFullViewMustFitWithRoomToSpare(unittest.TestCase):
    """A 34-row pane holding a 33-line board was the case that prompted this:
    it fit, so `auto` drew it, and it looked exactly like the board that was too
    tall. A board with no spare rows cannot absorb one more session, or one
    warning line appearing between draws."""

    def setUp(self):
        self.cfg = FakeConfig()
        self.b = load_tool("fleetboard")

    def tearDown(self):
        self.cfg.close()

    def test_exactly_full_is_not_full_enough(self):
        self.assertEqual(
            self.b.pick_view(None, "auto", True, needed=20, available=20), "compact")

    def test_room_to_spare_draws_the_whole_table(self):
        self.assertEqual(
            self.b.pick_view(None, "auto", True,
                             needed=20, available=20 + self.b.HEADROOM), "full")

    def test_the_headroom_is_not_a_pipe_threshold(self):
        """Not a terminal is still always full, however little room is claimed."""
        self.assertEqual(
            self.b.pick_view(None, "auto", False, needed=99, available=1), "full")


class AutoIsHalfOfWatch(unittest.TestCase):
    """`--watch` has always been `--auto` plus a loop.

    The half that was not reachable on its own is the refresh RULE: re-run the
    slow sources when the cache is over `REFRESH` old. `fleetserve` draws the
    board repeatedly for a browser, and without this flag it would have had to
    decide that for itself -- a second copy of the constant and of the condition
    beside it, in a tool with no other opinion about the cluster.
    """

    def setUp(self):
        self.cfg = FakeConfig()
        self.b = load_tool("fleetboard")

    def tearDown(self):
        self.cfg.close()

    def run_main(self, *argv):
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["fleetboard", *argv]), \
             mock.patch.object(self.b, "draw") as draw, \
             contextlib.redirect_stdout(out):
            try:
                self.b.main()
            except SystemExit as e:
                return e.code, draw, out.getvalue()
        return 0, draw, out.getvalue()

    def test_auto_reaches_draw(self):
        _code, draw, _out = self.run_main("--auto")
        self.assertTrue(draw.call_args.kwargs["auto"])

    def test_a_plain_draw_does_not_refresh_by_itself(self):
        _code, draw, _out = self.run_main()
        self.assertFalse(draw.call_args.kwargs["auto"])

    def test_json_refuses_it_rather_than_dropping_it(self):
        """`--json` states the cache's own age in `cache.at`, so a reader of the
        document decides from the document. Honoring `--auto` here would be a
        second staleness policy for documents, one leaving no trace in the one
        it produced -- and a flag accepted and quietly ignored is how a caller
        comes to believe it did something."""
        err = io.StringIO()
        with mock.patch.object(sys, "argv", ["fleetboard", "--json", "--auto"]), \
             contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as e:
            self.b.main()
        self.assertEqual(e.exception.code, 2)
        self.assertIn("--auto", err.getvalue())
