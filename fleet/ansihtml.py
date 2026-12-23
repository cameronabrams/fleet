"""`fleetboard`'s own output, as HTML, with nothing re-decided.

`fleetserve` shows the board in a browser. It would have been easy to build a
second renderer from `fleetboard --json` -- real tables, reflowing columns --
and that is the thing this module exists instead of. The board's layout is not
decoration: which view is drawn, what is elided, what sits next to what, and
above all **a warning is painted by WHO must act** -- red `!` for the reader, a
named session for a line addressed to that session, dim `?` for a source that
could not answer. A second renderer re-decides every one of those, silently,
whenever the first one changes.

So the browser is shown the SAME CHARACTERS the pane is shown, and this module
does one narrow job: turn the ANSI escapes into markup.

**Colors become classes, not inline styles.** The page owns what `red` looks
like against its background; this module owns only which runs of text are red.

**Anything that is not an SGR escape is dropped rather than printed.** A board
frame opens with `\\033[2J\\033[H` and a stray cursor move would otherwise land
on the page as literal `[2J` -- the shape of failure where the renderer appears
to work and the screen is quietly wrong.
"""
import html
import re

# CSI ... final-byte. SGR is the `m` ones; everything else is a cursor or screen
# operation with no meaning on a page.
_CSI = re.compile(r"\033\[([0-9;]*)([A-Za-z])")
# Anything else beginning with ESC: two-character sequences, OSC strings. Also
# dropped, for the same reason, and matched after `_CSI` so it cannot eat one.
_OTHER_ESC = re.compile(r"\033[\]P][^\033\007]*(?:\007|\033\\)?|\033.")

# Exactly the codes `fleetboard` emits -- see its `C` table. An unknown code is
# ignored rather than guessed at: a wrong color is a wrong claim about who must
# act, and no color at all is visibly plain.
SGR = {1: "b", 2: "dim", 31: "red", 32: "grn", 33: "yel", 34: "blu", 36: "cyn"}
# The classes any page serving this must define.
CLASSES = tuple(sorted(set(SGR.values())))


def _classes(state):
    return " ".join(c for c in (state.get("weight"), state.get("color")) if c)


def to_html(text):
    """One frame of board output as an HTML fragment, escaped and spanned.

    The result goes inside a `<pre>`: newlines and runs of spaces are the
    board's layout and are left exactly as they are.
    """
    out, state, open_span = [], {}, False

    def close():
        nonlocal open_span
        if open_span:
            out.append("</span>")
            open_span = False

    def emit(chunk):
        nonlocal open_span
        if not chunk:
            return
        want = _classes(state)
        if want and not open_span:
            out.append(f'<span class="{want}">')
            open_span = True
        out.append(html.escape(chunk))

    i = 0
    while i < len(text):
        nxt = text.find("\033", i)
        if nxt < 0:
            emit(text[i:])
            break
        emit(text[i:nxt])
        m = _CSI.match(text, nxt)
        if m:
            if m.group(2) == "m":
                close()
                codes = [int(c) for c in m.group(1).split(";") if c] or [0]
                for code in codes:
                    if code == 0:
                        state.clear()
                    elif code in (1, 2):
                        state["weight"] = SGR[code]
                    elif code in SGR:
                        state["color"] = SGR[code]
                    elif code == 39:
                        state.pop("color", None)
                    elif code in (22, 23):
                        state.pop("weight", None)
            i = m.end()
            continue
        m = _OTHER_ESC.match(text, nxt)
        # A lone ESC at the very end of a chunk matches `\033.` only if a
        # character follows it; if nothing does, skip the ESC itself so the loop
        # cannot stall on it.
        i = m.end() if m else nxt + 1
    close()
    return "".join(out)
