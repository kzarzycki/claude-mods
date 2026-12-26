# Independent rerun and dependency bumps

Read for a level's `rerun` or dependency bumps by risk tier. A section or name cited here without a file is listed in the
index, [policy.md](../policy.md).

## Independent rerun

A record (`loop-gate/<tree>-<key>`) proves a run of a command on a tree, not who ran it: workers share one forge
account, so a record branch pushed by hand counts for as much as one the gatekeeper pushed. For a change rated at a
level with `rerun: true` (off by default at every level; a repo with a workflow that pushes the record turns it on for `high` and `critical`), a red the nightly finds is found too late, so its merge
needs its selection run again where the worker has no control. The rule in inputs and results:

- **Input:** the head's tree, and origin's records on it made by `local-ci --record --rerun`, which runs the
  `checks.changed` selection against `--base`, else the merge base (the full gate without it), reusing no
  pass, and names `LOOP_RERUN` in its command and `Env:` line, so its record is keyed apart from the worker's and a
  branch of that name already on origin makes it fail rather than reuse it.
- **Result:** the merge passes when one such record either was pushed by the CI's app (the forge's newest push to
  its branch set it to that commit, from the app account `risk.rerun_pusher` names, by default
  `github-actions[bot]`, the workflow token), or is named by its commit on a `Rerun: <commit>` line of a verifier
  pass on the head, or on an earlier head whose verdict the head carries (a fresh session the verifier started, in a
  repo with no CI, pushed it; `loop.py brief` tells the verifier so there, and `report` warns on a high-risk report
  there that names none). A named record counts only when it is of the head's tree, so a carry to another tree, as by
  `patch-id` (verbs-records.md), needs a rerun of its own. Otherwise `check merge` and `land` refuse, naming what is
  missing. A level with
  `rerun: false` keeps the worker's record as the proof, and so does a PR that owes no verifier pass: an exact
  revert, a bot's PR and an incubating PR that waives the verifier.

In a repo with CI the rerun is two jobs, so the PR's code never runs with a token that can write. The first, with a
read-only token, runs `check rerun <pr>` (`rerun: needed`, `done` or `not needed (<why>)`, by the rule `check merge` applies, the
one step on a head that needs none),
then, where needed, `local-ci --record --rerun --no-push`, which makes the record commit, keeps it as a local branch
and names it, and hands it on as a git bundle. The second, holding the write token, needs the first's success,
checks out and runs nothing of the PR, checks that the bundle holds one branch, `loop-gate/<the head's tree>-<key>`,
whose commit holds the head's tree with the head as its one parent, and pushes it; on a fork's PR, which gets no
write token, it says so in one line and pushes nothing. Its triggers include the PR's labels and reviews, since a
`risk:high` label or a verifier's `Risk: high` can raise the rating after the push.

What it does not stop: in a repo with CI, the PR's own code decides the first job's result and the record it hands
on, so a PR whose code fakes a green run still gets its record pushed; what the split stops is that code pushing
anything else, or a record of another tree, with the write token. A workflow file a same-repo PR edits runs in place
of the base's, so such a PR can change both jobs; the verifier reads that diff, and a project whose CI pushes records
keeps its workflows under a `risk.levels` rule's `paths`. Only one account's push counts, `risk.rerun_pusher`'s: a repo whose
workers push with that same token (an agent run inside the CI, whose token is the workflow's) gets no independence
from this route, since a worker's hand-pushed record is then that account's push too; name another app there, or
leave such a repo on the verifier's `Rerun:` line. With no CI, a verifier pass is a review by the shared
account, so the gatekeeper trusts the verifier's `Rerun:` line as it trusts its `SATISFIED:` line. Signed attestations
are #2143's Not now.

## Dependency bumps by risk tier

A patch or minor bump lands on its checks (and, in a `verifier: required` lane, the review its level's `reviewed_by` asks); a major bump, a core runtime change or a security-sensitive package waits for a person's approval. The tier is a label, so one rule covers every bot: `risk:critical` on a PR, or on an issue it names, rates the PR `critical` (a `critical` level's merge is an `approval` by default), a person or an allow-listed bot may set it, and the gate never removes it. To set it up:

- keep the pin files (`apm.yml`, `apm.lock.yaml`) in no `risk.levels` rule's `paths`, so a bump's size, not its files, rates it;
- give the pack bump a `bot_lanes.pack-bump` lane with `verifier: required`;
- have Renovate (a package rule per major or security-sensitive package) and the pin updater (`pin_update.py`) (a pack pin moving by a major, or by a minor under 1.0) label such a PR `risk:critical`; `labels.py` syncs the label.
