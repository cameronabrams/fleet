fleetserve
==========

.. tooldoc:: fleetserve

Reading it from somewhere else
------------------------------

.. code-block:: bash

   ssh -L 8787:localhost:8787 <host>      # then open http://localhost:8787

It binds ``127.0.0.1`` and there is no flag to change that. The board carries
session names, working directories, job ids and cluster state — it is a window
into one person's fleet, not a service. A tunnel is one flag on an ssh command
that is already being typed, and the alternative is an option that is correct
until the day somebody is in a hurry.

Why it is not a second renderer
-------------------------------

:doc:`fleetboard` already answers ``--json``, so a browser-native board — real
tables, reflowing columns, hover detail — was the obvious thing to build, and it
is the thing this tool exists instead of.

**The board's layout is an argument about who must act.** Which view is drawn,
what is elided, what sits beside what, and above all the colors: red ``!`` for
the reader, a named session for a line addressed to that session, dim ``?`` for a
source that could not answer. A second renderer re-decides every one of those,
silently, each time the first one changes — and the two would agree for exactly
as long as nobody touched either.

So the page shows the characters the pane shows. :mod:`fleet.ansihtml` turns the
ANSI escapes into markup and does nothing else; the stylesheet decides what
``red`` looks like against a dark background, and that is the whole of the
browser's contribution.

Two things the board cannot see through a pipe, this tool tells it:

.. list-table::
   :widths: 26 74

   * - ``COLUMNS``, ``LINES``
     - ``shutil.get_terminal_size`` reads these before asking the device, so the
       board gets the shape ``--columns`` chose rather than the 80×24 fallback.
   * - ``FORCE_COLOR``
     - the board drops color when stdout is not a terminal, and a pipe is not
       one. A plain page would be a different board, not the same one without
       decoration.

Which view, and why not ``auto``
--------------------------------

The page shows the **compact** roster by default; ``--view full`` draws the wide
table instead. The view is named on the command line rather than inferred,
because the third thing the board cannot see through a pipe is how tall its
reader's window is — and this tool answers ``LINES=200`` precisely so that
nothing is cut off. :doc:`fleetboard`'s ``auto`` chooses by pane height, so an
``auto`` offered here would resolve to ``full`` every time, under another name.
It is not among the choices.

Compact is the default because what that view drops is what a browser window has
least use for — the ``ver`` column, which becomes one line of version drift, and
``cwd``, which the session name implies — and what it adds is an order: most
recently active first, with anything waiting, anything supervising live work, and
anything whose activity cannot be read pinned above that. The full view is a
table sorted by name, which is the right thing in a pane you are returning to and
the wrong thing on a page you glance at.

A frame is a whole process
--------------------------

Each draw is one ``fleetboard --auto --view <view>`` run, to completion, one at
a time. **A
frame can be stale; it can never be partial.**

The first version of this tool read ``fleetboard --watch`` through a pipe and
called a frame finished once its output had been quiet for 0.4 s. Measured on
2026-12-23, before any of it shipped: the pauses *inside* a single draw reach
0.33 s, so every settle window short enough to make the page appear promptly sits
inside the pause that makes it wrong — and wrong exactly when the machine is
busy, which is when somebody is looking. An exited process needs no such guess.

The same measurement turned up the other half: through a pipe the board's output
is block-buffered, so frames arrived in 8 KB lumps rather than as they were
drawn. Running whole draws removes that question too.

The refresh rule stays in the board
-----------------------------------

``--auto`` is the flag ``--watch`` has always applied on every redraw: re-run the
slow cluster sources only if the cache is over ten minutes old. It was split out
of ``--watch`` for this tool rather than reimplemented here, because a browser
tab left open all day must not mean an ssh to the cluster every few seconds — and
a copy of that rule in a tool with no other opinion about the cluster is a second
derivation of one fact, waiting to disagree.

What the page says when something is wrong
------------------------------------------

The board's own rule, one layer further out: **absence is rendered, and never
passes for a pass.**

.. list-table::
   :header-rows: 1
   :widths: 30 70

   * - state
     - what you see
   * - a draw is current
     - the frame, with ``drawn HH:MM:SS, Ns ago`` above it
   * - a draw failed
     - the last whole frame — still the best picture anyone has — and a line
       naming the failure, the time of it, and that this is older than it looks
   * - nothing has drawn yet
     - ``waiting for the first draw``, or the reason the first one failed
   * - the server is unreachable
     - the board greyed out and ``NOT REACHABLE since HH:MM:SS — what you see is
       from before that``

A failed draw does not stop the loop and does not restart the service: the page
says so and the next draw tries again.

As a user unit
--------------

``fleetserve --unit`` prints the service file and how to install it. It names the
copy it was generated *from*, so generate it from a deployed checkout — the same
trap :doc:`fleetmail`'s ``timer`` subcommand warns about, and the warning is the
same code (:mod:`fleet.checkout`).

``loginctl enable-linger $USER`` is what makes a user unit survive a logout and
come back after a reboot.
