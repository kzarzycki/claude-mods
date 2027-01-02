# Policy keys

Read for a key's type, value and default: the file's shape, the key table and `tracker:`. A section or name cited here without a file is listed in the
index, [policy.md](../policy.md).

The scripts read the file with PyYAML, the one package they need beyond the standard
library. Each declares it inline (PEP 723), so `uv run <this skill's folder>/scripts/approvals.py` installs it
into uv's cache on first use and nothing is installed by hand; uv comes with the project's
mise. Run with a bare `python3` that lacks PyYAML, a script exits with one line saying to
run it with `uv run`. They need Python 3.9 or later, except `check setup`, which needs 3.11 (it reads mise's TOML). Every key is optional:

```yaml
# min_pack: 0.38.0   # the oldest gatekeeper that may judge by this file; an older one, or one that names no version, refuses

spec:
  # specs approved by policy, with no owner record; any other waits for the owner, but a migration
  # row its approved parent story covers, whatever this says (SKILL.md, Specs).
  # `auto: true` approves every spec, and by default the risk rule then holds the spec, not the merge
  auto:
    - bug
    - follow-up
    - sub-issue
    - paths:   # a spec labelled spec:paths whose PR stays inside these globs
        - mise.toml
        - docs/**
  required: false   # a PR into the base needs no approved spec (default true); most useful in a `branches:` entry

checks:
  full: GATE_TIER=full mise run check:all   # the merge check, and the variables it sets
  not_ready_exit: 78   # the full check's exit for "this machine isn't ready": local-ci refuses it as a machine fault
  required:   # checks that must be green on the head though the forge requires none
    - ci-tests
  changed: mise run check-affected   # the narrowed check; without it every batch check runs the full check
  env:   # the variables the check reads, cleared for its run unless `full` sets them
    - GATE_TIER
  pack_staleness: refuse   # approvals.py exits 1 at start when its checkout is behind its upstream and the script changed there (default warn; the agent runner only warns)
  report: .qualify/junit.xml
  acceptance:
    tests: mise run acceptance --
    budget: {spec: 10, nightly: 90}
  gate_base: LOOP_BASE
  wall_clock_variable: SELECT_SECONDS


risk:   # the levels, lowest first; a change takes the highest level whose `when` holds, else the first
  levels:
    - name: low         # the first level is every change nothing raises: no `when`, no `label`
    - name: high
      label: risk:high  # on the PR or an issue it names, this label rates the change at this level
      when:             # any term holding rates it here; `verifier` reads the verifier's `Risk:` line
        verifier: true
        labels: [size:L, size:XL, area:billing]
        paths: [.github/**, CODEOWNERS]
      spec: approval    # `auto`, `approval` or a list (The `spec` value, below); omitted, the top level decides
      merge: go         # `gates`, `go` or `approval`
      rerun: false      # true: the merge waits for an independent rerun of the head's selection (Independent rerun, below)
    - name: critical
      label: risk:critical
      when: {paths: [src/orders/**]}
      merge: approval
  rerun_pusher: my-ci-app[bot]   # the account whose push of a rerun record counts as the CI's rerun (default github-actions[bot])

verifier:
  cross_family: required   # hard team gate (#4550): no same-family verdict lands; `preferred` lands one only when no other family could run; `off` or omitted asks nothing

plan:
  labels:
    - size:XL

signoff:
  labels:
    - area:ios

bot_lanes:
  dependabot[bot]:
    paths:
      - uv.lock
      - "**/package.json"   # quoted: a leading * is a YAML alias
  renovate:                 # an updater under a person's token: named by its branch
    branch: renovate/
    verifier: required      # waives what Renovate never writes; no exemption from its level's reviewed_by
    waive: [issue, evidence]
    paths:
      - uv.lock
  renovate-pack-bump:       # Renovate pack-bump PRs: no issue, evidence, or verifier when tag-pin proves the bytes (#5479)
    branch: renovate/agent-packages
    verifier: tag-pin
    paths:
      - apm.yml
      - apm.lock.yaml
      - ".agents/**"
      - ".claude/**"
  pack-bump:                # the engineering pack's bump, which a cloud worker can push
    branch: claude/ready-pack-bump-
    verifier: tag-pin       # no review only when its files are a released tag's byte for byte, never on who pushed it
    paths:
      - apm.yml
      - apm.lock.yaml
      - ".agents/**"
      - ".claude/**"        # every folder the pack sync writes its copies to

land:
  signed_squash_to: main
  allowed_signers: ~/.config/git/allowed_signers
  batch_wait_seconds: 600   # land waits up to this long before it merges, while another PR waits only on its required checks; default 0
  # wait: 4h30m             # deprecated: `land --wait`'s ceiling is derived from `timeouts.run` below; a set value still wins
  # queue: mergify   # land hands each landable PR to a Mergify merge queue (`.mergify.yml`, `approvals.py queue-config`'s render of this skill's mergify.yml) instead; refused with signed_squash_to
  # batch_size: 3    # with `queue: mergify`, the PRs per queue batch (1: one PR per entry); queue-config renders it and batch_wait_seconds (as the batch's wait) into `.mergify.yml`
  # queue: github    # the base's ruleset requires GitHub's merge queue: land hands PRs to it as it would anyway, and refuses the setting where the ruleset has no merge_queue rule
  # auto_land: false # opt-in forge auto-land (auto-land.yml): when true (and no land.queue is set), `gatekeeper.py auto-land <pr>` squash-merges verified `merge: gates` PRs pinned to their head SHA; `merge: go` and `merge: approval` PRs are never auto-merged (#4200)

timeouts:   # every time limit of a run; the rest are derived from these (`gatekeeper.py timeouts` prints them)
  test: 60s   # one test: the project maps it onto its runner's per-test option in `checks.changed`
  run: 60m    # one selection run, the queue's check included
  # file_budget: 5m   # optional: the most one test file may take in the nightly's durations (`durations --check`)
  # test_budget: 30s  # optional: the most one test may take there
```

| Section | Key | Value | Without it |
|---|---|---|---|
| `min_pack` | (no section: a top-level key) | a release, `0.38.0` or `v0.38.0` (a `-dev` tag's suffix is ignored): an older gatekeeper, or a copy that names no version, exits 1 and judges and records nothing (policy.md, A policy newer than the gatekeeper; #5246) | any gatekeeper that knows the file's gate keys reads it |
| `spec` | a `spec` value (The `spec` value, below), or the section `default` (a `spec` value) and `required` | who approves a spec | `approval`: every spec waits for the owner |
| | `required` | `false` lets a PR into the base merge with no approved spec and no issue to hold one (#4240): `check build` and `check merge` ask for no `Approved: spec` record or `approved:spec` label and skip the spec's `issue_lint`, while every other gate holds the PR as it holds a loop PR (the verifier's pass, the gate record and CI, `## Evidence`, resolved threads, the risk rating and its go, sign-off); a linked issue's own state (`needs-owner`, labels) still holds it. Unlike `land.require_trail: false` the PR stays in the loop: `land` merges it. Most useful in a `branches:` entry (Per-target-branch policy) | `true` |
| `checks` | `full` | the merge check `local-ci` runs: a command, with any variables it sets in front (Adopting the loop) | `mise run check:all` |
| | `steps` | the merge check as steps, in place of `full`: a list of `name`, `command` (parsed as `full` is), `where` (`any`; `host`: never run in a cloud session; or `linux`: only where `sys.platform` is Linux, a Linux host or a cloud session, never macOS) and optionally `paths`, globs of the files the step reads, matched on the full path (where `*` crosses `/` and a leading `**/` also matches at the root), so its pass is reused on any tree whose matched files are the same; entries prefixed with `!` (quoted in YAML, e.g. `"!docs/**"`) exclude matching paths — an exclusion-only list matches every tree file not excluded, a combined include + exclude list matches files matching any include glob and no exclude glob, and empty patterns, bare `!`, double-negated `!!...`, whitespace around `!`, leading `/` or `./`, or trailing `/` are refused (#5776), and optionally `on_demand: true`, a step `local-ci` and `local-ci --record` skip, saying so, and `land` never needs, which runs only when named (`local-ci --record --step <name>`) and is keyed, recorded and reused as any step: a check too costly for every PR, refused on every step, since the gate would then have no step (#2295), and optionally `select`, the project's selector for the step, a command with no shell operator run from a worktree of the head's merge base with its base branch (never the head, so a PR can't pick its own judge) with `GATE_BASE`, `GATE_HEAD` and `GATE_STEP` set: exit 0 picks the step for the head, exit 10 does not, and `local-ci --record` then writes a skip record keyed by the head's tree, that merge base and the `checks.steps` setting, which `land`, `check merge` and `gate-record` count as the step's pass while that key holds; when `gate-record` (and so `land` and `check merge`) finds neither a pass nor a skip record for a step not in `select.unkeyed`, it asks the selector itself against that merge base, counting exit 10 as not needed and keeping the refusal on any other answer or no merge base (#3745, #4099), any other exit running the step; each step's pass recorded and reused by itself (Adopting the loop) | the one `full` command; a step without `paths` reads the whole tree |
| | `not_ready_exit` | the full check's exit that means the machine isn't ready (a locked screen, low disk), such as 78: `local-ci` refuses it as a machine fault (`approvals.py`'s docstring); `land` runs no gate, so it reads none | every non-zero exit is red |
| | `required` | a list of checks that must be green on the head though the forge requires none (a base with no rules or protection, or a plan with no rules API): `check merge` and `land` hold the merge on one missing or not green, naming it; it adds to the checks the forge requires (a name both give is one check) and never holds on the loop's own statuses (`loop:approvals`, `gatekeeper`, `land`); `land` reads it from the policy fetched under its lock; a blank name is refused | only the checks the forge requires |
| | `changed` | the narrowed check: the command that selects and runs the tests a change affects, plus the project's cheap whole-repo lint and type checks, as one task (the narrowed mode); `affected-tests`, the queue's batch check and `rerun-tests` run it | none: every batch check runs the `full` check, and a worker runs `test:changed` |
| | `changed_map` | the source-to-test map `rerun-tests` reads: the command runs once per changed source file (all but docs, prose and agent config, or a `select.build_inputs` match), its path the last argument, and prints the test files, directories or node ids that file reaches, one a line; a failed command or no line means it can't tell | none: any changed source file means it can't tell, so no failed test is a flake candidate |
| | `report` | where `changed` writes its JUnit XML report, relative to the checkout's root, which `rerun-tests` reads | none |
| | `env` | the environment variables the check reads, cleared for its run unless `checks.full` sets them (Adopting the loop) | none |
| | `pack_staleness` | `warn` or `refuse`: `refuse` has `approvals.py` exit 1 at start when its checkout is behind its upstream and the script changed there (the agent runner only warns) | `warn` |
| | `acceptance` | `tests`, the command that runs one spec's checks (`acceptance.py`, `loop.py brief`), and `budget`, `spec` and `nightly` minutes (`acceptance.py`) | no command; `10` and `90` |
| | `gate_base` | the variable the selection reads its base from, a name | `GATE_BASE` |
| | `wall_clock_variable` | the variable the project's wall-clock limit is set in, in seconds, which `timeouts --check` holds to `timeouts.run` | none |
| `mutate` | `inconclusive_exit` | a whole number from 1 to 255: the exit a test command returns for "setup failed, no verdict", which `mutate.py` reports as an inconclusive patch (never killed) and exits 3 for; the project's test command exits with it when its device or build setup fails (verifier.md, Mutation-check the new tests) | `75` |
| `select` | `unkeyed`, `build_inputs` (globs of the project's build inputs: source dirs, build files, dependency locks, toolchain pins), `non_product` (globs of config no build or test reads, non-product as `docs/*` is, so a docs and config diff selects no suite; a `build_inputs` glob or a check's `paths` still wins, #2511) and `checks`, a list of `paths` and `command`, each command in one row only (a policy naming one twice is refused); all optional, and `checks` does nothing without `build_inputs` | `unkeyed` is a list of checks, each a `checks.steps` step's `name` or `command`, or `checks.full`'s command: checks that read what no record key covers (a live service, a credential that rotates, the host itself), so the same tree can give another result. `local-ci`, `local-ci --record` and `land` run a listed check every time and never reuse its pass, and `queue-select` prints it for every queue batch; `local-ci <pr>` without a run names it as the step to run. `build_inputs` cuts `affected-tests` and the narrowed gate (`local-ci --record --base`) by build input before `checks.changed` runs: a change with any build input runs it; one whose every file is non-product (matching no `build_inputs` but the pack's set `docs/*`, `*.md`, `.agents/*`, `.claude/*`, `apm.yml`, `apm.lock.yaml`, `.gatekeeper.yml`, or a check's `paths`) skips it and runs each check whose `paths` it touches, none passing at once, so a docs, skills, policy-only or pack-bump change skips the build and the suites; such a narrowed record's command names the checks it ran (`select.checks: <command>...`, or `none`). The change is the head's commits since the base: `local-ci <pr>`, `land` and the merge queue read the PR's head from any checkout, and a checkout with uncommitted or untracked changes, or a diff git can't list, runs `checks.changed` (`local-ci --record` is then refused, as on any checkout with changes). A moved file counts under both its names. A file matching neither counts as a build input, since a path whose effect on the build is unclear tests; a project whose tests or build read a file under `docs/`, `.claude/`, `.agents/`, `.gatekeeper.yml`, or any `.md` lists it in `build_inputs` (or in a `select.checks` step's `paths`) | every step's pass is reused on its key, and every change runs `checks.changed`; `select` without `build_inputs` cuts nothing |
| `select` | `whole_suite` | globs of the `build_inputs` whose change selects the whole test root (a root conftest, the runner's config, a lockfile, the toolchain pins), never a source dir `checks.changed` narrows. `affected-tests` runs no test for a change touching one: it says `whole suite selected; CI runs it` and exits 0 (still running the `select.checks` the rest of the change touches), and `local-ci --record` records that pass keyed `select.checks: [<command>...] ci`, the record `land`, `check merge` and the verifier start read for the head's tests; the merge queue or required check runs the suite, sharded (`shards`). `affected-tests --local` runs it here (#2621) | `affected-tests` runs the selection here, as before |
| `select` | `shards` | a whole number of at least 1: how many disjoint shards a whole-suite selection splits into, balanced by the durations the last full run recorded, each shard run as its own job by the project's CI and recorded as its own pass keyed by the tree and the shard's command; the run passes when every shard has a pass on the tree. Only a whole-suite selection splits (a build input changed, over half the suite, the nightly), or one whose estimate, the sum of its items' recorded seconds (an unrecorded item at the mean of the recorded ones), is over `timeouts.run`; a narrow selection under it never does, and with no recorded durations there is no estimate. `approvals.py shards --suite <file> [--selection <file>] [--whole] [--durations <json of seconds per item>]` prints the split (one `# shard i/n` block each; a count above the items is capped). A CI job for shard `i` runs `approvals.py shards ... --record <head> --shard <i> --command <cmd>`: it runs `<cmd>` with the shard's items as its last arguments, on the checkout at `<head>`, and on exit 0 pushes the shard's pass as R1's record branch (the same record `local-ci --record` pushes, keyed by the tree and the shard's command). The gate asks `approvals.py shards ... --passed <head> --command <cmd>`, which exits 0 only when every shard has that pass. The project maps a shard onto its runner here and in its CI | `1`: one selection, one runner, as before |
| `select` | `build_inputs_in_queue` | `floor` or `full`: what the merge queue's selection does with a build input (#2445). `floor` (default): the other changed files' tests, plus, for a `uv.lock` the project's selector can read, the tests that import a package whose version moved; other build inputs add nothing in the queue, and a nightly workflow that also triggers on a push to main touching a `build_inputs` path covers them after the merge (`timeouts --check` fails when that workflow, marked `# timeouts: nightly`, lists other push paths). `full`: a build input selects the whole suite, as before, and `land` hands that PR over with `loop:solo`, which the rendered `.mergify.yml`'s `solo` queue rule (`batch_size: 1`) takes, so it is tested and merged in a batch of its own; a project with no `checks.changed` hands every PR over so | `floor` |
| `plan`, `signoff` | `always` (`true` or `false`), `labels`, `paths`, and in `signoff` none besides | a rule (Approvals and proof); `plan` has no `paths`, since a plan comes before the change; a `risk.levels` row's `when` is the same rule with `verifier` | no rule |
| `verifier` | `cross_family` (`preferred`, `required` or `off`; #4550), and the legacy `same_family` (`never` is `required`, `when_unavailable` is `preferred`, `allow` is omitted, said once per run as deprecated; `low` and `high` stay risk limits with no `cross_family` name; setting both is refused) | when a verdict from the author's own family may land (#609): omitted or `off`, any may, and nothing asks for a `Harnesses:` record; `preferred` as under *Rules* below. Read as `never` below: a heading naming `same-family`, or whose family is that of the PR body's `Impl:` signature, or none: for `never`, `low` or `high`, the highest risk level at which it may land (`check merge` and `land` refuse above it, naming the setting) | omitted: a same-family verdict lands at any level |
| `incubating` | `append_paths` (globs of existing files a feature may only append lines to), `waive` (any of `evidence`, `proof_run`, `verifier`, `full_gate`, `coverage`), `stale_days` (a whole number, 1 or more: days an epic may incubate before the nightly workflow comments `Still incubating`, and again after each that passes) | what an eligible `incubating` PR stops owing (Approvals and proof, Incubating) and when the nightly workflow flags a stale epic | the mode is off; with the section and no `waive`, all five; with no `stale_days`, `30` |
| `risk` | `levels`: a list of rows, lowest first, each `name` (unique) and optionally `label`, `when` (`always`, `labels`, `paths`, `verifier`, as a rule), `spec` (a `spec` value, The `spec` value, below), `merge` (`gates`, `go` or `approval`), `rerun` (`true` or `false`), `reviewed_by` (`verifier`, `person`, `either` or `none`) and `angles` (a list of verifier angle names) | what a change rated at that level needs (Approvals and proof): a change takes the highest level whose `when` holds or whose `label` is on the PR or an issue it names, else the first; a level's name is data, so a team may add, rename or reorder them. The first level takes no `when` or `label`, no label is on two levels and an empty list is refused. `approval` asks an explicit approval by someone, never a bot: a record and `approved:spec` (spec), or a go on the head (merge), and no `approved:merge` label stands in for it into the default branch; a key left out keeps its default. `rerun: true` makes `check merge` and `land` wait for an independent rerun of the head's selection (Independent rerun, below). `reviewed_by` says what reviews the merge (#4754): `verifier` a verifier pass satisfied on the head; `person` a GitHub review APPROVED on the head commit by an account with write access that is not the PR's author, so a push after it voids it (`check merge` and `land` wait for it); `either` one of the two; `none` no review proof (allowed, not recommended). A person's approval on the head, where the level takes one, is also its merge go. `angles` names the verifier angles whose own satisfied `Angle: <name>` verdict on the head the merge also needs (#5217), judged as the functional verdict is, `verifier.cross_family` included; each level asks only what its own row lists. What an angle reviews and when it runs is never set here. The settings before the table (`levels`, `risk.paths`, `risk.labels`, `risk.always`, `risk.verifier`, `risk.critical_paths`, `risk.merge_paths`) are refused, each with a line naming its replacement (MIGRATING.md); the top-level `spec` changes no level's `merge` | `spec` inherited from the top level; `low` merge `gates`; `high` `go` with label `risk:high` and `when: {paths: [.github/**, CODEOWNERS, .gatekeeper.yml]}`; `critical` `approval` with label `risk:critical`; `rerun` false at every level; `angles` none; `reviewed_by` `either` at every level (on a solo project agents share the developer's login, whose own approval GitHub refuses). An explicit `risk.levels` replaces the default table (#5776) |
| | `rerun_pusher` | the account whose push of a rerun record counts as the CI's rerun (Independent rerun, below), such as `my-ci-app[bot]` | `github-actions[bot]` |
| `bot_lanes.<login>` | `paths`, `branch` (a head-branch prefix to name an updater by its branch instead), `waive` (optional list of `issue` and/or `evidence`; default empty, or both on a verified `tag-pin` lane), and `verifier` (`exempt`, the default, `required` or `tag-pin`; any other value is refused) | a bot whose PR needs no verifier review (Approvals and proof); `verifier: required` keeps the lane's waivers and its tracking exemption but gives no review exemption: the PR follows its risk level's `reviewed_by` like any other PR (under the default, `either`, a person's approving review on the head stands in for the verdict; set `reviewed_by: verifier` on the level to ask for a verdict every time), and a high-risk PR in it still waits for the owner's go (#4434), so a dependency updater such as Renovate waives `[issue, evidence]` and keeps its review; `verifier: tag-pin`, which needs `branch`, names a PR only when its files are a released tag's byte for byte (`pin_target`, verifying either the full package or the exact skill subset already selected on the base branch in `apm.yml`, and refusing any changed skill selection, missing selected skill, or extra deployed file; `.claude/settings.json` and `.claude/apm-hooks.json`, which apm merges the hooks into, count when the pack's entries are what the tag's hooks produce and the rest is the base's), never on the commit-author check alone, so a pack-bump lane can't skip the review on who pushed it (the same-repo branch prefix plus strict byte-for-byte `tag-pin` proof is sufficient without an explicit bot-author check, keeping both `renovate/agent-packages` and `claude/ready-pack-bump-` working); a verified `tag-pin` lane that omits `waive` automatically waives `issue` and `evidence`, while an explicit `waive`, `[]` included, replaces that default (the default applies only when `tag-pin` succeeds—any extra edit or failed proof falls back to requiring issue, spec, evidence and verifier); `waive` explicitly opts a matching lane out of body checks that bots like Renovate do not author (`issue` waives needing a `Closes #<issue>` line when the PR names no issue, matching `pin_target`—a linked issue is still checked; `evidence` waives `## Evidence` and `## Demo` form checks in `check merge`, `land` and `check ready`), only when the PR matches the lane (`laning()`: paths, author/branch, no `verify` label, no moved files or foreign commits, or under `tag-pin` the tag proof alone), whatever its `verifier` asks, while keeping all CI, risk and merge-approval guardrails enforced; under `branch`, a commit author with no GitHub account (a cloud worker's) counts as the PR's author, a pack bump whose files match a released `engineering-v<ver>` tag (including `-dev` and legacy `-next`) byte for byte (`laning()`'s `pin_target` path, not other packs) needs neither the commit-author check nor the move check and also waives needing a linked issue, and a PR whose `apm.yml` changes only `ref:` lines of its `kzarzycki/agent-skills/<pack>` dependencies (one or several), each to a release of its own pack (a version, a range of one, or that pack's own `<pack>-v<ver>` tag including `-dev` and legacy `-next`, never a branch, a commit, or another pack's tag), the rest of the diff matching `paths`, needs no spec approval either (a pack bump) | built-in defaults for `dependabot[bot]`, `renovate[bot]`, and `renovate` (`branch: renovate/`) with `verifier: required` and `waive: [issue, evidence]` over common lockfiles/manifests, plus `renovate-pack-bump` (`branch: renovate/agent-packages`) and `pack-bump` (`branch: claude/ready-pack-bump-`) with `verifier: tag-pin` over `apm.yml`, `apm.lock.yaml`, `.agents/**`, `.claude/**`, and `.codex/**`. An explicit `bot_lanes:` section (including `bot_lanes: {}`) replaces these defaults (#5776) |
| `land` | `signed_squash_to` and `allowed_signers`, set together or not at all; `needs` (a list of capability tags the place `land` runs must offer, such as `env:loop-work`; no `where`: it is gone, #3133, and `check setup` refuses a working-tree policy that sets it), `signing_key_env`, `merge_queue`, `merge_commit_heads` (a list of fnmatch patterns over head branch names, such as `sync/*`), `batch_wait_seconds` (a whole number of seconds, 0 or more; under `queue: mergify` also the queue batch's wait), `batch_size` (a whole number, 1 or more: the Mergify queue's PRs per batch, 1 for one PR per entry), `wait` (deprecated: a duration such as `4h30m`, which still overrides the ceiling `timeouts` derives, with a `deprecated:` line), `queue` (`mergify` or `github`), `ci_affected` (`workflow` and `job`, both optional, default `.github/workflows/loop-ci.yml` and `affected`: the CI job whose pass on a PR's exact head `land` and `check merge` take as its `affected-tests --record` when origin holds none; only a successful check run of the GitHub Actions app, from that workflow file and job name, counts, so a copied name, an older head or a red or cancelled run proves nothing; a PR that changes the workflow file, the gatekeeper scripts, a `select.build_inputs` file or a file `checks.changed` names has no CI record, since GitHub ran its own copy of them) and `auto_land` (`bool`, default `false`: opt-in forge-side auto-land via `auto-land.yml` and `gatekeeper.py auto-land <pr>` for verified `merge: gates` PRs in repos without `land.queue`; never auto-merges `merge: go` or `merge: approval` PRs) | for a repo that trusts only commits its maintainers sign, the branch and the allowed signers file: `land` then squashes and signs the PR in the checkout instead of merging it on GitHub; `needs` is what `land` asks of the host or cloud route it runs in (default none: any host or cloud session lands, with no `land` section on a base whose ruleset requires GitHub's merge queue; see Capability tags below), and in a cloud session a repo with `signed_squash_to` signs with the key in the variable `signing_key_env` names, which must be in the allowed signers, never the session's own, and lands a PR there only with `merge_queue: false`, since REST can't say whether the base requires a merge queue (`approvals.py`'s docstring says how); a base whose ruleset requires GitHub's merge queue needs no key there, since GitHub merges and signs; `batch_wait_seconds` makes `land`, holding the lock, wait up to that long before it merges the batch while another open PR into the same base is held by nothing but its required checks still running (the proofs and any owner go already hold, and a PR whose required check no workflow will run, a conflicting one or a readied draft whose workflow lacks `ready_for_review`, never counts), and each such PR whose checks turn green in that time joins the batch; its wait and who joined are printed and shown on the `Landed` comment's `Batch:` line, and `land` of named PRs only never waits; `land --wait` waits in all for the ceiling `timeouts` derives (below), or `wait` where a project still sets it, whatever the lock's own staleness (2 hours); a wait that reaches it leaves the event `waiting` for a PR a queue or its running checks still move, else `needs-owner`; no gate runs at `land`, on the batch or on the base's new tip: a PR merges on the verifier's record on its head (#1872), and the old keys `gate_on`, `cloud_gate_timeout_seconds` and `host_gate` are ignored, each with one `ignored:` line on stderr; it is optional, so it needs no signing keys; `queue: mergify` names a Mergify merge queue as the base's queue, on a base whose rules require no GitHub merge queue (they win): `land` posts the `land` status on each candidate's head and adds `loop:queued`, which the repo's `.mergify.yml` queue conditions read (they also exclude a PR carrying `loop:hold`, which `land` never hands over), and Mergify tests and merges (below), with no lock and no signing key, so a cloud session lands too (where its proxy refuses the status write, `land` comments a `Queued for Mergify` record naming the head instead, and the repo needs `.github/workflows/land-status.yml` to post `land` from it); the repo's `.mergify.yml` is `approvals.py queue-config`'s render of this skill's `mergify.yml`: the template with the `land` batch keys above and the `checks_timeout` `timeouts.run` sets (`gatekeeper.py timeouts --mergify` prints the same file), and `gatekeeper.py timeouts --check` (exit 1, one line) or `check setup` says when its `checks_timeout` is out of step (read it when setting the queue up: its comments say what each key does), which retries a red batch once, then splits it until only the failing PR leaves (`batch_max_failure_resolution_attempts: null`), and tests every batch on a draft PR from `mergify/merge-queue/`; a repo runs its tests once per tree by giving its required check's job a test step with the step-level `if: startsWith(github.head_ref, 'mergify/merge-queue/')`, never a job-level `if`, since a skipped required check never reports, so the PR head's run does only the cheap checks and still reports success, and `land` reads nothing more than that green check on the head; in a repo with a merge queue and free CI minutes, gate in the queue only instead (the header of mergify.yml lays it out): the gate's job gets that `if` at job level, so it runs only on `mergify/merge-queue/` heads and a PR head shows it skipped, the base's ruleset drops the gate from its required checks (a skipped required check never reports, so Mergify would never queue the PR), and the queue rule adds `merge_conditions: [check-success = <gate>]`, which differs from `queue_conditions`, so Mergify always tests on a draft PR and never in place; its undo adds the required check back, drops the job-level `if` and drops `merge_conditions`; keep the step-level variant in a repo that pays for CI minutes or whose queue rejects often, since there a PR head's run catches what the queue would reject; either way the supervisor sends a dequeue back to the lead that owns the PR, with its failing check, job and tests, and counts the queue's rejections; `approve merge` and `record verdict` each end by that hand-over when `check merge` passes (else they print what is missing and queue nothing), and `check stalled` lists each open PR with its go and a satisfied verdict that is neither queued nor merged (exit 1), so a land that was stopped or died is noticed, and also each verified PR that has waited past `--stalled-after-hours` (the loop's `workflow.stalled_after_hours`, default 4) for a go or record it lacks, naming what is missing (on any base: one `land` merges itself is listed while still open, one GitHub's merge queue holds while not in it, and a PR it can't judge from this checkout, such as one stacked on another PR's branch, gets its own `not judged` line and stops no other, and leaves the exit as it is: exit 0 with `not judged` lines means those PRs were not judged, not that none is stalled; a checkout's own edit of the policy files changes nothing, since the base's are read); with `signed_squash_to` it is refused, since GitHub signs Mergify's merges; `queue: github` records that the base uses GitHub's own merge queue: where the base's rules carry a `merge_queue` rule `land` hands PRs to it exactly as without the setting, and where they carry none `land` and `check stalled` refuse it, naming the missing rule, since `land` would then merge each PR itself while the policy says a queue does | GitHub merges, on a host, or in a cloud session on a base whose ruleset requires the merge queue; no wait for `batch_wait_seconds`; a PR whose head matches `merge_commit_heads` lands with `gh pr merge --merge --match-head-commit`, keeping the head's ancestry (an upstream-sync PR needs it), and every other PR is squashed as before; `land` prints each PR's method, and a match with `signed_squash_to` set is refused, since a signed squash has no merge-commit form |
| | `require_trail` | `true` holds a PR with no loop trail (no verifier review, `Impl:` line, `Approved: spec\|plan` record, `loop:*` label, revert line or bot exemption; a bare `approved:spec` label is none): `land` never takes it and `check merge` exits 1; `false` lets a person work outside the loop and merge such a PR their usual way: `land` still refuses it, and `check merge` exits 4, which the `loop:approvals` status maps to success, or 1 while a risk rule (`risk.levels`) holds it until a person adds `approved:merge` after the head's last push (Approvals and proof). It replaces `opt_out`, inverted, which `check setup` refuses (#3183) | `true` |
| | `remote` | the remote the forge's repo is on, read from origin's default branch, never a PR's own copy, and only where the current branch has no upstream (the branch's upstream's remote wins, `git rev-parse --abbrev-ref @{u}`): `local-ci`, `land`, the events and the agent runner's `claude-cloud-run` fetch, push and read policy from it | `origin` |
| | `pre_land` | a check `land` runs for each PR before batching it, parsed as `checks.full` is, from the base's tree with `LAND_HEAD` and `LAND_BASE` set, such as one refusing a branch forked before a restructuring; non-zero leaves that PR out of the batch with one comment per head holding its output, and it stays ready; `check merge` runs it too, as a wait, so it never calls clear a PR `land` would leave out (`approvals.py`'s docstring says how) | no check |
| | `head_proof` | `status`, a commit status `land` requires on each head, and `env`, the variables `local-ci --record --head-proof` takes from the caller for that run, both required (Approvals and proof); optional `test_paths` and `exempt_paths`, lists of globs: with `test_paths`, a product change needs an end-to-end test (below) | no head proof is asked; no `test_paths`: the diff is not read; no `exempt_paths`: `**/*.md`, `docs/**`, `.github/**`, `.agents/**`, `.claude/**`, `*.lock` |
| `timeouts` | `test` and `run`, and the optional `file_budget` and `test_budget` (the time one test file's total and one test may take in the nightly's durations: `gatekeeper.py durations --check <durations.json> [--tests <durations-tests.json>]` prints the slowest and exits 1 with a line naming each file or test over its budget, its time and the budget; `durations --record <log> --out <file> --tests-out <file>` writes both files; a test the log names on a `budget-exempt <node id>` line, which the project's test runner writes by its own rule (a mark for tests allowed to be slow), `--record` writes with its seconds to `<out stem>.exempt.json` beside its `--out` file, and `--check`, which reads it beside the file it checks with or without `--tests`, still lists among the slowest but judges by neither budget, its time leaving its file's total; unset, nothing is checked), each a duration of days, hours, minutes and seconds in that order (`90s`, `60m`, `4h15m`); a malformed one is refused, naming the key | every time limit of a run, from one place, so raising one moves the others with it: `test` is one test's, which the project maps onto its runner's own per-test option in `checks.changed` (no runner is named here); `run` is one selection run's, the queue's check included. Derived from `run`: the Mergify queue's `checks_timeout` (`.mergify.yml`, rendered as above), a CI job's `timeout-minutes` (`run` in whole minutes, for the templates that render workflows) and `land --wait`'s ceiling, the queue's checks timeout plus a margin of one more run (the batch ahead of the PR, or the one retry of a red batch). `affected-tests` stops a run still going at `run` and exits 124 with one line naming the budget, the selection's size where it knows it (the whole suite without `checks.changed`; else unknown, with the count of changed files) and that it ran unsharded; a timeout is never a test's failure: a GitHub queue removal red only by `TIMED_OUT` checks counts for nothing, and a Mergify dequeue its own queue check run, red, calls a timeout is queued again, evicting no one (a refused queue command leaves `loop:dequeued` for the next land). `gatekeeper.py timeouts [--json]` prints every derived limit, and `timeouts --check` reports each one out of step (#2445): a workflow job whose `timeout-minutes` carries the comment `# timeouts.run`, the variable `checks.wall_clock_variable` names (seconds), a hand-set `land.wait`. `affected-tests` estimates a run it can list (the whole suite) from `.qualify/durations.json` (`GATE_DURATIONS`; the nightly writes it with `durations --record`, the file `shards --durations` reads): recorded seconds over `GATE_WORKERS`, plus `GATE_SETUP_SECONDS`, the longest shard's under `select.shards`; over 80% of `run` it exits 124 in one line naming the estimate, the budget and the cause, with no durations it says so and runs. Each run appends its estimate and actual time to `.qualify/gate-runs.jsonl`, and `durations --report` flags drift over 25% | `test: 60s`, `run: 60m`: a 1 hour queue timeout, 60-minute jobs and a 2 hour `land --wait` |
| `breakglass` | `max_age` (`7d` or `12h`), `max_commits`, `smoke` (a command, as `full`), `earlier_runs`, `artifact`, all optional | the windows of the break-glass proof (breakglass.md); only a person's status and record count, never a bot's | `7d`, `20`, the `full` check, `2`, `failed-tests` |
| `adapters` | `tracker`, `forge`, `evidence` | the adapter each of the gatekeeper's ports runs on, by name: `github`, `gatekeeper.py`'s own (`github_adapter.py`), is the one it ships, and a name no adapter has is refused, naming it (`gatekeeper.py`'s docstring) | `github` |
| `issue_lint` | `mode` (`off`, `warn` or `enforce`), `exempt_kinds` and `exempt_labels` (lists), `require_after_merge` and `require_before_merge_checks` (`true` or `false`), `public_repo_hygiene` (`true` or `false`), `since` (a quoted ISO date or time) | the issue and spec linter's settings (`scripts/issue_lint.py`, verbs-lint-issue.md's `lint-issue`): `mode` is what the gate does at `approve spec` and `check build` (verbs-lint-issue.md, `issue_lint` at the gate), read from the base's policy as every gate reads it: `off` runs no lint there, `warn` prints each finding on stderr and passes, `enforce` refuses on each error (`lint-issue` reads the other keys whatever the mode); an item whose kind (`bug` or `kind:bug`) or label is listed is exempt; `require_after_merge: false` drops the `After merge` rules (SPEC-001's heading, SPEC-003), `require_before_merge_checks: false` the `Before merge` check rule (SPEC-002); `public_repo_hygiene` flags local user paths and private hostnames and addresses outside fenced code (HYG-002): unset, it holds an issue of a repo the forge says is public, and no text linted from a file; `lint-issue <n>` reports an issue created before `since` as exempt (`since:<date>`), and the gate passes it with a one-line notice; `since` and the creation date are compared as instants in UTC (an offset honoured, a date alone its midnight UTC); an issue with no creation date is never grandfathered, nor any issue by a `since` that is no ISO 8601 date, which `check setup` refuses (an unquoted date is YAML's, not a string, and refused as one). A `signoff` section makes a spec say `Sign-off: owner` or `Sign-off: none` (SPEC-004) | `mode: warn`, nothing exempt, both `require_` keys `true`, HYG-002 on a public repo's issue only, no `since` (#5776) |
| `pr_lint` | `mode` (`off`, `warn` or `enforce`), `exempt_bots` (a list of bot logins) | the PR text linter's settings (`scripts/pr_lint.py`, verbs-lint-pr.md), read from the PR's base: `enforce` makes `check merge`, `land` and `check ready` refuse a PR whose body has no readable `**Door:**`, `warn` prints it on stderr and passes, `off` asks no door. `## Evidence` is asked whatever the mode. A bot's PR is exempt; `exempt_bots` exempts only the bots it lists (`[]`: none), such as `[dependabot]`, which can't write lines of its own, while Renovate can (`prBodyNotes`). A PR on a `bot_lanes` entry's `branch`, inside its `paths`, is exempt too. A gatekeeper older than the section refuses a policy that has it, so update the pack first | `enforce`, every bot exempt |

**`land.head_proof.test_paths`** names the repo's end-to-end tests (`["tests/e2e/**", "**/*UITests/**"]`; `*` crosses
`/`, a leading `**/` also matches at the root). Once it is set and not empty, `check merge` (so CI's `loop:approvals`) and `land` refuse:

- a PR that touches a file outside `test_paths` and `exempt_paths` (a moved file's old name counts too) and has no
  `test_paths` file `added`, `modified` or renamed with edits: a deleted or only renamed test adds no coverage;
- a head whose `status` says `default`, on every PR, exempt ones included, since it names no test (not where `env` is empty);
- a `status` that names none of those added or changed tests by file stem, as a whole word. One at GitHub's 140-character
  limit may have lost the name, so it passes here and the verifier checks what ran.

A pure refactor needs no new test when the newest verifier pass on the head itself is satisfied and its closing lines say
`Behaviour change: no (<test>)`, naming the existing end-to-end test that covers the code as the green `status` names it.
A verdict carried from an earlier head doesn't count here. A PR that touches only `exempt_paths` and `test_paths` needs no
test in its diff, but its head still needs the green `status`. An `exempt_paths` you set replaces the default list. The
gate can't tell that a test exercises the change: the verifier does.

The `tracker:` section holds the label and board facts, read by `approvals.py` (`label_names`), `labels.py` and
`board.py` and refused the same way. `tracker: local`, in place of the section, says tickets are files in the repo:
`ask.py` then keeps its asks in them ([ask.md](ask.md)). The tracker itself is the one `adapters.tracker` names (`github` by default), and
what must never be posted there stays prose, under `## Never on GitHub` in `.agents/loop.md`. Each subsection's values
are strings:

```yaml
tracker:
  components:
    # a component, bare or in full: its label's description
    billing: invoices and payment runs.
  categories:
    ops: runbooks and alerts.
  labels:
    customer-reported: filed from a support ticket.
  renames:
    # old label: new label
    frontend: area:web
  board:
    # loop column: the board's column
    Build: In progress
```

| Key | Key: value | Without it |
|---|---|---|
| `tracker.components` | a component (`billing` or `area:billing`): its description | no `area:` label |
| `tracker.categories` | an extra category (`ops` or `kind:ops`): its description | the loop's categories only |
| `tracker.labels` | any other label, in full: its description | none |
| `tracker.renames` | an old label name: its new one (issues.md, Labels) | the loop's own renames only |
| `tracker.board` | a loop column: the board's column (github.md, Board) | each column keeps its own name |

## Minimal Renovate + `tag-pin` pack-bump consumer setup

To auto-land Renovate pack-bump PRs without an issue, `## Evidence`, or verifier review while keeping Copier template
updates manual, pair the `renovate/dev.json` (or `stable.json` / `next.json`) preset with a `verifier: tag-pin` lane
and a compatible landing route:

1. **`renovate.json`** — extend the pack preset, group `apm.yml` pack bumps onto `renovate/agent-packages` (with
   `"separateMajorMinor": false` so major pack bumps also land on `renovate/agent-packages` instead of
   `renovate/major-agent-packages`), sync the lockfile and vendored files (via `postUpgradeTasks` running
   `apm install`, or a repo sync workflow), and keep pack-only overrides (`"draftPR": false`, `"automerge": true`, and
   NO `"verify"` label) separate from Copier template PRs (which stay draft, labeled `"verify"`, and manual):

```json
{
  "$schema": "https://docs.renovatebot.com/renovate-schema.json",
  "extends": [
    "config:recommended",
    "github>kzarzycki/agent-skills//renovate/dev.json"
  ],
  "branchPrefix": "renovate/",
  "packageRules": [
    {
      "description": "Group pack bumps onto renovate/agent-packages and auto-merge when tag-pin passes",
      "matchManagers": ["custom.regex"],
      "matchFileNames": ["apm.yml", "**/apm.yml"],
      "groupName": "agent-packages",
      "separateMajorMinor": false,
      "labels": [],
      "draftPR": false,
      "automerge": true,
      "postUpgradeTasks": {
        "commands": ["apm install"],
        "fileFilters": ["apm.lock.yaml", ".agents/**", ".claude/**"],
        "executionMode": "branch"
      }
    },
    {
      "description": "Keep Copier template PRs as drafts requiring manual/agent verification",
      "matchManagers": ["copier"],
      "addLabels": ["verify"],
      "draftPR": true,
      "automerge": false
    }
  ]
}
```

   If your Renovate runner does not permit `postUpgradeTasks`, run `apm install` from a GitHub Actions workflow on
   `renovate/agent-packages` pushes instead so `apm.lock.yaml`, `.agents/**`, and `.claude/**` match the bumped tag.

2. **`.gatekeeper.yml`** — configure the matching `renovate/agent-packages` `tag-pin` lane and a landing route that
   allows unsigned bot merges (`land.auto_land: true` with `auto-land.yml`, or `land.queue: mergify` / `github`),
   **without** `land.signed_squash_to` (which blocks unsigned bot merges):

```yaml
bot_lanes:
  renovate-pack-bump:
    branch: renovate/agent-packages
    verifier: tag-pin
    paths:
      - apm.yml
      - apm.lock.yaml
      - ".agents/**"
      - ".claude/**"

land:
  auto_land: true
```

3. **CI gate-record prerequisite & branch protection** — `auto-land` requires a recorded gate pass on the PR head, so
   the repo's CI workflow must record it (for example `gatekeeper.py local-ci --record` for the unnarrowed gate);
   without that step, `auto-land` skips the PR with `head has no recorded gate pass`. If Renovate can also merge
   independently (`"automerge": true`), require the gate check as a required status check on the base branch so
   Renovate cannot merge before the `tag-pin` gate passes.

## The `spec` value

One grammar says who approves a spec, at the top level (`spec:`), in a branch entry (`branches.<pattern>.spec:`) and on a
risk level (`risk.levels[].spec:`):

| Value | Means |
|---|---|
| `auto` | the policy approves every spec |
| `approval` | every spec waits for an explicit approval |
| a list, such as `[bug, follow-up, sub-issue, {paths: [docs/**]}]` | the policy approves those classes; any other spec waits for an approval |

At the top level and in a branch entry, `spec: <value>` is short for `spec: {default: <value>}`; write the section where
`required: false` is needed too (`spec: {default: auto, required: false}`). A level that omits `spec` takes the top
level's.

A change's spec is approved by the policy only where every level that rates it before the build (each level whose
`when` holds, else the lowest) approves it, so one level's `auto` never loosens what another asks. A level asking
`approval` holds the spec whatever the top level says. A `paths` term counts only at the top level and on the lowest
level, since a raised change is never approved by path.

Legacy spellings, still read and to be removed in a later release (#5711): `spec.auto` (`true` is `auto`, `false` is
`approval`, a list is the list) and a level's `spec: policy` (the same as omitting it). A section setting both
`spec.auto` and `spec.default` is refused. A gatekeeper older than this grammar refuses `spec: <value>` and
`spec.default`, so move every reader of a repo's policy to a release that has it before rewriting the file.

## `hygiene`

Settings for hierarchy repair (`github-tracker`'s `scripts/hierarchy_repair.py`) and the deterministic nightly hygiene report (`scripts/hygiene_report.py`), on by default with sensible defaults:

- `triage_inbox`: optional list of triage-inbox parent issue numbers (as strings, e.g. `["101", "202"]`); the repair workflow and report also discover open issues carrying `triage_inbox_label`.
- `triage_inbox_label`: label marking triage-inbox parent containers (default `triage:inbox`).
- `goals`: optional list of Goal or Standing Promise issue numbers (as strings) in addition to auto-discovered `kind:goal` / `kind:promise` issues.
- `sub_issue_warn_at`: warn in the nightly report when a parent reaches this many **total** (open + closed) sub-issues toward GitHub's 100-sub-issue ceiling (default `55`).
- `sub_issue_rollover_at`: roll over to a new triage-inbox container before hitting GitHub's 100-sub-issue ceiling (default `90`).
- `stale_issue_days`: untouched days before proposing to close an issue in the report, unconditionally exempting data-loss, privacy, and security bugs (default `30`).
- `stale_draft_days`: unmoved days before reminding about a draft PR — reminder/proposal only, never auto-closed (default `14`).
- `report_issue`: optional issue number whose body `hygiene_report.py` edits in place with the nightly report.
- `measurements_file`: optional path to the Goal/Standing Promise measurements JSON file (defaults to `.agents/hygiene-measurements.json` when present).
- `wake_command`: optional command prefix executed by `hygiene_report.py --wake` as `<cmd> <session_id> <message>` to wake an active team session. Exit-code contract: `0` (delivered), `5` (queued behind prompt), and `7` (posted, unconfirmed) count as `messaged` (live session); only `4` (or exit `1` with explicit session-not-found / `WAKE_SESSION_GONE` stderr) triggers `restart_command`; `8` (host offline) and all other non-zero exits (including generic exit `1`) report `retry_later` and exit `1` without restarting the team.
- `restart_command`: optional command prefix executed by `hygiene_report.py --wake` as `<cmd> <team> <issues_csv> <message>` when a team session is gone (`4` / explicit session-not-found) or missing from `team_sessions`.
- `team_sessions`: optional path to a `{team: session_id}` JSON mapping used by `hygiene_report.py --wake`.
- `teams`: minimal per-team soft PR WIP list (`[{name: <team>, max_open_prs: <int>}]`), never blocking; `hygiene_report.py` counts open PRs per team and highlights PRs closest to done and what holds them.
