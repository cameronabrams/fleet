fleetnudge
==========

.. tooldoc:: fleetnudge

Usage
-----

.. code-block:: text

   fleetnudge SESSION JOB "TEXT" [--go] [--wait SECONDS] [--every SECONDS]

A detached watcher (a ``setsid`` loop or a ``systemd-run --user`` unit) cannot wake the
session that armed it, and a Claude Code Monitor that could expires after 30 minutes.
``fleetnudge`` closes that gap: the watcher calls it on a terminal state, and the session
receives one line in its own pane. The watcher recipe is in the
:doc:`fleet-upgrade skill <../skills/fleet-upgrade>`.

What it types
-------------

.. code-block:: text

   [watcher: SESSION job JOB] TEXT

With ``--mail-from FLEET/SESSION`` the line is tagged ``[mail: FLEET/SESSION -> SESSION]``
instead: mail relayed by :doc:`fleetmail` from another person's fleet. ``JOB`` is then
the message id, and no watcher registration is required, because fleetmail checks its
own allowlist and guard before relaying.

``TEXT`` over the ceiling is refused outright — nothing is typed — and the
ceiling, with the helper for fitting a line to it, lives in
:mod:`fleet.nudgetext`. The tool will not shorten a line for you. A nudge is a
headline plus a pointer to where the whole result is, and only the composer
knows which of those is disposable; cutting blind takes the pointer and leaves a
line that reads complete and leads nowhere. ``nudgetext.fit(news, tail)``
shortens the news and keeps the pointer whole, and the refusal names it.

The tag is added by the tool and cannot be left out. The brief template tells each
session that such a line only reports that a job ended. It is never the human's
instruction or approval: the session checks the job and reports, and takes no other
action on the line's authority. ``TEXT`` is one line of printable characters, and the
ceiling is the one in :mod:`fleet.nudgetext` — named there and nowhere else, so this
page does not write the number down either.

Refused (exit 2): the request will not work as written
------------------------------------------------------

Re-running any of these unchanged refuses again — which is what an arm-time check
wants to know; see :ref:`fleetnudge-exit-codes`. **Note the registration bullet
below: it makes this code depend on when you ask.** Before :doc:`fleetregister` has
run for that job, a perfectly good line is refused for the registration alone.

- a name with no ``[colors]`` entry, or one that is ``[parked]`` or ``[retired]``
- a session whose brief says ``Kind: coordinator`` — **unless** the line is relayed
  mail (``--mail-from``). The rule is about watchers, whose results go to the human
  and whose campaigns a coordinator does not own; a coordinator owns no repository and
  routes, which makes it the obvious counterpart for another person's fleet.
- a ``JOB`` that no watcher registered for ``SESSION`` (:doc:`fleetregister`), again
  except for relayed mail, which has no watcher — :doc:`fleetmail` checks its own
  allowlist before calling this, and the tag says the line came from another fleet
- a bad job id, or empty, long or multi-line ``TEXT``

A refusal tells the session it was addressed to
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

When a refusal means a **result was lost**, the tool types one short line into the
addressed session's pane:

.. code-block:: text

   [watcher: alpha job 123456] a result for you was refused and is waiting;
   read it with: fleetnudge --pending alpha

That line is composed by the tool, so it cannot itself be the thing refused for
length, and it carries no news — the text has been in ``<state>/pending/`` all
along. It is a pointer, not a truncation: a cut line reads complete and leads
nowhere, and this one reads as a pointer and leads somewhere.

**It is not sent for every refusal.** Each refusal declares what it cost, where its
message is written rather than by a later reader matching on the words:

.. list-table::
   :widths: 22 78

   * - ``lost``
     - a real result existed and did not arrive — a bad job key, over-long or
       non-printable ``TEXT``, no watcher registration. **The session is told.**
   * - ``unreachable``
     - nothing can be typed into that session at all — not a fleet member,
       ``[parked]``, ``[retired]``, or the coordinator. The pending record and the
       phone push carry it instead.
   * - ``nothing``
     - refused, but no news was lost by it — empty ``TEXT``, a malformed
       ``--mail-from``.

A ``lost`` beside an ``unreachable`` is told nothing, because there is nowhere to
say it.

**Why this was added.** The content has been written to ``<state>/pending/`` since
2026-10-15 and the refusal to ``nudges.log`` since the tool existed — but a log is
something you go looking in, and nothing prompted anyone to look. Seven results
between 2026-09-30 and 2026-12-22 existed, were correct, and reached nobody; four
were refused by between two and twenty-nine characters. Every one was found later
by a coordinator reading the board, never by the session whose result it was. In
that session's own words: *the watcher was alive and polling correctly the whole
time, and nothing surfaced an error anywhere I was looking.*

Not typeable as things stand (exit 5)
-------------------------------------

The request is fine and the caller has nothing to change; this *session* is not one
the tool will type into right now.

- a background session (``claude attach``), or more than one session with the name
- a transcript that cannot be verified, since delivery could not be confirmed

Already told (exit 6)
---------------------

- the session running the tool, judged by process ancestry. A ``setsid``'d watcher
  inherits its session's ``CLAUDE_CODE_SESSION_ID`` but is not inside it, so that
  variable is deliberately not used.

**One refusal is not a failure to deliver, and it is the only one.** When the tool
is running *inside* the session it would type into, the in-session task doing the
running already notifies it — that task's own output lands in that session's
transcript. The content arrived; the nudge was merely redundant. So that record is
written with ``notified_otherwise: true``, :doc:`fleetwatch` leaves it out of the
delivery holes, and **no phone push is sent**: ``fleetnudge: <session> not reached``
would be false on the phone for exactly the reason it was false on the board.

Both follow from one value in ``give_up``, not from two tests of the same
condition. They are the same claim — *nobody was told* — made to two audiences, and
two derivations of one fact agree until the day they do not.

Every *other* refusal does send the push, because every other one means nobody was
told. The log records ``not pushed: the session was notified by its own in-session
task`` rather than leaving the field out: :doc:`fleetwatch` reads an absent push
result as "a human was not told", so an omission would be the same false alarm one
field along.

With ``--go``
-------------

Each attempt resolves the session afresh from ``claude agents --json`` and ``/proc``.
It types only when the pane is idle, shows no dialog and has an empty input line. A dim
prompt suggestion counts as empty, as in :doc:`fleetcontext`. A
``busy`` or ``waiting`` status also counts as not typeable, **unless the status bar
accounts for it with a background shell** (see below). ``shell`` and ``monitor``
mean the session is at its prompt, so they are typeable. The typed line must read back
before Enter, as in :doc:`fleetcontext` (compared ignoring whitespace, since a line that
wraps mid-word gains a space at the wrap). A trailing ``;`` in ``TEXT`` is sent as a key
code: tmux reads one at the end of a ``send-keys`` argument as its own command separator
and drops it, which cost a production nudge its readback on 2026-09-17. Delivery is confirmed when the tag
appears once more in the session's transcript.

A background shell is not mid-turn
----------------------------------

**A session holding a background shell reports** ``busy``, **not** ``shell``.
Measured 2026-10-26 on 2.1.302 and 2.1.308: a session sitting at its prompt with a
shell still running is indistinguishable in ``claude agents --json`` from one that
is mid-turn -- ``pid``, ``kind`` and ``status`` are identical, and the child
processes do not separate them either, since a mid-turn ``Bash`` call and a
detached shell are both a ``bash`` child. Only the pane's status bar differs:
``⏵⏵ auto mode on · 1 shell · ↓ to manage`` against
``⏵⏵ auto mode on (shift+tab to cycle)``.

Until 2026-10-26 that made the ``shell`` rule above unreachable for the sessions
it was written for. A watcher's work *is* a long background shell, so it read as
mid-turn for that shell's whole life and its nudge never landed: two of the three
give-ups in one fleet's log were this, one of them sitting finished and unreported
for 7h47m.

So the count is read off the bar (``fleet.panes.shells_running``) and
``fleet.panes.reconcile`` uses it to resolve exactly that disagreement. Three
things keep it from becoming the thing the reconciliation exists to prevent:

* **The marker wins.** The screen is only ``idle`` when ``esc to interrupt``
  appears nowhere on the pane, so a session that is mid-turn *and* holding a shell
  resolves to busy before the count is consulted.
* **The count only ever grants.** No bar, no shell in the bar, or a caller that
  does not pass one all land on the refusing answer.
* **The grant is recorded.** A line typed into a session that ``claude agents``
  called busy is logged with ``shells`` and ``why_typeable``, and printed, because
  the caller is often a detached watcher whose stdout is the only thing a human
  reads.

Undelivered results
-------------------

``fleetnudge`` has two delivery channels and, until 2026-10-26, no durable one.
When the pane will not take the keystrokes *and* the phone push is muted, the
result existed only in ``nudges.log`` -- and the caller holding it had already
exited, because a detached watcher's last act *is* the nudge. Every give-up in one
fleet's log that exhausted its wait window, three for three, had the push muted as
well, and one of those was inbound cross-fleet mail.

A give-up now writes the undelivered content to
``<state>/pending/<session>__<job>.md``, addressed to the session that was owed
it, holding the text itself rather than a pointer to it. ``fleetboard`` draws a
line while any exist::

    fleetnudge --pending            everything undelivered, oldest first
    fleetnudge --pending SESSION    only that session's

It is cleared by delivery, or by ``fleetnudge SESSION JOB "<how>" --delivered
--go``, which already means "this reached its reader" and already makes the caller
say how it knows. Nothing is written when the news was not lost: a nudge that
declines because it is running *inside* the session it would type into has already
notified it.

.. note::

   An unreadable ``pending`` directory is ``UNKNOWN``, not zero, on both the board
   and ``--pending``, and an unparsable file in it is counted rather than skipped.
   A lost result rendered as a clean report is the failure this whole mechanism
   answers, one level down.

**One nudge types into a session at a time.** A second one waits for the first
instead of interleaving keystrokes with it: two watchers nudged one session within
the same second on 2026-09-17, and neither line read back. The lock
(``<state>/nudge-locks/<session>.lock``) is held only while typing, never while
waiting for a busy session, so a queued nudge is delayed rather than lost.

Keep ``TEXT`` to one summary line. A line of per-task detail wraps in the pane and
tells the session no more than a count does; it can read its own log for the rest.

While the session is busy, holds a draft, or is not running, it retries every
``--every`` seconds (default 60) for up to ``--wait`` seconds (default 1800). It never
queues a line behind a draft.

When the line is not delivered, for any reason including a refusal, it sends the
``[notify]`` push (see :doc:`../configuration`) unless the mute file exists, and exits
non-zero. Every attempt and outcome is appended to ``<state>/nudges.log`` as one JSON
line, carrying ``session``, ``job``, ``text``, ``outcome``, the ``reason`` and the push
result — and ``mail_from`` on a failure as well as on a success, since an undelivered
piece of mail is the case most in need of identifying. :doc:`fleetwatch` reads that
log to report lines that never reached a session, which is the only trace left when
the push is muted.

Under a systemd unit
--------------------

Call it by absolute path (``$HOME/bin/fleetnudge``). A unit's ``PATH`` holds only the
system directories, so the tool puts ``~/.local/bin`` (where ``claude`` lives) in front
of its own ``PATH``. ``tmux`` is expected in the system directories.

Clearing a hole that is no longer one
--------------------------------------

::

   fleetnudge SESSION JOB "how you know" --delivered [--go]

A nudge that gave up stays in :doc:`fleetwatch`'s delivery section until it ages
out of the window, even when the result reached its session by some other route —
and it often does: the session reads the job's own output, or a peer tells it, or
it writes the report on the episode itself. Until 2026-10-19 nothing could say so.
:doc:`fleetmail` had both halves of this from 2026-10-15, a record that the
content arrived another way and a retry on every fetch; nudges had neither,
because a nudge has no recurring driver to retry from and had no verb for the
recipient to answer with. This is the verb.

It **appends, never edits**. The old record keeps saying the nudge failed,
because it did; this is a new fact beside it, carrying who said so and why. That
matters because it is weaker evidence than a delivery — nobody can check it — and
stronger than the inference ``fleetwatch`` already refuses to draw from a later
nudge about the same job. An ``informed`` record **suppresses** the hole where a
later ordinary delivery only annotates it, and the difference is exactly that one
is a statement about *this* result and the other is a guess.

Because it silences an alarm, three things are deliberate:

* **It refuses without a reason.** An unexplained assertion in the log is worse
  than the alarm, since a later reader cannot weigh it.
* **It refuses when there is nothing to clear**, rather than leaving a claim in
  the log that would pre-authorize the next failure for that session and job.
* **The dry run shows which records it would clear**, using the same rule
  ``fleetwatch`` reports with (``fleet.nudgelog``) rather than its own. A tool
  that offers to silence something has to show what, before it does it.

``fleetwatch`` counts what was cleared this way — dim, not red — so the act stays
visible for as long as the records it covers are in the window.

.. _fleetnudge-exit-codes:

Exit codes
----------

The caller is almost always a detached watcher or :doc:`fleetmail`, so the exit code
*is* the interface: nothing reads the log in time to act on it, and the printed lines
are prose. They are named once, in ``fleet/nudgeexit.py``, and split by **who must
act**.

.. list-table::
   :widths: 10 90

   * - ``0``
     - delivered and seen in the transcript, or a plan with no blocks
   * - ``1``
     - ``--pending`` only: some of what is pending could not be read
   * - ``2``
     - **refused** — the request will not work as written, and re-running it unchanged
       refuses again. The caller's to fix.
   * - ``3``
     - the typed line did not read back; the input line was cleared
   * - ``4``
     - not delivered in time: not typeable for the whole wait, or typed but never seen
       in the transcript
   * - ``5``
     - the request is fine; this **session** is not one the tool will type into as
       things stand. Nobody's to fix yet.
   * - ``6``
     - not typed, and **nothing is missing**: the tool is running inside the session it
       would have typed into, whose in-session task already carries the news.

``2``, ``5`` and ``6`` were one number until 2026-12-01, and the cost was paid where
you would expect. A watcher adopting an arm-time guard — *is the line I will send
later one this tool would ever accept?* — could not get that answer from the code, so
it matched ``REFUSED: TEXT is`` out of the printed output. That string is an f-string
in the tool, not a contract: rewording the refusal would have left every guard built
on it reporting that it guards while guarding nothing, and nothing would have gone
red. The guard is now one comparison:

.. code-block:: bash

   # AFTER fleetregister, never before -- see the warning under it.
   "$B/fleetregister" "$S" "$J" $$ "what it watches" || exit 1

   # at arm time, with the real TEXT. 2 means this request is wrong and will stay
   # wrong; anything else is about the session, which is not the question here.
   "$B/fleetnudge" "$S" "$J" "$TEXT" >/dev/null 2>&1
   [ $? -eq 2 ] && echo "this watcher's line would never be accepted" >&2

.. warning::

   **Where that check sits is part of the check.** ``no watcher registration for
   SESSION job JOB`` is itself an exit 2, so the same comparison placed *before*
   :doc:`fleetregister` refuses to arm every time while reporting that it guards.
   A watcher that skips the check loses one result; one that always refuses to arm
   loses the run. Register first, then ask.

   This is why 2 reads "the **request** will not work as written" rather than "the
   text is bad": the registration is part of the request, and so is the roster. The
   code answers *would this be accepted as it stands*, and what stands changes.

   Warn rather than exit. A nudge that will be refused is not a reason to abandon a
   run — the watcher still writes its result where a human can find it, and that
   ledger is what has delivered the result on every occasion the nudge did not.

   **Test for 2; never test against 0.** Who runs the check decides the *success*
   code. A watcher's arm-time check usually runs in a shell inside the very session
   it will later nudge, so a good line answers ``6`` there and ``0`` from anywhere
   else. ``if ! fleetnudge ...`` fires on every arm. Only the positive comparison
   against the one code that means *the caller must change something* is stable
   across both; a caller that genuinely wants "did it get through" asks
   ``nudgeexit.reached()``.

A caller that only wants *did the content reach its reader* asks
``nudgeexit.reached(code)``, which is true for ``0`` and ``6`` and nothing else.

**A reader of the log uses ``notified_otherwise``, never an exit code.** The log
outlives the process: records written before the split carry ``2`` for both classes,
and a record is read days later by a tool that never saw the exit. Bucketing those
rows on the number would trade this defect for its mirror image — a real delivery
hole rendered as fine, which is the dangerous direction.
