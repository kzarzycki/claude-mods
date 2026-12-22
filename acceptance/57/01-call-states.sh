#!/usr/bin/env bash
# Spec #57, Before merge: a refusal the script caught shows in the result, an interrupted script lists
# what its calls did, and every existing repl.test.ts check stays green (a normal result is unchanged).
set -u
log=$(mktemp); trap 'rm -f "$log"' EXIT
failed=0
claude plugin test plugins/code-mode > "$log" 2>&1 || { echo "FAIL claude plugin test plugins/code-mode"; failed=$((failed + 1)); }
name="a refusal the script caught still shows in the result"
if grep -qF "(pass) $name [" "$log"; then echo "ok   $name"; else echo "FAIL $name"; failed=$((failed + 1)); fi
if grep -q "^(fail)" "$log"; then echo "FAIL repl.test.ts has a failing check"; failed=$((failed + 1)); else echo "ok   every repl.test.ts check passes"; fi
# The kit gives a tool call no abort signal, so the interrupt case drives register() directly.
name="an interrupted script lists what its calls did"
if bun plugins/code-mode/tests/interrupt.check.ts 2>&1 | grep -qxF "ok   $name"; then echo "ok   $name"; else echo "FAIL $name"; failed=$((failed + 1)); fi
[ "$failed" = 0 ] || tail -40 "$log"
exit "$failed"
