# check build and check merge

Read when `check` refuses or waits, or to change what it judges. A section or name cited here without a file is listed in the
index, [verbs.md](../verbs.md).

## `check build`, `check merge`, `land` and the other verbs

`check build` needs every issue the PR closes to be free of `needs-owner` and of open asks ([ask.md](ask.md)), with exactly one category, a component and
exactly one size (a `wayfinder:` ticket needs only `approved:spec` and no `needs-owner`), and its spec approved: the
owner's current record and `approved:spec`, unless .gatekeeper.yml's `spec.auto` covers it
(below). A `## Plan` comment needs the same where the `plan` rule asks; whether one is due is the loop's (`loop.py claim
--pr`, from `.agents/loop.yml`'s `workflow.stage_skills`, #4681), never this check's. Category, component and size names are the loop's fixed set plus .gatekeeper.yml's `tracker:`
(`label_names`): a category is `kind:<name>`, a component `area:<name>`, whether `tracker:` names it bare or in
full.
`check build` with a PR also runs `check merge`'s keyword check (below), where the lead hands the PR over, so a wrong
keyword is fixed before the PR reaches the landing queue. `check build` also refuses an issue assigned to anyone but the account running it, whoever approved the spec, since
an assignee says whose the issue is; and, with a
PR, an issue another open PR closes too (a closing keyword, or `Implements` under a `signoff` rule), naming that PR
and its branch, since each build runs its own verifier, gate and queue. Under `issue_lint.mode` `warn` or `enforce` it also lints each issue's spec (`issue_lint` at the gate, below), so a `spec.auto` spec and one edited since its approval meet the same bar. It writes no record and assigns no one: building's claim and assignment are the loop's (`loop.py claim --pr`, #4679).
A repo without .gatekeeper.yml has no rules: each issue needs only `approved:spec` and no `needs-owner`, with no
approval record. Without its `tracker:` section no label's shape is checked.
`check merge`'s first stdout line is its result, so a status description can quote it: the first refusal, what it
waits for, or the pass line (`PR #<n>: every proof holds`, or the go's). What it does on the way (an approval recorded,
a label or board field set, a note that the plan enforces no rules) goes to stderr. A red base is a refusal, so it comes
before what the PR only waits for.
`check merge` also fails a PR that itself carries `needs-owner` (`#<n> waits for the owner (needs-owner)`), so `land`
never takes it, alone or in a batch, until the owner's go on its head (`approve merge`) removes the label.
`check merge` adds the PR's, whose absence fails (exit 1): the `## Evidence` section of its body; the keyword linking
each issue, where .gatekeeper.yml has a `signoff` rule (below); the verifier's PR
reviews, a review counting only when its body starts `Verifier (<family>), pass <n>` (same-family included) and the
PR's author, the account running this or an account that can write to the repo posted it, since anyone can review a
public repo: every one on the newest
pass's commit says `SATISFIED: yes` with 0 blocker and 0 major, and that commit is the head itself, or the head carries that commit's verdict (`verdict on <old> carried`): it holds the same tree whatever its commits, or every commit since only takes the base in with no hand edit (clean merges of main, or a clean rebase), since any other
commit after a verdict needs one of its own; no unresolved
review thread; no review whose latest state is `CHANGES_REQUESTED`; and a newest `## Demo` comment, where a trusted
author posted one, that embeds its videos and screenshots as user-attachments or, as posted from a cloud session, `blob/<commit sha>/<file>?raw=true` GIF, PNG or JPG links to the PR's repo (`demo.sh`), which `check build` checks too. Then it waits (exit 3, one line per wait; the approvals workflow maps it to a `pending`
status) for the newest run of each check the base branch requires, as `land` reads them, to be green on the head,
since GitHub merges nothing without them (a base that requires none waits for no check), and, while the change's level asks a go of its merge
(below), for a person's go on that head: the newest commit status `owner` on the head commit, by the account running this or a writer and never a bot, is
green, and the PR holds the record (`Approved by the owner.`, then `Approved: merge`, `By: owner`,
`Head: <sha>`; `By: owner` is the wire format of an approver's word, only an exact provenance voice line may stand in
the first line's place, and any record with a `Status:` other than `approved` is refused) naming that head. `approve merge <pr> --head <sha>` posts both on the approver's word, the
record's every word the script writes, refusing a head other than the one named, which is the one the approver was
shown; `--withdraw` posts a newer failing status and a `Withdrawn: merge` record and removes the `approved:merge`
label. A status belongs to one commit, so no push carries the go to a head the approver didn't see. Where GitHub refuses the status
write with a 403, as a cloud session's proxy does (#1816), the record is posted with a `Commit-status: refused` line and
stands as the go alone on a head with no `owner` status: the newest such record, or `Withdrawn: merge` record, naming
that head and written by such a person decides, still pinned to its head; over a status on
the head only such a record written after it decides (so a withdrawal recorded from the cloud takes back a host's
go), and a record without the line still needs its status. `check merge` and `land` print that a head whose level asks a go has
an approver's. A level whose merge asks `approval` (by default a change the top `risk.levels` rule names) takes that go on the
head alone, into any branch, and no `approved:merge` label. Into the default branch it is the only go at any level: a
label is anyone's with triage rights, so `approved:merge` there is no go, nor is
an `owner` status an older gate wrote from the label (marked as from it). On a change whose level asks no go the
label means nothing. Risk is a rating, and the policy's `risk.levels` say what each level asks (rating, levels): `high` is
`risk:high` on the PR or an issue it names, or a risk rule matching (below); `critical` a path its rule names
(below), or a one-way change (`Door: one-way` in the PR body or the newest verifier report), whose merge always asks an
approver's explicit yes on the exact head (verbs-approvals.md, A one-way change); `low` anything else. Each level may set a `spec` value of its own (omitted, the top level's) and asks `gates`, `go` (a person's go on the
head, as above) or `approval` (an explicit go on the head, into any branch, no label counting) of
the merge; the merge takes the strictest any of its terms asks. By default each level takes the top level's
`spec`, and merges ask `low` `gates`, `high` `go` and `critical` `approval`. A term the spec's hold never
reads (the label, a revert, the `verifier` term) rates the change only after its spec was approved, and asks
`go` where its level asks `approval` or a list of the spec and `gates` of the merge, since the owner never saw that rating.
`check merge` and `land` print the level and the merge action on stderr (`PR #7: risk: high (<why>); merge: go`). When
the gate rates a change high or critical, `check merge` and `land` add `risk:high` to the PR, reporting a failure to
add it and carrying on, except for a term the label, read back as a `high` rating after the spec, would ask more of:
that is, a rule that held the spec at a level asking `spec: approval` and `merge: gates`. On a PR into a feature branch (any base but the repository's default branch)
`approved:merge` added after the head was pushed is a go too, the push time being GitHub's repository activity for
the head branch; a label added before the push is no go, and the approvals workflow removes it on `synchronize`. There
the label counts when a person added it (the label event's actor; a bot's never counts). A PR from a branch
into the default branch is high risk while any PR merged into that branch carries `risk:high`, so a feature
branch's merge waits for the owner.
Every proof held: exit 0. Before the PR exists, `check build` judges the issue `--issue <n>` names (or a positional
number no PR has), else the one
the branch's name starts a segment with (`loop/329-fix`), the same way; with neither it exits 1,
since a build needs an approved spec. `check merge` with no PR yet: exit 0.
With `land.require_trail: false` in .gatekeeper.yml, a person may keep their PRs out of the loop. A loop trail is only what the
loop leaves: a verifier review, an `Impl:` line in the PR body (the signature of the agent that built it), or on the PR
or an issue it links an `Approved: spec` or `Approved: plan` record, or a `loop:*` label; a `Reverts #<n>` line or an exempt bot PR keeps a PR in
the loop too. A bare `approved:spec` label is no trail, since a team may label every issue that way as its own approval
(#3218). `check merge` on a PR with no trail prints that it is outside the loop, naming the proofs it lacks, and exits
4, which the project's `loop:approvals` status maps to success; `land` refuses it on the same rule (one rule,
`outside`): it never takes it into a batch, and named, prints the same line and exits 1, so the loop never merges it and
its author merges it their usual way. A risk rule still holds such a PR: one that matches a `risk.levels` rule's `paths` (or another
risk term: `labels`, `always`) or carries `risk:high` exits 1, naming the rule, until a person adds
`approved:merge` after the head's last push, the same label rule as a feature branch's merge: a later push voids it,
and a bot's label never counts. `check build` is unchanged. A spec a policy covers is no trail, since under
`spec.auto: true` every issue is covered.
