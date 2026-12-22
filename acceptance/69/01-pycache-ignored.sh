#!/usr/bin/env bash
# Spec #69: bytecode the pack's scripts leave is ignored, so check:agents stays clean after a loop run.
set -u
fail=0
for path in .claude/skills/engineering-loop/scripts/__pycache__/x.pyc .agents/skills/gatekeeper/scripts/__pycache__/x.pyc; do
  if git check-ignore -q "$path"; then echo "ok   $path is ignored"; else echo "FAIL $path is not ignored"; fail=1; fi
done
exit "$fail"
