---
name: omnigent-agents
description: The Omnigent backend of orchestrating-agents - start, message, wait on, watch, approve, broadcast, list and close Omnigent sessions with omnigent_agent.py, with reports and questions as files. Use when orchestrating-agents' backend is omnigent, or when a script needs omnigent_agent.py's signature, wait-until or capacity.
metadata:
  requires: "python3 node"
---

# Orchestrating with Omnigent

The Omnigent backend of the `orchestrating-agents` skill, whose rules hold here. A `scripts/`
path is relative to this skill's folder; run it with `python3` (standard library only).

Start each worker or verifier with its own background command, whose exit wakes you; keep
working meanwhile:

```bash
python3 scripts/omnigent_agent.py run <claude|codex|AGENT> <title> <brief-file> <report-path> --role <role-file>
```

Run it from the worktree the child works in, because the script makes its current
directory the session's workspace; `--workspace <dir>` names another, such as the parent of
several repos for a lead whose change spans them. Give each child its own: a `--role` start on a
host harness is refused, naming the session, when a live session on that host (its parent
included) already uses that workspace, since two children there move the tree under each other. The report path goes in a gitignored directory of that
workspace (under the engineering loop, `tmp/loop/`): outside its workspace a Codex child under `--permission-mode default` has a sandbox that refuses the write and a Claude Code
child is prompted for a read (denied in auto mode), which nobody answers, so the script refuses
such a path. Titles look like `s120-parser-worker`,
`pr182-verifier-p1`: the issue or PR, then the role. The brief (a file, or the text itself, as
every brief and message argument here takes) holds only the task specifics; the script writes it, under a fixed preamble (owner-authorized imperative, the
role file, a pointer to its long-run rule, write the report to the path; a lead replies with its ending line carrying the path, any other child with only
the path), to `<report>.brief` and sends the child one line naming the title and that file.
Omnigent labels a child in the UI by a summary of that line, not by its title, so a title
that names the issue or PR is what makes the label say what the child works on. Build the brief with a quoted heredoc
(`<<'EOF'`): an unquoted one runs each backticked name as a command, and the script
refuses a brief left with an empty `` `` `` span. Exit 0 prints the report path. Exit 1
prints the reason and the child's last message; for a session that failed, also its
`last_task_error` and its runner log. With a verifier's role file, the report
counts only once it has its `SATISFIED:` line, so a report written in stages does not end
the wait early. `wait` takes only a report written after the newest message the session was given (its brief, a `send` or relay), so a file left by an earlier run is not returned at once. Any report counts only once the child's turn has ended and the file is
unchanged since, which takes 30 seconds out of its turn at every look (a session can read idle
mid-turn), and is read again before `run` returns it: until then a child can rewrite it (a
verifier revising its verdict). Omnigent can lose a turn end and leave the session
`running` (kzarzycki/omnigent#4), so a report that is quiet, with its session's history,
for 10 minutes counts too. The report path is the final report, written once at the end:
a child keeps progress in another file, since the first report the waiter takes is its
answer. A session is filed under the Omnigent project `OMNIGENT_PROJECT` names, else the
calling session's (its own, then its primary's), since a scheduled run is filed in its task's
project whatever its repo is called, else the project named like the repo, when one exists.
Names match loosely: case, spaces and punctuation don't count, so `voice_note` files under
"Voice note". An exact name wins, and two loose matches with no exact one fail until
`OMNIGENT_PROJECT` names one. A top-level session none of these finds is left unfiled, with a
stderr line saying so.

**Questions.** A child never asks the owner. It writes `<report>.question` and stops;
exit 3 prints that path. Answer from the spec and the owner's stated intent, or ask the
owner only when neither settles it, then run
`python3 scripts/omnigent_agent.py send <session> <answer-file> <report>` in the
background (a bare `&` is not woken by its exit: set `LOOP_NOTIFY` and add `--notify`, or use the
harness's own background-run support). It continues the same session while its cache is warm. `send`
returns as soon as the message is accepted, with a delivery line and exit 0, and does not wait for
the report: `wait <session> <report>` does, or add `--wait` to `send` to wait as `run` does (`--notify`
and `--verdict` imply it; add `--verdict` when the child is a verifier, because `send` and `wait` are not
given the role). A child still in a turn gets the answer at its next tool boundary; until
then `send` reports it queued, and a rerun of the same `send` finds the first copy instead of
delivering a second. With `--wait`, a report left from the earlier turn does not
end the wait: only one written after the send counts. A session whose runner Omnigent
reaped (idle over an hour) is revived in place first (`retry_session`, operating-omnigent
skill), keeping its conversation; a revive answered HTTP 503 (the runner still starting) is
retried after 15 s and 30 s. Exit 4 means the revive failed or the answer did not
land: the line says which. An answer that did not land is sent again (`relay --unarchive <session>`
resumes the session in place); only once that resume fails, start a fresh run whose brief carries
the question and the answer.

**Whoever starts a worker collects it.** Omnigent files every child under the runner's
primary session, so a fork's or a worker's own children notify the lead, not the
session that started them. A session that starts workers keeps each one's background
`run`, or a `watch <session>...` on them, and reads their reports before it reports
itself; it does not end its work while one is still out.

**Reading remote hosts without SSH.** Prefer Omnigent's host MCP tools (`sys_host_list`,
`sys_host_read_file`, `sys_host_inspect_workspace`) over SSH whenever reading remote files,
checking path existence, or inspecting host load. `scripts/host_read.mjs` wraps those tools
(resolving both unprefixed `sys_host_*` and `mcp__omnigent__sys_host_*` bindings on the passed
object, `globalThis.tools`, or `globalThis`, and decoding MCP content envelopes automatically):
`rd1(host, path)` / `readHostFile` transparently reassembles files larger than 64 KB via
`next_offset`, `rd(host, ...paths)` / `readHostFiles` reads multiple paths in parallel while
isolating per-path errors as `{error}`, `has(host, path)` checks existence (returning `false`
on missing paths and throwing on gateway or validation errors), `hostId(name)` caches host-ID
lookups, and `hostLoad()` returns concise `{name, status, running, res}` rows across online
hosts.

In Node ESM scripts (`node` required):

```js
import { createHostReaders } from "./scripts/host_read.mjs";
const { rd, rd1, has, hostLoad, hostId } = createHostReaders(tools);
```

In a code-mode REPL (where `exec` does not support ES `import`, Node's `fs` global is unavailable,
and MCP tools are bound on `tools` as `tools.mcp__omnigent__sys_host_*`), read the trusted module
text via the REPL's `exec_command` (or `read_file`) tool:

```js
const res = await tools.exec_command({ cmd: "cat <skill-dir>/scripts/host_read.mjs" });
if (res.exit_code !== 0) throw new Error(res.output || `cat failed (${res.exit_code})`);
const src = res.output.replace(/^export\s+/gm, "");
const { createHostReaders } = new Function(`${src}\nreturn { createHostReaders };`)();
const { rd, rd1, has, hostLoad, hostId } = createHostReaders(tools);
```

**Host steps over SSH.** Only when the MCP host tools above cannot perform the step, run a short
read-only check or setup step on another host (never what orchestrating-agents' rule *Host work*
lists) as `python3 scripts/omnigent_agent.py ssh <host> --why <purpose> -- <command...>`. Use this
call, never a bare `ssh`, since a host whose SSH layer asks the owner to approve each
connection (an SSH check) shows the owner a login link with no word of who asks or why. It runs `ssh -o
BatchMode=yes <host> <command>` (one word after `--` is a shell command as written; several are joined as
argv, quoted for the remote shell) and passes its output and exit code through. When ssh prints the check's
`To authenticate, visit:` line it stops ssh, which otherwise waits there however long the approval takes, prints a
question card's text on stdout (the session asking, the host, the command, `--why` and the link, with a **Done**
option) and exits 75. Post that text as an owner card (`sys_ask_user_question`), or, in a child, as its
`<report>.question` (Questions), wait for **Done**, then run the same command again. It answers no card and opens
no link itself: the approval is the owner's.

**Approving a prompt.** `python3 scripts/omnigent_agent.py approve <session> [--decline]`
accepts, or declines, every approval prompt the session has pending, never a question, and
prints each tool call it answered; exit 1 when none was pending or a resolve failed. It posts
`{"action": "accept"|"decline"}` to `POST /v1/sessions/<id>/elicitations/<elicitation_id>/resolve`,
the call the UI makes. Whether an agent may approve, and on whose word, is the project's
policy.

Never `DELETE` a session: it erases the transcript. Start every child through `start` or `run`, never a raw
`sys_session_create` with a mode of its own, since only these pick the mode and report it.

**List:** `sys_session_list`. **Close finished children.** By default, archive a worker or verifier at
once when you collect its report, since a finished idle session counts against session limits and can hold
a cloud environment slot. `run` and `wait` do it; else `python3 scripts/omnigent_agent.py reap <session>`,
once it has no pending question or background work. Not an active lead, a kept (`omni.keep=1`) or pinned
session, a `--pr` worker before its PR is merged or closed, or a verifier kept by
`agents.verifier.session: reuse`, since each is still wanted; `reap <session>` ignores the keep label and
knows nothing of pins or reuse, so never name one of those to it
([references/runs.md](references/runs.md), Finished sessions).

## Topic files

Read the file before acting on its subject; the names in the middle column are its sections.

| File | Sections | Read when |
|---|---|---|
| [references/runs.md](references/runs.md) | A dead child is resumed, Follow-ups, Cold start, A child that leaves its tree dirty, A failed `run` or `wait`, what the script guards against, Children are your sub-agents, Finished sessions | a child died, a run or wait failed, a follow-up, or finishing sessions |
| [references/loop-config.md](references/loop-config.md) | Model and effort, Allowed harnesses | before changing what a start runs |
| [references/start-options.md](references/start-options.md) | Permission mode, No prompts, Effort, MCP registry services, Lean children, Lead window, Other agents (verifier harnesses), Author family, Signature, Permission prompts | a start needs an option, or a child is prompted |
| [references/cloud.md](references/cloud.md) | Cloud workers, `claude-cloud-run`, Cloud environments, agy proxy auth | a start with `--pr`, `claude-cloud-run`, or a cloud environment |
| [references/hosts.md](references/hosts.md) | `gate-host`, `gate-run`, `match-hosts`, Usage, A queue failure on the PR, Host capacity | placing a gate, counting spend, a queue failure, a full host |
| [references/leads.md](references/leads.md) | A child's message without a server, Top-level leads, Placement by needs, Verifiers on another host | starting a lead or a session on another host |
| [references/messaging.md](references/messaging.md) | Relaying to a lead, Settle it (withdraw the card), Checking an owner's words, Broadcasting | before a `relay`, `withdraw`, `owner-said` or `broadcast` |
| [references/watching.md](references/watching.md) | Waiting on a run or a PR, One wake per child, Waiting on a condition, Reading a session, Reading a report, Watching sessions, Subscribing to sessions, Waiting on a PR or a time | waiting on anything, or reading a session |
| [references/ask-store.md](references/ask-store.md) | The ask fields on a card, `ask_store_adapter.py` | an `ask.py` call is refused, or an ask is opened or closed here |
