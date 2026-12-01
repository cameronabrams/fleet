"""`scripts/deploy-status.sh`, on throwaway repositories with real worktrees.

A deploy checkout is a linked worktree nothing edits -- how an unattended caller
is given a copy of the tools that cannot be a file someone is halfway through
saving. It is ONE repository, not two: a linked worktree shares the object store
and the refs, and only the checked-out commit differs.

Nothing moves such a checkout forward. It sits at the commit it was created at
while the branch moves, and `fleetmail timer`'s dirty check cannot see that --
that asks whether a copy has been EDITED, never whether it has been left BEHIND.
A deploy eight releases behind was found on this machine on 2026-12-01, having
written two thirds of a delivery index without fields the board reads. Both
copies write one state directory, so the cost lands in the data rather than in
an error anybody sees.

Nothing here touches the real repository: every test builds its own.
"""
import os
import subprocess
import tempfile
import unittest

from tests.support import APP

SCRIPT = os.path.join(APP, "scripts", "deploy-status.sh")


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="fleet-deploy-")
        self.repo = os.path.join(self._tmp.name, "repo")
        os.makedirs(self.repo)
        # -c, not `git config`: the author's own identity must not be read, and a
        # machine with no global identity must not fail here either.
        self.env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@e",
                        GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@e")
        self.git("init", "-q", "-b", "main")
        self.commit("one")

    def tearDown(self):
        # The worktree registrations live inside the temporary repo, so removing
        # the tree removes them too.
        self._tmp.cleanup()

    def git(self, *args, cwd=None):
        r = subprocess.run(["git", *args], cwd=cwd or self.repo, env=self.env,
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def commit(self, text):
        with open(os.path.join(self.repo, "f"), "a") as f:
            f.write(text + "\n")
        self.git("add", "f")
        self.git("commit", "-qm", text)

    def tag(self, name):
        self.git("tag", "-a", name, "-m", name)

    def deploy(self, name, at):
        """A linked worktree, detached, exactly as the documentation says."""
        path = os.path.join(self._tmp.name, name)
        self.git("worktree", "add", "-q", "--detach", path, at)
        return path

    def status(self, *args, cwd=None):
        """Not named `run`: that is `TestCase.run`, and shadowing it means setUp
        never fires and every test errors inside the harness."""
        r = subprocess.run(["bash", SCRIPT, *args], cwd=cwd or self.repo,
                           env=self.env, capture_output=True, text=True)
        return r.returncode, r.stdout + r.stderr


class ADeployAtTheNewestTagIsFine(Base):
    def test_it_says_so_and_exits_zero(self):
        self.tag("v1.0.0")
        self.deploy("d", "v1.0.0")
        code, out = self.status()
        self.assertEqual(code, 0, out)
        self.assertIn("ok", out)
        self.assertIn("v1.0.0", out)

    def test_the_tree_being_released_from_is_not_reported(self):
        """The main worktree is on a branch by design. Reporting it would print a
        warning on every release that nobody can act on, which is how a warning
        becomes noise."""
        self.tag("v1.0.0")
        code, out = self.status()
        self.assertEqual(code, 0, out)
        self.assertNotIn(self.repo + "\n", out)
        self.assertIn("no deploy checkouts", out)


class ADeployLeftBehindIsTheWholePoint(Base):
    def setUp(self):
        super().setUp()
        self.tag("v1.0.0")
        self.path = self.deploy("d", "v1.0.0")
        self.commit("two")
        self.commit("three")
        self.tag("v1.1.0")

    def test_it_is_reported_and_the_exit_code_says_so(self):
        code, out = self.status()
        self.assertEqual(code, 1, out)
        self.assertIn(self.path, out)
        self.assertIn("behind", out)

    def test_it_names_the_version_that_is_deployed(self):
        """`v1.1.0 is out` is not the news. Which one is RUNNING is."""
        _code, out = self.status()
        self.assertIn("at v1.0.0", out)

    def test_it_counts_the_commits_rather_than_saying_old(self):
        _code, out = self.status()
        self.assertIn("2 commit(s) behind v1.1.0", out)

    def test_it_prints_the_command_that_fixes_it(self):
        _code, out = self.status()
        self.assertIn("git -C %s checkout --detach v1.1.0" % self.path, out)

    def test_an_explicit_tag_overrides_the_newest(self):
        code, out = self.status("v1.0.0")
        self.assertEqual(code, 0, out)
        self.assertIn("ok", out)


class AheadIsNotAFault(Base):
    """Printing a `checkout` that moves a deploy BACKWARDS, under a heading
    saying it is behind, is how a warning teaches people to ignore warnings."""

    def setUp(self):
        super().setUp()
        self.tag("v1.0.0")
        self.commit("two")
        self.tag("v1.1.0")
        self.path = self.deploy("d", "v1.1.0")

    def test_asking_about_an_older_tag_is_not_an_alarm(self):
        code, out = self.status("v1.0.0")
        self.assertEqual(code, 0, out)
        self.assertIn("AHEAD", out)
        self.assertNotIn("behind", out)

    def test_it_does_not_offer_to_move_it_backwards(self):
        _code, out = self.status("v1.0.0")
        self.assertNotIn("checkout --detach v1.0.0", out)


class ADeployThatIsNotDetachedIsAlsoWrong(Base):
    """A branch moves under a deploy, and nothing says when it did -- so the next
    tick runs a commit nobody chose. Same failure as being behind, arriving by
    the opposite route."""

    def test_a_worktree_on_a_branch_is_reported(self):
        self.tag("v1.0.0")
        path = os.path.join(self._tmp.name, "onbranch")
        self.git("worktree", "add", "-q", "-b", "side", path)
        code, out = self.status()
        self.assertEqual(code, 1, out)
        self.assertIn("side", out)
        self.assertIn("not detached at a tag", out)


class AWorktreeWhoseDirectoryIsGone(Base):
    def test_it_is_reported_rather_than_read_as_up_to_date(self):
        """An unreadable copy is not a copy that is fine. Absence is rendered,
        never as a pass."""
        import shutil
        self.tag("v1.0.0")
        path = self.deploy("d", "v1.0.0")
        shutil.rmtree(path)
        code, out = self.status()
        self.assertEqual(code, 1, out)
        self.assertIn("directory is gone", out)


class ItRefusesRatherThanGuesses(Base):
    def test_a_repository_with_no_tags_says_so(self):
        code, out = self.status()
        self.assertEqual(code, 2, out)
        self.assertIn("no tags", out)

    def test_a_tag_that_does_not_exist_is_not_silently_the_newest(self):
        self.tag("v1.0.0")
        code, out = self.status("v9.9.9")
        self.assertEqual(code, 2, out)
        self.assertIn("no such tag", out)

    def test_outside_a_repository_it_does_not_report_all_clear(self):
        code, out = self.status(cwd=self._tmp.name)
        self.assertEqual(code, 2, out)
        self.assertIn("not a git repository", out)


class ReleaseRunsIt(unittest.TestCase):
    """The script being right is not the same as it being CALLED. Deleting the
    call left this suite green until this test existed."""

    def test_release_sh_calls_it_with_the_tag_it_just_pushed(self):
        with open(os.path.join(APP, "scripts", "release.sh")) as f:
            src = f.read()
        self.assertIn('scripts/deploy-status.sh "v$VERSION"', src)

    def test_it_cannot_fail_a_release_that_is_already_pushed(self):
        """The tag is out and irreversible by then. A deploy left behind is a
        command to run, not a release to take back."""
        with open(os.path.join(APP, "scripts", "release.sh")) as f:
            src = f.read()
        line = next(l for l in src.splitlines() if "deploy-status.sh" in l
                    and "$VERSION" in l)
        self.assertIn("|| true", line)

    def test_it_is_executable(self):
        self.assertTrue(os.access(SCRIPT, os.X_OK), SCRIPT)
