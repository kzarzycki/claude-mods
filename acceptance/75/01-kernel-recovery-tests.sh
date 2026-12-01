#!/usr/bin/env bash
# Spec #75, Before merge: a lost kernel says why, the supervisor outlives quick exits, and a call or a reset starts a kernel again.
set -u
log=$(mktemp); trap 'rm -f "$log"' EXIT
claude plugin test plugins/code-mode > "$log" 2>&1
failed=0
for name in \
  "a kernel that exits at once fails the call with why" \
  "a kernel that starts after many quick exits answers" \
  "a call with no kernel socket starts one" \
  "reset restarts a supervisor that gave up"; do
  if grep -qF "(pass) $name [" "$log"; then echo "ok   $name"; else echo "FAIL $name"; failed=$((failed + 1)); fi
done
[ "$failed" = 0 ] || tail -40 "$log"
exit "$failed"
