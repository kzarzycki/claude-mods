#!/usr/bin/env bash
# Spec #60, Before merge: the description holds the output-cost paragraph and the heredoc sentence.
set -u
log=$(mktemp); trap 'rm -f "$log"' EXIT
claude plugin test plugins/code-mode > "$log" 2>&1
failed=0
for name in \
  "the guide says what output costs" \
  "the guide says to pipe shell input through a heredoc"; do
  if grep -qF "(pass) $name [" "$log"; then echo "ok   $name"; else echo "FAIL $name"; failed=$((failed + 1)); fi
done
[ "$failed" = 0 ] || tail -40 "$log"
exit "$failed"
