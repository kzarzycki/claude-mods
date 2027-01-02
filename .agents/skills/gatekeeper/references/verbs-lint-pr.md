# lint-pr

Read before linting a PR's text, or changing `pr_lint`. A section or name cited here without a file is listed in the
index, [verbs.md](../verbs.md).

## `lint-pr`

`lint-pr` runs `scripts/pr_lint.py` on one PR by number, under the policy of the base it merges onto, or on a body from
`--file` or `--stdin`. It checks what the text says, never whether the change may merge. Each violation prints as
`<severity> <rule>: <message>`, then one summary line; it exits 1 on what the merge would refuse under `pr_lint.mode`, or
on any violation under `--strict`, else 0.

- **DOOR-001**: the body has one readable `**Door:**`, `two-way` (a revert walks the merge back) or `one-way` (nothing
  does). Explanation may follow on the line (`**Door:** two-way; a revert restores the old text`) as long as it names
  one door. The field may be a line, bulleted or nested, a `### Door` heading over its value, or a table's `Door` row or
  column. Code blocks, HTML comments, quotes and other prose hold no field. Missing, empty, the template's placeholder,
  both doors, two fields that disagree, any other word, and a body that could not be read are all refused. Whether a
  one-way PR needs an approval is no lint rule: `check merge` and `land` ask one (verbs-approvals.md, A one-way change).
- **EVD-001**: the body has a `## Evidence` section with content, unless the PR's incubation or bot lane waives it.
- **DEV-001**, a warning: the `Spec deviations:` line says `none`, or links the owner's decision on each deviation. The
  loop's `brief` refuses on the same function. A base with `spec.required: false` asks none.
- **PAR-001**, a warning: each closing issue of the PR has a native parent issue (or is a hierarchy root: `kind:goal`,
  `kind:promise`, native `Goal`/`Promise` issue type, `triage:inbox`, or configured under `hygiene.goals` /
  `hygiene.triage_inbox`), checked via `hygiene_report.check_closing_issue_parent`.

`--post-comment` keeps one comment whose first line is `<!-- pr-lint -->`, posted and edited as `lint-issue`'s is; it
quotes nothing from the PR. `--json` prints `{schema_version: 1, item, door, ok, exempt, violations}`.

### `pr_lint` at the gate

`check merge`, `land` and `check ready` call the same function, on by default with no `pr_lint` section: under `mode:
enforce`, the default, DOOR-001 is one more refused proof; `warn` prints it on stderr; `off` asks nothing. EVD-001 is
refused whatever the mode. A PR outside the loop (`land.require_trail: false`) is judged by neither, as for every proof.

Exempt from DOOR-001 and DEV-001: a bot's PR (`exempt_bots` narrows it to the bots it lists), and a PR on a
`bot_lanes` entry's `branch` changing only that entry's `paths` (a moved file's old name counts), which is
automation opening PRs under a person's login. For those `lint-pr` reports nothing, while the merge still asks the
evidence it always did.

### In CI

Run `lint-pr <n> --post-comment` where the repo already lints or judges a PR on `opened` and `edited`, with a token that
may comment, checking out the default branch only. An approvals workflow that runs `check merge` holds the rule with no
change of its own, since that call lints too.
