# Capability tags, operational settings and a head's lint

Read for `land.needs`, an operational key or a PR head's lint. A section or name cited here without a file is listed in the
index, [policy.md](../policy.md).

## Capability tags: `land.needs` and the environment's offers

A repo declares what a step needs, never where it runs. `land.needs` is a list of positive capability tags the host or
cloud route running `land` must offer; an empty or absent list matches every host and cloud route. A capability is
`<namespace>:<name>` or a plain name such as `orchestration` (`^[a-z][a-z0-9._-]*(?::[A-Za-z0-9._-]+)?$`), an open
vocabulary: the matcher checks the syntax and set inclusion, never a closed list. One off that form is refused when the
policy loads (and in a host's capabilities), naming it and both forms. The standard namespaces:

| namespace | meaning | examples |
| --- | --- | --- |
| `os:` | operating system; every environment offers its own, detected | `os:linux`, `os:macos` |
| `tool:` | a required toolchain | `tool:xcode` |
| `device:` | attached hardware or a simulator | `device:phone` |
| `login:` | an interactive or session login | `login:browser` |
| `secret:` | a credential or signing key available | `secret:signing-key` |
| `net:` | network reach | `net:forge-direct`: forge API writes with no proxy that refuses them (a cloud session's does) |
| `env:` | execution-environment clearance | `env:loop-work`: cleared for autonomous loop work and landing, left off a host that serves production |

The environment's offers are generic host metadata, never a repo's: the repo says what it needs, the host says what it
is. The gatekeeper reads only the environment it runs in (#4683): this host, its `os:<platform>` tag and
`net:forge-direct`, plus the `capabilities` of the `host:` map of `~/.agents/loop.local.yml` (the machine layer, which
no other layer may set):

```yaml
host:
  capabilities: [env:loop-work, tool:xcode]
  placement: auto        # manual: never matched unasked
```

Without capabilities a host never offers `env:loop-work`, so it fails closed for a repo that needs it. A cloud session
(`CLAUDE_CODE_REMOTE=true`) is the `claude-cloud` route (`LOOP_CLOUD_KIND` names another), offering `os:linux` and
`env:loop-work`, never `net:forge-direct`. An agent runner that places work matches only a host that is neither
`placement: manual` nor an orchestration host (capability `orchestration`); such a host still runs what it is
explicitly asked to. A host file that can't be read, or is off its form, is refused naming the file; where a step needs
nothing, it is not read.

A land a merge queue merges (GitHub's, or Mergify's under `land.queue: mergify`) runs nothing on the host but forge
calls, so where the policy sets no `pre_land` it drops `env:loop-work` from `land.needs` and holds every other need;
a land that merges locally, or runs a `pre_land`, keeps it (#4493).

`land` refuses (exit 1, before any PR is read, and again under the landing lock on the fetched base's policy) where a
need is not offered, naming the step, the missing capability, the host and its source: `land needs env:loop-work: host
mac-1 lacks env:loop-work (~/.agents/loop.local.yml host.capabilities)`. Picking another environment that matches is
the agent runner's job, not the gatekeeper's. Migrating the retired `land.where`: `cloud` (avoid a production host) becomes
`needs: [env:loop-work]`, with `env:loop-work` offered by the allowed worker hosts and left off the production ones;
`host` (a cloud proxy refuses the merge write) becomes `needs: [net:forge-direct]`; `both` is no `needs`. The retired
`loop.gate_exclude_hosts` is refused: mark such a host `placement: manual` or give it the `orchestration` capability.
The agent runner's `match-hosts` lists the environments that match, and the runner places a lead there.

## Operational settings

What runs the loop on a machine is not policy, so `.gatekeeper.yml` holds none of it (a key of it there is refused,
naming the file it belongs in): the agent runner's `.agents/loop.yml` holds it, the gitignored `.agents/loop.local.yml`
one checkout's own values, and its `loop_config.py` resolves them (the agent runner's skill documents the
schema): `backend` (the orchestration backend), `agents.<role>` (harness, model, effort, `autocompact`, `tools`, a
verifier's `session`), `placement` (`same machine`, `CI`, or `auto`), `cloud.worker`,
`cloud.gate`, `cloud.env`, `cloud.verifier`, `cloud.setup_script`, and `ledger.path` (the guards package's `ignore_branches` is `.agents/guards.yml`'s, Three
scopes, above; every `loop.` key is this file's). `loop_config.py check`, which
pre-commit runs, validates both files strictly. `.agents/loop.md` is the loop's prose runbook, which an agent reads
(`Standing decisions:`, how to judge a finding); no script reads it but for its `## Verifier brief`, which `loop.py brief`
puts into each verifier brief.

## A PR head's lint

A project's `.gatekeeper.yml` (its `checks.full` comment, a "runs nothing" line about a PR head) states what a PR head runs. Where it says a PR head runs no check, or only what a gate record skips, rewrite it to this rule: every PR push runs lint and format checks on its changed files, with no tests and no build, in a separate always-on `lint` job that is a required check, and only the tests run once per tree, in the queue. A gate record skips lint only when it shows lint ran on that tree. `queue-only-ci.yml` is the job's shape, and the cost is about 1 minute of Actions time a push (#2687).
