"""The bounds on a git call that reaches the network.

Two callers, in two languages: `bin/fleetmail` bounds an unattended fetch, and
`scripts/release.sh` bounds a fetch, an `ls-remote` and two pushes. What is
tested here is the module they both ask. What is tested in each caller is that
it ASKS -- a tool that stopped calling this would pass every test in this file.
"""
import os, subprocess, sys, tempfile, time, unittest
from unittest import mock

from fleet import sshkeep
from tests.support import APP


class TheOptionsHaveOneHome(unittest.TestCase):
    """The ssh options are short enough that a second copy looks harmless. The
    reasoning for the numbers is the part that must not be written twice: a
    tuned value in one place and an untuned one in the other is a pair nobody
    greps for, because neither looks wrong on its own."""

    def sources(self):
        out = []
        for d in ("bin", "scripts", "fleet"):
            for name in sorted(os.listdir(os.path.join(APP, d))):
                p = os.path.join(APP, d, name)
                if not os.path.isfile(p) or name.endswith(".pyc"):
                    continue
                if p == os.path.join(APP, "fleet", "sshkeep.py"):
                    continue
                with open(p, errors="replace") as f:
                    out.append((os.path.join(d, name), f.read()))
        return out

    def test_no_other_tool_writes_the_options_down(self):
        for opt in ("ServerAliveInterval", "ServerAliveCountMax"):
            for name, src in self.sources():
                with self.subTest(option=opt, file=name):
                    self.assertNotIn(opt, src,
                                     f"{name} carries its own copy of {opt}; "
                                     "fleet/sshkeep.py is where it lives")

    def test_the_scan_would_see_a_copy_if_there_were_one(self):
        """A scan over a list that came back empty passes without looking at
        anything. This one has the real file list behind it."""
        names = [n for n, _ in self.sources()]
        self.assertIn("bin/fleetmail", names)
        self.assertIn("scripts/release.sh", names)
        self.assertNotIn("fleet/sshkeep.py", names)
        self.assertIn("ServerAliveInterval", sshkeep.COMMAND)

    def test_fleetinit_s_connect_timeout_is_not_a_copy_of_this(self):
        """It looks like one and is not, so the scan above deliberately does not
        ask about `ConnectTimeout` alone. `fleetinit --from HOST` runs ONE
        interactive ssh to read a file -- no BatchMode, because a human may have
        to answer a passphrase -- and wants an unreachable host to fail in
        seconds. Keepalives answer a different question, about a transfer that
        has already started and a peer that has gone quiet mid-way. Folding them
        together would put a 10-second patience on a legitimate long fetch."""
        with open(os.path.join(APP, "bin", "fleetinit")) as f:
            src = f.read()
        self.assertIn("ConnectTimeout", src)
        self.assertNotIn("ServerAlive", src)


class SomebodyElsesSshCommandIsLeftAlone(unittest.TestCase):
    """`GIT_SSH_COMMAND` OVERRIDES `core.sshCommand`, so setting it
    unconditionally discards a wrapper another fleet configured -- a custom
    identity, a jump host, a hardware key. Deferring costs them keepalives;
    overriding costs them their authentication."""

    def setUp(self):
        self.env = mock.patch.dict(os.environ)
        self.env.start()
        self.addCleanup(self.env.stop)
        os.environ.pop("GIT_SSH_COMMAND", None)

    def test_nothing_chosen_means_ours(self):
        with mock.patch.object(sshkeep.subprocess, "run") as run:
            run.return_value = mock.Mock(stdout="")
            self.assertFalse(sshkeep.someone_elses())
            self.assertEqual(sshkeep.command_for(), sshkeep.COMMAND)

    def test_an_ssh_command_in_the_environment_wins(self):
        os.environ["GIT_SSH_COMMAND"] = "ssh -i /keys/special"
        with mock.patch.object(sshkeep.subprocess, "run") as run:
            self.assertTrue(sshkeep.someone_elses())
            self.assertIsNone(sshkeep.command_for())
            run.assert_not_called()

    def test_a_configured_core_sshcommand_is_left_alone_too(self):
        """The env var is not the only place somebody can have chosen one, and
        it is the one that WINS -- so the quiet override is the dangerous case."""
        with mock.patch.object(sshkeep.subprocess, "run") as run:
            run.return_value = mock.Mock(stdout="ssh -J jump\n")
            self.assertTrue(sshkeep.someone_elses())
            self.assertIsNone(sshkeep.command_for())

    def test_a_config_read_that_fails_defers_rather_than_overrides(self):
        """Unknown is not absent. A `git config` that cannot answer leaves the
        setup as it found it, which is the recoverable direction."""
        for boom in (OSError("no git"), subprocess.TimeoutExpired("git", 20)):
            with self.subTest(failure=type(boom).__name__):
                with mock.patch.object(sshkeep.subprocess, "run", side_effect=boom):
                    self.assertTrue(sshkeep.someone_elses())

    def test_the_question_is_asked_where_the_caller_works(self):
        """`core.sshCommand` is per-checkout, so the answer depends on which
        one. Reading it in the wrong directory answers about the wrong repo."""
        with mock.patch.object(sshkeep.subprocess, "run") as run:
            run.return_value = mock.Mock(stdout="")
            sshkeep.someone_elses("/somewhere/else")
            self.assertEqual(run.call_args.kwargs["cwd"], "/somewhere/else")


class TheShellIsToldTheSameThing(unittest.TestCase):
    """`scripts/release.sh` is shell and asks this module rather than carrying a
    second copy -- the same way `bin/fleetregister` asks `fleet.jobkey`."""

    def ask(self, **env):
        d = tempfile.TemporaryDirectory()      # not a git checkout: no config
        self.addCleanup(d.cleanup)
        e = dict(os.environ, PYTHONPATH=APP, PYTHONDONTWRITEBYTECODE="1")
        e.pop("GIT_SSH_COMMAND", None)
        e.update(env)
        return subprocess.run([sys.executable, "-m", "fleet.sshkeep"], cwd=d.name,
                              env=e, capture_output=True, text=True, timeout=60)

    def test_it_prints_the_command_and_exits_zero(self):
        r = self.ask()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), sshkeep.COMMAND)

    def test_deferring_prints_nothing_and_is_still_a_success(self):
        """'Somebody else chose one' is an answer, not a failure. A nonzero exit
        here would read in shell as a module that could not be asked."""
        r = self.ask(GIT_SSH_COMMAND="ssh -J jump")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "")

    def test_the_empty_answer_is_empty_rather_than_a_word(self):
        """An empty `GIT_SSH_COMMAND` is not 'unset' to git, and the string
        'None' is worse: it would be run as a command. The shell tests for an
        empty line, so an empty line is what it has to get."""
        r = self.ask(GIT_SSH_COMMAND="ssh -J jump")
        for word in ("None", "null", "''"):
            self.assertNotIn(word, r.stdout)

    def test_the_timeout_can_be_read_the_same_way(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        r = subprocess.run([sys.executable, "-c",
                            "from fleet import sshkeep; print(sshkeep.TIMEOUT)"],
                           cwd=APP, capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), str(sshkeep.TIMEOUT))


class AKilledGitTakesItsSshWithIt(unittest.TestCase):
    """git delegates the network to an ssh it spawned, so killing git alone
    leaves that ssh holding the socket -- the exact process the bound exists to
    end, now orphaned and no longer bounded by anything.

    `bin/fleetmail` needed `start_new_session` plus `killpg` to get this in
    python, and `tests/test_fleetmail.py` proves it there. `scripts/release.sh`
    gets it from `timeout`, which without --foreground runs the command in its
    own process group and signals the GROUP. That is an assumption about
    coreutils, not about our code, which is exactly why it is measured rather
    than believed: if it ever stopped holding, the script would go on reporting
    a clean kill while orphaning an ssh every time.
    """

    def test_timeout_kills_the_group_not_just_the_child(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        pidfile = os.path.join(d.name, "child.pid")
        r = subprocess.run(
            ["timeout", "-k", "10", "1", "bash", "-c",
             'sleep 60 >/dev/null 2>&1 & echo $! > "$1"; wait', "_", pidfile],
            capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 124, f"expected a timeout kill: {r}")
        with open(pidfile) as f:
            child = int(f.read().strip())
        for _ in range(50):                    # it is a kill, not a join
            if not self.alive(child):
                break
            time.sleep(0.1)
        else:
            os.kill(child, 9)
            self.fail(f"the grandchild {child} outlived the command timeout killed")

    def test_the_stand_in_child_really_would_have_outlived_it(self):
        """Without this, the test above passes against a `timeout` that kills
        only its child and a grandchild that was going to exit anyway."""
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        pidfile = os.path.join(d.name, "child.pid")
        subprocess.run(["bash", "-c",
                        'setsid bash -c \'sleep 60 >/dev/null 2>&1 & echo $! > "$1"\' bash "$1"',
                        "_", pidfile], timeout=60)
        with open(pidfile) as f:
            child = int(f.read().strip())
        self.addCleanup(lambda: self.alive(child) and os.kill(child, 9))
        time.sleep(1.5)
        self.assertTrue(self.alive(child),
                        "a 60s sleep must still be running after 1.5s, or the "
                        "test above proves nothing")

    @staticmethod
    def alive(pid):
        try:
            os.kill(pid, 0)
        except OSError:
            return False
        return True


if __name__ == "__main__":
    unittest.main()
