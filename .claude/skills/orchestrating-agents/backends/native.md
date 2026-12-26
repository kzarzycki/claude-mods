# Orchestrating with native subagents

The default backend for plain Claude Code, T3code, and any harness with built-in
subagents: zero external server or setup required.

- **`spawn` (start / message / list / close):** start your harness's own subagent tool in
  the background, working in the item's worktree. The first message is the role file's path
  plus the specifics (spec and item, worktree, branch, base, report path). Name agents by
  spec, item and role (`s120-parser-worker`, `s120-verifier-p1`: one verifier per pass).
  Message via the harness's send-to-agent operation while live (otherwise start a fresh
  subagent pointing at the earlier report), inspect live agents through the harness's
  background-task list, and close each agent once its final reply arrives.
- **`await`:** end your turn while background subagents are live. The harness wakes you
  with each subagent's final reply (the report path); read the report then. Because there
  is no external server, pending children do not wake you if the parent CLI exits.
- **`watch`:** no always-on daemon runs once your CLI closes, so external waits (CI runs,
  PR merges, timers) run as foreground/background checks inside the active session or
  resume when the user returns.
- **`place`:** single local host; match capability requirements against the `host:` block
  of `~/.agents/loop.local.yml`.
- **`session_url`:** none (unset). A native subagent session exposes no session URL and
  therefore cannot satisfy a project policy that requires one; whether a session URL is
  required is the consuming project's own policy decision.

## A child of another model family

This backend starts only native subagents of your own harness. A child of another model
family (which role does is the caller's policy: under the engineering loop, its
SKILL.md, Independent verification) is the Omnigent backend's
(the `omnigent-agents` skill); never start it with a bare CLI (`claude -p`, `codex exec`,
`omp`, `gemini -p`, `agy -p`) from a tool call, since nothing then lists, watches or
closes it. Without Omnigent, a fresh native subagent of your own harness is the only
child to start.

## The local backend: another vendor's CLI as a tracked process

`scripts/local_backend.py` runs `claude` or `codex` with a brief file in and a report file out, so the CLI is listed,
watched and closed. The loop's instructions don't use it yet, and the section above holds for them until they do (#4630).
The CLI runs only where `harnesses:` allows it (the omnigent-agents skill's SKILL.md has the setting). agy isn't
offered: it isn't proven here.

| Command | Does |
|---|---|
| `start <claude\|codex> <brief> <report> [--model M] [--workspace DIR]` | starts the CLI in the checkout with the brief on stdin and prints its id, permission mode and log; the brief names the report path |
| `wait <id> [--timeout S]` | 0: the report is written; 1: the CLI ended without it, naming the log; 3: it wrote `<report>.question`; 4: still running. A report is complete when the CLI has exited; what a leftover child writes later isn't waited for |
| `list` | the agents not closed yet |
| `close <id>` | stops the CLI and everything it started (gatekeeper skill's `job.py`, whose docstring names a macOS limit). Where the job record can't be read it refuses and names the folder to delete by hand once no process is left |

A report or question file already at the path, another open agent's claim on it, or an agent whose record can't be read
(so its claim can't be told) refuses the start. Nothing resumes an
agent: answer a question in a new brief.

Permissions are set by flags, over the developer's own defaults, and nobody can approve anything:

| CLI | Mode | A verifier pass can't |
|---|---|---|
| `claude` | `--permission-mode acceptEdits --permission-prompts none`, Bash in the [sandbox](https://code.claude.com/docs/en/sandbox-reference.md) with no unsandboxed retries, except [your own `sandbox.excludedCommands`](https://code.claude.com/docs/en/sandbox-setup), which run outside it where your allow rules or `acceptEdits` permit them; it refuses to start where the sandbox can't (Linux needs `bubblewrap` and `socat`) | reach a host that isn't allowed (so no `gh`, push or package install), write outside the workspace and its temporary folder, edit `.claude` or `.git` settings |
| `codex` | `--sandbox workspace-write`, `approval_policy=never`, network off, execpolicy `.rules` ignored | reach the network (so no `gh`, push or package install), write outside the workspace and temporary folders, commit (`.git` is read-only) |

The limits in the last column are the sandbox's: a `claude` command you excluded from it has none of them.

A report folder outside the workspace is added as a writable directory. The developer's allow rules and allowed hosts
for Claude Code, and each CLI's hooks and MCP servers, still apply, and hooks and MCP servers run outside the sandbox.
A lead whose own sandbox has no network (Codex) runs `start` outside it, which its user approves, and `wait`, `list` and
`close` run outside a sandbox that has no `ps`. Under either CLI's macOS sandbox a verifier can't run `ps` or open a
pseudo-terminal, so tests that need them can't pass there.

## A heavy run in the Claude cloud, with no Omnigent

A native subagent's Bash has no terminal, so a bare `claude --cloud "<task>"` exits 1 at once with
`--cloud requires an interactive terminal`. `scripts/claude_cloud.py` (the cloud-run skill's, which this skill's forwarder runs; `run -- <command>` returns a command's exit code) is the route that needs
only the host's Claude Code login, `git` and `gh`:

- **`start <task file> [--branch <b>]`** pushes the branch, runs `claude --cloud` under a pseudo-terminal
  (`script`), prints `session <id>` and `url <url>` from the recorded output and exits with claude's exit
  code. The task text asks the session to push its commits and post one comment on the branch's PR holding
  each command's exit code and failures: wait on that with `gh api repos/<owner>/<repo>/issues/<n>/comments`
  or `gh pr checks`, since nothing here reads a cloud session's output. With no cloud environment for the
  project it prints one line, naming `mise run claude-cloud:setup` (the project's wrapper of `claude_cloud.py
  setup`), and exits 2; run the step locally then and say so in one line.
- **`setup [--secret-as-variable] [--no-proof]`** is what a colleague runs once, and again after the
  definition changes. It makes or updates their own cloud environment from the committed
  `.claude/claude-cloud-environment.json` (`name`, `setup_script`, `network`, `variables`, `registries`, `proof`) and
  setup script `.agents/scripts/cloud-setup.sh` (or the definition's `setup_script`), adds each registry's token as a
  network secret (replacing the host's), pins the checkout and proves the result with one cloud run. A registry's token
  is read from `fnox -P claude-cloud get <secret>`, else a hidden prompt, and never printed or written to disk. When
  the network-secret endpoint, which is undocumented, fails, setup stops and names `--secret-as-variable`, which
  stores the token as an environment variable instead, inside the VM. `variables` holds no secret: a value that looks
  like a token is refused before any request.

`omnigent_agent.py claude-cloud-env <checkout>` (alias `cloud-env`) is the same environment step without the
secrets and the proof; both go through `scripts/claude_environments.py`.
