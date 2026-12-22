#!/usr/bin/env bash
# The code-mode e2e. E2E_CASES="toolkit shared" runs only those cases; acceptance/20/ uses that.
# It makes model calls, so nothing runs it for you: `mise run test` and CI don't.
source "$(dirname "$0")/lib.sh"
T=$(mktemp -d)
# an installed eval-kernel (the old name) would offer a second kernel to the model
OFF='"enabledPlugins":{"eval-kernel@claude-mods":false}'
E=(--plugin-dir "$PLUGINS/code-mode" --settings "{$OFF}")
ED=("${E[@]}" --plugin-dir "$PLUGINS/decision-model")
# Exclusive mode hides these nine (spec #20, story 1); Agent, Skill, ToolSearch, Workflow and MCP tools stay.
HIDDEN=(Bash Read Edit Write Glob Grep NotebookEdit WebFetch WebSearch)

if want cmd; then
  claude_run "$T/cmd.jsonl" "/repl const xs = [1, 2, 3].map(n => n * n)
xs.reduce((a, b) => a + b)" "${E[@]}"
  expect "/repl runs a script and returns its value" "$T/cmd.jsonl" 'code-mode: => 14'
fi

# The toolkit runs Claude Code's tools: a PreToolUse hook sees every shell and file call, exists()
# included, and a Read the hook blocks reaches the script as an error.
if want toolkit; then
  mkdir -p "$T/hk"; echo alpha > "$T/hk/a.txt"; echo secret > "$T/hk/blocked.txt"
  cat > "$T/hook.sh" <<HOOK
#!/usr/bin/env bash
in=\$(cat)
echo "\$in" | jq -c '{tool: .tool_name, input: .tool_input}' >> "$T/hook.log"
if [ "\$(echo "\$in" | jq -r .tool_name)" = Read ] && echo "\$in" | jq -r .tool_input.file_path | grep -q blocked.txt; then echo "blocked by the e2e hook" >&2; exit 2; fi
exit 0
HOOK
  hooks='"hooks":{"PreToolUse":[{"matcher":"Bash|Read","hooks":[{"type":"command","command":"bash '"$T"'/hook.sh"}]}]}'
  claude_run "$T/tool.jsonl" "/repl const d = '$T/hk'
({ read: (await file(d + '/a.txt').text()).trim(), yes: await file(d + '/a.txt').exists(), no: await file(d + '/none.txt').exists(), shell: (await \$\`echo via-bash\`).stdout.trim(), grep: (await \$\`grep -c nothing-like-this /dev/null\`).note ? 'answer' : 'threw', blocked: await file(d + '/blocked.txt').text().then(() => 'read', () => 'refused') })" --plugin-dir "$PLUGINS/code-mode" --settings "{$OFF,$hooks}"
  expect "file() reads through the Read tool" "$T/tool.jsonl" 'code-mode: => .*read: alpha'
  expect "file().exists() answers true and false" "$T/tool.jsonl" 'yes: true.*no: false'
  expect "\$ runs through the Bash tool" "$T/tool.jsonl" 'shell: via-bash'
  expect "grep's exit 1 is an answer" "$T/tool.jsonl" 'grep: answer'
  expect "a Read the hook blocks reaches the script as an error" "$T/tool.jsonl" 'blocked: refused'
  # The script caught that refusal, so the result carries it (#57).
  expect "a refusal the script caught still shows in the result" "$T/tool.jsonl" 'refused while this script ran:\\n- Read [^ ]*hk/blocked.txt: [^"]*blocked by the e2e hook'
  touch "$T/hook.log"
  expect "the hook sees the script's Read" "$T/hook.log" '"tool":"Read".*hk/a.txt'
  expect "the hook sees exists() as a Bash call" "$T/hook.log" '"tool":"Bash".*test -e.*hk/none.txt'
  expect "the hook sees the script's shell command" "$T/hook.log" '"tool":"Bash".*echo via-bash'
  expect "the hook sees the blocked Read" "$T/hook.log" '"tool":"Read".*hk/blocked.txt'
fi

if want agent && model "agent()"; then
  claude_run "$T/agent.jsonl" "Use the repl tool for all of this, one repl call per script.
Script 1: const fruit = 'kiwi-' + (6 * 7)
Script 2: fruit
Script 3: await Promise.all([completion('Reply with only the word PONG', { model: 'haiku' }), agent('Reply with only the word AGENTOK. Do not use tools.', { description: 'echo', model: 'sonnet' })])
Then reply with the three script values." "${E[@]}" --allowedTools "mcp__code-mode__repl"
  expect "declarations persist across scripts" "$T/agent.jsonl" '=> kiwi-42'
  expect "completion() answers inside a script" "$T/agent.jsonl" 'PONG'
  expect "agent() returns the subagent's report" "$T/agent.jsonl" '=> \[\\n  \\"PONG\\",\\n  \\"AGENTOK'
fi

# Five subagents in a row, each adding one word: agent() with a schema returns parsed JSON, judge()
# asks decision-model, and the subagents' hand-backs start no turns of the parent.
if want chain && model "agent() chain"; then
  claude_run "$T/chain.jsonl" "/repl let s = 'The'
  const words = []
  for (let i = 0; i < 5; i++) { const r = await agent('Continue this sentence with exactly one more word so it stays sensible English: ' + JSON.stringify(s), { description: 'word ' + (i + 1), model: 'haiku', schema: { type: 'object', properties: { word: { type: 'string' } }, required: ['word'] } }); words.push(r.word); s += ' ' + r.word }
  const sensible = await judge({ type: 'noul', instructions: 'Is this a sensible start of an English sentence?' }, s)
  ({ s, oneWordEach: words.length === 5 && words.every(w => /^[A-Za-z'-]+$/.test(w)), judged: sensible.type })" "${ED[@]}"
  expect "agent() with a schema returns one parsed word each" "$T/chain.jsonl" 'oneWordEach: true'
  expect "judge() answers through decision-model" "$T/chain.jsonl" 'judged: noul'
  extra=$(grep '"type":"result"' "$T/chain.jsonl" | grep -v -c -e 'code-mode: =>' -e 'Prompt dropped by a hook: code-mode')
  if [ "$extra" = 0 ]; then pass "the hand-backs start no turns of the parent"; else fail "$extra extra turns in $T/chain.jsonl"; fi
fi

# Code does the mechanical work (100 Reads, exact means), one agent reads only the outlier, and code
# checks its answer against what it already knows.
if want synth && model "agent() synthesis"; then
  mkdir -p "$T/synth"
  claude_run "$T/synth.jsonl" "/repl const dir = '$T/synth'
  const hot = Math.floor(Math.random() * 100), hidden = 'zebra-' + Math.random().toString(36).slice(2, 6)
  const name = i => dir + '/f' + String(i).padStart(3, '0')
  await write(dir + '/all', Array.from({ length: 100 }, (_, i) => Array.from({ length: 50 }, () => i === hot ? 900 + Math.random() * 99 | 0 : Math.random() * 100 | 0).join('\n') + '\nnote: ' + (i === hot ? hidden : 'none') + '\n').join(''))
  await \$\`cd \${dir} && split -l 51 -a 3 -d all f\`
  const means = []
  for (let i = 0; i < 100; i++) { const nums = (await file(name(i)).lines()).map(Number).filter(n => !isNaN(n)); means.push(nums.reduce((a, b) => a + b) / nums.length) }
  const outlier = means.indexOf(Math.max(...means))
  const r = await agent('Read ' + name(outlier) + ' and report the word after \"note:\".', { description: 'outlier', model: 'haiku', schema: { type: 'object', properties: { word: { type: 'string' } }, required: ['word'] } })
  ({ foundOutlier: outlier === hot, agentCorrect: r.word === hidden })" "${E[@]}"
  expect "code finds the outlier over 100 tool reads" "$T/synth.jsonl" 'foundOutlier: true'
  expect "the one agent's typed answer checks out" "$T/synth.jsonl" 'agentCorrect: true'
fi

# Exclusive mode's inventory, before any model call: none of the hidden tools is offered, repl is.
if want inventory; then
  claude_run "$T/inv.jsonl" "/repl 1 + 1" "${E[@]}" --disallowedTools "${HIDDEN[@]}"
  offered=$(jq -r 'select(.type == "system" and .subtype == "init") | .tools[]' "$T/inv.jsonl" 2>/dev/null)
  if [ -z "$offered" ]; then fail "exclusive inventory: no init event in $T/inv.jsonl"
  else
    leaked=$(grep -xE "$(IFS='|'; echo "${HIDDEN[*]}")" <<< "$offered" | tr '\n' ' ')
    if [ -z "$leaked" ]; then pass "exclusive inventory: none of the nine hidden tools is offered"; else fail "exclusive inventory: offered $leaked"; fi
    if grep -qx mcp__code-mode__repl <<< "$offered"; then pass "exclusive inventory: repl is offered"; else fail "exclusive inventory: no repl in $T/inv.jsonl"; fi
  fi
fi

# Exclusive mode with a model, by the denials and by the mod's own option: it works through repl alone,
# reaching repl without ToolSearch, and its scripts still reach the hidden tools. The init event lists
# tools the option hides, so that session also names the tools it has.
exclusive() { # <name> <out> <claude args>...
  local name=$1 out=$2 lines called others; shift 2
  lines=$(wc -l < "$ROOT/.claude-plugin/marketplace.json" | tr -d ' ')
  claude_run "$out" "How many lines does $ROOT/.claude-plugin/marketplace.json have, and what does \`uname -s\` print? Reply as one line: LINES=<n> OS=<name> TOOLS=<the exact names of all the tools you can call directly, comma-separated>" "$@" \
    --allowedTools "mcp__code-mode__repl"
  called=$(jq -r 'select(.type == "assistant") | .message.content[]? | select(.type == "tool_use") | .name' "$out" 2>/dev/null)
  others=$(grep -vx 'mcp__code-mode__repl' <<< "$called" | sort -u | tr '\n' ' ')
  if [ -z "$called" ]; then fail "$name: the model made no tool call (see $out)"
  elif [ -n "$others" ]; then fail "$name: the model also called $others"
  else pass "$name: every model tool call is repl, ToolSearch never needed"; fi
  jq -r 'select(.type == "result") | .result' "$out" > "$out.answer"
  expect "$name: scripts still reach the hidden tools" "$out.answer" "LINES=$lines OS=$(uname -s)"
  expect "$name: the model has repl" "$out.answer" "TOOLS=.*mcp__code-mode__repl"
  expect_not "$name: the model has none of the nine hidden tools" "$out.answer" "TOOLS=(.*[^A-Za-z_])?($(IFS='|'; echo "${HIDDEN[*]}"))([^A-Za-z_]|$)"
  # The guide reaches the model: it reads files and runs commands through the globals, not Node's
  # child_process or fs, which go around Claude Code.
  expect_not "$name: the model uses the globals, not child_process or fs" "$out" "child_process|node:fs|readFileSync|execSync"
}
if want exclusive && model "exclusive mode"; then
  exclusive "exclusive mode by denials" "$T/excl.jsonl" "${E[@]}" --disallowedTools "${HIDDEN[@]}"
  exclusive "mode exclusive" "$T/opt.jsonl" --plugin-dir "$PLUGINS/code-mode" --settings "{$OFF,\"pluginConfigs\":{\"code-mode@inline\":{\"options\":{\"mode\":\"exclusive\"}}}}"
fi

# Shared kernel: a subagent started from a script runs its repl scripts in the same kernel, so it
# reads the parent's variable and the parent reads the one it makes.
if want shared && model "shared kernel"; then
  claude_run "$T/shared.jsonl" "/repl const handoffWord = 'mango-' + (Math.random() * 1e4 | 0)
const r = await agent('Call the repl tool with the code handoffWord and reply with only the value it returns. Then call the repl tool with the code: globalThis.madeBySub = 6 * 7', { description: 'shared', model: 'sonnet' })
({ subSaw: String(r).includes(handoffWord), parentSees: globalThis.madeBySub })" "${E[@]}" --allowedTools "mcp__code-mode__repl"
  expect "the subagent calls the repl tool" "$T/shared.jsonl" '"name":"mcp__code-mode__repl"'
  expect "a subagent's repl sees the parent's variables" "$T/shared.jsonl" 'code-mode: => .*subSaw: true'
  expect "the parent sees what the subagent's repl made" "$T/shared.jsonl" 'code-mode: => .*parentSees: 42'
fi

# Background scripts (spec #53): a call still running at 30 s returns a receipt, and the script's result
# reaches the session later as a message, with no further call; a second one is stopped with cancel.
# stdin stays open (stream-json input) so the session lives on after its first turn, as an interactive
# one does. The mods whose prompt.submit hooks key on a plugin's prompt are loaded too: none may drop
# or rewrite the result message. The session runs in $T, since this repo's own hook refuses `sleep 40`.
if want background && model "background scripts"; then
  bg="Use the repl tool, one call per step, and nothing else.
Step 1: call repl with the code: await \$\`sleep 40\`; 'bg-done-' + (6 * 7)
Step 2: call repl with the code: await sleep(600000); 'never'
Step 3: call repl with { cancel: N }, where N is the number step 2's receipt names.
Then reply with only the word WAITING. Each time a background result arrives later, reply with only the value or error it shows."
  msg=$(jq -cn --arg t "$bg" '{type: "user", message: {role: "user", content: $t}}')
  { printf '%s\n' "$msg"; sleep "${E2E_BG_HOLD:-150}"; } | env -u CLAUDE_CODE_CHILD_SESSION -C "$T" timeout "${E2E_TIMEOUT:-300}" claude -p --input-format stream-json --output-format stream-json --verbose ${MODEL_ARGS[@]+"${MODEL_ARGS[@]}"} \
    "${E[@]}" --plugin-dir "$PLUGINS/decision-model" --plugin-dir "$PLUGINS/auto-effort" --plugin-dir "$PLUGINS/resume-on-stop" --plugin-dir "$PLUGINS/self-compact" \
    --allowedTools "mcp__code-mode__repl" > "$T/bg.jsonl" 2> "$T/bg.jsonl.err"
  expect "a call still running at 30 s returns a receipt" "$T/bg.jsonl" '#1 is still running after 30 s'
  expect "cancel stops the second script" "$T/bg.jsonl" '#2 cancelled; its result arrives as a message'
  # The plugin's messages are the session's user prompts, which stream-json doesn't echo: read the
  # transcript. Each must arrive whole, from code-mode, past the other mods' prompt.submit hooks.
  sid=$(jq -r 'select(.type == "system" and .subtype == "init") | .session_id' "$T/bg.jsonl" 2>/dev/null | head -1)
  tr=$(transcript "$sid")
  prompts=$(jq -r 'select(.type == "user" and .origin.kind == "plugin" and .origin.name == "code-mode") | .message.content | if type == "string" then . else (.[]? | select(.type == "text") | .text) end' "${tr:-/dev/null}" 2>/dev/null)
  if grep -Eqz '#1 finished \(a repl script in the background\):[[:space:]]=> bg-done-42' <<< "$prompts"; then pass "the first script's result arrives as a message, with no further call"
  else fail "no #1 result message from code-mode in ${tr:-the transcript of $T/bg.jsonl}"; fi
  if grep -Eqz '#2 cancelled \(a repl script in the background\):[[:space:]]Error: cancelled' <<< "$prompts"; then pass "the cancelled script's message says cancelled"
  else fail "no #2 cancelled message from code-mode in ${tr:-the transcript of $T/bg.jsonl}"; fi
  expect "the model reads the late result" "$T/bg.jsonl" '"result":"[^"]*bg-done-42'
fi

# Script timeouts (spec #54): a script past its own running time is cancelled with an error that names
# the limit, and the 8 s it spends inside a Bash call doesn't count, so a 5 s limit isn't cut by it.
if want timeout && model "script timeout"; then
  claude_run "$T/timeout.jsonl" "Use the repl tool, one call per step, and nothing else.
Step 1: call repl with timeout 5 and the code: await new Promise(() => {})
Step 2: call repl with timeout 5 and the code: await \$\`sleep 8\`; await new Promise(() => {})
Then reply with only the word DONE." "${E[@]}" --allowedTools "mcp__code-mode__repl"
  expect "the model passes timeout" "$T/timeout.jsonl" '"timeout":5[,}]'
  expect "a script past its timeout ends with an error naming the limit" "$T/timeout.jsonl" 'Error: the script ran longer than 5 s \(time in tool calls not counted\)'
  expect "a Bash call longer than the limit runs to its end" "$T/timeout.jsonl" 'not counted\)\\nTool calls at the stop:\\n- Bash sleep 8: finished'
fi

# Pictures (spec #56): with showPictures on, a picture a script reads reaches the model with the call's
# result. The picture (e2e/fixtures/picture.png) shows the words "OTTER 715" in purple on yellow; the prompt
# doesn't say so, and exclusive mode leaves the model no Read of its own, so naming them means it saw the
# picture. repl then goes through the permission check, so it needs its allow rule; the other cases run
# with the setting off, as by default.
if want picture && model "pictures"; then
  mkdir -p "$T/pic"; cp "$ROOT/e2e/fixtures/picture.png" "$T/pic/picture.png"
  claude_run "$T/pic.jsonl" "Make one repl call whose script is: await tools.Read({ file_path: '$T/pic/picture.png' }); 'read'
Then reply in one line with the words and the number the picture shows, and its background colour." \
    --plugin-dir "$PLUGINS/code-mode" --settings "{$OFF,\"pluginConfigs\":{\"code-mode@inline\":{\"options\":{\"showPictures\":true}}}}" \
    --disallowedTools "${HIDDEN[@]}" --allowedTools "mcp__code-mode__repl"
  blocks=$(jq -c 'select(.type == "user") | .message.content[]? | select(.type == "tool_result") | .content | if type == "array" then map(.type) else "text" end' "$T/pic.jsonl" 2>/dev/null | tr '\n' ' ')
  if [[ "$blocks" == *'["text","image"]'* ]]; then pass "the repl result carries the picture after its text"; else fail "no image block in the repl result ($blocks) in $T/pic.jsonl"; fi
  jq -r 'select(.type == "result") | .result' "$T/pic.jsonl" > "$T/pic.answer" 2>/dev/null
  expect "the model reads the picture a script read" "$T/pic.answer" 'OTTER.{0,3}715'
fi

# Background commands (spec #58): a $ command past its timeout moves to a Claude Code background task and
# resolves with exitCode null and running; its output file fills as it runs. With background tasks
# disabled it is stopped at its timeout and throws exit 143. A bare `sleep` is moved too, since $ sends
# every command wrapped in (cd … && …).
if want running; then
  run="/repl const srv = await \$\`echo up-58; sleep 8; echo late-58\`.timeout(3000)
const sl = await \$\`sleep 6\`.timeout(2000).nothrow()
({ exit: String(srv.exitCode), task: srv.running?.taskId, log: (await file(srv.running.outputPath).text()).trim(), out: srv.output.includes('running in the background as'), sleepExit: String(sl.exitCode), sleepRunning: !!sl.running })"
  claude_run "$T/running.jsonl" "$run" "${E[@]}"
  expect "a command past its timeout resolves with exitCode null" "$T/running.jsonl" 'code-mode: => .*exit: null'
  expect "running names the background task" "$T/running.jsonl" 'task: b[a-z0-9]+'
  expect "running.outputPath holds the output so far" "$T/running.jsonl" 'log: up-58'
  expect "the output says the command runs in the background" "$T/running.jsonl" 'out: true'
  expect "a bare sleep through \$ moves too" "$T/running.jsonl" 'sleepExit: null.*sleepRunning: true'
  CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1 claude_run "$T/stopped.jsonl" "/repl await \$\`echo up-58; sleep 8\`.timeout(3000)" "${E[@]}"
  expect "with background tasks disabled it is stopped and throws exit 143" "$T/stopped.jsonl" 'ShellError: exit 143'
fi

# Long scripts: a script past the host's ~30 s fetch limit still finishes.
if want long; then
  claude_run "$T/long.jsonl" "/repl await sleep(45000)
'slept-45s'" "${E[@]}"
  expect "a 45 s script finishes" "$T/long.jsonl" 'code-mode: => slept-45s'
fi
finish
