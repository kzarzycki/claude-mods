---
name: engineering-loop
description: The engineering loop, run for every change that will land as a PR, however small - intent, a spec the owner reads, build, gates, proof, an independent verifier, triage, the pass cap and autonomous landing. Use from the owner's request onward ("fix this issue", "build this", "open a PR"), when briefed as the loop's lead, worker or verifier, when landing a PR, or when deciding whether a finding is worth fixing.
metadata:
  requires: "gh>=2.99.0 uv"
---

# Engineering loop

A project turns the loop on with a line atop its `AGENTS.md`:

> Before any change, read `CLAUDE.local.md` and `AGENTS.local.md` if they exist; unless `workflow.enabled: false` is set in `.agents/loop.local.yml`, load the `engineering-loop` skill. In a linked worktree, read the main checkout's too; the worktree's own win.

Every change that lands as a PR then runs it, from the owner's request to the merge (tooling, agent configuration and files under `~/` too, through the repo that owns them). Each step leaves proof on GitHub that `approvals.py` checks. Size changes who builds and how long the spec is, never which steps run: a step is skipped only when the owner asks, and the PR body says so (opting out: references/approvals-and-merge.md, Opting out with required: false).

| Step | Prevents |
|---|---|
| **Intent.** File the request as an issue, read it and the code it touches, ask the owner only at a fork. | building the wrong thing |
| **Spec.** In the issue, approved (`approved:spec`), with a Before merge and an After merge list. | a decision the owner never saw |
| **Build.** Workers, or the lead for a small change, under the worker's rules. | nothing: the one step that scales |
| **Gates.** The worker runs only the tests the PR affects on each pushed head; CI lints every push; the nightly runs the full suite (R1 to R7). | a broken change |
| **Proof.** The spec's Before merge list on the PR branch before review, its After merge list after landing, each against a reference the code did not produce. | works in tests, not in use |
| **Verify.** A fresh verifier, of the other model family where available, up to the pass budget. | the author's blind spots |
| **Land**, clean up everything the run created, then report. | a disk full of finished runs |

## What the project states

The loop never names a project's tools. Each step reads a section of one of these ("loop.md § Worktree" means `.agents/loop.md`'s `## Worktree`); a missing fact is a question for the owner, not a guess:

| Where | Sections | Read at |
|---|---|---|
| mise tasks (`mise tasks ls`) | `test:changed` while iterating; `approvals.py affected-tests` (else `test:changed`) on each pushed head; `check`, the full suite, only in the nightly; `loop:approvals <build\|merge> [pr]`, `loop:land <pr>`, `setup:dev` on a fresh checkout | Build, Gates, Land |
| `.gatekeeper.yml` | The policy, pure YAML, read from `origin/<base>` (the gatekeeper skill's policy.md has every key): `checks` (the gate, the `affected` tests, the `acceptance` command), `tracker` (labels and board, read by `approvals.py`, `labels.py`, `board.py`) and the rules | Spec, Gates, Land |
| `.agents/loop.yml` | The loop's config, resolved by omnigent-agents' `loop_config.py` (a checkout's own values: gitignored `.agents/loop.local.yml`): `backend`, `agents.<role>` (a verifier's `session`: Independent verification), `placement`, `cloud`, `ledger.path` (default `docs/ledger.md`) | every step |
| `.agents/loop.md` | Owner; Proof on a branch (bring an instance up, tell it is up, read its log, a step to rerun after a schema or build change); Acceptance references, in order; Approvals (the owner's reasons for the settings, short); Risk criteria (optional, the project's own, in words, which the verifier reads); In use (how to judge a finding); Worktree (create and tear down); Verifier checklist; Verifier brief (`loop.py brief` puts it into each verifier brief); Never on GitHub. Prose only and optional, with a gitignored `.agents/loop.local.md` beside it. Lines an agent reads: `OMP worker profile: <name>` (an OMP worker's) and `Standing decisions: <path>` (lead.md reads it each turn). | every step but Gates |
| `docs/coding-standards.md` | Domain facts | Build, Verify |

### Settings

The gatekeeper's policy is `.gatekeeper.yml` at the repo root, read only by the `gatekeeper` skill's `scripts/gatekeeper.py`, from `origin/<base>`, so a PR can't weaken its own gate (policy.md has every key and default); omnigent-agents' `loop_config.py check` validates it and `.agents/loop.yml` in pre-commit. Its verbs (`check build|merge`, `record approval|verdict|checks`, `land [--wait]`, `report [--json]`) exit 0 allowed, 1 refused, 3 waiting; `scripts/approvals.py`, its former name, works too. This skill's `scripts/loop.py` runs `brief` (a verifier's brief), `stamp` (a host verifier's report lines), `claim`, `record waiting`, `session-field` and `release`.

### Scopes

Hygiene (the hold and secret guards) holds on every branch. The workflow is per developer (`workflow.enabled: false`) and per branch: on a branch `.agents/guards.yml`'s `ignore_branches` names (`spike/*`) no step is forced, and the push-merge hook stands down (heavy-run: `cloud-run.yml`). Merge authority is per base: a PR meets its base's `.gatekeeper.yml` and `branches:` entry; under `spec.required: false` it needs no approved spec but every other proof, so a promoted spike is verified and landed from Verify on (the gatekeeper skill's policy.md, Three scopes).

## A check runs only if it can fail because of the change

**A check runs only if it can fail because of this change.** <!-- rule: no-whole-suite --> Its result is known, so it doesn't run, when it is deterministic and its inputs equal a run that passed: the files it reads, its command, the base where it reads one, lock files, toolchain pins, `local_ci_env` and platform. No role runs the whole suite on a PR; the nightly does. .gatekeeper.yml says which files are build inputs (`select.build_inputs`, `checks`), which variables a check reads (`local_ci_env`) and which checks are unkeyed (`select.unkeyed`).

<!-- rule: check-rule-exceptions -->
Exceptions: **The base moved and the check reads it**: it runs on what the new base commits reach (R6). **Flaky or time-dependent tests**: a pass is reused; a red retries once, by R5 (Flaky tests). **Environment-dependent checks**: the project keys the input (`local_ci_env`, a pin) or lists the check unkeyed. **Secrets and network**: unkeyed, run every time, never reused.

<!-- rule: never-select-nothing -->
Can't tell whether inputs changed: they changed. A selector that can't tell runs the narrowest set it can still name, never nothing for a change it can't classify (fallbacks: `approvals.py affected-tests`'s docstring), and selects zero only when every changed path is in a layer whose checks reach no product test, saying `0 selected: <layer>`. A selection over half the suite runs as picked (#1872).

- **R1. Once per tree.** <!-- rule: r1-once-per-tree --> No test set runs again on a tree it passed on; a pass is a gatekeeper record by tree and command (`--record`, read by `gate-record`), never a log or status someone wrote. Every push still lints its changed files, unless a record shows lint ran on that tree.
- **R2. Scope by what the change touches.** <!-- rule: r2-scope-by-layer --> A diff that cannot reach the product (agentic layer, skills, docs, CI outside the gating job) runs no product suite, only its layer's `checks` entries of `select`; a file `select` doesn't classify counts as a build input, so the product's affected tests run for it.
- **R3. Affected tests only, selected by what a test executes.** <!-- rule: r3-affected-only --> From the nightly's per-test map, else by name, against the merge commit's first parent on a PR run.
- **R4. A fix round runs only what the round's diff reaches.** <!-- rule: r4-fix-round-delta --> It selects against the last head its run passed on; a later verifier pass reruns the acceptance checks and repros the round's diff reaches, plus every repro still `NOT FIXED`.
- **R5. A red run reruns once, and only after it is read.** <!-- rule: r5-rerun-once --> A fix since the red: the failed tests plus what the fix reaches; no fix, or one that misses a failed test: the red run's own selection, same order and environment. Never the whole suite again, never the failed tests alone on an unchanged tree, never a sleep, wait loop or retry added to the test ([#1482](https://github.com/kzarzycki/agent-skills/issues/1482)). `approvals.py rerun-tests <failed-tests.json> --red <head>` picks the case; a flake is only a failed test it did not reselect, in a selection that runs green.
- **R6. The merge queue runs only the cross-change check.** <!-- rule: r6-queue-cross-change --> The `select.unkeyed` checks, the tests both the PR and the rest of the batch reach, and the floor: the affected tests of a PR with no record of its `checks.changed` run; nothing to run with a PR unrecorded is refused, and so is that head at the local queue's `land` (`approvals.py queue-select`'s docstring; batching is .gatekeeper.yml's `land` section).
- **R7. After the merge, only a tree nobody tested runs.** <!-- rule: r7-after-merge-untested --> Main's push run skips a tree the queue tested; the nightly runs the full suite only when main moved since its last green.

**The five tiers of a gate.** No tier assumes an earlier one ran lint: (1) Commit: `pre-commit` hooks, which `check build` installs where `.pre-commit-config.yaml` exists and the hook is missing (a fresh clone, a linked worktree); (2) Push: `pre-push`; (3) Recorded head: `local-ci --record` and `affected-tests --record`, which always cover lint on the final head; (4) PR CI: a step skips on a `gate-record` only when the recorded `gate` command is a strict superset of that step, else, or with no record, it runs (fail-closed); (5) Merge queue and nightly: the batch's own run.

<!-- rule: independent-rerun -->
A head at a level whose .gatekeeper.yml `risk.levels[].rerun` is on (off by default) merges only on a rerun the worker doesn't control (the gatekeeper skill's policy.md, Independent rerun). Each rule by role, the merge model, records, acceptance checks, the nightly, flaky and known-red detail: references/check-rules.md.

## Files, practice and approvals

[coding-standards.md](coding-standards.md) is the generic half of the standards; [issues.md](issues.md) holds issue states, sizes and board columns, which the `github-tracker` skill's github.md does on GitHub. `scripts/` is this skill's folder; `<gatekeeper>`, `<github-tracker>` and `<browsing>` are those skills' folders, which `scripts/_installed.py` finds. Run scripts from the worktree with `uv run`. In a cloud VM, run the pack's scripts from the release clone your brief names, never the vendored copy; in the pack's own repo, its plugin folders at the checkout. Each script's docstring has its flags, formats and exit codes: `<browsing>/scripts/browse.py` (worker.md, Report), `scripts/mutate.py` (verifier.md, Mutation-check the new tests), `scripts/job.py`, `<gatekeeper>/scripts/events.py` (the `gatekeeper` skill's events.md).

### Practice

.agents/loop.yml's `workflow.stage_skills` names the skill for a stage; an unnamed stage runs the default. Either way it produces:

| Stage | Must produce | Default skill |
|---|---|---|
| Intent | open questions settled, or asked in the issue | `grilling` |
| Spec | the spec in the issue, with Before merge and After merge examples and each one's reference | `to-spec` |
| Spec challenge, once, for an enhancement of size M up | 3 to 5 bullets beside the approval ask (references/spec-challenge.md) | `spec-challenger` |
| Split, only for an epic | a split manifest the lead applies as sub-issues with their dependencies; the skill writes no tracker state | `to-tickets` |
| Plan, only when one is named | ordered slices with checks, as a `## Plan` comment | none |
| Build | commits on the branch, its affected tests green | the worker role |
| Test, only when one is named | tests per `workflow.stage_skills.test` (invariants, deterministic `pr` profile, shrunk regressions) | none |
| Review | findings with path, cost and repro, then the verdict lines | `code-review`, by the verifier |
| Land | the PR body | `pr` |

The issue and the board hold the state and the loop merges: a practice skill's own merging or state-keeping is overridden, since two writers drift apart.

### Approvals and proof

<!-- rule: agents-never-approve -->
An approval is the owner's word, given for one change (a click or message; how a question is shown is the tool's decision) or in advance for many (a standing instruction, steward mode); no agent runner is required. The agent records it and says what it rests on (`--answer`, or `--reason`: a link). A standing instruction covers what its words cover, critical-risk merges included but never a one-way one: the agent judges in the owner's interest and the record says it was delegated. Deploys, publishing, sends, deletes, money and secrets stay out unless it names them, and it ends when the owner says so. With neither, ask: no agent approves on its own judgment, nor a bot. The gate takes the record on trust, so a project wanting a hard block runs its agents under a separate GitHub account or App and requires the owner's review in the branch rules. Where nobody was asked, the authority is the owner's policy in .gatekeeper.yml, which `approvals.py` evaluates from GitHub. `uv run <gatekeeper>/scripts/approvals.py approve <spec|plan> <issue>` records a person's word, tied to the text's sha256 so an edit needs approving again; a person's `approved:<point>` label added after the last edit counts too. The verifier only gives the verdict, which `approvals.py verdict <pr> <report>` posts as a review on its commit. Whose approval or go a change needs (the `spec` and `plan` rules, `risk.levels`): references/approvals-and-merge.md, Policy keys and levels.

## References and roles

| Read | When |
|---|---|
| [references/adopting.md](references/adopting.md) | turning the loop on in a repo or changing its setup |
| [references/check-rules.md](references/check-rules.md) | acceptance checks, a nightly red, a `local-ci` record, a flaky or known-red test, changing the gate |
| [references/approvals-and-merge.md](references/approvals-and-merge.md) | before you approve, rate, hold or land a change, or take over or stack a PR |
| [references/incubating.md](references/incubating.md) | an issue, PR or epic labelled `incubating` |
| [references/cloud-worker.md](references/cloud-worker.md) | before starting a worker or verifier, unless `cloud.worker: none` |
| [references/placement.md](references/placement.md) | a run goes to a host, a cloud launch fails, placing or starting a verifier, a verifier harness is refused, or a native backend |
| [references/long-runs.md](references/long-runs.md) | before a test suite, gate, build or mutation run on a host |
| [references/agent-tracking.md](references/agent-tracking.md) | claims and waits |
| [references/scripts.md](references/scripts.md) | loop and verifier metrics, the Codex pass predicate |

- **Lead** ([lead.md](lead.md)): takes a request to merged PRs; a session whose brief names no role is the lead.
- **Worker** ([worker.md](worker.md)): builds a piece of the spec, or a list of findings, on its own branch.
- **Verifier** ([verifier.md](verifier.md)): reviews the PR, drives its instance, leaves the tree as it found it.
- **One-shot verifier** ([one-shot-verifier.md](one-shot-verifier.md)): a cheap Codex pass over one bundle (`scripts/one_shot.py`).
- **Proof run** ([proof-run.md](proof-run.md)): a child that makes a verifier's runs its sandbox or the busy queue refused.

The `orchestrating-agents` skill starts, messages, watches and closes agents; reports and questions are files. Review angles inside a worker or verifier are native subagents.

## Where work runs

<!-- rule: placement -->
One rule for every project, machine and role, stated only here. All loop work runs in the cloud, the lead, worker and verifier alike; a physical host only when the step needs that machine (a device, an Apple build, production or a deploy, host-held secrets or a login, a repo not allowed in the cloud). In order:

1. A Claude cloud session: the agent `.agents/loop.yml`'s `cloud.worker` names, else `claude-cloud` (references/cloud-worker.md, Cloud worker). The gate and the verifier run on the worker's machine unless its `placement` says otherwise.
2. Else a host offering the harness the step needs, under the start's capacity check; with `cloud.worker: none` every run starts here.
3. A step that needs a particular machine stays on it.

Which machines may run a project's work is each host's generic `capabilities` and `placement` (Omnigent's `GET /v1/hosts`, else the `host:` block of `~/.agents/loop.local.yml`) matched against what the repo's steps need (`.gatekeeper.yml`'s `land.needs`), never this rule: a host with `placement: manual` or the `orchestration` capability takes only a run that names it. A failed launch takes the next option (a refused, twice-failed or out-of-quota cloud launch goes to a host; a refusing, full or unreachable host passes it on), never the step run locally on a host that refused, since a refusal is that machine's configuration; with none left, stop and report the refusal. The lead's report says which run went where and why, since a run off the cloud loads a host the owner expects free.

<!-- rule: lead-own-run -->
A lead's own run (a build, a check) is one call on a pushed head: orchestrating-agents' `omnigent_agent.py claude-cloud-run [--checkout DIR] -- <command>`, which exits with the command's code (125: the cloud route failed). The pack's PreToolUse hook refuses a host test run naming that call; `LOOP_HOST_RUN=<reason>` is only for a run `claude-cloud-run` could not make or one that needs this host. With a cloud worker no head gets a gate before it merges: the worker's session records its final head (worker.md, Report; other cases: references/check-rules.md, Records a head still needs). A host step over SSH runs through `omnigent_agent.py ssh <host> --why <purpose> -- <command>`, posting the card it prints.

## Rules for every role

- **Config, not prose.** Choices that change often (models, effort, routes, hosts, budgets) live in YAML config, never skill code, prose or environment variables.
- **The owner is on the loop, not in it.** They read specs, never code. Ask only at a fork that changes what gets built, before something hard to undo, for a credential only they hold, or at an approval the policy requires. When a guard blocks a command, ask once for a scoped approval with a narrow allow rule, never an interpreter-wide one. While they are away, make the reversible decisions, log each in the decision-log issue, wait out a usage limit and resume, leave a handoff (`handoff` skill) when finished or stuck, and never idle: schedule a time-gated check and keep working.
- **Owner steps park, they don't block.** <!-- rule: held-approval --> An owner-only step (a dialog, a device, a permission prompt or classifier denial, a credential, an expiring link) stops at its first sign and releases what it holds. A tool call held for approval is waiting for the owner, not hung: never make its change by another route (REST, another tool, a script), since the approval is the owner's control. Carry on with other work, or, in a session the owner reads, end the turn `USER NEEDED` naming the prompt. Comment `Owner step: <the exact action>, unblocks <what>` unless that action's comment is there, open an ask (the gatekeeper's `ask.py`), add a decision-log line, and move on; ask once, since a retry while they are away fails the same way. Before a long or unattended run, try each owner-only prerequisite once while the owner can still answer.
- **Heavy runs queue.** A suite, gate, build or mutation run goes behind `GATEKEEPER_RUN_PREFIX`: references/long-runs.md.
- **Long-lived processes go through `scripts/job.py`.** <!-- rule: job-helper --> `scripts/job.py start` and `scripts/job.py stop --record`, never a hand-written `setsid`, `nohup` or background shell, since job.py records what it owns, frees a lock only once the process group is gone, and refuses targets `~/.agents/host.md` protects (verifier.md, A long or locked run is detached).
- **Independent verification.** <!-- rule: brief-silent-on-author --> A fresh verifier session, never the author's. Cross-family is opt-in: a developer's loop.yml `agents.verifier.cross_family: preferred` (#4632) tries another family first among the harnesses it names and falls back to the same family with no proof; the repo's `verifier.cross_family: required` lands no same-family verdict, its `preferred` only one with no other family available; omitted, any verifies. A same-family verdict's PR body says `verifier: same family`. A brief never says who wrote the code or why the verifier shares its family, since that biases the review. A verifier reviews a pushed PR head only.
  <!-- rule: verifier-session-reuse --> `.agents/loop.yml`'s `agents.verifier.session`, `reuse` or `fresh` (the old `Verifier session: reuse or fresh`): `reuse` keeps one session across a PR's passes (lead.md step 7), independent of the author but not fresh: it anchors on its own findings and triage replies can persuade it.
- **Nothing private on GitHub.** <!-- rule: nothing-private-on-github --> A post can't be taken back, so nothing posted names a host or a local path, and nothing posted or committed names a private project, product or customer (`LOOP_DENY_LIST`). A session link may lose its host (agent-tracking.md).
- **Reports are files**, sent as a path to whoever started the agent (orchestrating-agents, Reports are files).
- **Evidence, not claims.** <!-- rule: real-exit-codes --> Report each step's real exit code (a chain's is its last command's); prove tooling changes with a live round trip and "can't" with a real call. Before saying done, check every item of the owner's feedback against what shipped, their example as one case of a class. Check another agent's claim or push-back before acting on it.
- **Stop on repeated failure.** <!-- rule: stop-on-repeated-failure --> Three tool calls in a row failing with the same error, even different calls or a permission classifier failing closed: stop and report yourself blocked with the error line, since every retry is a full-context turn.
- **Flaky tests.** <!-- rule: flaky-and-known-red --> A red retries once, by the runner's own retry or R5's `approvals.py rerun-tests`, never the whole run nor the failed tests alone, and never a sleep, wait or retry in the test (R5). A test green only on retry gets an occurrence on its one `Flaky: <test id>` issue, and a skip PR from main at the third.
- **Known-red tests.** A red the diff doesn't explain is skipped with a marker linking a new issue, filed in the same change, never waived or listed as expected, since a list keeps its cost on every PR and a waiver hands the red to the next lead (references/check-rules.md, Flaky and known-red in detail).
- **Land small and soon.** Branch off fresh `origin/main` and merge once gates pass; long-lived branches go stale and pileups break main. Epics land one PR per sub-issue off main; unusable work lands unexposed (no entry point or undocumented flag), exposed last.
- **One concern per PR.** <!-- rule: search-before-filing --> Changes outside the spec's diff get their own PR from main; add a finding to an open PR only if it makes that PR wrong or unmergeable (blocker/major, introduced bug, red CI, break on main). Before filing or fixing, search open issues and PRs for the symptom first. Never push to someone else's PR; take one over only on its lead's word (or whoever started the leads), never because it looks idle (references/approvals-and-merge.md, PRs: concerns, stacks and takeovers).
- **Stacks are one deep.** Stack only when waiting isn't possible, and only on a PR already in Land, since a base still in review changes under its stack; move it onto main the moment its base lands.
- **Revert first.** When main goes red after a merge or a merged change proves wrong, revert first via a PR off main so main returns green immediately; fix forward in a new PR.
- **Review trail on the PR.** The PR stays draft from its first push; each verifier pass is a review `approvals.py verdict` posts. The worker resolves fixed threads (`ADDRESSED`), the lead the rest (`WONT_FIX`, `INVALID`); the owner may override and alone dismisses a teammate's `CHANGES_REQUESTED` (an agent only when asked in session, quoting the ask). CI skips drafts; the worker's affected-test run checks a draft.
- **Remove, don't append.** <!-- rule: remove-dont-append --> Remove a thing as if it never existed; a costly manual step becomes a deterministic tool; a routine with nothing to do succeeds silently.
- **Models.** Model, effort and harness come from the flags over four files (the checkout's `.agents/loop.local.yml`, the repo's `.agents/loop.yml`, this machine's `~/.agents/loop.local.yml`, the setup's `~/.agents/loop.yml`), then the harness (the backend's Model and effort section). A PR rated high never gets a `by_risk.low` entry. Claude effort is the harness default (`medium`) unless overridden: `low` for a quick verifiable check, higher for complex architecture or high risk. A capacity failure takes the next placement option, else retries later on the same model. Out of quota: the other family in a fresh session briefed from the notes, spec and PR, never a fork, since a fork re-reads the whole transcript; revive a stuck agent rather than restart it.
- **Turns.** <!-- rule: turn-endings --> Owner-facing turns (not a child's path-only reply) end `DONE`, `STILL WORKING` or `USER NEEDED`, winning over an earlier `DONE`. Status replies open with a tl;dr: step with spec, PR and instance links, blockers, owner actions (or "nothing"), open questions. Reports naming an automation change (skills, hooks, settings, prompts, gatekeeper or board rules) include its PR `/files` link. Past ~150K tokens, offer a compact command with the summary to keep.
- **Landing.** Once the last verdict is satisfied and triaged with no core finding open and the ledger is updated, `approvals.py land <pr> --wait` marks it ready and lands it with every landable PR, with no gate step; it merges only when the newest verdict covers the head, a queue's batch check is green, and any go the risk asks is on that head.
  <!-- rule: carried-verdict --> Any commit after the verdict needs a pass, unless the head has the verdict's tree or only takes the base in with no hand edit (references/approvals-and-merge.md, Carried verdicts); a triage or comment is no verdict.

## Triage

Judge findings by real use (loop.md § In use), not hostile inputs. **Path**: core (every run), edge (real, rare), theoretical (never produced). **Cost**: silent (wrong result, lost data, leak) or visible.

| Path | Silent | Visible |
|---|---|---|
| core | fix now | fix now |
| edge | fix if a one-liner, else fail-fast guard + ledger | ledger |
| theoretical | reject, one line why | reject |

A fail-fast guard turns a silent wrong answer into a loud boundary refusal (`ponytail:` comment). A rejection is one PR-body line. When the same class of finding returns in a second review pass (another race, lock, validation, or atomicity edge case in the same area), stop stacking point guards and rethink the underlying design so that failure class cannot occur (reorder so invalid or tentative state is never published, unify single-source validators, or narrow the state machine); a new mechanism or repeated fix gets one note/ADR naming the class and mechanism, built once. Spec-contradicting findings may fix the spec. The ledger (`ledger.path`, default `docs/ledger.md`) takes one line per entry (what, where, guard, when it matters, issue), written in the fix commit and read first by the verifier (no re-reports). Place every real unfixed finding before reporting: inside acceptance, keep the issue open and close a sub-issue for the done part (`Part of #n`); outside it, file a new issue; in another repo, file there too ([issues.md](issues.md), Placing what a PR leaves unfixed). Rejected findings get no issue.

## The pass budget

<!-- rule: cap-line -->
The loop owns the pass budget: 3 passes by default (`workflow.max_passes`, `.agents/loop.yml`), unread by the gatekeeper (`SATISFIED: no` fails `check merge` at any pass). Pass 1 reviews the full diff; later passes, since the last report (R4). `loop.py brief` stops past the one scoped pass without an owner extension; unlandable `verifier.cross_family`, force-pushed, and merge-only (incl. conflict-fix) passes after a satisfied pass don't count. A blocker/major left at budget: fix + one scoped pass, narrow and file the rest, escalate, or park. Each approver comment opening with `Approved: pass` and `By: owner` (optional `Pass: <n>` or `<details>`; revoked by `Withdrawn: pass`, `By: owner`) grants **+1 pass** (never unlimited). Under a standing owner delegation, a coordinator may record `Approved: pass` (`By: owner`) directly with the delegated reason when converging on bounded findings; escalate to the owner when not converging or crossing an owner-only boundary. Replacement PRs never reset the budget; record the go on the existing PR. Below budget, unsatisfied retries; satisfied lands at any pass. Adds no risk or owner stop.
