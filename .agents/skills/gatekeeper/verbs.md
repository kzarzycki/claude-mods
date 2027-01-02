# Verb reference

What each `gatekeeper.py` verb checks, writes and refuses, and its full usage lines. This text was the script's module
docstring until #2834, which moved it here unchanged so `--help` stays short; the script's own `<verb> --help` is the

short form. Its rules also appear, in other words, in [policy.md](policy.md) and [SKILL.md](SKILL.md). Where they differ,
the code and its tests decide, and the difference is a bug to fix in the text.

`approvals.py` in the usage lines is the script's name before #614; it runs the same verbs. Stale in the text below, kept as it was: the `approvals.py` prefix; `approvals.py release <issue>` is gone from this script (its usage line is dropped; the loop's `loop.py release <issue>` does it); and "reads docs/agents/ at the checkout's root" was replaced by the base-ref rule in the Ports section. Also, the review rule below (a review on the head itself, a later commit needing its own) has two exceptions, stated in its paragraph: an earlier verdict carries to the head (`verdict on <old> carried`) on the same tree, or past commits that only take the base in (clean merges of main, or a clean rebase, each with no hand edit), and open majors or minors at the cap land once the lead records its decision, with no blocker open and no run missing; `test_a_clean_merge_of_main_carries_the_verdict_but_never_the_local_ci_record` and `test_majors_open_at_the_cap_land_once_the_lead_records_its_decision_with_no_go` hold the current rule.

## Ports, staleness and where the policy comes from

The policy reaches the tracker, the forge and the evidence only through their ports (PORTS), each run by the adapter
the policy's `adapters` section names for it (`tracker`, `forge`, `evidence`), `github` for one it doesn't:
github_adapter.py, through `gh`, with its GraphQL reads falling back to REST where GitHub refuses GraphQL, and every
posted body checked against the deny list first. A name no adapter has is refused, naming it. The gate's own commit
status counts under `loop:approvals`, the name the project template's workflow posts, and under `gatekeeper` for one
release line. `check merge` never waits for them, and the verbs that record a proof keep them current
(verbs-records.md, The gate's own statuses).

At start every verb warns on stderr, once, when this script's checkout is behind its upstream's last fetched tip (no
fetch) and the script differs there: the count and `git pull`. The policy's `checks.pack_staleness: refuse` makes
it a refusal (exit 1).

`check build`, `check merge`, `land`, `auto-land`, every `record` kind and `affected-tests --record` first match the
packs installed in the checkout with its `apm.lock.yaml` (#5281). Installed skills are usually git-ignored, so switching
branches changes the lock and leaves the other branch's gatekeeper in place. Each skill file the lock lists for the
pack's packages must be there with the hash the lock records; else the verb exits 1, naming the files and `apm install`
(or the repo's agent sync), with nothing judged or recorded. So does a lock that can't be read, one that records no
hashes, and a git-ignored gatekeeper under `.agents`, `.claude` or `.codex` that the lock doesn't name. Nothing is
matched with no `apm.lock.yaml`, in the pack's own repo, or for a skills folder that holds none of the lock's files (a fresh
worktree or a CI checkout that runs the gatekeeper from elsewhere). Hooks and other authors' packages aren't matched.
A gatekeeper older than this check can't refuse, so the check holds only between branches that both pin one that has it.

Run anywhere in the checkout: it reads `.gatekeeper.yml` from `origin/<base>` (the ref `land` builds its merge on), so a PR can't loosen its own gate. The checkout's copy is read only with no `origin` ref (one stderr line says so), with `GATEKEEPER_POLICY_FROM_WORKING_TREE` set, by `queue-config` and `timeouts`, by `local-ci` and `affected-tests` where `origin/<base>` has no `.gatekeeper.yml` yet (the PR that adds it, saying so once), and by `check setup`'s Mergify drift check, which reads it after its base-policy check; where the base's copy is read (`project()`), a differing copy in the working tree gets a stderr line and the base's is used. The policy is the whole file, pure YAML (policy.md); ".gatekeeper.yml's"
setting below means the policy's. The project's `mise run loop:approvals
<point> [pr]` task runs `check`, and its `loop:land <pr>` task, where it has one, runs `land`; the loop and CI call
those tasks.

## Usage

Every verb's usage line: [references/verbs-usage.md](references/verbs-usage.md).

## `check build`, `check merge`, `land` and the other verbs

Exit 0 allowed, 1 refused, 3 waiting; `check merge` exits 4 on a PR outside the loop no risk rule holds. A refusal is
never worked around.

| Verb | Read |
|---|---|
| `check build`, `check merge` | [references/verbs-check.md](references/verbs-check.md) |
| `land`, the merge queue, `pre_land`, signed squash, `needs` | [references/verbs-land.md](references/verbs-land.md) |
| `local-ci`, records, `affected-tests`, `verdict`, the deny list | [references/verbs-records.md](references/verbs-records.md) |

## `lint-issue`

[references/verbs-lint-issue.md](references/verbs-lint-issue.md), with `issue_lint` at the gate.

## `lint-pr`

[references/verbs-lint-pr.md](references/verbs-lint-pr.md), with `pr_lint` at the gate.

## Reverts, approvals and the spec's identity

[references/verbs-approvals.md](references/verbs-approvals.md). An approval is the owner's word, for one change or in
advance for many: an agent records it with what it rests on, never on its own judgment.

## The policy block and its rules

[references/verbs-policy-block.md](references/verbs-policy-block.md).
