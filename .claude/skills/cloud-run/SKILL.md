---
name: cloud-run
description: Run a command in a Claude cloud session on a pushed head and get its exit code, and set up and check a repo's own cloud environment, with no loop or Omnigent - claude_cloud.py run, check, setup and start, plus the hook that sends a heavy test run there. Use when a test suite, build or check should run in a Claude cloud session instead of this host, when setting up a project's cloud environment, or when a heavy run was refused on the host.
metadata:
  requires: "python3 git gh claude"
---

# cloud-run

Run one command in a Claude cloud session and get its exit code back. It needs this host's Claude Code login, `git`, `gh` and
`claude`; the loop and Omnigent are not involved (they use this package, not the other way round).

| Command | Does |
|---|---|
| `python3 scripts/claude_cloud.py check [--checkout DIR] [--agy-cloud]` | in Claude mode, says whether `run` can run here (a cloud environment and a clean pushed HEAD); on an `agy-cloud` VM (or with `--agy-cloud`), runs a local VM diagnostic (checkout, baseline tools, and advisory preset SDK env var notes); exits 0 on pass and changes nothing |
| `python3 scripts/claude_cloud.py run [--checkout DIR] [--timeout S] -- <command...>` | runs the command in a cloud session on HEAD, prints the last 30 lines of its output and exits with its code; **125** when the cloud route itself failed or was refused (a command's own code is never 125 here) |
| `python3 scripts/claude_cloud.py setup [--secret-as-variable] [--no-proof]` | makes or updates the project's cloud environment from the committed `.claude/claude-cloud-environment.json`, pins the checkout to it (the untracked `.claude/settings.local.json`) and proves it with one run |
| `python3 scripts/claude_cloud.py start <task file> [--branch <b>]` | starts a cloud session on a task with no terminal; its results come back through the branch and its PR |
| `python3 scripts/gate_queue_brief.py --repo <owner>/<repo> --gate-command <cmd> --pr <n>=<sha>...` | renders a parameterized multi-PR merge-check (cloud gate) queue brief for an `agy-cloud` session (see `references/agy-cloud-gate-queue.md`); always pass `--model <model>` explicitly when launching the session |

`start`, `run` and `setup` send the checkout to Claude, so where the omnigent-agents skill is installed they refuse before
anything is launched or changed when its `harnesses:` list, read for that checkout, leaves `claude` out, or with no list
when another harness invokes them, or a config doesn't parse; `check` reports the same. A refused `run` exits 125 and names
the host fallback with its `LOOP_HOST_RUN=` prefix, which the hook below lets through. Without that skill the list has no
reader, since this package depends on nothing: they refuse where a `loop.yml` or `loop.local.yml` of the checkout, its main
checkout or `~/.agents/`, or a `setup:` file one names, may set the list, naming the file and the skill to install. Outside
whole-line comments, a mention of `harnesses`, an escape that could spell it, bytes that aren't UTF-8 and a `setup` that isn't
a plain `setup: <file>` line all count; otherwise they go on.

`start`, `run` and `check` find the environment in this order: the checkout's pin, its main checkout's pin (a new worktree
has none of its own), then the account's environment with the `name` in the committed definition, or the repository's name
when it gives none. `start` and `run` write the pin they found; the account's `Default` is never used.

`run` refuses before any session exists, naming the way out, and never pushes for you: a project with no environment on the
account (`setup` makes it; an unpinned `claude --cloud` would start in another project's), tracked changes, a detached HEAD, or a HEAD its branch's remote does not hold, since the session clones from the remote. Commit and `git push`,
then run again. In a repository Claude Code does not trust (each new clone), `start` and `run` stop `claude` at its trust
dialog and exit 125 naming the repository: the person runs `claude` there once and answers it, since the script writes no
trust setting. A `claude --cloud` still running after 5 minutes is stopped with what it started, its last lines printed, and
the run exits 125. `run` waits up to 3 hours for the result (`--timeout S`) and prints the result branch's name first,
so a caller whose tool stops a command sooner (a 10-minute limit, say) runs it in the background. On a 125 run the
command on this host and say why; `--timeout` stops only the local wait, so the session can still push its handoff branch later (`claude-cloud-run/<user>/...`): the message names the command that reads it, and
the branch is safe to delete.

## The hook

The `cloud-run-hooks` package (Claude Code only) ships `cloud_run_guard`, a PreToolUse hook on Bash that refuses a heavy test
or check run on the host (`pytest` with no test file named, `mise run test*` or `check*`, `make test`, `npm test`, `cargo
test`, `go test`, `tox`, and the like) and names the exact `claude_cloud.py run` call. A command prefixed
`LOOP_HOST_RUN=<reason>` is the host fallback and always runs, and a cloud session is never refused. It acts in a checkout
that holds the environment definition or is pinned, itself or through its main checkout; in any other it lets the run through
with one line naming `setup`. Its switch is this package's
own setting, `.agents/cloud-run.yml` (a `cloud-run.local.yml` beside it for this checkout, or in a linked worktree's main checkout, then the same two files under
`~/.agents/`; the highest layer that sets a key wins):

```yaml
guard: off                  # on when absent
ignore_branches: [spike/*]  # fnmatch globs of branches whose heavy runs stay on the host
```

It reads no loop config and no Omnigent setting, so a project without the loop gets its heavy runs sent to the cloud too.

## Antigravity cloud VMs (`agy-cloud`)

Antigravity cloud VMs (`agy-cloud`) differ from Claude cloud VMs (`claude-cloud`) in both preinstalled tooling and preset environment variables. Repo setup scripts (`.agents/scripts/cloud-setup.sh`) and gate scripts that run across both cloud harnesses must follow two rules:

- **Install required CLI tools explicitly.** Common utilities preinstalled on Claude cloud VMs (for example `bc`) may be absent on `agy-cloud` VMs. Never assume a CLI utility is preinstalled — install every tool your setup or gate script calls explicitly.
- **Set and export project-owned SDK/tool paths explicitly.** `agy-cloud` VMs pre-populate VM-level tool and SDK variables (for example `ANDROID_HOME=/opt/android-sdk`, `JAVA_HOME`, `GOPATH`, `CARGO_HOME`, `RUSTUP_HOME`, `FLUTTER_HOME`, `DOTNET_ROOT`) that can override a project's own SDK installation path. Always set and `export` project-owned SDK/tool paths explicitly in setup and gate scripts rather than trusting preset VM environment variables.

### Environment check on `agy-cloud`

In Claude mode, `check` predicts whether `run` can launch a Claude cloud session. When `python3 scripts/claude_cloud.py check [--checkout DIR] [--agy-cloud]` runs inside an `agy-cloud` VM (detected from a truthy `ANTIGRAVITY_CLOUD` or non-empty `JULES_SESSION_ID` when not in a Claude Code session) or with `--agy-cloud`, it instead runs a local VM diagnostic: it validates the git checkout and required baseline tools (`git`, `python3`, `gh`) and prints an advisory note listing any preset VM SDK environment variables (and whether each path is missing or unavailable) so scripts know to override them. It does not require a Claude Code login, `claude` CLI, or `.claude/settings.local.json` pin.

### Turn boundaries on multi-item queues

Any cloud session working a multi-item queue over an ACP bridge **MUST** end its turn cleanly between items — never stay inside one mega-turn polling background scripts — so queued steers and priority updates reach the model promptly at turn boundaries.
