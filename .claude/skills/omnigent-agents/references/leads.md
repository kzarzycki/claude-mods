# Top-level leads and other hosts

Read before starting a lead, placing a session by needs, or a verifier on another host. A section or name cited here without a file is listed in the
index, [SKILL.md](../SKILL.md). A `scripts/` path is relative to this skill's folder.

**A child's message without a server.** `python3 scripts/omnigent_agent.py brief <brief> <report> [--cloud]
[--role FILE] [--top-level] [--pr N]` prints, reading no server, the body of the first message `start` would
send that child: its preamble (with the role line or, with `--cloud`, the role file's text), then the brief, with
no trailing newline. It leaves out the lines `start` adds once the session exists: the `AGENT_SIGNATURE` line,
the `LOOP_HEAVY_LOCK` line and the `Work on <title>` wrapper, or the pointer to a brief file. A `claude-cloud`
session reaches Omnigent only through its `omnigent` MCP tools, which the cloud bridge serves over the
claude.ai events API (the VM has no route to the server), so a cloud lead passes this text as
`sys_session_create`'s `message`.

**Top-level leads.** `python3 scripts/omnigent_agent.py start --top-level <claude|codex|AGENT>
<title> <brief-file> <report-path>` starts a lead with no parent session, still filed under
the repo's project: the owner opens it from the sidebar and talks to it, its own children
report to it, and archiving it ends only its own runner. Its brief opens with the lead
preamble: only the owner's own words, quoted with where they were said, approve, the rest
of the brief is a colleague's guidance, the lead asks the owner its own questions on its own
question card rather than in a question file, and it writes its final report to the path. The lead settles no spec and gives no merge go on its own account: an approver's word is recorded as `approve ...`, as the loop's lead.md says. A lead that ends `USER NEEDED` with no question card open asked where the owner may not look: send it back to its card, or put a question that spans projects on a card of your own. How it asks and where
it parks a question is its role's (`--role`; under the engineering loop, `lead.md`). `run --top-level` exits 1, since a lead writes no
question for `run` to return. `start --top-level` subscribes the root of your session's tree to it, so its turn
ends and prompts reach you as messages, and nothing has to keep running on a host for it (#4290). `--direct` starts a
lead the owner drives in its own session: it may prompt, and nobody is subscribed. Once a lead's report is in,
archive it with `reap <session>`.

A cloud session started without `--pr` (`claude-cloud`, a lead or not) keeps its report file
in its VM, which no file API here reaches, so its preamble has it reply with the full report as
its last message, marked: a lead's opens with its ending line (`DONE:`, `USER NEEDED:`,
`STILL WORKING:`, `PARKED:`), a child's with a first line `REPORT`, and a child's question with a
first line `QUESTION`. A turn can end on a progress line ("Committing the fix...") or an unmarked
question, so only a marked last message counts. `wait` writes a marked report to the report path
(on the session's host), a file already there never counting, and a marked question to
`<report>.question`, exiting 3 as for a host child's question; any other turn end gets a nudge to
reply with the marked report. `report <session> <path>` prints a marked report and writes it to
the path, else reads the file as for a host session. A session is a cloud one when its agent's harness is
`acp:claude-cloud` (its record's `agent_name`, else `agent_id`; looked up once per agent), since
the record's own `harness` is the transport, `acp`. A host session keeps the file.

**Placement by needs (#3133, #4040).** A repo declares only what a step needs: `land.needs`, capabilities such as
`env:loop-work` or `net:forge-direct` in `.gatekeeper.yml` (read through `loop_config.py` from origin's base branch),
matched against each Omnigent host's generic `capabilities` (`GET /v1/hosts`; the gatekeeper's policy.md lists the
namespaces). `start` and `run` of a session that may land place it: a lead (`--role .../lead.md`), by the policy's `land.needs`,
or any session given `--needs <capability>...` (which replaces the policy's), so in normal flow `land` is never refused
for placement. Any other child, a verifier or a worker, starts where it would without the policy (#4778), and no
`land.needs` leaves the start as it was. A cloud
agent's route must offer them: the built-in `claude-cloud` route offers `os:linux` and `env:loop-work`, and any other
route (`LOOP_CLOUD_KIND`) nothing, so a cloud agent needing more fails closed. A host session stays on this host when
it offers them; else a lead goes to the host automatic placement may pick (online, not `placement: manual`, without the
`orchestration` capability, offering every need) with the most `memory_available_mb`, named on stderr (a child, which
runs on its parent's runner, is refused naming the hosts to pass to `--top-level --host`). An explicit `--host` is taken
whatever its placement, but one that lacks a need is refused naming it and the hosts that offer it. Where no host
qualifies it fails before any session exists, naming the needs, where they were read and why each host was passed over.
No gatekeeper runs: `match-hosts` is this script's own (#4680). A `start --top-level` in a cloud session without
`--host` goes the same way to the qualifying host with the most `memory_available_mb`, never the bridge's own host;
with none it is refused naming why each host was passed over and `--host`.

`--host <name|id>` starts the lead on another Omnigent host (`GET /v1/hosts` lists them).
It needs `--top-level`, since Omnigent runs a child on its parent's runner. On a host other
than this one, `--workspace` is required, and it and the report are absolute paths on that host, never resolved or checked here; the brief goes inline
in the first message, because its file would be on this host, so a Claude lead may read it as
pasted text and ask for a go-ahead; and the report is written there, so `wait` takes its path
as given and reads it, and its `.question`, through the session's file API on that host; `send` does the same, and deletes an answered question and writes its `.followup` file there. With `--pr <n>` (a cloud worker) the same rule holds: the report is
that host's absolute path, never made here, and `wait --pr <n>` writes the PR comment to
`tmp/loop/<its name>` here, where a report from another host is copied home (#2028).

**Verifiers on another host.** A verifier (a `--role` whose file is `verifier.md`) starts on another host
the same way, `start --top-level --host <name> --pr <n> --role <verifier.md> --workspace <clone>
<report>`, where `<clone>` is an absolute path there holding a clone of the repo and the report
is under its `tmp/loop/`. Its `--pr` names the PR it reviews, not a report channel: it writes its
report file as any child does. It starts on the host `--host` names, whatever that host's `placement`, except an
orchestration host, which takes no verifier. Other sessions holding that clone don't stop it, since it works in a detached
worktree of its own under the clone's `tmp/loop/` and never switches the clone's branch; every
other start keeps the in-use refusal. Each `--file <local>` (a proof log, the previous report) is written beside the
report there through the file API before the brief lands. `wait --verdict` reads the report
there and copies it to `tmp/loop/<name>` here, printing that path for `approvals.py verdict`;
the check that a child left no tracked change is skipped, with a line saying so, since the file
API runs no git and the verifier's worktree is its own.

A verifier `start` (`--role verifier.md`) whose brief has a `- Reviewed head: <sha>` line refuses, before any session exists, a `--workspace` whose HEAD is another commit, naming both and `git -C <ws> checkout --detach <sha>`. On another host the HEAD is read through the file API of a live session on that host; a HEAD that can't be read there or here (no live session, not a checkout) prints one stderr line saying the check was skipped, never a silent pass. With `--pr` the workspace was already moved to the PR's current head, so a mismatch asks for a new brief (`approvals.py brief <pr>`) instead. A brief with no such line, or a `--far` brief (it makes its own worktree), starts as before. A verifier start on another `--host`, or with `--self-worktree`, skips that check and starts in the workspace as it is (a remote main checkout needs no worktree made over SSH beforehand): the brief gets a `Self-worktree (zero-SSH start)` note first, telling the verifier to `git worktree add --detach` a worktree at `Reviewed head:`, run every check there so the main checkout stays clean, and remove it when done. A local start without `--self-worktree` keeps the strict check.
