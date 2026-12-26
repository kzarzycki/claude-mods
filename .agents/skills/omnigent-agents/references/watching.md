# Waiting, watching and reading sessions

Read when waiting on a run, PR, condition or session, or reading a session or report. A section or name cited here without a file is listed in the
index, [SKILL.md](../SKILL.md). A `scripts/` path is relative to this skill's folder.

**Waiting on a run or a PR.** `python3 scripts/omnigent_agent.py wait-for --log <log> [--pid
<n|file>]`, `--pid <n|file>` or `--pr N [--until checks|merged|closed|gate|verdict]` blocks up to `--budget`
seconds (default 570, under a 10-minute tool call; pass the run's expected length only where a finished background call wakes the session (a host's Claude Code or Codex), so it wakes you once, never a loop of short calls; a claude-cloud session is not woken by a finished background task, so it waits in the foreground, each call under 10 minutes, and never ends a turn on one), printing nothing until it ends: on the log's
`loop-exit <pid> <n>` line with that code, the line before it and, on red, the last 30 lines (with `--pid`,
only a `loop-exit <pid> <n>` line for that pid after its `run <pid>` line counts while it lives, so a command
printing `exit 0` never ends the wait early; once the pid is gone, a final bare `exit <n>` line still counts for logs from the old recipe; a log alone is trusted as
the caller's run); on the pid gone; on the PR's condition settled (red checks named, exit 1; `gate`: the current head's newest signal, a record branch (its commit's date) or `gate` status, exit 1 on a failure one; `verdict`: a report naming the head with its `SATISFIED:` line, exit 1 for `no` or a later `## Verifier question`, its URL printed; both through REST alone, and `--since <ISO time>` ignores a signal older than it, for a run restarted on the same head); else `still running`, exit 6 (a run that itself
exits 6 prints `exit 6`, and that is its end).
It needs no session, so it serves every backend. Its `--notify` runs `$LOOP_NOTIFY <outcome>`
once the run ends, as a merge queue tells a lane, so a detached run's wrapper ends with
`omnigent_agent.py wait-for --log <log> --notify` and the session that set `LOOP_NOTIFY="python3
<this skill>/scripts/omnigent_agent.py relay --from gate <its session id>"` gets one message
when it ends; unset, the line goes to the session the command runs in (`OMNIGENT_SESSION_ID`, or
`OMNIGENT_TERMINAL_LAUNCH_SESSION_ID` in a Claude pane), which a detached run's on-exit hook inherits, and
outside a session nothing is sent (#3872). `run`, `send` and `wait`, which can wait hours on a child,
take the same `--notify`: once they end, however they end, `$LOOP_NOTIFY` gets one line, `exit <code>:`
and the report path, or the failure's first line.

In a `code-mode` session, as in a claude-cloud one, a finished background shell does not re-invoke the session, so `wait-for` tells `$LOOP_NOTIFY` (or, unset, the session itself) at its end even without `--notify` (#3453).

**One wake per child.** Omnigent wakes a session when a child's turn ends in two cases: the child is
a sub-agent of that session (always, and no field turns it off), or that session subscribes to it
(`start --top-level` subscribes the root of its starter's tree; any other `start` or `run` subscribes
its caller unless the caller is already the parent; `--no-subscribe` skips either). `$LOOP_NOTIFY` names the session
that ran the command, so a `run`, `send` or `wait` with `--notify` skips its line only when that
very session is the one Omnigent tells and the command ends on the child's own turn end (exit 0,
report in); it says `not telling $LOOP_NOTIFY` on stderr. Every other ending (a timeout, a send
that never lands, a crash, a signal) sends the line, since Omnigent says nothing of it, and so does
a child that tells another session (a sub-agent of your primary session while you are its own
sub-agent, a subscription held by your root). Without `--notify` the command's exit is a second
wake beside Omnigent's notice. Don't poll or `watch` a child for the wake you were not given.

**Waiting on a condition.** `python3 scripts/omnigent_agent.py wait-until --every <s> --limit
<s> -- <cmd>` runs `<cmd>` (no shell unless it is one) every `--every` seconds, at most 60 so
each sleep stays short of any tool timeout, and exits 0 once it exits 0, or 6 once `--limit`
passes; keep a call's `--limit` under the harness's tool timeout, so the call returns rather
than being cut off, and call it again while the budget lasts. It refuses a command that reads one PR through gh
(`gh pr view|checks|status`, `gh api .../pulls/<n>`) with exit 2: `wait-for --pr <n>` reads the
PR through ETags, which cost no quota while it doesn't move.

**Reading a session.** `python3 scripts/omnigent_agent.py status <session>...` prints, per
session, its state (`turn ended`, its running status, `blocked on a prompt: <what it asks>`,
`failed: <error>`, `archived`), how many inputs wait queued, and its last assistant message (`(none)` before its first, never
the brief or an injected reminder): one call
for what a subscription notice names, in place of session info plus history. It is a
snapshot: a native Claude session reads idle while quiet mid-turn, so an idle look reads as
`turn ended`, which a notice has already confirmed. A session Omnigent reports running whose only
live background tasks are `monitor`s (a published Artifact's live updates), its last item a
finished reply at least 30 s old (a running turn persists its narration just before the tool
call that follows), reads `turn ended` here; a shell task keeps it
running. A tool call is persisted only once it returns, so a foreground one past 30 s reads so
too; `wait` and `reap` therefore keep the server's `running`, since there a misread would end
a wait or archive a working session.

**Reading a report.** `python3 scripts/omnigent_agent.py report <session> <path>` prints a
file of a session's workspace through Omnigent's file API, from any host, so a lead's report on
another host costs no session. An absolute path is read on the session's host, a relative one in
its workspace. A directory prints its entries one per line.
Exit 4 is a missing file (a report not yet written), 1 an offline host or any other HTTP status.

**Watching sessions.** `python3 scripts/omnigent_agent.py watch [<session>...] [--children <parent>]`,
run as a background command, exits 0 as soon as one of them ends a turn (an end that has
held for 30s, since a native Claude session reads idle while quiet mid-turn), blocks on an
approval prompt or fails, printing for each the id, title, `turn ended`,
`blocked on a prompt: <the tool call>` or `failed: <error>`, and its last assistant message. A top-level
session tells no parent when its turn ends or it blocks, and the UI's "Completed" reaches
no agent, so a session that follows one without a subscription (below) learns it this way. Handle what it printed, then start `watch` again. States a session is already in when `watch` starts are not news,
except a prompt, which is reported at once; exit 1 after `--timeout` (default 3h). It polls
every few seconds; the session stream pushes the same changes faster but per session and
without replay, which a wake does not need. A watched prompt waits for its answer: a
person's in the UI, or `approve` (Approving a prompt).

**Subscribing to sessions.** A session subscribes to another (Omnigent's
`sys_session_subscribe` tool, or `POST /v1/sessions/<subscriber>/subscriptions` with
`{"session_id": <target>}`) to have Omnigent post `[System: session <title> (<id>) ended its
turn (completed|cancelled|failed). Read it with sys_session_get_history.]` or `[System: session
<title> (<id>) is waiting on a prompt. Read it with sys_session_get_info.]` into it, once per
turn or prompt, reviving the subscriber's runner when it was reaped. A notice carries no text
of the target's, so read what it names. It is how a top-level lead's starter hears it, since
only a sub-agent's parent is told; `start --top-level` subscribes the root of its session's tree, its lead
(`not subscribed` on stderr when the subscribe fails: a server without subscriptions answers
404, a cycle or the 1,000-per-session cap 409, and a shell that does not name its session
(`OMNIGENT_SESSION_ID`, `OMNIGENT_TERMINAL_LAUNCH_SESSION_ID` or
`OMNIGENT_RUNNER_PRIMARY_SESSION_ID`; a native Codex one names none before Omnigent 567625d35)
subscribes nobody;
follow that lead with `watch`). A session made with `sys_session_create` is subscribed in the same call by
`subscribe: true`, which misses no early end. `quiet_seconds` (300, say) holds a completed turn's notice until the
session and its sub-agents have stopped, while a failure, a prompt and a line opening `DONE`, `USER NEEDED` or
`PARKED` are told at once: use it where you follow many leads, since each notice is a full-context turn. Archiving or
deleting either side drops the subscription.

**Waiting on a PR or a time.** Omnigent's server watches both, so the wake outlives your turn, your runner and a server
restart, and no daemon of ours polls (#4290):

- `sys_pr_watch(pr_url, events)` tells you, after your turn, when a PR settles its checks (`checks_settled`), gains a
  label (`label_added`, with `label: "loop:dequeued"` for a merge queue's eviction), gets a review
  (`review_submitted`), merges (`merged`) or closes (`closed`). The PR must be linked to your session first
  (`sys_session_link_pr(url)`), else the watch is refused with a 403. Watching again replaces the events; `sys_pr_watches`
  lists them and `sys_pr_unwatch` ends one, which a merge or close does by itself.
- `sys_reminder_set(at | delay_seconds, message)` starts a turn in a top-level session on a connected host at a time 15
  minutes to 90 days away. A sub-agent has none: it waits in its turn, or its parent holds the time.
- `sys_session_message(..., delivery="queue_on_idle")` reaches another session at the end of its turn, never in it.

A session that ends `STILL WORKING` with none of these armed, no child of its own and no open card is woken by nobody.
