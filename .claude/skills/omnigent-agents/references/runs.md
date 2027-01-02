# Runs, reports and finished sessions

Read when a child died, a `run` or `wait` failed, you follow up, or you finish sessions. A section or name cited here without a file is listed in the
index, [SKILL.md](../SKILL.md). A `scripts/` path is relative to this skill's folder.

**A dead child is resumed, not replaced (#3360).** A child that died from a crash or a closed
terminal (`last_task_error` code `required_terminal_exited`, its terminal exited, or its runner
went away) still holds its context, its worktree and its half-done work, the cheapest way to
finish. `run` and `wait` resume their own child once in place: a revive (`retry_session`) and one
continue message, named on stderr, as they continue a stalled cloud child once. A failed revive or
a second crash fails the run, and so does any other failure; the failure line names
`relay --unarchive <session> <message>` with the session's id, the resume to take first (the run
archived it). Every other line that finds a dead or archived child names that resume first, too: a
fresh run is the fallback once the resume fails, and a fresh session is right on its own only for a
failure before the first turn (a cloud setup failure), which holds nothing to resume.

**Follow-ups** (a fix pass, a merge of the base) are a fresh run whose brief points at the earlier
report: after an idle hour the cache is cold, so the report is cheaper than the old
transcript. That is a new pass with a new brief, not a dead child: a child that died before its
report is resumed (above). For a Codex verifier on an unchanged PR head, a fresh pass is refused
while an earlier pass is live or after `SATISFIED: yes` (including `same-family`), and permitted
only once every earlier Codex session on that head is archived, every recorded Codex verdict has a
valid timestamp with the latest ending `SATISFIED: no`, and a newly created (`created_at`) trusted
non-verifier PR comment carrying an explicit evidence marker (`## Evidence`, `Manual:`, `Evidence:`,
or `Proof:`) was posted strictly after every verdict timestamp and strictly after every earlier
completed session's valid `created_at` (failing closed when session timestamps or PR metadata are
missing, invalid, or unreadable). A `run` may reuse the report path: a report already there counts only once
rewritten after the launch. `start` refuses one, since the `wait` after it has no launch
time to compare.

`start` and `wait <session> <report>` are the two halves, for a start whose wait runs
elsewhere.

**Cold start.** `start` (after waiting up to `COLD_START_SECONDS`, 20 s, for a first turn), `wait` and
`run` print on stderr `cold start: <n|unknown> s to first turn`: the seconds from the session record's
`created_at` (set by the create call) to the `created_at` of its first assistant item (a message or
tool call of the assistant), read from the session's oldest items so a long session still times it.
A time the API does not give, or a session with no turn yet, prints
`unknown`, never 0; `wait` prints it again once the turn exists. The lead's log keeps the line.

**A child that leaves its tree dirty fails the wait.** When a child on this host reports, `run`
and `wait` fail, naming each path, while its workspace has a tracked change (`git status
--porcelain --untracked-files=no`, with each file's content hash, so a further edit to a file
already changed shows) that was not there when `run` started it or `send` sent it its
follow-up; a standalone `wait` has no start listing, so any tracked change counts. The failure
says the change may be another edit in that tree since the child started, a lead's own in a
shared worktree among them. Untracked files (a verifier's
repros, gate staging) don't count, nor does a cloud child (`--pr`) or one on another host,
whose report says whether its tree was clean.

**A failed `run` or `wait` is not a failed child.** Its exit 1 can be the launcher's own
failure (a timeout on a loaded server, a killed background command) while the child works
on. A `run` that ends without a report, or a `start` whose launch fails, failed or stopped by
SIGTERM, SIGINT or SIGHUP, writes `FAILED: <code>: <message>` to the report path when no report is
there: one the child wrote, or an earlier pass's that a fix pass reuses the path of, stays, and
a later launch's line replaces an earlier one's (`<code>` is
the child's state and its `last_task_error` code, else `interrupted`, `timeout`, `blocked` or
`not-started`), so a wait on that file wakes (a wait on a reused path, on status); `wait`, `send` and `start` never
take that line as a report. Read the child's status first (the session id is the first line `run` printed, else
its title under your session's children); while it is running, or idle with its report
still to come, re-attach with `wait <session> <report>`, adding `--verdict` for a verifier
so a report written in stages does not end it early. `wait` has no launch time, so on a
path a pass before already wrote it returns that report at once: check the report's time
against the run's start before taking it. Start a second only for a child that failed or
is gone: two children on one item write the same branch.
An HTTP failure names the server's reason after its status (`HTTP 400 Bad Request: <message>`),
from at most 2 KB of the body read within 2 s, so a 400 tells a bad brief from a refusal.

What the script guards against, so do not hand-roll it with `sys_session_*`:

- A child created with a queued first message can stay idle for good (history holds only
  a `resource_event`, later sends don't reach it). The script creates the session empty,
  then sends.
- A send answers `queued`/`launching` even when the brief never arrives. The script
  counts a start only once that one line is a user message in the history, and otherwise
  abandons the session and retries once with a fresh one, titled `<title>-r<n>`.
  Before abandoning it, it polls one more `HTTP_SECONDS` (a slow server takes a POST that timed out client-side later, so at the deadline the brief is often neither an item nor pending yet) and keeps the session if the brief, or any item other than `resource_event` and `error`, shows up; one still empty after that is abandoned. While the brief sits in the session's pending inputs the grace restarts, so a pending brief holds the session. `start`'s `--confirm-seconds` defaults to 300 s (`send`'s stays 60): a busy host can take that long to show the brief.
  A signal (a caller's `timeout`) while it confirms leaves the session unarchived, since the
  brief may be in: it prints the session id on stdout and exits with the signal's code, and
  `status <sid>` says whether to wait on that session or start another.
- Omnigent refuses (409) a title an earlier child of the same parent holds, archived or
  not, such as a rerun `s120-verifier-p1`. The create then tries the next free
  `<title>-r<n>`, the same sequence the retry above uses, and prints the title it used. A create that fails (a timeout
  on a loaded server) may still have made the session, so the script looks for its title
  among the parent's children made since, and briefs that one instead of a second.
- A second `run` or `start` of a brief a live child of the same parent already holds (titled
  `<title>` or `<title>-r<n>`, and the one the last start for that report briefed with the
  same text, as `<report>.held` records) attaches to that child instead of starting another: one pass is paid for once. A
  failed or archived child doesn't count; one that already wrote the report since it was made
  is refused with the report's path, to read rather than wait on.
- A loaded or restarting server times out reads, drops TLS connections (an SSL EOF), refuses
  them or answers 502/503/504 while the child works on. Every `GET` is retried on those, with
  backoff over about two minutes; a `POST` never is, since it may have taken effect.
- A child that reads its brief as pasted text asks for a go-ahead, so the brief is a file
  and the message is one line. One that runs a command in the background ends its turn
  "waiting" and never reports; the preamble covers that, and the first turn that ends
  without a report or a question gets one nudge to poll its detached runs and write the
  report (a cloud child's says its background run may not have outlived the turn: check whether
  it posted its result, restart it only if not, and keep the turn open until it ends, #1002). `wait` fails when a second turn ends without a report, or after `--timeout` (default 3h), so the lead still wakes. A
  prompt holding the child's input (one a setting didn't turn into a denial, such as from an Omnigent that drops the flag) is
  declined, with a reason the child reads as its denial (nobody answers an unattended session's prompts), and `wait`
  says so on stderr and goes on. It fails only on a prompt whose decline is refused, or one still pending after its decline.

**Children are your sub-agents.** Run from an Omnigent session, the script creates each
child under that runner's primary session (the lead), so the owner's sidebar shows
only leads. When a child's turn ends, Omnigent wakes you with "sub-agent …
finished … Call sys_read_inbox". Don't read the inbox; end your turn. The background
command's exit carries the result, with its checks. A child no `run`, `send` or `wait` is
waiting on (its command died, or it was started elsewhere) still wakes only that untitled
notice. To hear of it once more, subscribe to it (Subscribing to sessions, below) or keep
`watch --children "$OMNIGENT_RUNNER_PRIMARY_SESSION_ID"` running in the background.

**Finished sessions.** `run` and `wait` finish the session whose report or verdict they
return, unless given `--keep` or, with `--pr`, not given `--no-keep` (Cloud workers: a kept
worker is finished by `reap`, below); a session that asked a question stays, since
the answer goes to it. Finishing ends the session's agent process and keeps its transcript.
It archives the session, a sub-agent too: Omnigent leaves the runner it shares with its parent up, on a build with
kzarzycki/omnigent 4dd0af32; an older build stops that runner and the parent with it.
`python3 scripts/omnigent_agent.py reap [<session>...] [--children <parent>]` finishes each
session that is done (not running, no prompt or input waiting), printing `archived` for
each and `already archived` for one finished before, and prints which it kept. It keeps an idle `--pr` worker, `--force` included, until its PR is merged or closed, saying why: `start --pr`
labels the session `omni.pr=<owner>/<name>#<n>` (a start whose label fails archives the session and fails), and
`reap` looks the PR up in that repository, never the caller's checkout; a PR it can't read keeps the worker. A verifier
started with `--pr` carries the same label, so its spend groups by PR, but neither `reap` nor `reap --merged` holds or finds one
on it: a verifier ends with its verdict. A lead's own `omni.pr` label may list several PRs, comma-joined: `python3 scripts/omnigent_agent.py own-pr <owner>/<name>#<n> [--session <id>]` adds them, in one write, to this session's (or the named one's), once, so a lead that lands a second PR or takes one over labels itself. `reap` holds a labelled session until every PR it lists is merged or closed. `own-pr` checks the ref's format only, with no GitHub call per ref, so a mistyped PR number keeps the session held by `reap` until the label is fixed. A helper started before its PR existed gets the label once the PR is known: `send --pr` adds it to a worker or verifier it reaches, and the `gh-quota` skill's gh shim adds a PR its session creates with `gh pr create`; a cloud session, whose VM can't reach the server, calls `sys_session_link_pr` with the PR's URL. A verifier's `start` or `run` with no `--pr` is refused when its title or report name names a PR or its brief asks for a PR's review, since a verifier with no label can't be tied to its PR's end; one that reviews something else (a spec, a local diff) needs none. A
verdict does not release a worker, since the landing gate alone judges a verdict. `reap --merged [--pr <n>]` also
finishes every live `--pr` worker whose PR is merged or closed, leaving an open PR's: the lead runs it after its merge, since `land` starts no Omnigent command (#4682). A finish that fails is printed and the rest still run, and
`reap` then exits 1. It cannot tell an idle child whose report is still
to come from a finished one, so a child whose `run` died is re-attached with `wait` (above),
which finishes it on return, never reaped. Run `reap --children
"$OMNIGENT_RUNNER_PRIMARY_SESSION_ID"` only once every child's report is in or the child is
given up, as the last step before your own report. Never `DELETE` a session: it erases the
transcript. A verifier session carries `omni.head=<sha>`, the PR head it was started on; `start` refuses a Codex verifier when any earlier verifier session of that repo, PR and head exists (running, finished or archived, not a failed one, nor an archived one whose history shows it never got its brief, #4778), linking the first session and naming the harness it ran, and a start that loses a same-second race to it is abandoned (#2987). `start` refuses a second worker or verifier of a PR while one with the same `omni.role` and `omni.pr` runs, naming it,
since a twin repeats the first's whole run on the same head; `reap --force <that session>` stops and finishes the running
one, its open PR included, and the start then goes on. An idle kept `--pr` worker is no twin: `start --pr` replaces it.

Archiving also refuses a session that would orphan work (#5039): `kept (open work with no handover: draft PR <owner>/<name>#<n>, claim on <owner>/<name>#<m>; …)`. It holds a draft PR whose `Owner:` record names it (with no record: whose body links it or its `omni.pr` label lists it) and an open issue whose standing `Assigned:` or `Handover:` record names it, read from the repositories of its label and its workspace. Hand each over (`loop.py claim <issue> --takeover` from the new session, an `Owner:` record naming it on the PR) or release it, then reap again; `reap --force <session>` archives a lead whatever it holds. A lead whose records can't be read is kept, saying why. A worker, a verifier and a sub-agent that is no lead are not checked, since their starter holds the work.
