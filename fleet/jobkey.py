"""What counts as a job key, named once.

A sibling of `fleet/nudgetext.py` and `fleet/nudgeexit.py`, and here for the
third instance of the same family. `fleetnudge` has always held a pattern for
what it will accept as a job, and `fleetregister` held nothing at all: any
string became a registration file. So

    fleetregister alpha 111,222,333 <pid>

succeeded, read on the board as a healthy watcher, and refused EVERY nudge that
key would ever carry -- for a reason fixed at the moment of registration, hours
before there was any news to deliver. The watcher polled correctly throughout.
Twice with the same key, 2026-12-21 and 2026-12-22; the first reading was
`*** NOBODY ***` against a live and correct watcher, and neither session found
it -- both were told by a coordinator reading the board afterwards.

**One definition and one absence are not two copies**, which is why the usual
check for this family -- grep for the second copy -- found nothing to report.
The missing check is invisible to a search for duplication. What makes them a
pair is that one tool writes the credential and another spends it, and only one
of them ever said what a credential looks like.

A key may be a cluster job id (`123456`), an array task (`123456_7`), or a
`--local` label (`nightly-build`), so the pattern is deliberately wider than any
site's job-id syntax. It is a character class and a length, not a grammar: its
job is to refuse what cannot be delivered to or safely put in a filename, not to
judge whether a scheduler would recognize it.

**Not to be unified with `JOB_RE` in `bin/fleetwatch`.** That one is built from
the site's `job_id_re` and pulls ids OUT of a command line -- a different
question (what might this text be referring to) with a different right answer,
and one that must stay site-configurable. Merging them would make this pattern
site-dependent and that one permissive. They look alike and are not.

`--clear` does NOT check a key against this, on purpose: the rows that need
clearing most are the ones written before this check existed, and clearing one
is the remedy a reader is pointed at. A validator on the remedy strands exactly
the rows it was added to clean up.
"""
import re
import sys

PATTERN = r"[A-Za-z0-9][A-Za-z0-9_.:+\[\]-]{0,63}"
RE = re.compile(PATTERN)


def ok(job):
    """Whether `fleetnudge` could ever deliver to this key."""
    return bool(RE.fullmatch(job or ""))


def why(job):
    """The refusal, in the words the person running the command needs."""
    return ("job %r is not a job key: fleetnudge would refuse every nudge it "
            "ever carried, and the refusal is fixed now, not when there is news. "
            "A key is 1-64 characters, starts with a letter or digit, and holds "
            "only letters, digits and _ . : + [ ] - (no commas: one row per job, "
            "and one `fleetregister` call each)." % (job,))


if __name__ == "__main__":
    # `bin/fleetregister` is shell and asks this module rather than carrying a
    # second copy of the pattern -- the same way it already asks `fleet.config`
    # for the state directory, so bash and python cannot disagree.
    arg = sys.argv[1] if len(sys.argv) > 1 else ""
    if ok(arg):
        sys.exit(0)
    sys.stderr.write(why(arg) + "\n")
    sys.exit(1)
