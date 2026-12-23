"""Whether a copy of this repository is one a unit may safely be pointed at.

A generated systemd unit names the checkout it was generated FROM. That is what
makes a deployed copy work -- generate the unit there and it points there -- and
it is also the trap: generate it from the copy you develop in and the unit runs
your working tree, unattended, at every tick. On 2026-10-15 that was the
arrangement for `fleetmail`, and two ticks landed inside an editing window while
guards were being broken on purpose; both caught a coherent version by luck.

A dirty checkout is the one cheap, checkable symptom, so every tool that
generates a unit asks this before printing one. It lives here because the second
such tool arrived on 2026-12-23 (`fleetserve`) and a copied predicate is the
family this repository keeps finding: two derivations of one fact, agreeing for
a reason nobody wrote down.
"""
import subprocess


def being_edited(path):
    """Whether `path` sits in a checkout with uncommitted changes, or None.

    None when it is not a git checkout at all, or git cannot answer -- unknown,
    not clean, because the whole point of asking is that a wrong "no" is the
    dangerous direction. Callers warn on None exactly as they warn on True: a
    copy git cannot speak for is not a copy to point a unit at either.
    """
    try:
        r = subprocess.run(["git", "-C", path, "status", "--porcelain"],
                           capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:
        return None
    return bool(r.stdout.strip())
