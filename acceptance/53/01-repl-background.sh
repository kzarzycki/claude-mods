#!/usr/bin/env bash
# Spec #53, Before merge: each named repl.test.ts check passes (fake kernel and $, a clock the test advances).
set -u
log=$(mktemp); trap 'rm -f "$log"' EXIT
claude plugin test plugins/code-mode > "$log" 2>&1
failed=0
for name in \
  "a script that ends before the threshold returns its output" \
  "a script past the threshold returns a receipt and keeps running" \
  "a finished background script's result is submitted once, in the foreground shape" \
  "wait returns the result and the message is not sent twice" \
  "cancel stops a background script" \
  "at most 8 background scripts at once" \
  "nine parallel calls: eight run and move to the background, the ninth is refused" \
  "no detach with the option off or in a subagent: the option off" \
  "no detach with the option off or in a subagent: a subagent" \
  "session end and reset cancel background scripts"; do
  if grep -qF "(pass) $name [" "$log"; then echo "ok   $name"; else echo "FAIL $name"; failed=$((failed + 1)); fi
done
[ "$failed" = 0 ] || tail -40 "$log"
exit "$failed"
