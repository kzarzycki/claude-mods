# Loop config: model, effort and harnesses

Read before changing what a start runs or where a value comes from. A section or name cited here without a file is listed in the
index, [SKILL.md](../SKILL.md). A `scripts/` path is relative to this skill's folder.

**Model and effort.** Every start takes its model, effort and agent from configuration, never from code:
`scripts/loop_config.py` is the one resolver, read it before changing what a start runs or where a value comes from.
It reads up to four YAML files of one format, lowest first: the setup's `~/.agents/loop.yml` (the person's setup repo
links it into every host, or Omnigent or dotfiles deliver it), this machine's `~/.agents/loop.local.yml`, the repo's
committed `.agents/loop.yml` and the checkout's gitignored `.agents/loop.local.yml` (a linked worktree reads its main
checkout's too, below its own, key by key; `show` names the file each value came from); then the flags (`--model`,
`--effort`, `--harness`, `--env` alias `--cloud-env`, `--setup`, on `start` and `run`; `claude-cloud-run` takes all but
`--harness`). `setup: <file>` in the checkout's local file (or `--setup <file>`) replaces
`~/.agents/loop.yml` for that checkout, one level, never a chain. With nothing set, the harness's own config decides
(Codex's `~/.codex/config.toml`, Claude Code's settings): `start` passes no model or effort, and the built-in defaults
name no model. No setting is read from an environment variable, and nothing carries a host's `loop.yml` to a cloud VM.
YAML 1.2: a bare `on`, `off`, `yes` or `no` stays a string.

```yaml
harnesses: [codex, claude]         # what a session may be started on (below); never in the committed file
backend: omnigent                  # orchestrating-agents' backend: native (default), omnigent or herdr-link
agents:
  autocompact: 300k                # every role; a role, or a higher file, narrows it
  effort: <level>
  lead:     {harness: claude, model: <id>, by_size: {XS: {model: <id>, effort: low}}}
  worker:   {harness: claude, model: <id>, tools: full, by_risk: {low: {model: <id>}}}
  helper:   {model: <id>, effort: low}   # a dashboard's small model, claude-cloud-run and gate-run
  verifier:
    harness: codex                 # its first candidate; a fallback entry pairs a harness with its own model
    model: <id>
    session: fresh
    by_risk: {low: {effort: low}}
    fallback: [{harness: agy, model: <id>}, {harness: claude, model: <id>}]
placement: same machine           # where a gate or verifier runs: same machine (default), CI, or auto (an eligible host)
cloud:
  worker: <agent>                  # the cloud agent workers run as (default claude-cloud); none: host workers
  gate: <task>                     # the gate task a cloud worker runs (default: .gatekeeper.yml's checks.full)
  verifier: worker session, else codex thread   # where a cloud worker's PR is verified, in order
  env: <name or env_ id>           # the environment of every repo's cloud sessions
  envs: {<owner/repo>: <name or env_ id>}
  setup_script: <path>             # claude-cloud-env's script, else .agents/scripts/cloud-setup.sh
  pools:                           # vendor-generic multi-cloud load-balancing pools (#5357); any harness plugs in
    claude-cloud: {soft_cap: 20, priority: 1, weight: 1.0, family: claude}
    agy-cloud: {soft_cap: 20, priority: 2, weight: 1.0, family: gemini, model: <id>}
    codex-cloud: {soft_cap: 20, priority: 3, enabled: false, family: codex, login: codex}
ledger:
  path: <path>                     # the loop's ledger, else docs/ledger.md
workflow:
  stage_skills:                    # the skill that fills a loop stage (the loop's SKILL.md, Practice; #4681)
    spec_challenge: none           # a skill name or path; unset: the loop's default (#5218)
    plan: writing-plans            # intent, spec, split, plan, build, review, land: a skill name each
    test: [tdd, my-pbt-skill]      # a skill name, a list of them, or `none`
  stalled_after_hours: 4           # for `gatekeeper.py check stalled --stalled-after-hours`
  max_passes: 3                    # the verifier pass budget `loop.py brief` enforces, one scoped pass past it (#4832)
  session_required: true           # loop.py's claim refuses a run with no session URL
  session_field_id: <id>           # the `Session` issue field's REST id, which `loop.py session-field` records
verifier:
  angles:                          # extra verifier passes (#5217), only in the repo's committed file
    security: {enabled: true, skill: <skill>, triggers: {paths: ["**/auth/**"]}}
```

**Cloud pools.** A pool's `harness_id` is an `acp:<name>` id, `acp:<pool name>` by default. A built-in pool takes its
harness's model family and ignores `family:`; a third vendor's family is its model's where the model names one, else its
`family:`, else unknown, which `cross_family: required` excludes. `harnesses:` cannot name a third vendor, so a developer
allows one with any entry for that pool in a local file (`loop.local.yml` or `~/.agents/loop.yml`); an `agent` or
`harness_id` other than the default must come from such a file too, never from the repo's.

**Daily-quota cooldown (#5379).** A start, `wait` or `watch` that fails because a pool's vendor reports its daily allowance spent
("used today's allowance", or an HTTP 429 naming a daily allowance, quota or limit) cools that pool down until the reset the error names, else the next
00:00 UTC. Pool selection skips it, a preferred or positional pool included, so starts fail over to another vendor; with
none left the start fails listing each cooldown's end. `--harness <pool>` still runs the pool you name.
`omnigent_agent.py pool-cooldown show` lists the cooldowns and `pool-cooldown clear [pool]` lifts one or all. They are
kept per host account in `${XDG_CACHE_HOME:-~/.cache}/the loop/verifier-harnesses.json`.

**Allowed harnesses.** `harnesses:` lists the harnesses the developer lets this code go to: `claude` (its cloud mode
too, on the same login), `codex` and `agy`. The first of `<repo>/.agents/loop.local.yml`, `~/.agents/loop.local.yml`
and `~/.agents/loop.yml` (or the setup file standing in for it) that sets it wins, whole, never merged, with a linked
worktree's main checkout's file read right after its own. The committed `<repo>/.agents/loop.yml` refuses it, since a
commit can't know whose login sits behind a colleague's harness. With no list only the invoking harness is allowed
(`$CODEX_THREAD_ID`, `$CLAUDECODE`, `$ANTIGRAVITY_AGENT`; `from_env.py`), and a caller with none is refused. In a cloud
VM (`$CLAUDE_CODE_REMOTE`) with no list, the VM's own `claude` is allowed, plus each harness whose login was seeded into
the environment, since seeding a login is the permission: `codex` with `$CODEX_AUTH_JSON`, `agy` with the environment
definition's `"agy_proxy_auth": true` or a login file. A refusal there names the missing login. `start` and `run` judge the
harness the agent is registered on, never its name, and refuse naming the harness, the setting and the file to edit.
A start on another host must be allowed by that host's checkout and by the calling one (the directory it runs in), and
`claude-cloud-run`'s by its launch dir and the checkout it was called for, so a project's list isn't lost there; a
workspace with none of its own follows the calling one. `agents.<role>` says what is preferred, this list what is permitted. `loop_config.py harnesses` prints the resolved
list, and the cloud verifier (`cloud_verifier.py`) applies it too.

`verifier.angles.<name>` holds `enabled`, `skill`, `triggers` (`paths`, `diff_patterns`, `labels`, `risk_levels`),
`skip_label` and `model_floor`; the loop's references/verifier-angles.md says what each does. It is the one `verifier` key
here: the rest are `.gatekeeper.yml`'s. `loop.py angles-due` reads it from the PR's base branch, so `check` refuses it in any
file but the committed `.agents/loop.yml`.

`workflow.stage_skills` was `.gatekeeper.yml`'s `practice:` (#4681), with the same stages and values; `check` refuses
`practice:` in the policy file, naming this key. Per stage the highest layer wins (`stage_skills(config)`). Where
`test` names a property-based testing skill, `check` also fails a PR CI workflow that overrides its deterministic 'pr'
profile (a `--hypothesis-profile`, a `*_PROFILE` variable or `--hypothesis-seed=random` that can run on a
`pull_request`, `pull_request_target` or `merge_group` event), naming the file and the job, since a PR's tests must
replay (#4225). Where `plan` names a skill, the loop's `loop.py claim --pr` refuses to start a build before its
`## Plan` comment.

`loop:` holds no key here: its keys are the repo policy's (`.gatekeeper.yml`), and `check` refuses one here, naming it.
`loop.ignore_branches` moved to the `guards` package's `.agents/guards.yml` (#4756), and `check` refuses it in either
file, naming that one. `workflow:` is refused in `.gatekeeper.yml`. `target_policy(data, base)` resolves a parsed `.gatekeeper.yml`'s `branches:` for a base branch
as the gatekeeper does.

This machine's own facts go in a `host:` block of `~/.agents/loop.local.yml` and nowhere else (`check` refuses it in
the setup, repo or checkout file): what the gatekeeper's `land.needs` reads for this host,
with Omnigent or without (#4683). With Omnigent, placement (`match-hosts`, `start --needs`) reads the host's generic
record on `GET /v1/hosts`, so a host that needs a capability for `land` lists it in both.

```yaml
host:
  name: <name>                     # in place of the hostname
  capabilities: [os:macos, tool:xcode, orchestration]   # <namespace>:<name>, or a plain lower-case name
  placement: auto                  # auto (default), or manual: only a run that names this host
  max_load: 8                      # the 1-minute load average ceiling
```

How many heavy runs this host takes at once is not here: it is the resources package's optional queue
(`~/.agents/resources.yml`, its `agent-limits` skill), which the gatekeeper reaches through
`GATEKEEPER_RUN_PREFIX`; `gate-host` reads the slot files that queue holds, in the gatekeeper folder of
`${XDG_CACHE_HOME:-~/.cache}`. The keys that queue replaced (`heavy_wrapper`, `min_available_mb`,
`max_swap_used_mb`, `load_wait_seconds`) are refused here with one line naming their new home (MIGRATING.md).

A `placement: {hosts: [...]}` list is refused, naming what replaced it: each host's capabilities and the repo's
`land.needs` in `.gatekeeper.yml`, with `placement: auto`. So is `.gatekeeper.yml`'s `loop.gate_exclude_hosts` on a
strict check (pre-commit): a host kept for other work is `placement: manual`, the orchestration host carries the
`orchestration` capability.

Each attribute (`harness`, `model`, `effort`, `autocompact`, `tools`, `session`, `fallback`) resolves layer first: the
highest file that sets it anywhere that applies wins, and within one file the deepest scope does (a `by_risk` or
`by_size` entry, then the role's block, then the top of `agents:`), so a lower file's `by_risk` entry never beats a
higher file's role value. The role is the `--role` file's name, else `lead` for `--top-level`; a start with no role reads
the top level only. `by_size` matches the largest `size:<S>` label on the issues the brief names (`#N` or an issue URL,
read with `gh`); `by_risk` matches a worker's highest `risk:<level>` label on them, and a verifier's `check rerun` rating
of its `--pr`, so a PR rated high never gets the low entry. Harnesses are `claude`, `claude-cloud`, `codex`, `agy` and `agy-cloud` (`harnesses:`' `agy` allows both agy ones):
the agent `auto` (`start auto ...`) starts the one the role's `harness` names, `--harness` beats both it and a
named agent (a verifier's runs that one candidate), a verifier's `harness` with its `model` and `effort` is its first
candidate and its `fallback` entries the candidates after it, each run on its own entry's `model` and `effort`, never
another harness's (none where the entry names none: the harness's own config decides). `agents.lead.autocompact` (else the top's) is the lead's
`--autocompact`, and `agents.<role>.tools` a lean child's tools. Repo policy keys (`spec`,
`land`, `risk`, `checks` and the like) belong in the repo's `.gatekeeper.yml`, and a loop.yml holding one is refused on every read, as is any
removed or moved key, a wrong value and a file that does not parse: a start fails naming the file, never runs as if
unset. A key this pack has never heard of (a newer pack's) is skipped on an ordinary read with one stderr line naming
the file and the key; `check` refuses it, naming the nearest known one (#4790).
`loop_config.py show [--role R --size S --risk R]` prints every leaf with the file it came from, `check` validates every
file and the repo's `.gatekeeper.yml` against its schema, refusing an operational key there as a policy key is refused
here (exit 1; pre-commit runs it as `lint:loop-config`). `load_gatekeeper(repo, base)` is the one Python reader of `.gatekeeper.yml`: parsed (YAML 1.2) and
validated from `origin/<base>` (else the default branch), never the working tree, so a branch can't loosen the policy
it is judged by; the working tree's copy only with `working_tree=True` (a pre-commit check, `check setup`) or with no such
ref. Each start prints `model: <id> (from flag|setup|machine|repo|checkout|harness), effort: ...` on
stderr, beside a verifier's harness and `Harnesses:` lines; the brief's
`AGENT_SIGNATURE` still names the model and effort the server recorded. `start` enforces a cross-harness family guard
pre-launch: a model from another vendor family (`claude` including `opus`/`sonnet`/`haiku`/`fable`, `gemini`, `codex`)
is refused before creating a session or VM, even when the host exposes no model list. Without `--model`, a role's
configured default model is used only when it is compatible with the target harness and (when a target catalog is
available) listed there; otherwise `start` walks the role's `fallback` entries for that harness and then matching
`cloud.pools` defaults, skipping entries with no usable model ID. If no compatible, available model ID is found from the
role default, fallbacks, or pool (including when another role configures an incompatible model or a matching fallback
omits `model`), `start` fails fast pre-launch naming `--model`. Explicit `--model` is always validated strictly with no
fallback. `start` refuses a model the agent's harness doesn't list on the host the child runs on
(`GET /v1/hosts/<host>/harnesses/<harness>/model-options`: each row's `id` and `model`, so `sonnet` and
`claude-sonnet-5-5` both pass), naming the ids it does, refuses a Codex model (`gpt-<generation>-<tier>`) when the list
has a newer generation, naming it (`--allow-older-model` for a deliberate pin), and refuses one it can't check because
the list doesn't load. When `model-options` is unsupported (HTTP 501, e.g. ACP harnesses such as `agy-cloud`), `start`
checks the selected host's `/v1/hosts` harness catalog first and falls back to the server agent record only when the
selected host has no list for that harness; only when neither exposes a list does `start` pass a family-compatible id on
unchecked, saying so: Omnigent launches an unlisted id on the harness default with no error. A launch that fails on
capacity (`server_overloaded`, a rate limit) is retried later with backoff on the same model, never on another, which
would leave the work on a model nobody chose.
