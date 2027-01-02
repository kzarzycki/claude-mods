# Policy

`.gatekeeper.yml`, pure YAML at the repo root beside `.mergify.yml`, holds the gatekeeper's policy, which
`approvals.py` reads, so a team that takes only the gatekeeper writes no loop file; `.agents/loop.md` keeps the prose
for people and agents: why a path is critical, how to judge a finding, the risk criteria in words. The loop's
operational settings are not policy and live in `.agents/loop.yml` (Operational settings, below). `uv run --python '>=3.11' approvals.py check setup` is a consumer's gate on a pack upgrade: it reads the policy this way and
scans the repo's mise config and workflows for a pack script run without `uv run` (README § Upgrading the pack). `approvals.py check policy` reads only the policy, as every loop step does, and exits 1 with the refusal `land` would print (a legacy Markdown layout, a value off this pack's schema), so a cloud session started on a release newer than the repo's pin stops before it builds (#4364). `approvals.py` reads the file
from the base's copy on `origin/<base>`, never the checkout's: the base the
PR a command acts on merges onto, the ref `land` builds on (`check`, `land`, `local-ci <pr>`,
`approve merge`, `brief`), else the default branch. `land` fetches the base before
it reads the policy (what it needs of the place it runs, its key, which drafts to ready) and reads it again after
its fetch under the landing lock, so a policy another land changed meanwhile decides the batch:
it places the land again (refused, the lock released, where the base now needs what the place it
runs lacks; signed with the key it now names), and a draft it readied that the new policy would not
ready goes back to draft. A failed fetch before the lock readies no draft. So a PR can't
loosen its own gate and a checkout behind its
base can't hold an old one: a working-tree copy that differs gets one line naming the file and
both commits, and only a checkout without that ref (no `origin`) reads its own, with a line
saying so. The working tree's copy is read otherwise only by `check setup`, `queue-config`, `timeouts` and
the agent runner's `loop_config.py check` (pre-commit), and by `local-ci` and `affected-tests` where `origin/<base>` has no
`.gatekeeper.yml` yet (the PR that adds it), saying so once. A PR that changes the gate is therefore gated, recorded and landed under the base's
gate, and its own applies from the next PR on. A key, section or value the pack has removed (such
as `loop.delegate`, `land.where` or a level's `merge: owner`) is a problem in the policy a change
writes, not in the one it is judged by: every read of the base's copy drops the key or section, or reads the
value as its replacement (`owner` as `approval`), with one `ignored:` line on stderr per run naming it, its issue
and the fix, and only `check setup` refuses it, in the working tree's copy, naming it, whatever the base sets. So a
PR that bumps the pack and deletes a removed key runs every loop step under the meaning it lands with, and a
policy that still sets one can't merge where CI runs `check setup` (#3428). The file is YAML because a person
reads and edits it by hand as `key: value` under section names, a list one item per line,
and it is typed (a boolean, a number and a list are each their own kind, so none is a
string the reader guesses at). A string needs no quotes unless YAML would read it otherwise:
one that starts with `*`, `&`, `!` or `[`, holds `: ` or ` #`, or reads as another type.
YAML 1.1, which PyYAML follows, reads `yes`, `no`, `on` and `off` as booleans and `1.10` as
the number 1.1, so `approvals.py` matches each value's type exactly and refuses, naming the
key, a value or name YAML read as something else: quote it. A value names a thing (a label,
a glob, a skill, a branch, a kind of spec), never a rule in words: which specs the policy
approves is a list of kinds, not a phrase such as `auto unless risk` whose meaning lives in
the reader, so a person reads the policy off the file and may name any part of it.
`approvals.py` refuses, naming the key, a near match to a key it knows and a value of the
wrong type, so a mistyped setting is never read as a rule nobody wrote; a repo without the file has no policy, and
every key's default holds.

### A policy newer than the gatekeeper

A key this gatekeeper doesn't know may be a merge rule a newer pack added, so it fails closed (#5246). An unknown
top-level section, or an unknown key anywhere under `risk`, `land` or `checks` (a `branches:` entry's too, whichever
base the PR merges onto), is refused with one line naming the key and saying to update the pack: `check build`,
`check merge`, `land` and `record` exit 1 and judge and record nothing, and so does every other verb that reads the
policy (`auto-land`, `check policy`, `affected-tests`). `hold` alone goes on with the line as a warning, so an old pack can still stop work. An unknown key
of any other section is said once per run on stderr and left out, and the run goes on.

`min_pack: <version>`, at the top level, is an optional floor for what a key's name can't show, such as a changed
meaning: a gatekeeper older than it refuses the same way, naming the version it needs. A copy that names no version
is refused too, since it can't show it is new enough. The version comes from the `.claude-plugin/plugin.json` above
the script, which a copy installed under `.agents/skills` doesn't have, so set `min_pack` only where every caller runs
the gatekeeper from a plugin install or a clone of the pack. `check policy` shows whether a copy passes.

## Three scopes: hygiene, workflow, merge authority

What holds a change sits in three scopes, each configured where its owner can change it:

1. Commit and push hygiene, universal: `hold_guard` (an owner's `loop:hold`) and the secret guard run on every
   branch of every checkout, whatever a developer's opt-out or ignore list says.
2. The loop's workflow, per developer and per branch: `workflow.enabled: false` in `.agents/loop.local.yml` turns the loop off for a developer, `push_merge: off` and `poll_loop: off` in
   `.agents/guards.local.yml` turn its two guards off for a checkout (#4595), and `ignore_branches` in the pack's separate guards package's
   settings (`.agents/guards.yml`, `.agents/guards.local.yml` or the home layers, the highest layer that sets it winning, `[]`
   clearing it) names branch globs (`spike/*`, `project/*`) where they stand down: `push_merge_guard` lets a push of
   such a branch through without asking the forge, and the heavy-run hook lets local runs through. A file the guards
   can't read for sure keeps them on. A detached HEAD is never ignored.
3. Merge authority, per base: `.gatekeeper.yml` read from `origin/<base>`, with its `branches:` entry for that base
   and `spec.required`, decides what a PR into that base needs; neither a developer's opt-out nor an ignored
   branch changes it.

## Keys

Every key, `tracker:` included (`spec`, `checks`, `risk`, `land`, `land.needs`, `incubating`, `issue_lint`, `pr_lint`, `breakglass`,
`bot_lanes`): [references/policy-keys.md](references/policy-keys.md).
An explicit `bot_lanes.<login>.waive`, `[]` included, replaces a `verifier: tag-pin` lane's default waivers.

## Where each setting lives

GitHub's own settings against `.gatekeeper.yml`'s: [references/policy-settings.md](references/policy-settings.md).

## Per-target-branch policy: `branches:`

[references/policy-branches.md](references/policy-branches.md).

## Capability tags: `land.needs` and the environment's offers

With Operational settings and A PR head's lint: [references/policy-land-needs.md](references/policy-land-needs.md).

## Independent rerun

With Dependency bumps by risk tier: [references/policy-rerun.md](references/policy-rerun.md).

## Migrating from `docs/agents/*.md`

[references/policy-migrating.md](references/policy-migrating.md).
