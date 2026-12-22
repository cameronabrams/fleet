fleetregister
=============

.. tooldoc:: fleetregister

Usage
-----

.. code-block:: bash

   # at arm time, from the session that starts the watcher:
   fleetregister <session> <jobid> <watcher-pid> ["note"]

   # when the work is a local process rather than a cluster job:
   fleetregister --local <session> <name> <pid> ["note"]

   # when the job has ended and its result has been read:
   fleetregister --clear <session> <jobid>

From a watcher that runs as a ``systemd-run --user`` unit, call it by absolute path
(``$HOME/bin/fleetregister``, or wherever ``install`` linked it). A unit gets the
user manager's ``PATH``, which after a reboot is only the system directories, so a
bare ``fleetregister`` there fails with "command not found", even if the same unit
worked before the reboot.

A registration is ``<state>/watchers/<session>-<jobid>-<pid>.json``:

.. code-block:: json

   {"session": "...", "job": "...", "pid": 12345, "starttime": "...",
    "armed": "<ISO time>", "note": "..."}

``--local`` adds ``"work": "local"`` before ``armed``.

``starttime`` is field 22 of ``/proc/<pid>/stat``. The pair (pid, start time) is
the identity :doc:`fleetwatch` checks; a registration without a start time is read
as dead.

Registering a pid that is not running fails. ``--clear`` refuses while the
registered process is still alive (same pid and start time, not a zombie), and fails
if nothing is registered for that session and job. ``--local`` changes none of
that.

Who clears a row
----------------

**Not the watcher.** A registration cannot be cleared by the process it names: at
that process's own ``EXIT`` its pid is still alive, which is exactly what
``--clear`` tests, so an ``EXIT`` trap calling ``fleetregister --clear`` is
refused with ``3`` and leaves the row behind. A trap like that is a stale
registration dressed up as a tidy one; log the clear command instead.

Clearing belongs to whoever outlives the watcher, and there are two of those:

.. list-table::
   :widths: 30 70

   * - cluster job, unmixed ``COMPLETED``
     - :doc:`fleetwatch` sweeps the row once the watcher is gone. Nobody is asked
       to do anything, because there is nothing left to decide.
   * - cluster job, any other ending
     - **kept on purpose.** ``TIMEOUT``, ``FAILED``, ``CANCELLED``,
       ``OUT_OF_MEMORY``, ``NODE_FAIL`` or a mixed set are the news, and the row
       is what keeps the news on the board until a person has read it and run the
       clear.
   * - ``--local``
     - **kept.** No scheduler can say local work succeeded, so the row is the
       receipt that somebody still has to read a result nothing else can vouch
       for. :doc:`fleetwatch` prints it with the exact clear command.

A row that is never cleared is not inert. A pid is reused — measured on this
workstation at full wrap in 8–19 days — so an uncleared registration eventually
names an unrelated live process, and then reads as a healthy watcher.

What a job key is
-----------------

A key is 1–64 characters, starts with a letter or digit, and holds only letters,
digits and ``_ . : + [ ] -``. It may be a cluster job id (``123456``), an array
task (``123456_7``), or a ``--local`` label (``nightly-build``) — deliberately
wider than any one site's job-id syntax, because it is a character class and a
length rather than a grammar. Anything else is refused with ``2``.

**The refusal is here because the registration is a credential spent later.**
:doc:`fleetnudge` has always refused a key its own pattern does not match, and
this tool used to accept any string at all — so a key with a comma in it, meant
as one row for a set of jobs, wrote a registration file, read on the board as a
healthy watcher, and refused *every* nudge it would ever carry. The reason was
fixed at the moment of registration; the news that hit it arrived hours later.
It happened twice with the same key, on 2026-12-21 and 2026-12-22, and both
times it was found by a coordinator reading the board rather than by the session
whose result was lost — whose watcher had been alive and polling correctly the
whole time.

One row per job, and one ``fleetregister`` call each. A watcher over a set is
several rows sharing a pid, which is a shape this tool already understands: see
*Who clears a row* above.

``--clear`` does **not** check the key. The rows that most need clearing are the
ones written before this check existed, and clearing one is the remedy a reader
is pointed at; a validator on the remedy would strand exactly the rows it was
added to clean up.

Exit codes
----------

.. list-table::
   :widths: 8 92

   * - ``0``
     - registered, or everything cleared
   * - ``1``
     - **nothing happened, and that is a fact about the registry**: no
       registration matched the clear, or the pid being registered is not running
   * - ``2``
     - **the call could not run at all**: a usage error, a job key
       :doc:`fleetnudge` could never deliver to, or a state directory that could
       not be resolved from ``fleet.toml``
   * - ``3``
     - a partial clear — something was skipped because its watcher is still live

``1`` and ``2`` are kept apart on purpose. The arity used to be taken with
``${2:?session}``, which writes its complaint to **stderr** and exits ``1`` — and
``1`` is "no registration matched". A watcher whose exit path read

.. code-block:: bash

   fleetregister --clear "$SESSION" 2>/dev/null     # the arity is <session> <jobid>

discarded the only evidence and got back the code meaning "there was nothing to
clear". Of the two readings available to the caller, the comfortable one was
indistinguishable from the true one, and the registration it failed to remove
surfaced much later as a report about a watcher nobody could account for, with
nothing connecting it back. Reported 2026-10-27 by the session that had written
that line. Too *many* arguments is refused for the same reason: ``--clear`` used
to ignore a trailing note copied from the register call.

Local work
----------

``--local`` says the registered pid **is** the work — a local process, not a
poller of a job running on the cluster. :doc:`fleetwatch` then answers "is this
still live" from ``/proc`` alone and never asks the scheduler about a name it
cannot know.

Without it, every registration read as cluster work, so a watch on a local
process was tested against ``squeue``, found absent (as it must be), and reported
as a monitor whose job had died — while the process was running normally. See
:doc:`fleetwatch` for what each kind is reported as.

Which pid
^^^^^^^^^

**The process whose lifetime is the work's lifetime.** A driver that runs a fresh
process per stage — a build tool launching one solver per task, a sweep looping
over runs — outlives every process it spawns. Registering one of those registers
a few minutes of a job with hours to go: the watch reports local work whose
process has exited while the work runs on, and the owner reads that as finished.

Nothing downstream can catch it. An exited pid looks identical whether the work
ended or only one stage of it did, and there is no scheduler to ask about local
work — which is the reason this flag exists at all.

This is the ``$!``-after-``setsid`` trap reached by another route: a status that
returns early because it was given a pid with a shorter life than the work. Same
cure — name the process that is still there at the end.

**The session that owns the work picks the pid.** Only it knows whether what it
started spawns stages. A coordinator that reads ``ps`` and hands over a pid it has
not reasoned about is quoting one frame of a process table that moves; asking for
a registration and letting the owner choose is the division that works.

**A field rather than a naming convention.** A job called ``crawl`` is not
evidence of anything, and this registry's whole premise is that a watcher
*declares* itself instead of being inferred from text. For the same reason a
registration made *without* the flag declares nothing at all, rather than
defaulting to ``"work": "cluster"``: the one mistake this flag exists for is
local work registered without it, and a default would turn that into a claim that
the work is on the cluster. Undeclared is checked against ``job_id_re`` and, if
it cannot be an id of this cluster, reported as something nothing can speak for.
