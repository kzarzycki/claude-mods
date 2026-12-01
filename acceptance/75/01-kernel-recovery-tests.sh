#!/usr/bin/env bash
# Spec #75, Before merge: a lost kernel says why, the supervisor outlives quick exits, and a call or a reset starts a kernel again.
set -u
log=$(mktemp); trap 'rm -f "$log"' EXIT
claude plugin test plugins/code-mode > "$log" 2>&1
failed=$?
for name in \
  "a kernel that exits at once fails the call with why" \
  "a kernel's output over several chunks is kept in order" \
  "a kernel killed by a signal fails the call naming the signal" \
  "a kernel that can't be spawned fails the call saying so" \
  "a kernel that runs but doesn't answer yet fails the call saying it may still be starting" \
  "/repl with a kernel that exits at once says why and which bun" \
  "/repl reset resets a kernel that doesn't answer, without waiting for it" \
  "/repl reset with no kernel socket starts the one kernel" \
  "a kernel stopped on purpose is not waited on before the supervisor ends" \
  "a kernel that starts after many quick exits answers" \
  "a kernel that keeps exiting at start waits twice as long before each start, up to 5 s, and one that ran 5 s starts again at once" \
  "a call with no kernel socket starts one" \
  "a subagent's kernel whose supervisor gave up starts again at its next call" \
  "reset restarts a supervisor that gave up"; do
  if grep -qF "(pass) $name [" "$log"; then echo "ok   $name"; else echo "FAIL $name"; failed=$((failed + 1)); fi
done
[ "$failed" = 0 ] || tail -40 "$log"
exit "$failed"
