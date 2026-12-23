"""Test helpers: a throwaway configuration, and bin/ tools loaded as modules.

The tools read fleet.toml at import time, so every tool is imported with
FLEET_CONFIG pointing at a temporary directory -- never at the real one.
"""
import importlib.machinery, importlib.util, os, sys, tempfile, textwrap, tomllib

# No bytecode caches. A cache is revalidated by source mtime (whole seconds) and
# size, so an edit and its revert inside one second at equal size -- routine when
# breaking a guard to prove its test fails -- runs the stale edited code. Seen
# 2026-09-13: the result of an earlier edit reported against the restored file.
sys.dont_write_bytecode = True

APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if APP not in sys.path:
    sys.path.insert(0, APP)

BASE_TOML = """
[paths]
state = "{state}"

# A NAME, because the fleet-membership rule is unreachable without one. `belongs`
# includes everything when the fleet has no name of its own, so a fixture with no
# `[fleet].name` tests the permissive branch and only that -- every pane passes,
# the exclusion never runs, and the suite reports a pass on a guard it never
# reached. Added 2026-10-20 with the strict flip, after the flip's own tests went
# green against a nameless fixture.
[fleet]
name = "testfleet"

[colors]
alpha = "red"
beta  = "blue"

[cluster.testcluster]
ssh_host     = "nowhere.invalid"
user         = "tester"
job_id_re    = "[0-9]{{6,9}}"
held_reasons = ["JobHeldUser", "JobHeldAdmin"]

[owners]
"/proj-a-sweep" = "alpha-runs"
"/proj-a"       = "alpha"
"""

class FakeConfig:
    """A config dir with fleet.toml, a state dir and a briefs dir, set as FLEET_CONFIG."""
    def __init__(self, toml=None, briefs=("alpha",)):
        self._tmp = tempfile.TemporaryDirectory(prefix="fleet-test-")
        self.root = self._tmp.name
        self.config = os.path.join(self.root, "config")
        self.state = os.path.join(self.root, "state")
        os.makedirs(os.path.join(self.config, "briefs"))
        os.makedirs(self.state)
        with open(os.path.join(self.config, "fleet.toml"), "w") as f:
            f.write(textwrap.dedent(toml if toml is not None else BASE_TOML)
                    .format(state=self.state))
        for b in briefs:
            with open(os.path.join(self.config, "briefs", f"{b}.md"), "w") as f:
                f.write("# brief\n")
        self._old = os.environ.get("FLEET_CONFIG")
        os.environ["FLEET_CONFIG"] = self.config

    def close(self):
        if self._old is None:
            os.environ.pop("FLEET_CONFIG", None)
        else:
            os.environ["FLEET_CONFIG"] = self._old
        self._tmp.cleanup()

REAL_CONFIG = os.path.realpath(os.path.expanduser("~/.config/fleet"))
REAL_STATE = os.path.realpath(os.path.expanduser("~/.local/state/fleet"))


def why_this_is_not_a_fixture():
    """The reason loading a tool here would touch the real fleet, or None.

    The tools read `fleet.toml` AT IMPORT TIME, so by the time a test has a
    module object the reading is already done -- against whatever `FLEET_CONFIG`
    said at that moment, including nothing. A test that forgets its `FakeConfig`
    does not fail: it passes, against the developer's own fleet, and it is the
    three-way suite run that eventually notices, somewhere else, hours later.
    Three slips of that shape in one day (2026-12-14) is what this is for.

    An unset `FLEET_CONFIG` and one pointing at the real directory are the same
    mistake with different spellings, so both are refused. So is a fixture whose
    `fleet.toml` leaves `paths.state` to its default: the config directory is
    then a fixture and the STATE directory is still `~/.local/state/fleet`, and
    half a fixture is the version that looks right while writing real files.
    """
    here = os.environ.get("FLEET_CONFIG")
    if not here:
        return ("FLEET_CONFIG is not set, so the tool would read the real "
                "~/.config/fleet. Build a FakeConfig before load_tool()")
    if os.path.realpath(os.path.expanduser(here)) == REAL_CONFIG:
        return f"FLEET_CONFIG points at the real configuration ({here})"

    toml = os.path.join(os.path.expanduser(here), "fleet.toml")
    if not os.path.exists(toml):
        return None          # the tool will refuse too; that may be the test
    try:
        with open(toml, "rb") as f:
            cfg = tomllib.load(f)
    except (OSError, tomllib.TOMLDecodeError):
        return None          # a fixture deliberately unreadable is the tool's
                             # problem to report, and it is still a fixture
    state = cfg.get("paths", {}).get("state")
    if not state:
        return (f"{toml} sets no paths.state, so the tool would write to the "
                f"real {REAL_STATE}")
    if os.path.realpath(os.path.expanduser(state)) == REAL_STATE:
        return f"{toml} points paths.state at the real state directory"
    return None


def load_tool(name):
    """Import bin/<name> (no .py extension) as a fresh module."""
    bad = why_this_is_not_a_fixture()
    if bad:
        raise RuntimeError(
            f"refusing to import bin/{name} against the real fleet: {bad}.\n"
            f"No test may read or write the real configuration or the real "
            f"state directory (CLAUDE.md).")
    path = os.path.join(APP, "bin", name)
    loader = importlib.machinery.SourceFileLoader(f"tool_{name}", path)
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod
