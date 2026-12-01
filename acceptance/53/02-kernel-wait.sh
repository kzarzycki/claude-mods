#!/usr/bin/env bash
# Spec #53, Before merge: the real kernel's /next honours waitMs, and /sleep answers after its ms.
out=$(bun plugins/code-mode/kernel/kernel.check.ts 2>&1)
code=$?
grep -F "next waits waitMs; sleep waits ms" <<< "$out"
grep -qxF "ok   next waits waitMs; sleep waits ms" <<< "$out" && [ "$code" = 0 ]
