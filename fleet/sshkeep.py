"""How a git call over the network is bounded, named once.

Two bounds, and they answer different questions.

KEEPALIVES tell a silent peer from a slow transfer, which a clock cannot. A
large legitimate transfer keeps the socket busy and never trips them; a dead
peer trips them in about a minute whatever its size. That is the right
instrument for the failure actually seen: a `git pull` in `fleetmail` held an
ESTABLISHED socket to an endpoint that had gone away -- nothing queued either
way, the peer silent -- and no layer bounded the wait. Not systemd
(`TimeoutStartUSec=infinity` is the `Type=oneshot` default), not ssh, not git.
The fetch sat 78 minutes having printed nothing (2026-12-14).

A WALL CLOCK is the backstop for everything keepalives cannot see -- a peer that
answers but never finishes, a hung credential helper, a filesystem that stopped
responding. Generous on purpose: the git calls on this fleet finish in under a
second, so 900s is three orders of magnitude of headroom and still a bound. 124
is the shell's convention for "killed by a timeout", and it is not a code git
itself returns.

Here rather than in either caller because there are now two, in two languages.
`bin/fleetmail` bounds an unattended fetch; `scripts/release.sh` bounds a fetch,
an `ls-remote` and two pushes, one of which hung during the very release that
shipped the fleetmail fix (2026-12-23). The ssh options are a small enough
string that a second copy looks harmless, and the reasoning above is the part
that must not be written twice -- a tuned value in one place and an untuned one
in the other is the shape this repository keeps finding.

**`fleetinit`'s `ConnectTimeout` is not a copy of this**, though it looks like
one. That is a single interactive ssh reading one file, with no BatchMode
because a human may have to answer a passphrase, and it wants an unreachable
host to fail in seconds. Keepalives answer a different question -- a transfer
that already started and a peer that went quiet mid-way -- and folding the two
together would put a ten-second patience on a legitimate long fetch.

**The deference below is the same decision, so it lives here too.** Making bash
re-derive "has somebody already chosen an ssh command" would copy the one piece
of this that is subtle rather than the one piece that is short.
"""
import os
import subprocess
import sys

COMMAND = "ssh -o ConnectTimeout=15 -o ServerAliveInterval=15 -o ServerAliveCountMax=4"

TIMEOUT = 900
TIMED_OUT = 124


def someone_elses(cwd=None):
    """Whether this checkout already has an ssh command somebody chose.

    `GIT_SSH_COMMAND` OVERRIDES `core.sshCommand`, so setting it unconditionally
    would silently discard a wrapper another fleet configured -- a custom
    identity, a jump host, a hardware key. Deferring costs those setups the
    keepalives; overriding costs them their authentication, and a fleet whose
    mail stops with an ssh error is worse off than one whose mail is slow.
    """
    if os.environ.get("GIT_SSH_COMMAND"):
        return True
    try:
        r = subprocess.run(["git", "config", "--get", "core.sshCommand"],
                           cwd=cwd or ".", capture_output=True,
                           text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return True          # cannot tell: do not overwrite what may be there
    return bool(r.stdout.strip())


def command_for(cwd=None):
    """The ssh command to set for a git call here, or None to set nothing.

    None and the empty string are not interchangeable to the caller: an empty
    `GIT_SSH_COMMAND` is not "unset" to git, so a caller that writes one
    through has overridden the wrapper it meant to defer to.
    """
    return None if someone_elses(cwd) else COMMAND


if __name__ == "__main__":
    # `scripts/release.sh` is shell and asks this module rather than carrying a
    # second copy -- the same way `bin/fleetregister` asks `fleet.jobkey`.
    #
    # Prints the command on stdout, or NOTHING when somebody else has chosen
    # one. An empty line is the whole answer in that case, and the caller must
    # test for it rather than exporting what it got: see command_for above.
    # Exits 0 either way; "defer" is an answer, not a failure.
    print(command_for(os.getcwd()) or "")
    sys.exit(0)
