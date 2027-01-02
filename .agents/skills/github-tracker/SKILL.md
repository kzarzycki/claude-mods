---
name: github-tracker
description: The GitHub tracker and forge conventions the engineering loop and the gatekeeper run on - issue, label, assignee, review-trail and board operations with gh, linted issue authoring (issue.py), label sync (labels.py), Issue Form sync (issue_forms.py), board moves (board.py) and the apply step that turns a split manifest into a GitHub issue batch or local ticket files (issue_batch.py, local.md). Use when a project's .gatekeeper.yml names GitHub as its tracker (the default) or keeps tickets as local files, when applying a split manifest, or when creating, editing or speccing an issue, syncing a repo's labels or Issue Forms, or moving an issue on its board.
metadata:
  requires: "gh uv"
---

# GitHub tracker

[github.md](github.md) is the GitHub tracker's realization file: how the loop's issue
conventions are done with `gh`. A project whose `.gatekeeper.yml` names GitHub as its tracker
(`adapters.tracker: github`, the default) follows it in place.

The scripts, each run with `uv run <this skill's folder>/scripts/<name>.py` from the
checkout, read the label names and the tracker settings through the `gatekeeper` skill's
`gatekeeper.py`, found where the host installed that skill (the package depends on
`gatekeeper`), and exit naming that skill when it is missing:

- `scripts/issue.py` creates, edits or specs an issue: a deny-list hit posts nothing, lint findings
  are printed and the write goes on, and `--strict` refuses on a lint error (github.md, Operations).
- `scripts/issue_forms.py` syncs the `component` and `category` dropdowns of `.github/ISSUE_TEMPLATE/*.yml`
  with the tracker's components and categories (`--sync`), or names the drift (`--check`) (github.md, Issue Forms).
- `scripts/labels.py` syncs the repo's labels with the loop's fixed set and the project's
  components and categories (github.md, Labels).
- `scripts/board.py` moves an issue to a board column, or prints the loop's column for it
  (github.md, Board).
- `scripts/rulesets.py` commits what the repo's rulesets are meant to block (`snapshot`) and notices
  when they stop (`check`).
- `scripts/issue_batch.py` validates a split manifest and prints the canonical issue batch with
  its `batch_sha256` and markers (`github`), or writes the manifest as numbered ticket files
  (`local`). Run `github` whenever github.md's Publish an issue batch starts from a manifest; it
  is stdlib only, reads no policy and calls no tracker.
- `scripts/hierarchy_repair.py` and [hierarchy-repair.yml](hierarchy-repair.yml) repair missing native parent links on newly opened issues (`Part of #<n>` or active triage-inbox parent issue with rollover before 100 total sub-issues), never refusing creation.
- `scripts/_installed.py` is the one lookup these scripts use to find a skill another package ships; read it to add a host layout.

[local.md](local.md) is the realization for a project that keeps tickets as local files: read it
to apply a split manifest there.

Each docstring is its manual.
