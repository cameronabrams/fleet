"""`~/.local/bin` on `PATH`, for tools that run anywhere but a login shell.

A systemd user unit's `PATH` is only the system directories --
`/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin` on this machine -- and
`claude` is installed in `~/.local/bin`. Every tool here that shells out to
`claude` therefore has to put that directory back before it does.

Observed twice, and the second time is why this is a module rather than a line.

- 2026-09-16, `fleetnudge`: the tool could not resolve `claude` at all, and
  said so.
- 2026-12-23, `fleetboard` under the new `fleetserve.service`: the board ran,
  drew a full screen, and rendered **every session's state, version and working
  directory as `?`**, because `claude agents --json` is the authority on all
  three. The board was behaving exactly as designed -- absence is rendered and
  never passes for a pass -- and that is what makes this worth naming: a board
  that is honestly blind is still blind, and nothing on the page connected
  thirty `?` marks to one missing directory. It was found by looking at the
  served page, not by anything failing.

Only PATH lookups move. Sibling tools are resolved from the running file's own
directory on purpose (see `BIN` in any of them), so this cannot change which
`fleetwatch` a board reads -- only where `claude` is found.
"""
import os


def ensure(env=None):
    """Put `~/.local/bin` first on `PATH`, once. Returns the new value.

    With no argument it edits `os.environ`, which is what a tool wants at
    import. Given a dict it edits that instead, for a subprocess environment.
    """
    env = os.environ if env is None else env
    mine = os.path.expanduser("~/.local/bin")
    parts = (env.get("PATH") or "/usr/local/bin:/usr/bin:/bin").split(os.pathsep)
    if parts and parts[0] == mine:
        return env["PATH"]
    env["PATH"] = os.pathsep.join([mine] + [p for p in parts if p != mine])
    return env["PATH"]
