#!/bin/sh
# gate-judge.sh <pr> [--json]: judge the PR with the committed skills, as the Approvals path does (loop:approvals merge).
# The one place that judges: ci:approvals (approvals.yml) and gate-check.sh (the rehearsal and the canary) both call it,
# so a rehearsal tries the same command the merged workflow will run.
# Exits loop:approvals' code.
set -eu
cd "$(dirname "$0")/../.."
pr="$1"
shift
exec mise run --quiet --skip-tools loop:approvals merge "$pr" "$@"
