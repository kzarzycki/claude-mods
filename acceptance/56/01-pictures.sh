#!/usr/bin/env bash
# Spec #56, Before merge: a picture read in a script is part of the result (a ninth dropped with a note, none
# when the script throws), and the guide says how and gives the caps. The real session is e2e/repl.sh picture.
set -u
log=$(mktemp); trap 'rm -f "$log"' EXIT
claude plugin test plugins/code-mode > "$log" 2>&1
failed=$?
for name in \
  "a picture read in a script is part of the result" \
  "a result with no picture carries no content blocks" \
  "/repl, typed by the person, says a picture its script read is not shown there" \
  "a background script's pictures come with wait, and its message says they can't be shown there" \
  "repl runs without a permission prompt, as when it answered ahead of the check, and a deny still stands" \
  "repl runs once the call is allowed: a call the permission check denies runs no script" \
  "the guide says how to look at a picture from a script, and the caps"; do
  if grep -qF "(pass) $name [" "$log"; then echo "ok   $name"; else echo "FAIL $name"; failed=$((failed + 1)); fi
done
[ "$failed" = 0 ] || tail -40 "$log"
exit "$failed"
