#!/bin/bash
# deploy-status.sh -- where every deployed checkout of this repository sits.
#
#   scripts/deploy-status.sh [TAG]     TAG defaults to the newest v* tag
#
# Exit 0 when every deploy checkout is at TAG, 1 when any is behind, on a branch,
# or unreadable, 2 when this is not a git repository.
#
# A DEPLOY CHECKOUT is a linked worktree of this repo (`git worktree add <dir>
# --detach <tag>`), which is how a timer or any other unattended caller is given
# a copy of the tools that nobody is editing. `fleetmail timer` tells you to make
# one, and warns when the unit it prints would name a dirty or unreadable tree.
#
# **This is one repository, not two.** A linked worktree shares the object store
# and the refs; only the checked-out commit differs. So the question this answers
# is not "are two repos in sync" but "at which commit is each copy of this one
# repo", and it needs no fetch to answer.
#
# Nothing moves a detached worktree forward. It sits at whatever commit it was
# created at while the branch moves, and the dirty check in `fleetmail timer`
# cannot see it: that asks whether a copy has been EDITED, never whether it has
# been left BEHIND. Left behind, it fails in a way that does not look like its
# own fault -- the deployed tree carries the whole package, so a function added
# to `fleet/` since the pin is simply absent and the AttributeError reads as a
# broken install rather than an old one.
#
# The sharper cost is quieter than that, and it is not about code at all. Both
# copies read and write ONE state directory. An old deploy writes records in an
# old shape into the same files the new tools read, and neither side can tell a
# field that was never written from one that was written false. A deploy eight
# releases behind left two thirds of a delivery index without the fields the
# board reads (2026-12-01).
set -u

usage() { sed -n '2,8p' "$0" | sed 's/^# \{0,1\}//'; }
case "${1:-}" in -h|--help) usage; exit 0 ;; esac

git rev-parse --git-dir >/dev/null 2>&1 || { echo "not a git repository" >&2; exit 2; }
MAIN=$(git rev-parse --show-toplevel)

WANT=${1:-$(git tag --sort=-v:refname | head -1)}
if [ -z "$WANT" ]; then
    echo "no tags in this repository, so there is nothing to be at" >&2
    exit 2
fi
WANT_SHA=$(git rev-parse --verify --quiet "$WANT^{commit}") || {
    echo "no such tag or commit: $WANT" >&2; exit 2; }

# `git worktree list --porcelain` emits a blank-line-separated record per
# worktree: `worktree <path>`, `HEAD <sha>`, then `branch <ref>` or `detached`,
# and `prunable <reason>` when the directory is gone. Parsed rather than matched
# on the human format, which pads columns and elides long paths.
RC=0
FOUND=0
path= head= branch= prunable=

report() {
    [ -n "$path" ] || return 0
    [ "$path" != "$MAIN" ] || return 0            # the tree being released from
    FOUND=1
    if [ -n "$prunable" ]; then
        printf '  !!  %s\n      its directory is gone (%s); `git worktree prune` to forget it\n' \
               "$path" "$prunable"
        RC=1
    elif [ -n "$branch" ]; then
        printf '  !!  %s\n      on %s, not detached at a tag -- a branch moves under a deploy\n      and nothing says when it did:  git -C %s checkout --detach %s\n' \
               "$path" "${branch#refs/heads/}" "$path" "$WANT"
        RC=1
    elif [ "$head" = "$WANT_SHA" ]; then
        printf '  ok  %s  at %s\n' "$path" "$WANT"
    else
        at=$(git describe --tags "$head" 2>/dev/null || echo "${head:0:7}")
        behind=$(git rev-list --count "$head..$WANT_SHA" 2>/dev/null || echo 0)
        ahead=$(git rev-list --count "$WANT_SHA..$head" 2>/dev/null || echo 0)
        # Ahead is not a fault and must not be reported as one. Printing a
        # `checkout` that moves a deploy BACKWARDS, under a heading that says it
        # is behind, is how a warning teaches people to ignore warnings.
        if [ "$behind" = "0" ] && [ "$ahead" != "0" ]; then
            printf '  ..  %s\n      at %s -- %s commit(s) AHEAD of %s. Newer than what you asked\n      about; nothing to do.\n' \
                   "$path" "$at" "$ahead" "$WANT"
        else
            [ "$ahead" = "0" ] && why="$behind commit(s) behind $WANT" \
                               || why="diverged from $WANT ($behind behind, $ahead ahead)"
            printf '  !!  %s\n      at %s -- %s. Nothing moves it for you,\n      and an unattended caller pointed there runs THAT version:\n          git -C %s checkout --detach %s\n' \
                   "$path" "$at" "$why" "$path" "$WANT"
            RC=1
        fi
    fi
}

while IFS= read -r line; do
    case "$line" in
        "worktree "*) report; path=${line#worktree }; head=; branch=; prunable= ;;
        "HEAD "*)     head=${line#HEAD } ;;
        "branch "*)   branch=${line#branch } ;;
        "detached")   branch= ;;
        "prunable"*)  prunable=${line#prunable }; [ -n "$prunable" ] || prunable="reason not given" ;;
    esac
done < <(git worktree list --porcelain)
report

if [ "$FOUND" = "0" ]; then
    echo "  no deploy checkouts (no linked worktrees of this repository)"
fi
exit $RC
