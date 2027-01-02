# Where each setting lives

Read when setting up a repo, or for a `check setup` finding. A section or name cited here without a file is listed in the
index, [policy.md](../policy.md).

## Where each setting lives

Two places hold what the loop depends on, and they are different settings: the repository's own, which
only GitHub's settings change, and the policy's, which `.gatekeeper.yml` holds. `approvals.py
check setup` prints its findings under the same two group names, in the same words. One line each: what
it does, and what happens when it is off.

### on GitHub

- Required status checks (a ruleset's or a branch protection's): `land` and `check merge` hold a PR until each is green on its head; off, they ask CI for nothing but what `checks.required` lists.
- A `merge_queue` rule on the base's ruleset: `land` hands each PR to GitHub's merge queue; off, `land` merges each PR itself (or hands it to Mergify under `land.queue: mergify`), and `land.queue: github` is refused.
- `allow_auto_merge` (Allow auto-merge): when off, `land` queues a PR through auto-merge where GitHub refuses it GraphQL (a cloud session), and GitHub refuses that while Allow auto-merge is off, so `land` exits 1 on the PR: turn on Allow auto-merge in the repo's settings to let it queue.
- `delete_branch_on_merge` (Automatically delete head branches): the remote branch goes when `land` merges the PR, since `land` deletes none; off, merged branches stay on the remote.

### in .gatekeeper.yml

- `min_pack`: the oldest gatekeeper release that may judge by this file, at the top level; off, any version that knows the file's gate keys may.
- `spec` (legacy `spec.auto`): who approves a spec, `auto`, `approval` or the classes that pass with no owner approval (policy-keys.md, The `spec` value); off, every spec waits for the owner.
- `checks.required`: checks that must be green on the head though the forge requires none; off, only the checks the forge requires are held.
- `land.require_trail`: `false` lets a person work outside the loop, and `land` then refuses a PR with no loop trail, leaving its author to merge it, while `check merge` exits 4 on it (1 while a risk rule holds it without a person's `approved:merge`); `true` (the default), every PR goes through the loop.
- `spec.required`: `false` drops the approved spec from a PR's merge bar and keeps every other gate, so a promoted spike merges through `land` on the same proof as a loop PR; `true` (the default), every PR needs its spec approved.
- `branches.<branch or glob>`: the policy sections that apply to a PR into that base over the top-level ones (Per-target-branch policy, below); off, every base gets the top-level sections.
- `checks.full`: the merge check `local-ci` runs; off, `mise run check:all`.
- `checks.changed`: the narrowed check, the tests a change affects plus the cheap whole-repo checks; off, every batch check runs the full `checks.full`.
- `risk.levels`: the levels and what each needs of the merge (`merge`) and the spec (`spec`); off, the defaults (`low` gates alone, `high` a go, `critical` the owner's go).
- `risk.levels[].rerun`: `true` makes the merge wait for an independent rerun of the head's selection (Independent rerun, below), and `check setup` warns when no workflow records one; off, the worker's record is the proof.
- `risk.levels[].angles`: the verifier angles (such as `[security]`) whose satisfied `Angle: <name>` verdict on the head the merge needs; off, no angle is asked and a recorded one changes nothing here.
- `verifier.cross_family`: `required` lands no verdict from the author's own model family. `preferred` lands one only when the verdict's `Harnesses:` record (the launcher's, from `<report>.harnesses`) marks exactly one candidate `selected`, on the verdict's harness, names at least one candidate of another model family and marks every such one `unavailable`; a missing or invalid record holds it (#5171). An approver's go on the head (`approve merge <pr> --head <sha>`) overrides the `preferred` hold, never the `required` one, and so does a person's approval where the level's `reviewed_by` is `either`. Omitted or `off`, nothing is asked. A developer's own `~/.agents/loop.yml` `agents.verifier.cross_family: preferred` (#4632) only orders verifier candidates and holds nothing. The legacy `verifier.same_family` is read as it (`never` is `required`, `when_unavailable` is `preferred`, `allow` is off), and setting both is refused.
- `land.queue`: which queue merges the base's PRs (`github`, or `mergify`); off, `land` follows the base's rules, and merges each PR itself where they carry no queue.
- `land.merge_queue`: `false` tells a cloud session the base requires no merge queue, which a signed squash there needs; off, `land` signs no squash there, since REST can't say.
- `land.signed_squash_to`: `land` squashes and signs the PR in the checkout instead of merging on GitHub; off, GitHub merges.
- `land.ci_affected`: the CI workflow file and job (default `.github/workflows/loop-ci.yml`, `affected`) whose pass on a PR's exact head `land` takes as its `affected-tests --record`; off, only a local record counts, or the template's names apply.
- `land.auto_land`: `true` lets the opt-in `auto-land.yml` workflow (`gatekeeper.py auto-land <pr>`) squash-merge verified `merge: gates` PRs pinned to their head SHA when no `land.queue` is set (`merge: go` and `merge: approval` PRs are never auto-merged); off (`false`), leads run `gatekeeper.py land <pr>`.

The other keys of the file, by section (each is described in this file, under its own heading or in the table that names it; off, the key's default holds):

- `checks.` `steps`, `not_ready_exit`, `env`, `pack_staleness`, `report`, `changed_map`, `acceptance`, `gate_base`, `wall_clock_variable`
- `loop.`: no key; each one it held is renamed or moved to `.agents/loop.yml`'s `workflow:` (MIGRATING.md, #4755), and refused naming its new place
- `branches.<branch or glob>.` `spec`, `loop`, `checks`, `risk`, `verifier`, `plan`, `signoff`, `land`
- `mutate.` `inconclusive_exit`
- `risk.` `levels`, `rerun_pusher`
- `verifier.` `cross_family`, `same_family`; `max_passes` is refused, naming `.agents/loop.yml`'s `workflow.max_passes` (#4832)
- `incubating.` `append_paths`, `waive`, `stale_days`
- `plan.` `always`, `labels`
- `signoff.` `always`, `labels`, `paths`
- `bot_lanes.<login>.` `paths`, `branch`, `waive`, `verifier`
- `land.` `allowed_signers`, `needs`, `signing_key_env`, `merge_commit_heads`, `batch_wait_seconds`, `batch_size`, `wait`, `remote`, `pre_land`, `head_proof`
- `select.` `build_inputs`, `non_product`, `checks`, `unkeyed`, `shards`, `build_inputs_in_queue`, `whole_suite`
- `timeouts.` `test`, `run`, `file_budget`, `test_budget`
- `breakglass.` `max_age`, `max_commits`, `smoke`, `earlier_runs`, `artifact`
- `adapters.` `tracker`, `forge`, `evidence`
- `issue_lint.` `mode`, `exempt_kinds`, `exempt_labels`, `require_after_merge`, `require_before_merge_checks`, `public_repo_hygiene`, `since`
- `hygiene.` `triage_inbox`, `triage_inbox_label`, `goals`, `sub_issue_warn_at`, `sub_issue_rollover_at`, `stale_issue_days`, `stale_draft_days`, `report_issue`, `measurements_file`, `wake_command`, `restart_command`, `team_sessions`, `teams`
- `pr_lint.` `mode`, `exempt_bots`
- `tracker.` `components`, `categories`, `labels`, `renames`, `board`
