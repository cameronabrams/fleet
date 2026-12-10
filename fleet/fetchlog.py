"""What became of each scheduled fetch, kept by `fleetmail` itself.

systemd answers "did the LAST run fail?" and nothing else. For a timer-driven
oneshot it keeps no count of consecutive failures, so a fetcher that has failed
every time for a day is indistinguishable from one that failed once, thirty
seconds ago, because a router rebooted. Those two want opposite responses from
a human, and the board could not tell them apart.

So `fleetmail` keeps the count itself.

TWO RULES, and each exists because its opposite was the tempting shortcut.

**A hand-run fetch does not clear the timer's streak.** `fleetmail fetch` typed
in a shell is a real fetch and its outcome is recorded, but it is recorded as
attended, and the streak counts only unattended runs. Otherwise the first thing
a human does when the board says "failed" -- run it by hand to see -- would
reset the very number that told them something was wrong, and a timer broken
for a day would report a clean streak the moment anyone looked at it.
systemd sets INVOCATION_ID in the environment of a unit's own processes and
nothing else does, so the two are told apart by fact rather than by guess.

**An absent history is not a history of successes.** No file means no run has
recorded itself yet -- an old install, or a state directory just created -- and
the readers of this module get None for the streak, never 0. A fetcher whose
history cannot be read must not be reported as a fetcher that has never failed.

The file is a bounded ring. A history that grew without limit would become the
same defect this fleet keeps finding: a number nobody can act on, in a file
nobody can read. Fifty runs is several days of a five-minute timer and long
enough to say how long a streak has been running.
"""
import json, os, tempfile, time

MAX_RUNS = 50
NAME = "fetch-history.json"


def path(state):
    return os.path.join(state, NAME)


def unattended(env=None):
    """Whether this process is one of a systemd unit's own.

    `INVOCATION_ID` is set by systemd in the environment of the processes it
    starts for a unit, and is unique per run. A shell does not have it.
    """
    env = os.environ if env is None else env
    return bool(env.get("INVOCATION_ID"))


def read(state):
    """(runs, error). Newest last.

    `(None, None)` is the ABSENT case and means no run has recorded itself.
    `(None, "...")` is a file that exists and could not be used, which is a
    different thing and must never be rendered as the first.
    """
    p = path(state)
    if not os.path.exists(p):
        return None, None
    try:
        with open(p) as f:
            d = json.load(f)
    except (OSError, ValueError) as e:
        return None, f"{p}: {e}"
    runs = d.get("runs")
    if not isinstance(runs, list):
        return None, f"{p}: no 'runs' list"
    return runs, None


def record(state, code, now=None, env=None):
    """Append one outcome and trim. Returns the error, or None.

    Never raises: a mailbox fetch that worked must not be reported as a failure
    because its bookkeeping could not be written. The caller says so instead.
    """
    runs, err = read(state)
    if err:
        runs = []            # unusable history: start one rather than lose the run
    runs = list(runs or [])
    runs.append({"at": int(now if now is not None else time.time()),
                 "code": int(code),
                 "unattended": unattended(env)})
    runs = runs[-MAX_RUNS:]
    try:
        os.makedirs(state, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=state, prefix=".fetch-history-")
        with os.fdopen(fd, "w") as f:
            json.dump({"runs": runs}, f, indent=1)
        os.replace(tmp, path(state))
    except OSError as e:
        return str(e)
    return None


def streak(runs):
    """(failures_in_a_row, since_epoch) over UNATTENDED runs, newest first.

    `(None, None)` when no unattended run is on record: the timer has never run,
    or has never run since this file existed. That is not a streak of zero.
    `(0, None)` is a real answer: the newest unattended run succeeded.
    """
    if runs is None:
        return None, None
    un = [r for r in runs if r.get("unattended")]
    if not un:
        return None, None
    n, since = 0, None
    for r in reversed(un):
        if int(r.get("code") or 0) == 0:
            break
        n += 1
        since = r.get("at")
    return n, since
