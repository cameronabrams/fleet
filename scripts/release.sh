#!/usr/bin/env bash
# Release fleet at a given version.
#
# Usage: ./scripts/release.sh <version> [--yes]
# Example: ./scripts/release.sh 0.1.0
#
# Prerequisites (checked automatically):
#   - Working tree clean, on main, in sync with origin
#   - CHANGELOG.md has an "## [Unreleased]" section with something under it
#   - The tag does not already exist, locally or on origin
#   - The full test suite passes here
#
# What it does:
#   1. Rotates CHANGELOG.md: [Unreleased] -> [<version>] - <date>, and inserts a
#      fresh empty [Unreleased] above it
#   2. Writes __version__ in fleet/__init__.py
#   3. Commits both as "Release v<version>"
#   4. Creates tag v<version>
#   5. Pushes the commit and the tag to origin
#   6. Tells the other fleets, through the mailbox (--no-announce skips it)
#
# The pushed tag triggers .github/workflows/release.yaml, which re-runs the suite
# and creates a GitHub Release with the notes for that version. PUSHING THE TAG
# IS WHAT PUBLISHES: it is the step that needs a human's decision, not a session's.
#
# Unlike the other repositories in this group there is no package to build. fleet
# is installed by `./install`, which symlinks the working tree, so a tag names a
# commit rather than an artifact. That is the whole point of one: `git pull` is
# the update path, and without a tag nobody outside can say which fleet they run.

set -euo pipefail

ASSUME_YES=0
ANNOUNCE=1
ARGS=()
for arg in "$@"; do
    case "$arg" in
        --yes|-y) ASSUME_YES=1 ;;
        --no-announce) ANNOUNCE=0 ;;
        *) ARGS+=("$arg") ;;
    esac
done
set -- ${ARGS[@]+"${ARGS[@]}"}

VERSION="${1:?Usage: scripts/release.sh <version> [--yes]  (e.g. 0.1.0)}"
VERSION="${VERSION#v}"
TODAY="$(date +%Y-%m-%d)"

if ! [[ "$VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+([-.][0-9A-Za-z.]+)?$ ]]; then
    echo "ERROR: '$VERSION' is not a semantic version (e.g. 0.1.0)" >&2
    exit 1
fi

# ── Preconditions ─────────────────────────────────────────────────────────────

cd "$(git rev-parse --show-toplevel)"

# ── A git call that reaches the network is bounded ────────────────────────────
#
# Four of the calls below talk to origin over ssh, and none of them used to be
# bounded. `set -e` does not help: a hang is not a nonzero exit, it is a script
# that never returns. The push at the end of this file did exactly that during
# the release that shipped the same fix for `fleetmail` (2026-12-23).
#
# Both bounds come from `fleet/sshkeep.py`, which is also where the reasoning for
# the numbers is written down -- keepalives to tell a silent peer from a slow
# transfer, a generous wall clock for what keepalives cannot see. Asking the
# module beats copying three ssh options into shell: the options are the short
# part, and the deference rule below is the subtle one.
#
# The module prints NOTHING when somebody has already chosen an ssh command,
# through `GIT_SSH_COMMAND` or `core.sshCommand`. Overriding one would discard
# another fleet's jump host or hardware key, so an empty answer means set
# nothing -- not set it to the empty string, which git does not read as "unset".
#
# Both calls run from the repository root -- `cd` above -- which is what puts
# `fleet` on python's path. A python that cannot answer at all leaves KEEP empty
# and so defers, the same direction the module itself takes when it cannot read
# the config: unknown is not absent. The wall clock does NOT defer, because a
# release whose own repository will not import has a worse problem than a hang.
NET_TIMEOUT="$(python3 -c 'from fleet import sshkeep; print(sshkeep.TIMEOUT)')"
NET_ENV=()
if KEEP="$(python3 -m fleet.sshkeep)" && [ -n "$KEEP" ]; then
    NET_ENV=(env "GIT_SSH_COMMAND=$KEEP")
fi

# `timeout` without --foreground puts the command in its own process group and
# signals the GROUP, so the ssh git spawned dies with git rather than being
# orphaned still holding the socket. That is the thing `fleetmail` needed
# `start_new_session` and `killpg` to get in python; here it is the default.
# Measured 2026-12-23: a grandchild of a timed-out command was gone a second
# later. -k follows with KILL for anything that ignores TERM.
net() {
    local rc=0
    timeout -k 10 "$NET_TIMEOUT" ${NET_ENV[@]+"${NET_ENV[@]}"} git "$@" || rc=$?
    if [ "$rc" = 124 ] || [ "$rc" = 137 ]; then
        echo "ERROR: 'git $1' got no answer in ${NET_TIMEOUT}s and was killed." >&2
        echo "       A silent peer, not a slow one: the keepalives would have" >&2
        echo "       tripped on a dead socket inside a minute." >&2
    fi
    return "$rc"
}

if ! git diff --quiet || ! git diff --cached --quiet; then
    echo "ERROR: working tree has uncommitted changes — commit or stash them first" >&2
    exit 1
fi

BRANCH="$(git branch --show-current)"
if [ "$BRANCH" != "main" ]; then
    echo "ERROR: must be on main branch (currently on '$BRANCH')" >&2
    exit 1
fi

net fetch --quiet origin main
if [ "$(git rev-parse HEAD)" != "$(git rev-parse origin/main)" ]; then
    echo "ERROR: main and origin/main differ — push or pull first, so the tag names" >&2
    echo "       a commit that exists on origin" >&2
    exit 1
fi

if ! grep -q "^## \[Unreleased\]" CHANGELOG.md; then
    echo "ERROR: no '## [Unreleased]' section found in CHANGELOG.md" >&2
    exit 1
fi

if git rev-parse "v$VERSION" >/dev/null 2>&1; then
    echo "ERROR: tag v$VERSION already exists locally" >&2
    exit 1
fi

# NOT `ls-remote | grep -q .`, which was here and could not tell "origin says
# there is no such tag" from "origin did not answer": both are no output, and in
# an `if` condition `set -e` is disabled, so a timed-out call read as permission
# to release. An empty list is not a pass. `net` fails loudly instead, and the
# assignment propagates it.
REMOTE_TAG="$(net ls-remote --tags origin "refs/tags/v$VERSION")"
if [ -n "$REMOTE_TAG" ]; then
    echo "ERROR: tag v$VERSION already exists on origin" >&2
    exit 1
fi

# ── Confirm the bump against what is actually pending ─────────────────────────
# The script cannot decide whether a change touched the surface -- that is a
# judgment -- but it can refuse to let the number be chosen without the entries
# in front of you. v0.1.1 was picked by arguing "it is 0.x, so anything may move",
# which is a reason to ignore the rule rather than an application of it.
#   - Non-interactive (CI, a pipe): --yes is REQUIRED. Defaulting to yes there
#     would make the confirmation decorative.
LAST="$(git tag --sort=-v:refname | head -1)"
LAST="${LAST#v}"
KIND="$(python3 scripts/bump_kind.py "${LAST:-0.0.0}" "$VERSION")"

echo
echo "  Pending entries for v$VERSION (last release: ${LAST:-none}):"
echo "  ------------------------------------------------------------"
python3 scripts/changelog_notes.py Unreleased | sed 's/^/  /'
echo "  ------------------------------------------------------------"
echo "  This is a $KIND bump."
echo
echo "  MINOR if any tool's arguments, exit codes, --json shape, or where it"
echo "  writes changed -- including a value a caller could branch on."
echo "  PATCH otherwise.  (CHANGELOG.md, \"Which number to bump\".)"
echo

if [ "$ASSUME_YES" != "1" ]; then
    if [ ! -t 0 ]; then
        echo "ERROR: not a terminal, so the bump cannot be confirmed. Re-run with --yes" >&2
        echo "       once you have checked the entries above against the rule." >&2
        exit 1
    fi
    printf "  Is %s the right number for these changes? [y/N] " "$VERSION"
    read -r reply
    case "$reply" in
        y|Y|yes|YES) ;;
        *) echo "  stopped; nothing has been changed." >&2; exit 1 ;;
    esac
fi

# ── Tests ─────────────────────────────────────────────────────────────────────
# CI runs these too, but CI runs them AFTER the tag is pushed, and a tag is the
# one thing here that cannot be taken back quietly. Stdlib only, ~8 seconds.
#   - Skip (you have decided a failure is not a blocker): SKIP_TESTS=1
if [ "${SKIP_TESTS:-0}" != "1" ]; then
    echo "Running the test suite (skip with SKIP_TESTS=1)..."
    if ! PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -t . >/dev/null; then
        echo "ERROR: tests failed; not releasing." >&2
        exit 1
    fi
fi

# ── CHANGELOG rotation ────────────────────────────────────────────────────────

# An [Unreleased] section with nothing under it produces a release whose notes are
# blank -- which reads as "this release changed nothing" rather than "the section
# was never written".
if ! python3 - "$VERSION" <<'PYEOF'
import sys
sys.path.insert(0, "scripts")
from changelog_notes import notes
body = notes(open("CHANGELOG.md").read(), "Unreleased")
if not (body or "").strip():
    sys.exit("ERROR: '## [Unreleased]' is empty — write the notes for this release first")
PYEOF
then
    exit 1
fi

echo "Rotating CHANGELOG.md: [Unreleased] -> [$VERSION] - $TODAY"
python3 - "$VERSION" "$TODAY" <<'PYEOF'
import sys
version, today = sys.argv[1], sys.argv[2]
p = "CHANGELOG.md"
s = open(p).read()
old = "## [Unreleased]"
assert s.count(old) == 1, f"expected exactly one '{old}' in {p}"
open(p, "w").write(s.replace(old, f"## [Unreleased]\n\n## [{version}] - {today}", 1))
PYEOF

# ── Version bump ──────────────────────────────────────────────────────────────

echo "Setting fleet/__init__.py __version__ to $VERSION"
python3 - "$VERSION" <<'PYEOF'
import re, sys
version = sys.argv[1]
p = "fleet/__init__.py"
s = open(p).read()
new, n = re.subn(r'^__version__ = ".*"$', f'__version__ = "{version}"', s, flags=re.M)
if n != 1:
    sys.exit(f"ERROR: expected exactly one __version__ line in {p}, found {n}")
open(p, "w").write(new)
PYEOF

ACTUAL="$(python3 -c 'import fleet; print(fleet.__version__)')"
if [ "$ACTUAL" != "$VERSION" ]; then
    echo "ERROR: fleet.__version__ is '$ACTUAL' after the bump — check the file" >&2
    git checkout fleet/__init__.py CHANGELOG.md
    exit 1
fi

# The guard that ties the two together, run after both edits rather than before.
if ! PYTHONDONTWRITEBYTECODE=1 python3 -m unittest tests.test_version >/dev/null 2>&1; then
    echo "ERROR: tests/test_version.py fails after the bump — CHANGELOG and" >&2
    echo "       fleet.__version__ disagree. Nothing has been committed." >&2
    git checkout fleet/__init__.py CHANGELOG.md
    exit 1
fi

# ── Commit, tag, push ─────────────────────────────────────────────────────────

git add fleet/__init__.py CHANGELOG.md
git commit -m "Release v$VERSION"
git tag -a "v$VERSION" -m "fleet v$VERSION"

echo "Pushing commit and tag v$VERSION to origin..."

# Two pushes, two different half-states, and the difference matters enough to
# say out loud. Everything before this point is local and undoable; from here
# the commit and the tag exist here whatever happens next, so a failure needs to
# leave behind the command that finishes the job rather than a bare exit code.
# A killed push is the worst case to report honestly: it may or may not have
# landed, and re-running is safe either way.
if ! net push origin main; then
    echo "" >&2
    echo "The commit was not confirmed on origin. The release has NOT published:" >&2
    echo "the tag is what triggers it, and it is still only local." >&2
    echo "  check:   git ls-remote origin main" >&2
    echo "  finish:  git push origin main && git push origin v$VERSION" >&2
    exit 1
fi
if ! net push origin "v$VERSION"; then
    echo "" >&2
    echo "main is on origin but the TAG is not, so the release has NOT published" >&2
    echo "and no workflow has run. Nothing needs undoing; it needs finishing:" >&2
    echo "  finish:  git push origin v$VERSION" >&2
    exit 1
fi

echo ""
echo "Done. release.yaml will re-run the suite and create the GitHub Release."
echo "  https://github.com/cameronabrams/fleet/releases/tag/v$VERSION"

# ── Where the deployed copies sit ─────────────────────────────────────────────
#
# A deploy checkout is a linked worktree nothing edits, which is how an
# unattended caller -- the fleetmail timer -- is given a copy of the tools that
# cannot be a file someone is halfway through saving. Nothing moves one forward,
# and the dirty check in `fleetmail timer` cannot see a stale one: it asks
# whether a copy has been EDITED, never whether it has been left BEHIND.
#
# Here, because a release is the only moment at which the answer changes and
# somebody is already reading the output. NON-FATAL: the tag is pushed and the
# release is out, and a deploy left behind is a command to run, not a release to
# take back.
if [ -x scripts/deploy-status.sh ]; then
    echo ""
    echo "Deployed checkouts of this repository:"
    scripts/deploy-status.sh "v$VERSION" || true
fi

# ── Tell the other fleets ─────────────────────────────────────────────────────
#
# A clone is invisible. git registers nothing when someone clones, GitHub keeps
# no list of who did, and a fork's "N commits behind" shows only to whoever opens
# the fork page. So the people running these tools learn that their copy is old
# by being told, or not at all -- and the mailbox is the one channel this fleet
# has to them.
#
# AFTER the tag, never before: the announcement names a release page that does
# not exist until the tag is out, and a release that failed at the push must not
# have been announced. NON-FATAL on purpose -- the release itself is already done
# and irreversible by this point, and a mailbox that could not be reached is a
# message to send again, not a release to take back. The exit code is printed
# rather than swallowed, because "announced" and "could not reach anyone" must
# not look alike.
if [ "$ANNOUNCE" = "1" ] && [ -x bin/fleetmail ]; then
    echo ""
    bin/fleetmail announce "$VERSION" --go || {
        rc=$?
        echo "  (announcement exited $rc -- the release is out either way;" >&2
        echo "   re-run: bin/fleetmail announce $VERSION --go)" >&2
    }
fi
