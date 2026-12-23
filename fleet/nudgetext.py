"""What `fleetnudge` will accept as TEXT, named once.

A sibling of `fleet/nudgeexit.py`, and here for the same reason. `fleetnudge`
refuses a line over `MAX_TEXT` outright: nothing is typed, the caller gets
REFUSED, and the news waits for whatever slower channel the session has. So
every composer has to know the ceiling, and `fleetmail` knew it by holding its
own copy -- `NUDGE_MAX = 190  # fleetnudge's own limit is 200`, a comment where
an import belonged. Two derivations of one fact is the family this repository
keeps finding, and this one had the extra property that moving the ceiling would
not move the copy: `fleetmail` would have gone on cutting to the old number
while reporting, in a comment, a limit that was no longer true.

**The tail is what makes a line recoverable, so the tail is what survives.**
A nudge is one line typed into a pane; it carries the headline and a pointer to
where the whole result is -- a drop name, a ledger path. Shortening from the end
cuts the pointer and leaves a line that reads complete and leads nowhere, which
is worse than a line that is visibly short. `fit` shortens the NEWS and keeps
the pointer whole.

**The ceiling moved from 200 to 240 on 2026-12-23, from the log rather than
from taste.** Across 305 distinct nudges ever sent on this fleet: 243 (80%) were
under 160 characters and never came near it; 29 landed on exactly `SAFE`, which
is `fit` cutting them; and 6 were refused outright, at 202, 202, 206, 229, 937
and 1327 characters. Four of those six were real results lost by between two and
twenty-nine characters -- and the remaining two are composition failures that no
ceiling should accommodate, which is the argument for moving it a little rather
than a lot. 240 admits all four and still refuses both.

Raising it is not the whole answer and was not meant to be: a refusal now also
tells the session it was addressed to (`fleetnudge`'s `tell`), because the four
near misses were only the refusals anybody noticed.

`MARGIN` is the room a composer leaves itself under the ceiling. It is small and
it is not a second limit: it exists so that a line assembled from parts whose
lengths are only approximately known does not land on 201 and get refused for
one character. It lives here rather than in the composer so that it cannot drift
from the number it is measured against.
"""

MAX_TEXT = 240
MARGIN = 10
SAFE = MAX_TEXT - MARGIN


def fit(news, tail=""):
    """One line that `fleetnudge` will accept, with `tail` kept whole.

    A `tail` that is itself over the limit is returned over the limit rather
    than cut: a pointer with characters missing is not a shorter pointer, it is
    a wrong one, and a refusal the caller can see beats a line that silently
    leads nowhere.
    """
    return news[:max(0, SAFE - len(tail))] + tail
