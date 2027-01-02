# Verifier angles

An angle is an extra, independent verifier pass with one subject (security, migrations, performance), run only on the PRs that trigger it. The verifier's usual pass is the `functional` angle: every PR gets it, and nothing here changes it. No angle is on by default.

## Declare one

In the repo's committed `.agents/loop.yml`, and nowhere else (`loop_config.py check` refuses it in a personal or local file):

```yaml
verifier:
  angles:
    security:
      enabled: false              # the default
      skill: security-review      # an installed skill's name, a path in the repo (a folder or its .md), or none
      triggers:                   # any one is enough
        paths: ["**/auth/**", "**/passkey*", "**/webauthn*", "**/oidc*", "**/rbac*", "**/crypto*", "**/sudo*",
                "**/secret*", "**/cors*", "**/csp*", "**/proxy*", "**/orders/**", "**/payments/**"]
        diff_patterns: ['verify\s*=\s*False']   # regexes, searched in each added line
        labels: [security]        # on the PR or an issue it closes
        risk_levels: [critical]   # the PR's level in .gatekeeper.yml's risk.levels, by exact name
      skip_label: security:skip   # on the PR: skips the angle when it triggers
      model_floor: <model id>     # the least capable model that may run the pass
```

A new angle is a new entry and a skill; no script changes. `*` in a glob crosses `/`, `**/` also stands for no folder, and case counts. `diff_patterns` never sees a deleted line, so cover the folders whose deletions matter with `paths`. An enabled angle with no trigger, an unknown key and a pattern that does not compile are refused, since each would be a review that silently never runs.

Turn an angle on only once the pack release that has it is pinned: an older `loop_config.py` refuses the `verifier:` key.

### Example: a UX angle

`ux-review` walks the flow a diff changes and reports what got worse for whoever uses or runs it. Name the folders that
hold your UI and CLI, not the whole repo: each finding is a thread that holds the merge, and a broad glob puts a pass on
every PR.

```yaml
verifier:
  angles:
    ux:
      enabled: true
      skill: ux-review
      triggers:
        paths: ["**/components/**", "**/cli/**"]   # deletions count here
        diff_patterns: ['\badd_argument\(']        # a new or changed CLI option anywhere else
      skip_label: ux:skip
      model_floor: <model id>
```

## Run it

1. Before each round of verification, run `uv run <this skill's folder>/scripts/loop.py angles-due <pr>` (`--json` for a script). It reads the angles from the PR's base branch, so a PR can't switch off its own review, then compares paths, added lines, labels and risk. It calls no model. Each angle is `disabled`, `not-triggered`, `skipped` or `triggered`; the last line is `angles due: <names or none>`. Exit 1 means it could not judge: fix what it names, never read it as nothing due.
2. Copy a `skipped` line into the PR body, so a reviewer sees which review was left out and why it had triggered.
3. For each angle due, start one more verifier, beside or after the functional one, with the brief `loop.py brief <pr> --angle <name>` prints. The usual rules hold (another model family where available, a fresh session, never the author), on a model at or above both the team's verifier model and the angle's `model_floor`. The brief names the skill, and its passes, budget and `pr<pr>-<angle>-v<n>.md` files are the angle's own.
4. The verifier stamps its report with `loop.py stamp <report> --pass <n> --angle <name>`. Post it with `approvals.py verdict <pr> <report> --angle <name>`: a review headed `Angle: <name>` that never counts as the functional verdict. Triage its threads like any other: an open one holds the merge.
5. After a fix, run `angles-due` again. An angle still due reviews the new head as its next pass.

## Block a merge on one

Without this, an angle's findings hold the merge only through their open threads. To require the verdict itself, list the angle on a risk level in `.gatekeeper.yml`: `angles: [security]` (the gatekeeper skill's policy.md, `risk.levels`). `check merge` then asks each PR at that level for a satisfied `Angle: security` verdict on its head. Triggers stay here, so give the level a `when` that covers them, or a PR can be held for an angle `angles-due` did not name. A `skip_label` does not satisfy the gate; an approver's waiver on the head does.

Only the functional pass's `Risk:` line rates the PR. When an angle's report says `Risk: high`, put `risk:high` on the PR yourself; when it says `Door: one-way`, write `**Door:** one-way` in the PR body.

## Why `security-review` is the default skill

Checked for #5217 in December 2026; the need was a skill that runs on a subscription login with no API key, under any harness.

| Candidate | Runs without an API key | Decision |
|---|---|---|
| Anthropic `/security-review` (MIT) | Yes, as a prompt. Its GitHub Action takes an API key. | **Adopted.** One file, only about security, with a strict false-positive filter. Its command uses Claude Code's own syntax, so `security-review` restates the method for any harness. |
| `alibaba/open-code-review` 1.15.1 (Apache-2.0) | Delegate mode yes: `ocr delegate preview` and `rule` ran offline with no key. `ocr review` stops without an LLM endpoint. | Not the default. Its rules are for general review, with security one section among many; it needs a 60 MB binary on every verifier machine and leaves out test and Markdown files. |
| `wioui/security-review-skill` (MIT) | Yes. | Not the default. Broad (82 checks mapped to OWASP and CWE) but new and little used, and it writes its own report files. Good for a repo that needs an audit trail by standard. |
| Semgrep, CodeQL | Yes. | Not an angle: deterministic scanners belong in CI or `checks.steps`. |

To use another one, install it and name it in `skill`; the loop takes any skill that can write the verifier's report format.
