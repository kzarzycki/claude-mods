#!/usr/bin/env bash
# Spec #54, Before merge: a script past its timeout is cancelled, time in host calls doesn't count towards it,
# and every existing repl.test.ts check stays green (no timeout and the setting at 0 change nothing).
set -u
log=$(mktemp); trap 'rm -f "$log"' EXIT
failed=0
claude plugin test plugins/code-mode > "$log" 2>&1 || { echo "FAIL claude plugin test plugins/code-mode"; failed=$((failed + 1)); }
for name in "a script past its timeout is cancelled" "time in host calls doesn't count towards the timeout"; do
  if grep -qF "(pass) $name [" "$log"; then echo "ok   $name"; else echo "FAIL $name"; failed=$((failed + 1)); fi
done
if grep -q "^(fail)" "$log"; then echo "FAIL repl.test.ts has a failing check"; failed=$((failed + 1)); else echo "ok   every repl.test.ts check passes"; fi
jq -e '(.version | split(".") | map(tonumber)) >= [0,4,5] and .userConfig.scriptTimeoutSeconds == {type: "number", title: "Script timeout (seconds)", description: .userConfig.scriptTimeoutSeconds.description, default: 0, min: 0}' plugins/code-mode/.claude-plugin/plugin.json > /dev/null \
  && echo "ok   plugin.json has scriptTimeoutSeconds (number, default 0, min 0)" || { echo "FAIL plugin.json scriptTimeoutSeconds"; failed=$((failed + 1)); }
# A subagent's time doesn't count either, and the script stops on time once it hands back (against the real kernel).
bun plugins/code-mode/tests/timeout.check.ts > "$log" 2>&1 && echo "ok   timeout.check.ts (real kernel)" || { echo "FAIL timeout.check.ts"; tail -20 "$log"; failed=$((failed + 1)); }
[ "$failed" = 0 ] || tail -40 "$log"
exit "$failed"
