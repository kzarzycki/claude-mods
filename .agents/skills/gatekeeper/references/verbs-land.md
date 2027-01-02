# land

Read before landing, or when `land` or `check merge` refuses on the queue, `pre_land` or `needs`. A section or name cited here without a file is listed in the
index, [verbs.md](../verbs.md).

`land [<pr>... [--only|--all]]` is the one way an agent merges. With PR numbers, it defaults to landing only those named PRs (same as `--only`); with no PR numbers (or with `--all`), it lands every landable PR into one base, the first named PR's or else the
repository's default branch, through one of three merge queues, picked by the base's rules (`required_checks`) and the
policy: the GitHub merge queue where the rules carry a `merge_queue` rule, else the Mergify queue where the policy's
`land.queue` is `mergify` (below), else the local merge queue, the path for a project without a queue (held_by).
`land.queue: github` records the project's choice of GitHub's queue: it changes nothing where the rules carry the
`merge_queue` rule, and is refused (exit 1) where they carry none, since `land` would then merge each PR itself while
the policy says a queue does. All take the
same candidates (step 2). A queue gates each group it merges in CI (GitHub's `merge_group` run, Mergify's batch
check); the local merge queue runs no gate at all: a PR merges on the verifier's record on its head, with the checks
the base requires green there, and nothing reruns at land (#1872). Since no queue run tests that merge, a head with no
record on origin of its `checks.changed` run against its merge base (`gate-record <head> -- <the narrowed
command>` exit 1; the gate's record where the project has no narrowed run) is not landed, and `land` says which record
is missing and that `affected-tests --record` (else `local-ci --record`) on that head makes it, or, with `checks.changed`, that the project's CI `affected` job passing on that exact head stands in for it (`land.ci_affected`; head_recorded, R6; not for a PR that changes the workflow file, the gatekeeper scripts, a `select.build_inputs` file or a file `checks.changed` names: CI ran its own copy, ci_judged_by_pr); a
break-glass PR, which the owner merges, is not held. One `land` runs one of them, never a mix. The local
merge queue lands its candidates as one batch:
1. It takes the landing lock, the branch `loop-landing/<base>` on `origin`, which only moves forward, so a host whose
pushes may only create or fast-forward a branch under `refs/heads/` (a cloud session's) takes and releases it too. Its
tip says the state: each lock commit holds the empty tree, its title says `landing lock: held` or `landing lock: free`
with `[skip ci]` (so a project whose workflows run on every branch push starts none), its body the pid, the PR
it lands (`land <pr>`'s, none for a bare `land`) and a random value (so two lands in the same second never make the same
commit), and its commit date is its age. A land pushes a `held` child of a `free` tip (or the first lock commit, with no
parent, where the branch is missing), leased on that tip with `--force-with-lease`, so of two lands from one tip one
wins. Once its batch is merged locally, before its first merge on GitHub, it moves the lock to a `held` child of its own naming the
batch's last PR, leased on its own, so a lock taken by another land meanwhile stops it, merging nothing (exit 1). A
`held` tip is another land's: exit 3, naming its holder and age. One naming a PR that GitHub reports merged, with its
merge commit in origin's base, is released, left by a land that died after its merges: it is broken and taken in the
same push, a `held` child of it. One naming no PR (a bare `land` before its merges, or a lock written before #901), an
open one, or one GitHub can't read now waits; one older than 2 hours is stale, left by a land that died before its
merges, and is broken the same way. The lock is released at the end whatever happened, a SIGTERM or SIGHUP included (exit 128
plus the signal), by pushing a `free` child of ours leased on it, so a stale one broken and taken by another land stays
theirs; SIGKILL leaves it to be broken as stale. No push deletes a ref or rewrites one, so the branch's history only
grows. While the previous version's lock `refs/loop/landing` is on `origin` (read, never written), `land` waits on it
(exit 3), so a host still on that version and this one never land at once; one older than 2 hours is stale, passed
over and left in place. The base is fetched once the lock is taken, so the batch starts from the base as it is then.
2. The candidates, oldest PR first, are every open PR into the base from this repository, not a draft, that holds every
proof of `check merge` but its CI wait, is not outside the loop (`required`, below), has the owner's go where it is high
risk, and has the checks the base requires on GitHub (`required_checks`, but `loop:approvals`, which is check merge's
own output) green on its head. With the policy's `land.head_proof`, the head also carries its head proof (below), else it is no candidate and `land`
names the command that records it. `land <pr>` on a draft marks it ready, never on a missing proof, since ready starts CI, and does so before it
waits for the lock, so the holder's next batch includes it; while the checks that starts are required, it waits (exit 3).
`land` takes several PRs: each named draft is marked ready the same way, and by default only the named PRs are candidates (leaving every other PR untouched: not marked ready, commented on, evicted or merged). `--only` is accepted for backward compatibility (and without a PR exits 2); pass `--all` (or omit PR numbers) to batch-land every landable PR into the base (`--only` and `--all` together exit 2).
The check of each PR (`landable`) writes nothing to GitHub: `land`'s own path marks a ready draft ready and adds `risk:high`, so a probe that only reads never readies a draft.
Each candidate needs a pass record on its own head, the one `affected-tests --record` writes (else `local-ci
--record`, where the project has no narrowed run), or a combined run's (below). A head with neither is left out.

**Combined runs** (`batch-run <pr>...`, local queue only): one run proves several waiting PRs that land together, so
they cost about what one PR holding the same changes would. It merges the heads onto the base's tip in number order,
in a throwaway worktree, leaving out by name one that conflicts; it selects steps and affected tests once from that
commit and runs each once, then pushes the pass records as usual plus, per member head, a ref
`refs/loop/batch/<head>-<commit>` (branch `loop-batch/...` where the ref is refused) naming the combined commit, whose
merge commits name the members. A red run pushes nothing and runs the two halves separately, down to single PRs; a
machine fault (`checks.not_ready_exit`) ends it. A green, complete run deletes each member head's refs to earlier
combined commits, which it replaced, where origin lets it. `land` judges the newest combined commit of a head first,
stops at the first that holds, and judges each commit's records once per invocation, so under `--wait` a record pushed
later for a commit already judged counts from the next `land`. It exits 0 when every named PR is recorded, else 1. A step left for
a host leaves the run incomplete: run it there with the same PRs while the base's tip is the same, since the combined
commit is built the same way and its recorded passes are reused. `land` takes a combined record only when every
member lands in the same `land` at the recorded head, or is on the base already, and names the missing or moved PR
otherwise; a PR dropped from the batch (a refused proof, `pre_land`, a conflict) drops those that relied on it. A moved
base is treated as for a head's own record. It runs no acceptance test, verdict or `land.head_proof`, which stay per PR.
In a shallow clone, `batch-run` first deepens (as `local-ci` does, verbs-records.md) until the base's tip and every member
head have a merge base with each other, so a PR forked further back than the clone's depth still merges.

A named PR that is no candidate (or is closed, or targets another base than the first's) is left out and says why, and the rest still land: a missing proof exits 1,
a wait for the owner or a pending required check 3, a red required check 1; with several PRs named the exit is the worst of them, 1 over 3 over 0.
A named PR missing a required check, or a named draft, that GitHub reports conflicting exits 1 with the fix, `merge
origin/<base> in` (a draft is not marked ready first), since GitHub runs no workflow on a conflicting PR, so the check
would never come.
3. With the policy's `land.batch_wait_seconds` set (a whole number, default 0: no wait), and before the worktree below,
it waits up to that long while another open PR into the same base is held by nothing but its required checks still
running (its proofs and any owner go already hold: a red check, a draft, a proof gap or an owner wait never counts),
polling every QUEUE_POLL seconds; each such PR that turns landable joins the batch. It stops
when none is pending or the time is up, so a lone PR lands at once; when restricted to named PRs (the default for `land <pr>...`, or `--only`) it never reads or waits
on other PRs. It prints the wait and who joined, and the `Landed` comment's `Batch:` line adds `(waited N s, joined:
...)`. The key is optional in `land`, which asks for signing keys only where `signed_squash_to` is set.
   In a temporary worktree of `origin/<base>` under the git common dir, removed after, it first runs the policy's
`land.pre_land`, where set, for each candidate: a command parsed as `gate` is, run there at the base's tip with `LAND_HEAD`
(the PR's head) and `LAND_BASE` (that tip) set, so the base's tree holds the check and a PR never changes what judges
it. A non-zero exit leaves that PR out of this batch, printing the check's last lines on every land, with a comment,
once per head, holding its output; it is not red, so it is neither evicted nor turned back to draft. Then it merges each candidate's head
(`git merge --no-ff`). A PR that conflicts is skipped, with a comment, once per head, saying it conflicts with the base
plus the PRs merged before it, so it needs the base merged in. No gate runs on the result: no `checks.full` or
`checks.steps` command, no reuse of a recorded pass, no re-run of a red one.
From a clone with no working tree (no index: a `--no-checkout` launch dir), where every command reads the policy files
from origin's default branch (policy_ref), step 3 makes no worktree: the heads merge in objects (`git merge-tree
--write-tree`), and `land` refuses a `pre_land` it has no checkout to run in.
   `check merge` runs the same `pre_land` the same way (one function, pre_land_run), in a temporary worktree of the
base's tip, once nothing else holds the merge, so it never calls clear a PR `land` would leave out: a refusal prints
`PR #<n>: `<cmd>` refuses it against <base> at <tip>, exiting <code>: land leaves it out` with its output's last
lines and exits WAITING, not 1, since land keeps the PR ready; it posts no comment. While something else holds the
merge it prints `PR #<n>: pre_land not run: `<cmd>`; land will still run it once nothing else holds the merge, and may refuse the PR then`, and from a
clone with no working tree, where land refuses a `pre_land`, a `pre_land not run` line saying so, exiting WAITING.
4. It merges each PR through GitHub in that order, pinned to its head (`gh pr merge --squash
--match-head-commit`), with the body the repo's squash default writes. A merge GitHub refuses, or leaves unmerged
(a merge queue the base's rules don't name, such as classic branch protection's, only queues it, to merge later on a
tree no land saw), stops there: that PR and those after it wait for the next land. Then it deletes the record
branches no head needs: those of the heads it landed, and those over a day old whose tree is no open PR's head (a head
replaced or never landed; the day spares a record pushed before its PR opened). A refused delete is said and never
fails the landing. No gate runs on the base's new tip either: the nightly's full run is what catches a break the
merged trees make. Each PR landed gets one comment, `Landed`, then `Base:` the new tip, `Tree:` the tree it landed
(the base with it and the PRs before it merged), `Gate: none at land, on the verifier's record of the head`, and
`Batch:` the PRs landed together. Each PR it merged gets its `ok` `land` event (events.md); land starts no agent
runner command: the agent runner's supervisor reads that event and finishes the PR's kept `--pr` workers (#4682).
Exit 0 when the named PR merged (on a GitHub-queue base, also once it is enqueued or queued), or with no PR named when nothing landable failed; 1 for a refusal, a conflict, an
eviction (a queue's) or a merge GitHub refused; 3 while it waits; 143 or 129 when stopped by SIGTERM or SIGHUP.
`land --wait` runs it again while it waits on the lock or on CI, printing each new state once, for up to its ceiling,
derived from the policy's `timeouts.run` (the queue's checks timeout) plus a margin of one more run, for the batch
ahead of the PR or the one retry of a red batch: 2 hours with nothing set, 8 hours with `run: 4h` (`gatekeeper.py
timeouts` prints it; a `land.wait` duration such as `4h30m`, deprecated, still overrides it), then exits 3, leaving the PR's event `waiting` where a queue
or its checks still move it, else `needs-owner`; a wait for the owner ends it at once, since only the owner clears it. Between two runs it reads every 30
seconds only what it waits on, at no API quota: a held lock with one `git ls-remote` (running again once the lock moves
past its holder's heartbeat, or has not moved for 15 minutes), a named PR's CI with one ls-remote of the base and the
heads and an ETag read of each head's checks, which GitHub answers 304 for free while nothing changed (#1915).
Each named PR's branch carries the `land` event (events.md): `waiting` rewritten at each poll of `--wait`, `ok` once it
merged (its refs cleared EVENT_GRACE seconds later, so a `wait land <branch>` finds the end), `failed` when evicted (its
`url` the log comment), `needs-owner` at the owner's go or at the ceiling while nothing moves the PR. A write that fails changes no exit code.
The GitHub merge queue takes no landing lock (GitHub orders the entries, and two lands enqueueing one PR change
nothing), builds no local batch, runs no local gate, publishes no pass. Its record branches are swept all the same: `landing()` ends every land, this path included, with `drop_records` (#1869, #2692). Once it has fetched
the base (the base-drift refusal below), each of step 2's candidates, oldest PR first, goes in with GraphQL
`enqueuePullRequest`, `expectedHeadOid` the head the proofs judged, and GitHub drops an entry whose head moves, so no
proof outlives a push. Where GraphQL answers 403 it goes in with auto-merge on (REST `ccr/auto_merge`, the queue's
merge method and that head), and the PR is read again: a head other than the judged one has auto-merge taken off
and is refused (exit 1), naming both heads, and the other candidates still go in. A PR already queued is left alone, unless its entry is in `AWAITING_CHECKS` with no check suite
on its group's commit 10 minutes after that commit was made (GitHub lost its `merge_group` event): then it is dequeued
and enqueued again. Else
the queue's last removal of the head decides: the PR's `RemovedFromMergeQueueEvent`s since its head was pushed and since
it last went ready, so a PR evicted and marked ready again counts anew. `merged`: nothing to do (exit 0), since GitHub reports
the merge a moment after the removal. A PR GitHub reports conflicting: step 3's conflict comment, once per head, and not
enqueued (exit 1). A `merge_conflict` removal holds only that long, since the queue tests an entry on the entries ahead
of it, so the conflict may have been with one of them: while GitHub works the PR's mergeability out again after the
base moved, land exits 3 at once (`GitHub is still working out whether PR #<n> conflicts`), and a later land, once GitHub
reports it mergeable, enqueues it again. `failed_checks`: first the checks the base requires are read on its tip; one red there stops
the land (exit 1, `<base> itself is red`), counting nothing and evicting nobody. Then each such removal is placed on
the base commit its group was built on (the merge base of the base and the group's commit): a required check that
failed there (`FAILURE`, `TIMED_OUT`, `STARTUP_FAILURE` or `ERROR`; a run cancelled, stale or awaiting approval failed
nothing, and the queue's own run on that commit went green) makes it the base's fault, so it never counts and gets no comment, and the PR is enqueued again; still running,
nothing counts yet (exit 3, `<base>'s checks on <sha> are still running`). Of the removals that count, the head's first
gets a `Red in the merge queue` comment naming the check that failed on the queue's commit, its run and
its failed job log's last 30 lines, and is enqueued again; its second turns the PR back to draft with the same, as
Mergify's queue evicts (`Evicted from the merge queue`, exit 1). A `failed_checks` removal whose required checks on the
group's commit failed only by timing out (`TIMED_OUT`) counts for nothing, as any other removal (`checks_timed_out`,
`manual`) does, and the PR is enqueued again: a timeout is no test's failure (#2228), until the head's second one (a removal of either kind): that PR stays out of
the queue, `land` printing one line that names `timeouts.run` and its length and exiting 3 as a wait on a person (raise
the budget or shard the suite), and a Mergify dequeue its check run calls a timeout does the same on its second at one
head, from the `Timed out in the merge queue` records land comments (#2308). Either queue's stop lifts with a new
head, a ready-again (as its reds' count does) or a changed `timeouts.run`, which the `Timed out twice in the merge
queue` record each leaves at the head names (`Run:`). Mergify records its first timeout too, so a budget raised between
the two makes the next a fresh first; the GitHub queue records only its stop, so both timeouts count. The count lives in GitHub's timeline, so any land applies it and `land` keeps no
state. A PR enqueued or already queued exits 0, naming its queue position and head, and `land` ends. With `--wait`, a PR this
land enqueues is the same (#1287: it sleeps and reads nothing after the enqueue), but a PR already in a GitHub queue when
the wait began is waited on until it merges (exit 0) or leaves the queue, whose removal that round then reads (#4335),
polling its state and queue entry each QUEUE_WATCH seconds (60). Under `land.queue: mergify` `land <pr> --wait` waits on until
Mergify merges it or dequeues it (#2101), reading between rounds, each QUEUE_WATCH seconds (60), only the PR's state and labels. Exit 3 stays for a PR whose conflict GitHub is still
working out, or a base still running its checks: nothing was enqueued yet. Without `--wait`, who tells the lead of a merge or a removal
is the project's watcher, not `land`.
`land --json` prints, after the usual output, one JSON line per PR the land judged (every candidate, for a bare `land`):
`{"pr": <n>, "head": "<sha>", "state": "...", "cause": "...", "url": "..."}`, so a caller that routes on the exit code can
tell what the exit hides. `state` is `merged` or `queued` (no `cause`, null), `waiting` (something is moving: cause
`lock`, `checks`, `mergeability`, `base-checks` or `base-red`, a red base, which is no fault of the PR and exits as ever),
`needs-owner` (only a person can act: `go`, `queue-timeout` or `ceiling`) or `refused` (the PR needs a fix: `proof`, `checks`,
`conflict`, `evicted` or `github`). `url` is the comment that carries the detail where land posted one, else the PR's. Each
line is written where its exit is picked, so the two agree, and the exit codes and the output without `--json` are unchanged.
Under `--wait` the lines are the last round's. A PR left out before it is judged (closed, or on another base) has none.
 The first land that reads
a PR the queue merged (a `land <pr>` naming it, or a bare `land`, which reads every merged PR into the base that carries
`loop:queued`, the label `land` puts on each PR before it enqueues it) comments `Landed` on it, `Base:` its merge commit, `Tree:` that commit's tree and `Gate: merge
queue` with the links of the runs on that commit (the queue's `merge_group` CI), and finishes its worker sessions as
step 5 does, then takes the label off, so a trail that failed (said, never failing the land) is written by the next
land. The queue merges with its own `merge_method` and writes the squash message from the repo's squash
default, which `land` neither sets nor overrides, as in step 5. A head matching
`land.merge_commit_heads` is refused unless the queue's method is `MERGE`, since the queue merges every entry one way;
`land.signed_squash_to` is refused, since GitHub signs the queue's commit. A cloud session takes this path too, with
no `land.signing_key_env`, since GitHub signs: REST answers every step (auto-merge off dequeues; the PR's queue state
is its timeline's queue events, GitHub's `gh-readonly-queue/<base>/pr-<n>-<sha>` ref and the repo's `merge_group`
runs), and since REST names no removal's reason, each is read from its group's commit: `merged` when GitHub reports
the PR merged or that commit is in the base, `failed_checks` when a check the base requires failed on it,
`merge_conflict` when GitHub reports the PR conflicting or is still working that out, else none, which counts for nothing.
With `land.queue: mergify` in the policy (.gatekeeper.yml's `land:` section), on a base whose rules require no GitHub merge
queue (they win), a Mergify queue that `.mergify.yml` configures merges instead, which needs a repo no organisation owns
no GitHub queue for: `land` takes no lock, runs no gate and merges nothing. It judges the same candidates (step 2) with
the base's code, and hands each to Mergify by posting the `land` status (success, `Queued for Mergify at <sha>`) on its
head and adding `loop:queued`; `.mergify.yml`'s queue conditions
read both, and the status binds the hand-over to that head, so a push leaves them unmet. Where GitHub refuses the
status write with a 403 (a cloud session's proxy), `land` adds the label and comments a `Queued for Mergify` record
with `Head: <sha>`, once per head, and the repo's `.github/workflows/land-status.yml` posts the `land` success on that
sha for a writer's record while it is the PR's head and the label is on; an eviction's `land` error refused there is
said, and the label coming off leaves the queue. A PR already carrying the label
with `land` green on its head is reported queued and left alone. Mergify tests each batch as a draft PR on top of the
base in CI, retries a red one once itself and squash-merges on green; a PR it dequeues (red again, or conflicting) gets
its `dequeued_label`, `loop:dequeued`, and the next land that reads it with `land` green on the head evicts it: `land`
`error` on the head, both labels off, back to draft and an `Evicted from the merge queue` comment naming Mergify's
reason where its queue check run on the head gives one (a label left from an older head just comes off). A dequeue
whose queue check run's title or summary says it timed out is no test's failure: the label comes off and `@mergifyio
queue` takes the PR back, evicting no one (#2228). A bare land, or
`land <pr>` naming a merged one, comments `Landed` on each merged PR still carrying `loop:queued` (`Base:` its merge
commit, `Tree:` that commit's tree, `Gate: Mergify merge queue` with the Actions runs on that commit), finishes its
worker sessions and takes the label off. Exits as the GitHub merge queue path: 0 once queued, 1 for a refusal or an
eviction, 3 while a required check on the head runs (`--wait` waits for that, and for a named PR it queued, until
Mergify merges it or dequeues it, as above). Every call of a round is REST, so a cloud session lands this way with no signing key; with `land.signed_squash_to` it is refused, since GitHub signs
Mergify's merges.
With the policy's `land` section (`signed_squash_to: <branch>`, `allowed_signers: <path>`), for a repo that trusts only
commits signed by its maintainers' keys (GitHub signs its own squash with GitHub's key), the batch is the same, but each
PR lands as a squash made in this checkout instead: one commit holding the tree it lands, on the base's tip the
batch was merged onto (or the squash before it), so each commit holds its own PR's change, titled `<PR title> (#<pr>)`, signed with the checkout's SSH key
(`gpg.format ssh`, `user.signingkey`) and checked with `git verify-commit` against the allowed signers file. It pushes
that commit to the PR's branch, pinned to the head the gates checked, then fast-forwards the base to it, so GitHub shows
the PR merged. A base that moved since the batch was merged is refused, since the squash would drop what landed
meanwhile; a base push refused puts the PR's branch back on its head. It is no candidate when it comes from another
repository (its branch isn't ours to push), targets a base other than the section's, has auto-merge or the merge queue
on (GitHub would sign that squash), or when `origin` isn't the PR's repo, the checkout signs nothing or the signers file
is missing. Without the section nothing changes.
`land.merge_commit_heads` (a list of fnmatch patterns over head branch names, such as `sync/*`) lands a PR whose head
matches with `gh pr merge --merge --match-head-commit`, a merge commit that keeps the head's ancestry (an upstream-sync
PR needs it), instead of the squash above; every other PR lands as before. `land` prints each PR's method, and a
match with `signed_squash_to` set is refused, since a signed squash has no merge-commit form.
`needs: [<tag>, ...]` (default none) names what `land` asks of the place it runs, as capability tags (policy-land-needs.md, Capability
tags): it refuses, exit 1, before reading any PR, where the capabilities of the environment it runs in (the cloud route's defaults in a cloud session, else ~/.agents/loop.local.yml's `host:`) lack one,
naming the tags, the place and where its offers came from; it reads no other host's (#4683). `where` is gone: a
policy that sets it is refused, pointing to `needs`. A cloud session is one where Claude Code sets `CLAUDE_CODE_REMOTE=true`. There, without `signed_squash_to`, `land`
merges each PR over REST (`PUT pulls/N/merge`, squash, `sha` the judged head), since GitHub's GraphQL merge is refused by
the session's proxy; GitHub signs that commit as it does a host's, and no signing key is needed. With `signed_squash_to`
its checkout signs with the session's own key, shared across that service's users, so `land` refuses without
`ssh-keygen` installed, when it names no `signing_key_env`, and when that variable
is unset, empty, no unencrypted SSH private key, or a key whose public half is no line of the allowed signers file, each
refusal naming which and never the key. Else it writes the key to a mode-0600 file in a fresh temporary directory,
removed however the land ends, and every git command of the land runs with it (`-c gpg.format=ssh -c
user.signingkey=<file> -c gpg.ssh.program=ssh-keygen`, over the session's key and signing program), so each squash is
signed and verified with it. There REST alone answers, and it says neither whether a PR is in a merge queue nor
whether classic branch protection requires one, so a PR is a candidate there only with `merge_queue: false` in the
section, the project's word that its base requires none (a ruleset that does picks the GitHub merge queue, above);
a draft is marked ready and an evicted PR turned back to draft through the proxy's draft routes
(`ccr/ready_for_review`, `ccr/convert_to_draft`). Off a cloud session only `where` is new.
`land` (once it has fetched the base) and `check merge` refuse, naming the files, when this script, `github_adapter.py` or `.gatekeeper.yml` differ from `origin/<base>`'s, so a PR is judged by the base's code and rules, never its own: run from a checkout of the base. `check merge` under `GITHUB_ACTIONS` also refuses when the checked-out commit is not on the base's history (an older base commit passes this step, and the drift check above judges its files). `land --wait` that meets the refusal because another land moved those files while it waited fast-forwards a clean checkout of the base (its branch checked out, no tracked file edited) and runs again from the new code, keeping its ceiling; any other checkout is left alone and the land runs again from a fresh detached worktree of `origin/<base>`, removed when it ends; the refusal stands only when nothing newer exists to run from (the checkout is the base's tip, or the base lacks the running script).
