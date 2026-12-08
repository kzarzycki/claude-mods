#!/usr/bin/env bash
# Spec #82, Before merge: the repo is on project-templates v0.19.0 with the pack it needs, and the loop's CI can run on it.
set -u
# Only this checkout's mise config: a worktree nested in another checkout would also see that one's tasks.
export MISE_CEILING_PATHS="$(dirname "$(git rev-parse --show-toplevel)")"
fail=0
check() { if "$@"; then echo "ok   $desc"; else echo "FAIL $desc"; fail=1; fi; }

desc="the template is v0.19.0"
check grep -qx '_commit: v0.19.0' .copier-answers.yml

desc="apm.yml pins engineering-v0.35.10 and the lock resolved it"
check sh -c 'grep -q "ref: engineering-v0.35.10" apm.yml && grep -q "resolved_ref: engineering-v0.35.10" apm.lock.yaml'

desc="every pack script the loop files call is installed"
missing=$(grep -ohE '\.agents/skills/[a-z-]+/scripts/[A-Za-z0-9_.-]+\.py' .mise/conf.d/loop.toml mise.toml .github/workflows/*.yml \
  | sort -u | while read -r f; do [ -f "$f" ] || echo "$f"; done)
check test -z "$missing"
[ -z "$missing" ] || echo "  missing: $missing"

desc="no Python bytecode is tracked"
check test -z "$(git ls-files '*__pycache__*' '*.pyc')"

desc="the committed agent config is what agent:sync deploys"
check sh -c 'mise run -q check:agents >/dev/null 2>&1'

desc="ci:narrowed reads loop.md with the pack's reader, with no fallback warning"
out=$(GITHUB_EVENT_NAME=push mise run -q ci:narrowed 2>&1); code=$?
check sh -c '[ "$1" = 0 ] && printf "%s\n" "$2" | grep -qE "^narrowed=(true|false)$" && ! printf "%s\n" "$2" | grep -q "::warning::"' _ "$code" "$out"

desc="every workflow passes ghalint"
check sh -c 'mise exec -- ghalint run >/dev/null 2>&1'

exit "$fail"
