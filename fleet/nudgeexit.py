"""What `fleetnudge` exits with, named once.

A caller is usually a detached watcher or `fleetmail`, so the exit code is the
whole interface: nothing reads the log in time to act on it, and the printed
lines are prose. Three of these used to be one number, and a caller that wanted
to tell them apart had to match a sentence -- `REFUSED: TEXT is`, which is an
f-string, not a contract. Reword that message and every guard built on it stops
guarding while continuing to report that it guards.

The split is by WHO must act, the same question the fleet's warnings are painted
by:

- `REFUSED` (2) is the caller's. The arguments or the roster say this nudge must
  not happen, and re-running it unchanged will refuse again -- a line over the
  limit, a job id that is not one, a session that is parked, a job with no
  watcher registration. An arm-time check wants exactly this code and no other:
  it is asking whether the line it intends to send later is one this tool would
  ever accept.
- `NO_PANE` (5) is nobody's yet. The request is fine; the session is not one this
  tool will type into as things stand -- two sessions answer to the name, it is a
  background `claude attach` session, its transcript cannot be verified. The
  caller has nothing to fix in what it sent.
- `INFORMED` (6) is nobody's at all, and it is not a failure. `fleetnudge` was
  running inside the session it would have typed into, so the in-session task
  doing the running already notifies it. The content arrived; the nudge was
  redundant. Sharing 2 with the first class cost `fleetmail` a false alarm on
  every relayed message delivered that way, because `nudged: false` was all the
  record could say.

`TIMEOUT`, `READBACK` and `UNREADABLE` are unchanged and are here so that one
file answers "what does this code mean".
"""

OK         = 0  # delivered, or a plan with nothing blocking it
UNREADABLE = 1  # --pending only: some of what is pending could not be read
REFUSED    = 2  # the request will not work as written; the caller must change it
READBACK   = 3  # the line was typed and did not read back (it was cleared)
TIMEOUT    = 4  # still not typeable when --wait ran out, or never seen in the transcript
NO_PANE    = 5  # the request is fine; this session is not typeable as things stand
INFORMED   = 6  # not typed, and nothing is missing: an in-session task tells it

# For a caller that only wants "did the content reach its reader" -- the question
# `fleetmail` asks before recording a delivery, and the one a watcher asks before
# raising an alarm. OK and INFORMED are the two ways the answer is yes.
def reached(code):
    return code in (OK, INFORMED)
