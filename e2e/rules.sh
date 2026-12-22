#!/usr/bin/env bash
# The person's deny and ask rules on the calls a repl script makes (spec #97). E2E_CASES="deny exclusive" runs
# only those cases; every case but `asked` and `long` runs through /repl and makes no model call.
source "$(dirname "$0")/lib.sh"
T=$(cd "$(mktemp -d)" && pwd -P)
mkdir "$T/closed"; echo hidden-text > "$T/closed/a.txt"; echo open-text > "$T/open.txt"
RULES='{"enabledPlugins":{"eval-kernel@claude-mods":false},"permissions":{"deny":["Bash(whoami:*)","Read(/'"$T"'/closed/**)"],"ask":["Bash(touch:*)"]}}'
R=(--plugin-dir "$PLUGINS/code-mode" --settings "$RULES" --permission-mode bypassPermissions)
HIDDEN=(Bash Read Edit Write Glob Grep NotebookEdit WebFetch WebSearch)
# What a script's call came to: its output, or the refusal it caught.
TRY='const tried = async f => { try { return "ran " + String(await f()).trim() } catch (e) { return "refused " + e.message.replaceAll("\n", " ") } }
const lines = []; const say = (name, text) => lines.push(name + " " + text)'

if want deny; then
  claude_run "$T/deny.jsonl" "/repl $TRY
say('WHO', await tried(() => \$\`whoami\`.text()))
say('READ', await tried(() => file('$T/closed/a.txt').text()))
say('CAT', await tried(() => \$\`cat $T/closed/a.txt\`.text()))
say('ECHO', await tried(() => \$\`echo free\`.text()))
say('OPEN', await tried(() => file('$T/open.txt').text()))
lines.join('\n')" "${R[@]}"
  jq -r 'select(.type == "result") | .result' "$T/deny.jsonl" > "$T/deny"
  expect "a denied command is refused, naming its rule" "$T/deny" 'WHO refused .*Bash\(whoami:\*\)'
  expect "a file under a denied path isn't read" "$T/deny" 'READ refused .*Read\('
  expect "nor through a command" "$T/deny" 'CAT refused .*Read\('
  expect_not "nothing of the denied file reaches the script" "$T/deny" 'hidden-text'
  expect "a command no rule names runs" "$T/deny" 'ECHO ran free'
  expect "a file no rule names is read" "$T/deny" 'OPEN ran open-text'
fi

if want ask; then
  claude_run "$T/ask.jsonl" "/repl $TRY
say('TOUCH', await tried(() => \$\`touch $T/headless\`.text()))
lines.join('\n')" "${R[@]}"
  jq -r 'select(.type == "result") | .result' "$T/ask.jsonl" > "$T/ask"
  expect "with nobody to ask, an ask rule refuses the call" "$T/ask" 'TOUCH refused .*nobody answered'
  if [ -e "$T/headless" ]; then fail "the refused command ran"; else pass "the refused command didn't run"; fi
fi

# The first Enter answers a new checkout's import question. The person answers Allow only after 40 s: past
# the ~10 s a tool.call hook may wait on an ordinary promise, and past the 30 s after which the script moves to the background.
if want asked && model "the ask dialog"; then
  claude_tty "$T/asked.log" 40 "" "Make exactly one repl call with this code, then stop: await \$\`touch $T/allowed\`; 'touched'" "" -- "${R[@]}" --allowedTools "mcp__code-mode__repl"
  expect "an ask rule opens the question, naming the rule" "$T/asked.log" 'your rule Bash\(touch:\*\) asks first'
  if [ -e "$T/allowed" ]; then pass "Allow runs the command"; else fail "Allow didn't run the command (see $T/asked.log)"; fi
fi

# A command too long for one question (2,000 characters) is shown in parts: the first Enter after the prompt asks
# for the next part, the second one allows the call.
if want long && model "the ask dialog in parts"; then
  claude_tty "$T/long.log" 20 "" "Make exactly one repl call with this code, then stop: await \$\`touch $T/long && : \${'x'.repeat(2500)} the-end\`; 'touched'" "" "" -- "${R[@]}" --allowedTools "mcp__code-mode__repl"
  expect "a long command is shown in parts" "$T/long.log" 'part 1 of 2'
  expect "the last part shows the command's end" "$T/long.log" '^ *│ .*the-end *$'
  if [ -e "$T/long" ]; then pass "Allow on the last part runs it"; else fail "Allow on the last part didn't run it (see $T/long.log)"; fi
fi

# Exclusive mode by the mod's own option: no denial of a whole built-in hides the narrow rules.
if want option; then
  claude_run "$T/opt.jsonl" "/repl $TRY
say('WHO', await tried(() => \$\`whoami\`.text()))
say('READ', await tried(() => file('$T/closed/a.txt').text()))
say('TOUCH', await tried(() => \$\`touch $T/optional\`.text()))
say('ECHO', await tried(() => \$\`echo free\`.text()))
say('OPEN', await tried(() => file('$T/open.txt').text()))
lines.join('\n')" --plugin-dir "$PLUGINS/code-mode" --permission-mode bypassPermissions \
    --settings "$(jq -c '. + {pluginConfigs: {"code-mode@inline": {options: {mode: "exclusive"}}}}' <<< "$RULES")"
  jq -r 'select(.type == "result") | .result' "$T/opt.jsonl" > "$T/opt"
  expect "mode exclusive: a denied command is refused, naming its rule" "$T/opt" 'WHO refused .*Bash\(whoami:\*\)'
  expect "mode exclusive: a file under a denied path isn't read" "$T/opt" 'READ refused .*Read\('
  expect "mode exclusive: an ask rule refuses the call with nobody to ask" "$T/opt" 'TOUCH refused .*nobody answered'
  if [ -e "$T/optional" ]; then fail "mode exclusive: the refused command ran"; else pass "mode exclusive: the refused command didn't run"; fi
  expect "mode exclusive: a command no rule names runs" "$T/opt" 'ECHO ran free'
  expect "mode exclusive: a file no rule names is read" "$T/opt" 'OPEN ran open-text'
fi

if want exclusive; then
  claude_run "$T/excl.jsonl" "/repl $TRY
say('ECHO', await tried(() => \$\`echo free\`.text()))
say('OPEN', await tried(() => file('$T/open.txt').text()))
say('WRITE', await tried(async () => (await write('$T/new.txt', 'made'), 'ok')))
lines.join('\n')" "${R[@]}" --disallowedTools "${HIDDEN[@]}"
  jq -r 'select(.type == "result") | .result' "$T/excl.jsonl" > "$T/excl"
  expect "exclusive mode: a script runs commands" "$T/excl" 'ECHO ran free'
  expect "exclusive mode: a script reads files" "$T/excl" 'OPEN ran open-text'
  expect "exclusive mode: a script writes files" "$T/new.txt" '^made$'
fi
finish
