# local-ci, records, selection and verdict

Read before recording a pass, a verdict or a rerun, or when a record or selection surprises. A section or name cited here without a file is listed in the
index, [verbs.md](../verbs.md).

The policy's `carry_over_main` section, its `ci` and its `batch_queue` are gone (#654): a policy that sets one is refused,
naming it. The keys that drove a gate at land, `land`'s `gate_on`,
`cloud_gate_timeout_seconds` and `host_gate`, do nothing (#1872): a policy that still sets one parses, with one
`ignored:` line on stderr naming it, and the queue verbs are gone.
`local-ci` runs only on a clean checkout at the PR head, and records nothing if the check fails or changes the tree.
In a shallow clone (a cloud session's), before the gate it fetches the base (the PR's, else the default branch) into
`refs/remotes/origin/<base>` and deepens (`git fetch --deepen 50`, up to three times, then `--unshallow`) until `git
merge-base origin/<base> HEAD` answers, so a gate step that diffs against the merge base gets a ref; each step's outcome
is one `local-ci:` line on stderr. A full clone runs nothing new, and no tracked file changes, so the recorded tree is
the same.
The check is the gate: the policy's `checks.full` (default `mise run check:all`), variables it sets in front of
its command included (`GATE_UI_TESTS=0 mise run check:all`), one command run with no shell, so an operator
such as `&&` is refused. It runs with every name the policy's `checks.env` lists
removed from the environment unless the command sets it, so a host's ambient tier never changes what ran and the
command alone says what a pass proves. A pass also leaves a record keyed by tree and command under the git common dir
(`approvals/local-ci/<tree>-<key>.json`: head, tree, command, exit, env, time, host, seconds,
load_1m, swap_used_mb, `head` being the commit it ran on, `env` the variables the command sets, `<key>` a digest of
the command, `seconds` how long it ran (a wait inside `GATEKEEPER_RUN_PREFIX` included), and `load_1m`
and `swap_used_mb` the host's 1-minute load average and swap in use, in MiB, when it started, each null where the host
doesn't say), which every worktree sees and nothing commits. With the policy's `checks.steps` (a list of `name`, `command`, parsed as `gate` is, and `where`: `any`,
or `host`, never run in a cloud session), in place of `gate`, the gate is those steps in order, and each step is a gate
of its own: its pass is recorded, published and reused by its tree and command alone, its record naming it as `step`,
so `local-ci`, `local-ci --record` and `land` run only the steps with no pass on the tree, stop at the first that fails
(a failed step records nothing, so it is never reused), and print one line per step naming the record branch or
commit each reused one passed on. A step may also name `paths`, a list of globs (fnmatch, case and all) of the files
it reads (#963): its pass is then found by its command and its inputs key, a digest of how the step
runs (its command, the variables it sets and its `where`; never another step nor the text of its globs, #5244) and the mode, object id and path of each file under its paths in the tree, held as the record's `inputs` and its
record branch's `Inputs: <key>` line, so any tree with the same key reuses it, from this clone's records or from
origin's record branches of that command, and the step's line says `<step>: reused, inputs unchanged since <tree>`.
The reused pass is published as a record of the head's own tree and commit (#3749), its `Inputs:` line kept and a
`Reused from: tree <tree> on <commit>` line naming where it ran, so a host whose pushes reach origin only as the head
tree's records leaves one `land` counts, whether `local-ci` runs the steps or reuses the whole pass; where origin
already holds a pass on the head's tree, that one is its record and nothing is pushed over it. A
found record counts only when today's `paths` give its own tree the same key, so one whose tree holds other inputs
counts for nothing. A step without `paths`, with an empty list, or whose paths match no file in the tree is keyed by
the tree, as above. An edit to one step, or to its globs that matches the same files, leaves the other keys as they were. A step may set `on_demand: true` (#2295),
for a check too costly to run on every PR (an hours-long run against a paid external system): `local-ci` and
`local-ci --record` skip it, each saying `<step>: skipped, on demand`, `land` reads only the other steps' records, and
the gate's pass never needs it, since a
gate step runs on every PR whose tree has no pass of it. `local-ci --record --step <name>` (repeatable, with
`--record` alone; a name `checks.steps` lacks is refused) runs those steps alone and records, publishes and reuses each
pass as any step's, by its inputs key, so an unchanged input never runs it again; it writes no `gate` status or event,
since it is no pass of the gate, and `gate-record <head> -- <its command>` reads its pass. A step that names `select`
(#3745, #4099) runs that selector from a worktree of the head's merge base first; exit 10 records and publishes a skip
record in place of a run (`<step>: not selected for <head> against <base>`), keyed by the tree, that base and the
setting, which `gate-record`, `local-ci`, `check merge` and `land` count as the step's pass while the key holds; with
neither a pass nor a skip record (for a step not in `select.unkeyed`), `gate-record` asks the selector itself against
that merge base and counts exit 10 as not needed. A cloud session runs no `host` step: `local-ci --record` there runs
the rest, says
which step it left and exits 0, with no head proof and no pass on the whole gate, which `local-ci <pr>` needs
and refuses there. Each step that runs, or the one gate, runs behind the caller's `GATEKEEPER_RUN_PREFIX` when it
is set: a command prefix, split as a shell splits it and never run through one (`nice -n 10`, `systemd-run --user
--scope --`, the resources package's `heavy` queue), so every check `local-ci`, `land`'s `pre_land`, `affected-tests`,
`shards --record` and `mutate.py` run goes as `<prefix> <command>`, each in a call of its own, while lint run outside
the gate (`lint-changed`, pre-commit) stays bare. The gatekeeper never reads what the prefix does: its exit is the
step's, one that can't be split is refused naming the variable, and one that can't be started is refused, the step not
run. The step's own environment carries no `GATEKEEPER_RUN_PREFIX`, so a check nested in it runs behind none. Unset, every
check runs bare, with no wait. Once a check's command exits, its exit code stands: a process it left running has 5
seconds to end, then is named on stderr and killed, whatever `timeouts.run` has left (where the check's output is
piped, as `pre_land`'s is, one holding the pipe is still waited for), so start a service that later
steps need outside the gate. `local-ci --record` makes one on HEAD with no PR. On a checkout with changes `--record` is refused at once, listing the changed files, before any step runs, since such a run could record nothing: commit or remove them (a log or pid file written into the worktree root counts) and run it again.
Unless it already leads its own session, `local-ci` starts itself again in a new one, stdin from /dev/null, and follows
it, exiting with its exit code: a caller killed with its process group (a harness capping a background command) leaves
the check running, and it still records its pass or failure. Beside the records it writes `<head>.log` (its output),
`<head>.pid` (its pid and start time, so a pid the system has given another process reads as gone) and, once it
ends, `<head>.exit` (its exit code), keyed by the commit it started on. A `local-ci` on a head whose run is still going
follows that run instead of starting another (after it, one with other arguments runs its own), and `local-ci --status
<head>` says whether it is running (exit 3), passed (0, only when a pass on the head's tree is recorded) or failed (1,
naming the exit), with the log's path. The run's stderr goes to the same log, so a caller prints the check's stderr and
a refusal (`exited N: nothing recorded`) on its stdout. Stopping the caller, Ctrl-C included, leaves the run going:
`kill -- -<pid>`, with the pid `<head>.pid` holds, stops its process group.
A run that gates a branch also writes its `gate` event (events.md, `refs/loop/gate/<branch>`, the checked-out branch): `waiting` while a step runs, rewritten every minute; `ok` at the end with
`url` the record (with `checks.steps`, the records' directory); `failed` with `url` the detached run's log when there is one,
else empty (a failed step records nothing, and a refusal has no log either). The detaching `local-ci` writes `waiting`
first, before it starts the run, so a wait that follows it never reads the previous head's end, and ends the event itself when the run wrote none (`failed` with the log on a nonzero exit, `ok` with no url on exit 0, as a record on a changed tree); a step left for a host keeps `waiting`. Writing an event never
changes the exit code. The `gate` commit status stays on the PR head: `wait-for --until gate` reads it and the PR
page shows it, and no event reader replaces it yet. `land` publishes none on main, since it runs no gate.
Every pass this clone holds, run or reused, is published one way from every session, host or cloud: pushed to origin
as the ref `refs/loop/gate/<tree>-<command's key>` (the branch `loop-gate/<tree>-<key>` where origin refuses a ref outside `refs/heads/`, as a cloud session's proxy does: the shipped `loop-refs.yml` workflow moves it and deletes the branch while preserving independent-rerun branches, and `check setup` warns when a repo lacks it; every reader reads the ref first, then the branch), on a
commit holding the tree, the commit the pass ran on as its parent, and as its message the line `Tree <tree> on
<commit's first 12>: <command>` (the command's digest, `sha256 <key>`, when it doesn't fit GitHub's 140 characters)
and an `Env:` line, then `Seconds: <n>` (a record pushed before it still counts); `local-ci` says which branch. origin refusing the push (a commit not pushed yet) or unreachable is
said and changes nothing else: the record stays local, and a later `local-ci` publishes it. The pass is then shown as
a commit status on the head, success, context `gate`, description that line, where the token allows; a refused status
is said and is no error, since no decision reads it: anyone who can write a status may type one. A pass is reusable
for a commit when this clone's record for its tree holds exit 0 under today's command, or else when origin holds that
tree's record branch under today's command whose commit says that tree, command and env: a branch in the base repo is
its write access, so one on a PR's fork never counts, and it counts at every risk. A clone that reuses a record writes
the `gate` status it holds on the head, so the PR shows the pass. So any clone reuses a pass from any other, and
adding a name to `local_ci_env` keeps every pass. `local-ci <pr>` reads the PR's head through REST
where GraphQL answers 403, so it runs in a cloud session too. `local-ci <pr>` and `local-ci --record` read it the
same way; the posted comment then says it was reused by tree from the pass recorded on that commit, and when, instead
of running the check again. The host stays
in the record: nothing `approvals.py` posts names it, and posted text writes the home directory `~` (public), since a
public board would show both. The posted comment names the gate's command and the variables it sets (`Env: A=1`, or
`Env: default`).
With the policy's `land.head_proof` (`status: <context>`, `env: [<names>]`), each head proves itself under env values
the lead picks (the PR's acceptance test classes), which the gate's fixed env doesn't. `local-ci --record --head-proof` runs the gate as `--record`
does, but takes each `env` name the caller's environment sets from it instead of clearing it, over the gate line's own
assignment of that name, so the command it records names the value (`GATE_UI_TESTS=LoginAcceptanceTest mise run check:all`). It
publishes the pass as the commit status `<context>` instead of `gate`, described `Tree <tree> on <commit's first 12>:
<name>=<value> ...` for the `env` names it ran with (`default` for none), so the verifier reads the values off the head.
`land` reads it, the one status a decision reads for a pass: a green status of that context on the head commit itself, naming the head's tree,
by the account running this or a writer. A status on an older head never counts, since a status belongs to one commit.
Which tests prove a change is the project's rule (the PR's own acceptance tests); `land` checks only that a head proof exists,
unless `head_proof.test_paths` is set: then the diff and the status must name an end-to-end test ([policy-keys.md](policy-keys.md)).
Narrowed mode: the policy's `checks.changed` (narrowing). Its
command is the whole narrowed check: the project's selector plus its cheap whole-repo lint and type checks, reading the
base from the variable `checks.gate_base` names, else `GATE_BASE`. `affected-tests` runs it against `--base <rev>` (a PR's
base SHA, a push's previous tip), else the merge base with the branch's base. Where it can't tell exactly, it runs
the narrowest set it can still name (#2217): a `<rev>` git can't resolve (all zeros, a new branch) selects against the
merge base, and a policy without `checks.changed` runs the `select` cut, then `mise run check` for a change the cut can't
settle; zero runs only for a change of non-product paths, saying `0 selected: non-product`. With `--base`,
`local-ci --record` runs it against that rev; `check merge` reads no local-ci pass (#1872). A
narrowed pass's command is the variable's assignment, the command, then ` (narrowed)`, which no gate command can hold,
so its record and key never equal a full pass's, and nothing that wants a full pass takes it. `affected-tests
--record` records its pass the same way (local_ci under narrowed_to its base), and `gate-record <head> -- <the narrowed
command>` reads it, its last word `(narrowed)`. Its `gate` status and record branch say `narrowed vs <base>`, and `local-ci --status` says `narrowed against <base>`. A project whose
`checks.steps` hold one step that is not `on_demand` narrows as one without them: the narrowed run stands in for that
step, keyed and read as above, while an `on_demand` step still runs only when named (#4060). One with two or more such
steps keeps its steps everywhere, each narrowing by its `paths`; `affected-tests --record` then records nothing, the
queue's floor reruns every PR's tests, and `check setup` and `check build` say so in one line. Without
`checks.changed`, `check build` says in one line that every gate runs the full check.
Every comment and review `approvals.py` posts is checked first against a local deny list, the file the environment
variable `LOOP_DENY_LIST` names (denied): a line naming a listed term, outside a chat link, refuses the post before any call to GitHub.
`verdict` posts a report in the verifier role's format as one PR review (event COMMENT, since GitHub refuses the others on
one's own PR) on the commit its `Head:` line names, carrying any text after the pass number on its `Verifier:` line
(a qualifier, such as why the verifier shares the author's family) into the review's first line, refusing a report without that line or its
`Verifier: <family>, pass <n>` line or its `Risk:` line, a `### ` heading with a `(<severity>)` it can't read as a finding, or finding
headings that don't add up to the `VERDICT:` counts (any other `### ` heading is a sub-heading and posts nothing), a report
with no `## Criteria` section or an empty one, an `Accepted on evidence: <line> — <proof log>` line naming no proof log,
and any `Accepted on evidence:` line in a report whose `Risk:` is not `low`, naming it, since a manual line on a high-risk
change is probed by hand: one
inline comment per finding, moved to the nearest line of the diff when its
line is outside it and saying so, and in the review's body when its file is outside the diff. The review's body
carries the `## Criteria` section first and each `Accepted on evidence:` line before the closing lines. Recording an
identical verdict (same head, review body and inline findings) again posts no new review or threads (#3101).
`record verdict` refuses a further pass of one family on a head that family already reviewed under another pass number
(#5181): the verifier ran again on unchanged code, so push the fix and verify the new head, or post it anyway with
`record verdict <pr> <report> --force`. Recording the same pass number again rewrites that pass, another family is a
second opinion, and an earlier pass that only waits on the owner's steps (`Not run: <step>, owner action: <what>`)
lets the next one through, none of which needs `--force`.

A verdict belongs to one verifier angle (#5217): the report's `Angle: <name>` line, else `--angle <name>`, else
`functional`; a line and a flag that differ are refused. The review of any other angle is headed `Angle: <name> · Verifier
(<family>), pass <n>`, and its passes, findings and repeats are counted apart, so it never stands in for the functional
verdict, nor the functional one for it. Its `Risk:` line does not rate the PR. `check merge` reads it only where the PR's
level lists it (`risk.levels[].angles`): the newest pass must cover the head (or carry to it, below), be satisfied and
meet `verifier.cross_family`. In its place an approver may waive it on exactly that head: `approve merge <pr> --head <sha>
--waive-angle <name>` (repeatable), a go whose record says `Waives angles: <names>`. A go without the flag waives none, and
a new head needs a new waiver.

The newest verdict also carries to a new head whose patch is the same where no commit-by-commit proof holds, as after a
squash and rebase (`same_patch`). All of these must hold: `git patch-id --verbatim` of the PR's diff against its merge
base is the same for both heads (`--stable`'s id, but whitespace counts, since an indent can change what code does),
and so are each file's modes, status and, for a binary file, new content; every review of the newest pass on the old
head is satisfied with no blocker or major; and the base or `loop.required_checks` names at least one check, all green
on the new head, since a base that requires none proves nothing about the new base. `check merge` and `land` print
``verdict on <old> carried to <head>: `git patch-id` of the PR's diff against <base> is unchanged``. It carries a
verdict only, never the owner's go.

`match-hosts` and `local-ci --place` are no longer the gatekeeper's (#4680): where a run goes is scheduling, not
gating. A call of either exits 1 naming where it went, the agent runner's `match-hosts` and `place-gate`
(the agent runner's SKILL.md).

## The gate's own statuses

The project's approvals workflow posts `check merge`'s exit and first line as `loop:approvals` and `gatekeeper`, but it
runs on its own events, so a proof recorded after a push would leave them saying the proof is missing (#2163). So
`record approval merge` (`--withdraw` too), `record verdict`, `record checks` and `affected-tests --record` end by judging the PR
again and posting the answer, for each of the two the base requires or the head already carries. They post none on a
draft or a closed PR, and leave a status the workflow wrote meanwhile. The judge is the base's code and policy, as for
`check merge`: a checkout whose copy differs writes nothing. A recording verb judges only while one of them is not green.

`land` does the same for each one the base requires right before it merges or queues a PR (#4443). Where GitHub refuses
the write (a cloud session's proxy), it reads them every 10 seconds for up to 2 minutes, since the workflow answers the
proof in that time (#2238), then exits 1 naming the status that is not green. Mergify waits for them itself, so a
hand-over to it waits for nothing.

A verb whose write is refused leaves the refresh to the workflow, which must then start on the proof itself: on
`pull_request_review` for a verdict, and on `issue_comment` (`created`) for a comment on a PR holding a line
`Approved: merge`, or starting `Withdrawn: merge` or `Local check passed`. `record checks --record` posts no comment
otherwise, so it posts that last one, `Head: <sha>` in its fold, only in this case, once per head. Run that job from the default branch, never the PR's
code, and only for a comment whose `author_association` is `OWNER`, `MEMBER` or `COLLABORATOR`: the comment only starts
the check, which reads the proofs again. No verb reruns a finished run of the workflow, since the rerun of a push's run
removes `approved:merge` again.
