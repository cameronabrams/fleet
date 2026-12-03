"""The ONE place fleet tools learn about the fleet they are running against.

Three layers, deliberately kept apart::

  application    this package and bin/            -- versioned, shareable
  configuration  $FLEET_CONFIG or ~/.config/fleet  -- what a human DECLARES
  state          [paths].state, ~/.local/state/fleet by default
                                                   -- what the tools OBSERVE

Configuration and state are the pair most easily conflated, and conflating them
is the mistake the fleet's re-arm ledgers made: their inventory was state
masquerading as configuration, so it rotted. Nothing observed at runtime belongs
in fleet.toml, and nothing a human declares belongs in the state directory.

Reads TOML with the stdlib `tomllib` on purpose. These tools are the recovery
path after a disk loss or power cycle, and a recovery tool that needs a package
installed before it can read its own configuration fails at exactly the moment
it is needed.
"""
import os
import tempfile
import re
import tomllib

class ConfigError(RuntimeError):
    pass

def config_dir():
    return os.path.expanduser(os.environ.get("FLEET_CONFIG", "~/.config/fleet"))

def load(required=True):
    path = os.path.join(config_dir(), "fleet.toml")
    if not os.path.exists(path):
        if required:
            raise ConfigError(
                f"no fleet configuration at {path}\n"
                f"  copy examples/fleet.example.toml there and edit it,\n"
                f"  or point FLEET_CONFIG at the directory holding fleet.toml")
        return {}
    with open(path, "rb") as f:
        return tomllib.load(f)

def state_dir(cfg=None):
    cfg = cfg if cfg is not None else load(required=False)
    return os.path.expanduser(cfg.get("paths", {}).get("state", "~/.local/state/fleet"))

def cluster(cfg, name=None):
    """A cluster section. With one cluster configured, `name` may be omitted."""
    cl = cfg.get("cluster", {})
    if not cl:
        raise ConfigError("fleet.toml has no [cluster.<name>] section")
    if name is None:
        if len(cl) != 1:
            raise ConfigError(f"several clusters configured ({', '.join(cl)}); name one")
        name = next(iter(cl))
    if name not in cl:
        raise ConfigError(f"no [cluster.{name}] in fleet.toml")
    c = dict(cl[name]); c.setdefault("name", name)
    return c

def owners(cfg):
    """WorkDir fragment -> session, in the ORDER written. First match wins, so put
    more specific fragments first. An unmatched path is UNATTRIBUTED, never guessed."""
    return list(cfg.get("owners", {}).items())


# What `/color` accepts. A value outside this set would be declared, never applied.
COLORS = ("red", "blue", "green", "yellow", "purple", "orange", "pink", "cyan")

def colors(cfg):
    """Session name -> declared color, from [colors]. Required for every member.

    Declared here rather than kept in a state-dir note because a `/clear` drops a
    session's agent-color record while keeping its name, so the transcript cannot
    be the source of truth for what the color SHOULD be. Duplicates are allowed:
    the human chooses the colors, and two sessions may share one."""
    out = dict(cfg.get("colors", {}))
    bad = {k: v for k, v in out.items() if v not in COLORS}
    if bad:
        raise ConfigError("[colors] values not accepted by /color: "
                          + ", ".join(f"{k}={v!r}" for k, v in bad.items())
                          + f" (allowed: {', '.join(COLORS)})")
    return out

def brief_path(name):
    """Where a session's brief must be. Required for every member."""
    return os.path.join(config_dir(), "briefs", f"{name}.md")

def brief_kind(name):
    """The `Kind:` a session's brief declares (repo, production, ...), or None.

    The brief is where a session's ROLE is written down, so it is the only place
    a tool can ask what a session is rather than guess from what it is called.
    `fleetnudge` already refuses to nudge a coordinator on this answer; `fleetsnap`
    records it, and names the fleet's coordinator from it.

    It lives here because it was written three times otherwise. The regex is
    deliberately loose -- briefs are prose, and the line is as often
    "a fleet session (kind: writing)" as a heading -- and it stops at the first
    word, so an unfilled template placeholder like `Kind: <repo | production>`
    yields None rather than the word "repo". None means the brief does not say,
    which is not the same as a brief that says something unexpected: callers get
    the word and decide, and nothing here maps an unknown kind onto a known one.
    """
    try:
        with open(brief_path(name), errors="replace") as f:
            m = re.search(r"(?i)\bkind\s*:\s*\**\s*([a-z]+)", f.read())
    except OSError:
        return None
    return m.group(1).lower() if m else None

def membership_problems(cfg, name, live_color=None, color_known=True):
    """What a fleet member is missing: [(kind, text, fix)]. Empty means complete.

    `live_color` is the session's current agent-color record (None if a /clear
    dropped it). Pass color_known=False when the caller cannot read it, so a
    missing record is not reported as a mismatch nobody can verify."""
    out = []
    if not os.path.isfile(brief_path(name)):
        out.append(("brief", f"no brief at {brief_path(name)}",
                    "write it from examples/brief.example.md"))
    want = colors(cfg).get(name)
    if not want:
        out.append(("color", "no [colors] entry in fleet.toml",
                    f'add  {name} = "<color>"  under [colors]'))
    elif color_known and live_color != want:
        out.append(("color", f"live color {live_color or 'NONE'}, declared {want}",
                    f"type  /color {want}  in its pane (a session cannot set its own)"))
    return out

_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")

def stopped(cfg):
    """Session name -> {"state": "parked"|"retired", "uuid", "since", "note"},
    from [parked.<name>] and [retired.<name>].

    Parking and retiring are human decisions, so they are declared here. The
    resume uuid is what the declaration is ABOUT: restores refuse to relaunch that
    transcript. A later session that reuses the name has a different uuid and is
    unaffected -- names are reused, transcripts are not."""
    out = {}
    for state in ("parked", "retired"):
        for name, rec in cfg.get(state, {}).items():
            if not isinstance(rec, dict):
                raise ConfigError(f"[{state}.{name}] must be a table with uuid and since")
            uuid, since = rec.get("uuid", ""), rec.get("since", "")
            if not _UUID.fullmatch(str(uuid)):
                raise ConfigError(f"[{state}.{name}] uuid must be a full session uuid, got {uuid!r}")
            if not since:
                raise ConfigError(f"[{state}.{name}] needs since = \"YYYY-MM-DD\"")
            if name in out:
                raise ConfigError(f"{name!r} is both parked and retired")
            out[name] = {"state": state, "uuid": uuid, "since": str(since),
                         "note": rec.get("note", ""), "group": rec.get("group", ""),
                         "cwd": os.path.expanduser(rec.get("cwd", "")) if rec.get("cwd") else ""}
    return out

def stopped_uuids(cfg):
    """Resume uuid -> (name, state) for every parked or retired session."""
    return {v["uuid"]: (k, v["state"]) for k, v in stopped(cfg).items()}

def display_zone(cfg):
    """(zone name, where it came from) for showing times to the human.

    [human] timezone_file names a file holding the human's CURRENT zone, re-read on
    every run, for a human who travels; [human] timezone is a fixed zone. The file
    wins when it is readable and names a real zone. Otherwise UTC -- and the caller
    must label it, because an unlabeled time in the wrong zone reads as right."""
    from zoneinfo import ZoneInfo
    human = cfg.get("human", {})
    tried = []
    f = human.get("timezone_file")
    if f:
        path = os.path.expanduser(f)
        try:
            z = open(path).read().strip()
            ZoneInfo(z)
            return z, f"from {f}"
        except Exception as e:
            tried.append(f"{f}: {type(e).__name__}")
    z = human.get("timezone")
    if z:
        try:
            ZoneInfo(z)
            return z, "[human] timezone" + (f" ({'; '.join(tried)})" if tried else "")
        except Exception as e:
            tried.append(f"timezone {z!r}: {type(e).__name__}")
    return "UTC", "no usable [human] timezone" + (f" ({'; '.join(tried)})" if tried else "")

def events(tz):
    """Declared fleet events from <config>/events.toml: [(epoch, label, detail, has_time)].

    [[event]] date = "YYYY-MM-DD", time = "HH:MM" (optional), label, detail
    (optional). Times are in `tz`, the display zone. A date without a time is kept
    as a date: has_time False, epoch at that day's start."""
    import datetime
    from zoneinfo import ZoneInfo
    path = os.path.join(config_dir(), "events.toml")
    if not os.path.exists(path):
        return []
    with open(path, "rb") as f:
        data = tomllib.load(f)
    out = []
    for i, e in enumerate(data.get("event", [])):
        try:
            day = datetime.date.fromisoformat(str(e["date"]))
            label = str(e["label"])
        except (KeyError, ValueError) as err:
            raise ConfigError(f"events.toml event {i + 1}: needs date = \"YYYY-MM-DD\" and label ({err})")
        t = str(e.get("time", "")).strip()
        hh, mm = (0, 0)
        if t:
            try:
                hh, mm = (int(x) for x in t.split(":"))
            except ValueError:
                raise ConfigError(f"events.toml event {i + 1}: time must be HH:MM, got {t!r}")
        when = datetime.datetime(day.year, day.month, day.day, hh, mm, tzinfo=ZoneInfo(tz))
        out.append((when.timestamp(), label, str(e.get("detail", "")), bool(t)))
    return sorted(out)

CONTEXT_DEFAULTS = {
    "compact_above": 250_000,
    "clear_above": 500_000,
    "idle_minutes": 10,
    "compact_focus": "keep job ids, file paths, open decisions and commitments",
}

def context(cfg):
    """[context]: when fleetcontext recommends trimming a session, and what every
    /compact it types asks the summary to keep. Defaults apply per key."""
    raw = cfg.get("context", {})
    unknown = sorted(set(raw) - set(CONTEXT_DEFAULTS))
    if unknown:
        raise ConfigError(f"[context] unknown key(s): {', '.join(unknown)} "
                          f"(known: {', '.join(CONTEXT_DEFAULTS)})")
    out = dict(CONTEXT_DEFAULTS, **raw)
    for k in ("compact_above", "clear_above", "idle_minutes"):
        if not isinstance(out[k], int) or isinstance(out[k], bool) or out[k] < 0:
            raise ConfigError(f"[context] {k} must be a non-negative integer, got {out[k]!r}")
    if out["clear_above"] < out["compact_above"]:
        raise ConfigError("[context] clear_above must not be below compact_above")
    focus = out["compact_focus"]
    if not isinstance(focus, str) or "\n" in focus:
        raise ConfigError("[context] compact_focus must be one line of text")
    return out

BOARD_DEFAULTS = {
    "view": "auto",
    "compact_rows": 0,
    "color": "auto",
}
BOARD_VIEWS = ("auto", "compact", "full")
BOARD_COLORS = ("auto", "always", "never")

def board(cfg):
    """[board]: how fleetboard chooses a view, and whether it colors its output.

    `view` is `auto` by default, which picks compact or full from the terminal
    height READ AT DRAW TIME -- a pane that was resized under a running
    `--watch` gets the view its current size deserves. `compact` and `full` pin
    it; the command-line flags outrank both.

    `compact_rows` is an escape hatch and is normally 0, meaning "as many
    session rows as the pane has left". A fixed count is wrong at 25 rows and
    wrong again at 62, so it exists for a terminal whose reported size lies, not
    as a thing to tune.

    `color` is `auto`: colored to a terminal, plain to a pipe. `never` is the
    same as setting NO_COLOR in the environment, and `always` keeps the codes
    when the output is redirected -- for `less -R`, and for capturing what the
    screen actually looked like.
    """
    raw = cfg.get("board", {})
    unknown = sorted(set(raw) - set(BOARD_DEFAULTS))
    if unknown:
        raise ConfigError(f"[board] unknown key(s): {', '.join(unknown)} "
                          f"(known: {', '.join(BOARD_DEFAULTS)})")
    out = dict(BOARD_DEFAULTS, **raw)
    if out["view"] not in BOARD_VIEWS:
        raise ConfigError(f"[board] view must be one of {', '.join(BOARD_VIEWS)}, "
                          f"got {out['view']!r}")
    if out["color"] not in BOARD_COLORS:
        raise ConfigError(f"[board] color must be one of {', '.join(BOARD_COLORS)}, "
                          f"got {out['color']!r}")
    n = out["compact_rows"]
    # `isinstance(True, int)` is True, and `compact_rows = true` is a plausible
    # typo for a key that reads like a switch. It must not become 1 row.
    if not isinstance(n, int) or isinstance(n, bool) or n < 0:
        raise ConfigError(f"[board] compact_rows must be a non-negative integer, got {n!r}")
    return out


def write_verified(path, text, check=None):
    """Replace `path` with `text`, but only once the new content is known good.

    (ok, reason). Writes a temp file beside the target, parses THAT, runs
    `check(doc)` on the result, and only then `os.replace`. The live file is
    never in a broken state on disk.

    **The order is the whole point.** The obvious design -- write, then re-parse
    to confirm -- detects the damage correctly and prevents none of it: every tool
    parses this file when it runs, so anything invoked between the write and the
    check simply dies. A duplicate key raises `TOMLDecodeError` and takes the
    whole fleet's tooling down at once, which was measured rather than assumed
    (2026-10-20). Same check, same code, different position in the sequence, and
    the difference is between a failure made unreachable and one made legible
    afterwards.
    """
    d = os.path.dirname(path) or "."
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(dir=d, prefix=".fleet-write-")
        with os.fdopen(fd, "w") as f:
            f.write(text)
        with open(tmp, "rb") as f:
            doc = tomllib.load(f)
        if check is not None:
            why = check(doc)
            if why:
                return False, why
        os.replace(tmp, path)
        tmp = None
        return True, None
    except tomllib.TOMLDecodeError as e:
        return False, "the result would not parse, so nothing was written (%s)" % e
    except OSError as e:
        return False, "could not write beside %s (%s)" % (path, e.strerror or e)
    finally:
        if tmp and os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


_HEADER = "[%s]"


def declare(path, table, key, value):
    """Append `key = "value"` under an existing `[table]`. (ok, reason).

    **Appends; never regenerates.** There is no comment-preserving TOML writer in
    the standard library and this repository may not add a dependency, so a tool
    that rewrote this file would destroy the comments that say why each value is
    what it is -- 53 of 313 lines on the fleet this was written for. One inserted
    line touches nothing else.

    Refuses rather than guessing, in four ways, because the file it edits is the
    one every tool parses at startup:

    * a file that does not already parse is not touched -- a tool must not be
      what discovers somebody else's broken file by adding to it;
    * the header must match exactly one LINE that is exactly `[table]`, so a
      mention inside a comment or a string cannot be taken for the table;
    * an existing key with the same value succeeds and changes nothing;
    * an existing key with a DIFFERENT value refuses -- changing a declaration is
      not appending one, and the human made that one.
    """
    try:
        with open(path, "rb") as f:
            doc = tomllib.load(f)
    except tomllib.TOMLDecodeError as e:
        return False, "%s does not parse now; refusing to add to it (%s)" % (path, e)
    except OSError as e:
        return False, "cannot read %s (%s)" % (path, e.strerror or e)

    have = doc.get(table) or {}
    if key in have:
        if have[key] == value:
            return True, "already declared as %r" % (have[key],)
        return False, ("%s is already %r under [%s]; changing a declaration is not "
                       "appending one" % (key, have[key], table))

    with open(path) as f:
        lines = f.readlines()
    want = _HEADER % table
    at = [i for i, l in enumerate(lines) if l.strip() == want]
    if len(at) != 1:
        return False, ("found %d lines that are exactly %s; refusing to guess where "
                       "to put it" % (len(at), want))
    i = at[0] + 1
    new = lines[:i] + ['%s = "%s"\n' % (key, value)] + lines[i:]

    def reads_back(d):
        if (d.get(table) or {}).get(key) != value:
            return "the inserted line did not read back as intended"
        return None

    ok, why = write_verified(path, "".join(new), reads_back)
    return ok, why or ("%s = %r added under [%s]" % (key, value, table))


def updates(cfg):
    """`[updates]` -- a file some other program derives this machine's pending
    software updates into, or None when nothing is configured.

    The PATH lives here and not in the tool, because it names a host
    (`/var/lib/<hostname>-updates/status.json` on the machine this was written
    for) and this repository may not. Absent means the board shows nothing about
    updates, which is different from a configured source that failed: one was
    never asked for, the other could not be read.

    `stale_hours` bounds how old a check may be before it stops counting as
    current -- the producer is a daily timer, so the default allows a missed day
    and no more.
    """
    u = cfg.get("updates", {})
    path = u.get("status")
    if not path:
        return None
    return {"status": os.path.expanduser(path),
            "stale_hours": float(u.get("stale_hours", 36))}


def backup(cfg):
    """`[backup]` -- files some other program writes about this machine's backups,
    as a list of entries in configuration order, empty when none is configured.

    TWO SPELLINGS, one key. `[backup]` is a single entry and `[[backup]]` is an
    array of them; tomllib hands back a dict for the first and a list for the
    second, and both normalize to a list here so nothing downstream has to know
    which was written. TOML forbids mixing the two in one file, so there is no
    ambiguous case to resolve -- the parser raises before this is reached. A
    machine that gains a second repo should not have to rewrite the entry that
    was already working.

    Labels must differ. Two lines both reading `borg:` with different ages is
    the ambiguity this board exists to remove, and the morning it matters is
    the morning exactly one of them is red.

    Same shape and the same reason as `updates`: the paths name a host's own
    arrangement, so they live in configuration and not in this repository. Absent
    means the board says nothing about backups, which is silence by choice and is
    not the same as a configured source that could not be read.

    `last_archive` is the one that decides the alarm, and it must be written ONLY
    when an archive really landed -- that is what makes its age mean something. A
    producer that rewrites it on every attempt turns this into a check on whether
    the job ran, which is the question that was already being answered and not the
    one worth asking.

    `last_run` is optional and never decides anything: it supplies the detail line
    when the alarm is already up.

    `stale_after_h` bounds the age. The default allows a nightly producer one
    missed night plus a couple of hours of drift, and no more.
    """
    raw = cfg.get("backup", {})
    rows = raw if isinstance(raw, list) else [raw]
    out = []
    for b in rows:
        if not isinstance(b, dict):
            raise ConfigError("[[backup]] entries must be tables, got %r" % (b,))
        # An EMPTY table is the absent case and stays silent. A table with
        # something in it and no `last_archive` is half-written, and a
        # configured source that cannot be read must never render as a machine
        # with nothing to say.
        if not b:
            continue
        path = b.get("last_archive")
        if not path:
            raise ConfigError("[backup] entry %r has no last_archive"
                              % (b.get("label") or "(unlabeled)",))
        run = b.get("last_run")
        out.append({"label": str(b.get("label") or "backup"),
                    "last_archive": os.path.expanduser(path),
                    "last_run": os.path.expanduser(run) if run else None,
                    "stale_after_h": float(b.get("stale_after_h", 26))})
    seen = [e["label"] for e in out]
    dup = sorted({x for x in seen if seen.count(x) > 1})
    if dup:
        raise ConfigError("[[backup]] duplicate label(s): %s -- each line needs "
                          "its own name" % ", ".join(dup))
    return out


def notify(cfg):
    """[notify]: where a tool sends a phone push when it could not reach a session.

    ntfy_topic_file names a file holding the topic -- either the topic alone, or a
    shell script with a TOPIC="..." line, so an existing notification hook can stay
    the one place the topic is written. mute_file, when it exists, silences the push
    (the tool still says it did not deliver). Returns {} when unconfigured."""
    raw = cfg.get("notify", {})
    known = {"ntfy_server", "ntfy_topic_file", "mute_file"}
    unknown = sorted(set(raw) - known)
    if unknown:
        raise ConfigError(f"[notify] unknown key(s): {', '.join(unknown)} (known: {', '.join(sorted(known))})")
    if not raw:
        return {}
    out = {"ntfy_server": str(raw.get("ntfy_server", "https://ntfy.sh")).rstrip("/"),
           "ntfy_topic_file": os.path.expanduser(raw.get("ntfy_topic_file", "")),
           "mute_file": os.path.expanduser(raw.get("mute_file", ""))}
    if not out["ntfy_topic_file"]:
        raise ConfigError("[notify] needs ntfy_topic_file")
    return out

def ntfy_topic(path):
    """The topic in `path` (see notify()), or None if it cannot be read."""
    try:
        with open(path, errors="replace") as f:
            text = f.read()
    except OSError:
        return None
    m = re.search(r'^\s*TOPIC\s*=\s*["\']?([A-Za-z0-9_-]+)', text, re.M)
    if m:
        return m.group(1)
    first = next((l.strip() for l in text.splitlines() if l.strip()), "")
    return first if re.fullmatch(r"[A-Za-z0-9_-]+", first) else None

def fleet_name(cfg):
    """This fleet's own name, or None.

    `[fleet].name` if declared, else `[mail].fleet` -- which has carried a fleet's
    identity since mail needed a namespace, and is the only place one was ever
    written down. Reading both means an established fleet keeps working with no
    edit while a new one gets the name in the place it belongs.

    It exists because **two fleets can share a machine and nothing could tell**.
    Membership was "a pane with `@agent` on the default tmux server", so a second
    fleet's sessions counted as this one's: `fleetsnap` asked for a brief and a
    color for them, and the roll would have offered to restart one (2026-10-20).

    None when neither is set. A fleet that has never been named cannot say which
    panes are not its own, and the tools must then include everything rather than
    exclude everything -- see `fleet.panes.belongs`.
    """
    name = (cfg.get("fleet", {}).get("name")
            or cfg.get("mail", {}).get("fleet") or "")
    name = str(name).strip()
    return name or None


def mail(cfg):
    """[mail]: this fleet's name in a shared mailbox, and where that mailbox lives.

    `fleet` is the namespace addresses use (`abrams/coord`), because two fleets both
    have a `coord`. `repo` is any git URL or path; `clone` is the working copy, under
    the state dir by default -- observed state, not a declaration. Returns {} when
    unconfigured, so a fleet with no correspondents needs no section."""
    raw = cfg.get("mail", {})
    known = {"fleet", "repo", "clone", "poll_minutes"}
    unknown = sorted(set(raw) - known)
    if unknown:
        raise ConfigError(f"[mail] unknown key(s): {', '.join(unknown)} (known: {', '.join(sorted(known))})")
    if not raw:
        return {}
    for k in ("fleet", "repo"):
        if not raw.get(k):
            raise ConfigError(f"[mail] needs {k}")
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", str(raw["fleet"])):
        raise ConfigError(f"[mail] fleet must be a short lowercase name, got {raw['fleet']!r}")
    poll = raw.get("poll_minutes", 5)
    if not isinstance(poll, int) or isinstance(poll, bool) or poll < 1:
        raise ConfigError(f"[mail] poll_minutes must be a positive integer, got {poll!r}")
    return {"fleet": str(raw["fleet"]), "repo": os.path.expanduser(str(raw["repo"])),
            "poll_minutes": poll,
            "clone": os.path.expanduser(str(raw.get("clone")
                                            or os.path.join(state_dir(cfg), "mailbox")))}

def launch_env(cfg):
    """`KEY=val ...` prefix for launching a claude session, from [spawn].env.

    Every tool that launches or prints a launch command uses this, so a session
    comes back from a restore or an upgrade roll with the same environment it was
    spawned with. Until 2026-09-13 only fleetspawn set it: sessions rebuilt by
    fleetrestore ran without the notification flag and were silently silent."""
    import shlex
    env = cfg.get("spawn", {}).get("env", {})
    return " ".join(f"{k}={shlex.quote(str(v))}" for k, v in env.items())
