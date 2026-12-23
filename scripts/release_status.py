"""Which tags published, and which did not, and whether that was the gate.

    python3 scripts/release_status.py

A tag is pushed BEFORE its tests run -- pushing it is what starts them -- so a
tag whose gate refuses it stays behind as a permanent marker of a version that
never published. That is correct and will keep happening. What was missing is
any way to tell such a tag from one whose release was LOST, and the two look
identical from outside: a tag, and no release page.

The repository carried "`v0.5.0` and `v0.18.0` are tags with no GitHub Release
object" as an open question for six weeks. Answering it took thirty-odd API
calls by hand, and the answer was that both had failed their tests and the gate
had done exactly its job. The same reading also turned up a third tag nobody
was looking for -- v0.18.1, whose run is red and whose release exists, because
GitHub returned HTTP 500 one second after creating it.

So the pairs this prints are the point, not the gaps:

    release?  run?     meaning
    yes       passed   released
    yes       failed   published despite a red run -- look at why
    no        failed   the gate refused it; expected, nothing to do
    no        passed   A RELEASE WAS LOST. This is the one that needs you.
    either    none     ? -- the run has aged out of retention, and ? is not a
                       pass: this script cannot tell you which case it was.

Needs `gh` authenticated. Read-only: it asks three questions and joins them
here.
"""
import json
import subprocess
import sys

RELEASED = "released"
DESPITE = "released, but its run is red"
REFUSED = "no release -- its gate refused it"
LOST = "NO RELEASE, and its gate passed"
UNKNOWN_RUN = "no run on record"

# The verdicts a reader has to act on. Everything else is either normal or
# history. `UNKNOWN_RUN` is deliberately NOT here: an absent run is rendered as
# unknown and never as a pass, but it is also not evidence of a problem, and a
# command that fails forever on tags old enough to have aged out of retention
# would be turned off within the week.
NEEDS_YOU = (LOST,)


def verdict(has_release, conclusion):
    """What one tag's (release, workflow conclusion) pair means.

    `conclusion` is None when no run is on record -- which is not the same as a
    run that failed, and must not be collapsed into one.
    """
    if conclusion is None:
        return f"{'released' if has_release else 'no release'} -- {UNKNOWN_RUN}"
    if has_release:
        return RELEASED if conclusion == "success" else DESPITE
    return REFUSED if conclusion != "success" else LOST


def reconcile(tags, releases, runs):
    """`[(tag, verdict)]` for every tag, oldest first.

    Pure: the three arguments are what `gh` and `git` answered, so the joining
    is testable without a network.
    """
    return [(t, verdict(t in releases, runs.get(t))) for t in tags]


def report(rows):
    """`(lines, needs_you)` -- what to print, and whether anything is wrong."""
    interesting = [(t, v) for t, v in rows if v != RELEASED]
    lines = [f"{len(rows)} tags, {sum(1 for _, v in rows if v.startswith('released'))} released."]
    if not interesting:
        lines.append("  every tag has a release and every run passed.")
        return lines, False
    lines.append("")
    width = max(len(t) for t, _ in interesting)
    for tag, v in interesting:
        mark = "!!" if v in NEEDS_YOU else "  "
        lines.append(f"  {mark} {tag:<{width}}  {v}")
    needs = [t for t, v in interesting if v in NEEDS_YOU]
    lines.append("")
    if needs:
        lines.append("A release was lost: the gate passed and no release exists.")
        lines.append("Re-run the release workflow for that tag; the publish step")
        lines.append("is idempotent, so a release already there is not an error.")
    else:
        lines.append("Nothing needs you. A tag whose gate refused it is the gate")
        lines.append("working: the tag is pushed before the tests run.")
    return lines, bool(needs)


def _gh(*args):
    r = subprocess.run(["gh", *args], capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        sys.exit(f"ERROR: gh {' '.join(args)} failed:\n{r.stderr.strip()}")
    return json.loads(r.stdout)


def main():
    tags = subprocess.run(["git", "tag", "--sort=v:refname"], capture_output=True,
                          text=True, timeout=60).stdout.split()
    if not tags:
        sys.exit("ERROR: no tags here. Run this from the repository.")
    releases = {r["tagName"] for r in _gh("release", "list", "--limit", "1000",
                                          "--json", "tagName")}
    # Newest first, so the first sighting of a tag is its latest run -- which is
    # what a re-run would have changed.
    runs = {}
    for r in _gh("run", "list", "--workflow", "release.yaml", "--limit", "400",
                 "--json", "headBranch,conclusion"):
        runs.setdefault(r["headBranch"], r["conclusion"])

    lines, needs = report(reconcile(tags, releases, runs))
    print("\n".join(lines))
    return 1 if needs else 0


if __name__ == "__main__":
    sys.exit(main())
