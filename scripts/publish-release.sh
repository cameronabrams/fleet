#!/usr/bin/env bash
# Create the GitHub Release for a tag, idempotently.
#
# Usage: scripts/publish-release.sh <tag> <notes-file>
#
# This was four lines of yaml calling `gh release create` once. On 2026-12-10 it
# exited 1 on `HTTP 500 (https://api.github.com/repos/.../releases)` -- one
# second AFTER GitHub had created the release. v0.18.1's release is complete,
# authored by github-actions[bot], with its notes; its workflow run is red
# forever. The color and the fact disagree, and nothing reconciled them, so the
# repository carried "two tags with no Release object" as an open question for
# six weeks when one of the three was not that at all.
#
# Two rules follow from that, and they are the whole script.
#
# ASK, DO NOT PARSE. A failed `create` is not the same as a release that does not
# exist. Whether the release is there is a question with an authoritative answer,
# so this asks it rather than reading HTTP codes out of stderr -- which would
# have to be kept in step with whatever gh prints.
#
# IDEMPOTENT. A re-run after the 500 above would have failed with "release
# already exists", so the one remedy available to a human did not work either.
# A release that is already there is success, not a conflict.
#
# Retried because a 5xx is transient by definition. A permanent failure -- a tag
# that does not exist, notes that cannot be read -- is retried too, and costs
# 35 seconds before the same error arrives; that is cheaper than deciding which
# failures deserve a retry by pattern-matching a message.
set -euo pipefail

TAG="${1:?usage: scripts/publish-release.sh <tag> <notes-file>}"
NOTES="${2:?usage: scripts/publish-release.sh <tag> <notes-file>}"

TRIES="${PUBLISH_TRIES:-4}"
WAIT="${PUBLISH_WAIT:-5}"

exists() {
    gh release view "$TAG" --json tagName >/dev/null 2>&1
}

if exists; then
    echo "a release for $TAG is already there; nothing to do"
    exit 0
fi

for try in $(seq 1 "$TRIES"); do
    if gh release create "$TAG" \
         --title "fleet $TAG" \
         --notes-file "$NOTES" \
         --verify-tag; then
        echo "created the release for $TAG"
        exit 0
    fi

    # The create said no. Ask anyway: this is the v0.18.1 case.
    if exists; then
        echo "the create reported failure, but the release for $TAG is there."
        echo "GitHub answered after writing. Treating it as published."
        exit 0
    fi

    if [ "$try" -lt "$TRIES" ]; then
        echo "attempt $try of $TRIES failed and no release exists; waiting ${WAIT}s" >&2
        sleep "$WAIT"
        WAIT=$((WAIT * 2))
    fi
done

echo "ERROR: could not create the release for $TAG in $TRIES attempts," >&2
echo "       and no release exists. The tag is pushed; nothing has published." >&2
echo "       finish by hand:  gh release create $TAG --title \"fleet $TAG\" \\" >&2
echo "                          --notes-file $NOTES --verify-tag" >&2
exit 1
