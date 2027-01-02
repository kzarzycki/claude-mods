# lint-issue

Read before linting an issue or a spec, or changing `issue_lint`. A section or name cited here without a file is listed in the
index, [verbs.md](../verbs.md).

## `lint-issue`

`lint-issue` runs `scripts/issue_lint.py` on one item: an issue by number, read through the tracker port (its title,
body, labels and comments, so a `## Spec` comment is the spec it lints), or a text from `--file` or `--stdin`, whose
first line is its title when it is a `# ` heading (else `--title`). `--labels` replaces the labels read. The policy
is read as every verb reads it: the `issue_lint` section (policy.md) and the `tracker:` section's labels, which LBL-001
checks against; a text linted outside a checkout has neither. `--stage auto`, the default, lints a spec when the item
carries `approved:spec` or a `size:*` label, has a `## Spec` comment, or has an `Acceptance` or `Before merge` heading,
and an intent otherwise. Each violation prints as `<severity> <rule>: <message>`, then one summary line; it exits 1 on an
error, or on a warning under `--strict` (which also makes LBL-001 an error in an intent), else 0. `--creating` adds the
creation check, LBL-003, for a caller about to file the item.

`--json` prints the Stage 2 spec verifier's input instead, `{schema_version: 1, item, stage, spec_source, spec_sha256,
labels, sections, signoff, ok, exempt, violations}`: for an issue `spec_sha256` is the digest `approve spec` records,
`texted(spec_holder(issue))`, so a verdict bound to it (issue_lint.py's `Spec Verdict (<verifier>, pass <n>)` record,
its `Spec: sha256 <64 hex>` line) is void once the spec changes; for a text, the digest of the body it lints.
`--post-comment` (an issue only) keeps one comment whose first line is `<!-- issue-lint -->`: posted when there is none
and the lint found something, edited in place through the tracker port when its text changed (to a pass once the
violations clear), left alone when it says the same (CRLF, a leading AI banner or the home path's masking aside). It
never repeats what it flags: a deny-list term (HYG-001) or a path, host or address (HYG-002) is named by its kind
and line, `(redacted)`, and no line quotes the item's text; a label naming a deny-list term leaves it the rule ids.
An issue created before `issue_lint.since` is reported exempt, `since:<date>`, in the text and the JSON alike.
A `## Spec` comment is found as the gate finds it (`issue_lint.first_line`: a leading `> 🤖 AI` line with any
words after it skipped, CRLF read as LF), so `spec_sha256` and `approve spec` always name the same text.

### Title (INT-003)

A warning, at either stage: the title's clause, after an optional `E18 —` or `E07-03 ·` ticket number and a one-word
`<area>:`, opens with a verb of `issue_lint.py`'s `IMPERATIVES` (an optional `re-` aside). Add a verb the list lacks
there. A `Flaky:` or `Nightly red` title is exempt, as is an empty one (INT-001's). `--strict` turns it into exit 1.

### Framing (FRM-001)

The spec of a `kind:enhancement` of `size:M`, `size:L` or `size:XL` (an epic's too) needs a `## Framing` section with
three points, each a bullet, bold line or subsection opening with its name and saying something: `Prior Art /
Adopt-vs-Build`, `Generalization & Boundary`, `YAGNI`. A `kind:bug` of any size, `size:XS`, `size:S` and every other
kind are exempt. Under `mode: enforce` it also holds a spec approved before the rule: set `issue_lint.since` to let older
issues through, since adding the section to one voids its approval.

### `issue_lint` at the gate

`approve spec <n>` (before it posts `Approved: spec` or adds the label) and `check build` (on every issue the PR
closes, or the one `--issue <n>` names) lint each spec at the `spec` stage under the `issue_lint` section of the
base's policy (policy.md), the labels checked against `tracker:`'s as `lint-issue <n>` checks them. `mode: off`
runs nothing. `warn`, the default (#5776), prints each finding on stderr, `#<n>: issue_lint <severity> <rule>: <message>`, and
changes no exit code. `enforce` makes each error a refusal on stdout in the same words, then one line naming
`lint-issue <n>` to recheck: `approve spec` exits 1 posting nothing and adding no label, `check build` exits 1 among
its other refusals and claims nothing; a warning still goes to stderr. An issue created before `issue_lint.since` (both read as instants in UTC, an offset honoured) gets
one stderr line, `#<n>: issue_lint grandfathers it: …`, and passes; one with no creation date is linted. An exempt
issue (`wayfinder:*`, `exempt_kinds`, `exempt_labels`) passes silently, and an epic is held to its own profile. An
approval adopted from the owner's label at `check build` and an `approve spec --withdraw` lint nothing: the first was
given on the tracker, and `check build` lints that spec itself.

`check setup` refuses an `issue_lint.since` that is no ISO 8601 date, under the policy group. Where the tracker
adapter is `github` (the default), the repo has `.github/ISSUE_TEMPLATE/` and github-tracker's `issue_forms.py` is
installed, it runs `issue_forms.py --check` at the repo's root and reports a non-zero exit, with the script's output, as
a problem (exit 1); any of the three absent, it runs nothing and fails nothing.
