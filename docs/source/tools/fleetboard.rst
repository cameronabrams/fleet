fleetboard
==========

.. tooldoc:: fleetboard

Usage
-----

.. code-block:: text

   fleetboard                 local sources only (~0.2 s)
   fleetboard --refresh       also re-run cluster work and context sizes (~6 s)
   fleetboard --compact       the short view: session, state, context, work byte
   fleetboard --full          the whole table, however tall the pane is
   fleetboard --view VIEW     auto (the default), compact or full
   fleetboard --parked        also list the parked sessions (counted by default)
   fleetboard --watch [N]     redraw every N seconds (default 15)

.. warning::

   ``--full`` **moved in 0.13.0.** It meant "re-run the slow sources" and now
   means "draw the full view"; the old behavior is ``--refresh``. A board with
   two views cannot have two meanings for that word, and the layout one is what
   a reader guesses. The change is visible rather than silent: the footer has
   always printed the age of those two sources, so a ``--full`` typed from
   muscle memory says ``as of 4m ago`` where it used to say ``as of 0s ago``.

Two views
---------

Which view is drawn is read from the **terminal height at the moment of the
draw**, so a resized pane gets the view its current size deserves and a
``--watch`` left running does not keep the layout it started with. The test is
whether the whole roster fits, not a height threshold: six sessions on a 24-row
pane fit and are drawn in full.

Output that is **not going to a terminal is always full**.
``shutil.get_terminal_size`` answers an ``(80, 24)`` fallback when there is no
terminal, which is indistinguishable from a real 80×24 one — and 24 lines is
short enough to select the compact view. A pipe is the *absence* of a terminal,
not a short one; ``fleetboard > today.txt`` and ``fleetboard | less`` have no
fold to be cut off at, and the reader scrolls.

The test has **headroom**: the full view is chosen only when it fits with two
rows to spare. One is for a session the fleet gains — it grows without telling
this board, and the roster is what falls off when it does. One is for a warning
line that appears between draws: a reboot becoming pending, a watcher dying, a
nudge going silent. A 34-row pane holding a 33-line board fit, so ``auto`` drew
it, and it looked exactly like the board that was too tall.

The compact view carries ``session``, ``win``, ``state``, ``ctx`` and one work
byte, **reflowed into as many columns as the width allows**. It drops ``cwd``,
the widest column on the board and implied by the session name; ``ver``, which
becomes a one-line count; and the work sentence, which becomes one character:

.. list-table::
   :header-rows: 1

   * - byte
     - meaning
   * - (blank)
     - no watcher registration — nothing to supervise
   * - ``c``
     - cluster work
   * - ``l``
     - local work (``fleetregister --local``)
   * - ``b``
     - both
   * - ``?``
     - unclassified work, or the sources could not answer

The byte is **watcher-based**, which is a different question from the full
view's work column: that one is attributed by *owner*, and a job attributed to a
session that is not watching it is an ``UNWATCHED`` job, already reported on its
own warning line. ``unclassified`` wins over anything it is mixed with — nothing
here can say whether that work is still running, and a ``c`` beside it would
report the half the board knows and drop the half it does not.

Letters and not shapes, because the glyphs worth using (``U+25CF``, ``U+25B2``)
are East-Asian-Ambiguous width: the column after them lands in a different place
depending on the terminal and the locale.

Reflowing, not truncating
-------------------------

**Dropping columns saves width; what a short pane runs out of is height.** The
first compact view answered the wrong axis — a 41-column ribbon that left 130
columns of a 171-column pane empty and *still* had to hold sessions back. The
same cells in three columns show the whole fleet in a third of the rows.

So the roster fills a grid: width decides how many columns, height decides how
many rows, and the product is how many sessions fit. The ranking decides the
**order** they fill rather than which ones survive, and on a wide pane nothing
needs to be held back at all.

Cells fill **down each column**, newspaper-fashion, so reading a column top to
bottom is reading the ranking in order. Filling across rows would put the three
most recent sessions side by side and the fourth under the first, which is an
order nobody reads. Column-major filling also means the short columns are
always the last ones, so an absent cell is never a gap in the middle of a row.

Column widths are measured **from the data, on each draw**, not fixed. A width
of 14 for ``win`` is right on a fleet with a window called ``manuscripts`` and
wastes eight columns on one whose windows are numbered — and the saving buys
another column of sessions. When even one column will not fit, ``win`` is
dropped first (it answers "where do I go", which matters only once you have
decided to go), then ``ctx``. The name and the state never go: a row that
cannot say which session it is, or how it is, is not a row.

Which rows the compact view keeps
---------------------------------

Three pins, then recency, then a count of what was left out. Pinned rows are
drawn however little room there is — a pin is a promise, and dropping a waiting
session to respect a height is the trade this view exists to avoid:

* **a state that is not quiet** — ``waiting``, ``?``, or a status this board has
  not been taught. Written as what is *quiet* rather than as what is
  interesting, deliberately: matching the string ``waiting`` would ship a check
  that selects nothing on a fleet where that status never appears, and says
  nothing while it does so. An unrecognized state is news.
* **known live work** (``c``/``l``/``b``). A sweep armed this morning and not
  touched since is the quietest row on the board and the one most worth seeing.
  ``?`` does *not* pin: when the cluster query fails every session carries one,
  and a rule that showed them all would turn a failed source into a board that
  cannot be shortened.
* **an unknown last activity.** Absence is rendered, never as a pass — and here
  the pass would be silent, because an unknown sorted as zero falls to the
  bottom of a list that is cut from the bottom. Enough of these and the compact
  view is exactly as tall as the full one, which it says out loud rather than
  looking broken.

Everything else is ordered by **last activity, most recent first**.
``claude agents --json`` carries no activity timestamp — ``cwd``, ``kind``,
``name``, ``pid``, ``sessionId``, ``startedAt``, ``status`` — so the rank comes
from the modification time of the session's transcript, one ``stat`` per
session, with both halves of the path taken from the agent listing the board has
already read.

.. note::

   This means **rows move between redraws**. On a ``--watch`` pane the row you
   were reading is somewhere else fifteen seconds later, which is the exact
   opposite of "what can scroll off should be the thing that does not change".
   It is the right trade only because the top of this list is meant to be the
   churn — and it is why ``[board] view = "full"`` exists for a reader who would
   rather have a stable table.

One screen: every session, its window, busy or idle, context size, cluster work,
and what is wrong.

What it is, and is not
----------------------

It **renders** state the fleet already derives. It declares nothing, registers no
probe, and keeps no status of its own. A design in which sessions maintain and
publish their own status was considered and refused on 2026-10-03, on the ground
that a second copy of state kept by hand inherits the defect it exists to fix —
the same reason :doc:`fleetretire`'s ledgers may assert only immutable facts.
This tool exists because that argument leaves room for exactly one thing: a
reader.

Sources, and what each costs:

.. list-table::
   :header-rows: 1

   * - source
     - cost
     - what it gives
   * - ``tmux``
     - 9 ms
     - panes, windows, the silence flag
   * - ``claude agents``
     - 177 ms
     - name, status, pid, cwd — the authority on names
   * - :doc:`fleetwatch` ``--json``
     - 3.6 s
     - cluster work, watcher liveness, delivery holes
   * - :doc:`fleetcontext` ``--json``
     - 2.2 s
     - context size per session
   * - ``/proc`` + ``readlink``
     - 0 ms
     - which binary each session runs, and which one is installed
   * - mail record + ``systemctl``
     - 25 ms
     - cross-fleet mail that reached nobody, and whether anything still fetches

The two slow ones are cached under ``<state>/cache/board.json`` and shown **with
their age, never as current**: a value on this screen is evidence as of a time.

The header stamp
----------------

The first line names **which fleet** this is, and carries the **date and the
time**, not the time alone::

   abrams  2026-10-13 10:34 EDT   claude 2.1.296 installed

The name is bold, and that is what says it is the title. It carried the word
``FLEET`` in front of it until 0.13.0 — a noun true of every row below it and of
the tool itself, in a header that already runs long enough to wrap a narrow
pane. A label that is never absent carries no information.

A host can run more than one fleet — that is the whole reason ``@fleet`` exists,
after a second fleet's sessions counted as this one's and ``fleetsnap`` asked for
a brief and a color for them. A board that does not say which fleet it is leaves
the reader to assume.

The name is re-read on each draw, like the parked list and for the same reason: a
``--watch`` board outlives the configuration, so a fleet renamed while a board is
up starts filtering — and saying so — without a restart. The header and the
membership filtering take it from one place, since they sit on the same screen and
would otherwise be two readers of one fact, each with its own fallback.

Two absences, drawn differently::

   fleet (unnamed)           no [fleet].name and no [mail].fleet
   fleet (name unreadable)   fleet.toml would not load

The noun comes back in both, because with no name it is the only thing saying
what the parenthesis is about.

They filter **identically** — :func:`fleet.panes.belongs` gets ``None`` either way
and excludes nothing — so the screen is the only place the difference can appear.
An unnamed fleet is a working state the membership rule is built around; a
configuration that would not load is a fleet whose name is unknown, on a machine
that may be running somebody else's sessions.

The board is normally read on a ``--watch`` pane that was started some time ago
and is glanced at in passing, and a bare clock cannot distinguish a board that
redrew a minute ago from one that stopped redrawing yesterday at the same hour.
That is not hypothetical here: a watcher 21h50m old presented a 22-hour-old
reading as a live fact about the fleet, and the stamp it carried was consistent
with both. The stamp is taken on each draw, for the same reason.

The directory column, and parked sessions
-----------------------------------------

Each row carries the session's working directory, from ``claude agents`` — the only
source here that knows it. ``$HOME`` shows as ``~``, and a path too long for the
column is cut from the **left**: paths are distinctive at the end, so a right-hand
cut would make the column widest exactly where it stops telling two sessions apart.
The width follows the terminal, between 14 and 42 characters.

Below the table, under a rule, is a **count** of the sessions declared **parked**
in ``[parked.<name>]`` (:doc:`../configuration`). ``fleetboard --parked`` lists
them, with each one's directory and the date it was parked. Parked is a
*declaration*, not an observation, which is why it can be shown for a session with
no process and no pane — and why it sits under a rule rather than at the bottom of
the same list: it is a different kind of thing.

Counted rather than listed since 2026-10-21, and the reason is the section below.
Twelve parked sessions were fourteen lines of a thirty-six-line board; every one of
them is durable, declared in a file, and unchanged between draws, while a
``--watch`` pane re-read them every fifteen seconds and the rows that *do* change
sat below the fold.

A parked row carries no state, version, context or work. Those are runtime and it
has none; printing ``?`` in them would say they were unknown, which is this page's
rule about ``?`` read backwards. **Retired** sessions are not listed at all — they
are not coming back, and a board is about what might.

A name that is both running and declared parked is marked ``ALSO RUNNING``, and
that line survives the collapse as its own ``!`` row. It is the one parked fact
that is **not** durable: two sources disagreeing, a human's decision against the
machine's, which is what this board is for. Everything else about a parked session
can wait behind a flag; a contradiction cannot.

The configuration is **re-read on every draw**, not once at startup. ``--watch``
redraws for as long as the board is left up, and parking is a declaration a human
changes underneath it. Until 2026-10-09 a watcher held the configuration it was
started with: one 21h50m old still listed an unparked session under ``parked`` and
marked it ``ALSO RUNNING`` — a disagreement between a live reading of tmux and a
22-hour-old reading of a file, both of them the board's own. **A check that reports
its own staleness as the fleet's is worse than no check**, because it looks like
evidence about something else. The slow sources are cached on purpose and shown
with their age; a small TOML file is neither slow nor observed, so it gets neither
treatment. A configuration caught half-saved reads as unreadable and says so,
rather than taking the screen down.

The version column
------------------

The header states the **installed** version once; each row shows the version that
session is actually running, gently colored when the two differ.

They differ more often than it looks like they should. A session keeps running the
binary it started with, so upgrading ``claude`` changes nothing for a session
already up — and there is no sign of that from inside the session, which is why it
belongs on a board rather than in anyone's memory. :doc:`fleetupgrade` plans the
restart; this only says who needs one.

"Installed" is the version ``claude`` would start **now** — ``shutil.which`` first,
then the native ``~/.local/bin/claude``. It is deliberately not the newest release
published upstream: that needs the network, and this board's contract is local
sources. So a row matching the header means "running what a restart would give
it", not "running the newest thing that exists".

**Two install layouts, and only one names the version in a path.** The native
installer keeps versions side by side under ``.../versions/<v>/``; the npm install
puts one binary under ``node_modules/@anthropic-ai/claude-code/bin/`` and upgrades
it in place, so only the ``package.json`` beside it says which version it is. Both
are read, and a binary that answers neither way is asked directly
(``claude --version``), cached against its own size and mtime so a watched board
costs one ``stat`` per draw rather than one process launch. An in-place upgrade
changes both, so the cache invalidates exactly when it must.

A session whose binary was **replaced under it** reads ``?``. ``/proc/<pid>/exe``
says ``(deleted)``, and the package beside it now describes the new binary — so
reading it would draw a session still running the old one as already upgraded.
That is the single error this column must not make, and ``?`` is the board's word
for it. The native layout is unaffected: versions sit side by side, so a deleted
path still names the version it always named.

Both facts come from ``fleet.versions``, which :doc:`fleetupgrade` and
:doc:`fleetsnap` also read. They each derived it for themselves until 2026-10-06,
and the two copies had already drifted in shape — a regex for the component after
``versions/``, against ``basename`` of the resolved symlink. Both answer
``2.1.292`` on today's layout, and only the first still does when the binary sits
one level deeper. ``fleetsnap``'s copy was the one that mattered: its answer goes
into the manifest a restore is rebuilt from.

An unknown version prints ``?`` and is **not** colored. Coloring it would send
someone to upgrade a session over a source that failed, and an unreadable
installed version leaves every comparison unknown rather than marking the whole
fleet stale.

Pending software updates
------------------------

With an ``[updates]`` section in the configuration, the board reads a file that
some other program derives this machine's pending updates into — a root timer,
typically — and shows what it found. It **declares nothing and asks nothing**:
the same contract as every other source, and the reason a design where producers
push status was refused on 2026-10-03.

The path is configuration because it names a host, and nothing in the
application may::

   [updates]
   status = "/var/lib/<host>-updates/status.json"
   stale_hours = 36

With no such section the board says nothing about updates. That is the one
absence here which is not a failure — it was never asked for — and it is
distinguishable from a configured source that could not be read.

**Nothing renders as "up to date" except a check that ran and found nothing.**
A missing file, an unparseable one, a ``schema`` this board has not been taught,
a check that reported ``ok: false``, or one with no readable timestamp all read
as a problem. A check older than ``stale_hours`` still shows its numbers, marked
``STALE`` in words rather than left to a reader doing arithmetic on an age: a
checker that stopped running must not look like a quiet machine.

A file with **no** ``schema`` key is read as schema 1, which is the contract the
first producer was written to. Treating that absence as a mismatch would break
the feature on the day it arrived.

Whatever the producer put in ``error`` is shown, flattened to a single row and
cut to the terminal's width — see `A string from a file gets one row, and no
more`_. The file keeps the full text.

``reboot_needed`` is flagged in the **header**, beside the clock, rather than in
the footer with the aged sources. It is the one fact here that is true *now* and
is about the fleet rather than about a package list: a reboot ends every session
on the machine.

It is raised **even when the check itself failed**. The producer derives it
independently of the package preview — from the running kernel and ``zypper
needs-rebooting``, outside the branch that can fail — precisely so that it
survives one. Withholding it on ``ok: false`` would hide a true, current,
fleet-ending fact at exactly the moment the other half of the check broke. Only
an *unknown* source withholds it, because there the document could not be
interpreted at all.

Who a warning is for
--------------------

Three kinds of line, and the paint follows **who must act** — not how alarming
the sentence sounds, and not how bad the underlying event is:

.. code-block:: text

   ! more than one client is attached to the tmux server
   alpha: job 1234567 ended TIMEOUT
   ? cluster query failed for 2h -- live work is UNKNOWN, not none

Red with a ``!`` means *nobody but you*. A named session in front of it means
the line is addressed to that session, and the sentence carries the command that
settles it. A dim ``?`` is the board's own word for a source that could not
answer, used here as it is used everywhere else on the screen: an outage nobody
at this keyboard ends is an unknown, not a thing to go and do.

Until 2026-11-19 all three were one red ``!``. Eight conditions printed
identically, and exactly **one** of them — a second client on the tmux server —
was the reader's to act on. The rest were bookkeeping with a known one-line
remedy and no owner, so the only reader became the owner by default: he read the
board and asked the coordinator to run the command. A screen that cannot say who
a line is for addresses every line to whoever is looking.

That is :doc:`../checks-that-reassure` pointed the other way. The document is
about a check that fails toward calm; this is about a check that is loud whatever
happens, and the cost is the same either way — **a line that is usually red is
one nobody reads on the day it is true.** The rule was already written down three
times in this repository, for the mail window (:doc:`fleetmail`), for the backup
line below, and for the update check. It had never been applied to the one place
that prints the word ``!``.

A fourth kind was removed rather than repainted. A registration whose watcher has
exited over a job ``sacct`` calls ``COMPLETED`` has no decision left in it at all,
and :doc:`fleetwatch` now sweeps it instead of listing it with the command that
removes it. The best thing to do with a warning nobody has to think about is not
to print it in a quieter color.

**A note from an older cache is painted loud.** ``--watch`` reads a cache up to
ten minutes old and a board can be upgraded under a running one, so a note may
arrive with no audience on it. The absent field is unknown, and an unknown here
means the loud reading: a board must not quieten a warning on the strength of a
field that was not there to say it could be quietened.

Results that never reached a session
------------------------------------

Above the updates count, because an undelivered result is news a session is
missing *now* where a package count is a chore that keeps::

   alpha: 1 undelivered result(s) -- fleetnudge --pending

``fleetnudge`` writes the undelivered content to ``<state>/pending/`` when both of
its channels are shut; see :doc:`fleetnudge`. The line exists because the defect
it answers was a result that lived only in a log nobody opens: it sat finished and
unreported for 7h47m and surfaced because a human asked. A count belongs where a
human is already looking.

An unreadable ``pending`` directory draws ``UNKNOWN``, not silence, and an
unparsable file in it is counted beside the readable ones. A directory that is
entirely unreadable news must not read as nothing pending — which it did until a
test was written for exactly that case, because the first one keyed on the record
count and a readable record was sitting beside the broken one.

Mail from another fleet
-----------------------

The same failure one fleet over, and it draws on the same rule. A message from a
correspondent is fetched into a file and then **nudged** into the recipient's
pane; when that nudge does not land, the news is on this disk and its reader does
not know. Beside it sits the one line that says whether anything is still
bringing mail in::

   mail: last from south/coord 3h ago; fetched 7m ago
   mail: 1 not delivered to beta, 1 quarantined; fetched 7m ago -- fleetmail inbox
   mail: last from south/coord 3h ago; NO FETCH FOR 1d 4h
   mail: nothing received yet; NO FETCH TIMER -- fleetmail timer

**Both halves are always on the line, and that is the point of the line.** The
delivery record under ``<state>/mail-delivered.json`` describes only mail that
was *fetched*, so a fetcher that died leaves a perfectly clean record behind it —
nothing quarantined, nothing undelivered, because nothing arrived. A line that
read the record alone would fall silent at the moment it stopped being true.
That is family **A** in :doc:`../checks-that-reassure`: the check cannot
distinguish itself from its target.

So the second half is asked of **systemd** rather than of :doc:`fleetmail`, which
writes no trace at all when a fetch finds no new mail. The timer records its last
trigger whatever the fetch found, and asking it also means the line still reports
on a *deployed* copy of ``fleetmail`` older than the board — which is the normal
arrangement, since the timer runs a pinned checkout rather than the working tree.
Two ``systemctl --user show`` calls, about 25 ms.

Staleness is checked **before** the exit code. A timer that stopped triggering
leaves its last exit code sitting there unchanged, so a fetcher dead for a day
would otherwise report the cheerful status of whatever it last did. The window is
three polls and never less than half an hour: one missed tick is a suspend or a
slow boot, three in a row is a fetcher that is not coming back, and a line that is
usually red is one nobody reads on the day it is true.

An exit code is translated rather than printed bare. ``4`` is *the mailbox could
not be reached* — which reads as success to anyone who assumes only ``1`` is
failure, and that is the one reading this line must not allow.

The quiet case prints too, for the reason the backup line does. And a delivery
record that cannot be read draws ``mail: UNKNOWN`` **with no fetch age beside
it**: an age there would read as reassurance about the question that could not be
answered. A fleet with no ``[mail]`` section draws no line at all — silence by
choice, the one absence here that is not a failure.

A document the machine has moved past
-------------------------------------

The updates line carries its age, which is honest, and its **count**, which stops
being true the moment a human installs the updates it lists. On 2026-10-23 the
board advertised ``47 updates`` for nearly seven hours after those 47 had been
installed — a line that was right about when it was written and wrong about what
it described.

An install does not need to reset anything, and nothing hooks the package
manager. **The machine already says which snapshot it is on, and the document
already says which one it was aiming at:**

.. code-block:: text

   updates: 47 updates were pending 6h ago -- SUPERSEDED, this machine is
            on 20261021 now; the check has not re-run

The test is deliberately narrow: a document is superseded only when the machine
has reached the ``target_snapshot`` **the document itself named**, not merely
when the ids differ. On a release distribution ``VERSION_ID`` is something like
``15.5`` while a producer may record a date, so "differ" would be true for ever
and the board would cry supersession permanently. Reaching the stated target
cannot false-alarm, because it is the document's own definition of done.

Unknown is not fine. If ``/etc/os-release`` cannot be read, or carries no
``VERSION_ID``, or the document names no target, the line is printed exactly as
it was before — the count with its age, which is never wrong, only incomplete.

The last backup
---------------

Configured in ``[backup]`` (see :doc:`../configuration`), and silent when nothing
is. The line is printed whether the news is good or not:

.. code-block:: text

   borg: host-2026-10-27T02:30:01, 3,003,147 files, 41.6 MB new - 2h ago
   borg: NO ARCHIVE FOR 40h -- the last one is host-2026-10-26T02:30:01; last
         run: skipped -- another borg holds the lock
   borg: UNKNOWN -- ~/.local/state/borg/last-archive.json does not exist

A machine configured with several repos gets one line each, in configuration
order, each with its own color:

.. code-block:: text

   borg: host-2026-12-03T02:30:00, 2,769,049 files, 634.3 MB new - 12h ago
   borg-share: NO ARCHIVE FOR 40h -- the last one is host-2026-12-01T15:06:41

One repo going stale never colors another. They fail independently, and a board
that reported the worse of the two would call the backups broken on a night the
local repo did exactly what it was asked to.

The size is **what this run stored**, not what the archive holds, and the unit
scales. It was ``"%.1f GB"``, which made an ordinary 41.6 MB incremental, a
400 KB one, and a run that stored *nothing at all* the same four characters:
``0.0 GB``. On 2026-12-14 both of this machine's nightly repos read ``0.0 GB``
on a perfectly clean night, beside 2,797,654 files and 13.9 TB of source — so
the line could not have answered the one question it is consulted for, and no
morning would ever have revealed that. Below a kilobyte the figure is given in
bytes, so nothing stored arrives as ``0 bytes``: a statement rather than a
rounding. The word ``new`` is on the line because 41.6 MB beside a 13.9 TB
source is a healthy night, and a reader who takes the figure for the archive's
size reads it as a catastrophe.

Both the file count and the size print ``?`` when the producer's file does not
carry them. They used to be printed only when truthy, so an absent field made
the line merely *shorter* — and a shorter line reads as a fine line.

**A stanza that appears only on a bad morning cannot be told apart from one that
is not running** — the defect the kernel line already had, found by a reader going
to look for a warning the day after it landed. So a good night prints too, dim.

The alarm is the **age of the newest archive that actually landed**, and nothing
else. Not whether the job ran: a nightly backup that skips and exits cleanly is
exactly the case this exists for. Between May and October 2026 on the machine
this was written for, the producer mailed 18 skips and aborts to a local mailbox
nobody reads, and on 15 of those nights no archive was made.

**No exit code is read.** A good night exits 1 routinely — "file changed while we
backed it up" is a warning — so a board that colored on ``rc`` would be red most
mornings and would be ignored on the one that mattered. For the same reason the
file describing the latest *attempt* never decides the color: it is rewritten
whatever became of the run, so letting it speak would put a cheerful outcome
beside an archive two days old. It supplies the detail once the alarm is up.

Missing, unreadable and stale are kept apart, although all three are red, because
the sentence a reader needs differs: a producer that has never written, one that
wrote something this board cannot read, and one that is working and whose last
success is too old.

The kernel is read live, not from that document
-----------------------------------------------

``fleet.kernels`` compares the running kernel against the newest one installed,
on every draw, from the filesystem and with no subprocess. The reason is timing
rather than purity. The update document is written by a **daily timer**, while
this fact flips the moment a ``zypper dup`` unpacks a kernel: on the machine this
was written for a kernel landed at 08:42 with the next check due at 06:21 the
following morning — twenty-two hours in which a board reading only the document
would have said nothing. It is also the direction a stale document gets wrong in
the *reassuring* sense once the reboot finally happens, and an alarm nothing can
clear is how a true one gets missed.

When they differ, the header carries both releases and how long the wait has run:

.. code-block:: text

   REBOOT NEEDED (kernel 7.2.11 -> 7.2.14, waiting 72h)

Only the part that **differs**. The releases are ``7.2.11-1-default`` and
``7.2.14-1-default``; the shared tail carries nothing, and this header is already
long enough to wrap a narrow pane — a reminder that wraps is a reminder read as
noise. Shared components only, never a fixed number of them: when the *flavor*
differs, as in ``7.2.11-1-default`` against ``7.2.11-1-rt``, that is the whole
point of the line and both releases print in full.

The wait is the number that actually decides something. An owner reading this
already knows a reboot is owed; what they do not know is how long they have been
putting it off — and the reboot usually waits on whatever the fleet is in the
middle of, so it is owed in days rather than minutes.

**An installed kernel is a directory under** ``/lib/modules`` **that contains a
kernel image.** The directory alone will not do:
``/lib/modules/7.0.3-1-default`` on this machine is owned by no package at all
(checked with ``rpm -qf``), left behind when its kernel went. A
newest-directory-wins scan reads a leftover as installed, and the dangerous
leftover is a *newer* one — it produces a permanent warning about a reboot that
would change nothing, which is the kind of alarm that trains an owner to ignore
the real one. Requiring the image costs one ``stat`` and no knowledge of the
package manager.

A running kernel that is **not installed at all** also reads as pending: it has
been removed from under the machine, and a reboot is equally the answer.
Unreadable is ``kernel: ?`` in the header, never silence — this is read locally,
so failing means something odd about the machine itself, and omitting it reads
exactly like a machine with nothing to report.

The document's own ``reboot_needed`` is believed until the machine answers it
-----------------------------------------------------------------------------

The header raises a reboot on either half: the live kernel comparison above, or
a ``reboot_needed`` in the update document — which the producer derives from
more than the kernel, ``zypper needs-rebooting`` reporting core libraries
replaced under a running system among them.

That field is a claim about **the moment it was written**, and a boot since that
moment settles every reason it could have given. The file cannot notice, and the
next check may be most of a day away. Observed 2026-11-05: the 06:15 check
recorded a reboot owed for kernel 7.3.0 against 7.3.1 installed, the machine was
rebooted at 09:01 onto 7.3.1, and the header went on demanding a reboot. It was
the very failure this section already warns about, arriving through the half
that had not been fixed.

So the board compares the document's ``checked_epoch`` against the machine's
boot clock, and a document written before the running boot no longer speaks for
it. The header then shows the live release with a note, rather than falling
silent::

   kernel 7.3.1-1-default (rebooted since the check)

Said out loud because the two sources disagree, and a reader who knows the
producer still claims a reboot is owed needs to be told which one the board
believed.

**Only a boot proven later than the document retires its claim.** An unreadable
``checked_epoch``, or no boot clock — ``/proc/stat`` is Linux's — is unknown,
and an unknown leaves the alarm standing. A reboot wrongly still demanded costs
a reader a glance at ``uname``; one wrongly retired costs them the next reboot.

This retires a claim; it does not make the machine's reboot state knowable.
Anything a reboot owes from *after* the boot is the next check's to find, and
the document's age goes on being shown so a reader can see how long ago that
was. The live kernel comparison is untouched and still speaks for itself — a
reader who rebooted into an older kernel from the boot menu has rebooted since
the check and still owes a reboot, and that half is what tells them.

Under WSL2 the kernel is Windows's, not the distribution's
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Windows supplies a WSL2 machine's kernel from one image,
``C:\Program Files\WSL\tools\kernel``, which ``wsl --update`` replaces. The new
kernel loads only after ``wsl --shutdown``; a reboot of the distribution does not
load it. ``/lib/modules`` holds an empty directory for each kernel WSL has ever
booted and no image in any of them, so the scan above read ``kernel: ?`` on every
WSL machine. Worse, a distribution ``kernel-default`` package would sort above the
Microsoft release and read as a reboot owed for ever.

So for a release ending in ``-WSL2`` the scan is not run. The running kernel is
compared against the release the Windows image names in its x86 boot header (a
few hundred bytes read, still no subprocess). When they differ the header names
the command that clears it:

.. code-block:: text

   REBOOT NEEDED (kernel 6.18.33.2 -> 6.18.40.1, waiting 3d; wsl --shutdown)

The wait is measured from the image's **change** time. The WSL package keeps the
build date as the modification time, which can be months before the install.
An unreadable or unrecognized image is
``kernel: ? (WSL kernel image unreadable)``: ``/mnt/c`` not mounted, WSL installed
somewhere else, or an ARM64 image, which has no such header.

A custom kernel set with ``kernel=`` in ``.wslconfig`` is **not supported**.
Finding that file means asking Windows for the user's profile. On such a machine
the board reads pending for as long as the custom kernel runs: wrong, but loudly.

``--json``: the facts, for something that is not a terminal
-----------------------------------------------------------

``fleetboard --json`` prints one document and exits. It is **not a rendering of
the board** — no lines, no columns, no padding, no colour. A caller that wants
the board's words can run the board.

It comes through the same ``gather_facts`` the two views do, and that is the
point. The views already share one derivation; a serializer that rebuilt the
inputs its own way would move the disagreement up a level instead of removing
it. What is a ``?``, what is blank and what is absent is the same answer however
this board is read.

Three things follow from being a document rather than a screen.

**Every age is a stamp, not a phrase.** ``7m ago`` is computed against the clock
of whoever wrote it, and a document that travels — to a file, to a page, to
another machine — outlives the moment its phrasing was true. Two stamps are
carried and a reader needs both: ``generated``, when the command ran, and
``cache.at``, when the slow sources behind ``ctx`` and ``work`` were last read.
A fresh document can hold an hour-old context size, and nothing in the figure
itself says so.

**Absence keeps its shape.** ``ctx_k`` is ``null`` and never ``0`` for a context
that was not read; ``parked`` is ``null`` when the configuration could not be
read and ``[]`` when nothing is parked; ``cache.work_known`` is false when the
cache predates the field, and then every ``work`` is ``?``. Flattening any of
those would report a source that failed as a fleet with nothing to say.

**Rendering is left behind.** ``state_color`` and ``ver_color`` are dropped
rather than emitted and ignored: a colour in a data feed invites someone to
depend on it.

``--json`` takes ``--refresh``, which means what it always means. It refuses
``--watch``, ``--view`` and ``--parked``, because a document has no layout and
does not redraw, and a flag accepted and quietly dropped is how a caller comes
to believe it did something.

Every column is measured, not assumed
-------------------------------------

Both views take their column widths from **the data on this draw**. A constant is
wrong in both directions: it wastes room on a fleet whose windows are numbered,
and on a fleet whose windows are named it overflows.

Overflow is the worse half, because a fixed width does not truncate an over-long
value — it borrows the separating space. On 2026-12-10, on a 245-column pane with
ninety columns to spare, a window named for its content made ``8:documentation``
15 characters against a ``win`` column of 14::

   site-repo            8:documentationidle     2.1.337    164k
                          ^^^^^^^^^^^^^^^^^ two columns, fused

The compact view had measured since the day it reflowed; the full view held its
own constants, which was the second derivation of one width. It measures now, and
the session name — a fixed 21, with the same bug waiting one character away — is
measured with it.

The board reports its own age
-----------------------------

``--watch`` re-reads ``fleet.toml`` on every draw, deliberately, so an edit is
noticed without a restart. It does **not** re-read its own code: the module
objects are the ones imported at launch. A configuration form that needs newer
code than the running process holds therefore raises inside a reader, and the
board reports it the way it reports anything a source could not give — as a
problem with the data.

That happened on 2026-12-08. A board started before ``[[backup]]`` was understood
drew::

   backup: UNKNOWN -- could not read [backup] ('list' object has no attribute 'get')

which reads as a fault in the producer. Two sessions went looking at the backup
data, which was correct throughout. Nothing on the screen said the board was the
stale thing in the room.

So a board older than the tree it was loaded from says so first, above everything
else, and claims the errors beneath it:

.. code-block:: text

   board: running 0.15.0, 0.16.0 on disk -- restart this pane; errors below may
          be its age, not the data

The check is **the version in this process against the version in the tree it was
loaded from** — not file mtimes, which move on every edit and would mark the board
permanently stale while anyone worked on the repository. It is the same question
the version column already asks of every session, asked of the board itself.

A version it cannot read is said rather than skipped, dim: a board that could not
check its own age must not look like one that checked and was current. That case
is reachable — a deploy worktree moves under a running board.

Restarting the pane is ``tmux respawn-pane -k``, not Ctrl-C: a board pane's
``pane_pid`` is the python process with no shell under it, so an interrupt closes
the pane.

What scrolls off is what does not change
----------------------------------------

Everything time-sensitive sits **directly under the header**: pending updates, the
cluster/context stamp, every warning, and any pane belonging to another
fleet. The live roster follows, and the parked count last.

It was the other way round until 2026-10-21, and the cost was measured rather than
imagined. The board was 36 lines. Eight of the fleet's seventeen panes are under 40
rows. Of those 36 lines, **fourteen were the parked list** — durable, declared in a
file, identical tomorrow — and **three were the footer** carrying the updates
count, the cluster stamp and every warning. The largest block was sessions that
are not running; the smallest was everything a glance is for. And it got worse with
use: the parked block grows each time a session is parked, pushing the footer
further down.

The rule, which outlives this particular layout: **anything that can scroll off
should be the thing that does not change.**

This matters more than one hidden line. ``fleetwatch`` and ``fleetboard`` have had
a long run of work making their warnings honest — the classifier for declined
nudges, dead-watcher detection, the ``(all)`` row guard — and every bit of it
assumes the warning is *read*. A true alarm printed below the fold is the same end
state as a false one printed above it. ``docs/checks-that-reassure.md`` carries the
sibling case from the other side: a permanent red line gets read past, and then a
real hole lands where nobody is looking. This is that failure one step earlier,
where the line never reaches the reader at all.

The ``!`` warnings stay **with** the stamp that dates them rather than being
hoisted above it. Each is true as of that moment and no later, and a red line with
no age beside it invites being read as current when its source stopped hours ago.

Whose fleet a pane is in
------------------------

Two fleets can share a machine. A pane labeled with **another** fleet's
``@fleet`` is listed separately as *not this fleet* and takes no part in anything
else the board says. Since 2026-10-20 a pane with **no** ``@fleet`` is treated the
same way: a pane no tool has stamped is a pane no tool is known to own.

That is the opposite of how it shipped, and the order mattered more than the
answer. Zero panes carried ``@fleet`` when the label landed, so excluding the
unlabeled would have emptied every tool at once — ``fleetsnap`` seeing no fleet,
``fleetupgrade`` nothing to roll. The permissive rule shipped first, every pane
was stamped by :doc:`fleetinit` ``--label-panes``, and the flip came after, on a
precondition checked against the **configured** name rather than against the panes
alone: 15 of 15 labeled, 0 unlabeled, and ``[fleet].name`` equal to the label they
all carried. Unanimous panes still vanish if the configuration disagrees with all
of them.

With no name of its own, a fleet counts everything as its own: one that has never
been named cannot say which panes are not its, and guessing in the excluding
direction would hide real members. That is the one branch that still fails toward
inclusion, and it is reachable only before :doc:`fleetinit` has run.

A string from a file gets one row, and no more
----------------------------------------------

Every piece of text on this board that did not come from the board — an error
from the update checker, an archive name, the reason a backup run gave for
stopping — is written by a program that does not know it is being read onto a
fixed-shape screen. The board decides how much room it gets.

On 2026-11-01 the update checker ran ``zypper dup --dry-run`` into a dependency
conflict, which asks an interactive question. It could not answer one, so it
recorded what it had read: a truncated prompt, five markup elements, each on its
own line. The board interpolated that into its one-line update row and printed
it, and six rows of markup landed between the header and the session table —
pushing the top of a ``--watch`` off the screen. Nothing was wrong with the
producer, and nothing was wrong with the string. Assuming it was one line was
the whole of the bug, and the next such string will come from a different
program.

So a foreign string is flattened where it is drawn. Control characters go,
escape sequences first — a status file is not a place a terminal should be
driven from, and an unstripped escape recolors every row after it, which would
make this board's own red something a source could switch off. Whitespace
collapses, so a newline cannot make a second row. What is left is cut to the
width the terminal actually has, with ``…`` to say the file holds more.

It is **bounded, not edited**. Markup that fits stays, because the board does
not read these strings well enough to decide which part of one is noise, and a
renderer that quietly dropped some of the evidence would be the worse bug. Where
a row is cut, the file named in the configuration still holds all of it.

The flattening happens at the draw and never in the functions that read the
files. Those answer for what the file said, so that a later reader of theirs
gets the real text rather than a copy cut to the width of one terminal on one
afternoon.

A string that was only whitespace, or only control characters, comes back empty
rather than blank-but-present, so the label it was going to sit beside falls
back to saying it has no reason to give. A label with nothing after it reads as
a source with nothing wrong.

Absence is rendered ``?``, never as a pass
------------------------------------------

A board that shows green because a source failed is worse than no board, and this
one has broken that rule twice — both found after it was written, neither by its
author.

**A failed cluster query is unknown work, not no work.** ``fleetwatch`` prints a
banner and exits ``0`` when its ssh query fails. Until 2026-10-04 this tool read
``fleetwatch``'s *display table* by column position, so a failed query produced no
rows that began with a digit, and the board recorded an empty job list and drew a
blank work column for every session. An unreachable cluster looked like a calm
fleet. It now reads ``--json``, where ``cluster_ok`` is a field; a banner is not.
The same change replaced two other column parses, one of which was the only way a
job that **ended badly** reached the screen.

**A missing cache is unknown, not empty.** ``None`` means "did not ask"; ``{}``
would mean "asked, and there is nothing". Only the first is true when a cache is
absent or will not parse, and only the first draws ``?``.

**No cluster configured is no work, not unknown work.** That is the same rule
applied the other way. With no ``[cluster.<name>]`` in ``fleet.toml``, the answer
to "what is running on the cluster" is known: nothing. ``fleetwatch`` used to crash
without a cluster, and the board drew that as ``?`` in every row. ``fleetwatch`` now
answers for itself (see :doc:`fleetwatch`). The board still asks it, because its
watcher and delivery warnings need no cluster. The work column is blank, and the
stamp says why:

.. code-block:: text

   context as of 2m ago; no [cluster] configured, so no cluster work

``fleetretire`` already treated this configuration as a choice rather than a
failure. The configuration is read again on every draw, so a ``--watch`` board
picks up a cluster added while it runs.

Under ``--watch`` the slow sources are re-run whenever the cache is older than ten
minutes. Without that, a watched board shows one measurement forever and merely
ages it in the footer — which is how it survived its own data loss for an hour on
2026-10-03 (see below) without anyone noticing.

Why it lives here
-----------------

It was written outside this repository, in the configuration directory, and moved
in on 2026-10-04. The configuration directory holds declared things — ``fleet.toml``,
briefs, colors — and this is code that reads this app's state layout and calls two
of its tools.

The split had a cost that was paid before it was fixed. On 2026-10-03
``fleetsnap``'s housekeeping globbed ``<state>/*.json`` and renamed this tool's
cache; every value on the board went to ``?`` and stayed there for an hour. Nothing
could have caught it: the dependency crossed a repository boundary and only one
side had CI. Both halves are now in one place with a test across the seam, and the
cache owns a subdirectory rather than sitting in a shared root.
