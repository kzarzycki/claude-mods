# Start options and permissions

Read when a start needs a permission mode, effort, another agent, a lean or lead setting, an author family, a signature, or a child hits a permission prompt. A section or name cited here without a file is listed in the
index, [SKILL.md](../SKILL.md). A `scripts/` path is relative to this skill's folder.

**Permission mode.** A Claude child starts in `--permission-mode <mode>`, else
`OMNIGENT_PERMISSION_MODE`, else the `--permission-mode` its Claude starter was launched with
(named on stderr; none there, none here), else the harness default; the mode is the project's or owner's
choice, set in the environment once. Omnigent applies it as the session's
`terminal_launch_args` when it launches the terminal, so `info` shows it. A Codex child never
takes a Claude mode (codex-native hands launch args to the `codex` CLI, whose terminal then never starts), so
`start` refuses `--permission-mode` words for it other than `bypassPermissions` and `default`. It starts with
`--dangerously-bypass-approvals-and-sandbox` (approval policy `never`, full-access sandbox), since a prompt
nobody answers blocks an unattended session; `--permission-mode default` keeps Codex's own stance.
A claude-cloud child takes `auto` or `bypassPermissions`, sent as the session create's
`permission_mode` (the server answers the VM's tool requests itself under bypass), from the flag, else from
`OMNIGENT_PERMISSION_MODE` when it names one of them, else from its starter's mode as the starter's record names it (named on stderr): `bypassPermissions` stays, any other
named mode gives `auto`, since in the cloud `auto` still prompts and a child never gets more than its starter.
With neither, `start` sends no mode and the host's agent default applies. A variable naming any other mode
is not applied to it, and `start` says so on stderr. `start` refuses a flag naming any other mode for it.
Another cloud harness's child (`agy-cloud`) takes no mode, from the flag (refused), the variable or the starter,
since the server answers HTTP 400 to bypass for an agent whose definition declares no default that skips approval.
Omnigent hands bypass on only from a session that runs in it itself and answers any other creator's
bypass request with HTTP 400, which `start` reports as the create's failure. Either way `start` prints the mode
the session got, read back from its record (`session <id>: permission mode <mode>`, `unknown` when
the record can't be read). Start every child through `start` or `run`, never a raw
`sys_session_create` with a mode of its own, since only these pick the mode and report it.

**No prompts.** Every Claude session `start` or `run` creates on a host, top-level lead included, also launches with
`--settings {"permissions":{"denyInsteadOfPrompting":true}}` (`NO_PROMPTS`). The exception is a `--direct` lead,
which the owner drives in person. Nobody sits at a started session's terminal, so a dialog there reaches the owner's
UI through Omnigent's `PermissionRequest` hook. With the setting, a check that would open one denies the call instead,
and the agent reads the reason and changes its approach. Its mode stays the one chosen above, and auto mode's
classifier still decides everything it decides. One case that needs this in `auto`: Claude Code's built-in removal check
(`dangerousRemoval`), which no classifier verdict clears, fires on a Bash call that defines a shell function and runs
`rm` on a variable path. Claude Code reads the setting from the flag, user and policy settings, never from a repo's
own settings, and Omnigent's bridge merges a caller's `--settings` into its own settings file with its hooks kept.

**Effort.** `--effort <level>` sets the child's reasoning effort, as its harness names the levels
(Claude, native or cloud: `low` to `max`). Without it the level comes from the loop config (Model and effort), else the harness default runs. Omnigent records
it as the session's `reasoning_effort` and turns it into the harness's own setting at launch, and the
brief's `AGENT_SIGNATURE` names the level the server recorded. A harness drops an effort it can't
apply, with no error, so `start` refuses one rather than sign an effort the child doesn't run: any
effort for a harness other than claude-native, claude-cloud and codex-native (antigravity), and a
Claude level (claude-native or claude-cloud) outside `low` to `max`, and a Codex level the chosen model's row in the host's model
list doesn't name (Codex launches that one as another level). A Codex model whose row names no
levels passes unchecked. A `claude-cloud` verifier whose effort neither `--effort`, the loop config nor the model id
gives is refused before a session is created; elsewhere the check follows the create and archives the session.

**MCP registry services.** `--mcp-registry-service NAME` (repeatable) and comma-separated
`OMNIGENT_MCP_REGISTRY_SERVICES` attach registered MCP gateway services to a started session
(`mcp_registry_services` in `POST /v1/sessions`, merged and deduplicated; omitted when empty).

**Lean children.** A Claude child started with `--role` naming a role file whose frontmatter has
`tools` (`worker.md`, `verifier.md`) gets only those built-in tools and none of the user's or project's MCP servers
(`--strict-mcp-config`, `--tools`), since every turn re-reads each loaded tool's schema and
listing; Omnigent's own server and plugins' servers stay. That roughly halves the first turn (49k to
25k input tokens on a host with a full user configuration). A role that needs more names it in the
loop config's `agents.worker.tools` or `agents.verifier.tools` (Model and effort), which `start` resolves for the
child's checkout: each entry is a tool added to the set, or an MCP server configured for the checkout (the user's,
the project's `.mcp.json` or the checkout's local one), which the child gets in its own
`--mcp-config`; `full` starts the role with every configured tool and server. Leads, the chief of
staff and other children start as configured.

**Lead window.** A Claude session started with `--top-level` compacts at the loop config's
`agents.lead.autocompact` (else `agents.autocompact`; 100k to 1M, such as
`150k`), passed as Claude Code's `--autocompact`, since every turn re-reads the whole context and a
lead's turns otherwise grow to the user's window. Without it the session starts as configured.
`CLAUDE_CODE_AUTO_COMPACT_WINDOW` outranks the flag, so a host whose user settings set the window
that way keeps it, and `start` says so: set it as the `autoCompactWindow` setting instead, which the
flag overrides. `start`'s own environment never reaches the lead, which gets the runner's, so it is
not checked. A chief of staff the owner starts in the UI gets no flag. To give it a smaller window, set
`autoCompactWindow` in its project's `.claude/settings.json`: it outranks the user's
`autoCompactWindow`, though not the environment variable.

**Other agents.** `claude` and `codex` are aliases for the native agents; any other registered
agent's name or id starts that agent, found among the server's agents, then the caller's own
(`scope=user`). `claude` and `codex` take the server's native agent, though the UI may register a
user copy of it. Several user agents can share a name, since each upload of one spec registers
another agent under it. When their records, configs (`GET /v1/agents/{id}/config`) and the permission mode in their
downloaded specs (`GET /v1/agents/{id}/download`) match apart from
identity and bookkeeping (`id`, `version`, `created_at`, `updated_at`, `object`), the name starts the newest by `created_at`: copies of one spec can't be told
apart, and an agent record has no host (`--host` picks that per session), so an id in project
config would only be wrong on another server. All three are compared since each holds fields the others
lack: the record policies, skills and terminals, the config instructions and model, the spec the permission mode. When they
differ, or a server agent shares the name (only a user agent has a config to compare), the name
fails, listing their ids (and, for user agents, each one's version and permission mode): pass the id. A server with no download route (HTTP 404 or 405; omnigent 0.27.0 has none) leaves the modes unknown: the newest starts, and `start` says so on stderr. A native harness (`*-native`) runs in a pane on this host, so it reads its brief
from a file as the aliases do; any other may run its tools on another machine, so its brief goes
inline in the first message. Permission mode applies to the aliases only, except Antigravity: it asks for approval of every
command, and its only other mode skips them all, so `start` refuses it a `--role` unless
`--permission-mode bypassPermissions` (or the variable) opts into that, which it launches with
`--dangerously-skip-permissions`. Antigravity's effort is the user's configuration: agy names it
in the model id it runs (an agy verifier on `gemini-helium-medium` runs effort `medium`), which Omnigent copies into each
session, so the launcher passes none and signs the verifier with the effort in that model.
Every harness's `Verifier:` signature takes its effort from the start's `--effort`, else from the model's name, else from the harness's own config (Codex's `model_reasoning_effort` in `config.toml`, Claude Code's `effortLevel` in `settings.json`); a verifier start whose effort none of these gives is refused, naming the harness and each place looked. On another host agy takes the brief as a file there too, written through the host's file API: the render check it makes of a pasted first line fails on a long inline paste, which scrolls the line away. Every harness's verdict is recorded the same way: `run` with `--pr N` on a verifier, and `wait --verdict --record-pr N`, post the collected report through the gatekeeper's `record verdict` (a review on the head it names), and when that fails they append a `record verdict BLOCKED: <reason>` line to the report and exit 1 with the same line on stderr. A verifier start's candidates are the loop config's `agents.verifier` (Model and effort): its `harness`, model and effort first, then each `fallback` entry, a concrete harness (`codex`, `agy`, `agy-cloud`, `claude`, `claude-cloud`) with its own model and effort, so a model only ever runs on the harness its entry names; with no harness set, `codex`, `agy`, `claude` on their harnesses' own models. It tries them in order, the `--author`'s family last, skipping one recorded unavailable in `${XDG_CACHE_HOME:-~/.cache}/the loop/verifier-harnesses.json` (or, for agy, `agy-quota.json`'s bucket for its model: it keeps its record per model group, `gemini` and `partner`, and an agy candidate on a `gemini-*` model or none reads the `gemini` key only; `omnigent_agent.py agy-quota show` prints each group's `until`, and `agy-quota clear` lifts the record after a plan upgrade), an agy one where this host offers no agy and no `--host` is given, and a cloud one (`claude-cloud`, `agy-cloud`) no online host offers or under `cloud.worker: none`, each with its reason. `agy-cloud` needs a model at or above the floor (the loop's references/placement.md, Verifier harnesses); none left fails naming every candidate's. `--harness <h>` (or a positional agent of another harness than Codex's) runs that one candidate, refused while it is recorded unavailable: agy in bypass mode (on a `--host` that has it logged in), `claude` a Claude of any `--model` (same-family for Claude-written code, so it takes `--same-family` beside `--author claude`): the loop's lead.md, Verifier harness, says when. From a cloud VM whose environment opts in to agy proxy auth, or that holds an agy login file (the check `cloud_verifier.py`'s `agy_route()` makes) `--harness agy` starts no session and exits 1 naming the one line that runs the agy pass in the VM, `cloud_verifier.py verify --pr N --brief FILE --harness agy`; from one with neither it is refused at once (exit 1) naming `agy_proxy_auth` and a host start by the coordinator, never falling back to a Claude verifier silently. When a verifier start or turn fails for a usage limit or login problem, the launcher records that harness unavailable until the provider's reset time where given (or a cooldown), and uses it again automatically once that time passes. Each verifier start writes its `Harnesses:` record beside the report (`<report>.harnesses`, each candidate `<harness>[/<model>]=selected|available|unavailable (<reason>)`; one skipped only because this host can't run it stays `available`), never in the brief, so `record verdict` carries which other-family candidates could not run into the posted review. A start with `--pr` that reads as a verifier's (`--same-family`, or a title or report name with `verifier` in it) and no verifier `--role` is refused, so a fallback never skips the report format.

**Author family.** `--author <claude|codex>` names the family that wrote what the child
reviews; without `--role` it implies the pack's `verifier` role and prints the role file it took. When a verifier's `--harness` (or positional agent) is of that family the script
refuses unless `--same-family` is given, so naming the author's family is a deliberate
choice; with neither, the loop config's candidates may fall back to it, marked same-family.
Whether a reviewer must be of the other family is the caller's policy.

**Signature.** `python3 scripts/omnigent_agent.py signature` prints `<harness>/<model>/<effort>` of the session it
runs in, read at runtime (Codex's rollout, Claude Code's `$CLAUDE_EFFORT` and transcript), so it holds
however the session started. It reads the session's Omnigent record first (`llm_model` once the harness has
reported it, and `reasoning_effort`), since a Codex child's rollout sits under a private `CODEX_HOME`. The
`AGENT_SIGNATURE=` line `start` puts atop a brief names the model the server took for the session (its
`model_override`, `?` for the harness default), never the id asked for. A lead's line ends `· Session: <its link>` (`/c/<id>`, with no server, where the host is private and GitHub does not say the
workspace's repository is private, #5741), so the
`Impl:` line it copies into its PR body names its session (#2825), a convention nothing gates on (#4679).

**Permission prompts.** An agent's workspace is the directory it was started in, so its
reads there, its children's checkouts included, never prompt, in any harness; its writes
there follow the permission mode (a Codex child under `--permission-mode default` has workspace-write, which allows them). So put each child's
checkout inside the workspace of the agent that starts it, in a directory the project
gitignores (where and how is the project's: under the engineering loop, `.agents/loop.md` § Worktree),
and run the child's command from there. Outside it, Claude Code prompts for a read, or denies it in auto mode (`cd <sibling>; grep ...` or a plain
`cat <sibling>/f`), which nobody answers, and a Codex child under `--permission-mode default` has a workspace-write sandbox that refuses a write.
No allow rule stands in for the layout: a project rule `Read(/../**)` or `Read(../**)` never
matches a sibling, an absolute `//…` or `~/…` rule names one machine's layout, and a project's
rules are ignored in a workspace nobody has trusted. Nor does an Omnigent policy: its native
hook maps ALLOW to no opinion, so Claude Code's own prompt still runs.
