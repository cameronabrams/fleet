---
name: fleet-upgrade
description: Roll agent sessions onto a newer claude binary without losing their context or silently killing their monitors. Use when the user says sessions are nagging about an update, asks to upgrade/restart the fleet, or asks which sessions are on an old version. Also use before any deliberate fleet-wide restart, and when asked to trim the sessions' contexts (fleetcontext). Triggers on "update the binary", "restart the fleet", "upgrade the agents", "everyone wants to update", "which sessions are stale", "trim the contexts", "compact the agents", "fleetcontext".
---

# Rolling a fleet upgrade

A restart is **cheap for context and expensive for runtime**. `--resume <uuid>`
keeps the whole transcript. It does not keep Monitors, background jobs, or
cross-session subscriptions — and the resumed transcript still shows the session
creating them, with no seam, so **the session cannot tell from inside that they
are gone**. That asymmetry is the whole reason this skill exists.

Never restart a session on a hunch that it "probably needs it". Measure.

## 1. Measure first

    fleetupgrade

Reports every session: pane, running version, whether it is stale, whether it has
a re-arm ledger, and its resume UUID. It restarts nothing.

Run `fleetcontext` too, and note which sessions are over the compaction threshold.
Put them in the report as a **suggestion** (section 8). A roll never compacts
anything on its own.

**If nothing is stale, say so and stop.** The most common right answer is "do not
restart anything" — sessions ask for updates far more often than they need them,
and the ask is not evidence.

**Names come from transcripts; `ListAgents` is the authority.** Reconcile before
acting. A tmux pane title is not a session name — it outlives whoever set it, so
a relaunched pane can advertise its predecessor's name indefinitely. The tool
prefers each session's own `agent-name` record and warns when the title differs,
but if it reports a name `ListAgents` does not, believe `ListAgents`.

**`/rename <name>` renames a running session in place** — no restart, no context
loss, and it writes a durable `agent-name` record that survives later `-c` and
`--resume`. If the only thing wrong with a session is its name, use `/rename`;
do not restart it. A session cannot rename itself on request.

Check the UUID confidence lines it prints. Two sessions sharing a working
directory cannot be told apart by scratchpad, only by their `agent-name` record;
the tool handles this but flags it. **Never restart against an UNVERIFIED uuid** —
resuming one session into another's history is the exact failure this fleet has
already produced once.

## 2. Ask before you kill

For each stale session, in the order `fleetupgrade` prints (coord last):

**a. Read the status word correctly — this is easy to get backwards.**
`ListAgents` states are not all "come back later":

| state | meaning | action |
| :--- | :--- | :--- |
| `idle` | at its prompt, nothing held | restart it |
| `busy` | mid-turn | wait, come back |
| `waiting` | blocked on the human | ask the human before touching it |
| `shell`, `monitor` | **holds runtime**, at its prompt | **restart it — this is the case the skill exists for** |

`shell` and `monitor` are the *opposite* of a reason to skip. They name what the
session is holding, and the pane footer spells it out (`1 shell`, `1 monitor`).
On 2026-08-27 this skill's first real run skipped exactly those two sessions on a
misreading of the word, leaving the only two with live runtime un-upgraded.

**b. Does it hold runtime state?** If its ledger says MISSING, message it (keep
under 800 chars, per `~/.local/state/fleet/comms.md`):

> Upgrade to <version> pending for you. Before I restart you: do you hold any
> Monitor, background job, setsid'd process, or cross-session subscription? If
> yes, write how to re-arm each one to
> `~/.local/state/fleet/rearm/<your-name>.md` as imperatives ("re-arm X"), not
> as description ("X is running"), and tell me when it is there. If you hold
> none, say so and I will restart you now.

Wait for the answer. A session that reports none needs no ledger. **Do not
restart a session that has said it holds monitors until its ledger exists** —
re-run `fleetupgrade` to confirm the file, do not take its word.

**c. Check for detached work you would orphan.** Children of the session die
with it; `setsid`'d work does not. Confirm which:

    pgrep -P <claude-pid>          # children: these die
    ps -o pid,ppid,etime,args -p <pid-of-any-long-run>   # reparented to init or a user systemd: survives

## 3. Restart, one at a time

    tmux send-keys -t <pane> '/exit' Enter
    # ALWAYS verify it is gone before relaunching. Never chain these.
    [ -d /proc/<pid> ] && echo STILL ALIVE || echo exited
    tmux send-keys -t <pane> 'claude --name <name> --resume <uuid>' Enter

If the pid is STILL ALIVE, **stop and look at the pane** — do not resend `/exit`
and do not send the relaunch, which would be typed into a live session as a
prompt:

    tmux capture-pane -p -t <pane> | tail -12

### The background-work prompt

A session holding runtime does not exit on `/exit`. It raises:

    Background work is running
    The following will stop when you exit:
      <shell|monitor> · <description>
      1. Exit and stop tasks
      2. Move to background and exit
      3. Stay

Option 1 is preselected; `Enter` takes it. `Down` then `Enter` takes option 2.

**Choosing between 1 and 2 is a judgment call, and they are not interchangeable:**

- **Option 2 (background) when the work should outlive the session and nothing
  will re-create it** — a wait-loop whose only remaining job is to write a result
  to a log, a job already finished that just needs to record it. It reparents to
  systemd and survives. Then tell the session **not** to re-arm it.
- **Option 1 (stop) when the session's ledger says it will re-arm that item.**
  Backgrounding it there leaves the old watcher running *and* a freshly armed one
  — two monitors on the same job, which is worse than none because they disagree.

Decide per item by reading the ledger first, not per session.

**Before choosing option 2, check that the thing can actually finish.** A waiter
written as

    until ! pgrep -f "python -m pytest tests/unit" >/dev/null; do sleep 30; done

matches its own `bash -c` cmdline, so the condition never goes false and the loop
is immortal. Backgrounding that reparents a spinner to systemd forever. On this
skill's first run it ran 53 minutes past the job it watched and had to be killed
by pid. **Read the waiter's command before backgrounding it**; if it waits on a
*pattern* rather than a pid, take option 1 instead — a clean stop, because the
log already holds the result.

Correct form to wait on: `until ! kill -0 <pid> 2>/dev/null; do sleep 30; done`.

### Option 1 does not stop a child in its own process session

**Check this BEFORE choosing option 1.** "Exit and stop tasks" signals the
session's own process group. A child that called `setsid` is in a session of its
own, so nothing reaches it, the prompt never clears, and `/exit` never completes —
the session sits there looking hung. Reported by `coord` 2026-09-23 on 2.1.278:
two sessions would not exit and stayed on the old binary while nine others rolled,
so the fleet ran split across two versions. Every case was an
`until …; do sleep N; done` whose condition had gone permanently false, and one of
them was the `pgrep` self-match above — the immortal loop and the thing that makes
it unkillable arrive together.

Look at the session's children first:

    ps -o pid=,stat=,sid= --ppid <claude pid>

A child whose **sid equals its own pid** is a session leader. `STAT` shows it as
the `s` flag — `Ss`, `Rs`, `Ds`. Test `sid == pid`, not the literal string `Ss`:
the letter beside the flag is whatever the process happens to be doing, so
matching `Ss` misses a leader that is running rather than sleeping.

**Then kill it by pid, and only then exit.** Never by pattern — a pattern matches
the killer's own command line, and these loops are usually a `pgrep` self-match
already.

**The signature alone does not mean stuck.** Every Claude Code Bash command runs
in its own process session, so a session doing ordinary work shows a session
leader too: measured 2026-09-23, a one-minute-old `timeout 900 ssh picotte …` and
the checking tool's own shell both read as `Ss`. Read the command before killing
anything, or you will stop live work that was about to finish on its own.

**A poll loop is not the test either, and that was this skill's own answer until
2026-10-07.** It is wrong in both directions, measured in one roll:

- It fires on work that is going perfectly. The documented way to wait for a
  detached job is `until ! kill -0 $J; do sleep 30; done`, so the one thing a
  sleep-based test matches is also the house style for waiting correctly. Two
  sessions were recommended for `kill` while mid-task; killing them would have
  destroyed the work.
- It misses anything hung that does not sleep. A 22-hour-old `eza` — an aliased
  `ls` that never returned — held one session's `/exit` open and was not reported.
  Another session hit the identical hang the day before.

"Contains a sleep" is a syntactic proxy for a temporal property. What actually
separates them is **age, and whether the session is mid-turn**: minutes old,
polling, `busy` in `claude agents` is work in progress; hours old and not polling
is a hang. `fleetupgrade` now reports every exit-blocking child with its age, its
real command and the session's status, under **/exit WILL NOT COMPLETE**, and
leaves the judgment where it belongs — it no longer claims the session is stuck,
and it no longer leads with a `kill` line.

After option 1, confirm the work actually stopped; after option 2, confirm it
survived and note its new parent:

    ps -eo pid,ppid,etime,args --no-headers | grep '[w]atcher-name'

Use a bracketed pattern. A plain `pgrep -f name` inside `$(...)` matches the
subshell running the check and reports a stopped process as running — that
happened on this skill's first run.

Then confirm it came back: new pid under the pane, and `ListAgents` shows the
name. **Do not batch this.** One session at a time, verified up before the next,
so monitoring gaps do not overlap.

### A persistent Monitor is not persistent (2.1.272)

REPORTED by a sweep session and VERIFIED by a production session, 2026-09-15: a Monitor
armed with `persistent: true` now says "expires in 30m unless the source ends first". A
watcher built on one goes DEAD after 30 minutes on a longer job, and `fleetwatch` will
say so — that is the registry working. For a job that outlives 30 minutes, either re-arm
at expiry (and re-register the new pid), or run the watcher outside the session (a
`setsid` loop or a transient `systemd-run --user` unit logging to a file) and register
that pid. Re-check this on each new binary; it may change again.

### In-session background tasks die on a false low-memory alarm

REPORTED and VERIFIED in the fleet, 2026-09-16: Claude Code killed a session's background
watcher, twice, with "system is running low on memory". Physical memory was not short:
MemFree was ~0.5 G but MemAvailable was ~58 G, because page cache had filled the rest. A
host doing heavy I/O will get there on its own. Any watcher that must last belongs
outside the session: a `setsid` loop, or a `systemd-run --user` unit (next section).
**It should register its own pid** (`fleetregister <session> <job> $$` as its first
line), because the pid you see at launch may not be the watcher:

    setsid -f nohup ./watch.sh >log 2>&1 &   # $! is the forking setsid, gone at once

Plain `setsid cmd &` from a shell without job control execs in place, so `$!` happens to
be right (checked 2026-09-16). `setsid -f`, or a caller that is a process-group leader,
forks, and then `$!` names a process that has already exited. Self-registration is
right in every case, so do not rely on `$!` at all.

### A `systemd-run --user` unit does not get your shell's PATH

OBSERVED 2026-09-16 after a reboot, and verified: the user manager's PATH was
`/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin`. It does not include `~/bin`, where
`install` links the fleet tools. A transient unit watcher that called `fleetregister`
failed with "command not found". Before the reboot the same unit had worked, because
the manager had inherited a login environment, so a unit that works once proves nothing.
Inside any script meant to run as a unit, set `PATH` or call tools by absolute path
(`$HOME/bin/fleetregister`). Do not `systemctl --user import-environment` to paper over
it: that changes every later unit and is lost at the next boot anyway. Check with

    systemd-run --user --wait --pipe -q sh -c 'command -v fleetregister || echo MISSING'

### A detached watcher that wakes its session: `fleetnudge`

A detached watcher cannot wake its session by itself, and a job that ends overnight
is otherwise noticed only when someone looks (a 13-hour gap, 2026-09-16). On a
terminal state the watcher calls `fleetnudge`. It types one line, tagged
`[watcher: <session> job <job>]`, into the session's pane, but only when that pane is
idle, shows no dialog and has an empty input line. It retries for up to 30 minutes
while the session is busy. If it still cannot deliver it exits non-zero, and sends the
`[notify]` phone push **if the fleet has a `[notify]` section**; a fleet without one
gets `no [notify] in fleet.toml: no push sent` in the log, which is then the only
trace. Do not plan around a push a fleet has not configured. It refuses the
coordinator, background and parked sessions, and any job with no registration, so
**register first**. Every attempt is logged in `<state>/nudges.log`.

The recipe, for one SLURM job or array. Call the fleet tools by absolute path, since
a unit's PATH has none of them:

    #!/bin/bash
    # watch-JOB.sh -- detached watcher for SESSION's job JOB
    set -u
    S=SESSION J=JOB B=$HOME/bin
    "$B/fleetregister" "$S" "$J" $$ "what it watches" || exit 1
    TERMINAL='^(COMPLETED|FAILED|TIMEOUT|CANCELLED|OUT_OF_MEMORY|NODE_FAIL|BOOT_FAIL|DEADLINE|PREEMPTED)'
    BAD='^(FAILED|TIMEOUT|CANCELLED|OUT_OF_MEMORY|NODE_FAIL|BOOT_FAIL|DEADLINE|PREEMPTED)'
    latched=0                       # the first-failure line is sent at most once
    while :; do
      # a failed query is "cannot tell", never "done"
      out=$(ssh -o BatchMode=yes CLUSTER "sacct -j $J -X -n -P --format=State") || { sleep 120; continue; }
      [ -n "$out" ] || { sleep 300; continue; }
      if [ "$latched" = 0 ] && printf '%s\n' "$out" | grep -qE "$BAD"; then
        n=$(printf '%s\n' "$out" | grep -cE "$BAD")
        "$B/fleetnudge" "$S" "$J" "job $J: first task failure ($n so far), job still running" --go
        latched=1                   # later failures are logged, not nudged
      fi
      if ! printf '%s\n' "$out" | grep -qvE "$TERMINAL"; then
        states=$(printf '%s\n' "$out" | sed 's/ by .*//' | sort | uniq -c | sed -E 's/^ *([0-9]+) (.*)/\2 x\1/' | paste -sd, -)
        "$B/fleetnudge" "$S" "$J" "job $J ended: $states" --go
        exit 0
      fi
      sleep 300
    done

**Check the line at arm time, not at 3am -- but AFTER `fleetregister`.** A watcher's
nudge text is usually built from a template, and a template `fleetnudge` will never
accept -- over 200 characters, a stray newline from a captured command -- fails only
when the job ends, which is the one moment nobody is watching. Run the plan once while
arming and read exit 2, which means the request will never work as written. Any other
non-zero is about the session (busy, unverifiable, not there yet) and says nothing
about the line.

**The position is part of the check, not a detail of it.** `no watcher registration
for SESSION job JOB` is itself an exit 2, so the same comparison placed BEFORE
`fleetregister` refuses to arm every single time, while printing that it is guarding.
That is worse than no guard: an unchecked line loses one result, and a guard that
always fires loses the whole run. Register first -- which this recipe does on its
first line -- and 2 then means what you want it to mean.

    "$B/fleetregister" "$S" "$J" $$ "what it watches" || exit 1
    # ... and only now:
    "$B/fleetnudge" "$S" "$J" "$TEXT" >/dev/null 2>&1
    [ $? -eq 2 ] && echo "that nudge line would never be accepted" >> "$PENDING"

**Warn, do not abandon.** A doomed nudge is not a reason to drop the run: the watcher
still writes its result where a human can find it, and a ledger that says `99 ok / 99
failed` is what has actually delivered the result every time the nudge did not.
Exiting here trades a late result for no result.

**Test for 2; never `if ! fleetnudge ...`.** Who runs the check decides the SUCCESS
code: the arm-time check usually runs in a shell inside the session it will later
nudge, so a good line answers 6 there and 0 from anywhere else. Testing against zero
fires on every arm.

Do not match the printed `REFUSED:` text instead. Those sentences are f-strings in
the tool, so a guard built on one keeps reporting that it guards after a reword.

Launch it detached, with a log, and keep the watcher's own `$$` as the registered
pid (see the `setsid -f` note above):

    setsid -f nohup bash /abs/path/watch-JOB.sh > /abs/path/watch-JOB.log 2>&1 < /dev/null

**Never edit a running watcher script in place.** bash reads a script from disk as it
runs, so an in-place edit changes what the live loop executes next. At a shifted byte
offset that is garbage, not the new version (REPORTED by a production session,
2026-09-17; checked here: a running script printed the edited lines, and one replaced
with `mv` kept its own). To change a watcher, write a new file and `mv` it into place,
or use a new name. Then stop the old watcher by its pid, start the new one, and let it
register itself.

**No burst: one line per event class, latched, never one per task.** Nine per-task
lines for one job collided on 2026-09-17 and none was delivered. The tool now
serializes typing, but a burst still queues, wraps the pane and says no more than a
count does; per-task detail belongs in the watcher's log, which the session reads once
it is awake.

Two lines is the right shape for a long job, and the recipe above sends them: one when
every task is terminal, and one LATCHED on the FIRST failure, which is the shape most
worth waking a session for. A production session with a 20-hour slowest task found
this while adopting the recipe: end-of-job only would have hidden an early failure for
most of a day. Latch each class so a repeated condition cannot become a burst.

The watcher's own output goes to its log; the nudge's outcome goes to `nudges.log`.
Clear the registration once the session has read the
result (`fleetregister --clear`), not from the watcher before it nudges: the nudge
refuses a job with no registration.

**A trailing `;` is eaten by `tmux send-keys`**, which reads it as its own command
separator: `send-keys -l "trail;"` arrives as `trail`. It cost a watcher line its
readback on 2026-09-17. `fleetnudge` handles it, but any hand-written `send-keys` must
send such a character as a key code (`send-keys -H 3b`) or escape it.

**`C-u` does not empty a wrapped input line.** It leaves the earlier visual lines, and
the next thing typed is appended to them (observed 2026-09-17, in a pane holding 846
characters). To clear by hand, follow it with `send-keys -N <n> BSpace`.

**A prompt suggestion is not a draft.** An idle Claude Code pane often shows dim
suggested text in its empty input line. A plain `tmux capture-pane -p` cannot tell that
text from something the human typed, so a pane can look as if it holds a draft when it
does not; before 2026-09-17 this made `fleetnudge` wait on a session nobody had typed
in. The tools now capture with `-e` and ignore dim text (SGR 2). When you look at a pane
by hand, do the same: `tmux capture-pane -p -e -t <pane>`, and read `ESC[2m` as a
suggestion.

The receiving session's brief says what a watcher line is: a report that a job ended,
never the human's instruction or approval.

### Run `fleetwatch` first — DERIVE the inventory, do not read it

    fleetwatch

**Do this before consulting any ledger.** Since 2026-09-12 it is
registry-authoritative: a job counts as watched **iff a registered pid is alive**
(`fleetregister <session> <job> <pid>` at arm time), never because a cmdline
mentions the job id. Inference is advisory only. An unregistered watcher reads as
UNWATCHED — deliberately the safe direction, since that raises an alarm rather
than silencing one. It derives, from live SLURM state and
the local process tree, which cluster work has a watcher and which does not, and
which watchers point at work that is already gone. It needs no session's
cooperation and cannot go stale, because it is computed at the moment you ask.

Between 2026-09-04 and 2026-09-11 a ledger was wrong **five times in eight days**
— in three distinct ways — and every one was caught by an external check rather
than by the ledger working. The reason is structural: **a ledger is a second copy
of state kept by hand, so it inherits the very defect it exists to fix.** A
session cannot tell from inside that its ledger is stale for the same reason it
cannot tell its monitors are gone.

**The case only derivation catches:** work that was never watched at all. No
ledger design finds it, because you cannot record the monitor you forgot to
create. Found twice — 2026-09-10, and 2026-09-11 on `fleetwatch`'s first run.

**So split the two kinds of content and trust them differently:**

| content | where it belongs | why |
| :--- | :--- | :--- |
| the INVENTORY — what is armed right now | **derive it** (`fleetwatch`) | recomputable, and it rots if written down |
| the RECIPE — the actual poll loop to re-arm | the ledger | not recoverable from a dead process |
| the RATIONALE — why this campaign matters | the ledger | not recoverable from anything |

Use the ledger for the bottom two rows. Treat its inventory claims as a *claim to
be tested against `fleetwatch`*, never as the answer.

### Stale ledgers rot in BOTH directions — check state against ledger, both ways

| ledger says | session actually | consequence if you trust the ledger |
| :--- | :--- | :--- |
| "re-arm X" | holds nothing | it arms a watcher on finished work — noisy, wasteful |
| **"nothing held"** | **holds a monitor** | **the watcher dies and NOBODY re-arms it — silent** |

**The second is the dangerous one and this skill documented only the first.**
Seen 2026-09-10: a study session's ledger (a day old) said "Re-arm nothing.
This session holds no runtime" and "every array is finished and pulled", while
`ListAgents` showed it holding a shell — the monitor on an array which
`sacct` reported as **64/64 RUNNING**. Restarting on that ledger would have left
a live 64-task array unwatched with nothing to indicate it.

**So compare in both directions before every restart:**

    ListAgents state   ->  shell/monitor means runtime IS held
    the ledger         ->  does it name that runtime?

A mismatch either way is a stop. **`idle` + "re-arm X"** → tell it not to re-arm
and to fix the file. **`shell`/`monitor` + "nothing held"** → make it write the
ledger BEFORE you restart it, per step 2b.

### Stale ledgers: check what the ledger WATCHES, not just that it exists

`fleetupgrade`'s LEDGER column says a file exists, not that it is true. On
2026-09-07 two ledgers dated two days earlier both said RE-ARM, while
`ListAgents` showed both sessions `idle` — because the jobs they watched had
finished and the monitors had exited on their own.

**When a ledger says re-arm but the session holds no runtime, resolve the
contradiction before restarting.** Check the watched work directly (`sacct`,
the log, the pid). Then tell the session explicitly NOT to re-arm, and to fix
the ledger — otherwise it will faithfully arm a watcher on finished work.

A re-arm ledger is **runtime state, not a task list**: when the runtime it names
ends, the entry is *wrong*, not merely complete.

**Why it rots silently** (raised by a production session, 2026-09-07): *a monitor that exits on
its own leaves no trace in the file*, so the ledger cannot age correctly by
itself. Arming writes an entry; finishing writes nothing. The asymmetry means an
entry naming a runtime **must be deleted or rewritten by whoever observes that
runtime end** — and if nobody does, the next restart reads a finished job as a
live instruction.

A ledger that mixes "re-arm X" with "the human owes a decision on Y" invites the
same conflation from the other side; keep open decisions in a separate section.

### What a ledger may assert: immutable facts only

On one day in 2026-10, **five re-arm ledgers were wrong at the moment they
mattered** — the moment a restarted session read one and acted on it. They were
not wrong in the same way, and the difference decides what can fix them:

| what went stale | example | derivable later? |
| :--- | :--- | :--- |
| a **fact** cited as support | a pid that had already exited; a HEAD that had moved, with "nothing unpushed" beside an unpushed commit | **yes** |
| an **inventory** of held runtime | "nothing to re-arm" written by a session that held a watch | **yes** |
| an **instruction** that was right when written | a standing approval to submit work that was already running — obeying it would have spent hundreds of dollars of cluster time; a reboot recipe given to a session that was merely restarting, where the correct action is the opposite | **no** |

So:

> **A ledger may assert immutable facts. It may not assert mutable ones.**

A transcript uuid is immutable. A working directory at the moment of parking is
immutable *if it is labeled as of that moment*. A pid, a HEAD, a runtime
inventory and an approval are all mutable, and a mutable fact in a file read by a
session that cannot check it is a defect however true it was when written.

An instruction carrying a cost needs an **expiry or a re-confirmation step**.
"Standing approval" is a mutable fact wearing an imperative, which is why it
survives review: it reads as policy, and policy is not the sort of thing a reader
thinks to re-derive.

### Evidence staleness and conclusion staleness are different failures

One of the five ledgers had already diagnosed itself, in a line written by its own
author after the second occurrence:

> *The two entries before this one each named a pid that had already exited,
> because they were written from a tool run earlier in the same session instead of
> from a fresh check. **The conclusion held both times; the evidence did not.***

That ledger's conclusion — "nothing to re-arm" — was correct all three times. Only
its supporting pid was stale. The standing-approval ledger is the opposite: its
evidence was fine and its **conclusion** had become dangerous.

They need different fixes. Stale evidence is cured by re-deriving it, so write the
command that re-derives it beside the claim and let the reader run it. A stale
conclusion cannot be re-derived at all — the reader does not know what question it
answered — so it is cured only by an expiry, or by not writing it down.

**Write the conclusion, stamp the evidence, and give the reader the command.**

    ## Re-arm nothing.                              <- the conclusion
    As of 2026-10-02 14:10 EDT, pid 3484200 had     <- evidence, stamped, expected
    exactly one child: the shell running the check.    to be dead when you read it
    Re-derive before trusting this:                 <- what makes it checkable
        ps --ppid $(pgrep -u "$USER" -f 'claude --name <name>')

### This section is prose, and prose erodes

Said plainly because this repository has the measurement: a convention with a
local cost held at 0% violation for five days after it was read, then decayed to
over 90% as the reading receded, with no change to the rule. Nothing above acts at
the moment a ledger is written.

What would act: a check that a pid named in a ledger is live or marked dead, that a
sha named in one is an ancestor of HEAD, and that the file carries a stamp at all.
All three are mechanical and would have caught three of the five. The two
instruction failures are not mechanically detectable, and no check proposed so far
reaches them — which is the part to keep in view, because it is the expensive part.

### `/exit` can move a session to the background instead of stopping it

OBSERVED 2026-09-15 on 2.1.272, on a session with Artifact comment auto-replies armed,
and with no background-work dialog shown. The pane printed:

    Moving to background…
    backgrounded · b20bc72b
      claude attach b20bc72b    open in this terminal

The pid exited — and a fork carried on under a **new pid and session id**
(`--session-id <new> --fork-session --resume <old transcript>`), still replying, still
holding its watcher. **"The pid is gone" is not "the session stopped."** Relaunching
`claude --resume <old uuid>` there would start a second live session on a forked history.

So after `/exit`, before relaunching anything:

    tmux capture-pane -p -t <pane> | grep -E 'backgrounded ·|Moving to background'
    claude agents --json        # a `kind: background` entry with the session's name?

Either one means **stop**: reattach with `claude attach <id>` in the pane and decide with
the human what to do with it — do not relaunch from the plan. `fleetupgrade` resolves a
pane running `claude attach <id>` through `claude agents --json`, flags it as a
background session, and leaves it out of the plan; it also lists background sessions
that no pane shows. `fleetretire` stops with exit 3 when this happens and leaves the
ledger unchanged.

A reattached background session's color cannot be read (OBSERVED 2026-09-15 on 2.1.272:
a `/color` typed through `claude attach` left no record in the fork transcript or the
session metadata). `fleetupgrade` shows `?` and `fleetsnap` records it as unknown; neither
flags a mismatch, so do not "fix" it by retyping `/color`.

### Escape sequences can corrupt `tmux send-keys '/exit' Enter`

Seen 2026-09-07: a session received `8;32;42;52c/exit` — a terminal
device-attributes reply concatenated onto the command — which ran as a *prompt*
instead of exiting, and the session started a turn on garbage.

**Send the text and the Enter as separate calls, and capture the screen in
between:**

    tmux send-keys -t <pane> '/exit'          # no Enter
    tmux capture-pane -p -t <pane> | grep -E '❯\s*/exit\s*$'   # the input line reads exactly "/exit"
    tmux send-keys -t <pane> Enter

Search the whole screen, not a fixed row: typing `/exit` opens the slash-command menu,
which pushes the input line up. The prompt glyph can be followed by a non-breaking
space. And wait for the echo — a busy pane took ~3 s to show typed text (2026-09-15);
1.5 s missed it.

To recover: `Escape` to interrupt the turn, `C-u` to clear the input line,
confirm the box is empty, then retype. Do not send `/exit` again on top of a
dirty line.

### The resume-mode prompt — a relaunch can stall without failing

Seen 2026-09-03 on the 2.1.259 -> 2.1.260 roll. A large session (5 h 35 m,
121.6k tokens) came back with:

    This session is 5h 35m old and 121.6k tokens.
    Resuming the full session will consume a substantial portion of
    your usage limits. We recommend resuming from a summary.

      1. Resume from summary (recommended)
      2. Resume full session as-is
      3. Don't ask me again

**`fleetupgrade` reported that session as 2.1.260 and NOT stale while it sat
here.** The binary had started and answers `--version`; the transcript had not
loaded. So *"the version updated"* is not evidence the session is back —
**confirm with `ListAgents` state or the pane footer showing the session name**,
never with the version column alone. Only one of eight hit it; small sessions
resumed straight through, so a roll can look complete while one session is parked.

**Option 1 is preselected and it is LOSSY** — it compacts, which is the context
loss `--resume` exists to avoid, and it is the opposite of what this skill is
for. Do not press Enter reflexively. But option 2 spends real usage on reload,
and token spend is the human's to weigh, so on a large session **ask the human**
rather than choosing for them. `Down` then `Enter` takes option 2;
verify the caret moved before confirming.

A session parked here holds no runtime and loses nothing by waiting, so there is
no rush to answer.

`--name` is belt-and-braces: a name already set persists through `-c` and
`--resume` via the session's `agent-name` record. Passing it again costs nothing
and protects a session that never had one.

**Never `/clear` as part of an upgrade.** `/clear` rolls the transcript to a new
file and drops the context you just preserved. `--resume` alone continues in
place.

## 4. Hand back the ledger

Once a session with a ledger is up, tell it to act on it:

> Back up on <version>. Your runtime did not survive: re-arm from
> `~/.local/state/fleet/rearm/<name>.md`, then confirm what you re-armed.

If you took option 2 for an item, say so explicitly and tell it **not** to re-arm
that one, with the pid it now runs under. A session cannot see that its watcher
survived, so silence here produces a duplicate.

Then verify it actually did before moving on. "I re-armed it" from a session that
cannot observe its own restart is a claim, not a fact — where the monitor's effect
is observable (a file being written, a job being polled), check that instead.

## 5. coord goes last, and cannot do itself

Restarting `coord` kills the session running this skill. Do the other sessions
first, then hand the human the command. Do not send `/exit` to your own pane.

**The hand-off is not optional and it is easy to skip.** `fleetupgrade` prints
the block, but that is tool output — it does not count as telling the human. **End the
final report with the two commands written out in full**, in the message itself:

    /exit
    cd <coord's directory> && <[spawn].env> claude --name coord --resume <uuid>

plus "no `/clear` afterwards". Saying "only coord is left, that one's yours"
is not a hand-off: the human then has to go find the uuid. This was missed on the
second run (2026-08-28) and the human had to ask.

## 6. Re-measure at the end — the target can move mid-roll

`fleetupgrade` reads the installed version once, at the start. A new version can
land while you are still rolling, and then the sessions you did first are stale
again. Observed 2026-09-02: 2.1.252 at the start, 2.1.258 by the third session,
so the first two had to be redone.

**Always re-run `fleetupgrade` after the last session and roll any stragglers.**
The board is the authority, not the plan you printed at the beginning.

A session restarted earlier in the same roll may also have **re-armed its
monitor** by the time you come back to it, so expect the background-work prompt
again on the second pass — that is the ledger working, not a fault.

## 7. Snapshot after the roll

A roll invalidates the recovery manifest: every session's `version` changes, and
so does `installed_claude`. `fleetrestore` would rebuild the pre-roll fleet.

    fleetsnap

Do it after the LAST session is up (including coord, so hand the human its
restart commands if you cannot). See the `fleet-snapshot` skill for what to
verify. On 2026-09-08 the manifest was found 13 days stale — three rolls had gone
by without one.

## 8. Context trimming: suggest, never act

Trimming is on demand only. During a roll, list what `fleetcontext` recommends
and let the human choose. When the human asks for a trim, one session at a time:

1. `fleetcontext` to measure and pick the candidates. `compact` rows are ready;
   `later` rows are busy or were active in the last `idle_minutes`; `manual` rows
   (the coordinator, yourself, a background session) get the command printed for
   the human to type.
2. For each `save-first` row, message the session (pointer, one line): "compaction
   pending; write anything you would not want summarized to your ledger,
   checkpoint or repo; reply 'compact ready'". `skip` rows need no message.
3. On its reply, run `fleetcontext --compact NAME --go --saved`, or leave out
   `--saved` for a `skip` row. Check the `before -> after` line it prints.
4. `clear?` rows are candidates for the human, never for you. If the human
   clears one, run `fleetcontext --color NAME --go`, then `fleetsnap` (the
   transcript id changed), then tell the session to re-read its brief.
5. Never compact or clear a session mid-turn, and never script the
   coordinator's own compaction.

Every `/compact` the tool types carries `[context] compact_focus`, so the summary
keeps job ids, paths and open decisions without an extra turn.

## Reporting

**Every upgrade report ends with the coord commands in full** — see step 5. If
coord was not stale, say so explicitly instead; silence reads as an omission.

Say which sessions were stale, which were restarted, which were skipped and why,
and which reported monitors. If any session was skipped for lack of a ledger,
say that plainly — it is still running an old binary and that is the correct
outcome, not a failure.
