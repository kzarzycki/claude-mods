#!/usr/bin/env bash
# Fast checks, no model calls: validate, unit-test and type-check every mod, then the code-mode kernel's
# self-check. The e2e checks (real sessions, real model calls) are e2e/run.sh.
cd "$(dirname "$0")/.."
# A file per run, so checks in two worktrees at once don't read each other's output.
out=$(mktemp); trap 'rm -f "$out"' EXIT
failed=0
step() { local name=$1; shift; if "$@" > "$out" 2>&1; then echo "ok   $name"; else echo "FAIL $name"; sed 's/^/     /' "$out" | tail -30; failed=$((failed + 1)); fi; }
for p in plugins/*/; do
  p=${p%/}
  step "$p validate" claude plugin validate "$p"
  step "$p test" claude plugin test "$p"
  # The engine lays the types into .claude-plugin/types the first time it loads the mod.
  if [ -d "$p/.claude-plugin/types" ]; then step "$p tsc" bunx -p typescript tsc -p "$p"; else echo "skip $p tsc (load it once with claude --plugin-dir $p to lay its types)"; fi
done
step "code-mode kernel self-check" bun plugins/code-mode/kernel/kernel.check.ts
step "ttsr-rules manifest check" bun plugins/ttsr-rules/tests/manifest.check.ts
step "code-mode interrupt check" bun plugins/code-mode/tests/interrupt.check.ts
step "code-mode timeout check" bun plugins/code-mode/tests/timeout.check.ts
step "code-mode bun lookup check" bun plugins/code-mode/tests/find-bun.check.ts
step "code-mode session-start check" bun plugins/code-mode/tests/session-start.check.ts
step "e2e lib self-check" bash e2e/lib.check.sh
echo "$failed failed"
exit $failed
