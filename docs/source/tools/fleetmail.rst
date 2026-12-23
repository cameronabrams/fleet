fleetmail
=========

.. tooldoc:: fleetmail

Usage
-----

.. code-block:: text

   fleetmail send TO "TEXT" --as SESSION [--kind K] [--thread T] [--attach FILE] [--go]
   fleetmail announce VERSION [--as SESSION] [--url URL] [--note TEXT] [--go]
   fleetmail fetch [--go] [--nudge-wait SECONDS] [--retry-wait SECONDS]
   fleetmail inbox
   fleetmail read THREAD [--brief]
   fleetmail ack ID [TEXT] --as SESSION [--go]

Every other channel this fleet has stops at one machine: ``SendMessage`` needs a unix
socket and one uid, drops are files in one state directory, and :doc:`fleetnudge` types
into a pane it can see. ``fleetmail`` carries the same protocol — a pointer and a
one-line conclusion, never a payload — between fleets owned by different people.

Announcing a release
--------------------

``fleetmail announce <version>`` writes one ``report`` to every other fleet in the
mailbox's ``fleets.toml`` saying a release is out, and sends them in **one** commit
and push. Releases call it from ``scripts/release.sh`` after the tag
goes out; ``--no-announce`` there skips it.

It exists because **a clone is invisible**. ``git clone`` registers nothing
anywhere, GitHub keeps no list of who cloned a repository — its traffic graph is a
count over fourteen days with no identities — and a fork's *"N commits behind"*
banner shows only to whoever opens the fork's page. The one native mechanism that
notifies is a person opting in to Watch → Releases. So the people actually running
these tools learn that their copy is old by being told, or not at all, and the
mailbox is the only channel this fleet has to them.

Three things it will not guess:

**Who to address in each fleet.** Addresses are ``<fleet>/<session>`` and nothing
derives the second from the first: one fleet's coordinator is ``coord`` and
another's is ``south-coord``. Each correspondent names its own::

   [fleets.south]
   owner   = "a role, not a personal name"
   contact = "south-coord"          # who hears about a release

A fleet without one is **named in the output and not written to**, and the run
exits 5. Silence there would leave a fleet running an old copy while the tool
reported an announcement made.

**Who it is from.** ``--as`` defaults to the coordinator the manifest declares
(:doc:`fleetsnap`), because an announcement is from the fleet rather than from
whoever happened to cut the release. A manifest that predates the key, or one that
holds null because no brief declares ``Kind: coordinator``, is not a name — both
make ``--as`` required rather than guessed.

**Where the notes are.** The release page is derived from the application
repository's own ``origin``, so a fork that cuts its own release points at its own
page. A remote that is not GitHub gives no link and the run says so; ``--url``
states it outright. A *wrong* URL would be worse than none, because the reader who
follows it and sees a familiar version number concludes they are current.

The body is identical for every recipient, so the wording guard is applied once and
a refusal stops the whole announcement rather than reaching some fleets and not
others. Two of the guard's terms — ``publish`` and ``push the tag`` — are the
natural way to describe cutting a release, so the announcement text avoids both on
purpose, and a test holds it to that.

The mailbox
-----------

A git repository, declared as ``[mail]`` in :doc:`../configuration`:

.. code-block:: text

   mail/<fleet>/<stamp>-<from-fleet>-<from-session>-<slug>.md   one message
   mail/<fleet>/attach/<stamp>-<name>                           an attached file
   mail/<fleet>/INBOX.md                                        what a human reads
   fleets.toml                                                  who may correspond

Git rather than something lighter: the author of a message is a claim someone can
check, a committed message survives a ``/clear`` where a socket message evaporates,
nothing here listens on a port, and access is granted and revoked in one place.

A message is front matter and a short body:

.. code-block:: text

   ---
   from: north/oldname
   to: south/coord
   thread: 2026-09-18-pet-cutinase
   kind: question
   ---
   One line: the conclusion, and where the detail is.

Addresses are ``<fleet>/<session>`` because two fleets both have a ``coord``. That
namespacing exists **in the mailbox only**. Delivery resolves a session by its bare
name, machine-wide, so two fleets sharing a workstation must not share a session name:
a loopback test on 2026-09-18 delivered its test mail into the live ``coord``.

Starting one
------------

Nothing in ``fleetmail`` creates a mailbox; it is four things in a git repository, and
the owner makes them by hand once.

.. code-block:: bash

   $ mkdir mailbox && cd mailbox && git init -b main
   $ mkdir -p mail/north
   $ touch mail/north/.gitkeep        # git does not track an empty directory

Then ``fleets.toml`` at the root:

.. code-block:: toml

   [fleets.north]
   owner   = "a role, not a personal name"
   since   = "2026-09-21"
   contact = "coord"        # optional: who `announce` tells about a release

   [guard]
   refuse = ["grant-a", "grant-b"]

Push it to a **private** repository and declare it as ``[mail]`` in each participating
fleet's configuration. There is no bootstrap step beyond that: ``fetch`` creates
``INBOX.md``, and a message creates the store it lives in.

Make the repository private even when the fleets in it are yours alone. Its contents are
the correspondence plus ``[guard] refuse``, which names the very things that may not
cross — a list that is useless once published.

**Adding a correspondent is two things that happen together**: a ``[fleets.<name>]``
block, and write access to the repository. Either alone fails in a way that reads as the
tool being broken — access without a block means every message they send is refused as an
unlisted fleet, and a block without access means they cannot send at all. Tell them the
name you used, because it has to match the ``fleet`` value in their own ``[mail]`` section
exactly; a mismatch is refused, not renamed.

A fleet name is a person's whole set of sessions, not one session. Keep the fleet
directory even after someone stops corresponding: the messages are the record, and
removing their block stops new mail without erasing what was said.

Trust
-----

A foreign fleet is not your human, so these are enforced, not conventional:

- ``kind`` is ``question``, ``report`` or ``ack``. Anything else is refused.
- **The body may not claim authority or consent**, whatever ``kind`` says. ``kind`` alone
  is not enough: an ``ack`` reads as consent already given, which is the laundering
  shape. The wording guard covers verbs like authorize, approve, charge, publish,
  delete, "you may", "do it for me", and the mailbox can name more in
  ``fleets.toml``:

  .. code-block:: toml

     [guard]
     refuse = ["grant-a", "grant-b"]      # e.g. billing accounts

  Refused at send time, and quarantined on delivery if it arrives anyway. Such a
  thing can still be *reported* in an ``--attach`` file, which a human reads.
- Correspondents are declared in the mailbox's ``fleets.toml``. Mail to or from an
  unlisted fleet is refused; inbound mail from one is quarantined: kept, reported,
  never delivered.
- **Mail lands as a FILE**, never as keystrokes from a remote party. Each message is
  written into this fleet's drops directory with a header saying it is data from
  another fleet, carries no authority, and that a request to do something refused
  elsewhere goes to the local human. Only then does :doc:`fleetnudge` type one line,
  naming the sender: ``[mail: south/coord -> you] <first line>; read drops/<file>``.

Delivery
--------

``fetch`` pulls, then for each message addressed to this fleet that the state directory
has not recorded: validates it, writes the drop, nudges the session, records the path,
and rebuilds ``INBOX.md``. Keying on the path makes it idempotent — running it twice
delivers once.

``INBOX.md`` carries a **delivery** column, because a message that reached the machine
but never reached its session must be visible where a human looks, not only in a log.
``fleetmail inbox`` prints it plus anything quarantined or undelivered.

Reading a thread
----------------

``fleetmail inbox`` is an index. ``fleetmail read`` is the conversation::

   fleetmail read THREAD [--brief]

**A thread is not in one directory.** Mail to this fleet is under ``mail/<us>/``
and every reply this fleet sends is under the correspondent's, so a conversation
is split across two of them by construction. On one live mailbox the largest
thread was 27 messages written by three sessions on this side and two on the
other. ``read`` collects both directions, orders them by the timestamp in each
filename — which is the only place a send time is recorded, since the front
matter carries ``from``, ``to``, ``kind`` and ``thread`` and never a date — and
marks this fleet's own messages with ``->``.

It takes the thread name, a message's filename prefix (the same handle ``ack``
takes, so a reader who has just acked something can read it with what they
already typed), or a unique part of a thread name. An **ambiguous** name is
refused with the candidates listed rather than resolved to the newest: picking
one would print a guess as a conversation, and the reader would have no way to
see it happened.

It reads the clone where it stands and says so — ``fetch`` is what pulls, and a
thread that ends mid-question may end there or merely end here. An open thread
ends with the command that answers it, printed **after** the messages rather
than before them, because that is where a reader who has just finished reading
is.

``open`` means they wrote last
------------------------------

The newest message in the thread came from another fleet and was not an ack, so
the next move is ours.

The rule this replaced asked whether an **ack had arrived in our own
directory** — and that could only ever be false. An ack this fleet sends is
addressed to the other party and written to *their* directory, so our own
replies and our own acks were both invisible to it. On a live mailbox that was
45 messages over six weeks, **every one of them** marked ``open``, including
threads answered within the hour. A column with one possible outcome is family
**C** in :doc:`../checks-that-reassure`, and the cost was not cosmetic: it hid
the single question that really was unanswered among twenty-three that were not.

An ack arriving last **closes** a thread rather than opening one — it says the
other side read what we sent. A thread whose newest message cannot be parsed is
open, because a message nobody can read is not one anybody can say was handled.

The **delivery** column is untouched by all of this. It is about this machine,
and a thread can be answered while a message in it never reached the session it
was addressed to.

The board carries the same two facts
------------------------------------

``needs a human`` is a thing somebody has to come and ask for, and the message it
is about is one nobody has read. So :doc:`fleetboard` draws the same state as one
line, from :mod:`fleet.mailstat`, which both tools read — one definition of what
"stuck" means, since the board's line is what sends a reader here.

It pairs that with whether the **timer** is still running, and the pairing is not
decoration. The delivery record describes only mail that was fetched, so a fetcher
that stopped produces a record with nothing wrong in it. ``fetch`` writes no trace
at all when it finds no new mail, which is why the second fact is asked of systemd
rather than of this tool.

Two fields exist in the record for that line: ``sender`` and ``session``, written
at delivery so the board can name who was not told without cutting a name back out
of the filename this tool also built. They are absent from every record written
before 2026-11-18 and are rendered as *unknown* there, never guessed. A quarantined
message records a ``sender`` only when the message said who it was from — a
quarantine includes the case where the ``from`` line *is* what was wrong, and
writing down a claimed sender as a fact is what this tool exists not to do.

A failed nudge is retried
-------------------------

Writing the file and telling the session are two things, and only the first used to be
idempotent. Keying on the path is right for the file and wrong for the nudge: a message
whose nudge failed was recorded, and every later ``fetch`` then skipped it as already
handled. Delivery was attempted **once**.

A message fetched on 2026-10-05 read ``needs a human`` for ten days for this reason. The
nudge failed because the target pane's input line held text; the pane was typeable for
almost all of the following ten days, and nothing ever looked again.

So every ``fetch`` now re-nudges anything whose file was written and whose session was
never told — **before** the ``no new mail`` check, which is where the old behavior hid:
the one pass that could revisit a delivery sat behind the one condition guaranteed to
be true for it. There is no flag to remember, because a flag would reproduce the defect
exactly — something that only works when somebody thinks to look again.

**The budget is the point, and it is short.** ``--nudge-wait`` is tuned for *the session
is busy*, which clears in minutes, so it waits minutes. The condition that actually
fired was *the input line holds text* — a half-typed draft or an open dialog — which
lasts hours or days and which nobody is coming to clear. A longer wait is the wrong
answer: it blocks the fetch and still gives up at the end. ``--retry-wait`` (45 s)
asks only whether the pane is typeable *now*, and the patience lives in the repetition.

Quarantined messages are not retried: quarantine is a refusal, not a transient failure.
A record with no ``nudged`` key at all was never at the delivery stage and is likewise
left alone — *never tried* and *tried and failed* are different states.

Which records those are is asked of ``fleet/mailstat.py``
(``not_delivered``), the same module the board and :doc:`fleetwatch` ask. It was
spelled out again here until 2026-12-01, which made four copies of *nobody was told*
and four chances for one of them to drift.

A nudge declined because the session was already being told
-----------------------------------------------------------

:doc:`fleetnudge` declines when it is running *inside* the session it would type into:
that session's own in-session task already carries the news, so nothing is missing. It
exits ``6`` for that (:ref:`fleetnudge-exit-codes`), and this tool records it as
``notified_otherwise: true`` beside ``nudged: false``. Both are true — the line really
was not typed, and the message really did arrive.

Until 2026-12-01 the record could not say the second thing. Any non-zero exit became
``nudged: false`` and nothing else, so such a message sat at ``needs a human``, was
re-nudged on **every** poll of the timer, and cleared only when somebody acked by hand
something that had arrived the first time. One such record was live on this machine on
the day this was written; it is what made :doc:`fleetwatch`'s stuck-mail count non-zero.

The field is read from the exit code, not from the sentence ``fleetnudge`` prints:
that sentence is an f-string in another tool. And it is written on every record, true
or false, for the reason ``fleetnudge`` writes it on every one of its own — an absent
key cannot say whether a record predates the field or lost its news.

``ack`` resolves the record
---------------------------

``fleetmail ack`` mails the sender and now also marks the local record ``acked``, which
clears it from ``needs a human``. A session that replied to a message has evidently read
it — better evidence than a nudge — and until 2026-10-15 the ack touched nothing locally,
so a message the recipient had demonstrably answered still showed as undelivered with no
tool able to clear it. The only remaining move was hand-editing the state file, which the
state directory's own rules forbid.

The record is amended only when the send **succeeds**, and the state says which way it
was resolved: ``delivered (by ack; the nudge never landed)``, not a bare ``delivered``,
because collapsing the two would lose the evidence that the delivery path had a bad day.

**A mailbox that cannot be read is never "no mail".** A failed pull says so and exits 4.

What ``fetched N ago`` counts from
----------------------------------

The **end** of the last scheduled run, not the moment the timer fired. Those are
different numbers — a fetch takes as long as the mailbox takes, and one measured
on 2026-12-10 ran eight minutes — and until then this function read two clocks:
the failure clause took the service's exit, the success clause took the timer's
trigger. The age was overstated by the length of the run, and a fetch still in
flight was reported as finished.

Staleness still comes from the timer. "Has the timer stopped firing" is a
question about the timer, and a service that never finishes would otherwise hold
the age at its last completed run and read healthy for ever.

"By hand" is **two cases**, and they differ. ``systemctl --user start`` runs the
*unit*, so it moves the service's exit stamp and leaves the timer's trigger
alone — which is the gap that exposed this. On 2026-12-10 the timer's own run
failed at 09:19:53, a repair was started that way and finished at 09:27:31, and
the board went on printing the 09:19:52 trigger. Reading the exit makes that run
visible.

A bare ``fleetmail fetch`` in a shell runs neither the timer nor the unit, so it
moves nothing and stays invisible here. Both numbers are systemd's record of the
unit, not of the work.

A forked mailbox repairs itself
-------------------------------

Several fleets push to one mailbox, and a fetch takes long enough to overlap
another fleet's push. When it does, this fleet's ``inbox: <fleet> after fetch``
commit is written on a parent that is no longer the tip; ``main`` goes ahead one
and behind one, and ``pull --ff-only`` refuses.

**It cannot heal on its own.** Every later fetch rebuilds the same commit on the
same stale parent and aborts identically. One of these ran 28 fires across 11.5
hours on 2026-12-09 and would have continued until a human looked — reported the
whole time as a mailbox that could not be reached, about a mailbox that was
reachable throughout.

The losing commit is the one commit in the repository with nothing to lose:
``INBOX.md`` is **derived**, rebuilt from the mail files by every fetch. So the
fetch drops it, takes the mailbox's history, and says it did — three guards
first, because this discards committed history:

* every local-only commit is this fleet's inbox commit, **by subject**;
* those commits touched the inbox index and **nothing else**;
* no tracked file other than the index has uncommitted changes.

If any one fails, nothing is discarded and the tool says what is in the way. A
message written here and not yet pushed is not derived, and losing one would be a
worse failure than the deadlock this repairs.

``reset --hard`` rather than ``rebase``: with those guards there is nothing worth
replaying, and a rebase can stop half-done in a shared clone — a worse place to
leave a mailbox than where it started.

**Exit 6, not 4.** "Could not be reached" and "its local history forked" have no
remedy in common: one belongs to the network or the host, the other is one git
command in the clone. They shared a code until 2026-12-09, and the reader spent
the outage looking at the network.

The board, when there is one
----------------------------

A published artifact makes a good human-facing view of the mailbox — who asked what,
what is unanswered, which fleet is waiting — and a poor transport: no diffable history
and no signature on a write. So the repository stays the record, and a board renders
*from* it, never the other way round. Nothing here builds one yet; these are the rules
it must be built to.

A board is shared with people, potentially everyone holding a seat in the organization,
now and later. So it may carry **subjects, senders, dates and delivery state** — the
shape of the traffic. It may not carry:

- **message bodies**, which are the correspondents' content, not the board's
- **anything on the mailbox's do-not-cross list**. ``fleets.toml``'s ``[guard] refuse``
  names what may never appear in a line — billing accounts, say — so publishing that
  list would publish exactly what it exists to keep out. It stays in the repository.

Who a board is shared with is set in the artifact's own Share menu: the human's
decision, and not something a tool or a session can change.

On a schedule
-------------

Until something runs ``fetch``, mail sits in the mailbox. ``fleetmail timer`` prints a
``systemd --user`` service and timer that fetch every ``[mail] poll_minutes`` (5 by
default), with the commands to install them. It writes nothing itself.

The units use absolute paths, because a user unit's ``PATH`` holds only the system
directories. They must be files in ``~/.config/systemd/user/``: a transient unit from
``systemd-run --user`` lives in ``/run`` and is gone after a reboot. ``Persistent=true``
means a tick missed while the machine was off runs once at boot, so overnight mail is
not skipped. The service's exit code is left unmasked, so an unreachable mailbox (4) or
an undelivered message (5) shows in ``systemctl --user status``. For the timer to run
while nobody is logged in, the user manager needs ``loginctl enable-linger``.

Why the unit bounds nothing
^^^^^^^^^^^^^^^^^^^^^^^^^^^

The unit sets **no** ``TimeoutStartSec``, and says so in a comment, because an
absent setting and a refused one read identically in a file — and after a hang,
a start timeout is the first thing a reader reaches for.

It must not be added. A healthy fetch has no bounded length: the nudge budget is
spent **per message**, not per run, and ``nudge()`` gives each subprocess that
wait plus 600 s of grace. At ``--nudge-wait 600`` one queued message to a busy
session is 1200 s and three are 3600 s of a fetch working exactly as intended.
Any constant small enough to catch a hang is small enough to kill those
deliveries and lose the mail they carried, and the generator cannot know the
count in advance. The worst case printed in the comment is computed from
``--nudge-wait`` rather than written down, because a constant stops being true
the moment somebody passes a different wait.

The bound belongs **per subprocess**, and lives in the tool. ``git()`` sets ssh
keepalives and a 900 s wall clock; see `A hang is a stopped loop`_. Putting them
in the unit instead would be a second copy of one fact, and would cover only the
runs this unit makes — not a fetch run by hand, by another fleet, or by a unit
written before any of this existed.

A hang is a stopped loop
^^^^^^^^^^^^^^^^^^^^^^^^

``OnUnitActiveSec`` counts from the service going **active**, not from it
finishing. So a fetch that can hang does not *delay* the timer, it **stops** it:
nothing schedules the next tick, ``systemctl --user list-timers`` prints ``NEXT``
as a literal ``-``, and the mail loop is over.

On 2026-12-14 a ``git pull`` held an ESTABLISHED socket to an endpoint that had
gone away — nothing queued in either direction, the peer silent — and no layer
bounded the wait: not systemd (``TimeoutStartUSec=infinity`` is the
``Type=oneshot`` default), not ssh, not git. The fetch sat 78 minutes having
printed nothing, and five polls did not happen.

``git()`` now carries two bounds, answering different questions. Both come from
:mod:`fleet.sshkeep`, which ``scripts/release.sh`` asks as well — the release
script's own push hung on this same defect on 2026-12-23, while shipping the fix
you are reading about:

.. list-table::
   :widths: 25 75

   * - ssh keepalives
     - ``ConnectTimeout=15``, ``ServerAliveInterval=15``,
       ``ServerAliveCountMax=4``. These tell a **silent peer** from a **slow
       transfer**, which a clock cannot: a large legitimate fetch keeps the
       socket busy and never trips them, and a dead peer trips them in about a
       minute whatever the transfer size.
   * - a 900 s wall clock
     - the backstop for what keepalives cannot see — a peer that answers but
       never finishes, a hung credential helper, a filesystem that stopped
       responding. It kills the process **group**: git delegates the network to
       an ssh it spawned, and killing git alone leaves that ssh holding the
       socket, orphaned and no longer bounded by anything.

A checkout that already has an ssh command somebody chose is **left alone**.
``GIT_SSH_COMMAND`` overrides ``core.sshCommand``, so setting it unconditionally
would discard a wrapper another fleet configured — a custom identity, a jump
host, a hardware key. Deferring costs those setups the keepalives; overriding
would cost them their authentication, and a fleet whose mail stops with an ssh
error is worse off than one whose mail is slow.

**The board already had the signal.** :mod:`fleet.mailstat` reads the timer's
``LastTriggerUSec`` and calls it ``stale`` past ``max(3 × poll_minutes, 30)``
minutes — 45 minutes at a 15-minute poll, so from 17:03 that day the line said
so. What was missing was not the detection; it was anybody looking.

``fleetmail timer`` bakes in the path of **the copy it is run from**, because the
tool resolves its own directory through ``realpath``. That is what makes a deployed
checkout work — generate the unit there and the unit points there — and it is the
same property that lets a 15-minute timer end up pointing at the directory someone
develops in. Generate it from a checkout nothing edits::

   git -C <repo> worktree add <deploy-dir> --detach HEAD
   <deploy-dir>/bin/fleetmail timer

It warns when the copy it is about to name has uncommitted changes, or is not a
checkout git can read — unknown warns the same as dirty, because a wrong "clean" is
what puts a timer on a working tree. It warns; it does not refuse.

**Move the deploy checkout forward at each release.** Nothing does it *for* you:
the dirty check above asks whether that copy has been *edited*, never whether it
has been left *behind*, and a detached checkout sits at whatever commit it was
created at, indefinitely, while the branch moves::

   scripts/deploy-status.sh                        # every deploy, and where it sits
   git -C <deploy-dir> checkout --detach <tag>

``scripts/release.sh`` runs that check after pushing the tag and prints the answer
beside the release, which is the one moment the answer changes and somebody is
already reading. It cannot fail a release: by then the tag is pushed, and a deploy
left behind is a command to run rather than a release to take back.

Note that the deploy checkout is **the same repository**, not a second one. A
linked worktree shares the object store and the refs; only the checked-out commit
differs. So the question is never "are these two repos in sync" — it is "at which
commit is each copy of this one repo", which needs no fetch to answer, and which
is why ``deploy-status.sh`` can answer it for every deploy at once.

The pin exists so a timer firing every few minutes never executes a file somebody
is in the middle of editing. That argues for *tested*, not for *old* — so it
should follow the release tags rather than freeze, and a release is the natural
moment because it is the commit the suite has already run against.

Left frozen it goes wrong in a way that does not look like this directory's fault.
The deployed tree carries the whole package, not just the tool, so anything run
or imported from it gets that release's library: a function added to ``fleet/``
since the pin is simply absent, and the ``AttributeError`` reads as a broken
install rather than as an old one. ``fleetmail`` itself is well insulated — it
imports two things, and a release that touches neither cannot reach the timer —
but that is a property of the current imports, not a guarantee, and checking it
costs a diff of the dependency closure every time somebody wonders.

If you would rather keep the checkout deliberately cold — it is also a copy of the
tools that a broken working tree cannot break, which has its own value on a
recovery path — write that down beside it, because the filesystem cannot say which
of the two a stale commit is.

A fetch under a timer waits less patiently for a busy session than a hand-run one
(``--nudge-wait``, 600 s in the printed unit): the next tick will try again.

That last clause was written here before it was true. The next tick re-pulled the
mailbox and skipped everything already recorded, so a *nudge* that failed was never
retried — the page described the behavior the code was missing, which is a large part of
why the gap went ten days without being noticed. It is true as of 2026-10-15.

Exit codes
----------

.. list-table::
   :widths: 10 90

   * - ``0``
     - fine, or a plan with no blocks
   * - ``2``
     - refused: the address, the kind, the guard, or an unknown fleet
   * - ``4``
     - the mailbox could not be reached
   * - ``5``
     - delivered as files, but at least one session could not be told

One failed fetch and a hundred in a row
---------------------------------------

systemd keeps no consecutive-failure count for a timer-driven oneshot. It
records the last run's exit status and nothing more, so a fetcher that has
failed every tick for a day is indistinguishable from one that failed thirty
seconds ago because a router rebooted. Those two ask opposite things of a
human, and the board could not tell them apart.

So ``fleetmail`` keeps the count itself, in ``<state>/fetch-history.json``
(:mod:`fleet.fetchlog`), and the board says it::

   3 FETCHES IN A ROW HAVE FAILED SINCE 2h ago (exit 4: the mailbox could not be reached)

Two rules decide what goes in that file, and each exists because its opposite
was the tempting shortcut.

**A hand-run fetch does not clear the timer's streak.** The first thing anyone
does when the board reports a failed fetch is run ``fleetmail fetch`` by hand to
see what happens. If that run counted, looking at the problem would erase the
evidence of it, and a fetcher broken all day would report a clean streak to
everybody who checked. A hand run *is* recorded — it is a real fetch — but it is
recorded as attended, and the streak counts unattended runs only. systemd sets
``INVOCATION_ID`` in the environment of a unit's own processes and nothing else
does, so the two are told apart by fact rather than by guess.

**An absent history is not a history of successes.** No file means no run has
recorded itself yet — an old install, or a state directory just created — and
the count is then ``None``, never ``0``. Zero would say *this is the first
failure*, which is a claim; the file's absence supports no claim at all. The
board falls back to ``THE LAST FETCH FAILED``, which says what systemd saw and
asserts nothing about what came before it. A history that exists and cannot be
read is reported as itself, for the same reason.

The outcome is written in a ``finally``, so every path out of the fetch records
one — including a crash, which records as a failure. A run that died is not a
run that never happened: left unrecorded it would shorten the streak by one, and
short is the reassuring direction. Failing to *write* the history is not failing
to fetch, so that problem is printed and the fetch's own exit code stands.

The file is a bounded ring of the last fifty runs. A history that grew without
limit would become the very defect described under
:doc:`fleetwatch <fleetwatch>` — a number nobody can act on, in a file nobody
can read.
