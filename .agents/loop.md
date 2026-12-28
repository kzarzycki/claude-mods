# Loop facts

The `engineering-loop` skill reads this file at every step but the gate; `AGENTS.md` turns the loop on. No script reads a setting here: the policy is `.gatekeeper.yml` and the loop's operational config `.agents/loop.yml`.
Replace each prompt with this project's fact; keep the headings.

## Owner

kzarzycki

## Proof on a branch

A session with the changed mod loaded: `claude --plugin-dir plugins/<mod>`, or the
`e2e/run.sh <suite>` suite that covers it, whose output says what each check saw.
`mise run check` is the rest.

Keep this line: a demo goes on the PR through the `demo` skill's script; when it refuses, stop and report.

## Acceptance references

In order: what a real Claude Code session does (an e2e suite, or a session started with the
mod loaded), Claude Code's mod API docs and `claude plugin` output, then the owner's report of
what they saw.

## Approvals

<<<<<<< before updating
Only people approve; the rest is the standing policy in `.gatekeeper.yml`, which `mise run loop:approvals` evaluates. The owner has given standing
approval for every spec and every merge, so the loop doesn't stop for a label
on work the owner already approved:

- `spec.auto: true` and `spec: policy` on each level approve every spec, epics included. A spec
  opened by an account without write access still waits for the owner, since
  the pack keeps that rule.
- The `high` row of `risk.levels`, `{spec: policy, merge: gates}`, lands a high-risk PR on its
  gates. A PR rates high when `risk:high` is on it or its issue, the row's `when`
  matches, or the verifier's cap was reached unsatisfied (the
  engineering-loop skill's SKILL.md, Approvals and proof, has the full rule).
  The rating still shows as `risk:high`, and the pack still requires a
  default-tier verifier verdict for it, so standing approval doesn't skip review.
- `critical` keeps the pack's default, the owner's own go on the head. No
  paths rate critical, so only the `risk:critical` label does.

Withdrawing the standing approval is one edit to `.gatekeeper.yml`, through
this loop.

The `high` row's `when` decides what shows as `risk:high`. `verifier: true` rates a
change high when a verifier pass said anything but `Risk: low`, until a later
`Scope: full` pass from the same verifier family (Claude or Codex) says
`Risk: low`; each family's history counts on its own, and a low pass on only a
delta since then leaves it high. The paths rate high on their own: CI's workflows and rulesets under
`.github/`, `CODEOWNERS`, this file, `.agents/loop.yml` and `.gatekeeper.yml`, since each decides what
the gates require and who approves. A `when` also takes `labels` (such as
`size:XL` or `area:<name>`, one per line) and `always: true`. `workflow.max_passes` in
`.agents/loop.yml` changes the verifier's pass cap from the skill's default, and a `plan`
section with `labels` asks for the owner's approval of a matching plan.
Required reviews go in branch protection, which the loop obeys. The repo has no
`CODEOWNERS`: GitHub would ask its owners to review every PR the loop opens.

Renovate (`mise run deps:renovate`) labels `verify` the updates an agent
reviews: the template, the agent packages and every major. Its routine group
runs on the developer's token, so its PRs are the developer's and a verifier
reviews them too. The commented `bot.renovate` entry in `.gatekeeper.yml` exempts
them instead: it names Renovate by its `renovate/` branch, and holds only when
every commit is the developer's (`deps:renovate` sets Renovate's git author to
your git identity) and every file matches its `paths`.
=======
Only people approve; the rest is the standing policy in `.gatekeeper.yml`, which
`mise run loop:approvals` evaluates. `spec.auto` with `bug`, `follow-up` and
`sub-issue` approves the spec of a bug, a `Found while #<n>` follow-up, or a writer's sub-issue of an epic the
owner approved; any other spec waits for the owner. A PR lands on its gates
unless it is high risk: `risk:high` on the PR or its issue, the `risk` rule
matches, or the verifier's cap was reached with a blocker or major open. A
high-risk merge waits for the owner's `approved:merge` label, added after the
head's push.

The seed's `risk` rule lets the verifier judge every change and keeps a few
paths the owner's whatever it says. `verifier: true` holds when the verifier's
newest pass on the head says anything but `Risk: low`, so the owner sees only
what no check can settle. The paths hold on their own: CI's workflows and
rulesets under `.github/`, `CODEOWNERS`, `.gatekeeper.yml` and the loop's
`.agents/loop.yml` and this file, since each decides what the gates require and
who approves. `risk` also takes `labels` (such as `size:XL` or `area:<name>`,
one per line) and `always: true`, which holds every merge for the owner.
`cap: <n>` under `loop` changes the verifier's pass cap from the skill's
default, and a `plan` section with `labels` asks for the owner's approval of a
matching plan. Required reviews go in branch protection, which the loop obeys.
The template ships no `CODEOWNERS`: GitHub would ask its owners to review every
PR the loop opens. Keep paths to a team with a push ruleset instead, and ask
someone for a review by name when it needs one.

Three settings the seed leaves out of `.gatekeeper.yml` change this. `auto: true` under `spec`, in place of
the list, approves every spec by policy, epics included, except
one the `risk` rule matches or one opened by an account without write access,
which waits for the owner; the rule then holds the spec instead of the merge,
so that merge needs no `approved:merge`, but for its `verifier` term, which the
gate still judges at the merge. A `signoff` section, read as `risk` is, has
the owner sign off a matching change in use after it lands: its spec says
`Sign-off: owner` or `Sign-off: none`, and its PR links the issue with
`Implements #<n>`, which leaves it open for the sign-off. `require_trail: false` under
`land` lets a developer who sets `workflow.enabled: false`
in `.agents/loop.local.yml` keep their PRs out of the loop: a PR with no loop trail
passes `loop:approvals`, its author merges it, and no risk rule holds it.
Renovate (`mise run deps:renovate`) labels `verify` the draft PRs an agent
reviews: the `copier` template, `mise.toml` tool updates (including `github:microsoft/apm`),
security-sensitive packages, 0.x minors, and every non-pack major. Agent-pack pin updates
(`apm.yml`/`apm.lock.yaml`) open as ready automerging PRs on `renovate/agent-packages` without
`verify` and land under `bot_lanes.renovate-pack-bump` (`verifier: tag-pin`, `waive: [evidence]`)
once CI and the tag-pin proof pass. Routine third-party non-major updates run on the developer's
token under `bot_lanes.renovate` (`renovate/`, `verifier: required`, `waive: [issue, evidence]`):
every commit must be the developer's (`deps:renovate` sets Renovate's git author to your git
identity), every file must match its `paths`, and a cross-family verifier still reviews them. The
`risk` rule still holds a match on its own paths, so a workflow update keeps waiting for the owner
until `.github/**` narrows to what it means to keep, such as `.github/rulesets/**`.



CI narrows a pull request's and a push to the default branch's check when `.gatekeeper.yml` sets
`checks.changed`: the `affected` job runs `approvals.py affected-tests`
in place of the check: parts, and a nightly run of the full parts opens an issue naming
the merges since the last green when it ends red. Set your selector's command there; this project's seed sets none. Without `checks.changed` every gate
runs the full check, so a project with a weak selector can comment it out while the selector is fixed.
>>>>>>> after updating

## Risk criteria

A change that widens what a model can make a mod do: code-mode's repl scripts, calls through
`$.tool.call` (Claude Code's deny rules don't bind them), or a mod reading or writing another
mod's state or settings.

## In use

The owner's own Claude Code sessions, the interactive ones and those Omnigent starts, with the
mods installed from this marketplace. The repo is public, so anyone may install them. A mod runs
inside Claude Code with the session's access, and model output, tool results and other mods'
calls reach it, so a finding is judged by what a session hits and by what such input could make
the mod do.

## Worktree

`git worktree add ../claude-mods--<branch> -b <branch> origin/main`, then `mise trust && mise run setup:dev`.
Before removing one, end any session started with `--plugin-dir` pointing into it.

## Ledger

README.md § Not done or not verified

## Verifier checklist

None

## Never on GitHub

The repo is public. Never: client or employer data, session transcripts or tool output from
work sessions, credentials or API keys (the decision-model keys included), or paths and hostnames
of private machines. Write a made-up example that shows the same behaviour instead.
