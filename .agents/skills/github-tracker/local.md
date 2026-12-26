# Local-files tracker

The realization for a project that keeps tickets as files in the repo instead of on a tracker.
It applies a split manifest (github.md, Input: the split manifest), the way github.md, Publish an issue batch, does for GitHub, so the skill that
splits writes no ticket files.

Run `uv run <this skill's folder>/scripts/issue_batch.py local <manifest> [--out <dir>]
[--status <name>]` from the checkout. It validates the manifest exactly as the GitHub
apply step does (same code, same refusals, nothing written on a refusal) and writes one
file per item at `<dir>/<NN>-<slug>.md`, never one combined file:

- `<dir>` defaults to `issues/` beside the manifest, so a manifest at
  `.scratch/<feature-slug>/split-manifest.json` gives `.scratch/<feature-slug>/issues/`.
- `NN` counts from `01` in dependency order (blockers first, ties by title bytes), the
  order github.md's canonical batch uses, so both trackers number a manifest alike.
- Each file is the local ticket template, filled from the spec's `## What to build`,
  `## Acceptance criteria` and `## Blocked by` sections (a spec with none of them becomes
  the "What to build" text):

```
# <NN>: <Ticket title>

**What to build:** the end-to-end behaviour this ticket makes work.

**Blocked by:** the numbers and titles of the gating tickets, or "None (can start immediately)".

**Status:** ready-for-agent

- [ ] Acceptance criterion 1
- [ ] Acceptance criterion 2
```

`Status` is `ready-for-agent` unless `--status` names another. An unchanged rerun rewrites
identical files, so it is safe to repeat. If `<dir>` already holds a numbered file the
manifest would renumber, drop or change (a revised split renumbers its items, and a ticket's
Status may have moved on), the script exits 1 naming those files and writes nothing: a
leftover would duplicate a ticket under an obsolete blocker graph, and an overwrite would
lose progress. Move the old files away or pick another `--out`, then apply again.
