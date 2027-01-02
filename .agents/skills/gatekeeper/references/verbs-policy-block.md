# The policy block and its rules

Read when a rule of the policy refuses a change, or to change the policy. A section or name cited here without a file is listed in the
index, [verbs.md](../verbs.md).

## The policy block and its rules

The policy file, `.gatekeeper.yml` (references/policy-keys.md beside SKILL.md has every key), YAML, holds the owner's standing policy, checked against SCHEMA: a
value of the wrong type, a near match to a known key, a top-level section it doesn't know or an unknown key under `risk`,
`land` or `checks` is refused, naming the key, and an unknown key elsewhere warns and is left out; `min_pack` names the
oldest gatekeeper that may judge by the file (policy.md, A policy newer than the gatekeeper). `checks` holds the repo's check
commands (`gate`, `steps`, `machine_exit`, `required`, `affected` and the rest); `loop` holds `required`, `local_ci_env`,
`pre_land` and `head_proof`; `mutate` holds `inconclusive_exit` (mutate.py's); `spec` holds `auto`; `risk` holds `levels`, the table of risk levels lowest first, each with `name`, `label`, `when`, `spec`, `merge`, `reviewed_by` and `angles` (above), and `rerun`, whether `check merge` and `land` need an
independent rerun of the head's selection on its tree (default false at every level: a repo turns it on once a workflow pushes the rerun record): a
record of `local-ci --record --rerun` on origin that an app pushed (a CI run on the head) or that a verifier pass on
the head names on a `Rerun: <record commit>` line (a fresh session the verifier started), never the worker's own
record (rerun_gap).
A `spec` value (policy-keys.md, The `spec` value; `spec.auto` below is its legacy spelling, `true` for `auto`) that
is a list approves by policy, with no record or label, the spec of an issue of each kind it names:
`bug`, labelled a bug; `follow-up`, carrying a `Found while #<n>` line in its body (a follow-up an agent raised);
`sub-issue`, a native sub-issue of an epic with the owner's current spec record and `approved:spec`, opened by an
account GitHub's collaborator permission gives admin, maintain or write. A high-risk one is still built; its merge
waits for what its level asks. `spec.auto: true` approves every spec the same
way, epics included, except one opened by an account without write access, or one rated before the build at a level
whose `spec` is `approval` (by default `high` there: the risk rule on the labels of the issue and the PR and the PR's
files, at `check build` the files pushed so far): those need the owner's record and label, and `check` says why. A
level asking `approval` of the spec holds a spec a `spec.auto` kind covers too. Under `spec.auto: true` the risk rule
holds the spec instead of the merge by default, since the owner approved the change before it was built; `risk:high`
and the `verifier` term still hold the merge. The list may also
hold a `paths` term (`- paths: [mise.toml, docs/**]`), globs as a rule's `paths` are: it approves by policy the
spec of an issue labelled `spec:paths`, which the lead adds to declare that the change stays inside them, since the
gate can't tell that from the spec alone and the setting alone would approve every spec until its merge. `check build`
and `check merge` judge it on the issue's and the PR's labels and every path the PR touches, at `check build` before
the PR the branch's files so far: it approves only while every path matches a glob, a moved file's old name as well
as its new one, so a rename across the boundary either way voids it; GitHub gives the whole file list and every old
name; neither carries `risk:high` nor the risk rule holds (its `verifier` term too, once a review is read); and the
issue's author can write to the repo. Otherwise the owner approves the spec, and `check` names why, the files outside
the globs included. The label without the term approves nothing. Without `auto`, or
with `false` or an empty list, the owner approves every spec, and the gates are the merge approval of a change whose level
asks `gates` of the merge.
Whatever `spec.auto` says, a migration row's issue that nothing above covers is covered by its parent's approval: a
native sub-issue whose body opens with `Part of #<parent> (row <name>)`, naming that parent, whose spec carries
`approved:spec` and a current record as a direct link's would (an approver's), opened
by an account that can write to the repo, where neither the issue nor the PR carries `risk:high` and neither the risk
rule nor the top level's rule holds on the PR's files. `check` names the parent and the row it credits, or the piece
missing from a row it doesn't; the verifier checks the row against the parent's table.

A rule (a `risk.levels` row's `when`, `plan`, `signoff`) is a section of terms, any one of which matches: `always: true`; `labels`,
label names matched exactly on the PR and its issues; `paths`, globs matched on the PR's files; and in a `risk.levels` row alone
`verifier: true`. A PR touching a path of the top level's rule rates that level (`critical` by default)
whatever its labels and the verifier's `Risk:` line say, and by default only an approver's go
on its head (`approve merge <pr> --head <sha>`) lets it merge, into any branch, so `check merge` and `land` wait for it, and the label is no go; files it can't read hold. A list holds strings. The gate reads the keys, never the words of a rule, so a path or
label can never read as a term. A glob matches every path the PR touches on either side of the change: a
deleted file's, and a renamed or copied file's old name as well as its new one. Paths it can't judge, past the one
page of files it reads or an old name GitHub won't give, hold. The `plan` rule asks
for the owner's plan approval, and has no `paths`, since a plan comes before the change. A `bot_lanes.<login>` section,
such as `bot_lanes.dependabot[bot]` with `paths` uv.lock and **/package.json, lets that bot's PR merge without a verifier
review, under its default `verifier: exempt`, when every commit is the bot's (author, and a committer that is the bot or no account) and each file it changes, none renamed or copied,
matches one of its paths (exempt); with `branch: renovate/` it names an updater opening PRs under a person's token by
its head branch instead, and a `verify` label refuses either; without one, every PR needs the review. Its `verifier`
says what the lane owes the review: `exempt` (the default) none, `required` no exemption, so the PR follows its risk level's `reviewed_by` (its `waive`
still applies), and `tag-pin` none only for a pin to a released tag byte for byte (`pin_target`), never on who committed. The `signoff` rule says whose change the
owner signs off in use after it lands: `check merge` needs the PR to link each issue it matches, or whose spec has a
line `Sign-off: owner`, with `Implements #<n>`, which leaves it open for the sign-off, and every other issue with a
closing keyword (`Part of` suits both); without a `signoff` section no keyword is checked and `Implements` is a link like
`Part of`. Once a PR merges through `land` or `auto-land`, each issue it links with `Implements` moves to the
board's `Sign-off` column (or the one `tracker:`'s `board` maps it to); a board that can't take the move is a line, never
a failure. `verifier` holds at the merge (under `spec.auto: true` too, since the verdict comes after the build) when the
verifier judges the change high: the highest `Risk:` of the verifier's passes since its last `Scope: full` pass (its first pass counts as one), by
a trusted account (passes), is `high`, any word but `low`, or missing, and the hold quotes it. A head no pass covers yet keeps the risk
the passes on earlier heads give, and waits for its review; a PR with no pass at all has no judgment. A `risk:high` the gate added for that term comes with a
comment saying so, and the gate takes the label off once a later `Scope: full` pass says `Risk: low`, unless it was added again
after that comment, which is a raise only the owner lowers. Paths in the same rule hold whatever the verifier says.
The board's `Risk` field follows the label and the verifier's word, and a field at `High` adds the label (flag); the
label stays the gate's only input, and a board it can't reach is a line, never a failure.
The spec is the issue body, or its last comment whose first line is `## Spec`, where a tool owns the body. A soft gate against a forgotten step, not a security boundary: the agent holds the same
credentials as the person. .gatekeeper.yml's components and extra categories are the keys of its `tracker:` section's
`components` and `categories` (tracker_settings). Reads and writes through `gh`. Stdlib, and PyYAML for the policy
file (SKILL.md § Settings says how it is delivered).
