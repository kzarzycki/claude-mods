# Migrating from docs/agents

Read when a repo still has `docs/agents/*.md` policy files. A section or name cited here without a file is listed in the
index, [policy.md](../policy.md).

## Migrating from `docs/agents/*.md`

Since `v0.37.44`, the pack reads policy only from `.gatekeeper.yml` and operational settings from `.agents/loop.yml`;
`docs/agents/gatekeeper.md`, `docs/agents/loop.md` and `docs/agents/issue-tracker.md` are no longer read. When
`docs/agents/gatekeeper.md` or `docs/agents/loop.md` exists without `.gatekeeper.yml`, `gatekeeper.py` (including
`check setup`) and the hooks (`hold_guard.py`, `push_merge_guard.py`, `poll_loop_guard.py`) fail closed so a repo
never silently loses gating on a pack bump (#4188).

To migrate a repository:

1. **Via Copier (recommended):** update from `kzarzycki/project-templates >= v0.21.0-dev.3` (`copier update --trust`),
   which writes `.gatekeeper.yml` and `.agents/loop.yml` and removes the legacy Markdown config files.
2. **By hand:**
   - Move the YAML block from `docs/agents/gatekeeper.md` (`## Policy`) into `.gatekeeper.yml` at the repo root,
     moving check commands from `docs/agents/gatekeeper.md` and `docs/agents/loop.md` (`full` — renamed from `gate`,
     `steps` — renamed from `gate_steps`, `not_ready_exit` — renamed from `machine_exit`, `required` — renamed from
     `required_checks`, `changed` — renamed from `affected`, `report`,
     `acceptance`, `gate_base`) under `checks:` and tracker settings from `docs/agents/issue-tracker.md` under
     `tracker:`.
   - Move operational loop settings (`backend`, `agents.<role>.autocompact`, `cloud.worker`, `cloud.env`,
     `cloud.setup_script`, etc.) from `docs/agents/loop.md` into `.agents/loop.yml`, and move any remaining agent
     prose to `.agents/loop.md`.
   - Remove `docs/agents/gatekeeper.md`, `docs/agents/loop.md` and `docs/agents/issue-tracker.md`.
3. **Verify:** run `uv run --python '>=3.11' <gatekeeper>/scripts/gatekeeper.py check setup` and confirm it exits `0`.
