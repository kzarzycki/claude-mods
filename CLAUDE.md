# claude-mods

Claude Code mods: hooks, tools and panels that change how Claude Code works.

- Mods run in-process through Claude Code's `$` hook API, built on Claude Code 2.1.288; older versions won't load them. The README's Install section names the version they're tested on.
- Work in a worktree of your own, never in another session's: `docs/agents/loop.md` § Worktree has the command.
- The README's "What the spike found about the platform" and "Not done or not verified" sections hold what's known about the platform and the mods' limits. Update them when a change proves or breaks one.

Every change that lands as a PR runs the `engineering-loop` skill, unless your personal instructions say `Engineering loop: off` and `docs/agents/gatekeeper.md`'s policy sets `opt_out: true` under `loop`. Its project facts are in `docs/agents/`.

## Conventions

- **Commits:** Conventional Commits (`feat:`, `fix:`, `docs:`, `refactor:`, `test:`, `chore:`). Optional scope: `feat(api):`.
- **Branches:** `feat/<kebab-case>`, `fix/<kebab-case>`.
- **Before committing:** show the diff and the message. Hooks run each `lint:` task on the staged files on commit; `mise run check` runs the lints and the unit tests, `mise run check:all` every check CI runs, and `mise tasks` lists the rest.
- **Secrets:** never commit `.env`. CI fails if `.env` is tracked. Add false positives to `.gitleaks.toml`.
- **Decisions:** record architecture decisions as ADRs in `docs/adr/` (start from `docs/adr/0001-record-architecture-decisions.md`).

## Tooling (Claude Code mods)

- Each mod is a folder under `plugins/`, listed in `.claude-plugin/marketplace.json`. Keep the `version` in its own `.claude-plugin/plugin.json` current.
- `mise run test` (`scripts/check.sh`) validates, unit-tests and type-checks every mod, plus the code-mode kernel's self-check. No model calls; CI runs the same.
- `e2e/run.sh [suite…]` runs real `claude` sessions with the mods loaded. It makes model calls, so it runs by hand, not in CI.
- Try a change in a session with `claude --plugin-dir plugins/<mod>`. The first load lays the mod's types into `.claude-plugin/types/`, which the type check needs.
