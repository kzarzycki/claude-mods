#!/usr/bin/env bash
# Spec #58, Before merge: the guide names the pattern for keeping a server running and the nohup/setsid/& ban.
set -u
log=$(mktemp); trap 'rm -f "$log"' EXIT
claude plugin test plugins/code-mode > "$log" 2>&1
name="the guide says how to keep a server running"
if grep -qF "(pass) $name [" "$log"; then echo "ok   $name"; else echo "FAIL $name"; tail -40 "$log"; exit 1; fi
