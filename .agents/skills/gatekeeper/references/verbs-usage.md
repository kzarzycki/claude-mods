# Usage lines

Read for a verb's full usage line and arguments. A section or name cited here without a file is listed in the
index, [verbs.md](../verbs.md).

## Usage

```
uv run scripts/approvals.py check <build|merge> [pr]  # one line per missing proof, exit 1; waiting: exit 3; merge on a PR outside the loop no risk rule holds: exit 4
    uv run scripts/approvals.py check build --issue <n>   # before the PR exists: the issue's build proofs; exit 0 or 1
    uv run scripts/approvals.py check build <n>           # <n> no PR has: the same as --issue <n>
    uv run --python '>=3.11' scripts/approvals.py check setup               # a pack upgrade's gate: the repo's policy parses (an `issue_lint.since` included), its mise tasks and workflows run the scripts with uv, and its Issue Forms match the policy (github-tracker's issue_forms.py --check, where installed); exit 0 or 1
    uv run scripts/approvals.py check ready <pr>                # the author's step before the verifier: the PR body's `## Evidence` (and demo form) alone, the check merge runs; exit 0 or 1
    uv run scripts/approvals.py check build|merge <pr> --json   # one JSON document, {point, pr, issue, ok, state, exit, lines, errors}, with the verb's exit code: 0 allowed, 1 refused, 3 waiting, 4 outside; a forge read error is a document too (`errors`, exit 1)
    uv run scripts/approvals.py check stalled              # every open PR land would take that its queue does not hold, or verified (a satisfied verdict on the head) and idle past `--stalled-after-hours` (the loop's `workflow.stalled_after_hours`, default 4) with no go or record: one line each, exit 1; one not judged here: its line, which changes no exit
    uv run scripts/approvals.py land [<pr>... [--only|--all]] [--wait] [--json]  # land named PR(s) (default --only) or every landable PR (bare or --all); exit 0, 1 or 3
    uv run scripts/gatekeeper.py auto-land <pr> [--dry-run]  # opt-in forge auto-land: squash-merge <pr> pinned to its head when origin/<base> sets land.auto_land: true, no land.queue is set, and check merge passes with merge: gates; exit 0 when merged or safely skipped
    uv run scripts/approvals.py approve <spec|plan> <issue> [--question-id <id> | --withdraw]  # on a person's word; --question-id (every point) names the card they gave it on, refused unless `answered` where the ask store can read it; --withdraw supersedes the approval, removes approved:<point> and restores needs-owner
    uv run scripts/approvals.py approve merge <pr> --head <sha> [--question-id <id> | --withdraw]  # an approver's go on that head
    uv run scripts/approvals.py approve breakglass <pr> --head <sha> (--reason <why> [--expires <iso>] [--question-id <id>] | --withdraw)  # an approver's word: --head applies to a withdrawal too (breakglass.md)
    uv run scripts/approvals.py verdict <pr> <report>      # post a verifier report as a PR review
    uv run scripts/approvals.py report <report> [--prior <report>]  # check a verifier report as verdict reads it; posts nothing
    uv run scripts/approvals.py overlap <pr>|--files <path>... [--base <b>]  # other open PRs changing the same files: hunks, and whether the heads merge
    uv run scripts/approvals.py local-ci <pr> [--head <sha>] [--run]  # --head: the commit just pushed, refused if GitHub's head stays another; --run runs `mise run check:all` here then
    uv run scripts/approvals.py local-ci --record [--base <rev>]  # the same on HEAD, the gate before each push; reused by tree; narrowed with --base (Narrowed mode)
    uv run scripts/approvals.py local-ci --status <head>   # the detached run on a head: running (exit 3), passed, failed
    uv run scripts/approvals.py local-ci --record --head-proof  # the same under the caller's env values: the policy's `land.head_proof`
    uv run scripts/approvals.py local-ci --record --rerun [--base <rev>] [--no-push]  # an independent rerun of HEAD's selection: nothing reused, its record keyed apart (levels' `rerun`); --no-push keeps the record commit as a local branch and names it, for a CI job without a write token
    uv run scripts/approvals.py check rerun <pr>           # whether the PR's rating asks a rerun and has one: `rerun: needed`, `rerun: done` or `rerun: not needed (<why>)`; exit 0 once it has printed a state (a missing PR or an unloadable policy exits 1)
    uv run scripts/approvals.py write-pending [PR ...]  # on the host that lands: for each named PR head (default: each open one) with a pass record on origin and no `gate` status, write the status the record proves; push a cloud verifier's event branch to its refs/loop/ ref; runs no gate, writes nothing no record backs, writes nothing the second time (#3053); a lead names its own PR, which costs one PR read (#3965)
    uv run scripts/approvals.py gate-record <head> [-- <command>]  # the verifier's read: origin's pass record of the gate (or <command>) on <head>'s tree, or a step's record on another tree whose configured inputs match, exit 0, else 1 naming what to run (a head with no tree or a policy refusal prints that problem alone)
    uv run scripts/approvals.py queue-select [<base>]      # a merge queue's batch check (R6): one command per line to run on the batch, the select.unkeyed checks and `affected-tests --base <point>` for each PR with no record; a squash queue's commit is its PR by the `(#<n>)` ending its subject, read only when `refs/pull/<n>/head` merged onto its parent gives its tree; a rebase queue's batch runs its affected tests whole, no PR's record read; exit 1 when that is nothing while a PR has no record
    uv run scripts/approvals.py queue-config               # the Mergify config `.mergify.yml` holds: the pack's mergify.yml with .gatekeeper.yml's `land` batch_size and batch_wait_seconds
    uv run scripts/approvals.py timeouts [--json|--mergify|--check]  # every limit the working tree's `timeouts` derive; --mergify prints .mergify.yml from it, as queue-config does; --check: exit 1, one line each, when .mergify.yml, a marked workflow job's `timeout-minutes`, the variable `checks.wall_clock_variable` names, a hand-set `land.wait` or the nightly's push paths (against `select.build_inputs`) is out of step
    uv run scripts/approvals.py durations [--record <junit.xml|durations.txt> [--out <file>] [--setup <seconds>]] [--report]  # the nightly's per-test durations file (what `shards --durations` and `affected-tests`' estimate read); --report: a line per gate run whose time is over 25% from its estimate
    uv run scripts/approvals.py affected-tests [--base <rev>] [--record] [--local] [--list]  # a whole-suite selection (a declared `select.whole_suite` file; `select.checks` still run) prints `whole suite selected; CI runs it` and runs nothing, its record the head's tests pass; --local runs it here; --list prints the selected command(s) on stdout and any selection/fallback reason on stderr without running tests or writing records (refused with --record); the worker's test run on a head: `checks.changed` against <rev>, else the merge base; the narrowest set when it can't tell; `check` with no `checks.changed`; --record: its pass pushed as `local-ci --record` pushes a narrowed one; stopped at `timeouts.run`, exit 124 and one line
    uv run scripts/approvals.py rerun-tests <failed-tests.json> --red <head> [--base <rev>]  # a red run's one rerun (R5): the failed tests plus what the change reaches when the change since the red reselects every failed test, else the red run's whole selection in its order (on a green whole-selection rerun, only a failed test the change did not reselect is a flake (none, when the red run listed no failed test id); none either while a changed source file's tests are unknown (no `checks.changed_map`, or it names none); a change reselects a test by the test's own file or a source file `checks.changed_map` maps to it); the red head's `checks.changed`, never the base's; exit 75 when the rerun ran no test
    uv run scripts/approvals.py prune-records [--head <sha>...]  # delete origin's gate records (`refs/loop/gate/` refs and `loop-gate/` branches) no open PR head needs, then run the one upgrade sweep (old `loop-gate/` and `loop-event/` branches moved to `refs/loop/`; `claude/*` branches whose PR is merged or closed deleted, #2821): the trees of the given (closed or merged) heads at once, any other tree over a day old with no open PR; every `land` ends with it, so a merge by Mergify or a queue, or a closed PR, leaves none (#1869); needs a token that can delete refs
    uv run scripts/approvals.py shards --suite <file> [--selection <file>] [--whole] [--durations <file>] [--passed <head> | --record <head> --shard <i>] [--command <cmd>]  # a whole-suite selection split into `select.shards` disjoint shards; --passed: whether each shard has a pass on <head>'s tree; --record: run shard <i> and record its pass
    uv run scripts/approvals.py graduate <epic> --pr <n>   # graduate an incubating epic: label off, then close
    uv run scripts/gatekeeper.py lint-issue [<n>|--file <path>|--stdin] [--stage intent|spec|auto] [--json] [--strict] [--post-comment] [--title <t>] [--labels <l1,l2>] [--creating]  # lint an issue or its spec (issue_lint.py): one line per violation, exit 1 on an error (or a warning under --strict); --json: the Stage 2 payload; --post-comment: one sticky comment on issue <n>
```

gatekeeper.py is the gatekeeper; approvals.py, its name before #614, runs it for one release line, every verb above
unchanged. Its own names for three of them, and one verb more:

```
uv run scripts/gatekeeper.py record approval <spec|plan|merge> <n>  # `approve`, the same arguments
    uv run scripts/gatekeeper.py record verdict <pr> <report> [--angle <name>] [--force]   # `verdict`
    uv run scripts/gatekeeper.py record checks [<pr>] [--record|--run|--status <head>|--head-proof]  # `local-ci`
    uv run scripts/gatekeeper.py report --json <report> [--angle <name>]   # the report's facts as JSON: verifier, head, verdict, ...
```
