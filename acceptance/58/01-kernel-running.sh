#!/usr/bin/env bash
# Spec #58, Before merge: a host answer for a command moved to the background gives exitCode null and
# running.outputPath, and a command that ends in time is unchanged (the whole kernel self-check is green).
out=$(bun plugins/code-mode/kernel/kernel.check.ts 2>&1)
code=$?
failed=0
for name in "a command moved to the background resolves with running" "a command that ends in time has no running"; do
  if grep -qxF "ok   $name" <<< "$out"; then echo "ok   $name"; else echo "FAIL $name"; failed=$((failed + 1)); fi
done
if [ "$code" = 0 ] && grep -qxF "all passed" <<< "$out"; then echo "ok   every kernel.check.ts check passes"; else echo "FAIL kernel.check.ts exited $code"; grep -A1 '^FAIL' <<< "$out"; failed=$((failed + 1)); fi
exit "$failed"
