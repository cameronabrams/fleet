"""Creating the GitHub Release, against a stand-in `gh`.

The step this covers was four lines of yaml until 2026-12-10, when it exited 1
on `HTTP 500` one second AFTER GitHub had created v0.18.1's release. The release
is complete and its run is red forever, and because `gh release create` is not
idempotent, the obvious remedy -- re-run the workflow -- would have failed too,
with "release already exists".

Every test here runs the real script. A stand-in `gh` on PATH decides what the
API appears to say, which is the only part that cannot be exercised for real.
"""
import os, stat, subprocess, tempfile, unittest

from tests.support import APP

SCRIPT = os.path.join(APP, "scripts", "publish-release.sh")

# `gh release view` is the question, `gh release create` is the action. The
# stand-in answers them from files in its own directory, so a test writes a
# story -- "create fails twice, then the release is there" -- rather than
# patching anything.
FAKE_GH = r"""#!/bin/sh
state="$GH_STATE"
if [ "$2" = "view" ]; then
    echo "view" >> "$state/calls"
    if [ -f "$state/exists" ]; then echo '{"tagName":"v9.9.9"}'; exit 0; fi
    echo "release not found" >&2
    exit 1
fi
if [ "$2" = "create" ]; then
    echo "create" >> "$state/calls"
    n=$(grep -c '^create$' "$state/calls")
    # `fail_creates` is how many creates fail. `creates_anyway` is the v0.18.1
    # shape: the write lands and the answer is still an error.
    fails=$(cat "$state/fail_creates" 2>/dev/null || echo 0)
    if [ "$n" -le "$fails" ]; then
        if [ -f "$state/creates_anyway" ]; then touch "$state/exists"; fi
        echo "HTTP 500 (https://api.github.com/repos/x/y/releases)" >&2
        exit 1
    fi
    touch "$state/exists"
    exit 0
fi
echo "unexpected gh call: $*" >&2
exit 2
"""


class Base(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="fleet-publish-")
        self.addCleanup(self.tmp.cleanup)
        self.state = os.path.join(self.tmp.name, "state")
        self.bin = os.path.join(self.tmp.name, "bin")
        os.makedirs(self.state)
        os.makedirs(self.bin)
        gh = os.path.join(self.bin, "gh")
        with open(gh, "w") as f:
            f.write(FAKE_GH)
        os.chmod(gh, os.stat(gh).st_mode | stat.S_IXUSR)
        self.notes = os.path.join(self.tmp.name, "NOTES.md")
        with open(self.notes, "w") as f:
            f.write("### Fixed\n\n- something\n")

    def story(self, exists=False, fail_creates=0, creates_anyway=False):
        if exists:
            open(os.path.join(self.state, "exists"), "w").close()
        if creates_anyway:
            open(os.path.join(self.state, "creates_anyway"), "w").close()
        with open(os.path.join(self.state, "fail_creates"), "w") as f:
            f.write(str(fail_creates))

    def run_it(self, tag="v9.9.9", tries=4):
        env = dict(os.environ,
                   PATH=self.bin + os.pathsep + os.environ["PATH"],
                   GH_STATE=self.state,
                   PUBLISH_TRIES=str(tries),
                   PUBLISH_WAIT="0")     # the waiting is not what is under test
        return subprocess.run([SCRIPT, tag, self.notes], env=env,
                              capture_output=True, text=True, timeout=120)

    def calls(self):
        path = os.path.join(self.state, "calls")
        if not os.path.exists(path):
            return []
        with open(path) as f:
            return f.read().split()


class TheHappyPath(Base):

    def test_it_creates_the_release(self):
        self.story()
        r = self.run_it()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("create", self.calls())
        self.assertTrue(os.path.exists(os.path.join(self.state, "exists")))

    def test_it_asks_before_creating(self):
        """So a re-run of a workflow that already published is not a conflict."""
        self.story()
        self.run_it()
        self.assertEqual(self.calls()[0], "view")


class ARunThatAlreadyPublished(Base):
    """`gh release create` fails with "release already exists", so re-running
    the workflow -- the one remedy available to a human looking at a red
    publish -- used to fail too. A release that is already there is success."""

    def test_an_existing_release_is_success_not_a_conflict(self):
        self.story(exists=True)
        r = self.run_it()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("already there", r.stdout)

    def test_it_does_not_try_to_create_a_second_one(self):
        self.story(exists=True)
        self.run_it()
        self.assertNotIn("create", self.calls(), self.calls())


class TheAnswerArrivedAfterTheWrite(Base):
    """v0.18.1, 2026-12-10: HTTP 500 at 17:08:19, release published 17:08:18.

    The create genuinely failed as far as the exit code goes, and the release
    genuinely exists. Reading the HTTP code out of stderr would mean keeping a
    parser in step with whatever gh prints; asking whether the release is there
    is a question with an authoritative answer."""

    def test_a_failed_create_that_landed_is_treated_as_published(self):
        self.story(fail_creates=1, creates_anyway=True)
        r = self.run_it()
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertIn("the release for v9.9.9 is there", r.stdout)

    def test_it_does_not_retry_once_it_knows_the_release_exists(self):
        """A second create would fail with "already exists" and turn a published
        release back into a red step -- the original bug, one layer down."""
        self.story(fail_creates=1, creates_anyway=True)
        self.run_it()
        self.assertEqual(self.calls().count("create"), 1, self.calls())

    def test_without_the_ask_this_story_would_fail(self):
        """The same 500, with nothing written. If the script passed this one
        too, it would be passing everything rather than asking anything."""
        self.story(fail_creates=4, creates_anyway=False)
        r = self.run_it(tries=4)
        self.assertEqual(r.returncode, 1)


class ATransientFailureIsRetried(Base):

    def test_a_create_that_fails_once_still_publishes(self):
        self.story(fail_creates=1)
        r = self.run_it()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.calls().count("create"), 2, self.calls())

    def test_it_gives_up_after_the_configured_number_of_tries(self):
        self.story(fail_creates=99)
        r = self.run_it(tries=3)
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.calls().count("create"), 3, self.calls())

    def test_giving_up_says_nothing_published_and_how_to_finish(self):
        """The tag is already pushed by this point and cannot be taken back, so
        the failure has to leave behind the command that completes it."""
        self.story(fail_creates=99)
        r = self.run_it(tries=2)
        self.assertIn("nothing has published", r.stderr)
        self.assertIn("gh release create v9.9.9", r.stderr)


class TheWorkflowUsesIt(unittest.TestCase):

    def yaml(self):
        with open(os.path.join(APP, ".github", "workflows", "release.yaml")) as f:
            return f.read()

    def test_the_publish_step_calls_the_script(self):
        self.assertIn("scripts/publish-release.sh", self.yaml())

    def test_no_bare_gh_release_create_is_left_in_the_workflow(self):
        """Inline is how it got here: four lines of yaml nothing could test."""
        for line in self.yaml().splitlines():
            line = line.strip()
            if line.startswith("#"):
                continue
            self.assertNotIn("gh release create", line, line)

    def test_publish_still_waits_for_the_gate(self):
        """The two tags with no release are this working. A retry on the create
        must not be mistaken for permission to publish an untested tag."""
        self.assertRegex(self.yaml(), r"needs:\s*\[test,\s*docs\]")


if __name__ == "__main__":
    unittest.main()
