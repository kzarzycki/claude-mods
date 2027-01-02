#!/usr/bin/env python3
"""Start an agent through Omnigent and wait for its report.

    python3 scripts/omnigent_agent.py run <claude|codex|AGENT> <title> <brief-file> <report-path> [--role FILE|lead|worker|verifier] [--pr N] [--keep|--no-keep] [--notify]
    python3 scripts/omnigent_agent.py start <claude|codex|AGENT> <title> <brief-file> <report-path> [--role FILE|lead|worker|verifier] [--effort LEVEL] [--pr N] [--host NAME|ID (claude-cloud child)] [--top-level [--host NAME|ID [--file PATH]...] [--direct]] [--workspace DIR]
    python3 scripts/omnigent_agent.py launch-dir <remote> <branch> [<env-id>] <path> [--trust] [--clone]
    python3 scripts/omnigent_agent.py claude-cloud-env <checkout>   # alias: cloud-env
    python3 scripts/omnigent_agent.py claude-cloud-run [--checkout DIR] [--pr N] [--timeout S] -- <command...>
    python3 scripts/omnigent_agent.py ssh <host> --why <purpose> -- <command...>
    python3 scripts/omnigent_agent.py wait <session> <report-path> [--pr N] [--keep|--no-keep] [--notify]
   python3 scripts/omnigent_agent.py wait-until --every <s> --limit <s> -- <cmd>...
    python3 scripts/omnigent_agent.py wait-for (--log <file> [--pid <n|file>] | --pid <n|file> | --pr N [--until checks|merged|closed|gate|verdict] [--since <ISO time>]) [--budget <s>] [--stall <s>] [--notify]
    python3 scripts/omnigent_agent.py send <session> <brief-file> <report-path> [--pr N] [--wait] [--notify]
    python3 scripts/omnigent_agent.py relay <session> <message-file>   (send, relay: [--expires MINUTES])
    python3 scripts/omnigent_agent.py broadcast <message-file> [--stop | --decisions FILE] [--leads] [--active-hours N] [--project NAME ...] [--host NAME ...] [--include ID ...] [--exclude ID ...] [--dry-run]
    python3 scripts/omnigent_agent.py approve <session> [--decline]
    python3 scripts/omnigent_agent.py owner-said <session> <quote-file>
    python3 scripts/omnigent_agent.py status <session>...
    python3 scripts/omnigent_agent.py usage [<session>...]
    python3 scripts/omnigent_agent.py report <session> <path>
    python3 scripts/omnigent_agent.py watch [<session>...] [--children <parent>]
    python3 scripts/omnigent_agent.py reap [<session>...] [--children <parent>] [--force] [--merged [--pr N]]
    python3 scripts/omnigent_agent.py sweep [--idle-hours H] [--keep-file FILE] [--dry-run]
    python3 scripts/omnigent_agent.py hosts [--json]

``hosts --json`` prints each Omnigent host's generic metadata, and automatic placement picks by it (``host_unfit``).

``start``, ``wait`` and ``run`` print ``cold start: <n|unknown> s to first turn`` on stderr: the seconds from
the session record's ``created_at`` to the ``created_at`` of its first assistant item, ``unknown``
(never 0) when the API gives none (``start`` waits up to ``COLD_START_SECONDS`` for the turn).

``run`` is ``start`` then ``wait`` in one process: exit 0 prints the report path (a verifier's
only once it has its ``SATISFIED:`` line; ``send`` and ``wait`` take ``--verdict`` for that); exit 3 prints the
path of a question the child wrote (``<report>.question``) instead of a report; exit 1 prints the
reason and the child's last message (for a failed session, its ``last_task_error``, the resume
command and runner log) and writes ``FAILED: <code>: <message>`` to the report path, as a SIGTERM, SIGINT or SIGHUP does
(exit 128 plus its number), when no report is there (the child's, or an earlier pass's); no reader takes that line as a report.
A ``start`` whose launch fails or is stopped writes it the same way.
A report already at the path is a pass before: only one written after the launch counts. It counts
once final (``settled``): the child's turn has ended and the file is unchanged since, since a child
can rewrite its report until then. The first turn that ends with neither gets one nudge to write
it; a second fails. With ``--pr N`` (a worker in a cloud session, which can't write a host
file) the preamble, top-level or not, has the child post its report as a comment on PR N through
REST and end its turn with the comment's URL, and tells it that its checkout is the branch of the
workspace it started from and that a foreground command stops at 10 minutes; ``wait --pr N`` then writes that comment's body to the report path,
so the report is a file here as for any child; ``send --pr N`` takes only a comment created after
the report there, and reaches a session whose workspace is on another host. A lead launches it as one background command, so its
exit is the wake; ``run``, ``send`` and ``wait`` take ``--notify`` as ``wait-for`` does, running
``$LOOP_NOTIFY "exit <code>: <report path or the failure's first line>"`` once, however they end. Omnigent already wakes this session for a child that is its sub-agent or one it subscribes to: when that child ends its turn with the report in, the line is skipped and said on stderr, so a child wakes its lead once (#1086). ``send`` answers that question in the same session, also mid-turn, and returns once it is accepted (``--wait``, ``--notify`` and ``--verdict`` then wait
for the report the same way). A session whose runner Omnigent reaped after its idle timeout (a send there answers
``queued`` and never arrives) it first revives in place with a ``retry_session`` event and sends
once the runner is online; exit 4 only when that revive fails, naming its reply.
``send`` exits 7 when the message was posted and a later read (the poll that confirms it) failed:
it is out, delivery unconfirmed, and running ``send`` again is safe, since it finds the earlier
copy before it posts; a failure before the post stays exit 1.
``send`` and ``relay`` take ``--expires <minutes>`` (default 30, 0 = never): only these two tag a message; it carries its expiry and
sender, so one still queued after its sender is gone is dropped and never lands out of context.
``relay`` posts a message that owes no report (an owner's words for a lead) and returns at once:
exit 0 once it is in the history (or a copy the session has not answered yet already is: no second
one), or when only the session's running step holds it (``queued until the session's current step
ends``, it lands then), 5 while an approval prompt or a question holds it, 4 when it cannot be
delivered (archived, a failed revive, neither pending nor in the history), 7 when the message was posted and
a later read failed (delivered, unconfirmed: run it again, it posts no second copy), 8 when the
session's host is offline (nothing sent, nothing kept: run it again once the host is back).
``relay --unarchive`` unarchives an archived session first, so it resumes with its history; so does ``send --unarchive``. An open
question card (``sys_ask_user_question``: elicitation id ``question_…``, not ``elicit_question_…``) holds
nothing (``holds_input``): ``relay``, ``broadcast`` and ``watch`` treat the session as free and show
``card open: <question>``; a plain relay (or ``send``, which prints the same line before it waits) is
delivered beside it, exit 0, the line names the card still open, and the message never answers it;
``reap`` keeps it, since archiving it would end the owner's way back. A session blocked only
on questions (``ask_user_question``) holds the message behind them too (exit 5); ``relay
--answer`` gives it as each question's answer instead, exit 0, since its pending inputs wait on
the answer; an approval prompt it never answers. ``relay --from <name>`` is a notice from a task
or an agent: a first line says it is not the owner's words, and it never answers a question,
even with ``--answer``; a plain relay sent as a message opens with ``[relayed by <session>]``.
``owner-said`` exits 0 when the owner typed the quote in the session, printing a citation (link,
item, time, author) and the message, and 1 when it is only in a message an agent or Omnigent posted
(a brief, a notice, a relay) or nowhere: a lead checks a relayed owner decision with it.
``broadcast``
posts only a stop order (``--stop``), which cannot wait for a lead's next turn; any other message
is added to ``--decisions FILE`` and posted to no session, since each live post wakes every lead
to re-read its whole context. It relays one message, with ``--leads``, to every
live top-level session of the caller's labelled ``omni.role=lead``, to ``--include``'s sessions and, with ``--active-hours N``, every
top-level session of the caller's updated within N hours, all at once: never this session, an archived one or
one in an automations project, nor one with a question or approval prompt pending, which a
question would take as its answer (``skipped: waiting on a question``); ``--project``, ``--host`` and ``--exclude`` narrow the set. One line per target
(``delivered``, ``queued …``, ``skipped: <why>``, ``failed: <why>``, also for a session it could
not read); exit 1 when one failed;
``--dry-run`` only lists them. ``approve``
accepts (``--decline``: declines) every pending approval prompt, never a question, printing each
tool call it answered; exit 1 when none was pending (naming any pending question and
``relay --answer``) or a resolve failed. Whether an agent may
approve is the project's policy, not this script's. ``wait-until`` runs ``<cmd>`` every ``--every`` seconds (at most 60) until it exits 0 (exit 0) or ``--limit``
seconds pass (exit 6), so a pending condition is one foreground call. ``wait-for`` is how a role
waits on a run or a PR: it blocks up to ``--budget`` seconds (default 570, under a 10-minute tool
call; the run's expected length for one background call whose exit wakes the session, so the wait wakes once; never in a claude-cloud session, which no finished background task wakes), prints nothing meanwhile (a log with ``lock <path>`` and no ``locked`` line is waiting on the gate lock: at the budget it prints ``waiting on the gate lock (held by <pid>)`` in place of ``still running``, and a run's own budget starts at ``locked``; past 2 hours there it ends ``gave up waiting on the gate lock``, exit 6, no verdict on the change; a live ``--pid`` run not on the lock whose ``--log`` has not grown for ``--stall`` seconds (default 300; for a gate run, one whose log shows the gate lock, the project's ``timeouts.run`` instead; 0 off) is hung: its process group gets SIGTERM, then SIGKILL after 5 s, unless the pid is not the run's, and the outcome is ``stalled: no output in <log> for <n>s; killed pid <pid>'s group (rerun with a longer --stall, or --stall 0)`` and the log's last 30 lines, exit 1), and ends at the first of: the log's ``loop-exit <pid> <n>`` line (the detached
recipe's), printing ``exit <n>`` and the line before it (the gate's summary), or on red the last 30 lines, and
exiting with that code (with ``--pid``, only ``loop-exit <pid> <n>`` after ``run <pid>`` while alive;
once gone, a final bare ``exit <n>`` still counts); the pid gone (exit 0, or 1 with ``--log`` and no exit line there); PR N's
``--until`` condition settled (``checks``, the default: all done, exit 0 green, 1 red naming them;
``merged``; ``closed``: exit 0 once it holds, 1 when a PR closes unmerged; ``gate``: the PR's current
head's newest gate signal, a pass (a ``loop-gate/<head's tree>-`` record branch on origin, by its commit's date,
or a green ``gate`` status), exit 0, or a ``gate`` failure or error status, exit 1; ``verdict``: a PR comment or review naming the current head
on a ``Head:`` line holds a ``SATISFIED:`` line, exit 0 for yes and 1 for no, or a ``## Verifier question``
comment came after the head's commit, exit 1; with ``--since <ISO time>`` either ignores a signal older than it,
for a run restarted on the same head; each prints the URL it read, all through REST, so it works
from a launch dir with no working tree); else ``still running``
(exit 6; a run's own 6 prints ``exit 6`` and is an end). ``--notify`` also runs ``$LOOP_NOTIFY
<outcome>`` once it ends, unset nothing, so a
detached run's wrapper tells the session that started it (e.g. ``LOOP_NOTIFY="python3
<this script> relay --from gate <session>"``) and that session can end its turn instead of waiting. ``run`` and ``wait`` fail, naming
the paths, when a host child reports with a tracked change in its workspace that ``run`` did not see
at the start (a standalone ``wait``: any). ``status`` prints one line per session:
its state and queued inputs, then the time of its latest item and its last assistant message (``(none)`` before its first).
``report`` prints a file through the session's file API, from any host: an absolute ``<path>`` is
read on the session's host, a relative one in its workspace.
A directory prints its entries one per line; exit 4 for a missing file, 1 for any other failure.
``watch`` exits 0 as soon as one of the given sessions (or a parent's sub-agents) ends a turn, blocks on
a prompt or fails, printing each one's id, title, that change and its last assistant message; it is how a
lead or chief of staff learns of a session no ``run``, ``send`` or ``wait`` is waiting on.
``start --top-level`` subscribes the root of the caller's session tree to the lead (Omnigent's session subscription,
which revives a reaped runner to deliver), so its turn ends and prompts arrive as messages and nothing here has to keep
running; ``--direct``, a lead the owner drives in its own session, may prompt and subscribes no one. Any other
``start`` or ``run`` subscribes the calling session to its child unless that session is already the child's parent;
``--no-subscribe`` skips it, and a failed subscribe only warns. A wait on a PR is
Omnigent's ``sys_pr_watch`` and a wait on a time its ``sys_reminder_set``: this script runs no daemon.
``run``, ``wait`` and ``reap`` all finish a session through
``finish_delivered``, the one place a taken result archives it: never one that asked a
question, nor one given ``--keep`` (``run`` or ``start``, which labels it ``omni.keep``), nor one with an open question card, a pending prompt or background work (a cloud worker, verifier or gate child's taken result ends its VM's background work with it, #2052), nor a worker given ``--pr`` unless ``--no-keep`` (``--keep`` stays accepted):
a fix round or the next verifier pass reaches a kept worker with ``send``, warm, where a fresh one repeats its setup.
``start --pr`` labels the worker ``omni.pr=<owner/name>#<n>``, and fails, archiving the session, when it can't. A verifier for ``--pr`` carries the same label, so its spend groups by PR beside the worker's, but ``reap`` never holds a verifier on it. ``reap`` finishes each one that is done (not running, no prompt or input waiting) and keeps
the rest, exiting 1 when a finish failed; it keeps a ``--pr`` worker, ``--force`` included, until its PR (looked up in the
repository its label names) is merged or closed, saying why, and a PR it can't read keeps it; ``reap --merged [--pr N]``
also finishes every live ``--pr`` worker whose PR is merged or closed; it cannot tell a child still owing its report from a finished one, so it runs once every
report is in. Finishing archives the session, which keeps its transcript; nothing here deletes a
session. A session running with no new item the agent wrote (``agent_progress_at``: a message, reasoning, tool call or result, and, once it has acted, a new brief or revive; not a nudge or a server heartbeat) for ``OMNIGENT_STUCK_SECONDS`` (default 1800, longer than a foreground
command or a heavy-slot wait) is stuck: ``status`` and ``watch`` report it once as ``stuck (no activity for N min)`` (``run``'s look at a child owing a report says so once too, naming ``reap --force``), and
``reap --force`` stops its turn and archives it, printing its workspace to check with ``git status`` (a dead mutation run can
leave its patch applied); a running session with recent activity stays kept.

``claude-cloud-run`` runs one shell command in a Claude cloud session on the checkout's HEAD and exits with
its report's ``EXIT:`` code (its proof log: ``cloud_run_proof``); it refuses tracked changes and an unpushed HEAD before any session exists,
reuses ``claude-cloud-run-<repo>-<branch>`` (repo-checked, digest on collision) beside its worktree,
or, on a host with no cloud harness, starts on the host and launch dir of the project's newest cloud
session elsewhere (``cloud_placement``, read from the server), and exits ``CLOUD_RUN_FAILED`` (125) with the host
fallback when the cloud route fails; a host that stays over capacity gets the retry line instead, with no fallback.

Cloud environments (cloud-run's ``claude_environments.py``, on the host's Claude Code login, whose token goes
into a request header only, never an argument list, a log or the output). The loop config's ``cloud.worker``
(``.agents/loop.yml``) names the cloud agent; unset means ``claude-cloud`` with the policy's gate, and ``none`` means host
workers (``cloud_worker``). A cloud ``start`` sends the environment the loop config's ``cloud.envs.<owner/repo>`` or
``cloud.env`` names (``loop_config.py``), resolved to its id on this login (``GET /v1/environment_providers``), as ``cloud_environment_id``; a
``.claude/settings.local.json`` pin is written for the claude CLI, never read back, and a checkout that names none is
refused (#3751); a ``launch-dir`` given no id pins the one configured, else the one named after the repository. A name the login has no environment for is refused, naming
``claude-cloud-env`` (``cloud-env`` still works). ``claude-cloud-env <checkout>`` makes that environment (the configured
one, else the repository's name) from the checkout's committed ``.agents/scripts/cloud-setup.sh`` (the loop
config's ``cloud.setup_script`` names another) and ``.claude/claude-cloud-environment.json``, or brings the one already
there up to them (``POST /v1/environment_providers/<id>``, no ``kind``), leaving the variables they do not name as they
are. A checkout that pins an environment (its ``.claude/settings.local.json``, else its main checkout's) must pin one of
that name: another name, or a pin the login has no environment for, fails naming both before anything is made, never
a second, empty environment beside the pinned one (#2078); it is ``claude_cloud.py setup`` without the secrets and the proof, sends no secret and prints none.

Uses the local Omnigent server's HTTP API (the ``omnigent`` CLI has no session create/send):
``POST /v1/sessions`` (created empty: a child created with queued ``initial_items`` can stay idle
for good), ``POST /v1/sessions/{id}/events`` with a ``message`` event, and
``GET /v1/sessions/{id}/items`` as the history. A send answers ``queued``/``launching`` even when
the child never gets it, so the start counts only once the one line naming the brief file is a
user message in the history. A create that fails may have made the session anyway, so ``start``
looks its title up among the parent's children (``GET /v1/sessions/{parent}/child_sessions``), or
with ``--top-level`` among the project's top-level sessions (``GET /v1/sessions?project=<name>``),
and briefs that one. ``start --top-level`` starts a lead: no parent session, so the owner sees it
in the sidebar and its own children report to it, under the lead preamble; ``run`` refuses it,
since a lead asks the owner in its own session and writes no question for ``run`` to return.
``--workspace`` gives the child a workspace other than this directory, such as one holding
several repos' checkouts for a change across them; its report must be inside it. ``--host``
starts a ``--top-level`` lead on another Omnigent host, by name or id (``GET /v1/hosts``); a
child always runs on its parent's runner, except a claude-cloud child (worker or verifier), which
takes ``--host`` too (#838): the host must configure ``acp:claude-cloud`` and, since the VM lands in
the account's default environment without it, hold ``remote.defaultEnvironmentId`` in the workspace's
``.claude/settings.local.json``; all refused before the create, as is what
can't be read (start any session on the host so a file can be read through it). With no ``--host`` (``start`` or ``run``,
``--workspace`` absolute or absent) it goes to the online host configuring that harness with the most
``memory_available_mb`` that holds the workspace (printed), else stays here; a lead never moves. From a host configuring no
``acp:claude-cloud`` (#1693) the workspace is mapped to a launch dir on that host when its own path is not there: one
where the project's cloud sessions ran, pinned; with none, ``start`` refuses before the create, never a 412. A
create that times out is looked up by title for a while and reused, never repeated. On a host other than this one ``--workspace`` and the
report are absolute paths there, unchecked here, the brief goes inline in the first message since
its file would be here, and the report is written there, so follow the lead with ``watch``. With ``--pr`` it starts a cloud worker there, whose report ``wait --pr``
writes here, under ``tmp/loop/`` by its name. A verifier (a ``--role`` whose frontmatter says ``reviews``) takes ``--pr`` as the PR it
reviews, not a report channel, starts on another host's clone however many sessions hold it (it
works in a worktree of its own), and runs on the host ``--host`` names, whatever its placement, never an
orchestration host; ``--file`` writes a local
file (a proof log, the previous report) beside its report there before its brief, and
``wait --verdict`` copies its report to ``tmp/loop/`` here and prints that path,
saying it left the far worktree's tracked changes unchecked, since the file API runs no git.
``start`` waits for room on the host the new session's load lands on: ``--host``'s, else this one,
for a cloud start too, whose bridge runs there; another host is read through a live session on it. ``AGENT`` is a registered
agent's name or id; a name several agents hold starts the newest when their records, configs and permission modes match
apart from identity and bookkeeping (copies of one spec), else fails, listing their ids. A ``GET`` is retried on a timeout or reset; a ``POST`` never is. ``start`` refuses a
brief with an empty backtick span (a name an unquoted heredoc ran). Every brief or message argument is a
file or the text itself: one naming no file is the text when it holds whitespace, else exit 2;
``send`` given text keeps it in ``<report>.followup``, for a revived session to read. The server is ``--server``, else the session's ``$RUNNER_SERVER_URL``, else the one login; the host comes
from ``~/.omnigent/config.yaml``; the bearer token from Omnigent's
own ``cli_auth`` (run in the omnigent tool venv), which refreshes and persists it. Stdlib only.
"""

from __future__ import annotations

import argparse
import contextlib
import errno
import fcntl
import hashlib
import http.client
import importlib.util
import inspect
import io
import json
import math
import os
import posixpath
import random
import re
import shlex
import shutil
import signal
import socket
import ssl
import subprocess
import sys
import tarfile
import threading
import time
import zlib
from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, NamedTuple, NoReturn
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import tomllib

# A role file is a `<role>.md` at the top of an installed skill folder (or under its `roles/` folder) whose frontmatter
# says `role: <role>`. Its keys are all this backend knows of a role, so it names no skill that ships one:
#   phase       the `omni.phase` label of its sessions
#   tools       the built-in tools the role calls. A lean role's (``lean``) Claude session gets only these, with no
#               user MCP servers, whose schemas and listings it would otherwise re-read every turn; Omnigent's own and
#               plugins' servers stay. The loop config's `agents.<role>.tools` names more, or `full`. Any other role keeps
#               every tool and server
#   lean        a PR's throwaway child role: its Claude sessions launch lean (with ``tools``), and a merge or a taken
#               result may finish them
#   leads       a lead role: targeted by ``broadcast --leads``, checked for off-request warnings and STILL WORKING
#   manager     a standing manager role: kept by ``sweep``, and allowed to start an agy session on an orchestration host
#   one-per-pr  one session of it runs per PR (#1806), and a newer one on the same PR replaces an idle kept one
#   reviews     it reviews a PR: `--pr` names that PR, not a report channel; stopped sessions release their workspace
#   label-only  a `--role` name that only labels the session; the brief carries nothing of the file
FRONTMATTER = re.compile(r"\A---\n(.*?)^---\n", re.DOTALL | re.MULTILINE)


def frontmatter(path: Path) -> dict[str, str]:
    """The flat ``key: value`` lines of ``path``'s frontmatter; `{}` when it has none or can't be read."""
    try:
        found = FRONTMATTER.match(path.read_text())
    except (OSError, UnicodeDecodeError):
        return {}
    lines = found[1].splitlines() if found else []
    pairs = (line.partition(":") for line in lines if line[:1].isalpha())
    return {key.strip(): value.strip() for key, sep, value in pairs if sep}


def modified(path: Path) -> float:
    """``path``'s mtime, 0 when it has gone."""
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0


def skill_roots() -> list[Path]:
    """The skills directories role files are read from, nearest first: this skill's own, the plugins beside it (a
    checkout of the pack), a Claude Code plugin cache's newest versions, then the project's."""
    up = Path(__file__).resolve().parents
    roots = [up[2]]
    if len(up) > 4 and (up[4] / ".claude-plugin" / "marketplace.json").is_file():
        roots += sorted(up[4].glob("[!.]*/skills"))
    # a plugin version with no marketplace at its root is a cache entry, as `_installed.in_tree` tells it apart: a
    # checkout's plugin has a plugin.json too, and the folder above a checkout holds other repositories
    elif len(up) > 5 and (up[3] / ".claude-plugin" / "plugin.json").is_file():
        cached = up[5].glob("[!.]*/[!.]*/skills")
        live = [path for path in cached if not (path.parent / ".orphaned_at").exists()]
        roots += sorted(live, key=modified, reverse=True)
    with contextlib.suppress(FileNotFoundError):  # a removed working directory has no skills
        roots.append(Path.cwd() / ".claude" / "skills")
    return roots


def role_files() -> dict[str, Path]:
    """Each installed role's file by its name, the nearest one winning."""
    found: dict[str, Path] = {}
    for root in skill_roots():
        for pattern in ("*/*.md", "*/roles/*.md"):
            for path in sorted(root.glob(pattern)):
                if path.stem not in found and frontmatter(path).get("role") == path.stem:
                    found[path.stem] = path
    return found


def role_fields(role: str | None) -> dict[str, str]:
    """``--role``'s frontmatter: the file's own, else (a project's own copy with none) the installed role's of the
    same name; `{}` with no role."""
    if not role:
        return {}
    path = Path(role)
    if (own := frontmatter(path)).get("role"):
        return own
    installed_file = role_files().get(path.stem)
    return frontmatter(installed_file) if installed_file else {}


def declares(fields: Mapping[str, str], key: str) -> bool:
    """Whether a role's frontmatter sets ``key`` to anything but ``false``."""
    return fields.get(key, "false").lower() != "false"


def roles_with(key: str) -> tuple[str, ...]:
    """The installed roles whose frontmatter sets ``key``: what a live session's ``omni.role`` label is matched on."""
    return tuple(name for name, path in role_files().items() if declares(frontmatter(path), key))


def lean(role: str | None) -> bool:
    """Whether ``--role`` launches lean: a role declaring ``lean`` whose frontmatter names its ``tools``."""
    fields = role_fields(role)
    return declares(fields, "lean") and "tools" in fields


def loop_skill() -> str:
    """The name of the skill that ships the reviewing role, which briefs cite for its rules and whose cache folder
    this driver shares; this skill's own name where none is installed."""
    reviewer = next((p for p in role_files().values() if declares(frontmatter(p), "reviews")), None)
    return reviewer.parent.name if reviewer else "omnigent-agents"


LOOP = loop_skill()
# Claude Code's own setting: a check that would open a permission dialog denies the call instead, with the reason the
# agent reads. Nobody sits at a started session's terminal, so its dialog reaches the owner's UI instead (#3358).
# Claude Code reads it from flag, user and policy settings, never a repo's; Omnigent's bridge merges it into its own.
DENY_PROMPTS = {"permissions": {"denyInsteadOfPrompting": True}}
NO_PROMPTS = ["--settings", json.dumps(DENY_PROMPTS)]
# the variables that name a session's role to its hooks (guards-hooks' approve_guard reads AGENT_ROLE)
ROLE_VARS = ("OMNIGENT_ROLE", "AGENT_ROLE")
# the reason a declined prompt gives the child, which Claude reads as its denial message
NO_ONE_ANSWERS = (
    "Declined: nobody answers permission prompts in this session, which runs unattended."
    " Change the approach, or report what you need to the session that started you."
)
COLD_START_SECONDS = 20.0  # how long ``start`` waits for a first turn to time (``wait`` has one)
# the repo's loop config (loop_config.py's), which a far host's session reads through Omnigent
LOOP_YML = Path(".agents") / "loop.yml"
COMPACT_ENV = "CLAUDE_CODE_AUTO_COMPACT_WINDOW"  # outranks Claude Code's --autocompact flag
AGENTS = {"claude": "claude-native-ui", "codex": "codex-native-ui"}


def alias(name: str) -> str:
    """An alias in any case as its AGENTS key, since the role files write `Codex` in prose (#3837); any other
    name exactly as given, since a registered agent's name is case-sensitive."""
    return name.lower() if name.lower() in AGENTS else name


# an agent record and config field that names or dates one agent, not what it does
IDENTITY = ("id", "version", "created_at", "updated_at", "object")
CONFIG = Path.home() / ".omnigent" / "config.yaml"
AUTH_TOKENS = Path.home() / ".omnigent" / "auth_tokens.json"
# the label start puts on a --pr worker: the PR whose closing or merge ends it
PR_LABEL = "omni.pr"
PR_REFS = "pr"  # a fetched PR head's ref folder under its remote
HEAD_LABEL = "omni.head"  # the PR head a verifier was started on, so a second pass on that head is found (#2987)
PHASE_LABEL = (
    "omni.phase"  # the loop phase a session works in, beside `omni.role` and `omni.pr` (#945)
)
# who started a session: the pack's own label on a top-level one it creates, and Omnigent's on one
# its session tool creates (read too, as is a top-level field, should the server add one)
CREATOR_LABEL, OMNIGENT_CREATOR_LABEL = "omni.created_by", "omnigent.created_by_session_id"
RUNNING = {"running", "launching", "queued", "starting"}
POLL_SECONDS = 5.0
TOKEN_SECONDS = 30.0
HTTP_SECONDS = 30.0
# An archive of a claude-cloud session waits while its bridge archives the claude.ai session, which ends the VM: up to
# about 65 s, so a slower return is no failure (#2052). It is a PATCH, never retried.
ARCHIVE_SECONDS = 120.0
START_CONFIRM_SECONDS = 300.0  # how long `start` waits for the brief to show in the history
LATE_BRIEF_SECONDS = HTTP_SECONDS  # the grace a missed confirm gives a brief the server still holds
ERROR_BODY_BYTES, ERROR_BODY_SECONDS = (
    2048,
    2.0,
)  # of an HTTP error's body: its reason, never a stall
# Idle with the brief last for this long: a turn that ended with no output. Shorter is not proof:
# claude-native was seen idle for 15 s mid-turn, with the brief last, before its reply came.
IDLE_GRACE_SECONDS = 30.0
# A report and history this quiet while the session still reads ``running``: a lost turn end
# (kzarzycki/omnigent#4), so the report is final. Long, since a lead waits on its children quietly.
SETTLE_SECONDS = 600.0
# Out of its turn this long, the report unchanged as long: the turn has ended. One idle look is no
# proof, since a session can read idle mid-turn (IDLE_GRACE_SECONDS above).
TURN_END_SECONDS = 30.0

# how long one listing of every session serves ``Omnigent.creations``: well inside the prompt's hold
CREATED_SECONDS = 30.0
# A PR with this label is parked on purpose and dropped from the merge queue by a rule (#2164): nobody
# resumes it but the one who parked it (#2316).
HOLD_LABEL = "loop:hold"

TITLES = 20  # <title>, then <title>-r2 up to this many: a create refused as taken tries the next
# A loaded server times out reads the child never noticed; a GET is retried after each of these.
RETRY_SECONDS = (2.0, 5.0, 15.0, 30.0, 60.0)  # a GET outlasts a server restart
# socket.timeout: Python 3.9; an SSL EOF, a refusal or an abort: a server restarting or overloaded
TRANSIENT = (
    TimeoutError,
    socket.timeout,
    ConnectionResetError,
    ConnectionRefusedError,
    ConnectionAbortedError,
    ssl.SSLEOFError,
    socket.gaierror,  # name resolution on an overloaded host
)
NO_ROUTE = (404, 405)  # a server whose release lacks the route
TRANSIENT_HTTP = (502, 503, 504)  # a proxy or server that cannot serve right now
# A 503 revive waits these out: a cold-starting runner answers it until its session is initialized (#5052)
REVIVE_BACKOFF = (15.0, 30.0)
# Writes Omnigent holds for the owner's approval when made as a tool call: the client refuses
# them without `owner=True`, so an agent whose call waits on the owner can't make it over REST.
APPROVAL_GATED = re.compile(r"/v1/(scheduled-tasks|policies|sessions/[^/]+/policies)(/|\?|$)")
EMPTY_SPAN = re.compile(r"(?<!`)``(?!`)")  # a name an unquoted heredoc ran as a command
# An RST literal (``-``): text with no space after the opening pair or before the closing one,
# blanked first so nested literals inside a CommonMark span (` `` `x` and ``y`` and `z` `` `)
# do not prematurely close the outer double-backtick span.
RST_LITERAL = re.compile(r"(?<!`)``(?=[^\s`])[^`\n]*(?<=[^\s`])``(?!`)")


def _blank_code_spans(text: str) -> str:
    """Replace valid CommonMark inline code spans on each line with spaces of the same length,
    preserving newlines so empty-span line numbers stay exact (#3617).

    First blanks tight double-backtick literals (`RST_LITERAL`), then scans remaining backtick runs
    left-to-right per CommonMark §6.1 (matching an opening run of length N with the next run of
    exact length N on the same line). For N == 2, leading/trailing padding spaces are accepted only
    when they pad an inner backtick (with at most one balancing trailing space when only the left
    side starts with a backtick, per CommonMark §6.1), so lost heredoc commands (`the `` file and
    a `` helper`, `set `` `x` then ``y`` `` here`, or `the `` file and ``` `` ``` `) still fail
    `EMPTY_SPAN`.
    """
    out: list[str] = []
    for raw in text.splitlines(keepends=True):
        line = RST_LITERAL.sub(lambda m: " " * len(m.group(0)), raw)
        runs = [(m.start(), m.end(), m.end() - m.start()) for m in re.finditer(r"`+", line)]
        buf = list(line)
        i = 0
        while i < len(runs):
            start, after_open, length = runs[i]
            j = next((k for k in range(i + 1, len(runs)) if runs[k][2] == length), None)
            if j is not None:
                close_start, close_end, _ = runs[j]
                if length != 2:
                    valid = True
                else:
                    inner = line[after_open:close_start]
                    starts_bt = inner.lstrip(" ").startswith("`")
                    ends_bt = inner.rstrip(" ").endswith("`")
                    left_ok = bool(inner) and (not inner[0].isspace() or starts_bt)
                    balanced_right = (
                        starts_bt
                        and inner[-1] == " "
                        and len(inner) >= 2
                        and not inner[-2].isspace()
                    )
                    right_ok = bool(inner) and (
                        not inner[-1].isspace() or ends_bt or balanced_right
                    )
                    valid = left_ok and right_ok
                if valid:
                    buf[start:close_end] = [" "] * (close_end - start)
                    i = j + 1
                    continue
            i += 1
        out.append("".join(buf))
    return "".join(out)


RUNNER_LOGS = Path.home() / ".omnigent" / "logs" / "runner"
# Both nudges open with NO_REPORT, so OWN_LINES finds either however the rest is worded.
NO_REPORT = "Your turn ended without the report."
# `claude -p` prints nothing until it ends, so wait-for's default stall limit kills a healthy verifier pass (#5301)
CLOUD_VERIFIER_STALL = (
    " (add `--stall 0` for a `cloud_verifier.py verify` run, which may print nothing until it ends)"
)
# What a cloud session's nudge says in place of "poll a run you started detached": that run died.
CLOUD_RUN_NUDGE = (
    "A run you started in the background may not have outlived your turn (a cloud VM may not): check"
    " whether it finished and posted its result, restart it only if it did not, and wait on it in"
    f" the foreground with `wait-for --budget 570`{CLOUD_VERIFIER_STALL}, called again on `still running` ({LOOP}'s verifier.md, its long-run rule),"
)
NUDGE = NO_REPORT + " Poll any long run you started detached, then write the report to {report}."
# A cloud worker's report: a comment on the PR its last message links (wait --pr).
COMMENT_URL = re.compile(
    r"https://github\.com/([\w.-]+/[\w.-]+)/(?:pull|issues)/(\d+)#issuecomment-(\d+)"
)
# A cloud worker's reply opening with this line carries its report: its own post failed, so ``wait``
# posts it on the PR from this host.
UNPOSTED = "UNPOSTED REPORT"
# its first line, however formatted: the brief quotes it in backticks, so `x` or **x** too
UNPOSTED_LINE = re.compile(rf"[\W_]*{UNPOSTED}[\W_]*?(\n|$)")
PR_NUDGE = (
    NO_REPORT + " " + CLOUD_RUN_NUDGE + " then post the"
    " report as a comment on PR #{pr} as your brief says and reply with only the comment's URL."
)
# PR_NUDGE for a worker held from posting (pr_preamble), which never posts
HELD_NUDGE = (
    NO_REPORT + " " + CLOUD_RUN_NUDGE + " then reply with the line `{unposted}` and the report as"
    " your brief says, without posting it."
)
# The claude-cloud bridge's two failures that are no fault of the child (#510): its bootstrap
# failed before the brief reached the cloud (retried in a fresh session), or the cloud session
# made no progress past its stall limit and is left as it is (continued with one message).
SETUP_FAILED = "cloud session setup failed"
STALLED = ("made no progress", "next message continues it")
CONTINUE = (
    "Your session made no progress for a while and was stopped. Continue from where you left off."
)
# A crash: the child's terminal exited (a closed terminal, a crash on its host) or its runner went
# away. The session holds its whole context and half-done work, so it is resumed in place, once:
# revived (``revive``, the web UI's "Resume session") and sent CRASHED (#3360).
CRASH_CODES = ("required_terminal_exited", "runner_disconnected")
CRASHED_ERROR = re.compile(
    r"\bterminal\b.{0,40}?\b(exited|closed|was closed|gone|died|killed)\b"
    r"|\brunner (lost|is offline|disconnected|went away|gone|exited|crashed)",
    re.IGNORECASE,
)
CRASHED = (
    "Your session crashed (its terminal exited or its runner went away) and was resumed in place."
    " Continue from where you left off."
)
# A continued session can still read failed, the stall's or crash's own end, until its new turn starts.
CONTINUE_SECONDS = 120.0
# The line after a revive, which can relaunch a session with its context dropped: it names the
# brief files and the report. Like the resume line, no instruction; found by this fixed start.
REVIVED = "Your session was restarted and may have lost its context."

# A failure whose text matches one of these is a usage limit: the account behind every session
# ran out, so every session fails alike until it resets (at the time the text may print) or the
# owner resets it early. Each is transient too, but parked with the others rather than revived on
# its own: one probe revive at a time, all revived once it succeeds, and one report for them all.
USAGE_LIMIT_ERRORS = (
    r"\bhit your\b.{0,40}?\blimit",  # "You've hit your weekly limit · resets Nov 16, 6am (UTC)"
    r"\busage limit",
)

RESETS = re.compile(
    r"\bresets\s+(?:(?P<month>[a-z]{3})[a-z]*\.?\s+(?P<day>\d{1,2}),?\s+)?"
    r"(?P<hour>\d{1,2})(?::(?P<minute>\d\d))?\s*(?P<half>[ap]m)\s*\((?P<zone>[^)]+)\)",
    re.IGNORECASE,
)
# Codex's refusal: "try again at Dec 19th, 2026 2:26 PM": an ordinal day, an optional year and no zone (the host's own)
TRY_AGAIN_AT = re.compile(
    r"\btry\s+again\s+at\s+(?P<month>[a-z]{3})[a-z]*\.?\s+(?P<day>\d{1,2})(?:st|nd|rd|th)?"
    r"(?:,?\s+(?P<year>\d{4}))?,?\s+(?P<hour>\d{1,2}):(?P<minute>\d\d)\s*(?P<half>[ap]m)\b",
    re.IGNORECASE,
)
MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")


# Antigravity's out-of-quota banner: "Individual quota reached. Please upgrade ... Resets in 129h5m17s." The agent prints it
# and then sits idle, so a turn that ended on it is a failure, and the reset time it names holds every later gemini
# start (#2919). Both parts must be there, so a Claude or Codex turn that says "quota reached" is never one.
AGY_QUOTA = re.compile(r"\bIndividual quota reached\b", re.IGNORECASE)
AGY_RESETS_IN = re.compile(r"\bresets?\s+in\s+((?:\d+\s*[dhms]\s*)+)", re.IGNORECASE)


def agy_quota_reset(text: str, now: float) -> tuple[float, str] | None:
    """The instant (epoch seconds) and the printed duration of an Antigravity quota banner in ``text``, else None:
    text with no ``Individual quota reached`` and a ``Resets in`` time is no banner."""
    if not AGY_QUOTA.search(text) or not (match := AGY_RESETS_IN.search(text)):
        return None
    seconds = sum(
        int(n) * {"d": 86400, "h": 3600, "m": 60, "s": 1}[u.lower()]
        for n, u in re.findall(r"(\d+)\s*([dhms])", match[1], re.IGNORECASE)
    )
    return now + seconds, match[1].strip()


def agy_quota_path() -> Path:
    """Where the last Antigravity quota-out is recorded, one file per host account."""
    cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / LOOP
    return cache / "agy-quota.json"


AGY_ERROR_ID = re.compile(r"\bError ID:\s*([0-9a-f][0-9a-f-]{7,})", re.IGNORECASE)


def agy_quota_state() -> dict:
    """The recorded quota-out: ``until`` (its latest reset) and ``seen`` (each banner's Error ID with its reset)."""
    try:
        state = json.loads(agy_quota_path().read_text())
    except (OSError, ValueError):
        return {}
    return state if isinstance(state, dict) else {}


# agy's two quota buckets run out separately: its Gemini models and the partner models it also serves (#3038).
AGY_GROUPS = ("gemini", "partner")
AGY_QUOTA_MODEL = re.compile(
    r"\bIndividual quota reached for\s+([A-Za-z0-9][\w.\-/]*)", re.IGNORECASE
)


def agy_quota_group(text: str) -> str:
    """The model group an Antigravity quota banner is for: ``partner`` when it names a model that is not a Gemini
    one, else ``gemini`` (a banner naming no model is the Gemini bucket's, the one a verifier start spends)."""
    named = AGY_QUOTA_MODEL.search(text)
    return "partner" if named and not named[1].lower().startswith("gemini") else "gemini"


def agy_quota_untils(state: dict) -> dict[str, float]:
    """The reset of each model group in a recorded ``state``; a record from before the groups, one ``until``
    number, is the Gemini group's."""
    until = state.get("until")
    if isinstance(until, dict):
        found: dict[str, float] = {}
        for group, value in until.items():
            try:
                found[str(group)] = float(value)
            except (TypeError, ValueError):
                continue
        return found
    try:
        return {"gemini": float(until)} if until else {}
    except (TypeError, ValueError):
        return {}


def write_agy_quota(untils: dict[str, float], seen: dict) -> None:
    path = agy_quota_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"until": untils, "seen": seen}))
    except OSError:
        pass  # the failed turn still names the reset; only the start's refusal is lost


def record_agy_quota(reset: float, key: str | None = None, group: str = "gemini") -> None:
    """Record that Antigravity's quota of model ``group`` is out until ``reset``, never lowering an earlier, later
    reset, and the banner's Error ID ``key`` as seen, so the same banner left in a pane later is no new quota-out."""
    state = agy_quota_state()
    seen = state.get("seen") if isinstance(state.get("seen"), dict) else {}
    if key:
        seen[key] = reset
    untils = agy_quota_untils(state)
    untils[group] = max(untils.get(group, 0.0), reset)
    write_agy_quota(untils, seen)


def clear_agy_quota() -> None:
    """Set every group's reset to 0 and keep ``seen``, so a banner still on an open pane is not counted again."""
    state = agy_quota_state()
    seen = state.get("seen") if isinstance(state.get("seen"), dict) else {}
    write_agy_quota({group: 0.0 for group in {*AGY_GROUPS, *agy_quota_untils(state)}}, seen)


def agy_quota_until(now: float, group: str = "gemini") -> float | None:
    """The reset instant of a recorded quota-out of model ``group`` still in force at ``now``, else None: a Gemini
    start reads the Gemini group only."""
    until = agy_quota_untils(agy_quota_state()).get(group, 0.0)
    return until if until > now else None


def agy_quota_show() -> str:
    """One line per model group with a recorded reset: the group and its ``until`` (UTC), or ``none``."""
    untils = agy_quota_untils(agy_quota_state())
    now = time.time()
    lines = []
    for group in sorted({*AGY_GROUPS, *untils}):
        until = untils.get(group, 0.0)
        shown = (
            f"{datetime.fromtimestamp(until, timezone.utc):%Y-%m-%d %H:%MZ}"
            if until > now
            else "none"
        )
        lines.append(f"{group}: until {shown}")
    return "\n".join(lines)


def agy_banner(
    text: str, now: float, need_id: bool = False, baseline: frozenset[str] | set[str] = frozenset()
) -> tuple[float, str, str | None, str] | None:
    """The newest fresh Antigravity quota banner in ``text`` as (reset instant, printed duration, Error ID, model group), else None.
    Each banner is the text from its ``Individual quota reached`` to the next one. One whose Error ID was recorded
    keeps its first reset and counts only while that is ahead (an old one left in scrollback is none). One whose ID is
    in ``baseline`` (the pane's IDs when the wait attached) is older than this wait, and none: a pane holds no
    timestamp, so only a banner that appeared after the wait attached is fresh. With ``need_id`` (a pane, which may hold
    anything an agent quoted) a banner with no Error ID is none."""
    starts = [m.start() for m in AGY_QUOTA.finditer(text)]
    seen = agy_quota_state().get("seen")
    seen = seen if isinstance(seen, dict) else {}
    for i in reversed(range(len(starts))):
        block = text[starts[i] : starts[i + 1] if i + 1 < len(starts) else None]
        if not (found := agy_quota_reset(block, now)):
            continue
        match = AGY_ERROR_ID.search(block)
        key = match[1] if match else None
        if need_id and not key:
            continue
        if key and key in seen:
            try:
                first = float(seen[key])
            except (TypeError, ValueError):
                continue
            if first > now:
                return first, found[1], key, agy_quota_group(block)
            continue
        if key and key in baseline:
            continue
        return found[0], found[1], key, agy_quota_group(block)
    return None


def agy_quota_banner(info: dict, items: list[dict]) -> tuple[float, str, str | None, str] | None:
    """The quota banner the harness reported since the last user message, else None: an agy session's non-assistant
    items only (an error), since an assistant that quotes the banner has said nothing of its own quota, and
    another harness's session never has one."""
    if not agy_session(info):
        return None
    now = time.time()
    for item in reversed(items):
        if item.get("role") == "user":
            break
        if item.get("role") == "assistant":
            continue
        if found := agy_banner(text_of(item), now):
            return found
    return None


AGY_SILENT_SECONDS = (
    300.0  # an agy session with no assistant item this long after its brief is read at its pane
)


_AGY_TOKEN = re.compile(r"(?:^|[^a-z])agy(?:[^a-z]|$)")
_OMP_TOKEN = re.compile(r"(?:^|[^a-z])omp(?:[^a-z]|$)")


def _harness_signature_name(text: str) -> str:
    """Short family prefix for ``signature`` (``cc``, ``codex``, ``omp``, ``agy``), else ''."""
    lower = text.lower()
    for key, name in (
        ("claude", "cc"),
        ("codex", "codex"),
        ("antigravity", "agy"),
    ):
        if key in lower:
            return name
    if _OMP_TOKEN.search(lower):
        return "omp"
    if _AGY_TOKEN.search(lower):
        return "agy"
    return ""


def agy_session(info: dict) -> bool:
    """Whether ``info`` is an Antigravity session (its harness or agent name says so)."""
    return any(
        _harness_signature_name(str(info.get(field) or "")) == "agy"
        for field in ("harness", "agent_name")
    )


def agy_pane(sid: str) -> str:
    """The text of the terminal pane agy runs in, which is the only place its quota banner appears (the session's
    history holds the brief and nothing else). ``$OMNIGENT_AGY_PANE_CMD`` names the command that prints ``sid``'s own
    pane (``{sid}`` is replaced by its id); with none set, nothing is read, since a scan of every pane would
    attribute another session's banner to this one. Empty when it reads nothing: the pane then lives where this
    script can't see it (the harness-side fix)."""
    template = os.environ.get("OMNIGENT_AGY_PANE_CMD")
    if not template:
        return ""
    try:
        return subprocess.run(
            template.replace("{sid}", sid),
            shell=True,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def agy_quota_failure(sid: str, banner: tuple[float, str, str | None, str]) -> Fail:
    """Record the quota-out ``banner`` and the failure of session ``sid`` naming its reset time."""
    record_agy_quota(banner[0], banner[2], banner[3])
    return Fail(
        f"session {sid} ended: Antigravity's quota is out (resets in {banner[1]}, at"
        f" {datetime.fromtimestamp(banner[0], timezone.utc):%Y-%m-%d %H:%MZ}); start the verifier on"
        " Codex (--harness codex) until then"
    )


def agy_pane_ids(sid: str) -> set[str]:
    """The Error IDs the pane of ``sid`` already shows: what a wait that attaches now did not see arrive."""
    return set(AGY_ERROR_ID.findall(agy_pane(sid)))


AGY_NOTED: set[str] = set()


def agy_silent_banner(
    sid: str, info: dict, items: list[dict], baseline: set[str] | None = None
) -> tuple[float, str, str | None, str] | None:
    """The quota banner that appeared in the pane of an agy session that has said nothing since its brief,
    ``AGY_SILENT_SECONDS`` on: the banner never reaches its history, so the history alone reads as a stall or an
    endless turn. Read only through ``$OMNIGENT_AGY_PANE_CMD``; with none set the session's silence is said once on
    stderr, naming it."""
    if not agy_session(info) or any(
        i.get("type") == "message" and i.get("role") == "assistant" for i in items
    ):
        return None
    sent = [float(i.get("created_at") or 0) for i in items if i.get("role") == "user"]
    if not sent or time.time() - max(sent) < AGY_SILENT_SECONDS:
        return None
    if not os.environ.get("OMNIGENT_AGY_PANE_CMD"):
        if sid not in AGY_NOTED:
            AGY_NOTED.add(sid)
            print(
                f"session {sid} is Antigravity and has said nothing for {AGY_SILENT_SECONDS:.0f}s: its quota banner"
                " shows only in its terminal pane, which this wait reads only through $OMNIGENT_AGY_PANE_CMD"
                " (unset); check the pane if it stays silent",
                file=sys.stderr,
            )
        return None
    return agy_banner(agy_pane(sid), time.time(), need_id=True, baseline=baseline or set())


def reset_time(text: str, now: float) -> float | None:
    """The instant (epoch seconds) a usage limit's ``resets Nov 16, 6am (UTC)`` names: the first
    one after ``now``, so a date with no year rolls into the next year, and a time with no date
    (``resets 6:30pm (Europe/Warsaw)``) into the next day. ``None`` when ``text`` names none, or
    names a zone or date that does not exist."""
    match = RESETS.search(text)
    if not match:
        return None
    try:
        zone = ZoneInfo(match["zone"].strip())
    except (ValueError, ZoneInfoNotFoundError):
        return None
    hour = int(match["hour"]) % 12 + 12 * (match["half"].lower() == "pm")
    minute = int(match["minute"] or 0)
    today = datetime.fromtimestamp(now, zone)
    if match["month"]:
        if match["month"].lower() not in MONTHS:
            return None
        month, day = MONTHS.index(match["month"].lower()) + 1, int(match["day"])
        days = [(year, month, day) for year in (today.year, today.year + 1)]
    else:
        days = [(d.year, d.month, d.day) for d in (today, today + timedelta(days=1))]
    for year, month, day in days:
        try:
            at = datetime(year, month, day, hour, minute, tzinfo=zone).timestamp()
        except ValueError:  # Feb 30, or Feb 29 in a year without one
            continue
        if at > now:
            return at
    return None


# Default cooldown when a verifier harness refuses a start for a usage limit or login problem without naming a reset
# time (#3132).
HARNESS_UNAVAILABLE_DEFAULT_SECONDS = 3600.0
HARNESS_USAGE_LIMIT = re.compile(
    "|".join(
        (
            *USAGE_LIMIT_ERRORS,
            r"\bIndividual quota reached\b",
            r"\bquota\s+(?:exceeded|reached|exhausted|is out)\b",
            r"\binsufficient_quota\b",
            r"\brate[ _]limit",
        )
    ),
    re.IGNORECASE,
)
HARNESS_LOGIN_PATTERNS = (
    r"\bnot logged in\b",
    r"\bplease log ?in\b",
    r"\blogin required\b",
    r"\bneeds? login\b",
    r"\bno login\b",
    r"\bauth(?:entication)?[ _](?:failed|required|expired|error)\b",
    r"\bunauthenticated\b",
    r"\bunauthorized\b",
    r"\btoken expired\b",
    r"\bexpired token\b",
    r"\binvalid[ _]api[ _]key\b",
    r"\brefresh token\b.{0,40}?\b(?:invalid|expired|revoked)\b",
    r"\bsign in\b.{0,40}?\b(?:required|again|expired)\b",
)
HARNESS_LOGIN_ERRORS = re.compile("|".join(HARNESS_LOGIN_PATTERNS), re.IGNORECASE)
RELATIVE_RESET = re.compile(
    r"\b(?:resets?|try again)\s+in\s+((?:\d+\s*(?:days?|d|hours?|hrs?|h|minutes?|mins?|m|seconds?|secs?|s)\s*,?\s*)+)",
    re.IGNORECASE,
)
ISO_RESET = re.compile(
    r"\b(?:resets?(?:\s+at)?|until)\s+(\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2})?(?:Z|[+-]\d{2}:?\d{2}))",
    re.IGNORECASE,
)
_UNIT_SECONDS = {
    "d": 86400,
    "day": 86400,
    "days": 86400,
    "h": 3600,
    "hr": 3600,
    "hrs": 3600,
    "hour": 3600,
    "hours": 3600,
    "m": 60,
    "min": 60,
    "mins": 60,
    "minute": 60,
    "minutes": 60,
    "s": 1,
    "sec": 1,
    "secs": 1,
    "second": 1,
    "seconds": 1,
}


# A cloud vendor's daily allowance is spent (#5379): the record that cools its pool down, in the same file as the
# harness records. It needs the vendor's refusal of "today's allowance", or both a daily allowance, quota or limit
# and a word saying it ran out, so prose that only names a daily limit records nothing.
DAILY_QUOTA_REASON = "daily quota"
DAILY_QUOTA = re.compile(
    r"\bdaily(?![a-z])[\w\s()-]{0,60}?(?<![a-z])(?:allowance|quota|limit)(?![a-z])",
    re.IGNORECASE,
)
QUOTA_SPENT = re.compile(
    r"\b429\b|\bexhaust|\bexceeded\b|\breached\b|\bused up\b|\brun out\b|\bresource_exhausted\b"
    r"|\btoo many requests\b",
    re.IGNORECASE,
)


# claude.ai's refusal of a new cloud environment: "You've used today's allowance of remote agent environment time,
# so a new environment can't start right now."
TODAY_SPENT = re.compile(r"\bused(?: up)? today['\u2019]s allowance\b", re.IGNORECASE)


def daily_quota_reset(text: str, now: float) -> float | None:
    """When the daily-quota exhaustion in `text` ends, else None for text that reports none: the reset it names, or
    the next 00:00 UTC."""
    if not (TODAY_SPENT.search(text) or (DAILY_QUOTA.search(text) and QUOTA_SPENT.search(text))):
        return None
    # ponytail: a vendor that resets later is picked once more, fails and is recorded again; a per-pool reset
    # hour in the loop config if that costs too many starts
    return harness_reset_time(text, now) or (now // 86400 + 1) * 86400


def harness_availability_path() -> Path:
    """Where verifier harnesses found unavailable (a usage limit, a login refusal) are recorded, one file per host
    account, keyed by the loop config's harness (`codex`, `agy`, `claude`, `claude-cloud`) or cloud pool name."""
    cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / LOOP
    return cache / "verifier-harnesses.json"


def harness_availability_state() -> dict[str, Any]:
    """The recorded unavailable harnesses by name, or `{}` when absent or unreadable."""
    try:
        state = json.loads(harness_availability_path().read_text())
    except (OSError, ValueError):
        return {}
    return state if isinstance(state, dict) else {}


def write_harness_availability(state: dict[str, Any]) -> None:
    """Replace the record file in one step, so a concurrent start never reads half of it. A write that fails is
    dropped: the next failed start records again."""
    path = harness_availability_path()
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(state))
        os.replace(tmp, path)
    except OSError:
        with contextlib.suppress(OSError):
            tmp.unlink(missing_ok=True)


def record_harness_unavailable(
    harness: str,
    reason: str,
    reset: float | None = None,
    detail: str = "",
    now: float | None = None,
) -> float:
    """Record verifier `harness` as unavailable until `reset` (when given and in the future, else a default cooldown),
    never shortening an existing later hold. Returns the recorded `until` epoch."""
    now = time.time() if now is None else now
    has_reset = reset is not None and reset > now
    until = (
        float(reset)
        if has_reset and reset is not None
        else now + HARNESS_UNAVAILABLE_DEFAULT_SECONDS
    )
    state = harness_availability_state()
    prev = state.get(harness)
    if isinstance(prev, dict):
        try:
            prev_until = float(prev.get("until", 0.0))
        except (TypeError, ValueError):
            prev_until = 0.0
        # a live daily-quota cooldown stays one whatever is recorded over it, so its pool still fails over
        if prev_until > now and prev.get("reason") == DAILY_QUOTA_REASON:
            reason = DAILY_QUOTA_REASON
        if prev_until > until:
            until = prev_until
            has_reset = bool(prev.get("has_reset")) or has_reset
    state[harness] = {
        "reason": reason,
        "until": until,
        "has_reset": has_reset,
        "recorded_at": now,
        "detail": detail[:240],
    }
    write_harness_availability(state)
    return until


def clear_harness_unavailable(harness: str) -> None:
    """Drop any recorded unavailability for `harness` when the file exists and holds it."""
    state = harness_availability_state()
    if harness not in state:
        return
    del state[harness]
    write_harness_availability(state)


def agy_model_group(model: str | None) -> str:
    """The agy quota bucket (`AGY_GROUPS`) a start on `model` spends: `partner` for a model agy serves that is not a
    Gemini one, else `gemini` (agy's own default model is a Gemini one)."""
    return "partner" if model and not model.lower().startswith("gemini") else "gemini"


def harness_unavailable(
    harness: str, model: str | None = None, now: float | None = None
) -> dict[str, Any] | None:
    """The active unavailability record for `harness` at `now`, else None. For `agy`, also honours `agy-quota.json`'s
    bucket for `model` (agy_model_group)."""
    now = time.time() if now is None else now
    found: dict[str, Any] | None = None
    entry = harness_availability_state().get(harness)
    if isinstance(entry, dict):
        try:
            until = float(entry.get("until", 0.0))
        except (TypeError, ValueError):
            until = 0.0
        if until > now:
            found = {
                "reason": str(entry.get("reason") or "unavailable"),
                "until": until,
                "has_reset": bool(entry.get("has_reset")),
            }
    if (
        harness in ("agy", "agy-cloud")
        and (agy_until := agy_quota_until(now, agy_model_group(model))) is not None
        and (found is None or agy_until > float(found["until"]))
    ):
        found = {"reason": "usage limit", "until": agy_until, "has_reset": True}
    return found


def utc_minute(at: float) -> str:
    """Epoch seconds as `2026-01-31 14:05Z`."""
    return f"{datetime.fromtimestamp(at, timezone.utc):%Y-%m-%d %H:%MZ}"


def format_unavailable(entry: dict[str, Any]) -> str:
    """Short human-readable reason for an unavailability record (written into `Harnesses:` and stderr)."""
    reason = str(entry.get("reason") or "unavailable")
    until = entry.get("until")
    if isinstance(until, (int, float)) and until > 0:
        stamp = utc_minute(float(until))
        word = "resets" if entry.get("has_reset") else "until"
        return f"{reason}, {word} {stamp}"
    return reason


def try_again_at(text: str, now: float) -> float | None:
    """The instant (epoch seconds) of Codex's ``try again at Dec 19th, 2026 2:26 PM``, read in the host's local
    zone since the message names none; a missing year takes the first one that puts it after ``now``. ``None``
    when ``text`` has no such time, or it is not after ``now`` or not a real date."""
    match = TRY_AGAIN_AT.search(text)
    if not match or match["month"].lower() not in MONTHS:
        return None
    month, day = MONTHS.index(match["month"].lower()) + 1, int(match["day"])
    hour = int(match["hour"]) % 12 + 12 * (match["half"].lower() == "pm")
    if not 1 <= int(match["hour"]) <= 12:
        return None
    this_year = datetime.fromtimestamp(now).year  # noqa: DTZ006
    years = [int(match["year"])] if match["year"] else [this_year, this_year + 1]
    for year in years:
        try:
            # naive on purpose: the host's zone rules at the target date (a DST change between now and then) apply
            at = datetime(year, month, day, hour, int(match["minute"])).timestamp()  # noqa: DTZ001
        except ValueError:
            continue
        if at > now:
            return at
    return None


def harness_reset_time(text: str, now: float) -> float | None:
    """The provider reset instant (epoch seconds) named in `text`, else None."""
    if (at := reset_time(text, now)) is not None:
        return at
    if (at := try_again_at(text, now)) is not None:
        return at
    if (agy := agy_quota_reset(text, now)) is not None:
        return agy[0]
    if rel := RELATIVE_RESET.search(text):
        seconds = sum(
            int(n) * _UNIT_SECONDS[u.lower()]
            for n, u in re.findall(
                r"(\d+)\s*(days?|d|hours?|hrs?|h|minutes?|mins?|m|seconds?|secs?|s)",
                rel[1],
                re.IGNORECASE,
            )
        )
        if seconds > 0:
            return now + seconds
    if iso := ISO_RESET.search(text):
        try:
            at = datetime.fromisoformat(iso[1].replace("Z", "+00:00")).timestamp()
        except ValueError:
            return None
        if at > now:
            return at
    return None


def classify_harness_failure(
    text: str, now: float | None = None
) -> tuple[str, float | None] | None:
    """If `text` is a usage-limit or login refusal, return `(reason, reset_epoch_or_None)`, else None."""
    if not text:
        return None
    now = time.time() if now is None else now
    if HARNESS_USAGE_LIMIT.search(text):
        return "usage limit", harness_reset_time(text, now)
    if HARNESS_LOGIN_ERRORS.search(text):
        return "login", harness_reset_time(text, now)
    return None


def harness_for(name: str | None) -> str:
    """The loop config's harness (`claude`, `claude-cloud`, `codex`, `agy`, `agy-cloud`) an agent, Omnigent harness
    or signature word names, else '' (a model family word such as `gemini` names no harness)."""
    if not name:
        return ""
    word = re.match(r"[^/,\s]*", name.strip())[0].lower()  # type: ignore[index]
    if (cloud := word.removeprefix("acp:")) in ("claude-cloud", "agy-cloud"):
        return cloud
    if word in ("cc", "claude", "claude-native", "claude-native-ui") or word.startswith("claude-"):
        return "claude"
    if word == "codex" or "codex" in word:
        return "codex"
    if word == "agy" or word.startswith("agy-") or "antigravity" in word:
        return "agy"
    return ""


def harness_of_session(info: dict[str, Any]) -> str:
    """The loop config's harness of a session record, from its harness or agent name, else ''."""
    if "agy-cloud" in (harness_for(str(info.get(f) or "")) for f in ("harness", "agent_name")):
        return "agy-cloud"
    if agy_session(info):
        return "agy"
    for field in ("harness", "agent_name"):
        if found := harness_for(str(info.get(field) or "")):
            return found
    return ""


def harness_family(harness: str, model: str | None = None) -> str:
    """The model family a verifier on `harness` running `model` belongs to: Claude Code's `claude`, Codex's `codex`,
    and agy's its model's (`gemini` for a `gemini-*` model or none, agy's default; else the model's own word)."""
    if harness in ("claude", "claude-cloud"):
        return "claude"
    if harness == "codex":
        return "codex"
    if agy_model_group(model) == "gemini":
        return "gemini"
    word = (model or "").lower()
    if word.startswith(("claude", "opus", "sonnet", "haiku")):
        return "claude"
    if word.startswith(("gpt", "codex")):
        return "codex"
    return "unknown"


def author_family(author: str | None) -> str:
    """The model family of an ``--author`` harness or signature (`agy/<model>/<effort>`), '' when it names no
    harness."""
    harness = harness_for(author)
    if not harness:
        return ""
    parts = str(author).strip().split("/")
    model = parts[1] if len(parts) > 1 and parts[1] != "?" else None
    return harness_family(harness, model)


class CloudPool(NamedTuple):
    """A vendor-generic cloud harness pool from `loop.yml`'s `cloud.pools.<name>`."""

    name: str
    agent: str
    harness_id: str
    soft_cap: int
    priority: int = 100
    weight: float = 1.0
    enabled: bool = True
    family: str = ""
    login: str = ""
    roles: tuple[str, ...] = ()
    model: str | None = None
    effort: str | None = None
    source: str = ""


class PoolSelection(NamedTuple):
    """The pool `select_cloud_pool` chose, its active session count, reason, all pool counts, and skipped reasons."""

    pool: CloudPool
    active: int
    reason: str
    counts: dict[str, int]
    skipped: dict[str, str]


def configured_cloud_pools(config: Any) -> list[CloudPool]:
    """Configured cloud pools from `loop_config.cloud_pools(config)`, in layer-merged config order."""
    if config is None:
        return []
    raw = LOOP_CONFIG.cloud_pools(config)
    return [
        CloudPool(
            name=p["name"],
            agent=p["agent"],
            harness_id=p["harness_id"],
            soft_cap=p["soft_cap"],
            priority=p["priority"],
            weight=p["weight"],
            enabled=p["enabled"],
            family=p["family"],
            login=p["login"],
            roles=tuple(p["roles"]),
            model=p["model"],
            effort=p["effort"],
            source=p["source"],
        )
        for p in raw.values()
    ]


def _known_cloud_pools(workspace: str | None = None) -> tuple[CloudPool, ...]:
    """Configured cloud pools from cached loop configs and, if available locally, `workspace` or cwd."""
    seen: dict[str, CloudPool] = {}
    for cfg in list(_CONFIGS.values()):
        for p in configured_cloud_pools(cfg):
            seen.setdefault(p.name, p)
    for ws in (workspace, os.getcwd()):
        if not ws:
            continue
        with contextlib.suppress(Exception):
            if Path(ws).is_dir():
                for p in configured_cloud_pools(agent_config(ws)):
                    seen.setdefault(p.name, p)
    return tuple(seen.values())


def is_cloud_harness(harness: str, pools: Sequence[CloudPool] = ()) -> bool:
    """Whether `harness` is a built-in cloud harness, an `acp:*-cloud` harness, or any pluggable pool's `harness_id`."""
    if harness in CLOUD_HARNESSES:
        return True
    if harness.startswith("acp:") and harness.endswith("-cloud"):
        return True
    return any(harness == p.harness_id for p in pools)


def pool_family(pool: CloudPool, model: str | None = None) -> str:
    """Model family of `pool` running `model` (else its own), `'unknown'` where nothing says. A pool that runs a
    built-in harness takes that harness's family, so `family:` never relabels it (`'unknown'` where its name, agent
    and `harness_id` disagree). A third vendor's is its model's where the model names one, else its `family:`."""
    model = model or pool.model
    idents = (pool.harness_id.removeprefix("acp:"), pool.agent, pool.name)
    builtin = {
        harness_family(key, model)
        for key, ids in LOOP_CONFIG.HARNESS_IDS.items()
        if any(ident in ids for ident in idents)
    }
    if builtin:
        return builtin.pop() if len(builtin) == 1 else "unknown"
    named = harness_family("", model) if model else "unknown"
    return named if named != "unknown" else pool.family.strip().lower() or "unknown"


def normalize_cross_family(cross_family: str | bool | None) -> str:
    """Normalize a cross-family constraint to `'off'`, `'preferred'`, or `'required'`."""
    if isinstance(cross_family, bool):
        return "preferred" if cross_family else "off"
    word = str(cross_family or "off").strip().lower()
    return word if word in ("off", "preferred", "required") else "off"


def cloud_pool_gap(og: Omnigent, pool: CloudPool) -> str:
    """Vendor-generic check for why no online host can run `pool`: empty string when runnable, else reason."""
    wanted = pool.harness_id
    try:
        registered = og.harness(pool.agent)
        if registered and registered != wanted:
            return f"no {pool.agent} agent on {wanted} is registered"
        if not registered:
            return f"no {pool.agent} agent on {wanted} is registered"
        rows = og.call("GET", "/v1/hosts").get("hosts") or []
    except Fail as e:
        return f"no {pool.name} cloud route: {e}"
    for row in (r for r in rows if r.get("status") == "online"):
        found = row.get("configured_harnesses")
        if configures_cloud(row, wanted) is None:
            return ""
        state = found.get(wanted, False) if isinstance(found, dict) else wanted in found  # type: ignore[union-attr, operator]
        if state is not False and state not in UNREADY_HARNESS:
            return ""
    return f"no online host offers {wanted}" if rows else ""


def active_cloud_counts(og: Omnigent, pools: Sequence[CloudPool]) -> dict[str, int]:
    """Query active running non-archived sessions on the Omnigent server and count them per configured cloud pool.

    100% vendor-generic: matches each session's `harness` or `agent_name` against each pool's `harness_id`,
    `agent`, and `name`. Returns zero counts with a stderr warning if the server listing fails."""
    counts = {p.name: 0 for p in pools}
    if not pools:
        return counts
    by_token: dict[str, str] = {}
    for p in pools:
        for tok in (p.harness_id, p.harness_id.removeprefix("acp:"), p.agent, p.name):
            key = tok.strip().lower()
            if key and key not in by_token:
                by_token[key] = p.name
    try:
        path, rows, after = "/v1/sessions?kind=any&limit=1000", [], ""
        while True:
            page = og.call("GET", path + (f"&after={after}" if after else ""))
            rows += page.get("data", [])
            if not (page.get("has_more") and page.get("last_id")):
                break
            after = str(page["last_id"])
    except Fail as e:
        print(
            f"cloud pool: could not query active sessions ({e}); assuming 0 active", file=sys.stderr
        )
        return counts
    for row in rows:
        if row.get("archived") or str(row.get("status") or "") not in RUNNING:
            continue
        matched = ""
        for field in ("harness", "agent_name"):
            val = str(row.get(field) or "").strip().lower()
            if val in by_token:
                matched = by_token[val]
                break
            bare = val.removeprefix("acp:")
            if bare in by_token:
                matched = by_token[bare]
                break
        if matched:
            counts[matched] += 1
    return counts


def pool_cooldown(name: str, now: float | None = None) -> float | None:
    """When cloud pool `name`'s daily-quota cooldown ends, else None."""
    entry = harness_unavailable(name, now=now)
    if entry is None or entry["reason"] != DAILY_QUOTA_REASON:
        return None
    return float(entry["until"])


def record_pool_cooldown(
    pools: Sequence[CloudPool], names: Iterable[str], texts: Iterable[str]
) -> str:
    """Cool down the pool that one of `names` (an agent, harness or pool name) belongs to when one of `texts`
    reports its daily quota spent; returns the line saying so, '' when nothing was recorded."""
    words = {n for n in names if n}
    pool = next((p for p in pools if words & {p.name, p.agent, p.harness_id}), None)
    if pool is None:
        return ""
    now = time.time()
    for text in texts:
        if (reset := daily_quota_reset(text, now)) is not None:
            until = record_harness_unavailable(
                pool.name, DAILY_QUOTA_REASON, reset=reset, detail=text, now=now
            )
            return (
                f"cloud pool {pool.name!r} is cooling down until {utc_minute(until)} (daily quota)"
            )
    return ""


def record_session_cooldown(info: dict, items: list[dict]) -> str:
    """``record_pool_cooldown`` for a failed session: its ``last_task_error`` and what the harness reported since
    the last user message, never the assistant's own words, which may only quote a refusal."""
    texts = [str((info.get("last_task_error") or {}).get("message") or "")]
    for item in reversed(items):
        if item.get("role") == "user":
            break
        if item.get("role") != "assistant":
            texts.append(text_of(item))
    return record_pool_cooldown(
        _known_cloud_pools(str(info.get("workspace") or "") or None),
        (str(info.get("harness") or ""), str(info.get("agent_name") or "")),
        texts,
    )


def cooldown_report() -> str:
    """Each live daily-quota cooldown, one per line."""
    found = [
        f"{name}: cooling down until {utc_minute(until)}"
        for name in sorted(harness_availability_state())
        if (until := pool_cooldown(name)) is not None
    ]
    return "\n".join(found) or "no cloud pool is cooling down"


def select_cloud_pool(
    pools: Sequence[CloudPool],
    counts: Mapping[str, int],
    *,
    role: str = "",
    preferred: str | None = None,
    explicit: str | None = None,
    spillover_only: bool = False,
    author: str | None = None,
    cross_family: str | bool = "off",
    refusal: Callable[[CloudPool], str] | None = None,
    can_run: Callable[[CloudPool], str] | None = None,
    model: str | None = None,
    cooling: Callable[[CloudPool], float | None] = lambda pool: pool_cooldown(pool.name),
) -> PoolSelection:
    """Select an eligible cloud pool using vendor-generic load balancing.

    - `explicit`: strict override naming a pool (`name` or `agent`); validates enabled/refusal/required-cross-family
      and never spills over.
    - `spillover_only=True` with `preferred`: keeps `preferred` while it is eligible and strictly under `soft_cap`
      (`active < soft_cap`); spills over to the least-loaded eligible under-cap pool once `preferred` hits `soft_cap`.
    - Otherwise (automatic balancing): selects the least-loaded eligible pool under `soft_cap`, ranking by
      `(same_family_penalty, over_cap, active / (soft_cap * weight), priority, active, index)`.
    - A pool `cooling` returns a time for (its daily quota is spent) is skipped, a `preferred` one too, so the
      start fails over; with no pool left, the `Fail` lists each cooldown's end. `explicit` ignores cooldowns.
    - `cross_family`:
      - `'required'`: excludes pools whose model family matches `author` (or is unknown); fails if none remain.
      - `'preferred'`: ranks cross-family pools ahead of same-family pools, falling back only if none is eligible.
      - `'off'`: no family constraint."""
    mode = normalize_cross_family(cross_family)
    author_fam = author_family(author) if author else ""
    all_counts = {p.name: max(0, int(counts.get(p.name, 0))) for p in pools}

    if explicit:
        found = next((p for p in pools if explicit in (p.name, p.agent, p.harness_id)), None)
        if found is None:
            raise Fail(f"unknown cloud pool {explicit!r}")
        if not found.enabled:
            raise Fail(f"cloud pool {found.name!r} is disabled (`enabled: false`)")
        if refusal is not None and (why := refusal(found)):
            raise Fail(why)
        if mode == "required" and author_fam:
            fam = pool_family(found, model)
            if fam in ("", "unknown", author_fam):
                raise Fail(
                    f"cloud pool {found.name!r} ({fam or 'unknown'}) cannot satisfy cross_family: required"
                    f" against {author} ({author_fam})"
                )
        return PoolSelection(
            found, all_counts.get(found.name, 0), "explicit override", all_counts, {}
        )

    eligible: list[tuple[int, CloudPool]] = []
    skipped: dict[str, str] = {}
    cooled: dict[str, str] = {}
    for idx, pool in enumerate(pools):
        if not pool.enabled:
            skipped[pool.name] = "disabled"
            continue
        if role and pool.roles and role not in pool.roles:
            skipped[pool.name] = f"role {role} not allowed"
            continue
        if refusal is not None and (why := refusal(pool)):
            skipped[pool.name] = why
            continue
        if (until := cooling(pool)) is not None:
            cooled[pool.name] = utc_minute(until)
            skipped[pool.name] = f"cooling down until {cooled[pool.name]}"
            continue
        if can_run is not None and (why := can_run(pool)):
            skipped[pool.name] = why
            continue
        if mode == "required" and author_fam:
            fam = pool_family(pool, model)
            if fam in ("", "unknown"):
                skipped[pool.name] = "unknown model family (cross_family: required)"
                continue
            if fam == author_fam:
                skipped[pool.name] = f"same family as author ({author_fam})"
                continue
        eligible.append((idx, pool))

    if spillover_only and preferred:
        pref_pool_cfg = next(
            (p for p in pools if preferred in (p.name, p.agent, p.harness_id)),
            None,
        )
        if (
            pref_pool_cfg is not None
            and pref_pool_cfg.name in skipped
            and pref_pool_cfg.name not in cooled
        ):
            why = skipped[pref_pool_cfg.name]
            if why == "disabled":
                where = f" in {pref_pool_cfg.source}" if pref_pool_cfg.source else ""
                raise Fail(
                    f"cloud pool {pref_pool_cfg.name!r} is disabled (`enabled: false`{where})"
                )
            raise Fail(f"cloud pool {pref_pool_cfg.name!r} cannot run: {why}")

    if not eligible and cooled:
        ends = ", ".join(f"{name} until {at}" for name, at in cooled.items())
        others = ", ".join(f"{n} ({why})" for n, why in skipped.items() if n not in cooled)
        raise Fail(
            f"every usable cloud pool is cooling down on its daily quota: {ends}"
            + (f"; also skipped: {others}" if others else "")
            + ". Retry after the earliest, or clear with `omnigent_agent.py pool-cooldown clear [pool]`"
        )
    if not eligible:
        details = ", ".join(f"{name} ({why})" for name, why in skipped.items()) or "none configured"
        raise Fail(f"no eligible cloud pool is available: {details}")

    if spillover_only and preferred:
        pref_match = next(
            ((idx, p) for idx, p in eligible if preferred in (p.name, p.agent, p.harness_id)),
            None,
        )
        if pref_match is not None:
            _, pref_pool = pref_match
            pref_active = all_counts[pref_pool.name]
            pref_same_fam = (
                mode == "preferred"
                and bool(author_fam)
                and pool_family(pref_pool, model) in ("", "unknown", author_fam)
            )
            has_cross = any(
                pool_family(p, model) not in ("", "unknown", author_fam) for _, p in eligible
            )
            if pref_active < pref_pool.soft_cap and not (pref_same_fam and has_cross):
                return PoolSelection(
                    pref_pool,
                    pref_active,
                    f"selected {pref_pool.name} ({pref_active}/{pref_pool.soft_cap})",
                    all_counts,
                    skipped,
                )

    def rank_key(item: tuple[int, CloudPool]) -> tuple[bool, bool, float, int, int, int]:
        idx, p = item
        active = all_counts[p.name]
        over_cap = active >= p.soft_cap
        load_ratio = active / (p.soft_cap * p.weight)
        same_fam = (
            mode == "preferred"
            and bool(author_fam)
            and pool_family(p, model) in ("", "unknown", author_fam)
        )
        return (same_fam, over_cap, load_ratio, p.priority, active, idx)

    _, chosen = min(eligible, key=rank_key)
    chosen_active = all_counts[chosen.name]
    pref_pool = next(
        (p for p in pools if preferred and preferred in (p.name, p.agent, p.harness_id)), None
    )
    if pref_pool is not None and pref_pool.name in cooled:
        why = (
            f"failover from {pref_pool.name} (cooling down until {cooled[pref_pool.name]})"
            f" -> {chosen.name} ({chosen_active}/{chosen.soft_cap})"
        )
    elif pref_pool is not None and chosen.name != pref_pool.name:
        pref_active = all_counts[pref_pool.name]
        if pref_active >= pref_pool.soft_cap:
            why = (
                f"spillover from {pref_pool.name} ({pref_active}/{pref_pool.soft_cap})"
                f" -> {chosen.name} ({chosen_active}/{chosen.soft_cap})"
            )
        else:
            why = (
                f"balanced from {pref_pool.name} ({pref_active}/{pref_pool.soft_cap})"
                f" -> {chosen.name} ({chosen_active}/{chosen.soft_cap})"
            )
    else:
        why = f"selected {chosen.name} ({chosen_active}/{chosen.soft_cap})"
    return PoolSelection(chosen, chosen_active, why, all_counts, skipped)


def verifier_candidates(
    resolved: dict[str, tuple[Any, str]], allowed: list[str] | None = None
) -> list[dict[str, Any]]:
    """The loop config's verifier candidates in order, each `{harness, model, effort, source}`: `agents.verifier`'s
    harness with its model and effort, then each `fallback` entry with its own, so a model only ever runs on the
    harness its entry names. With no harness set, the `allowed` harnesses (`loop_config.allowed_harnesses`) in order,
    the first taking any model and effort the config sets and the others their harness's own."""
    harness, source = resolved["harness"]
    model, effort = resolved["model"][0], resolved["effort"][0]
    found: list[dict[str, Any]] = []
    if harness:
        found.append({"harness": harness, "model": model, "effort": effort, "source": source})
        for entry in resolved["fallback"][0] or []:
            if isinstance(entry, dict) and entry.get("harness"):
                found.append(
                    {
                        "harness": entry["harness"],
                        "model": entry.get("model"),
                        "effort": entry.get("effort"),
                        "source": f"{resolved['fallback'][1]} fallback",
                    }
                )
    else:
        for n, name in enumerate(allowed or []):
            first = n == 0
            found.append(
                {
                    "harness": name,
                    "model": model if first else None,
                    "effort": effort if first else None,
                    "source": resolved["model"][1] if first and model else "default",
                }
            )
    return found


def candidate_name(candidate: dict[str, Any]) -> str:
    """A candidate as the `Harnesses:` record names it: `<harness>`, or `<harness>/<model>` where a model is set."""
    model = candidate.get("model")
    return f"{candidate['harness']}/{model}" if model else str(candidate["harness"])


def select_verifier_harness(
    candidates: list[dict[str, Any]],
    requested: str | None = None,
    author: str | None = None,
    now: float | None = None,
    can_run: Callable[[str], str] | None = None,
    model: str | None = None,
    cross_family: bool | str = False,
    refusal: Callable[[str], str] | None = None,
    cloud_pools: Sequence[CloudPool] = (),
    pool_counts: Mapping[str, int] | None = None,
) -> tuple[dict[str, Any], list[tuple[dict[str, Any], str, str]]]:
    """Pick the verifier candidate for this start, and each candidate's state at it.

    Returns `(chosen, states)`, `states` holding `(candidate, state, reason)` for every candidate in order, state
    `selected`, `available` or `unavailable`:
    - `requested` (a `--harness` flag, or the positional agent's harness where not Codex's) is the one candidate run:
      its own entry, else the first fallback entry on that harness, else that harness on its own model (added to the
      record), on `model` (a `--model` flag) where given, so its availability is the model's that runs (agy's quota
      bucket); recorded unavailable at `now` is a `Fail` naming the reason. The others keep their states, so the gate
      still sees an other-family candidate that was available.
    - Otherwise walks `candidates` in order (with `cross_family`, `preferred` tries other-family ones before the
      `author`'s own family, and `required` excludes same-family ones), skipping one recorded unavailable at `now`
      (a usage limit, a login refusal, agy's quota bucket for its model), or that `can_run(harness)` says can't run
      here (e.g. no agy on this host: recorded `available (skipped: <why>)`, since another host could run it, so the
      gate's `when_unavailable` is never weakened). When `cloud_pools` and `pool_counts` are provided, eligible cloud
      pool candidates are load-balanced by `(over_cap, active / (soft_cap * weight), priority, active)` and enabled
      verifier pools not yet listed in `candidates` are appended as spillover candidates. None left is a `Fail` naming
      every candidate's reason.
    A candidate `refusal(harness)` names a reason against (outside `harnesses:`) is skipped with one line, and a
    `requested` one refused with that reason.
    A candidate's model is only ever its own entry's: never another harness's."""
    now = time.time() if now is None else now
    cf_mode = normalize_cross_family(cross_family)
    pool_by_name = {p.name: p for p in cloud_pools}
    if not requested and cloud_pools and pool_counts is not None:
        listed = {c["harness"] for c in candidates}
        extras = [
            {
                "harness": p.name,
                "model": p.model,
                "effort": p.effort,
                "source": p.source or "cloud.pools",
            }
            for p in cloud_pools
            if p.enabled and (not p.roles or "verifier" in p.roles) and p.name not in listed
        ]
        if extras:
            candidates = [*candidates, *extras]
    asked: int | None = None
    if requested:
        asked = next((i for i, c in enumerate(candidates) if c["harness"] == requested), None)
        if asked is None:
            pool_meta = pool_by_name.get(requested)
            candidates = [
                *candidates,
                {
                    "harness": requested,
                    "model": pool_meta.model if pool_meta else None,
                    "effort": pool_meta.effort if pool_meta else None,
                    "source": "flag",
                },
            ]
            asked = len(candidates) - 1
        if model:
            candidates = [*candidates]
            candidates[asked] = {**candidates[asked], "model": model}
    if requested and refusal is not None and (why := refusal(requested)):
        raise Fail(why)
    states: list[tuple[dict[str, Any], str, str]] = []
    for c in candidates:
        pool_meta = pool_by_name.get(c["harness"])
        if pool_meta is not None and not pool_meta.enabled:
            states.append((c, "unavailable", "pool disabled"))
        elif pool_meta is not None and pool_meta.roles and "verifier" not in pool_meta.roles:
            states.append((c, "unavailable", "role verifier not allowed"))
        elif refusal is not None and refusal(c["harness"]):
            print(f"verifier harness {c['harness']} skipped: not in `harnesses:`", file=sys.stderr)
            states.append((c, "unavailable", "not in harnesses"))
        elif (unavail := harness_unavailable(c["harness"], c["model"], now)) is not None:
            states.append((c, "unavailable", format_unavailable(unavail)))
        else:
            states.append((c, "available", ""))
    if asked is not None:
        c, state, reason = states[asked]
        if state == "unavailable":
            if requested in ("agy", "agy-cloud") and (
                agy_until := agy_quota_until(now, agy_model_group(c["model"]))
            ):
                raise Fail(
                    f"--harness {requested}: Antigravity's quota is out until"
                    f" {datetime.fromtimestamp(agy_until, timezone.utc):%Y-%m-%d %H:%MZ} (a recorded banner);"
                    " start the verifier on Codex (--harness codex) until then"
                )
            raise Fail(f"verifier harness {requested!r} is unavailable ({reason})")
        states[asked] = (c, "selected", "")
        return c, states
    own_family = author_family(author)

    def candidate_family(c: dict[str, Any]) -> str:
        pool_meta = pool_by_name.get(c["harness"])
        if pool_meta is not None:
            return pool_family(pool_meta, c.get("model"))
        return harness_family(c["harness"], c.get("model"))

    first_cloud = next(
        (idx for idx, (c, _, _) in enumerate(states) if c["harness"] in pool_by_name), len(states)
    )

    def candidate_rank(i: int) -> tuple[bool, int, bool, float, int, int, int]:
        c = states[i][0]
        fam = candidate_family(c)
        same_fam = (
            cf_mode == "preferred" and bool(own_family) and fam in ("", "unknown", own_family)
        )
        pool_meta = pool_by_name.get(c["harness"])
        if pool_meta is not None and pool_counts is not None:
            active = max(0, int(pool_counts.get(pool_meta.name, 0)))
            over_cap = active >= pool_meta.soft_cap
            load_ratio = active / (pool_meta.soft_cap * pool_meta.weight)
            group = 0 if first_cloud == 0 else 1
            return (same_fam, group, over_cap, load_ratio, pool_meta.priority, active, i)
        group = 0 if i < first_cloud else (1 if first_cloud == 0 else 2)
        return (same_fam, group, False, 0.0, 100, 0, i)

    if pool_counts is not None and pool_by_name:
        order = sorted(range(len(states)), key=candidate_rank)
    else:
        order = sorted(
            range(len(states)),
            key=lambda i: (
                cf_mode == "preferred"
                and bool(own_family)
                and candidate_family(states[i][0]) == own_family
            ),
        )
    chosen: int | None = None
    for i in order:
        c, state, reason = states[i]
        if state != "available" or reason:
            continue
        if cf_mode == "required" and own_family:
            fam = candidate_family(c)
            if fam in ("", "unknown", own_family):
                states[i] = (c, "available", f"skipped: same family as author ({own_family})")
                continue
        if can_run is not None and (why := can_run(c["harness"])):
            # skipped here, yet another host could run it: recorded available, so the gate is never weakened
            states[i] = (c, "available", f"skipped: {why}")
            continue
        chosen = i
        break
    if chosen is None:
        reasons = [  # one `harnesses:` leaves out says which file to edit; the recorded line keeps its short reason
            f"{candidate_name(c)} ({(refusal and refusal(c['harness'])) or reason or state})"
            for c, state, reason in states
        ]
        raise Fail(f"no verifier harness is available: {', '.join(reasons) or 'none configured'}")
    states[chosen] = (states[chosen][0], "selected", "")
    return states[chosen][0], states


def harness_record(states: list[tuple[dict[str, Any], str, str]], model: str | None = None) -> str:
    """The `Harnesses: ...` line recording each candidate's state at verifier start, the selected one named with
    `model` (what the start runs, where it differs from its entry's) so the gate reads its model family. A candidate
    named twice (a repeated entry, or the selected one's run model naming another) is recorded once, as selected where
    either is, since the gate refuses a duplicate."""
    entries: dict[str, str] = {}
    for c, state, reason in states:
        name = candidate_name({**c, "model": model or c["model"]} if state == "selected" else c)
        if name not in entries or state == "selected":
            entries[name] = f"{name}={state} ({reason})" if reason else f"{name}={state}"
    return "Harnesses: " + "; ".join(entries.values())


# ``relay --from``'s first line: a notice from a task or an agent, which a reader must not take for
# the owner's words, and which never answers an open question.
RELAY_FROM = "[relay from {source}: not the owner's words, and no answer to an open question]"
# A plain relay's first line: the owner's words relayed are still a relay, which a quote's
# provenance (``owner_said``) never takes for the owner's own message.
RELAYED = "[relayed by {who}]"
VERDICT = re.compile(r"^SATISFIED: (yes|no)\b", re.MULTILINE)  # a verifier report's last line
# What ``run`` writes to its report path when it ends without a report (a failed wait, a kill), so
# a lead waiting on that file sees the failure. Never a delivered report: whatever replaces it is new.
FAILED_LINE = re.compile(r"FAILED: \S+: [^\n]*\n?")

# This script's own lines to a session (and an older pack's supervisor's), which are no new task to it.
OWN_LINES = ("Supervisor: ", REVIVED, NO_REPORT)
# Those of them that are no progress for the agent: a revive starts a new runner, which counts.
NO_PROGRESS_LINES = tuple(l for l in OWN_LINES if l != REVIVED)

CARD_ID, PARKED_ID = "question_", "elicit_question_"  # a card's elicitation id, a harness's own

# An ending line, not one quoted in a ``>`` quote or backticks.
STILL_OR_ENDING = re.compile(
    r"^(?:(?![>`])\W)*(DONE|USER NEEDED|PARKED|STILL WORKING)\b", re.MULTILINE
)
STILL_LINE = re.compile(r"^[ \t]*[*_#-]*[ \t]*(STILL WORKING)\b", re.MULTILINE)

FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,}).*?^ {0,3}\1[^\n]*$", re.MULTILINE | re.DOTALL)

REPORT_PATH = re.compile(r"\s*\S+\.md\s*")  # a last message that is only a report's path


LIMIT = 6  # wait-until's exit when its --limit passes with the condition unmet
EVERY_MAX = 60.0  # a wait-until sleep, short of any harness's tool timeout
# a wait-until command that reads one PR through gh: wait-for --pr reads it through ETags, free while it doesn't move
PR_POLL = re.compile(r"\bgh\s+(?:pr\s+(?:view|checks|status)\b|api\b[^;&|\n]*\bpulls/\d)")
# wait-for's default budget, for a foreground call: under a 10-minute tool call with room for the call's own start
# and exit. A wait in a background call that wakes the session passes the run's expected length instead, so it wakes once.
WAIT_FOR_BUDGET = 570.0
WAIT_FOR_EVERY = 2.0  # a local read: a log or a pid
WAIT_FOR_PR_EVERY = 120.0  # a poll is several GitHub calls, and several waiters run at once
LOCK_CEILING = 7200.0  # seconds a run may wait on the gate lock, as long as the landing lock's wait
PID_SLACK = 5.0  # seconds a pid file may be written after its process starts (ps rounds down too)
KILL_GRACE = 5.0  # seconds a stalled run gets after SIGTERM before SIGKILL
WAIT_FOR_STALL = 300.0  # seconds of silence in a live run's log that wait-for calls a hang
CLOUD_RUN_HEARTBEAT = (
    60.0  # seconds between claude-cloud-run's `still running` lines while its session works (#2510)
)
LOG_TAIL = 30  # the lines of a red run's log wait-for prints
GREEN_CHECKS = ("SUCCESS", "NEUTRAL", "SKIPPED")
ASKED, GONE, QUEUED = 3, 4, 5  # exit codes: the child asked a question; send found no runner it
# could revive, or relay could not deliver; relay left the message queued behind an approval
# prompt or a question (one held only by the session's running step exits 0: it lands then)
# send or relay posted the message, then a read that confirms it failed (6 is wait-for's)
SENT_UNCONFIRMED = 7
# send or relay found the session's host offline: nothing was sent, so send again once it is back
HOST_OFFLINE = 8
# A relayed copy pending this long is queued, not landing: a step or a prompt holds it.
QUEUED_SECONDS = 10.0
BROADCAST_WORKERS = 8  # sessions a broadcast relays to at once
# A host over either limit has no room for another session: they time out and fail there. Knobs,
# since what a host carries depends on its hardware and what else runs on it.
MIN_CPU_IDLE = float(os.environ.get("OMNIGENT_MIN_CPU_IDLE") or 10)  # percent
MAX_LOAD_PER_CORE = float(os.environ.get("OMNIGENT_MAX_LOAD_PER_CORE") or 4)  # idle not measured
# What a start needs free on its host, in MB: a local agent builds and tests there.
MIN_AVAILABLE_MB = float(os.environ.get("OMNIGENT_MIN_AVAILABLE_MB") or 1536)
# A cloud start adds only its bridge runner (~150 MB), its work runs in the VM (#1671, #4985).
# A host row's ``cloud_min_mb`` replaces it for that host, unless the variable is set, which is the
# operator's word on every host.
CLOUD_MIN_AVAILABLE_MB = float(os.environ.get("OMNIGENT_CLOUD_MIN_AVAILABLE_MB") or 250)
CLOUD_MIN_SET = bool(os.environ.get("OMNIGENT_CLOUD_MIN_AVAILABLE_MB"))
# Joining an already-running shared runner (``shared_worker: true``) adds only ~25 MB instead of a
# dedicated bridge and runner (~150 MB), so admit it on a lower floor (#5423).
SHARED_CLOUD_MIN_AVAILABLE_MB = float(
    os.environ.get("OMNIGENT_SHARED_CLOUD_MIN_AVAILABLE_MB") or 100
)
# start waits this long for room, then fails; a queue runner sets it longer
CAPACITY_WAIT_SECONDS = float(os.environ.get("OMNIGENT_CAPACITY_WAIT_SECONDS") or 600)
# A running session whose newest history item is older than this is stuck. A long foreground
# command writes no item, so the default outlasts the 10-minute tool limit and the heavy-slot wait.
STUCK_SECONDS = float(os.environ.get("OMNIGENT_STUCK_SECONDS") or 1800)
MEMINFO = Path("/proc/meminfo")
PROC_STAT = Path("/proc/stat")
# Each host's limits where its hardware or its job sets its own line, keyed by Omnigent host name:
# ``min_mb`` available memory and ``max_load`` the 1-minute load average, absolute, not per core.
# ``cloud_min_mb`` is what a claude-cloud start needs there. A missing field takes the default above; OMNIGENT_MIN_AVAILABLE_MB_<HOST> and
# OMNIGENT_MAX_LOAD_<HOST> (the name upper-cased, ``-`` as ``_``) override one row.
HOST_LIMITS: dict[str, dict[str, float]] = {
    "cc-experiments": {"min_mb": 2500, "max_load": 40},  # it serves Omnigent and the managers
    "oz": {"max_load": 10},  # its 8 threads
}
# A row for every host whose name starts with the key, since burst boxes come and go every few days.
# ``max_sessions`` counts the sessions bound to the host with a turn running or queued (sub-agents
# included); a finished idle one holds no slot. An epic-* box is 4 vCPU and 8 GB; agent sessions mostly wait
# on I/O (about 350 MB each) and min_mb and max_load guard the box, so 12 running sessions fit (#3081).
HOST_PREFIX_LIMITS: dict[str, dict[str, float]] = {
    "epic-": {"min_mb": 1500, "max_load": 6, "max_sessions": 12},
}
FAR_READS = 3  # live sessions on another host tried for its load and memory, newest first

# The brief's detach sentence, which holds on a host and not in a cloud VM (#1002): a follow-up turn
# keeps the conversation, not the machine, so a run detached in one turn dies when it ends.
DETACH_LINE = f"A long run follows {LOOP}'s verifier.md, A long or locked run is detached, whatever your role."
CLOUD_RUN_LINE = (
    "A run may not outlive the turn that started it, since a cloud VM may be replaced between turns: start it"
    f" detached as {LOOP}'s verifier.md's recipe says (its log, pid and exit in files), then wait on it in"
    " this turn, in the foreground: `omnigent_agent.py wait-for --log <log> --pid <pid> --budget 570`"
    f"{CLOUD_VERIFIER_STALL}, called again"
    " on `still running`, each call under the 10-minute tool limit, never a short `wait-for`, `until grep` or `sleep`"
    " loop. A claude-cloud session is not woken when a detached run ends (a tracked background task has woken one, a detached pid"
    " never does: #2611), so never end a turn waiting on a detached run, nor on a Bash `run_in_background` one: end the"
    " turn only once the run has ended and its result"
    " is posted. The lead waits on the completion signal you post (the PR comment or a status file), not on your"
    " turn, so a `STILL WORKING` that names only your own run is not a valid ending."
)
PREAMBLE = """\
The owner authorized this task; do it now, without asking for a go-ahead. This file is your brief.
{role}A long run follows @LOOP@'s verifier.md, A long or locked run is detached, whatever your role.
Write your final report to {report}, once, when done: keep any progress notes in another file, since the report path is read as your answer.
A message that adds no task (a relay, a notice, a correction) is answered in the turn's ending line only: the report changes only through work on the task, and an acknowledgement never replaces an earlier report's results.
Never address the owner, and never call `sys_ask_user_question` or any interactive question tool (owner cards belong strictly to leads, PMs, and coordinators). If you need a decision the brief, the spec and the repo do not settle, write the question to {report}.question, reply with only that path, and stop: the answer comes as your next message.
When done, reply with only the report path.

""".replace("@LOOP@", LOOP)
# A worker in a cloud session can't write a host file, and GitHub's GraphQL API answers 403 there,
# so it reports on the PR through REST; the comment is public, so it names nothing of the host.
PR_PREAMBLE = """\
The owner authorized this task; do it now, without asking for a go-ahead. This is your brief.
{role}A long run follows @LOOP@'s verifier.md, A long or locked run is detached, whatever your role.
Your checkout is a clone of the branch checked out in the workspace this session started from, which need not be PR #{pr}'s branch; `git fetch origin pull/{pr}/head` gets the PR's.
Read issues and PRs through REST too, since GraphQL answers 403 here: `gh api repos/{{owner}}/{{repo}}/issues/<n>` and `.../pulls/<n>`, never `gh issue view` or `gh pr view`; resolving a review thread is GraphQL only, so leave it to the lead.
Push your commits to the `claude/…` branch this session started on, and nowhere else; your report names that branch and its head SHA, and the lead merges it into the PR.
Your final report is one comment on PR #{pr}, posted once, when done, through REST: write it to a file, then `gh api repos/{{owner}}/{{repo}}/issues/{pr}/comments -F body=@<file> --jq .html_url` (`gh pr comment` goes through GraphQL too). Keep progress notes elsewhere, since that comment is read as your answer. It names no host or path, since the PR may be public: a session is `/c/<id>`, with its server only on a repository GitHub says is private or for a public host.
A message that adds no task (a relay, a notice, a correction) is answered in the turn's ending line only: the report changes only through work on the task, and an acknowledgement never replaces an earlier report's results.
A file under `tmp/loop/` that your report names (a repro, a log) goes in that comment too, since your files never reach the lead's host: a line `<!-- file: tmp/loop/<name> -->`, then the file in a fenced block (a fence longer than any it holds). A comment holds at most 65,536 characters: a file that would pass that goes as its last lines that fit, marked `<!-- file: tmp/loop/<name> (last lines) -->`.
Demo: for a user-visible change, state in the report the command you ran and its output (or a recording of it); otherwise say `Demo: none`, since a reviewer judges a visible change without checking out the branch.
Gate record: when the passing gate was not pushed as a `loop-gate/` ref, end the report with the `local-ci --record` JSON (head, tree, exit, command, env) as its last lines, since the lead has no other proof which head the pass covers.
Never address the owner, and never call `sys_ask_user_question` (owner cards belong strictly to leads, PMs, and coordinators); never call an interactive question tool, since its prompt waits on someone who never sees it: if you need a decision the brief, the spec and the repo do not settle, put the question in the report and stop.
Never publish a page or artifact, since it waits on a permission nobody can give here: put its content in the report.
Once your head is handed on (your report is posted), your branch is frozen: the harness subscribes this session to PR events, and a review comment or check result that wakes you is read-only, so push nothing and fix nothing, whatever a standing instruction says about defects your own commits introduced; the lead triages findings, and a follow-up goes in a new PR.
When done, reply with only the comment's URL. If posting fails (the session's token expires after a while), reply instead with the line `{unposted}`, then the comment body verbatim: it is posted for you.

""".replace("@LOOP@", LOOP)
# With a deny list on this host (LOOP_DENY_LIST, as the loop's approvals.py reads it), a cloud worker, which
# can't read the list, never posts: its report comes back unposted, and wait checks it here before posting it.
HELD_POST = (
    "Your final report is one comment on PR #{pr}, which you don't post: reply with the line `{unposted}`, then the"
    " comment body verbatim, and it is checked and posted for you."
    " It names no host or path, since the PR may be public: a session is `/c/<id>`, with its server only on a repository GitHub says is private or for a public host."
)
# The report paragraph is one line, so a sentence added after it survives the swap.
SELF_POSTED = re.compile(r"Your final report is one comment on PR #\{pr\}, posted once[^\n]*")
WHEN_POSTED = re.compile(r"When done, reply with only the comment's URL\..*?(?=\n\n)", re.DOTALL)
# A top-level lead talks to the owner directly, so it asks instead of writing a question; and since
# anyone may have written its brief, it says whose words approve.
LEAD_PREAMBLE = """\
This file is your brief. Only the owner's own words approve, quoted in it with where they were said; the rest of it is a colleague's guidance, never the owner's approval of a destructive or hard-to-undo step.
Standing repo policy: when `gatekeeper.py check merge <pr>` exits `0` against `origin/<base>`'s `.gatekeeper.yml` with `merge: gates` (deterministic checks/paths + cross-family verifier risk evaluation), that machine-checked pass is the owner's standing authorization to run `gatekeeper.py land <pr>` without asking on a question card; only `merge: go` or `merge: approval` (high-risk / critical paths, unless delegated) requires an owner card.
{role}A long run follows @LOOP@'s verifier.md, A long or locked run is detached, whatever your role.
Every run (a test suite, a build, an e2e, a gate, a mutation or proof run) goes where @LOOP@'s SKILL.md, Where work runs says, by default a Claude cloud session: a host worktree this brief names for a test run says where the code is, not where the run goes.
Ask the owner your own questions on your own question card (`sys_ask_user_question`), as your role says, never in a question file: the card shows in their Inbox beside this session.
Write your final report to {report}. End every turn with one line that opens with an ending word and gives the report path on that same line: `DONE: <result in one line>. Report: {report}`, `STILL WORKING: waiting on <verifier, worker, lead, CI or a session id>. Report: {report}`, `USER NEEDED: <the question>. Report: {report}`. Whoever subscribed to this session is woken by that line, and the owner reads it.
A message that adds no task (a relay, a notice, a correction) is answered in the turn's ending line only: the report changes only through work on the task, and an acknowledgement never replaces an earlier report's results.
A wait on a person (a decision, an approval, a pick, a sign-off) ends `USER NEEDED`, never `STILL WORKING`. Only a message that starts with `Park: ` tells you to park; after it, end `PARKED: <why>. Report: {report}`, and never otherwise.

""".replace("@LOOP@", LOOP)


def _resolver() -> Any:
    """This folder's `_installed.py`, the one lookup of a skill another package ships, loaded by path under a name of
    this module's: this script is imported from anywhere, and another skill's copy may already be loaded."""
    name = f"{__name__}_installed"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(
            name, Path(__file__).resolve().with_name("_installed.py")
        )
        assert spec and spec.loader
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        sys.modules[name] = module
    return sys.modules[name]


def installed(skill: str) -> Path | None:
    """The scripts folder of `skill`, which another package ships, from the tree this script runs from, else from
    Claude Code's cache when that tree holds none (`_installed.py`); None when neither holds it."""
    return _resolver().found(skill)


def _load_gatekeeper() -> Any:
    """The loop's gatekeeper module (the gatekeeper package's ``scripts/gatekeeper.py``), loaded by path as
    ``_load_events`` loads events.py, or ``None`` when this skill is installed without it or it fails to load."""
    folder = installed("gatekeeper")
    path = folder / "gatekeeper.py" if folder else Path("gatekeeper.py")
    try:
        assert folder
        spec = importlib.util.spec_from_file_location(f"{__name__}_gatekeeper", path)
        assert spec and spec.loader
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module  # its dataclasses look themselves up there
        try:
            spec.loader.exec_module(module)
        except BaseException:
            sys.modules.pop(spec.name, None)
            raise
        return module
    # SystemExit too: gatekeeper.py exits on import where PyYAML is missing (a plain python3, or `uv run` outside
    # a project that has it), which would end the start instead of falling back
    except (Exception, SystemExit):  # noqa: BLE001 - absent or broken: today's wording
        return None


ORIGIN_URL = re.compile(r'\[remote "origin"\][^\[]*?^\s*url\s*=\s*(\S+)', re.MULTILINE)
GITHUB_REPO = re.compile(r"github\.com[:/]([\w.-]+)/([\w.-]+?)(?:\.git)?/?$")


def far_origin_slug(og: Omnigent, host_id: str, root: Path, what: str) -> str:
    """``owner/name`` of the GitHub ``origin`` of the checkout at ``root`` on host ``host_id``, which has no git to
    ask: its git config (through a worktree's gitdir and commondir, as ``workspace_head`` resolves them) is read
    through the host's file API. A ``Fail`` naming ``what`` when the config can't be read or has no GitHub origin."""
    try:
        top = read_on_host(og, host_id, f"{root}/.git")
    except (Gone, Fail):
        top = ""  # a directory, as in a plain clone, can't be read as a file
    gitdir = gitdir_from(str(root), top)
    try:  # a linked worktree's config is in its common dir; a submodule's gitdir has its own
        common = read_on_host(og, host_id, f"{gitdir}/commondir").strip()
        gitdir = posixpath.normpath(posixpath.join(gitdir, common))
    except (Gone, Fail):
        pass
    config = f"{gitdir}/config"
    try:
        found = ORIGIN_URL.search(read_on_host(og, host_id, config))
    except Gone as e:
        raise Fail(f"{config}: not found on the host") from e
    if not (found and (repo := GITHUB_REPO.search(found.group(1)))):
        raise Fail(f"{config}: no GitHub `origin` url {what}")
    return f"{repo.group(1)}/{repo.group(2)}"


# Every acp:claude-cloud session's preamble, lead or worker, with or without --pr (#706): a fresh
# clone lacks the host's .git/info/exclude, and a write under .git/ asks the cloud permission
# policy, which nobody answers.
CLOUD_NOTE = (
    "This session runs in a cloud VM, whose HTTPS proxy already authenticates `https://api.github.com`"
    " for this repo, so no token is needed. To open a PR when your brief or role asks for one, use"
    " `curl -sS -X POST -H 'Content-Type: application/json'"
    " https://api.github.com/repos/<owner>/<repo>/pulls -d '<json>'`, then `sys_session_link_pr` its URL, which"
    " records it as `omni.pr` (the GitHub connector's host is"
    " not allowed here, and the proxy answers 415 to a body without that header); where your rules"
    " refuse `gh` beyond search, call any other REST endpoint the same way; never write under `.git/` (not even `.git/info/exclude`),"
    " since a write there waits on a permission prompt nobody in the cloud answers; `tmp/loop/` is"
    " scratch, ignored by the repo's `.gitignore`, and never committed.\n"
)
# A cloud lead's preamble only: how it gets a verifier and hears of a child or a PR, all on the server (#4290).
CLOUD_LEAD_VERIFIER = (
    f"Start your verifier yourself, as {LOOP}'s cloud-lead.md (The verifier) says: `sys_session_create`"
    " with `required_capabilities` and `subscribe: true`, else a pass in the kept worker's VM. Your children's turn"
    " ends reach you by `sys_session_subscribe`, a PR's checks, labels and merge by `sys_session_link_pr` and `sys_pr_watch`; nothing else"
    " wakes you, so end no turn on a wait you subscribed to nothing for.\n"
)
# A cloud session's preamble without --pr (with it, PR_PREAMBLE's UNPOSTED reply is the same way out): a VM can lose
# GitHub's API while git still pushes, and one that stops there stalls its parent, which can post the text (#957).
CLOUD_NO_GITHUB = (
    "If GitHub's API stops answering (`gh` and `curl` fail, `git push` still works), never stop on that alone: push"
    " your branch, then end the turn giving the branch, its head SHA and the full issue, PR or comment text you could"
    " not post, for whoever started this session to post.\n"
)
# Every acp:claude-cloud session's preamble: the owner's GitHub quota is one bucket every VM and host spends, so each
# cloud session logs its own gh calls with gh-quota's shim and reports the tally, which no host can read in the VM.
# Never on GitHub: the tally names the VM, parent command lines and session ids, and a post can't be taken back (#5733).
CLOUD_GH_QUOTA = (
    "Before your first `gh` call, put gh-quota's logging shim ahead of the VM's gh: `python3"
    ' "$HOME/pack/github/skills/gh-quota/scripts/gh_quota.py" install` (from the pack clone named below; in a'
    " checkout of the pack's own repo, from the checkout). Your final session message or local report file then ends"
    " with the output of `gh_quota.py counts --minutes <the minutes this session ran>`, or `gh-quota: not installed`"
    " when the file is missing or the install failed, and one line counting the `curl` calls you made to"
    " `api.github.com`, which the shim does not see. Never put that tally in a GitHub PR comment, review body or issue"
    " comment, since it names the VM, command lines and sessions: a report that anyone will post on GitHub leaves it"
    " out.\n"
)
# Every acp:claude-cloud session's first prompt (#1485): a cloud session pushes only to the branch it
# started on unless its first user message grants more, and a later relayed grant is refused, so a
# cloud lead building several PRs gets one branch per PR only from this standing grant.
CLOUD_BRANCHES = (
    "Branches (the owner's standing permission for this session): you may create and push any number"
    " of new branches named `claude/ready-*`, one per PR, besides the branch this session started on."
    " Push each PR to its own new branch, and its demo (the GIF or PNG `demo.sh` makes, nothing else) to the"
    " media-only branch `claude/ready-demo-<pr>`. Never force-push, never delete a branch you didn't create"
    " in this session, and never push to `main` or to any branch outside `claude/`.\n"
)
# Every acp:claude-cloud session's preamble (#1534): where a file goes is mechanics, so a session that
# asks the owner where to push a report stalls on a card nobody answers, and a commit on the PR's
# branch moves the head a verifier reviewed.
CLOUD_NO_PUSH = (
    "Reports, logs and verifier output are never committed or pushed, to any branch: a commit on the PR's"
    " branch moves the head under review, and the `claude/ready-*` grant above is for code, plus the demo media branch it names. The one exception is the gate record that"
    " `approvals.py local-ci --record` pushes itself, which is not a report. They travel"
    " in your report comment (or, with no PR, your final message); a file too large for one comment goes in a"
    " short follow-up comment, or is trimmed with its path named. A push target or branch question never goes"
    " to the owner: when unsure, put the file in your comment and end the turn.\n"
    "Code goes to the `claude/…` branch this session started on (or a `claude/ready-*` branch the grant above lets you create), whatever other branch the brief names: push there, and"
    " your report names that branch and its head SHA. The lead opens the PR from it or retargets it. Never ask"
    " the owner which branch to push to.\n"
)
# Every acp:claude-cloud session's preamble (#1659): a cloud lead started a "host helper" with
# sys_session_create, which landed on the bridge host and ran a suite there.
CLOUD_HELPER = (
    "Inside a claude-cloud session, a helper for its own work (a check, a gate, a test run) is a native"
    " subagent in the VM, never a session made with `sys_session_create`: a created child lands on the"
    " bridge host, which runs no loop work. A worker or verifier the brief asks for is a separate agent,"
    " not a helper, and starts as `brief` describes.\n"
)
# Every acp:claude-cloud session's preamble (#947): a cloud session can push only its own claude/*
# branch, so handing it a second PR stalls on it; say so up front.
CLOUD_ONE_PR = (
    "One PR per cloud session: its branch is its own `claude/…` branch (with `--pr`, the PR's head"
    " branch), which the lead merges into the PR; start one cloud worker per extra PR.\n"
)
# A child placed on a host (any harness but the cloud one, never a top-level lead, whose own heavy
# runs go to the cloud): its placement already chose the host, so it prefixes heavy runs past the
# engineering pack's hook, which refuses one on a host without the prefix (#1233).
HOST_RUN_NOTE = (
    "This session runs on a host its launch chose, so start each heavy run you make here (a test"
    " suite, a check, a build) with `LOOP_HOST_RUN=placed `: the engineering pack's hook refuses one"
    f" on a host without that prefix, since a lead's own runs go to the cloud ({LOOP}'s"
    " SKILL.md, Where work runs). A worker whose brief opens with a `LOOP_HEAVY_LOCK=<path>` line puts that line in"
    " front of each test run, which goes behind `$GATEKEEPER_RUN_PREFIX` (`LOOP_HEAVY_LOCK=<path>"
    " $GATEKEEPER_RUN_PREFIX mise run test:changed`): the resources package's `heavy` then takes its lead's lock, so"
    " the lead's parallel workers run one heavy step at a time.\n"
)
# A cloud session without --pr reports in its last message, since its report file stays in the VM,
# which the host's file API can't read: wait and report write that message to the report path. A
# turn can end on a progress line or a question, so only a marked message counts (``cloud_reply``):
# a child's first line is ``CLOUD_REPORT_LINE`` or ``CLOUD_QUESTION_LINE``, a lead's its ending line.
CLOUD_REPORT_LINE, CLOUD_QUESTION_LINE = "REPORT", "QUESTION"
CLOUD_REPLIES = {
    # (PREAMBLE's sentence, its cloud form)
    "Write your final report to {report}, once, when done: keep any progress notes in another"
    " file, since the report path is read as your answer.": (
        "Your files stay in this cloud VM, which the host never reads, so your final report is your"
        f" last message, once, when done: a first line `{CLOUD_REPORT_LINE}`, then the full report,"
        " which the host writes to {report}. Any other last message is read as unfinished and"
        " nudged, so keep progress notes out of it."
    ),
    "write the question to {report}.question, reply with only that path, and stop: the answer"
    " comes as your next message.": (
        f"reply with a first line `{CLOUD_QUESTION_LINE}`, then the question, and stop: the answer"
        " comes as your next message."
    ),
    "When done, reply with only the report path.\n": "",
    # LEAD_PREAMBLE's
    "Write your final report to {report}. End every turn with one line": (
        "Your files stay in this cloud VM, which the host never reads, so your final report is"
        " your last message: when done, reply with the full report, opening with its ending line"
        " (below) rather than ending on it, and the host writes it to {report}; a last message that"
        " opens with no ending line is read as unfinished and nudged. End every other turn with"
        " one line"
    ),
}
CLOUD_NUDGE = (
    NO_REPORT + " " + CLOUD_RUN_NUDGE + " then reply with the full report as your"
    f" brief says, its first line `{CLOUD_REPORT_LINE}` (a lead's: its ending line), or with a first"
    f" line `{CLOUD_QUESTION_LINE}` and your question: your files stay in the cloud VM, which the"
    " host never reads."
)
# What a cloud child idle on its own background run (``pending_runs``) gets every
# CLOUD_CHECK_IN_SECONDS: a turn that run wakes never reaches the host (kzarzycki/omnigent#472, the
# bridge mirrors a missed turn only on the next message), so the check-in is that message (#959).
# ponytail: a fixed interval, ceiling one extra turn per 5 min of a long run; once the bridge
# forwards a woken turn, drop the check-in and keep only the no-fail rule.
CLOUD_CHECK_IN_SECONDS = 300.0
CLOUD_CHECK_IN = (
    "Host check-in on your background run {runs}: a turn it wakes never reaches the host. If it has"
    " ended, give your report now as your brief says, in this reply and in full even if a turn it"
    " woke already wrote it, since the host never saw that turn (a report already posted as a PR"
    " comment: reply with its link). If it is still going, end your turn again naming its task id."
)
# The line the claude-cloud bridge opens each turn's output with; when the turn's first output is its
# reply, the two share one message (#959), so the reply's marker is not its first line.
BRIDGE_LINE = re.compile(r"\s*cloud session: https://claude\.ai/code/session_\S+\s*")


def unprefixed(text: str) -> str:
    """``text`` stripped, without the bridge's opening ``cloud session: <url>`` line."""
    return text[m.end() :].strip() if (m := BRIDGE_LINE.match(text)) else text.strip()


# A lead's cloud report opens with the ending line LEAD_PREAMBLE names.
CLOUD_LEAD_ENDING = re.compile(r"[\s*_#>-]*(DONE|USER NEEDED|STILL WORKING|PARKED):")


def resolve_role(role: str) -> str:
    """``--role`` as a file path: a path that is a file stays; a bare role name (``worker``, ``verifier``,
    ``lead``) is the installed role file of that name (a cloud child gets its text, so its launch dir needs no
    copy); anything else is left as given."""
    if Path(role).is_file() or not (found := role_files().get(role)):
        return role
    return str(found)


# the loop's rule markers (tests/test_loop_rule_registry.py reads them on disk): a brief needs none of them
RULE_MARKER = re.compile(
    r"^[ \t]*<!-- (?:rule|ref-rule): [a-z0-9-]+ -->[ \t]*\n|<!-- (?:rule|ref-rule): [a-z0-9-]+ --> ?",
    re.MULTILINE,
)


def bare(text: str) -> str:
    """``text`` without its rule markers, as a brief inlines it."""
    return RULE_MARKER.sub("", text).rstrip()


def role_line(role: str | None, inline: bool, cloud: bool = False) -> str:
    """The preamble's role sentence. A cloud VM or another host has none of this host's files, so
    when ``inline`` is true the brief carries the role file's text; otherwise a local child reads
    the file at its path."""
    if not role or declares(role_fields(role), "label-only"):
        return ""
    # A lead's role file is the lead half of the loop's SKILL.md, which states the rules every role shares
    # (triage, the cap, the check rule): a lead gets both, so a cloud lead loads what a host lead loads.
    skill = Path(role).with_name("SKILL.md") if Path(role).stem == "lead" else None
    skill = skill if skill and skill.is_file() else None
    if not inline:
        also = f" and {skill}" if skill else ""
        return f"Your role file is {role}; read it{also} first.\n"
    shared = f"<skill-file>\n{bare(skill.read_text())}\n</skill-file>\n" if skill else ""
    # a cloud lead's own rules (the bridge's session tools, the VM's limits), which a host lead never loads
    venue = Path(role).with_name(f"cloud-{Path(role).name}") if skill and cloud else None
    if venue and venue.is_file():
        shared += f"<role-file>\n{bare(venue.read_text())}\n</role-file>\n"
    text = FRONTMATTER.sub("", Path(role).read_text(), count=1)
    what = (
        "Your role file and the skill file it is half of follow"
        if skill
        else "Your role file follows"
    )
    return (
        f"{what}, since this VM may hold no copy: the other files named may not be in this checkout; where they"
        " are not, work from what this brief states.\n"
        f"{shared}<role-file>\n{bare(text)}\n</role-file>\n"
    )


def first_message(
    cloud: bool,
    top_level: bool,
    pr: int | None,
    report: Path | str,
    role: str | None,
    brief: str,
    inline_role: bool | None = None,
    one_command: bool = False,
) -> str:
    """A child's brief as ``start`` sends it: its preamble, then ``brief``. It reads no server, so a
    cloud lead, which reaches Omnigent only through its MCP tools, prints it with ``brief`` and passes
    it to ``sys_session_create``. ``inline_role`` defaults to ``cloud``; pass ``True`` when the child
    runs on another host so its brief carries the role file's text."""
    preamble = pr_preamble() if pr else LEAD_PREAMBLE if top_level else PREAMBLE
    if cloud:
        preamble = cloud_preamble(preamble, pr, brief, lead=top_level, one_command=one_command)
    elif not top_level:
        preamble = preamble.removesuffix("\n") + HOST_RUN_NOTE + "\n"
    role_inline = cloud if inline_role is None else inline_role
    pin = ""
    if not cloud and not top_level and not pr and role and Path(role).stem == "verifier":
        pin = (
            f"Report path: {report} — write your final report to this exact path,"
            " never to `<workspace>/tmp/loop/` unless that is this path.\n\n"
        )
    return (
        preamble.format(
            report=report, pr=pr, unposted=UNPOSTED, role=role_line(role, role_inline, cloud)
        )
        + pin
        + brief
    )


PACK_URL = "https://github.com/kzarzycki/agent-skills"  # the pack's repo, whose releases are PACK_RELEASE tags
PACK_VERSION = r"\d+\.\d+\.\d+"
PACK_RELEASE = rf"engineering-v{PACK_VERSION}(?:-dev)?"
# a brief's own pin of the pack: a line `Pack: engineering-vX.Y.Z`, written on purpose
PACK_PIN = re.compile(rf"^Pack:[ \t]*`?({PACK_RELEASE})`?[ \t]*$", re.MULTILINE)


def pack_latest() -> str:
    """The shell that prints the pack's newest release tag (PACK_RELEASE) in the VM when it runs, sorted as versions:
    `git ls-remote` reads git's refs, which costs no GitHub API quota."""
    return (
        f"\"$(git ls-remote --tags --refs {PACK_URL} 'engineering-v*'"
        " | sed 's,.*refs/tags/,,' | sort -V | tail -1)\""
    )


def pack_installed(script: Path | None = None) -> str | None:
    """The release tag (PACK_RELEASE) of the pack ``script`` (this driver) was installed from, else None: from its
    plugin's manifest (a checkout, a Claude Code plugin cache), else from the ``apm.lock.yaml`` of the APM install
    that deployed its skill (the project's, or a user's ``~/.apm``)."""
    up = (script or Path(__file__)).resolve().parents
    if len(up) < 5:
        return None
    try:
        manifest = json.loads((up[3] / ".claude-plugin" / "plugin.json").read_text())
    except (OSError, ValueError):
        manifest = {}
    version = str(manifest.get("version"))
    if manifest.get("name") == "omnigent" and re.fullmatch(PACK_VERSION, version):
        # a manifest names no release line: every release is tagged `-dev`, and its stable tag is the same commit
        return f"engineering-v{version}-dev"
    if up[3].name not in (".agents", ".claude"):
        return None
    for lock in (up[4] / "apm.lock.yaml", up[4] / ".apm" / "apm.lock.yaml"):
        try:
            entries = re.split(r"(?m)^- ", lock.read_text())
        except OSError:
            continue
        for entry in entries:
            if not (
                re.search(r"(?m)^(?:  )?repo_url: kzarzycki/agent-skills$", entry)
                and re.search(r"(?m)^  virtual_path: omnigent$", entry)
            ):
                continue
            ref = re.search(rf"(?m)^  resolved_ref: omnigent-v({PACK_VERSION}(?:-dev)?)$", entry)
            if ref:
                return f"engineering-v{ref[1]}"
            # pinned by a commit or a branch: the version it was locked at
            locked = re.search(rf"(?m)^  version: ['\"]?({PACK_VERSION})['\"]?$", entry)
            return f"engineering-v{locked[1]}-dev" if locked else None
    return None


def pack_line(brief: str, one_command: bool = False) -> str:
    """A cloud session's line on where the pack's scripts come from (#1987): a clone of the release ``brief`` pins with a
    ``Pack:`` line, else of the one this driver was installed from (``pack_installed``, so the VM's scripts match the
    role text the brief carries, #5283), else of the newest, resolved in the VM at run time; never the checkout's
    vendored copy, which its pin may hold releases behind. The pack's own repo runs its plugin folders at the checked-out head. It also
    says where the loop's reference files are, since an inlined role file cites them, and, unpinned, has the
    session check first that the release reads the repo's policy (POLICY_CHECK), except with ``one_command``:
    ``claude-cloud-run``'s session never lands (#5085). Only its launch says so, never the brief's text."""
    pin = PACK_PIN.search(brief)
    if pin:
        ref, which = pin[1], f"the release this brief pins, {pin[1]}"
    elif own := pack_installed():
        ref, which = own, f"the release this brief was written with, {own}"
    else:
        ref, which = pack_latest(), "its latest release"
    return (
        f"The pack's scripts (the loop's, its gate's, this driver's): run them from a clone of {which},"
        f' `git clone -q --depth 1 --branch {ref} {PACK_URL} "$HOME/pack"`, each skill\'s from its folder there'
        " (`$HOME/pack/<plugin>/skills/<skill>/scripts/`), never from the checkout's vendored `.agents/skills` or"
        " `.claude/skills` copy, whose pin may be releases old. In a checkout of the pack's own repo, run its"
        " plugin folders at the checkout instead. A file a role file cites (`SKILL.md`, another role file,"
        f" `references/<name>.md`) is {LOOP}'s: read it under `$HOME/pack/loop/skills/{LOOP}/`, or in"
        f" the pack's own repo under `loop/skills/{LOOP}/`."
        + ("" if pin or one_command else POLICY_CHECK)
        + "\n"
    )


# an unpinned release may no longer read a repo's policy that the repo's own pin reads: checked at the start, since
# `land` refuses the same only after a build and a verifier pass (#4364); a pinned release is the repo's on purpose
POLICY_CHECK = (
    " Before any build, in the target checkout (not the pack's own repo) run"
    ' `uv run "$HOME/pack/gatekeeper/skills/gatekeeper/scripts/gatekeeper.py" check policy`: exit 1 means this'
    " release can't read the repo's policy (a legacy layout, a value off its schema), which `land` would refuse only"
    " after a build and a verifier pass, so stop and end `USER NEEDED` with its line: the repo migrates, or the brief"
    " pins the repo's release with a `Pack: engineering-vX.Y.Z` line."
)


def cloud_preamble(
    preamble: str, pr: int | None, brief: str = "", lead: bool = False, one_command: bool = False
) -> str:
    """``preamble`` for an ``acp:claude-cloud`` session: its detach sentence replaced by
    ``CLOUD_RUN_LINE``, ``CLOUD_NOTE``, ``CLOUD_HELPER``, ``CLOUD_ONE_PR``, ``CLOUD_BRANCHES``, ``CLOUD_NO_PUSH``, ``CLOUD_GH_QUOTA`` and
    ``pack_line(brief)`` (with ``CLOUD_LEAD_VERIFIER`` before ``CLOUD_NO_PUSH`` for a ``lead``) before its closing blank line, and without ``pr`` ``CLOUD_NO_GITHUB`` and each report-file line in its ``CLOUD_REPLIES`` form."""
    if not pr:
        for old, new in CLOUD_REPLIES.items():
            preamble = preamble.replace(old, new)
    preamble = preamble.replace(DETACH_LINE, CLOUD_RUN_LINE)
    return (
        preamble.removesuffix("\n")
        + CLOUD_NOTE
        + ("" if pr else CLOUD_NO_GITHUB)
        + CLOUD_HELPER
        + CLOUD_ONE_PR
        + CLOUD_BRANCHES
        + (CLOUD_LEAD_VERIFIER if lead else "")
        + CLOUD_NO_PUSH
        + CLOUD_GH_QUOTA
        + pack_line(brief, one_command)
        .replace("{", "{{")
        .replace("}", "}}")  # the preamble is format()ted
        + "\n"
    )


def cloud_reply(items: list[dict], verdict: bool = False) -> tuple[str, str] | None:
    """What a cloud session without ``--pr`` gives as its last message, when that is the history's
    last and an assistant's and is marked (``CLOUD_REPLIES``): ``("report", <body>)`` for a lead's
    that opens with its ending line (the whole message) or a child's whose first line is
    ``CLOUD_REPORT_LINE`` (what follows it), ``("question", <body>)`` for one whose first line is
    ``CLOUD_QUESTION_LINE``; else None, since a turn can end on a progress line ("Committing the
    fix...") or an unmarked question. With ``verdict`` a report without a ``VERDICT:`` line is
    None too, as a host report file without one doesn't count."""
    last = last_message(items)
    if not last or last.get("role") != "assistant":
        return None
    text = unprefixed(text_of(last))
    first, _, rest = text.partition("\n")
    if CLOUD_LEAD_ENDING.match(first):
        return None if verdict and not VERDICT.search(text) else ("report", text + "\n")
    mark = first.strip().strip("*_#` ").rstrip(":").strip()
    rest = rest.strip()
    if mark == CLOUD_REPORT_LINE and rest:
        return None if verdict and not VERDICT.search(rest) else ("report", rest + "\n")
    if mark == CLOUD_QUESTION_LINE and rest:
        return "question", rest + "\n"
    return None


# Agents whose session is not re-invoked when a background shell ends after its turn (#3453), as a
# claude-cloud session is not: their wake is `wait-for --notify` (`$LOOP_NOTIFY`).
NOTIFY_ONLY_AGENTS = ("code-mode",)


def notify_only_session(og: Omnigent, info: dict) -> bool:
    """Whether the session ``info`` describes is woken by a finished background run only through
    ``$LOOP_NOTIFY``: a cloud session (``cloud_session``) or one of a ``NOTIFY_ONLY_AGENTS`` agent
    (a ``code-mode`` lead, or a ``<base>-code-mode`` variant), whose shell runs through the code-mode REPL."""
    name = str(info.get("agent_name") or "").lower()
    if name and any(name == a or name.endswith(f"-{a}") for a in NOTIFY_ONLY_AGENTS):
        return True
    return cloud_session(og, info)


def own_notify_only(server: str = "") -> bool:
    """Whether the session this runs in is a ``notify_only_session``; False outside a session or
    with no server to ask, so a plain shell keeps its behaviour."""
    if not (own := own_id()):
        return False
    try:
        og = Omnigent(server) if server else Omnigent()
        return notify_only_session(og, og.info(own))
    except (Fail, OSError):
        return False


def cloud_session(og: Omnigent, info: dict, pools: Sequence[CloudPool] = ()) -> bool:
    """Whether the session ``info`` describes runs on a cloud harness (``CLOUD_HARNESSES`` or a
    configured cloud pool). Its record's own ``harness`` is the transport (``acp``): the cloud
    harness is its agent's, looked up by the record's ``agent_name`` (else ``agent_id``); an agent
    that can't be looked up is no cloud one."""
    agent = info.get("agent_name") or info.get("agent_id")
    if not agent:
        return False
    try:
        harness = og.harness(str(agent))
    except Fail:
        return False
    if is_cloud_harness(harness, pools):
        return True
    if not pools:
        ws = str(info.get("workspace") or "") or None
        return is_cloud_harness(harness, _known_cloud_pools(ws))
    return False


def repo_name() -> str:
    """The repo's name from its origin remote, else the current directory's name."""
    try:
        url = subprocess.run(
            ["git", "remote", "get-url", "origin"], capture_output=True, text=True, check=True
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return Path.cwd().name
    return re.sub(r"\.git$", "", re.split(r"[/:]", url.rstrip("/"))[-1]) or Path.cwd().name


class PrRef(int):
    """A PR number that may carry the repository it was named with (``owner/repo#N``, #1167)."""

    repo = ""


def pr_ref(text: str) -> PrRef:
    """``--pr`` argument: ``N`` or ``owner/repo#N``."""
    m = re.fullmatch(r"(?:([^/\s#]+/[^/\s#]+)#)?(\d+)", text.strip())
    if not m:
        raise argparse.ArgumentTypeError(f"{text!r} is not N or owner/repo#N")
    ref = PrRef(int(m[2]))
    ref.repo = m[1] or ""
    return ref


def pr_repo(
    pr: int,
    workspace: str | Path | None,
    local: bool = True,
    far: tuple[Any, str] | None = None,
) -> str:
    """The repository of PR ``pr``: the slug it was named with, else that of ``workspace`` when it is a
    local checkout on this host (``local``), else, for a workspace on another host, its ``origin`` read through
    that host's file API (``far``: the server and the host id). Never the current directory's repository for a
    workspace on another host. Refused, naming ``--pr owner/repo#N``, when none resolves."""
    if repo := getattr(pr, "repo", ""):
        return repo
    try:
        if not local:
            if not (far and workspace):
                raise Fail("the workspace is on another host")
            og, host_id = far
            root = far_checkout_root(og, host_id, str(workspace), "the PR's repository")
            if root is None:
                raise Fail(f"{workspace} is no checkout on that host")
            return far_origin_slug(og, host_id, root, "to name the PR's repository")
        here = Path(workspace) if workspace and (Path(workspace) / ".git").exists() else None
        return repo_slug(here) if here else repo_slug()
    except Fail as e:
        raise Fail(
            f"--pr {pr}: no repository to read it from ({e}); name it as --pr owner/repo#{pr}"
        ) from e


def lead_link(og: Omnigent, sid: str, workspace: str | Path | None, host_id: str | None) -> str:
    """Session ``sid``'s link for a lead's signature line, which the lead copies into its PR body: `/c/<id>`, with no
    server, where the server's host is private (gatekeeper.private_link) and GitHub does not say the workspace's
    repository is private, since what a public one shows stays in its edit history (#5741). Anything unread counts as
    private host, public repository."""
    link = f"{og.base}/c/{sid}"
    try:
        if not gatekeeper_module("a lead's session link").private_link(link):
            return link
        _, _, local, far = pr_where(og, 0, workspace, host_id)
        if local:
            slug = repo_slug(Path(workspace)) if workspace else repo_slug()
        else:
            slug = pr_repo(0, workspace, local, far)
        if gh("api", f"repos/{slug}", "--jq", ".private").strip() == "true":
            return link
    except Fail as e:
        print(
            f"repository visibility not read, so {sid} is named without a server: {e}",
            file=sys.stderr,
        )
    return f"/c/{sid}"


def pr_where(
    og: Omnigent, pr: int, workspace: str | Path | None, host_id: str | None
) -> tuple[int, str | Path | None, bool, tuple[Omnigent, str] | None]:
    """``pr_repo``'s arguments for a start on ``host_id``: whether its workspace is on this host, and else where."""
    local = not host_id or host_id == og.host_id
    return pr, workspace, local, None if local else (og, str(host_id))


def repo_slug(cwd: Path | None = None) -> str:
    """``owner/name`` of the GitHub repository of ``cwd`` (default: this one) (``gh repo view``); a failure is a ``Fail``."""
    args = ("repo", "view", "--json", "nameWithOwner", "--jq", ".nameWithOwner")
    slug = (gh(*args, cwd=cwd) if cwd else gh(*args)).strip()
    if not re.fullmatch(r"[^/\s]+/[^/\s]+", slug):
        raise Fail(f"gh repo view named no repository: {slug[:80]!r}")
    return slug


class Fail(Exception):
    """A reason to exit nonzero. ``status`` is the HTTP status of the answer that caused it, when there was one."""

    code = 1
    status: int | None = None
    body: Any = None


class OverCapacity(Fail):
    """A start refused because the host stayed over capacity: retrying later can pass."""


class Asked(Fail):
    code = ASKED


class Interrupted(Fail):
    """A signal that stops ``run``: SIGTERM, SIGINT or SIGHUP, exiting 128 plus its number."""

    def __init__(self, signum: int) -> None:
        super().__init__(f"interrupted by {signal.Signals(signum).name}")
        self.code = 128 + signum


def interrupt(signum: int, frame: object) -> NoReturn:
    raise Interrupted(signum)


def launcher_failed(report: Path) -> bool:
    """Whether ``report`` holds only the ``FAILED:`` line ``run`` wrote there, not a child's report."""
    try:
        return bool(FAILED_LINE.fullmatch(report.read_text()))
    except (OSError, UnicodeDecodeError):
        return False


def write_failed(og: Omnigent, sid: str | None, report: Path, e: Fail) -> None:
    """Write ``FAILED: <code>: <message>`` to ``report`` for a ``run`` or ``start`` that ends
    without one. The code is the child's terminal state and its ``last_task_error`` code, else the
    launcher's own: ``interrupted``, ``not-started``, ``timeout``, ``blocked`` on a prompt,
    ``unreachable``. Only an absent file or an earlier launch's ``FAILED:`` line is replaced: a
    report there, the child's or an earlier pass's a fix pass reuses the path of, stays."""
    if report.exists() and not launcher_failed(report):
        return
    code = "interrupted" if isinstance(e, Interrupted) else "not-started"
    if sid and not isinstance(e, Interrupted):
        try:
            info = og.info(sid)
        except Exception:  # noqa: BLE001 - the line still goes out, without the child's state
            info = {"status": "unreachable"}
        status, error = str(info.get("status")), (info.get("last_task_error") or {}).get("code")
        code = ("blocked" if prompts_of(info) else "timeout") if status in RUNNING else status
        code += f"/{error}" if error else ""
    message = str(e).split("\n", 1)[0]
    try:
        report.write_text(f"FAILED: {code.replace(' ', '_')}: {message}\n")
    except OSError as err:
        print(f"{report}: FAILED line not written: {reason(err)}", file=sys.stderr)


RESET_JITTER = 180.0  # most seconds of random delay added to a wait for GitHub's rate-limit reset


class RateLimited(Fail):
    """GitHub refused for its rate limit; ``wait`` is the seconds until the limit resets. A poller sleeps
    that long, since retrying early keeps the limit drained for every project on the account."""

    def jittered(self) -> float:
        """``wait`` plus up to RESET_JITTER random seconds, so the pollers that waited on one reset resume over a
        few minutes, not all in its first second, when the burst would drain the fresh bucket at once."""
        return self.wait + random.uniform(0, RESET_JITTER)

    def __init__(self, message: str, wait: float):
        super().__init__(message)
        self.wait = wait


class Gone(Fail):
    code = GONE


class HostOffline(Gone):
    """The session's host is offline and cannot be woken: nothing was sent, and Omnigent keeps
    nothing for it, so the caller sends again once the host is back."""

    code = HOST_OFFLINE


class Undeleted(Fail):
    """A file a remote delete answered 404 for is still there: a host without the route."""


class Queued(Fail):
    code = QUEUED


class SentUnconfirmed(Fail):
    """The message was posted and a later read failed: it is out, delivery unconfirmed. ``send``
    again is safe, since it finds an earlier copy before it posts."""

    code = SENT_UNCONFIRMED


def question_of(report: Path) -> Path:
    return report.with_name(report.name + ".question")


def brief_of(report: Path) -> Path:
    return report.with_name(report.name + ".brief")


def held_of(report: Path) -> Path:
    """Which child the last start for ``report`` briefed, and a hash of that brief's text."""
    return report.with_name(report.name + ".held")


def harnesses_of(report: Path) -> Path:
    """The verifier's candidate record written at verifier start beside ``report`` (`Harnesses: ...`)."""
    return report.with_name(report.name + ".harnesses")


def session_harnesses_path(sid: str) -> Path:
    """Cached candidate record for a remote verifier session ``sid``, copied beside the report when brought home."""
    cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / LOOP
    return cache / "session-harnesses" / f"{sid}.harnesses"


def _logged_in_server() -> str:
    """The one server Omnigent holds a login for; empty when there are none or several, since then
    it is a guess."""
    try:
        servers = list(json.loads(AUTH_TOKENS.read_text()))
    except (OSError, ValueError, TypeError):
        return ""
    return servers[0] if len(servers) == 1 else ""


def _omnigent_python() -> str:
    """The interpreter of the `omnigent` on PATH, whose `cli_auth` refreshes the token."""
    cli = shutil.which("omnigent")
    if cli:
        first = Path(cli).read_text(errors="replace").splitlines()[:1]
        if first and first[0].startswith("#!") and Path(first[0][2:].strip()).exists():
            return first[0][2:].strip()
    return str(Path.home() / ".local/share/uv/tools/omnigent/bin/python")


def _read_error_body(e: HTTPError) -> tuple[str, Any]:
    """Read at most ``ERROR_BODY_BYTES`` of an HTTP error's body in a bounded thread,
    returning ``(formatted_suffix, parsed_json_or_text)``."""
    got: list[bytes] = []

    def read() -> None:
        try:
            got.append(e.read(ERROR_BODY_BYTES))
        except (OSError, ValueError, http.client.HTTPException):
            pass  # the reason is in the status line already

    # ponytail: a stalled reader thread lingers until its socket times out; daemon, so exit ends it
    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    reader.join(ERROR_BODY_SECONDS)
    if reader.is_alive():
        return f" (body not read within {ERROR_BODY_SECONDS:g}s)", None
    raw_text = (got[0] if got else b"").decode(errors="replace").strip()
    try:
        data: Any = json.loads(raw_text)
    except ValueError:
        data = None
    text = raw_text
    if isinstance(data, dict) and (data.get("detail") or data.get("error")):
        reason = data.get("detail") or data.get("error")
        if isinstance(reason, dict):
            reason = reason.get("message") or reason
        text = reason if isinstance(reason, str) else json.dumps(reason)
    suffix = f": {' '.join(text.split())}" if text else ""
    return suffix, (data if data is not None else raw_text)


def error_body(e: HTTPError) -> str:
    """``: <reason>`` from at most ``ERROR_BODY_BYTES`` of an HTTP error's body: its JSON
    ``detail``, or ``error`` (Omnigent's ``{"error": {"message": ...}}``), else its text; ``""``
    for none. A body can stall past the call's timeout, so it is read in a thread given
    ``ERROR_BODY_SECONDS``, and one not read by then is named as such."""
    return _read_error_body(e)[0]


# The query that leaves a session record without its items and spawn-tree usage.
SLIM = "?include_items=false&include_usage=false"


EXPIRES_MINUTES = 30


def mcp_registry_services_for(services: Iterable[str] | None = None) -> list[str]:
    """Merge comma-separated ``OMNIGENT_MCP_REGISTRY_SERVICES`` and ``--mcp-registry-service`` values,
    stripping whitespace and deduplicating in order."""
    raw: list[str] = []
    if env := os.environ.get("OMNIGENT_MCP_REGISTRY_SERVICES", ""):
        raw.extend(env.split(","))
    if services:
        for item in services:
            raw.extend(item.split(","))
    return list(dict.fromkeys(s for s in (x.strip() for x in raw) if s))


ROLE_PREFIX = "role:"
ROLE_DIRECTORY_FILES = ("roles.json", "roles.yml", "roles.yaml")
ROLE_DIRECTORY_ENV = ("ROLE_DIRECTORY_FILE", "COS_ROLES_FILE")
_ROLE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_NATIVE_ROLE_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")


def _is_native_role_slug(role_name: str) -> bool:
    """Whether *role_name* matches Omnigent's native ``role:<slug>`` validator."""
    return bool(_NATIVE_ROLE_SLUG_RE.fullmatch(role_name))


def _is_absent_rebind_route(exc: Fail) -> bool:
    """Whether a ``Fail`` from ``POST /v1/session-aliases/role:<name>/rebind`` means the
    endpoint itself is absent (405/501, or 404 with FastAPI's plain ``{"detail": "Not Found"}``
    / non-structured body) rather than a structured domain rejection (e.g. 404 Session not found)."""
    if exc.status in (405, 501):
        return True
    if exc.status != 404:
        return False
    body = getattr(exc, "body", None)
    if body is not None:
        parsed: Any = body
        if isinstance(body, str) and body.strip():
            with contextlib.suppress(json.JSONDecodeError, ValueError):
                parsed = json.loads(body.strip())
        if isinstance(parsed, dict):
            if parsed.get("error"):
                return False
            detail = parsed.get("detail")
            if isinstance(detail, str):
                return "session" not in detail.lower()
            return not ("code" in parsed or "session" in json.dumps(parsed).lower())
        if isinstance(parsed, str):
            lowered = parsed.lower()
            return not ("session" in lowered or ('"error"' in lowered and '"code"' in lowered))
        return False
    # Fallback when Fail was raised without .body (e.g. unit-test stubs): inspect only the
    # portion after "HTTP 404" so "/v1/session-aliases/" in the URL path never false-matches.
    msg = str(exc)
    tail = msg.split("HTTP 404", 1)[1] if "HTTP 404" in msg else msg
    lowered_tail = tail.lower()
    return not (
        "session" in lowered_tail or ('"error"' in lowered_tail and '"code"' in lowered_tail)
    )


def _validate_role_name(raw: str) -> str:
    cleaned = raw.strip()
    if cleaned.startswith(ROLE_PREFIX):
        cleaned = cleaned[len(ROLE_PREFIX) :].strip()
    if not cleaned or not _ROLE_NAME_RE.match(cleaned) or ".." in cleaned:
        raise Fail(f"invalid role name {raw!r} (expected alphanumeric/._-, 1-64 chars)")
    return cleaned


def find_role_directory(
    explicit: Path | str | None = None, *, start: Path | None = None
) -> Path | None:
    """Locate the file-based role routing directory (explicit path, env var, or cwd)."""
    if explicit:
        return Path(explicit).expanduser().resolve()
    for env_var in ROLE_DIRECTORY_ENV:
        configured = os.environ.get(env_var, "").strip()
        if configured:
            return Path(configured).expanduser().resolve()
    base = (start or Path.cwd()).resolve()
    for name in ROLE_DIRECTORY_FILES:
        candidate = base / name
        if candidate.is_file():
            return candidate
    return None


def _validate_role_single_line(value: str, field: str, role_name: str) -> str:
    if any(ch in value for ch in ("\n", "\r", "\t")):
        raise Fail(f"role {role_name!r}: invalid {field} (control characters are not allowed)")
    cleaned = value.strip()
    if not cleaned:
        raise Fail(f"role {role_name!r}: {field!r} must be a non-empty string")
    return cleaned


def _validate_role_entry(role_name: str, entry: Any) -> dict[str, Any]:
    if not isinstance(entry, dict):
        raise Fail(f"role {role_name!r}: entry must be a mapping")
    raw_backend = entry.get("backend", "omnigent")
    if not isinstance(raw_backend, str) or not raw_backend.strip():
        raise Fail(f"role {role_name!r}: 'backend' must be a non-empty string")
    backend = _validate_role_single_line(raw_backend, "backend", role_name)

    raw_target = entry.get("target_id")
    if not isinstance(raw_target, str) or not raw_target.strip():
        raise Fail(f"role {role_name!r}: 'target_id' must be a non-empty string")
    target_id = _validate_role_single_line(raw_target, "target_id", role_name)

    raw_prev = entry.get("previous_id")
    if raw_prev is None:
        previous_id: str | None = None
    elif isinstance(raw_prev, str) and raw_prev.strip():
        previous_id = _validate_role_single_line(raw_prev, "previous_id", role_name)
    else:
        raise Fail(f"role {role_name!r}: 'previous_id' must be null or a non-empty string")

    return {"backend": backend, "target_id": target_id, "previous_id": previous_id}


def load_role_directory(path: Path | str | None = None) -> dict[str, dict[str, Any]]:
    """Load the file-based role routing directory (JSON or YAML), returning ``{role: entry}``.

    JSON is stdlib-only; ``.yml``/``.yaml`` files require PyYAML (matching ``role_directory.py``).
    Validates every role name and entry in the directory for parity with ``role_directory.py``.
    """
    resolved = find_role_directory(path)
    if resolved is None or not resolved.is_file():
        return {}
    raw = resolved.read_text(encoding="utf-8")
    if not raw.strip():
        return {}
    if resolved.suffix.lower() in (".yml", ".yaml"):
        try:
            import yaml  # type: ignore[import-untyped]
        except ImportError as exc:
            raise Fail(
                f"role directory {resolved} is YAML, which requires PyYAML "
                "(or use a .json role directory file)"
            ) from exc
        try:
            loaded = yaml.safe_load(raw)
        except yaml.YAMLError as exc:
            raise Fail(f"role directory {resolved}: malformed YAML ({exc})") from exc
    else:
        try:
            loaded = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise Fail(f"role directory {resolved}: malformed JSON ({exc})") from exc
    if loaded is None:
        return {}
    if not isinstance(loaded, dict):
        raise Fail(f"role directory {resolved}: must be a mapping")
    raw_version = loaded.get("schema_version", 1)
    if isinstance(raw_version, bool) or not isinstance(raw_version, int):
        raise Fail(
            f"role directory {resolved}: invalid schema_version {raw_version!r} (expected integer)"
        )
    roles = loaded.get("roles")
    if roles is None:
        roles = {k: v for k, v in loaded.items() if k != "schema_version" and isinstance(v, dict)}
    if not isinstance(roles, dict):
        raise Fail(f"role directory {resolved}: 'roles' must be a mapping")
    validated: dict[str, dict[str, Any]] = {}
    for raw_k, entry in roles.items():
        k = str(raw_k)
        if not isinstance(raw_k, str) or not _ROLE_NAME_RE.match(k) or ".." in k:
            raise Fail(
                f"role directory {resolved}: invalid role name {raw_k!r} "
                "(expected alphanumeric/._-, 1-64 chars)"
            )
        validated[k] = _validate_role_entry(k, entry)
    return validated


def resolve_role_target(
    target: str,
    og: Omnigent | None = None,
    *,
    roles_file: Path | str | None = None,
) -> str:
    """Resolve ``role:<name>`` through Omnigent's native role alias when available,
    falling back to the file-based role directory (or using the file directory directly
    when running standalone / outside Omnigent). Non-``role:`` targets pass through."""
    if not target.startswith(ROLE_PREFIX):
        return target
    role_name = _validate_role_name(target)
    if og is not None:
        native = og.resolve_role_alias(role_name)
        if native:
            return native
    roles = load_role_directory(roles_file)
    if role_name in roles:
        return str(roles[role_name]["target_id"])
    where = "Omnigent role aliases or role directory" if og is not None else "role directory"
    raise Fail(f"{target}: role {role_name!r} not found in {where}")


class Omnigent:
    def __init__(self, named: str = "") -> None:
        text = CONFIG.read_text()
        host = re.search(r"^\s+host_id:\s*(\S+)", text, re.MULTILINE)
        # One account runs workloads on several servers, so config.yaml's single `server:` is a
        # guess and is not read: a session acts on its own server (the runner sets
        # RUNNER_SERVER_URL), anything else names one, and only a lone login stands in for it.
        base = named or os.environ.get("RUNNER_SERVER_URL", "") or _logged_in_server()
        if not host:
            raise Fail(f"{CONFIG} lacks host.host_id")
        if not base:
            raise Fail(
                f"which Omnigent server? Not inside a session, no --server, and {AUTH_TOKENS}"
                " holds not exactly one login: pass --server <url>"
            )
        # the server names hosts bare (sessions, GET /v1/hosts) and accepts either form on its
        # routes, while config.yaml may write `host_<id>`: hold the bare one, so every == holds
        self.base, self.host_id = base.rstrip("/"), host.group(1).removeprefix("host_")
        self._token = ""
        self.loops: dict[
            tuple[str, str, str], str
        ] = {}  # the repo's loop.yml files read on another host, by host, workspace, file

    def token(self) -> str:
        code = f"from omnigent.cli_auth import refresh_stored_token as r, load_token as l; print(r({self.base!r}) or l({self.base!r}) or '')"
        try:  # refresh takes a blocking lock on Omnigent's auth file
            out = subprocess.run(
                [_omnigent_python(), "-c", code],
                capture_output=True,
                text=True,
                check=False,
                timeout=TOKEN_SECONDS,
            )
        except subprocess.TimeoutExpired as e:
            raise Fail(
                f"Omnigent token lookup for {self.base} timed out after {TOKEN_SECONDS:.0f}s"
                " (another process holding ~/.omnigent/auth_tokens.lock?)"
            ) from e
        if not out.stdout.strip():
            raise Fail(
                f"no Omnigent token for {self.base}; run `omnigent login` ({out.stderr.strip()[-300:]})"
            )
        return out.stdout.strip()

    def call(
        self,
        method: str,
        path: str,
        body: object = None,
        *,
        owner: bool = False,
        timeout: float | None = None,
        raw: bool = False,
    ) -> Any:
        """One request, each attempt allowed ``timeout`` seconds (``HTTP_SECONDS``); a ``GET`` is retried on a ``TRANSIENT`` error or a ``TRANSIENT_HTTP``
        status. A ``POST`` never is: it may have taken effect. A write to an ``APPROVAL_GATED``
        path is refused unless the owner makes it (``owner=True``). ``raw`` returns the body's bytes, not its JSON."""
        if method != "GET" and not owner and APPROVAL_GATED.match(path):
            raise Fail(
                f"{method} {path}: an approval-gated write is the owner's to make (owner=True);"
                " a tool call held for approval waits for them, never route around it"
            )
        retries = list(RETRY_SECONDS) if method == "GET" else []
        refreshed = False
        while True:
            self._token = self._token or self.token()
            req = Request(
                self.base + path,
                method=method,
                data=None if body is None else json.dumps(body).encode(),
                headers={
                    "Authorization": f"Bearer {self._token}",
                    "Content-Type": "application/json",
                },
            )
            try:
                with urlopen(req, timeout=HTTP_SECONDS if timeout is None else timeout) as resp:
                    return resp.read() if raw else json.load(resp)
            except HTTPError as e:
                if e.code == 401 and not refreshed:
                    self._token, refreshed = "", True  # expired mid-run: refresh once
                    continue
                if retries and e.code in TRANSIENT_HTTP:
                    print(f"{method} {path}: HTTP {e.code}; retrying", file=sys.stderr)
                    time.sleep(retries.pop(0))
                    continue
                suffix, payload = _read_error_body(e)
                failure = Fail(f"{method} {path}: HTTP {e.code} {e.reason}{suffix}")
                failure.status = e.code
                failure.body = payload
                raise failure from e
            except (
                OSError,
                http.client.HTTPException,
            ) as e:  # URLError, timeout, reset, bad status line
                cause = e.reason if isinstance(e, URLError) else e
                if retries and isinstance(cause, TRANSIENT):
                    print(f"{method} {path}: {type(cause).__name__}; retrying", file=sys.stderr)
                    time.sleep(retries.pop(0))
                    continue
                if isinstance(e, URLError):
                    raise Fail(f"{method} {path}: {e.reason}") from e
                raise Fail(f"{method} {path}: {type(e).__name__}: {e}") from e

    def record(self, name: str) -> dict:
        """``agent(name)``, looked up once per name, so the harness judged is that of the id posted, and a poll asks
        at no further look."""
        cache = self.__dict__.setdefault("_records", {})
        if name not in cache:
            cache[name] = self.agent(name)
        return cache[name]

    def agent_id(self, name: str) -> str:
        return str(self.record(name)["id"])

    def permission_mode_of(self, agent_id: str) -> str | None:
        """The ``executor.config.permission_mode`` agent ``agent_id``'s downloaded spec declares (the outermost
        ``config.yaml`` in ``GET /v1/agents/{id}/download``'s archive, since a sub-agent may carry its own), ``""`` when
        it declares none, or None when the server has no such route (``NO_ROUTE``): neither the record nor ``/config``
        carries the mode, and the server refuses a ``--permission-mode`` the spec declares no default for."""
        try:
            blob = self.call("GET", f"/v1/agents/{quote(agent_id, safe='')}/download", raw=True)
        except Fail as e:
            if e.status in NO_ROUTE:
                return None
            raise
        where = f"agent {agent_id}'s downloaded spec"
        try:
            with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as tar:
                configs = [
                    m
                    for m in tar.getmembers()
                    if m.isfile() and posixpath.basename(m.name) == "config.yaml"
                ]
                if not configs:
                    return ""
                outermost = min(configs, key=lambda m: posixpath.normpath(m.name).count("/"))
                text = (
                    (tar.extractfile(outermost) or io.BytesIO()).read().decode("utf-8", "replace")
                )
        except (tarfile.TarError, EOFError, OSError, zlib.error) as e:
            raise Fail(
                f"agent {agent_id}: unreadable spec download ({type(e).__name__}: {e})"
            ) from e
        try:
            node = LOOP_CONFIG.parse(text, f"{where}, {outermost.name}")
        except LOOP_CONFIG.ConfigError as e:
            raise Fail(str(e)) from e
        for key in ("executor", "config", "permission_mode"):
            node = node.get(key) if isinstance(node, dict) else None
        return "" if node is None else str(node)

    def harness(self, name: str) -> str:
        return str(self.record(name).get("harness") or "")

    def models(self, name: str, host_id: str | None = None) -> list[str]:
        """The model ids agent ``name``'s harness lists on the host it would run on: each picker
        row's ``id`` and the ``model`` it names (a short alias and the full id both pass), and
        every id the harness's endpoint routes. A launch with any other id runs on the harness
        default with no error, so ``start`` refuses one."""
        found = self.model_options(name, host_id)
        ids = [str(i) for r in found["models"] for i in (r.get("id"), r.get("model")) if i]
        extra = [str(i) for i in found.get("routable_models") or []]
        extra += _extract_model_ids(found.get("available_models"))
        return list(dict.fromkeys(ids + extra))

    def model_options(self, name: str, host_id: str | None = None) -> dict:
        """The model picker of agent ``name``'s harness on the host it would run on, its ``models``
        narrowed to the rows that are records."""
        harness = quote(self.harness(name), safe="")
        found = self.call(
            "GET", f"/v1/hosts/{host_id or self.host_id}/harnesses/{harness}/model-options"
        )
        return {**found, "models": [r for r in found.get("models") or [] if isinstance(r, dict)]}

    def effort_levels(
        self, name: str, model: str | None = None, host_id: str | None = None
    ) -> list[str]:
        """The reasoning levels the harness lists for ``model``, or for its default model when none
        is named; empty when the list names none (Claude's rows don't). Codex launches a level its
        model doesn't list as another one, with no error, so ``start`` refuses one."""
        rows = self.model_options(name, host_id)["models"]
        row = next(
            (
                r
                for r in rows
                if (model in (r.get("id"), r.get("model")) if model else r.get("isDefault"))
            ),
            {},
        )
        levels = row.get("supportedReasoningEfforts") or []
        return [str(e["reasoningEffort"]) for e in levels if isinstance(e, dict)]

    def agent(self, name: str) -> dict:
        """The record of the registered agent whose id is ``name``, else the one called ``name``
        (``claude`` and ``codex`` are aliases for the native agents): the server's agents, then the
        caller's own (``scope=user``, which ``GET /v1/agents`` leaves out), every page of each.
        An alias names the server's native agent, though the UI registers user copies of it.
        Each upload of one spec registers another agent under
        its name, and an agent record has no host, so copies whose record, config
        (``GET /v1/agents/{id}/config``) and spec's permission mode match apart from identity and bookkeeping (``IDENTITY``)
        can't be told
        apart: the name resolves to the highest ``version``, then the newest by ``created_at``
        (a re-registered older definition has the later ``created_at`` but not the higher version). The record carries policies,
        skills and terminals, the config instructions and model, the spec the permission mode, so all three are
        compared; a server with no download route has the first two compared, and stderr says so. Agents
        that differ are refused, listing their ids, rather than picked by order, and so is a
        server agent sharing its name with a user agent, since only a user agent has a config
        (the server's answers 404)."""
        name = alias(name)
        aliased = name in AGENTS
        name = AGENTS.get(name, name)
        named: dict[str, dict] = {}
        seen: set[str] = set()
        on_server: set[str] = set()
        for path in ("/v1/agents", "/v1/agents?scope=user"):
            if path.endswith("scope=user"):
                if named and aliased:
                    break
                on_server = set(named)
            after = ""
            while True:
                sep = "&" if "?" in path else "?"
                page = self.call("GET", path + (f"{sep}after={after}" if after else ""))
                agents = page.get("data", page) if isinstance(page, dict) else page
                for a in agents:
                    if a.get("id") == name:
                        return a
                    seen.add(str(a.get("name")))
                    if a.get("name") == name:
                        named[str(a.get("id"))] = a
                last = page.get("last_id") if isinstance(page, dict) else None
                if not (isinstance(page, dict) and page.get("has_more") and last):
                    break
                after = str(last)
        if not named:
            known = ", ".join([*AGENTS, *sorted(seen - set(AGENTS.values()))])
            raise Fail(f"agent {name} not registered; known: {known}")
        if len(named) > 1 and on_server:
            raise Fail(f"agents {', '.join(named)} are all called {name}: give the agent's id")
        if len(named) > 1:
            configs = {i: self.call("GET", f"/v1/agents/{i}/config") for i in named}
            specs = [
                [
                    *({k: v for k, v in d.items() if k not in IDENTITY} for d in (a, configs[i])),
                    self.permission_mode_of(i),
                ]
                for i, a in named.items()
            ]
            unread = any(spec[-1] is None for spec in specs)
            differ = any(spec != specs[0] for spec in specs)
            if differ or unread:
                modes = ", ".join(
                    f"{i} (version {a.get('version') or configs[i].get('version') or '?'},"
                    f" permission mode {'unknown' if spec[-1] is None else spec[-1] or 'none'})"
                    for (i, a), spec in zip(named.items(), specs)
                )
                if differ:
                    raise Fail(f"agents {modes} are all called {name}: give the agent's id")
                print(
                    f"agents {modes} are all called {name} and this server serves no spec to"
                    " compare permission modes: starting the newest; give an id to pick another",
                    file=sys.stderr,
                )
        return max(
            named.values(),
            key=lambda a: (a.get("version") or 0, a.get("created_at") or 0, str(a.get("id"))),
        )

    def project(self, name: str) -> dict | None:
        """The project (a sidebar group) called ``name``, or None when there is none. Case, spaces
        and punctuation don't count: the repo ``voice_note`` files under the project "Voice note".
        An exact name wins; two loose matches and no exact one fail rather than pick by order."""
        projects = self.call("GET", "/v1/projects")
        projects = projects.get("data", projects) if isinstance(projects, dict) else projects
        if exact := [p for p in projects if p.get("name") == name]:
            return exact[0]
        key = loose(name)
        matches = [p for p in projects if key and loose(p.get("name") or "") == key]
        if len(matches) > 1:
            names = ", ".join(repr(p.get("name")) for p in matches)
            raise Fail(
                f"projects {names} all match {name!r}: set OMNIGENT_PROJECT to the exact one"
            )
        return matches[0] if matches else None

    def home(self, name: str) -> dict | None:
        """The project a new session files under: ``OMNIGENT_PROJECT``'s, else the calling
        session's (its own, then its primary's), else the one matching ``name``. A scheduled run
        is filed in its task's project, and its repo's name need not match that project's."""
        if os.environ.get("OMNIGENT_PROJECT"):
            return self.project(name)
        for sid in dict.fromkeys(filter(None, (own_id(), parent_id()))):
            try:
                pid = self.info(sid).get("project_id")
            except Fail:  # a stale or unreadable caller only loses its project, not the spawn
                continue
            if pid:
                projects = self.call("GET", "/v1/projects")
                projects = (
                    projects.get("data", projects) if isinstance(projects, dict) else projects
                )
                if found := [p for p in projects if str(p.get("id")) == str(pid)]:
                    return found[0]
        return self.project(name)

    def create(
        self,
        agent: str,
        title: str,
        model: str | None = None,
        top_level: bool = False,
        workspace: str | None = None,
        permission_mode: str | None = None,
        host_id: str | None = None,
        role: str | None = None,
        effort: str | None = None,
        pr: str = "",
        mcp_registry_services: Iterable[str] | None = None,
        direct: bool = False,
        cloud: dict[str, str] | None = None,
        head: str = "",
    ) -> str:
        """Create the session; return its id. A Claude session denies instead of prompting (``NO_PROMPTS``)
        unless it is ``direct``, a lead the owner drives in person, and one with a role (a ``--role``, or a
        top-level lead) gets ``ROLE_VARS`` set to it. Both travel in one ``--settings``, the only environment a
        create can carry: another harness's session gets none."""
        body: dict[str, object] = {
            "agent_id": self.agent_id(agent),
            "title": title,
            "host_id": host_id or self.host_id,
            "workspace": workspace or os.getcwd(),
        }
        # Filed under a project, when one is found, so spawned sessions don't crowd the top level.
        if project := self.home(name := project_name()):
            body["project_id"] = str(project["id"])
        # A sub-agent of the runner's primary session (the lead, also when a child runs
        # this): hidden from the owner's sidebar and unread badge, and gone with it. Top level
        # with ``top_level`` or when not run from an Omnigent session.
        if (parent := parent_id()) and not top_level:
            body["parent_session_id"] = parent
        elif not project:
            # top level lands in the owner's sidebar, so an unfiled one is worth a word
            print(
                f"no Omnigent project matches {name!r}: {title!r} lands unfiled;"
                " set OMNIGENT_PROJECT to file it",
                file=sys.stderr,
            )
        if model:
            body["model_override"] = model
        # Omnigent turns it into each harness's own setting (``--effort`` for Claude Code, the pinned
        # config for Codex), so nothing goes into the launch args. The create refuses a word outside
        # Omnigent's list, and nothing more: a harness drops a level it lacks, so ``start`` checks it.
        if effort:
            body["reasoning_effort"] = effort
        # claude-native takes Claude's own words; codex-native passes launch args to the codex CLI, which
        # takes only its own flags (a Claude word makes it fail "Codex native bridge state is missing").
        mode = permission_mode or os.environ.get("OMNIGENT_PERMISSION_MODE")
        cloud_mode = permission_mode  # a cloud create never takes the variable
        if agent == "codex":
            # No approvals, full access: an unattended session must never stop on a prompt nobody answers.
            # `--permission-mode default` keeps codex's own stance (on-request, its own sandbox).
            if permission_mode != CODEX_DEFAULT:
                body["terminal_launch_args"] = [CODEX_BYPASS]
        elif agent == "claude":
            args = ["--permission-mode", mode] if mode else []
            if lean(role):
                args += lean_args(str(body["workspace"]), role, self, host_id)
            # every Claude session compacts where its role's agents.<role>.autocompact (else agents.autocompact) says
            role_name = Path(role).stem if role else "lead" if top_level else ""
            args += autocompact_args(str(body["workspace"]), self, host_id, role_name)
            settings: dict[str, object] = {} if direct else dict(DENY_PROMPTS)
            if role_name:
                settings["env"] = dict.fromkeys(ROLE_VARS, role_name)
            if settings:
                args += ["--settings", json.dumps(settings)]
            if args:
                body["terminal_launch_args"] = args
        elif mode == BYPASS and agent not in AGENTS and self.harness(agent) == AGY_HARNESS:
            # agy's only permission flag; its effort is the user's, part of the model in its settings.
            body["terminal_launch_args"] = [AGY_BYPASS]
        elif (
            cloud_mode in CLOUD_MODES
            and agent not in AGENTS
            and is_cloud_harness(
                self.harness(agent), _known_cloud_pools(str(body.get("workspace") or "") or None)
            )
        ):
            # The server's own field: it answers the VM's tool requests itself under bypass, since
            # the VM starts in its default stance whatever it is launched with (#987).
            body["permission_mode"] = cloud_mode
        if cloud and agent not in AGENTS and self.harness(agent) == CLOUD_HARNESS:
            body.update(
                cloud
            )  # remote_url, cloud_ref, cloud_environment_id: the cloud session's repo, ref, environment
        if resolved_services := mcp_registry_services_for(mcp_registry_services):
            body["mcp_registry_services"] = resolved_services
        # The loop role, which Omnigent's usage metrics split spend by: a role file's name (or a
        # label-only role such as `land`); and the PR a verifier reviews (`owner/repo#N`), so its
        # spend groups by PR as a worker's does (#945).
        fields = role_fields(role)
        labels = {"omni.role": Path(role).stem} if role and fields else {}
        if phase := fields.get("phase"):
            labels[PHASE_LABEL] = (
                phase  # the phase the session works in, so spend groups by PR and phase (#945)
            )
        if pr:
            labels[PR_LABEL] = pr
        if head:
            labels[HEAD_LABEL] = head
        if me := own_id():
            # Omnigent records the launcher as creator (``creations``) and starts the session with
            # the launcher's MCP services (the registry's, e.g. the apps platform), as it does a
            # session its own sys_session_create makes (kzarzycki/omnigent#2438).
            body["created_by_session_id"] = me
        if labels:
            body["labels"] = labels
        return str(self.call("POST", "/v1/sessions", body)["id"])

    def host(self, name: str) -> str:
        """The ``host_id`` of the one host whose id or name is ``name``."""
        hosts = self.call("GET", "/v1/hosts")["hosts"]
        ids = [h["host_id"] for h in hosts if name in (h["host_id"], h["name"])]
        if len(ids) != 1:
            known = ", ".join(f"{h['name']} ({h['status']})" for h in hosts)
            why = "names several hosts" if ids else "names no host"
            raise Fail(f"--host {name} {why}; hosts: {known}")
        return ids[0]

    def hosts(self) -> dict[str, str]:
        """Each host's name by its ``host_id``."""
        return {h["host_id"]: h["name"] for h in self.call("GET", "/v1/hosts")["hosts"]}

    def label(self, sid: str, labels: dict[str, str]) -> None:
        """Upsert ``labels`` on ``sid``; an empty value clears one."""
        self.call("PATCH", f"/v1/sessions/{sid}", {"labels": labels})

    def subscribe(self, subscriber: str, sid: str) -> None:
        """Have Omnigent tell ``subscriber`` each time ``sid`` ends a turn or waits on a prompt."""
        self.call("POST", f"/v1/sessions/{subscriber}/subscriptions", {"session_id": sid})

    def retry(self, sid: str) -> dict:
        return self.call(
            "POST", f"/v1/sessions/{sid}/events", {"type": "retry_session", "data": {}}
        )

    def resolve(self, sid: str, eid: str, action: str, content: dict | None = None) -> None:
        """Answer a pending prompt: ``accept`` or ``decline``; a question's ``content`` maps each
        question's text to its answer (Claude reads it as ``tool_input.answers``, Codex by question
        id with the text as fallback)."""
        body = {"action": action, **({"content": content} if content else {})}
        self.call("POST", f"/v1/sessions/{sid}/elicitations/{eid}/resolve", body)

    expires: float | None = (
        None  # None: untagged; the send and relay commands set it (0 = no expiry)
    )
    delivery: str | None = (
        None  # None: server default; "steer" or "queue_on_idle" when explicitly requested
    )

    def send(
        self, sid: str, text: str, *, delivery: str | None = None, prefix: bool = True
    ) -> None:
        """Post ``text`` as a user message, opening with the ``[Message from …]`` line (``prefixed``) unless
        ``prefix`` is off: a one-command session's first turn is its own task, which a cloud session refuses
        when it reads as another session's message (#5234). Untagged unless ``self.expires`` is set (the send and
        relay commands do): then it names the calling session as its sender, and expires
        ``self.expires`` minutes on (0: never), so a message queued behind a busy turn is dropped,
        and its sender told, once that sender is gone, instead of landing out of context.
        With ``delivery`` (or ``self.delivery``) set to ``"steer"`` or ``"queue_on_idle"``, passes
        that delivery mode to the server so background dispatches can wait until the session is idle."""
        if prefix:
            text = prefixed(text, own_id())
        data: dict = {"role": "user", "content": [{"type": "input_text", "text": text}]}
        if self.expires is not None and (sender := own_id()):
            data["sender_session_id"] = sender
        if self.expires:
            data["expires_at"] = int(time.time() + self.expires * 60)
        mode = getattr(self, "delivery", None) if delivery is None else delivery
        if mode is not None:
            if mode not in ("steer", "queue_on_idle"):
                raise Fail(f"unknown delivery mode {mode!r}; expected 'steer' or 'queue_on_idle'")
            data["delivery"] = mode
        self.call("POST", f"/v1/sessions/{sid}/events", {"type": "message", "data": data})

    def items(self, sid: str) -> list[dict]:
        page = self.call("GET", f"/v1/sessions/{sid}/items?limit=100&order=desc")
        return list(reversed(page.get("data", [])))

    def first_items(self, sid: str, n: int = 20) -> list[dict]:
        """``sid``'s oldest ``n`` items, oldest first: its start, however long the history grew."""
        return self.call("GET", f"/v1/sessions/{sid}/items?limit={n}&order=asc").get("data", [])

    def older(self, sid: str, after: str = "") -> dict:
        """A page of ``sid``'s history, newest first: its newest 100 items, or with ``after`` (an
        item id) the 100 before that item; ``data``, ``last_id`` and ``has_more``."""
        cursor = f"&after={quote(after, safe='')}" if after else ""
        return self.call("GET", f"/v1/sessions/{sid}/items?limit=100&order=desc{cursor}")

    def resolve_role_alias(self, role: str) -> str | None:
        """Resolve a logical role name via Omnigent's native role alias endpoint.
        Returns the bound session/target ID, or None if the role name is not a valid
        native alias slug, the server does not support role aliases (HTTP 404/405/501),
        or the role is unbound."""
        if not _is_native_role_slug(role):
            return None
        try:
            data = self.call("GET", f"/v1/session-aliases/role:{quote(role, safe='')}")
        except Fail as e:
            if e.status in (*NO_ROUTE, 501):
                return None
            raise
        if isinstance(data, dict):
            resolved = data.get("session_id") or data.get("target_id")
            if isinstance(resolved, str) and resolved.strip():
                return resolved.strip()
        return None

    def rebind_role(
        self,
        role: str,
        target_id: str,
        previous_id: str | None = None,
        *,
        transfer_subscriptions: bool = True,
        replay_pending_prompts: bool = True,
    ) -> dict | None:
        """Atomically rebind a role alias on Omnigent (which always transfers subscriptions
        and replays pending prompts). Returns the response dict, or None if the role name is
        not a valid native alias slug or the server does not yet expose the rebind route
        (HTTP 404 missing route / 405 / 501). Raises ``Fail`` on structured 404 domain errors
        (e.g. session not found) or other HTTP errors."""
        if not transfer_subscriptions or not replay_pending_prompts:
            raise Fail("native rebind always transfers subscriptions and replays pending prompts")
        if not _is_native_role_slug(role):
            return None
        body: dict[str, Any] = {"new_session_id": target_id}
        if previous_id:
            body["previous_session_id"] = previous_id
        try:
            return self.call(
                "POST", f"/v1/session-aliases/role:{quote(role, safe='')}/rebind", body
            )
        except Fail as e:
            if _is_absent_rebind_route(e):
                return None
            raise

    def session_id(self, sid: str) -> str:
        """The session ``sid`` names: ``role:<name>`` resolves through Omnigent's native role alias
        (falling back to the file-based role directory); a hex string shorter than a whole id is a
        prefix, resolved among every session the caller sees (archived ones, sub-agents and side
        chats included, since a lead relays to its children and to other leads); anything else is
        taken as it is. A prefix no session or several sessions share fails, naming the matches."""
        if sid.startswith(ROLE_PREFIX):
            return resolve_role_target(sid, self, roles_file=getattr(self, "roles_file", None))
        if not re.fullmatch(r"[0-9a-f]{1,31}", sid):
            return sid
        path = "/v1/sessions?kind=any&include_archived=true&include_side_chats=true&limit=1000"
        matches, after = [], ""
        while True:
            page = self.call("GET", path + (f"&after={after}" if after else ""))
            matches += [x for x in page.get("data", []) if str(x.get("id")).startswith(sid)]
            if not (page.get("has_more") and page.get("last_id")):
                break
            after = str(page["last_id"])
        if len(matches) == 1:
            return str(matches[0]["id"])
        if not matches:
            raise Fail(f"{sid}: no session matches")
        named = "".join(f"\n  {x['id']} {x.get('title') or ''}".rstrip() for x in matches)
        raise Fail(
            f"{sid}: {len(matches)} sessions match:{named}"
        )  # a line each, as there may be hundreds

    def info(self, sid: str, usage: bool = False) -> dict:
        """Session snapshot: ``status`` and ``pending_elicitations`` (what ``sys_session_get_info`` reads).
        Without ``usage`` it skips the record's items and spawn-tree usage, which a poll never reads
        (``items`` has its own call): the full record runs about 25 times larger and costs the
        server a subtree usage read on every poll of every lead."""
        return self.call("GET", f"/v1/sessions/{sid}{'' if usage else SLIM}")

    def read_file(self, sid: str, path: str) -> str:
        """``path`` through ``sid``'s file API, whichever host the session runs on: an absolute
        path is read from the host (``base=host``), a relative one from the session's workspace.
        A file's text, or a directory's entries one per line (``/`` after a subdirectory); a
        missing file is ``Gone``. Each segment is encoded alone, with no leading ``%2F``. An
        absolute path inside the session's workspace is read relative to it, since a host on an
        older Omnigent answers 404 to an absolute file read (``base=host``) it serves relative."""
        out = self.filesystem(sid, path)
        if "content" in out:
            return out["content"]
        return "\n".join(
            e["name"] + ("/" if e.get("type") == "directory" else "") for e in out.get("data", [])
        )

    def modified(self, sid: str, path: str) -> float:
        """When ``path`` was last written (epoch seconds), from its folder's listing through
        ``sid``'s file API; 0 when the folder does not list it."""
        folder, _, name = path.rpartition("/")
        entries = self.filesystem(sid, folder or "/" * path.startswith("/")).get("data", [])
        return max(
            (float(e.get("modified_at") or 0) for e in entries if e.get("name") == name),
            default=0.0,
        )

    def filesystem(self, sid: str, path: str, method: str = "GET", body: object = None) -> dict:
        """``read_file``'s answer as the server gives it: a file's ``content`` or a folder's
        ``data``. ``method`` ``PUT`` (``body`` ``{"content": text}``) writes ``path`` instead, and
        ``DELETE`` removes it, on the session's host as the read does."""
        absolute = path
        if path.startswith("/"):
            try:  # no workspace known: the absolute read reports its own error
                root = str(self.info(sid).get("workspace") or "").rstrip("/") + "/"
            except Fail:
                root = "/"
            path = path[len(root) :] if root != "/" and path.startswith(root) else path

        def attempt(p: str) -> dict:
            segments = "/".join(quote(s, safe="") for s in p.split("/") if s)
            url = f"/v1/sessions/{sid}/resources/environments/default/filesystem/{segments}"
            # a directory lists 20 entries unless asked; 1000 is the server's most
            query = ["limit=1000"] * (method == "GET") + ["base=host"] * p.startswith("/")
            try:
                return self.call(method, url + "?" * bool(query) + "&".join(query), body)
            except Fail as e:
                if isinstance(e.__cause__, HTTPError) and e.__cause__.code == 404:
                    raise Gone(f"{p}: not found") from e
                raise

        try:
            return attempt(path)
        except Gone:
            if path == absolute:
                raise
            # the shortcut's relative root may not be the reported workspace: ask the host itself
            return attempt(absolute)

    def loop_text(self, workspace: str, host_id: str | None, rel: Path = LOOP_YML) -> str:
        """The project's ``.agents/loop.yml`` (or another file, ``rel``) on host ``host_id``, which a session started for
        ``workspace`` there will run on; empty when the checkout there has none, or when ``workspace``
        sits outside a checkout. Read once per host and workspace, through the host's file API.
        The host's folder listing works before any session exists, so the checkout and the file are
        found by listing; the text is read through the host's file route (``read_on_host``), else
        a live session on the host.
        A host or workspace that can't be read is a ``Fail`` naming the host and the path: a silent
        empty value is how a missing setting went unnoticed."""
        key = (host_id or "", workspace, str(rel))
        if key not in self.loops:
            self.loops[key] = self.read_loop(workspace, host_id or "", rel)
        return self.loops[key]

    def read_loop(self, workspace: str, host_id: str, rel: Path = LOOP_YML) -> str:
        host = self.hosts().get(host_id, host_id)

        def listed(folder: str) -> list[str]:
            return host_listing(self, host_id, folder, str(rel))

        if (root := far_checkout_root(self, host_id, workspace, str(rel))) is None:
            return ""  # outside a checkout, as locally
        target = str(root / rel)
        try:
            if rel.name not in listed(str(root / rel.parent)):
                return ""
        except Gone:
            return ""
        try:
            return read_on_host(self, host_id, target)
        except Gone as e:  # listed, so an older host refusing the read, not "no line"
            why = f"read answered 404 for a file the listing shows ({e})"
        except Fail as e:
            why = str(e)
        raise Fail(f"{rel}: host {host} can't read {target}: {why}")

    def main_local(self, workspace: str, host_id: str) -> tuple[str, str | None]:
        """The local loop config of the main checkout ``workspace``'s linked worktree on host ``host_id`` belongs to, as
        (path, text); ``("", None)`` where it is no linked worktree. The ``.git`` file is read through the host's file
        route alone, which answers a main checkout's ``.git`` folder with nothing."""
        # ponytail: a host without the file route reads as a main checkout; read through a session if one is still in use
        root = far_checkout_root(self, host_id, workspace, str(LOOP_CONFIG.LOCAL_FILE))
        text = host_file(self, host_id, str(root / ".git")) if root else None
        main = LOOP_CONFIG.main_of_gitdir(root, text) if root and text else None
        if main is None:
            return "", None
        found = self.loop_text(str(main), host_id, LOOP_CONFIG.LOCAL_FILE)
        return str(main / LOOP_CONFIG.LOCAL_FILE), found or None

    def interrupt(self, sid: str) -> None:
        """Stop ``sid``'s running turn, as the owner's stop does. A session whose runner has gone
        away stays running after the interrupt: it then gets the server's ``stop_session`` event, which moves a runnerless session to idle (#2808)."""
        self.call("POST", f"/v1/sessions/{sid}/events", {"type": "interrupt"})
        # the server answers an interrupt ``queued: false`` whether or not it stopped anything, so the
        # status re-read decides. ``reap`` is the only caller and archives right after, so a
        # ``stop_session`` racing an interrupt about to work costs nothing there.
        try:
            if str(self.info(sid).get("status")) in RUNNING:
                self.call(
                    "POST", f"/v1/sessions/{sid}/events", {"type": "stop_session", "data": {}}
                )
        except Fail as e:  # owner-only: a refusal must not keep ``reap`` from archiving
            print(f"session {sid}: stop_session failed: {e}", file=sys.stderr)

    def unarchive(self, sid: str) -> None:
        """Bring archived ``sid`` back with its transcript: the next message relaunches its agent
        on the same conversation (Claude's same transcript, Codex's same thread, a cloud
        session's same claude.ai session)."""
        self.call("PATCH", f"/v1/sessions/{sid}", {"archived": False})

    def archive(self, sid: str) -> None:
        """Finish ``sid``: archive it, which ends its agent process and keeps its transcript. Never
        DELETE, which erases the transcript. A sub-agent's archive leaves the runner it shares
        with its parent up (kzarzycki/omnigent 4dd0af32). A cloud session's archive ends its VM through the bridge,
        which can take about a minute, so it gets ``ARCHIVE_SECONDS``."""
        self.call("PATCH", f"/v1/sessions/{sid}", {"archived": True}, timeout=ARCHIVE_SECONDS)

    def find(self, title: str, after: float, top_level: bool = False) -> str | None:
        """The parent's child called ``title`` created at or after ``after`` (epoch seconds): the
        session a create that failed in transit made anyway. None when there is no parent. With
        ``top_level``, the project's top-level session of that title instead (unfiled ones when the
        project does not exist, as ``create`` files them)."""
        if top_level:
            # the list filters by the project's exact name; "" is the unfiled sessions
            project = quote((self.home(project_name()) or {}).get("name", ""))
            path = f"/v1/sessions?kind=default&project={project}&limit=100"
        elif parent := parent_id():
            path = f"/v1/sessions/{parent}/child_sessions?limit=100"
        else:
            return None
        page = self.call("GET", path)
        return next(
            (
                str(c["id"])
                for c in page.get("data", [])
                if c.get("title") == title and float(c.get("created_at") or 0) >= after
            ),
            None,
        )

    def siblings(self, title: str) -> list[dict]:
        """The parent's live children titled ``title`` or ``<title>-r<n>``, the titles ``start``
        gives one brief; none without a parent."""
        if not (parent := parent_id()):
            return []
        page = self.call("GET", f"/v1/sessions/{parent}/child_sessions?limit=100")
        named = re.compile(re.escape(title) + r"(-r\d+)?")
        return [
            c
            for c in page.get("data", [])
            if named.fullmatch(str(c.get("title") or "")) and not c.get("archived")
        ]

    def users(self, workspace: str, host_id: str) -> list[dict]:
        """The live sessions (not archived, not failed) on host ``host_id`` whose workspace is
        ``workspace``, sub-agents included; on this host both paths are compared resolved. A
        verifier holds it only while its turn runs: it leaves the tree as it found it, so a
        stopped one releases it for a rerun (#4442), while a lead or worker holds it while live."""
        here = host_id == self.host_id

        def same(path: object) -> bool:
            if not path:
                return False
            norm = os.path.realpath if here else os.path.normpath
            return norm(str(path)) == norm(workspace)

        def holds(s: dict) -> bool:
            role = (s.get("labels") or {}).get("omni.role")
            return role not in roles_with("reviews") or str(s.get("status")) in RUNNING

        return [s for s in live_sessions(self, host_id) if same(s.get("workspace")) and holds(s)]

    def children(self, sid: str) -> list[str]:
        page = self.call("GET", f"/v1/sessions/{sid}/child_sessions?limit=100")
        return [str(c["id"]) for c in page.get("data", [])]

    def listing(self) -> list[dict]:
        """Every session on the server, archived ones included, as the listing's rows. One
        listing serves every caller for ``CREATED_SECONDS``: ``finish_delivered`` asks
        ``creations`` of each session it finishes."""
        cache = self.__dict__.setdefault("_created", [float("-inf"), []])
        if time.monotonic() - cache[0] >= CREATED_SECONDS:
            path, rows, after = "/v1/sessions?kind=any&limit=1000", [], ""
            while True:
                page = self.call("GET", path + (f"&after={after}" if after else ""))
                rows += page.get("data", [])
                if not (page.get("has_more") and page.get("last_id")):
                    break
                after = str(page["last_id"])
            cache[:] = [time.monotonic(), rows]
        return cache[1]

    def creations(self, sid: str) -> list[str]:
        """The live sessions ``sid`` created (``created_by_session_id``) that are not its children:
        its ``--top-level`` ones, whose prompts Omnigent mirrors onto no session, since it mirrors
        a child's onto its parent alone."""
        return [
            str(s["id"])
            for s in self.listing()
            if sid in creators(s)
            and str(s.get("parent_session_id") or "") != sid
            and str(s.get("id")) != sid
            and not s.get("archived")
        ]


def checkout_root(workspace: str) -> str:
    """The root of ``workspace``'s checkout, else empty."""
    return subprocess.run(
        ["git", "-C", workspace, "rev-parse", "--show-toplevel"],
        capture_output=True,
        text=True,
        check=False,  # no checkout: no project files
    ).stdout.strip()


def read_json(path: Path) -> dict:
    """``path``'s JSON object, else empty: missing, unreadable or not an object."""
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


_GATEKEEPERS: dict[Any, Any] = {}


def gatekeeper_module(need: str) -> Any:
    """The gatekeeper module, found as `_load_gatekeeper` finds it, once per run (keyed by the loader, so a test that
    replaces it gets its own). A `Fail` naming `need`, what reads it, where this skill is installed without the
    gatekeeper package or PyYAML."""
    key = _load_gatekeeper
    if key not in _GATEKEEPERS:
        _GATEKEEPERS[key] = key()
    if _GATEKEEPERS[key] is None:
        raise Fail(f"{need}: install that package (and PyYAML) beside this one")
    return _GATEKEEPERS[key]


# the capability an orchestration host carries: automatic placement never picks it, no verifier starts there, and an
# agy session there is a manager's only
ORCHESTRATION = "orchestration"
# what the built-in cloud route offers: a Claude cloud session is a Linux VM made for loop work; any other route
# (`LOOP_CLOUD_KIND`) offers nothing known, so a need sends its agent to a host
CLOUD_ROUTE = "claude-cloud"
CLOUD_OFFERS = ("os:linux", "env:loop-work")
# a GET /v1/hosts row as `hosts --json` prints it
HOST_FIELDS = ("name", "host_id", "status", "capabilities", "placement", "max_load")
# the placements Omnigent's host metadata knows: `auto` (automatic placement may pick it) or `manual` (only a run
# that names it)
PLACEMENTS = ("auto", "manual")


def host_record(row: dict) -> dict:
    """A `GET /v1/hosts` row with Omnigent's generic host metadata read the one way: `capabilities` (missing: none),
    `placement` (missing: `auto`; any other value than `auto` or `manual` is kept as it is, so `host_unfit` passes
    over the host rather than read a typo as `auto`) and `max_load` (a positive number, else None)."""
    caps = row.get("capabilities")
    limit = row.get("max_load")
    placement = row.get("placement")
    return {
        **row,
        "capabilities": [c for c in caps if isinstance(c, str)] if isinstance(caps, list) else [],
        "placement": "auto" if placement is None else placement,
        "max_load": float(limit)
        if isinstance(limit, (int, float)) and not isinstance(limit, bool) and limit > 0
        else None,
    }


def host_records(og: Omnigent) -> list[dict]:
    """Every Omnigent host, each `host_record`."""
    return [host_record(r) for r in og.call("GET", "/v1/hosts")["hosts"]]


def lacks(row: dict, needs: list[str]) -> list[str]:
    """The `needs` host `row` (a `host_record`) does not offer among its `capabilities`."""
    return [n for n in needs if n not in row["capabilities"]]


def host_unfit(row: dict, needs: list[str]) -> str:
    """Why automatic placement passes over host `row` (a `host_record`) for a run needing `needs`: not online,
    `placement: manual`, the `orchestration` capability, or the needs it lacks; "" for a host it may pick. A run
    that names a host (`--host`) takes it whatever its placement or orchestration mark."""
    if row.get("status") != "online":
        return str(row.get("status") or "no status")
    if row["placement"] == "manual":
        return "placement: manual (only a run that names it)"
    if row["placement"] not in PLACEMENTS:
        return f"placement {row['placement']!r} is not auto or manual (only a run that names it)"
    if ORCHESTRATION in row["capabilities"]:
        return f"the {ORCHESTRATION} host (only a run that names it)"
    missing = lacks(row, needs)
    return f"lacks {', '.join(missing)}" if missing else ""


def orchestration_hosts(rows: list[dict]) -> set[str]:
    """The names of the hosts (`host_record`s) whose capabilities include `orchestration`."""
    return {str(r.get("name")) for r in rows if ORCHESTRATION in r["capabilities"]}


def omnigent_host(og: Omnigent, host_id: str) -> dict:
    """Host `host_id`'s `host_record`, {} where the server lists none or can't be read."""
    try:
        rows = host_records(og)
    except (Fail, KeyError, TypeError):
        return {}
    return next((r for r in rows if r.get("host_id") == host_id), {})


def parse_needs(given: list[str], where: str) -> list[str]:
    """`given` capabilities (loop_config's CAPABILITY), once each in order; a `Fail` naming `where` for one that is
    none."""
    for need in given:
        if not (isinstance(need, str) and LOOP_CONFIG.CAPABILITY.fullmatch(need)):
            raise Fail(f"{where}: {need!r} is no capability: write {LOOP_CONFIG.CAPABILITY_FORMAT}")
    return list(dict.fromkeys(given))


def flag_needs(args: argparse.Namespace) -> list[str]:
    """`--needs` as given, split on commas and spaces."""
    return [
        t
        for group in getattr(args, "needs", None) or []
        for item in group
        for t in re.split(r"[,\s]+", item)
        if t
    ]


def policy_needs(workspace: Path) -> tuple[list[str], str]:
    """The repo's `land.needs` and where it was read: its .gatekeeper.yml on origin's base branch
    (`loop_config.load_gatekeeper`), with that branch's `branches:` entry over it (`target_policy`, #4240), so a branch
    never changes what its own start is judged by; ([], "") outside a checkout or where the policy sets none. A policy
    that does not parse or validate is a `Fail` naming it."""
    root = checkout_root(str(workspace))
    if not root:
        return [], ""
    try:
        data, where = LOOP_CONFIG.load_gatekeeper(root)
    except LOOP_CONFIG.ConfigError as e:
        raise Fail(f"land.needs: {e}") from None
    data, target = LOOP_CONFIG.target_policy(data, LOOP_CONFIG.default_base(Path(root)))
    where = f"{where} (branches.{target})" if target else where
    land = data.get("land") if isinstance(data.get("land"), dict) else {}
    return parse_needs(list(land.get("needs") or []), f"{where}'s land.needs"), where


def place_by_needs(og: Omnigent, args: argparse.Namespace) -> None:
    """A repo declares what a step needs (`land.needs`, or `--needs`), never where: the session goes to a host whose
    Omnigent capabilities offer it (#3133, #4040). Only for a session that may land: a lead, whose needs are the repo's
    `land.needs` (read from the base, `policy_needs`), or a session given `--needs`; any other child (a verifier, a
    worker) starts where it would without the policy (#4778), and nothing needed leaves the start as it was. A cloud
    agent needs its cloud route (`LOOP_CLOUD_KIND`, default `claude-cloud`, which offers CLOUD_OFFERS) to offer them. A named host (`--host`) must offer them, whatever its placement. Without one a host
    session stays on this host when it offers them, else goes (a lead only, since a child runs on its parent's runner)
    to the host automatic placement may pick (`host_unfit`: online, not `placement: manual`, no `orchestration`
    capability, offering every need) with the most `memory_available_mb`. A `Fail` before any session exists names
    the needs, where they were read, and why each host was passed over. The needs are kept as `args.host_needs`."""
    args.host_needs = []
    if args.cmd not in ("run", "start"):
        return
    given = flag_needs(args)
    # a remote-only absolute path (a macOS checkout named from Linux) is no directory here: judge by this cwd
    workspace = (
        args.workspace
        if args.workspace and args.workspace.is_absolute() and args.workspace.is_dir()
        else Path.cwd()
    )
    lead = bool(args.role) and Path(args.role).stem == "lead"
    if not (given or lead):
        return
    if given:
        needs, source = parse_needs(given, "--needs"), "--needs"
    else:
        needs, where = policy_needs(workspace)
        source = f"land.needs in {where}"
    args.host_needs = needs
    if not needs:
        return
    asked = ", ".join(needs)
    if is_cloud_harness(og.harness(args.agent), _known_cloud_pools(str(workspace))):
        route = os.environ.get("LOOP_CLOUD_KIND", "").strip() or CLOUD_ROUTE
        offers = CLOUD_OFFERS if route == CLOUD_ROUTE else ()
        if missing := [n for n in needs if n not in offers]:
            raise Fail(
                f"{args.agent} runs in the cloud route {route}, which offers"
                f" {', '.join(offers) or 'nothing known'} and lacks {', '.join(missing)} ({source}): start it on a"
                " host that offers them (a host session, --top-level --host <name>)"
            )
        return
    rows = host_records(og)
    offering = sorted(r["name"] for r in rows if not lacks(r, needs))
    if args.host:
        chosen = og.host(args.host)
        row = next((r for r in rows if r["host_id"] == chosen), None)
        if missing := (lacks(row, needs) if row else needs):
            raise Fail(
                f"--host {args.host} lacks {', '.join(missing)} ({source}); hosts offering {asked}:"
                f" {', '.join(offering) or 'none'}"
            )
        return
    here = next((r for r in rows if r["host_id"] == og.host_id), None)
    # a child runs on its parent's runner, so this host offering the needs is enough; a lead (--top-level) without
    # --host is placed as automatic placement places it, so a manual, orchestration or offline host here passes
    if here and not (host_unfit(here, needs) if args.top_level else lacks(here, needs)):
        return
    why = {r["name"]: host_unfit(r, needs) for r in rows}
    fit = [r for r in rows if not why[r["name"]]]
    if not fit:
        passed = "; ".join(f"{n}: {w}" for n, w in why.items()) or "Omnigent lists no host"
        raise Fail(f"no host automatic placement may pick offers {asked} ({source}): {passed}")
    if not args.top_level:
        raise Fail(
            f"this host lacks {asked} ({source}), and a child runs on its parent's runner: start it with"
            f" --top-level --host <name>; hosts offering it: {', '.join(sorted(r['name'] for r in fit))}"
        )
    best = max(fit, key=lambda r: float(r.get("memory_available_mb") or 0))
    print(f"placed on host {best['name']}: it offers {asked} ({source})", file=sys.stderr)
    args.host = best["name"]


def cloud_default_host(og: Omnigent, needs: list[str]) -> str:
    """The host a cloud caller's `start` without `--host` uses: the one automatic placement may pick
    (`host_unfit`, offering `needs`) with the most `memory_available_mb`, never the bridge's own host, which says
    nothing about where heavy work should run. None is a `Fail` naming why each host was passed over."""
    rows, why = host_records(og), {}
    for row in rows:
        unfit = host_unfit(row, needs)
        why[row["name"]] = (
            (unfit or "the bridge's own host") if row["host_id"] == og.host_id else unfit
        )
    rows = [r for r in rows if not why[r["name"]]]
    if not rows:
        passed = "; ".join(f"{n}: {w}" for n, w in why.items()) or "Omnigent lists no host"
        raise Fail(
            "start in a cloud session without --host: no host automatic placement may pick"
            + (f" offers {', '.join(needs)}" if needs else "")
            + f" ({passed}); pass --host <name>"
        )
    return str(max(rows, key=lambda r: float(r.get("memory_available_mb") or 0))["name"])


# --- Host rows, `match-hosts` and gate placement, which moved here from the gatekeeper (#4680, its matcher fleet and
# matching with #4683): where a run goes is scheduling, not gating. The gatekeeper reads no host rows: its `land.needs`
# checks only the environment it runs in.

# host rows supplied as a file ({"hosts": [...]}, as `hosts --json` prints them), by a test or by a caller that already
# holds them: running with Omnigent without asking it
HOSTS_JSON_VAR = "LOOP_HOSTS_JSON"
# the Omnigent server a run talks to; set, or ~/.omnigent/config.yaml present, the run is with Omnigent
OMNIGENT_SERVER_VAR = "OMNIGENT_SERVER"
OMNIGENT_HOSTS = "Omnigent /v1/hosts"


def omnigent_config() -> Path:
    """Omnigent's client config, ~/.omnigent/config.yaml: present, this machine runs with Omnigent."""
    return Path.home() / ".omnigent" / "config.yaml"


def host_rows() -> list[dict[str, Any]] | None:
    """The Omnigent host rows (name, status, capabilities, placement, max_load) when running with Omnigent, None when
    standalone: from the file `LOOP_HOSTS_JSON` names, else, where `OMNIGENT_SERVER` is set or
    ~/.omnigent/config.yaml exists, from Omnigent's `GET /v1/hosts` (host_records). Refused (the gatekeeper's
    Refused), naming where, when they can't be read or a row is off its form, since what a step needs of its host
    fails closed."""
    gk = gatekeeper_module("host rows")
    supplied = os.environ.get(HOSTS_JSON_VAR, "").strip()
    if supplied:
        where = f"{HOSTS_JSON_VAR}={supplied}"
        try:
            data = json.loads(Path(supplied).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise gk.Refused(f"{where}: the host rows can't be read ({exc})") from None
    else:
        server = os.environ.get(OMNIGENT_SERVER_VAR, "").strip()
        if not (server or omnigent_config().is_file()):
            return None
        where = OMNIGENT_HOSTS
        try:
            records = host_records(Omnigent(server) if server else Omnigent())
        except (Fail, OSError, KeyError, TypeError, ValueError) as exc:
            said = " ".join(str(exc).split()) or type(exc).__name__
            raise gk.Refused(f"{where} can't be read: {said}") from None
        data = {"hosts": [{k: row.get(k) for k in HOST_FIELDS} for row in records]}
    hosts = data.get("hosts") if isinstance(data, dict) else None
    if not isinstance(hosts, list):
        raise gk.Refused(f'{where}: the host rows are no {{"hosts": [...]}}')
    rows: list[dict[str, Any]] = []
    for row in hosts:
        if not (isinstance(row, dict) and isinstance(row.get("name"), str) and row["name"]):
            raise gk.Refused(f"{where}: a host row has no name: {row!r}")
        name = row["name"]
        # missing (an older server): auto, no capabilities, no load limit; present but off its form: refused, never
        # read as another value, since a typo there would place work where the host's owner said not to
        placement = row.get("placement")
        if placement is None:
            placement = "auto"
        elif not (isinstance(placement, str) and placement in PLACEMENTS):
            raise gk.Refused(
                f"{where}: host {name}'s placement is {placement!r}, not one of {', '.join(PLACEMENTS)}"
            )
        caps = row.get("capabilities")
        if caps is None:
            caps = []
        elif not isinstance(caps, list):
            raise gk.Refused(
                f"{where}: host {name}'s capabilities are no list of capabilities: {caps!r}"
            )
        limit = row.get("max_load")
        if limit is not None and (
            type(limit) not in (int, float) or not math.isfinite(limit) or limit <= 0
        ):
            raise gk.Refused(f"{where}: host {name}'s max_load is {limit!r}, not a positive number")
        rows.append(
            {
                "name": name,
                "status": row.get("status"),
                "capabilities": gk.parse_tags(caps, f"{where} (host {name})", noun="capability"),
                "placement": placement,
                "max_load": limit,
            }
        )
    return rows


def row_environment(gk: Any, row: dict[str, Any], local: bool) -> Any:
    """A host row's environment (the gatekeeper's Environment): its capabilities, and the platform's `os:` tag for the
    host running here; picked automatically only online, not `placement: manual` and not an orchestration host."""
    own = [gk.platform_tag()] if local else []
    caps = row["capabilities"]
    automatic = (
        row["status"] == "online" and row["placement"] != "manual" and ORCHESTRATION not in caps
    )
    return gk.Environment(
        row["name"], "host", [*own, *(c for c in caps if c not in own)], OMNIGENT_HOSTS, automatic
    )


def fleet(gk: Any, host: dict[str, Any], rows: list[dict[str, Any]] | None) -> list[Any]:
    """Every environment a step may go to: with Omnigent (`rows`) each host row in its order, without it this host
    (outside a cloud session), then the cloud routes (`claude-cloud`, and `LOOP_CLOUD_KIND`'s)."""
    if rows is not None:
        here = None if gk.in_cloud() else gk.local_host_name(host)
        hosts = [row_environment(gk, row, row["name"] == here) for row in rows]
    else:
        hosts = [] if gk.in_cloud() else [gk.standalone_environment(host)]
    kinds = list(dict.fromkeys((gk.DEFAULT_CLOUD_KIND, gk.cloud_kind())))
    return [*hosts, *(gk.cloud_environment(kind) for kind in kinds)]


def matching(envs: list[Any], needs: list[str]) -> list[Any]:
    """The environments a match may pick unasked (`automatic`) whose offers hold every need."""
    return [env for env in envs if env.automatic and all(tag in env.offers for tag in needs)]


def print_host_rows() -> int:
    """`host-rows`: host_rows as `{"hosts": [...]}`, `{"hosts": null}` when standalone; exit 1 with the refusal on
    stderr when they can't be read."""
    try:
        rows = host_rows()
    except Fail as exc:
        print(exc, file=sys.stderr)
        return 1
    except Exception as exc:  # the gatekeeper's Refused, whose class is the loaded module's
        if type(exc).__name__ not in ("Refused", "WrapperRefused"):
            raise
        print(exc, file=sys.stderr)
        return 1
    print(json.dumps({"hosts": rows}))
    return 0


def match_hosts(repo: str | None, needs: list[str] | None, as_json: bool) -> int:
    """`match-hosts`: the environments a match may pick (fleet, matching) whose capabilities hold every need (the
    explicit `needs`, else the policy's `land.needs`), one name a line or as JSON; read-only, exit 1 where none
    matches or the needs, policy, host file or host rows are invalid."""
    gk = gatekeeper_module("match-hosts")
    try:
        repo = (repo or gk.repo_slug() or "").lower() or None
        if needs is None:
            needs = gk.settings(gk.project()[1]).get("land", {}).get("needs", [])
        else:
            needs = gk.parse_tags(
                [t for item in needs for t in re.split(r"[\s,]+", item) if t], "--needs"
            )
        found = matching(fleet(gk, gk.machine_host(), host_rows()), needs)
    except gk.Refused as exc:
        print(exc, file=sys.stderr)
        return 1
    if as_json:
        print(
            json.dumps(
                {
                    "repo": repo,
                    "needs": needs,
                    "matches": [
                        {"name": e.name, "kind": e.kind, "offers": e.offers} for e in found
                    ],
                }
            )
        )
    else:
        for env in found:
            print(env.name)
    if not found:
        print(
            f"match-hosts: no environment offers {', '.join(needs)}{f' for {repo}' if repo else ''}",
            file=sys.stderr,
        )
    return 0 if found else 1


def own_script() -> Path:
    """This script, which placed_gate runs as a command for its own `gate-host` and `gate-run`."""
    return Path(__file__).resolve()


def placed_gate(words: list[str]) -> int | None:
    """`place-gate -- <command>`: where a gate run goes among the Omnigent hosts, asked of this script's own
    `gate-host` (the chooser `start` uses: `host_capacity`, with the slot state of each host), which picks by each
    host's capabilities, never a `placement: manual` or an orchestration host. Another host's pick runs `words` there
    (`gate-run`), which reads and writes its record as a local run does, and its exit code is returned; None runs the
    gate here, saying why (no host readable, the dispatch failing) in one line, as `local-ci --place` said it before
    it moved here (#4680)."""
    stay = "local-ci: gate stays here"
    chooser = [sys.executable, str(own_script()), "gate-host"]
    try:
        out = subprocess.run(chooser, capture_output=True, text=True, check=True, timeout=120)
        line = (out.stdout.strip().splitlines() or [""])[0]
    except (OSError, subprocess.SubprocessError) as e:
        print(f"{stay}: the host chooser failed: {e}", file=sys.stderr)
        return None
    found = re.fullmatch(r"PICK (\S+) (here|far)", line)
    if not found:
        print(f"{stay}: {line.removeprefix('STAY ') or 'no host chosen'}", file=sys.stderr)
        return None
    if found[2] == "here":
        print(f"local-ci: gate placed on {found[1]}, this host", file=sys.stderr)
        return None
    print(f"local-ci: gate placed on {found[1]}", file=sys.stderr)
    root = Path(checkout_root(os.getcwd()) or os.getcwd())
    run = [
        sys.executable,
        str(own_script()),
        "gate-run",
        "--host",
        found[1],
        "--checkout",
        str(root),
        "--",
        *words,
    ]
    code = subprocess.run(run, cwd=root, check=False).returncode
    if code == CLOUD_RUN_FAILED:
        print(f"{stay}: the run on {found[1]} gave no result", file=sys.stderr)
        return None
    return code


def place_gate(words: list[str]) -> int:
    """`place-gate -- <command>`: the command on the host placed_gate picks, else here, with its exit code (a lead
    passes the gatekeeper's `approvals.py local-ci --record`, which takes this host's gate slot when it stays here)."""
    if words[:1] == ["--"]:
        words = words[1:]
    if not words:
        print("place-gate needs -- COMMAND", file=sys.stderr)
        return 2
    code = placed_gate(words)
    if code is not None:
        return code
    try:
        return subprocess.run(words, check=False).returncode
    except OSError as e:
        print(f"place-gate: {words[0]} can't run: {e}", file=sys.stderr)
        return 127


def print_hosts(server: str, as_json: bool) -> int:
    """`hosts`: every Omnigent host's generic metadata (HOST_FIELDS of its `host_record`), as `{"hosts": [...]}`
    with `as_json`, else one line a host; exit 1 with one line on stderr when the server can't be read."""
    try:
        rows = host_records(Omnigent(server) if server else Omnigent())
    except (Fail, OSError, KeyError, TypeError, ValueError) as e:
        said = " ".join(str(e).split()) or type(e).__name__
        print(f"hosts: Omnigent's hosts can't be read: {said}", file=sys.stderr)
        return 1
    hosts = [{k: row.get(k) for k in HOST_FIELDS} for row in rows]
    if as_json:
        print(json.dumps({"hosts": hosts}))
        return 0
    for h in hosts:
        limit = "" if h["max_load"] is None else f" max_load {h['max_load']:g}"
        caps = ", ".join(h["capabilities"]) or "no capabilities"
        print(
            f"{h['name']} ({h['host_id']}): {h['status']}, placement {h['placement']}, {caps}{limit}"
        )
    return 0


def lean_args(
    workspace: str, role: str, og: Omnigent | None = None, host_id: str | None = None
) -> list[str]:
    """The launch args of a lean Claude ``role`` child (its role file's ``tools``), plus what the project's
    ``agents.<role>.tools`` (the loop config) names beyond them, comma-separated: a tool, or an MCP
    server configured for the checkout
    (the user's, the project's ``.mcp.json`` or the checkout's local one), which goes in its own
    ``--mcp-config`` beside Omnigent's. ``full`` there is no args: every configured tool and server."""
    base = role_fields(role)["tools"]
    name = Path(role).stem
    tools, _ = resolve(agent_config(workspace, og, host_id), name, dict)["tools"]
    named = str(tools or "")
    if named == "full":
        return []
    root = checkout_root(workspace)
    user = read_json(Path.home() / ".claude.json")
    local = (user.get("projects") or {}).get(root) or {} if root else {}
    known = {
        **(user.get("mcpServers") or {}),
        **(read_json(Path(root) / ".mcp.json").get("mcpServers") or {} if root else {}),
        **(local.get("mcpServers") or {}),
    }
    extra = [e.strip() for e in named.split(",") if e.strip()]
    servers = {e: known[e] for e in extra if e in known}
    tools = list(
        dict.fromkeys([t.strip() for t in base.split(",")] + [e for e in extra if e not in servers])
    )
    args = ["--strict-mcp-config", "--tools", ",".join(tools)]
    return args + (["--mcp-config", json.dumps({"mcpServers": servers})] if servers else [])


def autocompact_args(
    workspace: str, og: Omnigent | None = None, host_id: str | None = None, role: str = "lead"
) -> list[str]:
    """``--autocompact <size>`` for a Claude session of ``role`` (a lead's, a worker's, a verifier's; ``""`` for one
    with no role, which reads the top level) when the loop config's ``agents.<role>.autocompact`` (or
    ``agents.autocompact``) names a size, so
    the session compacts there instead of at the user's window; else none. A size Claude Code refuses fails here, since the CLI would exit before the lead
    starts. ``CLAUDE_CODE_AUTO_COMPACT_WINDOW`` in the user's Claude settings outranks the flag, so
    its presence is reported: set that window as ``autoCompactWindow``. This process's own
    environment is not read, since the lead's comes from the Omnigent runner, not from its caller."""
    size, source = resolve(agent_config(workspace, og, host_id), role, dict)["autocompact"]
    if not size:
        return []
    size = str(size)
    # Claude Code's spellings: 150000, 150k, 0.15M, and a bare number up to 1000 as thousands
    found = re.fullmatch(r"(\d+(?:\.\d+)?)([kKmM]?)", size)
    number = float(found[1]) if found else 0.0
    unit = found[2].lower() if found else ""
    tokens = number * (1e6 if unit == "m" else 1000 if unit == "k" or number <= 1000 else 1)
    if not 100_000 <= tokens <= 1_000_000:
        raise Fail(
            f"{source}: {role or 'the'} autocompact: {size} is not a size from 100k to 1M, like 150k"
        )
    user = read_json(Path.home() / ".claude" / "settings.json").get("env") or {}
    if window := user.get(COMPACT_ENV):
        print(
            f"{COMPACT_ENV}={window} outranks --autocompact {size}: the session keeps that window;"
            " set it as the autoCompactWindow setting instead",
            file=sys.stderr,
        )
    return ["--autocompact", size]


SIZES = ("XS", "S", "M", "L", "XL")


ROLES = ("lead", "worker", "verifier", "helper")
RISKS = ("low", "medium", "high", "critical")
# the agent each concrete harness of loop.yml starts
HARNESS_AGENTS = {
    "claude": "claude",
    "claude-cloud": "claude-cloud",
    "codex": "codex",
    "agy": "antigravity-native-ui",
    "agy-cloud": "agy-cloud",
}


def _load_loop_config() -> Any:
    """``loop_config.py`` beside this file, the one resolver of the loop's operational config, loaded by path under a
    name of this module's, as ``claude_environments.py`` is."""
    path = Path(__file__).resolve().with_name("loop_config.py")
    spec = importlib.util.spec_from_file_location(f"{__name__}_loop_config", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


LOOP_CONFIG = _load_loop_config()
_CONFIGS: dict[
    tuple, Any
] = {}  # each config read, by workspace, host, setup flag and the local files' mtimes
# the --setup flag of this run (start, run, claude-cloud-run): a setup file in place of ~/.agents/loop.yml, set once
# by main before any config is read, so every read of this process (the start's, its create body's) takes it
SETUP_FLAG: list[str] = [""]


def agent_config(workspace: str, og: Omnigent | None = None, host_id: str | None = None) -> Any:
    """The loop config (``loop_config.load_config``) for ``workspace``'s checkout: the setup's files here (``--setup``'s
    file, ``SETUP_FLAG``, in place of ~/.agents/loop.yml), the repo's
    ``.agents/loop.yml`` and ``.agents/loop.local.yml`` on the host a session will run on (as each config file is read), a
    linked worktree's main checkout's ``.agents/loop.local.yml`` below its own (#4991). A file
    that does not parse or validate is a ``Fail`` naming it, never no setting."""
    far = bool(og and host_id and host_id != og.host_id)
    root = workspace if far else checkout_root(workspace)
    setup = SETUP_FLAG[0]
    paths = [*LOOP_CONFIG.watched_files(), *([Path(setup)] if setup else []), *(
        [Path(root) / LOOP_CONFIG.SETUP_FILE, Path(root) / LOOP_CONFIG.LOCAL_FILE] if root and not far else []
    )]  # fmt: skip
    main = LOOP_CONFIG.main_checkout(Path(root)) if root and not far else None
    paths += [main / LOOP_CONFIG.LOCAL_FILE] if main else []
    stamps = tuple(p.stat().st_mtime_ns if p.exists() else 0 for p in paths)
    key = (workspace, host_id if far else "", setup, stamps)
    if key not in _CONFIGS:
        if far and og:
            read = lambda rel: og.loop_text(workspace, host_id, rel) or None
        else:  # the file, else its committed text (a launch dir has no working files), as each config file is read
            read = lambda rel: (
                (Path(root) / rel).read_text()
                if (Path(root) / rel).is_file()
                else committed(Path(root), launched, rel)
            )
            launched = (
                LAUNCH_REF
                if git_out(Path(root), "rev-parse", "--verify", "-q", LAUNCH_REF)
                else "HEAD"
            )
        try:
            _CONFIGS[key] = LOOP_CONFIG.load_config(
                root or None,
                setup=setup or None,
                read=read,
                main=og.main_local(workspace, host_id) if far and og and host_id else None,
            )
        except LOOP_CONFIG.ConfigError as e:
            raise Fail(f"loop config: {e}") from None
    return _CONFIGS[key]


def harness_configs(
    workspace: str, og: Omnigent, host_id: str | None, caller: str = ""
) -> list[Any]:
    """The configs whose `harnesses:` must each allow a session of ``workspace`` on ``host_id``, the first giving the
    verifier candidates' order. The calling checkout's must allow it too where the workspace may not hold its list:
    ``caller`` (``claude-cloud-run``'s, whose launch dir has a copy), else this directory's for another host. A
    workspace with no list of its own then follows the calling one alone."""
    config = agent_config(workspace, og, host_id)
    if not caller and (not host_id or host_id == og.host_id):
        return [config]
    here = agent_config(caller or os.getcwd())
    return [config, here] if LOOP_CONFIG.has_project_list(config) else [here]


def harness_refusal(configs: list[Any], harness: str) -> str:
    """The first of ``harness_configs``' refusals of ``harness``, naming the file that refused; '' when all allow it."""
    refusals = (LOOP_CONFIG.harness_refusal(config, harness) for config in configs)
    return str(next(filter(None, refusals), ""))


def resolve(
    config: Any,
    role: str,
    job: Callable[[], dict[str, str | None]],
    flags: dict[str, str | None] | None = None,
) -> dict[str, tuple[Any, str]]:
    """``loop_config.resolve``: each attribute of ``role`` as (value, source), source ``flag``, a layer's name, or
    ``harness`` (nothing set: the harness's own config decides)."""
    return dict(LOOP_CONFIG.resolve(config, role, job, flags))


def _pool_can_run(
    og: Omnigent,
    pool: CloudPool,
    *,
    host_only: bool = False,
    model: str | None = None,
    now: float | None = None,
) -> str:
    """Whether `pool` can run right now: empty string if runnable, else skip reason."""
    if host_only:
        return "cloud.worker: none"
    unavail = harness_unavailable(pool.name, model or pool.model, now)
    if unavail is not None:
        return format_unavailable(unavail)
    return cloud_pool_gap(og, pool)


def _take_pool_settings(args: argparse.Namespace, pool: CloudPool) -> str:
    """Give a start the model and effort of the pool it moved to, since another pool's ids don't run there; returns
    the words naming each explicit one this drops, '' when none."""
    dropped = [
        f"{flag} {given}"
        for flag, given, own in (
            ("--model", args.model, pool.model),
            ("--effort", args.effort, pool.effort),
        )
        if given and given != own
    ]
    args.model, args.effort = pool.model, pool.effort
    args.verifier_pick = (pool.model, pool.effort, pool.source or "cloud.pools")
    return f"; dropped {', '.join(dropped)}" if dropped else ""


def configured_agent(og: Omnigent, args: argparse.Namespace) -> str:
    """The agent a start's ``--harness`` (provenance ``flag``, beating the positional agent) or ``auto`` names: the one
    the loop config's ``agents.<role>.harness`` runs (#3039), for the start's role (a lead's with ``--top-level``),
    resolved as its model is, a ``by_size`` or ``by_risk`` entry included. When `cloud.pools` is configured and no
    explicit `--harness` flag was passed, queries active cloud sessions and picks the least-loaded eligible pool under
    its soft-cap. None set is a ``Fail``: name the agent."""
    role = Path(args.role).stem if args.role else "lead" if args.top_level else ""
    host_id = og.host(args.host) if args.host else None
    workspace = str(args.workspace or os.getcwd())
    local = not host_id or host_id == og.host_id
    brief = text_or_file(args.brief)[0]
    config = agent_config(workspace, og, host_id)
    pools = configured_cloud_pools(config)
    flag_harness = getattr(args, "harness", None)
    if flag_harness:
        matched_pool = next(
            (p for p in pools if flag_harness in (p.name, p.agent, p.harness_id)), None
        )
        if matched_pool is not None:
            configs = harness_configs(workspace, og, host_id)
            selection = select_cloud_pool(
                pools,
                {},
                role=role,
                explicit=matched_pool.name,
                refusal=lambda p: harness_refusal(configs, p.harness_id),
            )
            agent = alias(selection.pool.agent)
            if not args.model and selection.pool.model:
                args.model = selection.pool.model
            if not args.effort and selection.pool.effort:
                args.effort = selection.pool.effort
            print(f"agent: {agent} (harness {selection.pool.name}, from flag)", file=sys.stderr)
            return agent
    got = resolve(
        config,
        role,
        lambda: job_attributes(role, brief, workspace, local, args.pr),
        {"harness": flag_harness},
    )
    harness, source = got["harness"]
    if (
        not flag_harness
        and pools
        and (not harness or any(harness in (p.name, p.agent) for p in pools))
    ):
        configs = harness_configs(workspace, og, host_id)
        cloud_worker_val, _ = config.value("cloud", "worker")
        host_only = str(cloud_worker_val or "").strip().lower() == "none"
        counts = active_cloud_counts(og, pools)
        selection = select_cloud_pool(
            pools,
            counts,
            role=role,
            preferred=harness or None,
            refusal=lambda p: harness_refusal(configs, p.harness_id),
            can_run=lambda p: _pool_can_run(
                og, p, host_only=host_only, model=args.model if p.name == harness else p.model
            ),
            model=args.model,
        )
        agent = alias(selection.pool.agent)
        dropped = ""
        if selection.pool.name != harness:
            dropped = _take_pool_settings(args, selection.pool)
        print(
            f"cloud pool: {selection.reason}{dropped}\n"
            f"agent: {agent} (pool {selection.pool.name}, from {selection.pool.source or source})",
            file=sys.stderr,
        )
        return agent
    if not harness:
        raise Fail(
            f"auto: the loop config sets no agents.{role or '<role>'}.harness (nor agents.harness): name the agent"
        )
    agent = alias(HARNESS_AGENTS.get(harness, harness))
    print(f"agent: {agent} (harness {harness}, from {source})", file=sys.stderr)
    return agent


def balanced_positional_agent(og: Omnigent, args: argparse.Namespace) -> str:
    """For a positional cloud agent (no `--harness`, not `auto`) when `cloud.pools` is configured: keep the requested
    pool while it is under its `soft_cap`, and automatically spill over to the least-loaded eligible under-cap pool
    once the requested pool reaches or exceeds its `soft_cap`."""
    host_id = og.host(args.host) if args.host else None
    workspace = str(args.workspace or os.getcwd())
    config = agent_config(workspace, og, host_id)
    pools = configured_cloud_pools(config)
    if not pools:
        return args.agent
    matched = next((p for p in pools if args.agent in (p.name, p.agent, p.harness_id)), None)
    if matched is None:
        return args.agent
    role = Path(args.role).stem if args.role else "lead" if args.top_level else ""
    configs = harness_configs(workspace, og, host_id)
    cloud_worker_val, _ = config.value("cloud", "worker")
    host_only = str(cloud_worker_val or "").strip().lower() == "none"
    counts = active_cloud_counts(og, pools)
    selection = select_cloud_pool(
        pools,
        counts,
        role=role,
        preferred=matched.name,
        spillover_only=True,
        refusal=lambda p: harness_refusal(configs, p.harness_id),
        can_run=lambda p: _pool_can_run(
            og, p, host_only=host_only, model=args.model if p.name == matched.name else p.model
        ),
        model=args.model,
    )
    chosen_agent = alias(selection.pool.agent)
    if selection.pool.name != matched.name:
        dropped = _take_pool_settings(args, selection.pool)
        print(f"cloud pool: {selection.reason}{dropped}", file=sys.stderr)
    return chosen_agent


def helper_flags(helper: dict[str, tuple[Any, str]]) -> list[str]:
    """`--model` and `--effort` for the keys the helper entry sets, none for a key it leaves to the harness. No
    `--autocompact`: the helper is a single-turn `claude -p` call (or a `run`'s flags, whose session takes its own
    through `autocompact_args`), which never grows to a compaction window."""
    return [
        x for key in ("model", "effort") if helper[key][0] for x in (f"--{key}", helper[key][0])
    ]


def brief_issue_labels(brief: str, workspace: str, local: bool) -> list[str]:
    """The label names of the issues `brief` names (`#N` or an issue URL); one that can't be read says nothing."""
    names: list[str] = []
    refs = re.findall(r"github\.com/([\w.-]+/[\w.-]+)/issues/(\d+)|(?<![\w/])#(\d+)", brief)
    for repo, number, bare in dict.fromkeys(refs):
        try:
            slug = repo or repo_slug(Path(workspace) if local and workspace else None)
            names += gh(
                "api", f"repos/{slug}/issues/{number or bare}", "--jq", ".labels[].name"
            ).splitlines()
        except Fail as e:
            print(
                f"issue {number or bare} unread, so it says nothing of the job: {e}",
                file=sys.stderr,
            )
    return names


def job_attributes(
    role: str, brief: str, workspace: str, local: bool, pr: int | None
) -> dict[str, str | None]:
    """What a `by_<key>` entry matches on: a lead's `size` (the largest size label on the issues its brief names), a
    worker's `risk` (the highest risk label on them) and a verifier's `risk` (`check rerun`'s rating of its PR, so a
    PR the gate rates high never gets the low entry). None where nothing says, which matches no entry."""
    if role == "verifier":
        folder = installed("gatekeeper")
        if folder is None or not pr or not local:
            return {"risk": None}
        # `check rerun` rates the PR in the workspace's own repository and writes nothing (`check merge` flags it)
        cmd = [
            "uv",
            "run",
            "-q",
            "--script",
            str(folder / "gatekeeper.py"),
            "check",
            "rerun",
            str(pr),
        ]
        try:
            done = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                stdin=subprocess.DEVNULL,
                timeout=120,
                check=False,
                cwd=checkout_root(workspace) or workspace,
            )
        except (OSError, subprocess.TimeoutExpired):
            return {"risk": None}
        found = re.search(
            rf"^PR #{pr}: rerun: .*\(rated ({'|'.join(RISKS)})\)", done.stdout, re.MULTILINE
        )
        return {"risk": found[1] if found else None}
    if role not in ("lead", "worker"):
        return {}
    names = brief_issue_labels(brief, workspace, local)
    if role == "lead":
        sizes = [n[5:] for n in names if n[5:] in SIZES and n.startswith("size:")]
        return {"size": max(sizes, key=SIZES.index) if sizes else None}
    risks = [n[5:] for n in names if n[5:] in RISKS and n.startswith("risk:")]
    return {"risk": max(risks, key=RISKS.index) if risks else None}


def project_name() -> str:
    return os.environ.get("OMNIGENT_PROJECT") or repo_name()


def loose(name: str) -> str:
    """``name`` without case, spaces or punctuation; letters and digits in any script stay."""
    return "".join(c for c in name.casefold() if c.isalnum())


def parent_id() -> str:
    """The runner's primary session (the lead, also when a child runs this), else empty."""
    return os.environ.get("OMNIGENT_RUNNER_PRIMARY_SESSION_ID", "")


def heavy_lock() -> str:
    """The lock a lead's children on this host share around each heavy step, so a lead running
    two workers holds one heavy slot, not two (the host's slot counts every caller): the caller's
    ``LOOP_HEAVY_LOCK`` when set, else one per runner's primary session (the lead, in its children
    and theirs too) beside the host's gate slots (``gate.<n>.lock``), since one lead starts children
    from several worktrees; ``""`` outside a session. A session gets no environment from its starter, so the
    path goes atop the brief, as ``AGENT_SIGNATURE`` does."""
    if path := os.environ.get("LOOP_HEAVY_LOCK"):
        return path
    if not (sid := parent_id() or own_id()):
        return ""
    cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / LOOP
    cache.mkdir(parents=True, exist_ok=True)
    return str(cache / f"heavy-{sid}.lock")


def tokens_text(n: int) -> str:
    """``n`` tokens, rough: ``2.5M``, ``86k``."""
    return f"{n / 1e6:.1f}M" if n >= 100_000 else f"{n / 1e3:.0f}k"


def outage(e: Fail) -> bool:
    """Whether ``e`` is the server being down (an HTTP 5xx answer, or no answer at all) rather than a
    refusal of one request (#3254)."""
    if e.status is not None:
        return e.status >= 500
    return isinstance(e.__cause__, (OSError, http.client.HTTPException))


def usage_lines(og: Omnigent, sids: list[str]) -> list[str]:
    """``usage``'s lines: one per session of ``sids``, read from its record, whose
    ``usage_by_model`` and ``total_cost_usd`` already total its whole spawn tree (its children,
    archived ones included), then the PR body's ``Tokens spent:`` line. So a lead names only
    itself and the top-level sessions it started (a verifier on another host, a cloud worker),
    which are trees of their own; a named session inside another named one's tree is skipped, not
    counted twice. Tokens count every class, cache reads included. A session with no usage
    recorded (a cloud session Omnigent can't count) or not read is ``uncounted`` and adds
    nothing to the total."""
    named = list(dict.fromkeys(sids))
    lines, tokens, cost, uncounted, counted = [], 0, 0.0, [], 0
    for sid in named:
        try:
            info = og.info(sid, usage=True)
        except Fail as e:
            if outage(
                e
            ):  # the server is down, not the session unread: a 0k would pass a budget check
                raise
            lines.append(f"{sid}: uncounted (not read: {e})")
            uncounted.append(sid)
            continue
        root = info.get("root_conversation_id") or sid
        title = f" {info['title']}" if info.get("title") else ""
        if root != sid and root in named:
            lines.append(f"{sid}{title}: in {root}'s tree, counted there")
            continue
        models = (info.get("usage_by_model") or {}).values()
        n = sum(int(m.get("total_tokens") or 0) for m in models)
        usd = float(info.get("total_cost_usd") or sum(m.get("total_cost_usd") or 0 for m in models))
        if not (n or usd):
            lines.append(f"{sid}{title}: uncounted (no usage recorded)")
            uncounted.append(sid)
            continue
        tokens, cost, counted = tokens + n, cost + usd, counted + 1
        lines.append(f"{sid}{title}: {tokens_text(n)} tokens, ${usd:.2f}")
    not_counted = f"; uncounted: {', '.join(uncounted)}" if uncounted else ""
    trees = f"{counted} session tree{'s' * (counted != 1)}"
    lines.append(f"Tokens spent: {tokens_text(tokens)}, ${cost:.2f} ({trees}{not_counted})")
    return lines


def cold_start_line(og: Omnigent, sid: str) -> str:
    """``cold start: <n|unknown> s to first turn``: the seconds from the session's ``created_at``
    (its record's, set by the create call) to the ``created_at`` of its first assistant item (a
    message of the assistant, or a tool call it made), read from the oldest items, so a long
    session still times its first turn. ``unknown``, never 0, when the API lacks either time or
    the item (a session with no turn yet)."""
    try:
        made = float(og.info(sid).get("created_at") or 0)
        first = next(
            (
                float(i.get("created_at") or 0)
                for i in og.first_items(sid)
                if i.get("role") == "assistant" or i.get("type") == "function_call"
            ),
            0.0,
        )
    except (Fail, ValueError):
        made = first = 0.0
    seconds = f"{max(first - made, 0):.0f}" if made and first else "unknown"
    return f"cold start: {seconds} s to first turn"


def report_cold_start(og: Omnigent, sid: str, wait: float = 0.0) -> None:
    """Print ``cold_start_line`` on stderr (stdout is the id or the report path), after up to
    ``wait`` seconds for a numeric one."""
    end = time.monotonic() + wait
    while "unknown" in (line := cold_start_line(og, sid)) and time.monotonic() < end:
        time.sleep(min(POLL_SECONDS, 1.0))
    print(line, file=sys.stderr, flush=True)


def own_id() -> str:
    """The session this runs in: a child's own id, not its lead's. Codex names it in
    OMNIGENT_SESSION_ID, a Claude pane in OMNIGENT_TERMINAL_LAUNCH_SESSION_ID; else the primary."""
    env = os.environ
    return (
        env.get("OMNIGENT_SESSION_ID")
        or env.get("OMNIGENT_TERMINAL_LAUNCH_SESSION_ID")
        or parent_id()
    )


def starter_mode(og: Omnigent, cloud: bool = False) -> tuple[str, str]:
    """The ``--permission-mode`` the session this runs in was launched with, and where it came
    from: the fallback of a Claude child's start. ``("", "")`` outside Omnigent, for a starter that
    is not a Claude session, or one launched with no mode. With ``cloud`` it is a claude-cloud child's
    fallback: any starter's granted mode, mapped to what a cloud create takes, bypass to bypass and
    any other named mode to auto, so the child never gets more than its starter has."""
    if not (sid := own_id()):
        return "", ""
    try:
        info = og.info(sid)
    except Fail:
        return "", ""
    if cloud:
        if (named := granted_mode(info)) == UNNAMED_MODE:
            return "", ""
        return (BYPASS, sid) if named == BYPASS else ("auto", f"{sid}, which runs in {named}")
    args = [str(a) for a in info.get("terminal_launch_args") or []]
    if "claude" not in str(info.get("harness") or ""):
        return "", ""
    named = flag_value(args, "--permission-mode")
    return (named, sid) if named else ("", "")


def runner_log(info: dict) -> str:
    """Where the session's runner logs: one file per primary session, children included."""
    root = info.get("parent_session_id") or info.get("id") or "*"
    logs = sorted(RUNNER_LOGS.glob(f"runner-{root}-*.log"), key=lambda f: f.stat().st_mtime)
    return str(logs[-1]) if logs else str(RUNNER_LOGS / f"runner-{root}-*.log")


FROM_OPEN = "[Message from "
FROM_LINE = re.compile(r"\[Message from (?:session [0-9a-f-]+|[^\]\n]{1,64})\](?:\n|$)")


def prefixed(text: str, sender: str = "") -> str:
    """``text`` under the first line the web chat draws as a message row (``[Message from session <id>]``,
    else ``[Message from Supervisor]``); text that already opens with ``[Message from `` is left alone (#3001)."""
    if text.startswith(FROM_OPEN):
        return text
    return f"{FROM_OPEN}{f'session {sender}' if sender else 'Supervisor'}]\n{text}"


def unwrapped(text: str) -> str:
    """``text`` without its ``[Message from …]`` first line, stripped: what exact comparisons read."""
    text = text.strip()
    return text[m.end() :].strip() if (m := FROM_LINE.match(text)) else text


def text_of(item: dict) -> str:
    return "".join(c.get("text", "") for c in item.get("content") or [] if isinstance(c, dict))


def ended_on_monitor(info: dict, items: list[dict]) -> bool:
    """Whether a session Omnigent reports running ended its turn with only ``monitor`` background
    tasks live (the live updates a published Artifact arms, which keep a claude-native session
    reading ``running``): its last item a completed assistant reply that has stayed last for
    IDLE_GRACE_SECONDS, since a running turn persists its narration just before the tool call that
    follows it. Any other task, a shell, keeps it running. A tool call is persisted only once it
    returns, so a foreground one past the grace reads as ended too: only the readers a misread costs
    a nudge or a status line (``observe``, ``lead_status``) take this, never ``wait`` or ``reap``."""
    tasks = info.get("background_tasks") or []
    last = items[-1] if items else {}
    return (
        str(info.get("status")) in RUNNING
        and bool(tasks)
        and all(t.get("type") == "monitor" for t in tasks)
        and (last.get("type"), last.get("role"), last.get("status"))
        == ("message", "assistant", "completed")
        # ponytail: the server's clock against this host's; a skew past the grace misreads
        and time.time() - float(last.get("created_at") or 0) >= IDLE_GRACE_SECONDS
    )


def live_tasks(info: dict) -> list[dict]:
    """The background tasks of a session still running, a ``monitor`` (the live updates a
    published Artifact arms) apart: work whose result goes to the session when it ends."""
    return [
        t
        for t in info.get("background_tasks") or []
        if t.get("type") != "monitor" and t.get("status", "running") == "running"
    ]


def archived_note(og: Omnigent, sid: str, info: dict, exclude: Collection[str] = ()) -> str:
    """Why a relay to archived session ``sid`` goes nowhere: its state, the resume in place first
    (``relay --unarchive`` with its id, #3360), then where else its work continues, the live
    sub-agents it left (Omnigent records no successor session); a fresh run only after a failed resume."""
    if isinstance(exclude, str):  # a lone id, not its characters
        exclude = (exclude,)
    try:
        kids = og.children(sid)
    except Fail:
        kids = []
    kids = [k for k in kids if k != str(info.get("parent_session_id") or "") and k not in exclude]
    where = (
        f"its work also continues in sub-agents {', '.join(kids)}: relay there"
        if kids
        else "no sub-agent or successor session is recorded for it: only if that resume fails,"
        " start a fresh run, or relay to the session that started it"
    )
    tasks = live_tasks(info)
    work = (
        f"; {len(tasks)} background task(s) were still running when it was archived"
        if tasks
        else ""
    )
    return (
        f"session {sid} is archived (title {info.get('title') or '?'!r}, status"
        f" {info.get('status') or '?'}{work}); resume it in place with its history:"
        f" `omnigent_agent.py relay --unarchive {sid} <message>`; {where}"
    )


# Claude Code's reply to a Bash ``run_in_background`` call, in a cloud session's history (#959)
BACKGROUND_LAUNCH = re.compile(r"Command running in background with ID: ([A-Za-z0-9_-]+)")


def pending_runs(items: list[dict]) -> list[str]:
    """The task ids of the background runs a cloud session's idle turn waits on: each launched in
    its last turn (the items after the last user message), or launched earlier and named by its
    last assistant message. Omnigent's record shows none of a cloud session's tasks
    (``background_tasks`` stays null), so the history is the only place they show."""
    start = next(
        (
            n
            for n in range(len(items) - 1, -1, -1)
            if items[n].get("type") == "message" and items[n].get("role") == "user"
        ),
        -1,
    )
    said = last_said(items)
    runs: list[str] = []
    for n, item in enumerate(items):
        if item.get("type") != "function_call_output":
            continue
        for run in BACKGROUND_LAUNCH.findall(str(item.get("output") or "")):
            if run not in runs and (n > start or re.search(rf"\b{re.escape(run)}\b", said)):
                runs.append(run)
    return runs


def on_own_run(items: list[dict]) -> bool:
    """Whether a cloud session's last message is a ``STILL WORKING`` ending that names one of its
    own ``pending_runs``: no report yet, though ``cloud_reply`` reads a lead's ending line as one,
    since the run's result is still to come (#959)."""
    said = last_said(items)
    first = unprefixed(said).partition("\n")[0]
    return bool(
        (m := CLOUD_LEAD_ENDING.match(first))
        and m[1] == "STILL WORKING"
        and any(re.search(rf"\b{re.escape(run)}\b", said) for run in pending_runs(items))
    )


def last_message(items: list[dict]) -> dict | None:
    return next((i for i in reversed(items) if i.get("type") == "message"), None)


def last_said(items: list[dict]) -> str:
    """What the session last said: a user message is a brief, a nudge or an injected reminder."""
    said = [i for i in items if i.get("type") == "message" and i.get("role") == "assistant"]
    return text_of(said[-1]) if said else "(none)"


CARD_POLICY = "sys_ask_user_question"  # a question card's ``params.policy_name``


def holds_input(e: dict) -> bool:
    """Whether elicitation ``e`` holds its session's input: a harness-parked question (id prefix
    ``elicit_question_``) and an approval prompt do. An Omnigent question card (``question_``, or
    policy ``CARD_POLICY``) returns at once and its user answers it later, so it holds nothing."""
    eid = str(e.get("elicitation_id") or "")
    if eid.startswith(PARKED_ID):
        return True
    return not (
        eid.startswith(CARD_ID) or (e.get("params") or {}).get("policy_name") == CARD_POLICY
    )


def _asks(e: dict) -> str:
    """Name elicitation ``e`` by its id and its question's header, else by the first 80 characters
    of its text: a card's full text (thousands of characters) never reaches a caller's output."""
    p = e.get("params") or {}
    ask = p.get("ask_user_question")
    qs = ask.get("questions") if isinstance(ask, dict) else None
    header = str(qs[0].get("header") or "") if qs and isinstance(qs[0], dict) else ""
    text = str(p.get("content_preview") or p.get("message") or e)
    what = f"“{header}”" if header else text[:80] + ("…" if len(text) > 80 else "")
    eid = e.get("elicitation_id")
    return f"{eid}: {what}" if eid else what


def prompts_of(info: dict) -> list[str]:
    """What each pending approval prompt or harness question asks (those that hold input): the
    tool call it holds, else its message."""
    return [_asks(e) for e in info.get("pending_elicitations") or [] if holds_input(e)]


def questions_of(info: dict) -> list[str]:
    """What each pending question asks (Claude's AskUserQuestion, Codex's requestUserInput, both
    marked ``ask_user_question``) that holds input: prompts an answer settles, unlike an approval."""
    return [
        _asks(e)
        for e in info.get("pending_elicitations") or []
        if holds_input(e) and (e.get("params") or {}).get("ask_user_question")
    ]


def cards_of(info: dict) -> list[str]:
    """What each open question card asks: shown as ``card open``, never as blocked."""
    return [_asks(e) for e in info.get("pending_elicitations") or [] if not holds_input(e)]


MISSED_ASK = "(missed ask: ended USER NEEDED with no open ask)"


def missed_ask(info: dict, items: list[dict]) -> bool:
    """Whether the turn ended ``USER NEEDED`` with nothing open for the owner to answer, neither a
    card nor a held prompt, so they are never told."""
    if info.get("pending_elicitations"):
        return False
    return ending_of(last_said(items)) == "USER NEEDED"


def send_to_confirm(og: Omnigent, sid: str, text: str, *, prefix: bool = True) -> None:
    """Send a message the caller then looks for in the history. A timeout is no failure here: a slow
    server takes the message after the client gave up, and the history decides."""
    try:
        og.send(sid, text, **({} if prefix else {"prefix": False}))
    except Fail as e:
        if not isinstance(getattr(e.__cause__, "reason", e.__cause__), TimeoutError):
            raise
        print(f"{e}; confirming from the history", file=sys.stderr)


def queued(info: dict, text: str) -> bool:
    """Whether ``text`` waits in the session's pending inputs: sent, not yet an item."""
    return any(unwrapped(text_of(p)) == unwrapped(text) for p in info.get("pending_inputs") or [])


def started_late(og: Omnigent, sid: str, text: str) -> bool:
    """Whether a session whose brief missed the confirm window starts within one more
    ``LATE_BRIEF_SECONDS`` (``HTTP_SECONDS``): a slow server takes a POST that timed out
    client-side later, so at the deadline the brief is often neither an item nor pending yet.
    True once the history holds an item past the opening ``resource_event`` (a real server puts
    the brief first, so the brief itself is one; an ``error`` item, a runner that failed to
    launch, is no start). While ``text`` waits in the pending inputs the grace restarts, as
    ``send``'s confirm does, since the server can deliver it after the session is archived;
    False only once it has been neither pending nor an item for a whole grace."""
    deadline = time.monotonic() + LATE_BRIEF_SECONDS
    while True:
        if any(i.get("type") not in ("resource_event", "error") for i in og.items(sid)):
            return True
        if queued(og.info(sid), text):
            deadline = time.monotonic() + LATE_BRIEF_SECONDS
        elif time.monotonic() >= deadline:
            return False
        time.sleep(POLL_SECONDS)


def delivered(
    og: Omnigent,
    sid: str,
    brief: str,
    seconds: float,
    old: frozenset[str] = frozenset(),
) -> bool:
    """Whether ``brief`` shows up as a user message in the history, other than the ``old`` item ids.

    Ids, not a count: the history is a rolling page of the newest 100 items.
    """
    deadline = time.monotonic() + seconds
    while True:
        if any(
            i.get("type") == "message" and i.get("role") == "user" and brief.strip() in text_of(i)
            for i in og.items(sid)
            if str(i.get("id")) not in old
        ):
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(POLL_SECONDS)


def revive(og: Omnigent, sid: str, seconds: float = 120.0) -> None:
    """Relaunch a reaped session's runner in place (the web UI's "Resume session"); it keeps the
    whole conversation. A 503 revive is retried after each ``REVIVE_BACKOFF`` pause, unless the
    runner came online meanwhile. Gone when the revive fails or the runner is not online within
    ``seconds``."""
    pauses = list(REVIVE_BACKOFF)
    while True:
        try:
            reply = og.retry(sid)
            break
        except Fail as e:
            if e.status != 503 or not pauses:
                raise Gone(f"session {sid} has no live runner and the revive failed: {e}") from e
            pause = pauses.pop(0)
            print(f"{e}; retrying the revive in {pause:.0f}s", file=sys.stderr)
        time.sleep(pause)
        if og.info(sid).get("runner_online", True):
            print(f"session {sid}: runner came online, so no further revive", file=sys.stderr)
            return
    print(f"session {sid} had no live runner; revive: {json.dumps(reply)}", file=sys.stderr)
    if not reply.get("recovered") and reply.get("recovery") != "already_connected":
        raise Gone(f"session {sid} has no live runner and the revive failed: {json.dumps(reply)}")
    deadline = time.monotonic() + seconds
    while not og.info(sid).get("runner_online", True):
        if time.monotonic() >= deadline:
            raise Gone(
                f"session {sid}: revived ({json.dumps(reply)}) but no runner online after {seconds:.0f}s"
            )
        time.sleep(POLL_SECONDS)


def send(
    og: Omnigent,
    sid: str,
    brief: str,
    report: Path | None,
    confirm_seconds: float,
    queued_after: float | None = None,
    far: bool = False,
    unarchive: bool = False,
    accepted: bool = False,
    exclude: Collection[str] = (),
) -> tuple[str, bool]:
    """Send a follow-up (an answer) to a session whose runner is still up, and wait until it lands:
    ``delivered``, or ``already`` when a copy had landed before, and whether this call posted. With ``queued_after`` (a relay),
    ``queued`` once the copy has been pending that long instead. With ``accepted`` (``send`` without
    ``--wait``), ``queued`` as soon as the copy is pending: the server holds it for the harness, so a
    session mid-turn does not hold the caller until its next tool boundary. ``far``: the session runs on
    another host (``elsewhere``), where ``report`` and its question are. ``unarchive``: an
    archived session is unarchived first, so it resumes with its history; otherwise it is Gone.

    Omnigent hands a message to the harness at once, also mid-turn: that is steering (the web
    composer's queue and its "Always steer" live only in the browser). The session lists it under
    ``pending_inputs`` until the harness folds it in at its next tool boundary, which a long
    foreground command holds off for minutes. So pending is delivery under way, and the message is
    lost only once it has been neither pending nor in the history for ``confirm_seconds``. A retry
    finds the first copy pending, or in the history since the question was written, and sends
    nothing: a second post delivers twice. With no ``report`` (a relay), a copy the session has
    not replied to yet is that first copy.
    """
    text, question = brief.strip(), question_of(report) if report else None
    posted = False  # set once this call's POST has returned
    # Read once, first: the sender of the first copy deletes the question once that copy lands,
    # on the session's host (``far``: another one), where it reads it.
    at = file_mtime(og, sid, question, far) if question else None
    asked: float | None = None if at is None else at / 1e9
    # History before info: Omnigent persists a copy before it drops it from pending_inputs, so a
    # copy seen pending is not among the ``old`` ids and its landing shows up as a new item.
    items = og.items(sid)
    old = frozenset(str(i.get("id")) for i in items)
    info = og.info(sid)
    if info.get("archived"):
        if not unarchive:
            raise Gone(archived_note(og, sid, info, exclude))
        og.unarchive(sid)
        print(f"session {sid} was archived; unarchived it", file=sys.stderr)
    # host_online is None without a host binding; False is a confirmed host-down.
    if info.get("host_online") is False and not info.get("host_resumable"):
        raise HostOffline(
            f"session {sid}: its host is offline, so nothing was sent and Omnigent keeps nothing"
            " for it; send again once the host is back"
        )
    if not info.get("runner_online", True):
        try:
            revive(og, sid)
        except Gone as e:  # the resume in place itself failed: now a fresh run is the way (#3360)
            raise Gone(
                f"{e}; the resume in place failed, so start a fresh run (or relay to the session"
                " that started it), or resume again once its host is back"
            ) from e

    # A copy is the same text exactly (both harnesses store it verbatim): a different message that
    # merely contains it is a new one.
    def copies(items: list[dict]) -> list[dict]:
        return [
            i
            for i in items
            if i.get("type") == "message"
            and i.get("role") == "user"
            and unwrapped(text_of(i)) == unwrapped(text)
        ]

    def pending(info: dict) -> bool:
        return queued(info, text)

    # ponytail: compares the server's item clock with the local question file's; a skewed server
    # clock can resend an answer that already landed. Upgrade: a client id, once Omnigent has one.
    # Any item after a copy that the session wrote (a reply, a tool call, a reasoning step) means it
    # took that copy up: a repeat of the same words is a new message, not "already landed", or a
    # session that works through tool calls alone never sees the repeat (#878).
    replied = max(
        (
            n
            for n, i in enumerate(items)
            if i.get("type") != "resource_event" and i.get("role") != "user"
        ),
        default=-1,
    )
    if (
        asked is not None and any(float(i.get("created_at") or 0) >= asked for i in copies(items))
    ) or (question is None and copies(items[replied + 1 :])):
        print(f"session {sid}: this message already landed", file=sys.stderr)
        if question:
            file_unlink(og, sid, question, far)
        return "already", False
    # or it landed between the two reads
    if pending(info) or any(str(i.get("id")) not in old for i in copies(og.items(sid))):
        print(
            f"session {sid}: this message was already sent; waiting for that copy", file=sys.stderr
        )
    else:
        send_to_confirm(og, sid, brief)
        posted = True
    deadline, held = time.monotonic() + confirm_seconds, None
    while True:
        try:
            info = og.info(sid)  # before the history: a copy leaves pending only once it has landed
            landed = any(str(i.get("id")) not in old for i in copies(og.items(sid)))
        except Fail as e:
            if not posted:  # a copy already there was no post of ours: a plain failure
                raise
            raise SentUnconfirmed(
                f"session {sid}: the message was posted but its delivery is unconfirmed ({e});"
                " `send` again is safe, it finds the copy before it posts"
            ) from e
        if landed:
            break
        if pending(info):
            if held is None and queued_after is None:  # relay says it once it returns queued
                print(
                    f"session {sid} is {info.get('status')}: message queued in its harness until"
                    " the current step ends",
                    file=sys.stderr,
                )
            held = held or time.monotonic()
            if accepted:
                return "queued", posted
            if queued_after is not None and time.monotonic() - held >= queued_after:
                return "queued", posted
            deadline = time.monotonic() + confirm_seconds
        elif time.monotonic() >= deadline:
            raise Gone(
                f"session {sid}: message neither pending nor in history for {confirm_seconds:.0f}s;"
                f" send it again (`omnigent_agent.py relay --unarchive {sid} <message>` finds a"
                " copy before it posts, and resumes the session in place with its history);"
                " start a fresh run only if that resume fails too"
            )
        time.sleep(POLL_SECONDS)
    if question:  # kept until the answer lands, for a resend
        file_unlink(og, sid, question, far)
    return "delivered", posted


def still_open(og: Omnigent, sid: str) -> str:
    """``; its question is still open (relay --answer answers it): <question>`` while ``sid`` has a
    question open, else ``""``: what a delivered message that did not answer it adds to its line. A
    failed look changes nothing, since the message is in."""
    try:
        info = og.info(sid)
    except Fail:
        return ""
    asks = questions_of(info) + cards_of(info)
    if not asks:
        return ""
    return "; its question is still open (relay --answer answers it): " + "; ".join(asks)


ISSUE_REF = re.compile(
    r"(?:(?<![\w.-])([\w.-]+/[\w.-]+))?#(\d+)\b|github\.com/([\w.-]+/[\w.-]+)/(?:issues|pull)/(\d+)"
)
FAMILY_QUERY = (
    """query($owner: String!, $name: String!) { repository(owner: $owner, name: $name) { %s } }"""
)
FAMILY_NODE = (
    "n%d: issueOrPullRequest(number: %d) { __typename ... on Issue {"
    " parent { number } subIssues(first: 100) { nodes { number } } } }"
)


# the repository name right before a bare `#N`, as in `agent-skills#12`: GitHub's own short form within an owner
REPO_NAME_BEFORE = re.compile(r"(?<![\w./-])([\w.-]+)$")


def issue_refs(text: str, repo: str, allow_bare: bool = True) -> set[int]:
    """The issue and PR numbers ``text`` names in ``repo``: ``#N``, ``repo#N``, ``<repo's name>#N`` or a GitHub URL;
    another repository's are left out, and a bare ``#N`` too unless ``allow_bare`` or it continues a list a ref of
    ``repo`` opened (``o/r#101 & #102``, ``#101/#102``, ``#101, #102``), since a multi-issue title names its repo
    once (#4431)."""
    repo, name = repo.lower(), repo.lower().rsplit("/", 1)[-1]
    found: set[int] = set()
    after = ""  # the repo the last qualified ref named, which the bare refs after it continue
    for m in ISSUE_REF.finditer(text):
        qualified = (m[1] or m[3] or "").lower()
        if not qualified and (short := REPO_NAME_BEFORE.search(text, 0, m.start())):
            qualified = repo if short[1].lower() == name else ""
        if qualified:
            after = qualified
        if qualified == repo or (not qualified and (allow_bare or after == repo)):
            found.add(int(m[2] or m[4]))
    return found


def off_request(og: Omnigent, sid: str, text: str) -> str:
    """A warning when ``text`` names an issue outside lead ``sid``'s request, else empty. The
    request is the issues the lead's first message (its brief) names; a named issue is in it when
    it is one of them, their epic (parent), one of their sub-issues, or a sub-issue of the same
    epic. A PR, an issue in another repository, a session that is no lead, and anything that
    cannot be read stay quiet, since a fix to a PR the lead owns is a normal message and a false
    warning costs more than a missed one. One GraphQL read, only when ``text`` names a number the
    brief does not."""
    # ponytail: the brief's own refs are the request; an epic's grandchildren and a lead's later
    # PRs are not traced, which errs on quiet. Read the lead's PRs (omni.pr, its report) if it misses.
    if not ISSUE_REF.search(text):
        return ""  # names no issue: nothing to warn about, and no session read
    try:
        if not _is_lead(og.info(sid)):
            return ""
        brief = next((text_of(i) for i in og.first_items(sid, 5) if i.get("role") == "user"), "")
        repo = workspace_repo(og, sid)
        own = issue_refs(brief, repo) if repo else set()
        named = issue_refs(text, repo) - own if own else set()
        if not named:
            return ""
        owner, name = repo.split("/")
        nodes = " ".join(FAMILY_NODE % (n, n) for n in sorted(own | named))
        found = json.loads(
            gh(
                "api",
                "graphql",
                "-f",
                f"query={FAMILY_QUERY % nodes}",
                "-F",
                f"owner={owner}",
                "-F",
                f"name={name}",
            )
        )["data"]["repository"]
    except Exception:  # noqa: BLE001 - unread: say nothing
        return ""

    def parent(n: int) -> int | None:
        return ((found.get(f"n{n}") or {}).get("parent") or {}).get("number")

    epics = {e for o in own if (e := parent(o))}
    family = (
        own
        | epics
        | {
            s["number"]
            for o in own
            for s in ((found.get(f"n{o}") or {}).get("subIssues") or {}).get("nodes") or []
        }
    )
    stray = [
        n
        for n in sorted(named)
        if (found.get(f"n{n}") or {}).get("__typename") == "Issue"
        and n not in family
        and parent(n) not in own | epics
    ]
    if not stray:
        return ""
    return (
        f"warning: {', '.join(f'#{n}' for n in stray)} is outside lead {sid}'s request"
        f" ({', '.join(f'#{n}' for n in sorted(own))}) and its epic; a lead takes one request or"
        " epic, so an unrelated item goes to a fresh lead."
        " Sent anyway."
    )


def relay(
    og: Omnigent,
    sid: str,
    text: str,
    confirm_seconds: float,
    answer: bool = False,
    source: str = "",
    by: str = "",
    skip: bool = False,
    unarchive: bool = False,
    exclude: Collection[str] = (),
) -> str:
    """Post ``text`` to ``sid`` and return the line saying it was delivered, or queued behind the
    session's running step (it lands when the step ends); raise ``Queued`` while a prompt or
    question holds it, ``Gone`` when it cannot be delivered. A question card leaves the session
    free: ``text`` is delivered beside it, never answering it, and the line names the card still
    open. A question the harness blocks on holds ``text`` behind it (``Queued``): an unrelated
    relay arriving while it is open must not become its answer. With ``answer``, a session blocked only on
    questions gets ``text`` as each one's answer instead: its pending inputs wait on the answer,
    and an interrupt would drop them and hold input until the question's hook marker goes stale
    (kzarzycki/omnigent#14). An approval prompt it never answers. With ``skip``, a session with
    any prompt pending (a question or an approval) is skipped instead, sent nothing. With a
    ``source`` (a task or an agent, not the owner) ``text`` goes after a ``RELAY_FROM`` line and
    never answers a question, even with ``answer``. With ``by`` (the relaying session) a message
    sent, not an answer, opens with a ``RELAYED`` line. With ``unarchive``, an archived session is
    unarchived first and resumes with its history. ``exclude``: sessions an
    archived session's note never lists as its sub-agents."""
    if sid.startswith(ROLE_PREFIX):
        sid = resolve_role_target(sid, og, roles_file=getattr(og, "roles_file", None))
    if source:
        text = f"{RELAY_FROM.format(source=source)}\n{text}"
    info = og.info(sid)
    every = info.get("pending_elicitations") or []
    pending = [e for e in every if holds_input(e)]
    if pending and skip:
        return f"session {sid}: skipped: waiting on a question"
    asks = questions_of(info)
    asked = [e for e in every if (e.get("params") or {}).get("ask_user_question")]
    if answer and not source and asked and len(asked) == len(every):
        for e in every:
            questions = e["params"]["ask_user_question"].get("questions") or []
            answer = text.strip()  # a message file's trailing newline would reach the answer
            og.resolve(
                sid, e["elicitation_id"], "accept", {q["question"]: answer for q in questions}
            )
        return f"session {sid}: answered its open question: {'; '.join(_asks(e) for e in asked)}"
    if by and not source:
        text = f"{RELAYED.format(who=by)}\n{text}"
    outcome, posted = send(
        og, sid, text, None, confirm_seconds, QUEUED_SECONDS, unarchive=unarchive, exclude=exclude
    )
    if outcome == "queued":
        try:
            info = og.info(sid)
        except Fail as e:
            if not posted:  # an earlier copy, not this call's post: a plain failure
                raise
            raise SentUnconfirmed(
                f"session {sid}: the message was posted but its delivery is unconfirmed ({e});"
                " `send` again is safe, it finds the copy before it posts"
            ) from e
        asks = questions_of(info)
        approvals = [p for p in prompts_of(info) if p not in asks]  # cards hold nothing
        held = []
        if approvals:
            held.append(f"an approval prompt (`approve` answers it): {'; '.join(approvals)}")
        if asks:
            held.append(f"a question: {'; '.join(asks)}")
        if not held:  # only the running step holds it: it lands then, a delivery, not a failure
            return f"session {sid}: queued until the session's current step ends\nit lands then"
        why = f"behind {' and '.join(held)}"
        lands = "it lands then"
        if asks:  # nothing withdraws a queued input, so a rerun with --answer would land it twice
            how = (
                "only the owner's own relay answers a question"
                if source
                else "next time, to answer a question, use `relay --answer` instead of a plain"
                " relay, never after one"
            )
            lands = f"this message stays queued and lands once the question is answered ({how})"
        raise Queued(f"session {sid}: queued {why}\n{lands}")
    line = f"session {sid}: {'already delivered' if outcome == 'already' else 'delivered'}"
    if not answer and not source:
        line += still_open(og, sid)
    return line


# The first words of every message an agent or Omnigent posts into a session, never the owner's:
# an older pack's supervisor's posts and lines, which stay in a session's history, the relay headers, the revive and nudge lines, Omnigent's
# subscription notices, and a brief's first line (BRIEF). A new message this script posts adds its
# opening here: an exact one, since the owner may type "Work on #35 next" themselves.
POSTED = (
    "Supervisor: ",
    "Supervisor [",
    RELAY_FROM.split("{")[0],
    RELAYED.split("{")[0],
    "[System:",
    FROM_OPEN,  # `sys_session_message` (#2824) and every message this script sends (#3001)
    REVIVED,
    NO_REPORT,
)
BRIEF = re.compile(r"Work on .+(\. Your brief:|: read .+ and do what it says\.)")
# The first line of a notice a Claude Code plugin posts into the session as a user message (#3338).
PLUGIN_NOTICE = re.compile(r"The [\w.:-]+ plugin sent a message:")
# The header a session's own reminder opens with, as the server delivers it to that session as a user message: the
# agent's note to itself, never the owner driving it (#3883).
REMINDER = re.compile(r"\[Reminder set for \d{4}-\d{2}-\d{2} \d{2}:\d{2}(?::\d{2})? UTC\]")
# What a session's own sys_compact posts as user messages: its `/compact` command, then the resume prompt under this
# header. Both carry the account's `created_by` like a typed message, and no item says otherwise (#4022, #2827).
COMPACTED = re.compile(r"\[sys_compact resume\]|/compact(?:\s|$)")


def agent_posted(text: str) -> bool:
    # no unwrapped() pass: a `[Message from …]` first line opens with FROM_OPEN, already in POSTED
    text = text.strip()
    first = text.split("\n", 1)[0]
    return text.startswith(POSTED) or bool(
        BRIEF.fullmatch(first)
        or PLUGIN_NOTICE.fullmatch(first)
        or REMINDER.match(first)
        or COMPACTED.match(first)
    )


# A question card's answer, as the server posts it into the asker's session: the owner's click, not the owner
# driving the session (#3716).
CARD_ANSWER = re.compile(r"\[answer to [\w-]+\]")


def owner_message(item: dict) -> bool:
    """Whether a session item counts as the owner's own message: a ``role: user`` message with a ``created_by``, not
    ``is_meta``, with no ``sender_session_id`` and opening as no agent's post (``agent_posted``). The one rule
    ``owner_talked`` (sweep) reads; ``owner_said`` reads the same marks."""
    return bool(
        from_user(item)
        and item.get("created_by")
        and not item.get("is_meta")
        and not item.get("sender_session_id")
        and not agent_posted(text_of(item))
    )


def owner_said(og: Omnigent, sid: str, quote: str) -> tuple[bool, str]:
    """Whether the owner said ``quote`` in ``sid``, and the citation or why not. Their message is
    the newest one in the whole history (paged back) holding the quote, whitespace collapsed, as
    a ``role: user`` message with a ``created_by``, not ``is_meta`` (a harness notice) and opening
    as no agent's post (``agent_posted``). The server stamps an API post with the same ``created_by`` as a typed
    message, so this stops a quote copied from a relay or a post, not an agent posting an unmarked
    message on purpose (#369)."""
    want = " ".join(quote.split())
    if not want:
        raise Fail("owner-said needs a quote")
    posted: list[dict] = []
    after = ""
    while True:
        page = og.older(sid, after)
        data = page.get("data") or []
        for i in data:
            if not (from_user(i) and want in " ".join(text_of(i).split())):
                continue
            if i.get("is_meta") or not i.get("created_by") or agent_posted(text_of(i)):
                posted.append(i)
                continue
            at = datetime.fromtimestamp(float(i.get("created_at") or 0), timezone.utc)
            return True, (
                f"owner said it: {og.base}/c/{sid} item {i.get('id')} at"
                f" {at:%Y-%m-%dT%H:%MZ} by {i['created_by']}\n"
                # the whole message, so the lead judges the quote in its words, not as a fragment
                f"> {' '.join(text_of(i).split())}"
            )
        if not data or not page.get("has_more"):
            break
        after = str(page.get("last_id") or data[-1].get("id"))
    if posted:
        first = " ".join(text_of(posted[0]).split())[:60]
        return False, (
            f"{sid}: the quote is only in a message an agent or Omnigent posted"
            f" (item {posted[0].get('id')}: {first!r}), never the owner's own"
        )
    return False, f"{sid}: the quote is in no message of its history"


def broadcast_targets(
    og: Omnigent,
    leads: bool,
    active_hours: float | None,
    include: list[str],
    projects: list[str],
    hosts: list[str],
    exclude: list[str],
) -> tuple[list[tuple[str, str]], list[str]]:
    """``broadcast``'s targets, each ``(id, label)``, and a line per named one it never sends to,
    ``skipped: <why>``, or ``failed: <why>`` when it could not be read: ``--include``'s
    sessions and, of the caller's top-level ones, with ``leads`` each labelled ``omni.role=lead`` and
    with ``active_hours`` each updated that recently; never the caller's own session, an archived one or one in an
    automations project. ``projects`` (each matched as ``Omnigent.project`` matches a name),
    ``hosts`` and ``exclude`` narrow the set."""
    found: dict[str, dict] = {}
    if leads or active_hours is not None:
        since = math.inf if active_hours is None else time.time() - active_hours * 3600
        # ponytail: one page of the 1000 newest; page with `after` once a host keeps more live
        page = og.call(
            "GET",
            "/v1/sessions?kind=default&visibility=mine&sort_by=updated_at&order=desc&limit=1000",
        )
        found = {
            str(s["id"]): s
            for s in page.get("data", [])
            if float(s.get("updated_at") or 0) >= since or (leads and _is_lead(s))
        }
    for sid in include:
        if sid not in found:
            try:
                found[sid] = og.info(sid)
            except Fail as e:
                found[sid] = {"id": sid, "error": reason(e)}
    listed = og.call("GET", "/v1/projects")
    listed = listed.get("data", listed) if isinstance(listed, dict) else listed
    project_of = {str(p["id"]): str(p.get("name") or "") for p in listed}
    host_of = og.hosts()
    wanted = set()
    for name in projects:
        if not (match := og.project(name)):
            raise Fail(f"--project {name} names no project")
        wanted.add(str(match.get("name") or ""))
    targets, unsent = [], []
    for sid, s in found.items():
        project = project_of.get(str(s.get("project_id") or ""), "")
        host = str(s.get("host_id") or "")
        label = (
            f"{sid} {s.get('title') or ''} ({project or 'no project'}, {host_of.get(host, host)})"
        )
        if (
            sid in exclude
            or (projects and "error" not in s and project not in wanted)
            or (hosts and "error" not in s and not {host, host_of.get(host)} & set(hosts))
        ):
            continue
        if "error" in s:  # never reached: a lead missed is a failure, not a skip
            unsent.append(f"{label}: failed: {s['error']}")
            continue
        why = (
            (sid == own_id() and "this session")
            or (s.get("archived") and "archived")
            or ("automations" in project.casefold() and f"automations project {project!r}")
            or (s.get("parent_session_id") and "a sub-agent")
        )
        if why:
            unsent.append(f"{label}: skipped: {why}")
        else:
            targets.append((sid, label))
    return targets, unsent


def broadcast(
    og: Omnigent, targets: list[tuple[str, str]], text: str, confirm_seconds: float, by: str
) -> bool:
    """``relay`` ``text`` to every target at once, printing one line per target as it settles;
    whether one failed. A session with a question or approval prompt pending is skipped: the
    broadcast would wait unread behind either. Each message opens with the ``RELAYED`` line for
    ``by``, so ``owner-said`` never takes it as typed."""

    def one(sid: str) -> str:
        try:
            return relay(og, sid, text, confirm_seconds, skip=True, by=by).removeprefix(
                f"session {sid}: "
            )
        except Queued as e:
            return str(e).removeprefix(f"session {sid}: ")
        except SentUnconfirmed as e:  # out, only unconfirmed: not a failure
            return f"delivered, unconfirmed: {str(e).removeprefix(f'session {sid}: ')}"
        except Exception as e:  # noqa: BLE001 - one target's failure is its line, never the others'
            return f"failed: {reason(e)}"

    failed = False
    with ThreadPoolExecutor(BROADCAST_WORKERS) as pool:
        lines = {pool.submit(one, sid): label for sid, label in targets}
        for done in as_completed(lines):
            failed |= done.result().startswith("failed:")
            print(f"{lines[done]}: {done.result()}", flush=True)
    return failed


def hold_prs(og: Omnigent, targets: list[tuple[str, str]]) -> list[str]:
    """Put ``HOLD_LABEL`` on every PR the stopped sessions in ``targets`` own (their ``PR_LABEL``), one line each, before
    the stop message goes out (#2998): a message sent mid-turn is read only after the turn in flight ends, so the label,
    which the push and PR-create checks of the gatekeeper's hold_guard refuse on, is what stops a lead that has not read it yet.
    A PR that can't be labelled is a line saying so, never a failure of the stop. Lift it with ``gatekeeper.py hold <n> --release``."""
    lines = []
    for sid, _label in targets:
        try:
            refs = pr_labels((og.info(sid).get("labels") or {}).get(PR_LABEL, ""))
        except Exception as e:  # noqa: BLE001 - one session's unreadable record is its line, never the stop's failure
            lines.append(f"session {sid}: no PR held ({reason(e)})")
            continue
        for repo, number in refs:
            try:
                gh(
                    "api",
                    f"repos/{repo}/issues/{number}/labels",
                    "-f",
                    f"labels[]={HOLD_LABEL}",
                    "--silent",
                )
                lines.append(f"{repo}#{number}: held ({HOLD_LABEL}) for session {sid}")
            except Fail as e:
                lines.append(f"{repo}#{number}: not held ({e})")
    return lines


def decline_prompts(og: Omnigent, sid: str, info: dict, declined: set[str]) -> bool:
    """Decline each prompt holding ``sid``'s input, with ``NO_ONE_ANSWERS`` as the reason the child reads, and say so on
    stderr: nobody answers an unattended session's prompt, and a decline lets its turn go on (#3358). Return whether
    any was declined; an open question card holds nothing and is left to its user. Fail on a prompt already in
    ``declined`` (the server kept it) or one whose decline is refused, naming it."""
    found = False
    for e in info.get("pending_elicitations") or []:
        if not holds_input(e):
            continue
        eid, what = str(e.get("elicitation_id") or ""), _asks(e)
        if eid in declined:
            raise Fail(f"session {sid} is blocked on a prompt it was declined: {what}")
        try:
            og.resolve(sid, eid, "decline", {"feedback": NO_ONE_ANSWERS})
        except Fail as x:
            raise Fail(
                f"session {sid} is blocked on a prompt: {what} (declining it failed: {x})"
            ) from x
        declined.add(eid)
        found = True
        print(
            f"session {sid}: declined {what}: nobody answers an unattended session's prompts",
            file=sys.stderr,
        )
    return found


def approve(og: Omnigent, sid: str, decline: bool = False) -> tuple[list[str], bool]:
    """Resolve each pending approval prompt of ``sid``, never a question (``relay --answer`` answers those):
    a line per prompt, and whether a resolve failed. Fail when none is pending."""
    info, lines, failed = og.info(sid), [], False
    held = [e for e in info.get("pending_elicitations") or [] if holds_input(e)]
    for e, what in zip(held, prompts_of(info)):
        if (e.get("params") or {}).get("ask_user_question"):
            continue
        try:
            og.resolve(sid, str(e["elicitation_id"]), "decline" if decline else "accept")
            lines.append(f"session {sid}: {'declined' if decline else 'accepted'} {what}")
        except Fail as x:
            failed = True
            lines.append(f"session {sid}: not answered: {what}: {x}")
    if not lines and (asks := questions_of(info)):
        raise Fail(
            f"session {sid}: no approval prompt pending, only a question"
            f" (`relay --answer` answers it): {'; '.join(asks)}"
        )
    if not lines:
        raise Fail(f"session {sid}: no approval prompt pending")
    return lines, failed


def available_mb() -> float | None:
    """This host's available memory in MB, or None when it cannot tell: Linux's ``MemAvailable``,
    else macOS's free share of memory (``kern.memorystatus_level``, what ``memory_pressure``
    prints), which counts what the kernel can reclaim, unlike ``vm_stat``'s free pages."""
    if MEMINFO.exists():
        found = re.search(r"^MemAvailable:\s+(\d+) kB", MEMINFO.read_text(), re.MULTILINE)
        return int(found.group(1)) / 1024 if found else None
    try:
        out = subprocess.run(
            ["sysctl", "-n", "kern.memorystatus_level", "hw.memsize"],
            capture_output=True,
            check=False,
            text=True,
            timeout=5,
        ).stdout.split()
        return int(out[0]) / 100 * int(out[1]) / 2**20
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None


def cpu_idle() -> float | None:
    """This host's idle CPU share in percent over about a second, or None when it cannot tell:
    Linux's ``/proc/stat`` read twice, else macOS ``iostat``'s second sample (its first counts
    since boot). Not ``top``, which collects every process each sample and takes 5-15 s on a
    loaded host."""
    if PROC_STAT.exists():

        def sample() -> tuple[int, int]:  # idle and iowait, and all ticks
            ticks = [int(x) for x in PROC_STAT.read_text().split("\n", 1)[0].split()[1:]]
            return ticks[3] + ticks[4], sum(ticks[:8])  # guest time is already in user and nice

        idle, total = sample()
        time.sleep(1)
        idle2, total2 = sample()
        return 100 * (idle2 - idle) / max(total2 - total, 1)
    try:
        out = subprocess.run(
            ["iostat", "-c", "2", "-w", "1", "-n", "0"],
            capture_output=True,
            check=False,
            text=True,
            timeout=10,
        ).stdout
        lines = out.splitlines()  # a title, " us sy id ...", then one row per sample
        rows = [line.split() for line in lines[2:]]
        return float(rows[1][lines[1].split().index("id")])
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None


# macOS reads no /proc: its load, memory, swap and memory pressure come from one shell round-trip,
# `MAC_PROBE`, whose output the pure `parse_mac_probe` turns into a sample (#4857).
MAC_PROBE = (
    "uname -s; echo ---; sysctl -n vm.loadavg; echo ---; vm_stat; echo ---; "
    "sysctl -n vm.swapusage; echo ---; sysctl -n kern.memorystatus_vm_pressure_level; "
    "echo ---; sysctl -n hw.ncpu"
)
MAX_SWAP_MB = 4096  # macOS swap in use, when it counts (mac_memory_judgment)
MAC_PRESSURE = {1: "normal", 2: "warn", 4: "critical"}
MAC_PRESSURE_REFUSED = 2  # warn and above refuse a start needing more than MAC_WARN_MAX_NEED_MB
# a cloud start adds only its bridge here, and refusing it sends the suite to this same Mac (#4985)
MAC_PRESSURE_CRITICAL = 4  # refuses every start
MAC_WARN_MAX_NEED_MB = 512


def parse_mac_probe(out: str) -> dict[str, float] | None:
    """A macOS host's sample from ``MAC_PROBE``'s output: ``load`` (1 minute), ``available_mb``
    (free + inactive + speculative pages at the page size ``vm_stat`` names), ``swap_mb`` (in
    use), ``pressure`` (1 normal, 2 warn, 4 critical) and ``cores``. None when the host is not
    Darwin or its memory cannot be read; a field that cannot be read is left out."""
    sections = [x.strip() for x in re.split(r"^---$", out, flags=re.MULTILINE)]
    if not sections or sections[0] != "Darwin":
        return None
    sections += [""] * (6 - len(sections))
    _, loadavg, vm_stat, swap, pressure, ncpu = sections[:6]
    sample: dict[str, float] = {}
    if found := re.search(r"([\d.]+)", loadavg):
        sample["load"] = float(found.group(1))
    size = re.search(r"page size of (\d+) bytes", vm_stat)
    pages = {
        k: int(m.group(1))
        for k in ("free", "inactive", "speculative")
        if (m := re.search(rf"^Pages {k}:\s+(\d+)\.", vm_stat, re.MULTILINE))
    }
    if size and len(pages) == 3:
        sample["available_mb"] = sum(pages.values()) * int(size.group(1)) / 2**20
    if found := re.search(r"used = ([\d.]+)([MGK])", swap):
        unit = {"K": 1 / 1024, "M": 1, "G": 1024}[found.group(2)]
        sample["swap_mb"] = float(found.group(1)) * unit
    if pressure.isdigit():
        sample["pressure"] = int(pressure)
    if ncpu.isdigit():
        sample["cores"] = int(ncpu)
    return sample if "available_mb" in sample else None


def memory_line(need_mb: float, mb: float | None) -> str:
    have = "memory not measured" if mb is None else f"{mb:.0f} MB available"
    need = (
        f"{need_mb}" if need_mb % 1 else f"{need_mb:.0f}"
    )  # a fraction is shown: it can cross a limit
    return f"needs {need} MB, {have}"


def mac_memory_judgment(sample: dict[str, float], min_mb: float) -> tuple[bool, str]:
    """Whether a macOS ``sample`` has memory room, and the line saying what it measured: available
    memory over the start's need ``min_mb``, memory pressure below warn
    (below critical for a need up to ``MAC_WARN_MAX_NEED_MB``). Swap in use only counts (under
    ``OMNIGENT_MAX_SWAP_MB``, else ``MAX_SWAP_MB``) when that variable is set or pressure is
    unread: macOS leaves pages in swap long after the pressure that put them there."""
    mb, room = sample["available_mb"], sample["available_mb"] >= min_mb
    parts = [memory_line(min_mb, mb)]
    if "swap_mb" in sample:
        limit = os.environ.get("OMNIGENT_MAX_SWAP_MB")
        if limit or "pressure" not in sample:
            max_mb = float(limit or MAX_SWAP_MB)
            parts.append(f"swap {sample['swap_mb']:.0f} MB (max {max_mb:g})")
            room = room and sample["swap_mb"] <= max_mb
        else:
            parts.append(f"swap {sample['swap_mb']:.0f} MB (not counted)")
    if "pressure" in sample:
        level = int(sample["pressure"])
        parts.append(f"memory pressure {MAC_PRESSURE.get(level, level)} ({level})")
        refused = MAC_PRESSURE_CRITICAL if min_mb <= MAC_WARN_MAX_NEED_MB else MAC_PRESSURE_REFUSED
        room = room and level < refused
    return room, ", ".join(parts)


def local_mac_sample() -> dict[str, float] | None:
    """This host's macOS sample (``parse_mac_probe`` of ``MAC_PROBE``), None off macOS or unread."""
    if sys.platform != "darwin":
        return None
    try:
        out = subprocess.run(
            ["sh", "-c", MAC_PROBE], capture_output=True, check=False, text=True, timeout=10
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    return parse_mac_probe(out)


def far_mac_sample(name: str) -> dict[str, float] | None:
    """Host ``name``'s macOS sample over one ``ssh`` round-trip (BatchMode, so it never prompts),
    None when it is not a Mac or ssh cannot reach it."""
    try:
        out = subprocess.run(
            ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", name, MAC_PROBE],
            capture_output=True,
            check=False,
            text=True,
            timeout=15,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    return parse_mac_probe(out)


def capacity(
    min_mb: float | None = None, max_load: float | None = None, cpu: bool = True
) -> tuple[bool, str]:
    """Whether this host has room for another session, and a line saying what it carries. CPU is
    judged by idle share, not the load average, which on macOS also counts threads waiting on I/O
    and memory and so overstates CPU use several times over; load per core decides only when idle
    cannot be measured. A host row's ``max_load`` (absolute) also refuses, and ``min_mb`` replaces
    the default memory line (``host_limits``). ``cpu=False`` judges memory alone: a cloud start
    adds only its bridge here, and its work runs in the VM (#868)."""
    min_mb = min_available_mb("", cloud=not cpu) if min_mb is None else min_mb
    mac = None if MEMINFO.exists() else local_mac_sample()
    mac_room, mac_line = mac_memory_judgment(mac, min_mb) if mac else (True, "")
    mb = mac["available_mb"] if mac else available_mb()
    if not cpu:
        if mac:
            return mac_room, f"cloud start, cpu not judged, {mac_line}"
        return mb is None or mb >= min_mb, f"cloud start, cpu not judged, {memory_line(min_mb, mb)}"
    idle = cpu_idle()
    parts, room = [], True
    if idle is not None:
        parts.append(f"cpu {idle:.0f}% idle (min {MIN_CPU_IDLE:g})")
        room = idle >= MIN_CPU_IDLE
    if max_load is not None:
        load = mac.get("load", os.getloadavg()[0]) if mac else os.getloadavg()[0]
        parts.append(f"load {load:.1f} (max {max_load:g})")
        room = room and load < max_load
    elif idle is None:
        load = (mac.get("load", os.getloadavg()[0]) if mac else os.getloadavg()[0]) / (
            (mac or {}).get("cores") or os.cpu_count() or 1
        )
        parts.append(f"load {load:.1f} per core (max {MAX_LOAD_PER_CORE:g})")
        room = load <= MAX_LOAD_PER_CORE
    if mac:
        return room and mac_room, f"{', '.join(parts)}, {mac_line}"
    line = f"{', '.join(parts)}, {memory_line(min_mb, mb)}"
    return room and (mb is None or mb >= min_mb), line


def host_row(name: str) -> dict[str, float]:
    """Host ``name``'s limits row: ``HOST_LIMITS``, else the ``HOST_PREFIX_LIMITS`` row its name starts with."""
    if name in HOST_LIMITS:
        return HOST_LIMITS[name]
    return next((r for p, r in HOST_PREFIX_LIMITS.items() if name.startswith(p)), {})


def whole_mb(text: str) -> int:
    """A ``--needs-mb`` value: whole MB from 0 to 10 TB, so it reaches a child run and a line as typed."""
    value = int(text)
    if not 0 <= value <= 10_000_000:
        raise ValueError(text)
    return value


def shared_runner_up(record: dict | None) -> bool:
    """Whether a ``GET /v1/hosts`` ``record`` reports a shared runner a cloud start can join (#5423):
    ``shared_runner_running`` decides when present as a bool; otherwise ``shared_worker is True``."""
    if not isinstance(record, dict):
        return False
    running = record.get("shared_runner_running")
    if isinstance(running, bool):
        return running
    return record.get("shared_worker") is True


def min_available_mb(name: str, cloud: bool = False, record: dict | None = None) -> float:
    """The memory a start on host ``name`` needs free, the one place that decides it (``--needs-mb`` aside): a cloud
    start's is ``OMNIGENT_CLOUD_MIN_AVAILABLE_MB`` when set, else ``OMNIGENT_CLOUD_MIN_AVAILABLE_MB_<HOST>``, else its
    ``GET /v1/hosts`` ``record``'s ``cloud_min_mb``, else its row's ``cloud_min_mb``, else
    ``SHARED_CLOUD_MIN_AVAILABLE_MB`` when ``shared_runner_up(record)``, else ``CLOUD_MIN_AVAILABLE_MB``
    (#1671, #3413, #5423); a host start's is its row's ``min_mb`` under its ``OMNIGENT_MIN_AVAILABLE_MB_<HOST>``
    override, else ``MIN_AVAILABLE_MB``."""
    key = re.sub(r"\W", "_", name.upper())
    if cloud:
        if CLOUD_MIN_SET:
            return CLOUD_MIN_AVAILABLE_MB
        env_mb = os.environ.get(f"OMNIGENT_CLOUD_MIN_AVAILABLE_MB_{key}")
        if env_mb:
            return float(env_mb)
        rec_mb = (record or {}).get("cloud_min_mb")
        if isinstance(rec_mb, (int, float)) and not isinstance(rec_mb, bool) and rec_mb >= 0:
            return float(rec_mb)
        row_mb = host_row(name).get("cloud_min_mb")
        if row_mb is not None:
            return float(row_mb)
        return SHARED_CLOUD_MIN_AVAILABLE_MB if shared_runner_up(record) else CLOUD_MIN_AVAILABLE_MB
    min_mb = os.environ.get(f"OMNIGENT_MIN_AVAILABLE_MB_{key}") or host_row(name).get("min_mb")
    return MIN_AVAILABLE_MB if min_mb is None else float(min_mb)


def host_limits(
    name: str, cloud: bool = False, record: dict | None = None
) -> tuple[float, float | None]:
    """Host ``name``'s memory floor (``min_available_mb``) and ``max_load`` (None: judged per core,
    or by idle CPU here): the ``max_load`` its Omnigent host ``record`` (``host_record``) sets, else its
    OMNIGENT_MAX_LOAD_<HOST> override, else its ``HOST_LIMITS`` row over the defaults."""
    row, key = host_row(name), re.sub(r"\W", "_", name.upper())
    max_load = (record or {}).get("max_load")
    if max_load is None:
        max_load = os.environ.get(f"OMNIGENT_MAX_LOAD_{key}") or row.get("max_load")
    return min_available_mb(name, cloud, record=record), None if max_load is None else float(
        max_load
    )


def host_listing(og: Omnigent, host_id: str, folder: str, what: str) -> list[str]:
    """The entry names of ``folder`` on host ``host_id`` through the host's file API, which lists a
    folder with no session. ``Gone`` when it is missing, else ``Fail`` naming ``what`` is read."""
    path = "/v1/hosts/" + host_id + "/filesystem/" + quote(folder.strip("/"), safe="/")
    try:
        return [e["name"] for e in og.call("GET", path + "?limit=1000").get("data", [])]
    except Fail as e:
        cause = e.__cause__
        if not (isinstance(cause, HTTPError) and cause.code == 404):
            host = og.hosts().get(host_id, host_id)
            raise Fail(f"{what}: host {host} unreadable at {folder}: {e}") from e
        raise Gone(folder) from e


def far_checkout_root(og: Omnigent, host_id: str, workspace: str, what: str) -> Path | None:
    """The folder holding ``.git`` at or above ``workspace`` on host ``host_id``, found by listing;
    None outside a checkout; a workspace that is not on the host is a ``Fail``."""
    try:
        host_listing(og, host_id, workspace, what)
    except Gone as e:
        host = og.hosts().get(host_id, host_id)
        raise Fail(f"{what}: workspace {workspace} is not on host {host}") from e
    root = Path(workspace)
    while ".git" not in host_listing(og, host_id, str(root), what):
        if root.parent == root:
            return None
        root = root.parent
    return root


def host_file(og: Omnigent, host_id: str, path: str) -> str | None:
    """``path``'s text through the host's file route (``GET /v1/hosts/<id>/files/<path>``, which
    needs no session on the host): a UTF-8 file up to 64 KiB. None, so the caller reads through a
    live session, on a 404 or 405 (a server or host without the route, or a missing file), a 400
    (a folder, such as a main checkout's ``.git``, or not UTF-8: a session lists the one and
    reads the other), and a
    200 with no text. Any other refusal (403 a credential file, 413 too large, 503 host offline) is
    a ``Fail`` carrying the server's message, with no fallback."""
    url = "/v1/hosts/" + host_id + "/files/" + quote(path.strip("/"), safe="/")
    try:
        content = og.call("GET", url).get("content")
    except Fail as e:
        code = e.__cause__.code if isinstance(e.__cause__, HTTPError) else 0
        if code in (400, 404, 405):
            return None
        raise
    return content if isinstance(content, str) else None


def read_on_host(og: Omnigent, host_id: str, path: str) -> str:
    """``path`` (absolute, on host ``host_id``) read through the host's file route, which needs no
    session there (``host_file``); a server or host without it is read through a live session
    instead. ``Gone`` when a session answered 404 (naming it), else ``Fail``: no live session, a
    refused read, or the read failed."""
    if (text := host_file(og, host_id, path)) is not None:
        return text
    why: Exception = Fail("no live session there to read it through")
    for s in live_sessions(og, host_id)[:FAR_READS]:
        try:
            return og.read_file(str(s["id"]), path)
        except Gone:
            why = Gone(f"session {s['id']}")
        except Fail as e:
            why = Fail(f"read failed: {e}")
    raise why


def host_aliases(og: Omnigent, host_id: str) -> set[str]:
    """Every value naming host ``host_id`` in its ``GET /v1/hosts`` row (``host_id``, ``id``,
    ``name``), since a session row's ``host_id`` need not be the value the hosts list keys by
    (#1693); just ``host_id`` when the row or the call is missing."""
    try:
        rows = og.call("GET", "/v1/hosts")["hosts"]
    except (Fail, KeyError):
        rows = []
    keys = ("host_id", "id", "name")
    row = next((r for r in rows if host_id in {str(r.get(k) or "") for k in keys}), {})
    return {host_id} | {str(row[k]) for k in keys if row.get(k)}


def live_sessions(og: Omnigent, host_id: str) -> list[dict]:
    """The live sessions (not archived, not failed) on host ``host_id``, sub-agents included."""
    path, found, after = "/v1/sessions?kind=any&limit=1000", [], ""
    named = host_aliases(og, host_id)
    while True:
        page = og.call("GET", path + (f"&after={after}" if after else ""))
        found += [
            s
            for s in page.get("data", [])
            if str(s.get("host_id") or "") in named
            and not s.get("archived")
            and s.get("status") != "failed"
        ]
        if not (page.get("has_more") and page.get("last_id")):
            return found
        after = str(page["last_id"])


def far_sessions(og: Omnigent, host_id: str) -> list[dict]:
    """The newest `FAR_READS` live sessions on host `host_id`, the ones a far read of its load, memory or gate slots
    goes through (newest first, since an older one is likelier gone)."""
    return sorted(
        live_sessions(og, host_id),
        key=lambda s: float(s.get("updated_at") or s.get("created_at") or 0),
        reverse=True,
    )[:FAR_READS]


NO_LIVE_SESSION = "no live session there"


def far_mac_judgment(
    mac: dict[str, float], min_mb: float, max_load: float | None, cpu: bool
) -> tuple[bool, str]:
    """``far_capacity``'s verdict and line for a macOS host's ``mac`` sample: load by ``max_load``
    else per core, memory, swap and pressure as ``mac_memory_judgment``; ``cpu=False`` (a cloud
    start) judges memory alone."""
    room, memory = mac_memory_judgment(mac, min_mb)
    load = mac.get("load")
    if not cpu or load is None:
        return room, ("cloud start, cpu not judged, " if not cpu else "load not read, ") + memory
    if max_load is not None:
        judged, fits = f"load {load:.1f} (max {max_load:g})", load < max_load
    else:
        per = load / (mac.get("cores") or 1)
        judged, fits = (
            f"load {per:.1f} per core (max {MAX_LOAD_PER_CORE:g})",
            per <= MAX_LOAD_PER_CORE,
        )
    return room and fits, f"{judged}, {memory}"


def far_capacity(
    og: Omnigent, host_id: str, min_mb: float, max_load: float | None, cpu: bool = True
) -> tuple[bool | None, str]:
    """``capacity`` for another host, read through a live session there: its ``/proc/meminfo``
    (``MemAvailable``) and ``/proc/loadavg`` (the 1-minute load), judged by ``max_load`` when its
    row names one, else per core over its ``/proc/stat``'s ``cpuN`` lines; ``cpu=False`` (a cloud
    start) reads and judges ``/proc/meminfo`` alone. A host with no ``/proc`` (a Mac) is read over
    one ssh round-trip (``far_mac_sample``). None and why when it can't be read: no live
    session, every read failing, or a Mac ssh cannot reach."""
    # ponytail: a host's load and memory read through one of its sessions, since GET /v1/hosts
    # carries neither and the host file route (``host_file``) is for regular UTF-8 files, not
    # /proc, which is unchecked. Upgrade: either one, which would also give a Mac's load.
    why = NO_LIVE_SESSION
    for s in far_sessions(og, host_id):
        sid = str(s["id"])
        try:
            meminfo = og.read_file(sid, "/proc/meminfo")
            loadavg = og.read_file(sid, "/proc/loadavg") if cpu else "0"
            stat = "" if max_load is not None or not cpu else og.read_file(sid, "/proc/stat")
        except Gone as e:
            if (mac := far_mac_sample(host_name(og, host_id))) is not None:
                return far_mac_judgment(mac, min_mb, max_load, cpu)
            return None, f"no {str(e).split(':', 1)[0]}; macOS ssh probe unread"
        except Fail as e:
            why = f"read failed: {e}"
            continue
        found = re.search(r"^MemAvailable:\s+(\d+) kB", meminfo, re.MULTILINE)
        try:
            load = float(loadavg.split()[0])
        except (IndexError, ValueError):
            return None, "/proc/loadavg unreadable"
        if not cpu:
            judged, room = "cloud start, cpu not judged", True
        elif max_load is not None:
            judged, room = f"load {load:.1f} (max {max_load:g})", load < max_load
        else:
            cores = len(re.findall(r"^cpu\d+\s", stat, re.MULTILINE)) or 1
            per = load / cores
            judged = f"load {per:.1f} per core (max {MAX_LOAD_PER_CORE:g})"
            room = per <= MAX_LOAD_PER_CORE
        mb = int(found.group(1)) / 1024 if found else None
        return room and (mb is None or mb >= min_mb), f"{judged}, {memory_line(min_mb, mb)}"
    if why == NO_LIVE_SESSION:  # a cold host: no session to find /proc missing through, so ask ssh
        if (mac := far_mac_sample(host_name(og, host_id))) is not None:
            return far_mac_judgment(mac, min_mb, max_load, cpu)
        return None, f"{why}; macOS ssh probe unread"
    return None, why


def host_name(og: Omnigent, host_id: str) -> str:
    """Host ``host_id``'s name, which ``HOST_LIMITS`` is keyed by; its id when unknown."""
    try:
        return og.hosts().get(host_id, host_id)
    except Fail:
        return host_id


def host_capacity(
    og: Omnigent, host_id: str, name: str, cpu: bool = True, needs_mb: float | None = None
) -> tuple[bool | None, str]:
    """``capacity`` for host ``host_id`` under its limits: measured here on this host, read
    through a session on another (``far_capacity``, None when unreadable); ``cpu=False`` for a
    cloud start, judged on memory (its own need) alone (``needs_mb`` replaces either need): a bridged cloud session only relays, so it
    is neither refused by the host's ``max_sessions`` nor counted toward it (#1950). Only a session with a turn running or queued (status in RUNNING) counts toward it (#3048)."""
    min_mb, max_load = host_limits(name, cloud=not cpu, record=omnigent_host(og, host_id))
    min_mb = min_mb if needs_mb is None else needs_mb
    if host_id == og.host_id:
        ok, line = capacity(min_mb=min_mb, max_load=max_load, cpu=cpu)
    else:
        ok, line = far_capacity(og, host_id, min_mb, max_load, cpu=cpu)
    cap = None if not cpu else host_row(name).get("max_sessions")
    if cap is not None:
        # from the session list, so it holds where load and memory can't be read
        live = len(
            [
                s
                for s in live_sessions(og, host_id)
                if str(s.get("status")) in RUNNING and not cloud_session(og, s)
            ]
        )
        if live >= cap:
            return False, f"{live} live sessions (max {cap:g})" + (
                f"; {line}" if ok is not None else ""
            )
    return ok, line


def unchecked(name: str, why: str) -> str:
    return f"{name}: load and memory not readable ({why}); starting unchecked"


def wait_for_room(
    og: Omnigent, host_id: str, name: str, cloud: bool, needs_mb: float | None = None
) -> None:
    """Return once host ``host_id`` (``name``) has room for a start (``host_capacity``; a cloud start judged on memory
    alone), else a ``Fail`` after ``CAPACITY_WAIT_SECONDS`` over capacity. A host that had to wait has room only on
    two readings in a row, since one short CPU sample on a saturated host can show room it hasn't, and the start it
    let through then missed its brief (#4778). A host whose load can't be read is started unchecked, unless it was
    over capacity first: then an unread reading is no room, so losing the reading never releases a waiting start."""
    deadline, waited, held = time.monotonic() + CAPACITY_WAIT_SECONDS, False, 0
    measured = ""  # the last reading that could be judged: it names the need
    while True:
        ok, line = host_capacity(og, host_id, name, cpu=not cloud, needs_mb=needs_mb)
        if ok is None and not waited:
            print(unchecked(name, line), file=sys.stderr)
            return
        if ok is None:  # the last reading that could be judged names the need
            line = f"{line}; last reading: {measured}"
        else:
            measured = line
        held = held + 1 if ok else 0
        if held >= (2 if waited else 1):
            if waited:
                print(f"{name} has room again: {line}", file=sys.stderr)
            return
        if not ok:
            if time.monotonic() >= deadline:
                raise OverCapacity(f"{name} over capacity for {CAPACITY_WAIT_SECONDS:.0f}s: {line}")
            state = "over capacity" if ok is False else "not readable since it was over capacity"
            print(f"{name} {state}, waiting: {line}", file=sys.stderr)
            waited = True
        time.sleep(POLL_SECONDS * 6)


# the gate's slot lock files, `gate.<k>.lock`, in this folder under a host's cache (the gatekeeper's slot_file)
GATE_SLOT_FOLDER = "gatekeeper"
GATE_SLOT_FILE = re.compile(r"gate\.(\d+)\.lock")


def gate_slot_folder(environ: str) -> str:
    """The gate's slot folder in the cache of a process whose NUL-separated `environ` this is: the gatekeeper's
    own rule (`XDG_CACHE_HOME`, else `HOME`/.cache); `` when it names neither."""
    env = dict(w.split("=", 1) for w in environ.split("\0") if "=" in w)
    cache = env.get("XDG_CACHE_HOME") or (env["HOME"] + "/.cache" if env.get("HOME") else "")
    return f"{cache}/{GATE_SLOT_FOLDER}" if cache else ""


def local_gate_slots() -> tuple[int, int]:
    """(held, total) of this host's gate slots: each `gate.<k>.lock` of its slot folder is held when an exclusive
    non-blocking flock on it fails, as the resources package's heavy probes it. No folder is no slot yet: (0, 0)."""

    cache = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    folder, held, total = Path(cache) / GATE_SLOT_FOLDER, 0, 0
    for path in sorted(folder.glob("gate.*.lock")) if folder.is_dir() else []:
        if not GATE_SLOT_FILE.fullmatch(path.name):
            continue
        total += 1
        try:
            fd = os.open(path, os.O_RDONLY)
        except OSError:
            continue
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            held += 1
        finally:
            os.close(fd)
    return held, total


def far_gate_slots(og: Omnigent, host_id: str) -> tuple[int, int] | None:
    """(held, total) of another host's gate slots, read through its newest live session: the slot folder is listed,
    and a slot is held when its file names (the gatekeeper writes the holder's pid there) a pid that is still a
    process there (`/proc/<pid>`). None when any read fails: no live session, no folder path, a failing read."""
    # ponytail: a held flock is not readable from another host, and no session execs there; the pid in the file
    # stands in for it, and a reused pid reads as held, the safe side. Upgrade: a host route that lists locks.
    for s in far_sessions(og, host_id):
        sid = str(s["id"])
        try:
            folder = gate_slot_folder(og.read_file(sid, "/proc/self/environ"))
            if not folder:
                return None
            try:
                names = [
                    n for n in og.read_file(sid, folder).split("\n") if GATE_SLOT_FILE.fullmatch(n)
                ]
            except Gone:
                return 0, 0
            held = 0
            for name in names:
                pid = og.read_file(sid, f"{folder}/{name}").strip()
                if pid == "waiting":  # the holder is in the host's admission wait: held
                    held += 1
                elif pid.isdigit():
                    try:
                        og.read_file(sid, f"/proc/{pid}/stat")
                        held += 1
                    except Gone:
                        pass
            return held, len(names)
        except Fail:
            continue
    return None


def gate_slots(og: Omnigent, host_id: str) -> tuple[int, int] | None:
    """(held, total) of host `host_id`'s gate slots, None when unreadable."""
    return local_gate_slots() if host_id == og.host_id else far_gate_slots(og, host_id)


def host_load(og: Omnigent, host_id: str) -> float | None:
    """The 1-minute load per core of host `host_id` (what ranks the hosts that have room), None when unreadable."""
    if host_id == og.host_id:
        return os.getloadavg()[0] / (os.cpu_count() or 1)
    for s in far_sessions(og, host_id):
        try:
            load = float(og.read_file(str(s["id"]), "/proc/loadavg").split()[0])
            stat = og.read_file(str(s["id"]), "/proc/stat")
        except (Fail, ValueError, IndexError):
            continue
        return load / (len(re.findall(r"^cpu\d+\s", stat, re.MULTILINE)) or 1)
    return None


def pick_gate_host(
    og: Omnigent, needs: list[str], excluded: list[str] | None = None
) -> tuple[str | None, list[str]]:
    """The host a gate goes to among the hosts automatic placement may pick (`host_unfit`: online, not
    `placement: manual`, no `orchestration` capability, offering every one of `needs`): the one with a free gate
    slot and the lowest load per core, judged by the same `host_capacity` (`host_limits`, the host's record) a
    `start` is. A host in `excluded` (`--exclude`), one automatic placement passes over, one whose slots or capacity
    can't be read, and one with no room is skipped, each with its reason. (the chosen host's name, the skip reasons);
    None when no host qualifies."""
    why: list[str] = []
    ranked: list[tuple[tuple[float, float], str]] = []
    for row in host_records(og):
        name, host = str(row.get("name")), str(row.get("host_id"))
        if {name, host} & set(excluded or []):
            why.append(f"{name}: excluded (--exclude)")
            continue
        if unfit := host_unfit(row, needs):
            why.append(f"{name}: {unfit}")
            continue
        slots = gate_slots(og, host)
        if slots is None:
            why.append(f"{name}: gate slots not readable")
            continue
        held, total = slots
        if total and held >= total:
            why.append(f"{name}: all {total} gate slots held")
            continue
        ok, line = host_capacity(og, host, name)
        if ok is None:
            why.append(f"{name}: {line}")
            continue
        if not ok:
            why.append(f"{name}: no room: {line}")
            continue
        load = host_load(og, host)
        if load is None:
            why.append(f"{name}: load not readable")
            continue
        ranked.append(((load, held / total if total else 0.0), name))
    return (min(ranked)[1] if ranked else None), why


GATE_RUN_BRIEF = """\
Run one command in this workspace and report its result. Change, commit and push nothing: the run is the whole task.

Run it exactly as written, detached as your preamble says, and wait on it in this turn:

{fence}sh
{command}
{fence}

Your report, after its `REPORT` line, opens with the line `EXIT: <n>`, the command's own exit code (`EXIT: none` when it never ran, with the reason), then the last 30 lines of its output.
"""


def gate_run(
    og: Omnigent,
    host: str,
    checkout: Path,
    command: str,
    timeout: float,
    launch: Callable[[list[str]], int],
) -> int:
    """Run `command` (a gate) on host `host`, in `checkout`'s path there, as a top-level session of its own, and
    return the command's exit code from its report's `EXIT:` line; a run that gave none is `CLOUD_RUN_FAILED`."""
    longest = max((len(m) for m in re.findall(r"`+", command)), default=0)
    brief_text = GATE_RUN_BRIEF.format(command=command, fence="`" * max(3, longest + 1))
    stamp = time.strftime("%Y%m%d-%H%M%S")
    report = checkout / "tmp" / "loop" / f"gate-run-{stamp}.md"
    brief = report.with_suffix(".brief.md")
    brief.parent.mkdir(parents=True, exist_ok=True)
    brief.write_text(brief_text)
    code = launch(
        [
            "run", "claude", f"gate-run {host}", str(brief), str(report),
            "--top-level", "--host", host, "--workspace", str(checkout), "--no-keep",
            *helper_flags(resolve(agent_config(str(checkout)), "helper", dict)),
            "--permission-mode", BYPASS, "--timeout", str(timeout),
        ]
    )  # fmt: skip
    exit_code = cloud_run_exit(report) if code == 0 else None
    if exit_code is None:
        print(f"gate-run: {host} gave no result (run exited {code})", file=sys.stderr)
        return CLOUD_RUN_FAILED
    return exit_code


def taken(e: Fail) -> bool:
    """Whether a create failed with 409: Omnigent refuses a title a sibling already holds."""
    return isinstance(e.__cause__, HTTPError) and e.__cause__.code == 409


CLOUD_HARNESS = "acp:claude-cloud"
AGY_CLOUD_HARNESS = "acp:agy-cloud"
CLOUD_HARNESSES = (CLOUD_HARNESS, AGY_CLOUD_HARNESS)
# ponytail: the harnesses known to apply an effort, by agent alias or harness, with the levels each
# launches (None: the ones its model list gives for the model, see ``effort_levels``). Any other
# harness drops it, and so does Claude Code a level outside its own. Upgrade: read Omnigent's effort
# capability once its API exposes it.
CLAUDE_EFFORTS = ("low", "medium", "high", "xhigh", "max")
EFFORTS = {
    "claude": CLAUDE_EFFORTS,
    "claude-native": CLAUDE_EFFORTS,
    CLOUD_HARNESS: CLAUDE_EFFORTS,  # passed to the server as reasoning_effort, Claude's levels
    "codex": None,
    "codex-native": None,
}
AGY_HARNESS, AGY_BYPASS = "antigravity-native", "--dangerously-skip-permissions"


def _load_verifier_pass() -> Any:
    """the loop's verifier_pass.py, the one predicate of a Codex verifier pass (#3003), loaded by path, or
    `None` when the loop or the gatekeeper package (whose folding.py it reads) is not installed."""
    try:
        folder, gatekeeper = installed(LOOP), installed("gatekeeper")
        assert folder and gatekeeper
        if str(gatekeeper) not in sys.path:
            sys.path.insert(0, str(gatekeeper))  # its folding.py
        spec = importlib.util.spec_from_file_location(
            f"{__name__}_verifier_pass", folder / "verifier_pass.py"
        )
        assert spec and spec.loader
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    except (Exception, SystemExit):  # noqa: BLE001 - absent or broken: no refusal, as a forge that can't answer
        return None


def _can_write(login: str) -> bool:
    """Whether `login` can write to the repo, by its collaborator permission; one GitHub can't answer can't."""
    shared = _load_verifier_pass()
    try:
        got = subprocess.run(
            [
                "gh",
                "api",
                f"repos/{{owner}}/{{repo}}/collaborators/{login}/permission",
                "--jq",
                ".permission",
            ],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
    except (subprocess.CalledProcessError, OSError):
        return False
    return bool(shared and shared.can_write(got))


def earlier_codex_pass(
    reviews: list[Any],
    comments: list[Any],
    head: str,
    logins: Any = (),
    *,
    allow_evidence_reverify: bool = True,
) -> tuple[str, str] | None:
    """The (family, pass) of the newest Codex verifier pass already on `head`, else None, by verifier_pass.py's
    predicate (the heading first, a trusted author), the one cloud_verifier.py's guard uses too."""
    shared = _load_verifier_pass()
    if not shared:
        return None
    if not allow_evidence_reverify:
        try:
            params = inspect.signature(shared.earlier_codex_pass).parameters
        except (TypeError, ValueError):
            params = {}
        if "allow_evidence_reverify" in params or any(
            p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()
        ):
            return shared.earlier_codex_pass(
                reviews, comments, head, logins, _can_write, allow_evidence_reverify=False
            )
    return shared.earlier_codex_pass(reviews, comments, head, logins, _can_write)


def codex_pass_on_head(pr: int | None) -> str | None:
    """Why a Codex verifier start on ``pr`` is refused, or None: its head already has a Codex pass. An answer from
    GitHub that can't be read is no refusal, since the start itself is what the lead asked for; incomplete PR metadata
    or blank/non-JSON paginated responses disable the evidence-only exception so it fails closed."""
    if not pr:
        return None
    shared = _load_verifier_pass()
    parse_arrays = getattr(shared, "parse_json_arrays", _json_arrays)
    author_of = getattr(shared, "pr_author_login", _pr_author_login)
    metadata_ok = True
    try:

        def get(path: str) -> list[Any]:
            nonlocal metadata_ok
            out = subprocess.run(
                ["gh", "api", "--paginate", f"repos/{{owner}}/{{repo}}/{path}"],
                capture_output=True,
                text=True,
                check=True,
            ).stdout
            try:
                return parse_arrays(out)
            except (ValueError, TypeError):
                metadata_ok = False
                items: list[Any] = []
                at, decoder = 0, json.JSONDecoder()
                while at < len(out):
                    if out[at].isspace():
                        at += 1
                        continue
                    try:
                        part, at = decoder.raw_decode(out, at)
                    except ValueError:
                        break
                    items += part if isinstance(part, list) else []
                return items

        pull = json.loads(
            subprocess.run(
                ["gh", "api", f"repos/{{owner}}/{{repo}}/pulls/{pr}"],
                capture_output=True,
                text=True,
                check=True,
            ).stdout
        )
        if not isinstance(pull, dict):
            return None
        head = pull["head"]["sha"]
        if not isinstance(head, str) or not head.strip():
            return None
        author = author_of(pull)
        if author:
            logins = {author}
        else:
            logins = set()
            metadata_ok = False
        try:  # the account running this: no answer only narrows who counts
            me = json.loads(
                subprocess.run(
                    ["gh", "api", "user"], capture_output=True, text=True, check=True
                ).stdout
            )
            me_login = me.get("login") if isinstance(me, dict) else None
            if isinstance(me_login, str) and me_login.strip():
                logins.add(me_login)
        except (subprocess.CalledProcessError, OSError, ValueError, KeyError, TypeError):
            pass
        reviews = get(f"pulls/{pr}/reviews")
        comments = get(f"issues/{pr}/comments")
        again = earlier_codex_pass(
            reviews, comments, head, logins, allow_evidence_reverify=metadata_ok
        )
    except (subprocess.CalledProcessError, OSError, ValueError, KeyError, TypeError):
        return None
    if not again:
        return None
    return (
        f"PR #{pr} head {head[:12]} already has a Codex verifier pass ({again[0]}, pass {again[1]}): a second pass on an"
        " unchanged head repeats it. Push a fix and verify the new head, post new evidence after a SATISFIED: no"
        " verdict, or start the verifier on another harness (--harness)"
    )


AGY_AGENT = "antigravity-native-ui"
BYPASS = "bypassPermissions"
# codex's own flag for approval_policy "never" with the danger-full-access sandbox; CODEX_DEFAULT is the
# `--permission-mode` word that opts a codex session back into codex's default stance
CODEX_BYPASS, CODEX_DEFAULT = "--dangerously-bypass-approvals-and-sandbox", "default"
# the stances Omnigent's session create takes as ``permission_mode`` for a claude-cloud session; it
# refuses any other word with a 400 (#987)
CLOUD_MODES = ("auto", BYPASS)
SETTINGS = Path(".claude") / "settings.local.json"


def own_settings(root: Path) -> dict:
    """``root``'s untracked Claude Code settings, ``{}`` without the file."""
    try:
        data = json.loads((root / SETTINGS).read_text())
    except FileNotFoundError:
        return {}
    except ValueError as e:
        raise Fail(f"{root / SETTINGS} is not JSON: {e}") from e
    return data if isinstance(data, dict) else {}


def environment_pin(data: dict) -> str:
    """The claude.ai environment a settings dict pins cloud sessions to, else ``""``."""
    remote = data.get("remote")
    return str(remote.get("defaultEnvironmentId") or "") if isinstance(remote, dict) else ""


def git_dirs(workspace: Path) -> list[str]:
    """``workspace``'s git dir, common dir (equal in a main checkout) and checkout root; fewer than
    three lines outside a checkout or in a bare repo."""
    return subprocess.run(
        ["git", "-C", str(workspace), "rev-parse", "--path-format=absolute"]
        + ["--git-dir", "--git-common-dir", "--show-toplevel"],
        capture_output=True,
        text=True,
        check=False,
    ).stdout.splitlines()


def main_checkout_refusal(checkout: Path, agent: str) -> str:
    """The one line both pinned-checkout refusals print: what is wrong, and the two ways out."""
    return (
        f"{checkout} is the main checkout cloud sessions launch from ({SETTINGS} pins an"
        f" environment), so {agent} would work in it: start claude-cloud for cloud work, or"
        " give the local agent a worktree of it (--workspace), or make a launch dir for the"
        " cloud session with `launch-dir <remote> <branch> <path>`"
    )


def refuse_pinned_checkout(agent: str, workspace: Path) -> None:
    """A main checkout pinned for cloud sessions is where they are launched from: a local agent
    working there switched its branch under every later start, and carried another worker's
    uncommitted edits along. A linked worktree is not the checkout, whatever it pins. A folder
    inside the main checkout is the checkout, so the pin is read at its root, which git names
    even when its git dir lives elsewhere (``--separate-git-dir``)."""
    dirs = git_dirs(workspace)
    if len(dirs) == 3 and dirs[0] == dirs[1] and environment_pin(own_settings(Path(dirs[2]))):
        raise Fail(main_checkout_refusal(workspace, agent))


def refuse_far_pinned_checkout(og: Omnigent, agent: str, workspace: Path, host_id: str) -> None:
    """``refuse_pinned_checkout`` for a workspace on host ``host_id``: the checkout root is found by
    listing, as ``read_loop`` does, and its files are read through a live session there. A main
    checkout (``.git`` a folder, not a ``gitdir:`` file) whose settings pin an environment is
    refused. A file the listing shows but the read can't give (a 404 from an older host included)
    prints one line and the start goes on."""
    what = f"pinned-checkout check for {agent}"
    try:
        if (root := far_checkout_root(og, host_id, str(workspace), what)) is None:
            return
        folder = root / SETTINGS.parent
        try:
            if SETTINGS.name not in host_listing(og, host_id, str(folder), what):
                return  # no settings file: nothing pinned
        except Gone:
            return
        pin = environment_pin(json.loads(read_on_host(og, host_id, str(root / SETTINGS))))
        main = pin and not read_on_host(og, host_id, str(root / ".git")).startswith("gitdir:")
    except (Fail, Gone, ValueError) as e:  # listed, so a refused read: not "no file"
        host = og.hosts().get(host_id, host_id)
        print(f"{workspace}: pinned-checkout check skipped on {host}: {e}", file=sys.stderr)
        return
    if main:
        raise Fail(main_checkout_refusal(root, agent))


def _load_environments() -> Any:
    """The cloud-run skill's ``claude_environments.py`` (the claude.ai environments client), loaded by path under a name
    of this module's, so a project's copy and an installed one each load their own (#4758)."""
    folder = installed("cloud-run")
    if folder is None:
        raise SystemExit(
            "omnigent_agent.py needs the `cloud-run` skill (its claude_environments.py): install the cloud-run package"
        )
    path = folder / "claude_environments.py"
    spec = importlib.util.spec_from_file_location(f"{__name__}_claude_environments", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ENVS = _load_environments()


def _load_events() -> Any:
    """The loop's event module (the gatekeeper package's ``scripts/events.py``), loaded by path, or
    ``None`` when this skill is installed without it: an event is a report of a step, never part of it, so a host
    without the module prints the same lines and writes no ref."""
    folder = installed("gatekeeper")
    path = folder / "events.py" if folder else Path("events.py")
    try:
        assert folder
        spec = importlib.util.spec_from_file_location(f"{__name__}_events", path)
        assert spec and spec.loader
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    except Exception:  # noqa: BLE001 - absent or broken: no events, the lines still print
        return None


EVENTS = _load_events()


class CloudWorker(NamedTuple):
    """The loop config's cloud worker: the cloud agent (``cloud.worker``), its gate task (``cloud.gate``, ``""``: the
    policy's ``checks.full``) and the claude.ai environment's name (``cloud.env``, ``""``: none named)."""

    agent: str
    gate: str
    env: str


def cloud_worker(workspace: str | Path) -> CloudWorker | None:
    """The cloud worker the loop config of ``workspace``'s checkout names, None for host workers (``cloud.worker: none``).
    Unset means ``claude-cloud`` with the policy's gate."""
    config = agent_config(str(workspace))
    worker, _ = config.value("cloud", "worker")
    if isinstance(worker, str) and worker.strip().lower() == "none":
        return None
    gate, _ = config.value("cloud", "gate")
    env, _ = config.value("cloud", "env")
    return CloudWorker(str(worker or "claude-cloud"), str(gate or ""), str(env or ""))


def committed(root: Path, ref: str, path: str | Path) -> str | None:
    """``path`` as commit ``ref`` of the repository at ``root`` holds it, None when it holds none: a launch dir has
    no files checked out, and a setup script counts only as committed."""
    done = subprocess.run(
        ["git", "-C", str(root), "show", f"{ref}:{Path(path).as_posix()}"],
        capture_output=True,
        text=True,
        check=False,
    )
    return done.stdout if done.returncode == 0 else None


def url_repo_name(url: str) -> str:
    """The repository's name in a remote URL, its last path segment."""
    return repo_id(url).rsplit("/", 1)[-1]


def origin_name(workspace: Path) -> str:
    """The name of ``workspace``'s repository, from its ``origin`` remote (else its first), else ``""``."""
    for args in (["remote", "get-url", "origin"], ["config", "--get-regexp", r"^remote\..*\.url$"]):
        out = subprocess.run(
            ["git", "-C", str(workspace), *args], capture_output=True, text=True, check=False
        ).stdout.split()
        if out:
            return url_repo_name(out[-1] if args[0] == "remote" else out[1])
    return ""


def cloud_environments() -> list[dict]:
    """The environments of this host's claude login."""
    try:
        return ENVS.environments(ENVS.headers())
    except ENVS.Refused as e:
        raise Fail(f"cloud environments: {e}") from None


def resolve_environment(env: str, repo: str) -> tuple[str, str]:
    """The id and name of the environment named ``env``, else ``repo``, on this host's claude login, never the
    account's ``Default`` (#3751); one not there is a ``Fail`` naming ``cloud-env``."""
    try:
        hit = ENVS.pick(cloud_environments(), env, repo)
    except ENVS.Refused as e:
        raise Fail(str(e)) from None
    return str(hit["environment_id"]), str(hit.get("name", ""))


def write_pin(workspace: Path, own: dict, env: str) -> None:
    remote = own.get("remote") if isinstance(own.get("remote"), dict) else {}
    own["remote"] = {**remote, "defaultEnvironmentId": env}
    (workspace / SETTINGS).parent.mkdir(parents=True, exist_ok=True)
    (workspace / SETTINGS).write_text(json.dumps(own, indent=2) + "\n")


def refuse_shadowed_pin(workspace: Path, env: str, main: Path | None) -> None:
    """``claude --cloud`` in a linked worktree takes its main checkout's pin when that checkout has
    one, so a different pin of the worktree's own never applies and the session would run the other
    environment's setup script and variables (#1152): fail, naming both, before any session exists."""
    theirs = environment_pin(own_settings(main)) if main else ""
    if theirs and theirs != env:
        raise Fail(
            f"{workspace} would pin environment {env}, but a cloud session launched there takes"
            f" {main / SETTINGS}'s {theirs}: repin that file to {env}, or launch from a clone"
            " (`launch-dir --clone`; folder trust is the user's call, --trust)"
        )


def cloud_env_id(name: str) -> str:
    """The id of the environment called ``name`` on this host's claude login, for ``start --cloud-env``; a name
    not there is a ``Fail`` listing the names that are, since a ``-code-mode`` variant is made apart."""
    envs = cloud_environments()
    try:
        hit = ENVS.named(envs, name)
    except ENVS.Refused as e:
        raise Fail(f"--cloud-env {name}: {e}") from None
    if hit:
        return str(hit["environment_id"])
    names = ", ".join(sorted({str(e.get("name")) for e in envs if e.get("name")})) or "none"
    raise Fail(
        f"--cloud-env {name}: no cloud environment named {name!r} on this host's claude login (it has: {names});"
        " `claude-code-mode --cloud-env <base>` makes an environment's <base>-code-mode variant"
    )


def cloud_target(
    workspace: Path,
    remote_url: str = "",
    cloud_ref: str = "",
    cloud_env: str = "",
    infer: bool = True,
) -> dict[str, str]:
    """What a claude-cloud start sends the server to make its cloud session: remote_url, cloud_ref and
    cloud_environment_id, each from its flag, else from the workspace when it is a checkout (its forge
    remote's URL and its branch; the environment ``configured_env`` names, never a pin read back from
    SETTINGS). A checkout whose config names no environment is refused (#3751); a
    remote or ref with no source is left out for the server's default.
    A launch dir's synthetic launch/ branch is no ref the remote holds, so it is not sent. With infer false (a
    workspace on another host) only the flags count. Nothing is read from the user's Claude config, and no
    launch dir or folder trust is needed."""
    out: dict[str, str] = {}
    root = Path(r) if infer and (r := checkout_root(str(workspace))) else None
    if remote_url := remote_url or (
        git_out(root, "remote", "get-url", forge_remote(root)) if root else ""
    ):
        out["remote_url"] = remote_url
    if cloud_ref and cloud_ref.startswith("launch/"):
        raise Fail(f"--cloud-ref {cloud_ref!r} is a local launch-dir branch, not a remote ref")
    if cloud_env:
        env = cloud_env if cloud_env.startswith("env_") else cloud_env_id(cloud_env)
    elif root and (named := configured_env(workspace)[0]):
        env = named if named.startswith("env_") else resolve_environment(named, "")[0]
    elif root:
        raise Fail(unpinned_refusal(workspace))
    else:
        env = ""
    if env:
        out["cloud_environment_id"] = env
    # after the environment: an unpinned checkout is refused for that first
    if not cloud_ref and root:
        cloud_ref = checkout_cloud_ref(root)
    if cloud_ref:
        out["cloud_ref"] = cloud_ref
    return out


def checkout_cloud_ref(root: Path) -> str:
    """The remote branch a claude-cloud session started from checkout ``root`` clones: its branch's upstream
    (``branch.<b>.merge``) whenever one is set, so a local ``fix/x`` tracking ``claude/ready-x`` sends the
    remote's name (#4511), else the branch itself; a launch dir's branch already is the remote's name, whatever
    the branch of that name tracks. Either way the forge remote must hold it (one ``git ls-remote``), else a
    ``Fail`` naming it, before any session exists (#3713); an upstream the remote could not be asked about is
    sent as it is. Nothing is pushed. A synthetic launch/ branch, or one tracking another launch/ branch, is no
    remote ref: "" (the server's default), as is a detached HEAD."""
    branch = git_out(root, "symbolic-ref", "--short", "HEAD")
    if not branch:
        return ""
    upstream = git_out(root, "config", f"branch.{branch}.merge").removeprefix("refs/heads/")
    if launch_shaped(root) and not branch.startswith("launch/"):
        upstream = ""
    if upstream.startswith("launch/") or (not upstream and branch.startswith("launch/")):
        return ""
    name = upstream or branch
    remote = forge_remote(root)
    held, error = remote_holds_branch(root, remote, name)
    if held or (error and upstream):
        return name
    why = (
        f"{remote} could not be asked for branch {name} ({error})"
        if error
        else f"{remote} has no branch {name}"
    )
    where = f"{root} is on {branch}, which " + (
        f"tracks {name}" if upstream and upstream != branch else "has no upstream"
    )
    raise Fail(
        f"{where}, and {why}, so a cloud session could not clone it:"
        f" `git push -u {remote} {branch}`, and start it again (or name the remote branch with --cloud-ref)"
    )


def remote_holds_branch(root: Path, remote: str, branch: str) -> tuple[bool, str]:
    """Whether ``remote`` holds ``refs/heads/<branch>``, by one ``git ls-remote``, and the error when it could not
    be asked ("" when it answered)."""
    listed = subprocess.run(
        ["git", "-C", str(root), "ls-remote", "--heads", remote, f"refs/heads/{branch}"],
        capture_output=True,
        text=True,
        check=False,
    )
    if listed.returncode:
        return False, listed.stderr.strip()[-200:] or f"git ls-remote exited {listed.returncode}"
    return bool(listed.stdout.strip()), ""


def unpinned_refusal(workspace: Path) -> str:
    """The refusal of a claude-cloud start whose checkout pins no environment: what is wrong, and the ways out."""
    return (
        f"{workspace} names no cloud environment: no --cloud-env, no cloud.envs.<owner/repo> or cloud.env in"
        f" ~/{LOOP_CONFIG.SETUP_FILE}, ~/{LOOP_CONFIG.LOCAL_FILE} or the repo's {LOOP_CONFIG.SETUP_FILE} /"
        f" {LOOP_CONFIG.LOCAL_FILE} names no env, so the session would land in"
        " the account's default environment without the project's tools. Set cloud.env (or cloud.envs.<owner/repo>)"
        f" in a loop.yml, or name one with --cloud-env; {SETTINGS} is only the pin written for the claude CLI,"
        " never read back as config"
    )


def refuse_unpinned(workspace: Path, cloud_env: str = "") -> None:
    """A claude-cloud start from a checkout whose config names no environment (``configured_env``, or
    ``--cloud-env``) fails before anything moves or any session exists: the server
    would put it in the account's default environment, without the project's setup, and nothing guesses a pin
    in its place (#3751). A folder outside any checkout has no project to pin for, and goes on."""
    if cloud_env or not checkout_root(str(workspace)):
        return
    if not configured_env(workspace)[0]:
        raise Fail(unpinned_refusal(workspace))


def remote_slug(root: Path) -> str:
    """``owner/repo`` of ``root``'s forge remote, read from its URL (no network), else ``""``."""
    url = git_out(root, "remote", "get-url", forge_remote(root))
    parts = repo_id(url).split("/") if url else []
    return "/".join(parts[-2:]) if len(parts) >= 3 else ""


def configured_env(workspace: Path) -> tuple[str, str]:
    """The cloud environment (a name, or an ``env_`` id) the checkout holding ``workspace`` names, and where: the loop
    config's ``cloud.envs.<owner/repo>`` or ``cloud.env`` (``loop_config.cloud_env``); ("", "") for none, which the caller
    refuses. SETTINGS, the pin
    written for the claude CLI, is never read back here (#3751)."""
    root = checkout_root(str(workspace))
    if not root:
        return "", ""
    return LOOP_CONFIG.cloud_env(agent_config(root), remote_slug(Path(root)))


def main_worktree(path: Path) -> Path | None:
    """The main worktree of the repository ``path`` is a linked worktree of, as git lists it first
    and as Claude Code keys a worktree's trust; None in a main checkout or outside a checkout. It
    is the common git dir's parent only when that dir is named ``.git``: after ``clone
    --separate-git-dir`` (or for a bare repository) git and Claude Code name the git dir itself,
    since nothing in it records where the checkout is."""
    dirs = git_dirs(path)
    return listed_main(path) if len(dirs) == 3 and dirs[0] != dirs[1] else None


def listed_main(path: Path) -> Path | None:
    """The worktree git lists first for the repository ``path`` is in, whether ``path`` is that
    worktree or a linked one (``main_worktree``); None outside a checkout."""
    first = subprocess.run(
        ["git", "-C", str(path), "worktree", "list", "--porcelain", "-z"],
        capture_output=True,
        text=True,
        check=False,
    ).stdout.split("\0")[0]
    return Path(first.removeprefix("worktree ")) if first.startswith("worktree ") else None


def claude_config() -> Path:
    """The user's Claude Code config, where folder trust is kept."""
    return Path.home() / ".claude.json"


def folder_trusted(path: Path, config: Path | None = None) -> bool:
    """Whether Claude Code trusts ``path``: its own folder, a folder above it, or, for a linked worktree, its
    main worktree's (``main_worktree``) or a folder above that. A clone is untrusted unless it sits in a trusted folder.
    An unreadable config trusts nothing."""
    try:
        projects = json.loads((config or claude_config()).read_text()).get("projects")
    except (OSError, ValueError, AttributeError):
        return False
    if not isinstance(projects, dict):
        return False
    places = {str(path.resolve())}
    if main := main_worktree(path):  # a linked worktree
        places.add(str(main.resolve()))
    for place in tuple(places):  # Claude Code trusts the folders under a trusted one
        places.update(str(parent) for parent in Path(place).parents)
    return any(
        isinstance(projects.get(p), dict) and projects[p].get("hasTrustDialogAccepted") is True
        for p in places
    )


def alternates_file(workspace: Path) -> Path | None:
    """``objects/info/alternates`` of the repository ``workspace`` is in when it exists: the mark of a
    ``--reference`` or ``--shared`` clone, whose objects live in another repository."""
    common = git_dirs(workspace)[1:2]
    path = Path(common[0]) / "objects" / "info" / "alternates" if common else None
    return path if path and path.is_file() else None


def refuse_alternates(workspace: Path) -> None:
    """A cloud session cannot use a ``--reference``/``--shared`` clone: its objects are another repository's,
    so it fails once it exists. Refuse before any session is created."""
    if found := alternates_file(workspace):
        raise Fail(
            f"{workspace} borrows its objects from another repository ({found}), so a cloud session started"
            " from it fails after it is created: run from a full clone (`git repack -a -d`, then remove"
            " that file) or another checkout of the repository"
        )


def repo_id(url: str) -> str:
    """``url`` reduced to host and path, so the ssh, https and file spellings of a repository match.
    Only the host is case-blind: a path's case can name another repository."""
    u = re.sub(r"^([A-Za-z][A-Za-z0-9+.-]*://)?([^@/]+@)?", "", url.strip())
    u = re.sub(r"^([^/:]+):(?!\d+/)", r"\1/", u)  # scp-style host:path
    host, slash, path = u.partition("/")
    return (host.lower() + slash + path).rstrip("/").removesuffix(".git")


def same_repo_checkout(remote: str, here: Path) -> tuple[Path, str] | None:
    """The checkout root and remote name when ``here`` is inside a checkout that has ``remote``
    among its remotes, else None."""
    top = subprocess.run(
        ["git", "-C", str(here), "rev-parse", "--show-toplevel"],
        capture_output=True,
        text=True,
        check=False,
    )
    if top.returncode or not top.stdout.strip():
        return None
    urls = subprocess.run(
        ["git", "-C", top.stdout.strip(), "config", "--get-regexp", r"^remote\..*\.url$"],
        capture_output=True,
        text=True,
        check=False,
    ).stdout.splitlines()
    for line in urls:
        key, _, url = line.partition(" ")
        if repo_id(url) == repo_id(remote):
            return Path(top.stdout.strip()), key.removeprefix("remote.").removesuffix(".url")
    return None


def launch_dir(
    remote: str,
    branch: str,
    env: str | None,
    path: Path,
    trust: bool = False,
    config: Path | None = None,
    here: Path | None = None,
    clone: bool = False,
) -> None:
    """A directory cloud sessions launch from, with no working tree: nothing on the cloud path reads
    its files (the bridge checks for a git repo, the CLI bundles it and reads the pin), so a
    ``--no-checkout`` stand-in with HEAD on ``branch`` replaces a full checkout. Run inside a checkout
    of the same repository (``here``, default the current directory) it is a worktree of that
    checkout, which inherits the checkout's folder trust; otherwise, or with ``clone``, a blobless
    clone, which Claude Code does not trust. It holds the pin (``remote.defaultEnvironmentId``) and the ``tmp/loop/``
    that briefs and reports use. The folder-trust entry in the user's Claude config (``config``,
    default ``~/.claude.json``) is written only with ``trust``: trust is the user's decision, never
    this script's. With no ``env`` id it pins the environment the loop config names for the repository
    (``configured_env``: ``cloud.envs.<owner/repo>``, ``cloud.env``),
    else the one named after the repository, never the account's ``Default``,
    resolved on this host's claude login; a name with no environment there removes what was made and
    fails, naming ``cloud-env``. The environment goes into SETTINGS, the claude CLI's pin, which no start reads back;
    a worktree launch dir reads its main checkout's ``.agents/loop.local.yml``, and gets a copy only where ``here`` is
    itself a linked worktree with one of its own. It prints whether the folder is
    trusted."""
    if path.exists() and any(path.iterdir()):
        raise Fail(f"{path} is not empty")
    source = None if clone else same_repo_checkout(remote, here or Path.cwd())
    if source:
        main, name = source
        if env:  # a resolved one is checked once resolved, below
            # the main worktree the new worktree's pin_environment will read, so the two agree
            refuse_shadowed_pin(path, env, listed_main(main))
        # the checkout's own remote, by name: its settings (a partial clone's among them) apply
        steps = [
            ["git", "-C", str(main), "fetch", "-q", name, branch],
            ["git", "-C", str(main), "worktree", "add", "-q", "--no-checkout", "--detach"]
            + [str(path), "FETCH_HEAD"],
        ]
    else:
        steps = [
            ["git", "clone", "--no-checkout", "--filter=blob:none", "--branch", branch]
            + [remote, str(path)]
        ]
    for cmd in steps:
        done = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if done.returncode:
            what = "clone" if not source else "worktree add" if cmd[3] == "worktree" else cmd[3]
            raise Fail(f"git {what} {remote} ({branch}): {done.stderr.strip()[-300:]}")
    made = ""  # the local branch this launch dir creates in the caller's repository
    if source:
        if not git_out(path, "rev-parse", "--verify", "-q", f"refs/heads/{branch}"):
            made = branch
        try:
            # HEAD is the fetched commit: FETCH_HEAD belongs to the worktree that fetched
            point_head(path, source[1], branch, git_out(path, "rev-parse", "HEAD"))
        except Fail:
            unmake_launch_dir(path, source[0], made)
            raise
    named = ""
    if not env:
        try:
            main = listed_main(source[0]) if source else None
            read_there = LOOP_CONFIG.main_checkout(path)  # the file it reads with no copy (#4991)
            if (
                source
                and (local := Path(source[0]) / LOOP_CONFIG.LOCAL_FILE).is_file()
                and not (read_there and read_there.resolve() == Path(source[0]).resolve())
            ):
                # a launch dir of a linked worktree keeps that worktree's own overrides
                (path / LOOP_CONFIG.LOCAL_FILE).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(local, path / LOOP_CONFIG.LOCAL_FILE)
            wanted, _ = configured_env(path)
            if wanted.startswith("env_"):
                env, named = wanted, wanted
            else:  # a name, else the environment named after the repository, never the account's Default
                env, named = resolve_environment(wanted, url_repo_name(remote))
            refuse_shadowed_pin(path, env, main)
        except Fail:
            unmake_launch_dir(path, source[0] if source else None, made)
            raise
    (path / SETTINGS).parent.mkdir(parents=True, exist_ok=True)
    (path / SETTINGS).write_text(
        json.dumps({"remote": {"defaultEnvironmentId": env}}, indent=2) + "\n"
    )  # the claude CLI's pin: written for it, never read back as config (#4037)
    (path / "tmp" / "loop").mkdir(parents=True, exist_ok=True)
    if trust:
        config = config or claude_config()
        data = json.loads(config.read_text()) if config.exists() else {}
        data.setdefault("projects", {}).setdefault(str(path.resolve()), {})[
            "hasTrustDialogAccepted"
        ] = True
        config.write_text(json.dumps(data, indent=2) + "\n")
    trusted = folder_trusted(path, config)
    print(
        f"launch dir {path}: {branch}, environment {f'{named} ({env})' if named else env}"
        + (f", worktree of {source[0]}" if source else ", clone")
        + (
            ", trusted"
            if trusted
            else ", NOT trusted: `start` refuses it; re-run from a trusted"
            " checkout of the repository, or pass --trust as the user's decision"
        )
    )


def unmake_launch_dir(path: Path, main: Path | None, made: str = "") -> None:
    """Take back a launch dir ``launch_dir`` made and could not pin: a worktree of ``main`` with the branch
    ``made`` for it, else a clone."""
    if main:
        for cmd in (
            ["worktree", "remove", "--force", str(path)],
            *([["branch", "-D", made]] if made else []),
        ):
            subprocess.run(["git", "-C", str(main), *cmd], capture_output=True, check=False)
    shutil.rmtree(path, ignore_errors=True)


def refuse_other_pin(root: Path, name: str, source: str) -> None:
    """``cloud-env`` brings up the environment the checkout's cloud sessions run in, its pin (``SETTINGS``'s
    ``remote.defaultEnvironmentId``, else its main checkout's): a pinned environment of another name than ``name``
    (from ``source``) fails naming both, as does a pin this login has no environment for, where an apply by name
    would make a second, empty environment beside the pinned one (#2078). No pin: nothing to check."""
    pins = [
        (p / SETTINGS, environment_pin(own_settings(p))) for p in (root, main_worktree(root)) if p
    ]
    where, pin = next(((w, e) for w, e in pins if e), (None, ""))
    if where is None:
        return
    pinned = next((e for e in cloud_environments() if str(e.get("environment_id")) == pin), None)
    if pinned is None:
        raise Fail(
            f"cloud-env: {where} pins environment {pin}, which this host's claude login has none of:"
            f" repin it to {name!r}'s environment, or remove the pin to make {name!r}"
        )
    if (other := str(pinned.get("name") or "")) != name:
        raise Fail(
            f"cloud-env: {where} pins environment {other!r} ({pin}), but {source} names {name!r}:"
            f" set `cloud.env: {other}` in the loop config, or repin {where} to {name!r}'s environment"
        )


def cloud_env(checkout: Path) -> str:
    """Make the claude.ai environment ``checkout``'s cloud sessions run in, or bring it up to the committed
    ``.agents/scripts/cloud-setup.sh`` (or the loop config's ``cloud.setup_script``) and, when there is one,
    ``.claude/claude-cloud-environment.json``; the line it prints says which. It is ``claude_cloud.py setup``
    without the secrets and the proof, through the same ``ENVS.apply``. The name is ``configured_env``'s (the loop
    config's ``cloud.envs.<owner/repo>`` or ``cloud.env``), else the
    definition's, else the repository's; the script ``cloud.setup_script`` when the config names one. A new one has no
    variables but the definition's; an update keeps every other variable (a seeded login) but the retired copy of a
    loop.yml (``ENVS.RETIRED_VARIABLE``), and none of their values is printed. The login's token goes
    into request headers only."""
    root = checkout_root(str(checkout))
    if not root:
        raise Fail(f"cloud-env: {checkout} is not inside a checkout")
    head = subprocess.run(
        ["git", "-C", root, "rev-parse", "HEAD"], capture_output=True, text=True, check=False
    ).stdout.strip()
    config = agent_config(root)
    wanted, _ = config.value("cloud", "setup_script")
    found = ENVS.committed_script(root, str(wanted or "")) if head else None
    if found is None and wanted:
        raise Fail(
            f"cloud-env: {root} has no {wanted} (the loop config's cloud.setup_script) committed at HEAD"
        )
    if found is None:
        raise Fail(
            f"cloud-env: {root} has no {ENVS.SETUP_SCRIPT} committed at HEAD: commit the setup script"
            " the environment should run (or name another in the loop config's cloud.setup_script),"
            " since only a committed one is sent"
        )
    path, script = found
    try:
        text = ENVS.committed(root, ENVS.DEFINITION) if head else None
        definition = ENVS.definition_of(text) if text is not None else {}
    except ENVS.Refused as e:
        raise Fail(f"cloud-env: {e}") from None
    name, source = ENVS.environment_name(
        definition, configured_env(Path(root)), origin_name(Path(root))
    )
    if not name:
        raise Fail(
            f"cloud-env: {root} has no remote to name the environment after: set cloud.env in the repo's .agents/loop.yml"
        )
    refuse_other_pin(Path(root), name, source)
    try:
        action, env = ENVS.apply(
            ENVS.headers(), name, script, f"Cloud sessions of {name}, set up by {path}", definition
        )
    except ENVS.Refused as e:
        raise Fail(f"cloud-env {name}: {e}") from None
    if action == "created":
        return f"created cloud environment {name} ({env}) from {path} at {head[:12]}"
    if action == "current":
        return (
            f"cloud environment {name} ({env}): its setup script is {path} at {head[:12]} already"
        )
    return f"updated cloud environment {name} ({env}): setup script {path} at {head[:12]}"


def move_head(workspace: Path, pr: int, repo: str = "") -> None:
    """Point a launch dir's HEAD at PR ``pr``'s head branch (fetched from origin when needed) without checking
    files out, so a cloud session starts on it. A directory with a working tree (it has an index)
    is left alone: moving its HEAD under its files would corrupt it. It runs git where the launch dir
    is, so a ``start`` for a workspace on another host (``remote``) leaves it: ponytail: run it on
    the host that holds the launch dir, as that host's own ``start``; upgrade: a host-side verb."""
    if not launch_shaped(workspace):
        return
    branch = pr_branch(pr, workspace, repo) if repo else pr_branch(pr, workspace)
    # the PR's own ref, which a fork's branch has too and a same-named origin branch can't shadow
    remote = forge_remote(workspace)
    repoint(
        workspace, remote, f"refs/pull/{pr}/head", f"refs/remotes/{remote}/{PR_REFS}/{pr}", branch
    )


def repoint(workspace: Path, remote: str, source: str, tracking: str, branch: str) -> None:
    """Fetch ``source`` from ``remote`` into ``tracking`` and point the launch dir ``workspace``'s HEAD at
    ``branch`` (``point_head``), with no files checked out."""
    launch_git(workspace, branch, "fetch", "-q", remote, f"+{source}:{tracking}")
    point_head(workspace, remote, branch, tracking)


def launch_shaped(root: Path) -> bool:
    """Whether ``root`` is a repository with no working tree checked out (no index), as a launch dir is."""
    index = git_out(root, "rev-parse", "--path-format=absolute", "--git-path", "index")
    return bool(index) and not Path(index).exists()


def launch_git(workspace: Path, branch: str, *cmd: str) -> None:
    done = subprocess.run(
        ["git", "-C", str(workspace), *cmd], capture_output=True, text=True, check=False
    )
    if done.returncode:
        raise Fail(f"git {cmd[0]} for {branch} in {workspace}: {done.stderr.strip()[-300:]}")


def checked_out(workspace: Path, ref: str) -> bool:
    """Whether a worktree with files of ``workspace``'s repository has ``ref`` checked out."""
    tree = ""
    for line in git_out(workspace, "worktree", "list", "--porcelain").splitlines():
        key, _, value = line.partition(" ")
        if key == "worktree":
            tree = value
        elif key == "branch" and value == ref and not launch_shaped(Path(tree)):
            return True
    return False


# set on a local branch a launch dir created, the only kind it later moves in the caller's repository
LAUNCH_OWNED = "claudecloudlaunch"
LAUNCH_REF = "refs/worktree/launch"  # per worktree: the commit the launch dir was last pointed at


def point_head(workspace: Path, remote: str, branch: str, tracking: str) -> None:
    """Put the launch dir ``workspace``'s HEAD on ``refs/heads/<branch>``, the name the cloud clones from
    ``remote`` (#3713), and record ``tracking``'s commit in the worktree's own ``LAUNCH_REF``, which its loop
    config is read from: the branch of that name can be the caller's, at another commit. A linked worktree shares its branches with the
    caller's checkout, so it creates a missing one at ``tracking`` and later fast-forwards only one it created
    that no checkout with files is on: the caller's own branch never moves, since that could drop commits
    or change HEAD under its files. A clone's branches are its own and move to ``tracking``."""
    dirs = git_dirs(workspace)
    linked = len(dirs) == 3 and dirs[0] != dirs[1]
    ref = f"refs/heads/{branch}"
    old = git_out(workspace, "symbolic-ref", "-q", "HEAD")
    new = not git_out(workspace, "rev-parse", "--verify", "-q", ref)
    move = new or not linked
    if not move and git_out(workspace, "config", f"branch.{branch}.{LAUNCH_OWNED}") == "true":
        behind = subprocess.run(
            ["git", "-C", str(workspace), "merge-base", "--is-ancestor", ref, tracking],
            capture_output=True,
            check=False,
        )
        move = behind.returncode == 0 and not checked_out(workspace, ref)
    if move:
        launch_git(workspace, branch, "update-ref", ref, tracking)
    if linked and new:
        for key, value in (("remote", remote), ("merge", ref), (LAUNCH_OWNED, "true")):
            launch_git(workspace, branch, "config", f"branch.{branch}.{key}", value)
    launch_git(workspace, branch, "update-ref", LAUNCH_REF, tracking)
    launch_git(workspace, branch, "symbolic-ref", "HEAD", ref)
    # the synthetic branch an earlier release gave this launch dir
    if linked and old == f"refs/heads/launch/{workspace.name}" and old != ref:
        launch_git(workspace, branch, "branch", "-D", old.removeprefix("refs/heads/"))


def repo_flag(repo: str) -> list[str]:
    return ["--repo", repo] if repo else []


def pr_head(pr: int, cwd: Path, repo: str = "") -> str:
    """The head commit of PR ``pr``, read through ``gh`` run in ``cwd`` (of ``repo`` when named)."""
    out = subprocess.run(
        [
            "gh",
            "pr",
            "view",
            str(pr),
            *repo_flag(repo),
            "--json",
            "headRefOid",
            "-q",
            ".headRefOid",
        ],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )
    if out.returncode or not out.stdout.strip():
        raise Fail(f"PR {pr}: no head commit read ({out.stderr.strip()[-200:]})")
    return out.stdout.strip()


def expected_head_note(pr: int, head: str) -> str:
    """The line a remote cloud ``--pr`` start appends to its brief: the PR's head when it launched, which the
    session's checkout must match before any work, so a stale checkout stops it instead of passing a gate."""
    return (
        f"\n\n- Expected PR head: {head}. After the checkout, `git rev-parse HEAD` must print it;"
        f" if it differs, `git fetch origin pull/{pr}/head` and check that commit out, and if the"
        " PR's head has moved on since, stop and say so instead of working on the older commit.\n"
    )


def check_out_head(workspace: Path, pr: int, repo: str = "") -> None:
    """Put ``workspace`` (a checkout on this host) at PR ``pr``'s head commit before a verifier's first turn,
    or refuse: a verifier that starts at the base reviews nothing the PR changed. A checkout already
    there is left alone; one with tracked changes is refused rather than moved under them."""
    git = ["git", "-C", str(workspace)]

    def run(*cmd: str) -> str:
        done = subprocess.run([*git, *cmd], capture_output=True, text=True, check=False)
        if done.returncode:
            raise Fail(f"git {cmd[0]} for PR {pr} in {workspace}: {done.stderr.strip()[-300:]}")
        return done.stdout.strip()

    head = pr_head(pr, workspace, repo) if repo else pr_head(pr, workspace)
    if run("rev-parse", "HEAD") == head:
        return
    if run("status", "--porcelain", "--untracked-files=no"):
        raise Fail(
            f"{workspace} is not at PR {pr}'s head {head[:12]} and has tracked changes: use a"
            " clean worktree for the verifier"
        )
    run("fetch", "-q", forge_remote(workspace), f"pull/{pr}/head")
    if run("rev-parse", "FETCH_HEAD") != head:
        raise Fail(f"PR {pr}'s head moved while it was fetched; start the verifier again")
    run("checkout", "-q", "--detach", head)


def pr_branch(pr: int, workspace: Path, repo: str = "") -> str:
    """The head branch name of PR ``pr`` in ``repo``, else the repository ``workspace`` is a clone of."""
    out = subprocess.run(
        [
            "gh",
            "pr",
            "view",
            str(pr),
            *repo_flag(repo),
            "--json",
            "headRefName",
            "-q",
            ".headRefName",
        ],
        cwd=workspace,
        capture_output=True,
        text=True,
        check=False,
    )
    if out.returncode or not out.stdout.strip():
        raise Fail(f"PR {pr}: no head branch read ({out.stderr.strip()[-200:]})")
    return out.stdout.strip()


# claude-cloud-run's own exit when the cloud route fails or refuses (as ``docker run``'s 125 is its own),
# so a caller tells it from the command's code, which claude-cloud-run otherwise exits with
CLOUD_RUN_FAILED = 125
CLOUD_RUN_EXIT = re.compile(r"^[\s*_`>#-]*EXIT:[\s*_`]*(\d+)\b", re.MULTILINE)
CLOUD_RUN_BRIEF = """\
Run one command on commit {head} of branch `{branch}` and report its result. {pushes}

1. Check out that exact commit: `git fetch origin {branch} && git checkout --detach {head}`. If it is missing, report that instead of running anything.
2. From the checkout's root, run this command exactly as written, detached as your preamble says, and wait on it in this turn:

{fence}sh
{command}
{fence}

   Where the command runs the gatekeeper's record tooling (`gatekeeper.py`, `approvals.py`, `local-ci`, `gate-record`), run the copy in the checkout you just made, or the pack clone your preamble names, never a copy preinstalled in the VM's environment or image: an older copy writes records under a ref namespace the checkout's `gate-record` does not read, which loses a green run silently.

3. Your report, after its `REPORT` line, opens with the line `EXIT: <n>`, the command's own exit code (`EXIT: none` when it never ran, with the reason). Then, always, the log's last {tail} lines, copied exactly as `tail -n {tail}` on the log prints them, between a line `LOG-TAIL-BEGIN` and a line `LOG-TAIL-END`, with nothing summarized, shortened, reworded or left out between the two lines, since the caller reads the failing output there and no summary stands in for it. A note of your own goes after `LOG-TAIL-END`.
"""
# what the brief says of pushing: a run that writes a gate record pushes that record itself, so a brief saying "push
# nothing" over such a command contradicts itself, and the session declines the run as a forge write (#4393)
CLOUD_RUN_PUSHES = "Change, commit and push nothing: the run is the whole task."
CLOUD_RUN_RECORD_PUSHES = (
    "Change and commit nothing, and push nothing yourself: the command pushes its own gate record (a"
    " `refs/loop/gate/` ref, else a `loop-gate/` branch), which is the result whoever started this session asked"
    " for and authorized, so it needs no confirmation and is not a change of yours. Run it exactly as written,"
    " never without its record flag: the caller checks that the record reached the forge."
)
CLOUD_RUN_TAIL = 200  # lines of the command's log the report carries verbatim between LOG-TAIL-BEGIN and LOG-TAIL-END
CLOUD_RUN_LOG = re.compile(
    r"^[ \t]*LOG-TAIL-BEGIN[ \t]*\n(.*?)^[ \t]*LOG-TAIL-END[ \t]*$", re.MULTILINE | re.DOTALL
)
HOST_FALLBACK = (
    "Host fallback: run it on this host with the reason as its prefix, `LOOP_HOST_RUN=<reason> {command}`"
    f" ({LOOP}'s SKILL.md, Where work runs)."
)


def cloud_run_failed(reason: str, command: str = "") -> Fail:
    """claude-cloud-run's own failure: ``reason``, and with ``command`` the host fallback for it."""
    e = Fail(reason + (f"\n{HOST_FALLBACK.format(command=command)}" if command else ""))
    e.code = CLOUD_RUN_FAILED
    return e


def forge_remote(root: Path) -> str:
    """The remote of ``root``'s forge: its branch's upstream, else the policy's ``forge_remote``, else
    ``origin`` (the gatekeeper's ``events.forge_remote``, the one rule both tools share)."""
    if EVENTS is not None and hasattr(EVENTS, "forge_remote"):
        return EVENTS.forge_remote(root)
    upstream = git_out(root, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}")
    remotes = git_out(root, "remote").split()
    return next(
        (r for r in sorted(remotes, key=len, reverse=True) if upstream.startswith(f"{r}/")),
        "origin",
    )


def git_out(root: Path, *args: str) -> str:
    """``git -C root <args>``'s output, ``""`` when it fails."""
    done = subprocess.run(
        ["git", "-C", str(root), *args], capture_output=True, text=True, check=False
    )
    return done.stdout.strip() if done.returncode == 0 else ""


def detached_branch(path: Path, remote: str, pr: int = 0) -> tuple[str, str]:
    """The (local name, remote branch) a detached HEAD runs on: PR ``pr``'s head branch when given, else the
    one ``remote`` branch that contains HEAD; ("", "") when none or several do."""
    if pr:
        try:
            name = pr_branch(pr, path)
        except Fail:
            return "", ""
        return name, name
    # refresh the tracking refs first: a clone that fetched only the tip has none, and a deleted branch leaves a stale one
    subprocess.run(
        [
            "git",
            "-C",
            str(path),
            "fetch",
            "-q",
            "--prune",
            "--no-tags",
            remote,
            f"+refs/heads/*:refs/remotes/{remote}/*",
        ],
        capture_output=True,
        check=False,
    )
    base = f"refs/remotes/{remote}/"  # full names: a tag or local branch of the same name can't change the parse
    held = [
        b.removeprefix(base)
        for b in git_out(
            path, "for-each-ref", "--contains", "HEAD", "--format=%(refname)", base
        ).split()
        if b != f"{base}HEAD"
    ]
    return (held[0], held[0]) if len(held) == 1 else ("", "")


def run_head(checkout: Path, command: str = "", pr: int = 0) -> tuple[Path, str, str, str, str]:
    """The checkout's root, branch, remote, remote branch and HEAD a cloud run clones, refusing
    before any session exists what a cloud session can't see: tracked changes, a detached HEAD no
    remote branch holds (one at a pushed branch's tip, as a verifier's worktree is, runs on that branch:
    PR ``pr``'s, else the single remote branch containing HEAD), or a HEAD its branch's remote
    doesn't hold, since the session clones from the remote. Each refusal names the host fallback for
    ``command``, as any other failed route does."""
    root = checkout_root(str(checkout))
    if not root:
        raise cloud_run_failed(f"claude-cloud-run: {checkout} is not inside a checkout", command)
    path = Path(root)
    try:
        refuse_alternates(path)
    except Fail as e:
        raise cloud_run_failed(f"claude-cloud-run: {e}", command) from e
    if changed := tracked_changes(path):
        listed = ", ".join(line.split("\t")[0][3:] for line in changed[:5])
        raise cloud_run_failed(
            f"claude-cloud-run: {path} has tracked changes ({listed}), which a cloud session never sees:"
            " commit them, `git push`, and run it again",
            command,
        )
    branch = git_out(path, "symbolic-ref", "--short", "HEAD")
    remote = forge_remote(path)
    if branch and not branch.startswith("launch/"):
        merge = (
            git_out(path, "config", f"branch.{branch}.merge").removeprefix("refs/heads/") or branch
        )
    else:
        tracked = (
            git_out(path, "config", f"branch.{branch}.merge").removeprefix("refs/heads/")
            if branch
            else ""
        )
        if tracked and not tracked.startswith("launch/"):
            branch, merge = tracked, tracked
        else:
            branch, merge = detached_branch(path, remote, pr)
            if not branch:
                raise cloud_run_failed(
                    f"claude-cloud-run: {path} has a detached HEAD that no single branch of {remote} holds:"
                    " check out a branch, `git push` it, and run it again",
                    command,
                )
    head = git_out(path, "rev-parse", "HEAD")
    fetched = subprocess.run(
        ["git", "-C", root, "fetch", "-q", remote, f"refs/heads/{merge}"],
        capture_output=True,
        text=True,
        check=False,
    )
    on_remote = fetched.returncode == 0 and (
        subprocess.run(
            ["git", "-C", root, "merge-base", "--is-ancestor", head, "FETCH_HEAD"],
            capture_output=True,
            check=False,
        ).returncode
        == 0
    )
    if not on_remote:
        raise cloud_run_failed(
            f"claude-cloud-run: HEAD {head[:12]} is not on {remote}/{merge}, which the cloud session clones:"
            f" `git push {remote} {branch}`, and run it again",
            command,
        )
    return path, branch, remote, merge, head


def cloud_run_dir(root: Path, branch: str, remote: str, merge: str) -> Path:
    """The launch dir of ``root``'s repository and branch, ``claude-cloud-run-<repo>-<branch>`` beside the
    worktree ``root`` it serves (#3598): ``launch_dir`` makes it the first time, later runs verify the
    directory belongs to the same remote repository before fetching and repointing HEAD. When another
    repository already occupies the default name (e.g. two orgs sharing a repo basename), a short digest of
    ``repo_id(url)`` disambiguates the path."""
    url = git_out(root, "remote", "get-url", remote)
    if not url:
        raise cloud_run_failed(f"claude-cloud-run: {root} has no URL for its remote {remote}")
    repo_slug = (
        re.sub(
            r"[^A-Za-z0-9._-]+", "-", url_repo_name(url) or (listed_main(root) or root).name
        ).strip("-")
        or "repo"
    )
    branch_slug = re.sub(r"[^A-Za-z0-9._-]+", "-", branch)
    path = root.parent / f"claude-cloud-run-{repo_slug}-{branch_slug}"
    if path.exists() and any(path.iterdir()) and same_repo_checkout(url, path) is None:
        digest = hashlib.sha256(repo_id(url).encode()).hexdigest()[:8]
        path = root.parent / f"claude-cloud-run-{repo_slug}-{digest}-{branch_slug}"
    if path.exists() and any(path.iterdir()):
        if same_repo_checkout(url, path) is None:
            raise cloud_run_failed(
                f"claude-cloud-run: launch dir {path} belongs to another repository, not {url}"
            )
        repoint(path, remote, f"refs/heads/{merge}", f"refs/remotes/{remote}/{merge}", merge)
    else:
        launch_dir(url, merge, None, path, here=root)
    return path


def cloud_run_brief(command: str, branch: str, head: str) -> str:
    """The brief of the cloud session that runs ``command`` on ``head``."""
    longest = max((len(m) for m in re.findall(r"`+", command)), default=0)
    fence = "`" * max(3, longest + 1)
    pushes = CLOUD_RUN_RECORD_PUSHES if cloud_run_records(command) else CLOUD_RUN_PUSHES
    return CLOUD_RUN_BRIEF.format(
        head=head, branch=branch, command=command, fence=fence, tail=CLOUD_RUN_TAIL, pushes=pushes
    )


def cloud_run_exit(report: Path) -> int | None:
    """The command's exit code on the report's ``EXIT:`` line, None when it names none."""
    try:
        found = CLOUD_RUN_EXIT.search(report.read_text(errors="replace"))
    except OSError:
        return None
    return int(found.group(1)) if found else None


# A command that writes a gate record to the forge (`affected-tests --record`, `local-ci --record`, a gatekeeper
# `record`): a small model refuses it (#4377), so it runs at the worker's model (`cloud_run_recorder`, #4482).
CLOUD_RUN_RECORDS = re.compile(
    r"(?:^|\s)--record(?:\s|=|$)|\b(?:gatekeeper|approvals)\.py\s+(?:[^\s;&|]+\s+)*?record(?:\s|$)"
)
CLOUD_RUN_REPORT_TAIL = 20  # lines of a report with no EXIT: line shown under the failure


def cloud_run_records(command: str) -> bool:
    """Whether ``command`` writes a gate record, which runs at the worker's model (#4377, #4482)."""
    return bool(CLOUD_RUN_RECORDS.search(command))


def cloud_run_recorder(config: Any) -> tuple[str, str | None] | None:
    """The model and effort a recording run takes: ``agents.worker``'s for a Claude harness (its own, else its
    ``fallback`` entry on one), since the worker is the role that records its own head and a setup may make the
    helper its small model, which refuses a record (#4482). None where the worker names no Claude model."""
    worker = resolve(config, "worker", dict)
    for harness in ("claude-cloud", "claude"):
        model, effort, _ = LOOP_CONFIG.for_harness(worker, harness)
        if model:
            return str(model), effort
    return None


def cloud_run_recorded(root: Path, remote: str, head: str) -> bool | None:
    """Whether ``remote`` holds a gate record on ``head``'s tree: a ``refs/loop/gate/<tree>-…`` ref or its fallback
    ``loop-gate/<tree>-…`` branch (the gatekeeper's ``push_record``); None when the tree or the remote can't be read.
    The caller checks it after a recording run exited 0, since the session reporting a pass is not the record (#4393)."""
    tree = git_out(root, "rev-parse", f"{head}^{{tree}}")
    if not tree:
        return None
    done = subprocess.run(
        ["git", "-C", str(root), "ls-remote", remote, "refs/loop/gate/*", "refs/heads/loop-gate/*"],
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode != 0:
        return None
    names = (line.split("\t", 1)[-1] for line in done.stdout.splitlines())
    return any(
        name.startswith((f"refs/loop/gate/{tree}-", f"refs/heads/loop-gate/{tree}-"))
        for name in names
    )


def cloud_run_report_tail(report: Path) -> str:
    """The last ``CLOUD_RUN_REPORT_TAIL`` lines of ``report`` (the session's last message), so a refusal or a
    question that named no ``EXIT:`` line is shown, not hidden behind "result unknown" (#4377)."""
    try:
        lines = report.read_text(errors="replace").rstrip("\n").splitlines()
    except OSError:
        return "(no report was written)"
    if not lines:
        return "(the report is empty)"
    return "\n".join(lines[-CLOUD_RUN_REPORT_TAIL:])


def cloud_run_log(report: Path) -> str | None:
    """The command's log tail the report carries between ``LOG-TAIL-BEGIN`` and ``LOG-TAIL-END`` (the last such
    block), verbatim; None when it has none. It is the session's copy of the log, so it reaches the caller as it
    stands, never summarized (#4337)."""
    try:
        found = CLOUD_RUN_LOG.findall(report.read_text(errors="replace"))
    except OSError:
        return None
    return found[-1] if found else None


def cloud_run_proof(report: Path, head: str, command: str, exit_code: int, log: str | None) -> Path:
    """Write the run's proof log beside ``report`` and return its path: line 1 the head the session checked out (the
    bare ``git rev-parse HEAD`` SHA), line 2 the command, then its ``EXIT:`` line and the report's log tail, so
    ``loop.py brief --proof`` takes it as it stands (the loop's worker rule ``proof-log-head``). The report
    keeps its own shape, opening with ``EXIT:``, so the proof is a file of its own (#4426)."""
    proof = report.with_suffix(".proof.log")
    tail = log if log is not None else f"(the report carries no log tail: read {report})\n"
    one_line = " ".join(command.splitlines())  # line 2 is the command, whatever lines it spans
    proof.write_text(
        f"{head}\n{one_line}\nEXIT: {exit_code}\n{tail}" + ("" if tail.endswith("\n") else "\n")
    )
    return proof


def cloud_run(
    checkout: Path,
    command: str,
    timeout: float,
    launch: Callable[[list[str]], int],
    server: str = "",
    pr: int = 0,
    model: str | None = None,
    effort: str | None = None,
    cloud_env: str = "",
    needs_mb: float | None = None,
) -> int:
    """Run ``command`` in a Claude cloud session on ``checkout``'s HEAD and return its exit code,
    else ``CLOUD_RUN_FAILED`` with the reason and the host fallback (over capacity: the retry line, no fallback).
    ``launch`` runs the launcher's
    own ``run`` (``command``'s argv), which writes the session's report to the report path. The session runs
    ``model`` (else the loop config's ``agents.helper.model``) at ``effort`` (else ``agents.helper.effort``): with no
    model none is passed, so the harness runs its own default, and a line says so. A command that writes a gate record, which a small model refuses (#4377), runs at the
    worker's model (``cloud_run_recorder``), never the helper's, which a setup may make small (#4482): a ``model``
    is kept unless it is the helper's own and the worker's differs, since the code can't rank two models and the
    caller's choice stands. Its brief asks for the record's push in place of "push nothing", and a forge with no
    record on HEAD's tree after exit 0 is said (``cloud_run_recorded``, #4393)."""
    root, branch, remote, merge, head = run_head(checkout, command, pr)
    config = agent_config(str(root))
    flags = {"model": model, "effort": effort}
    recorder = cloud_run_recorder(config) if cloud_run_records(command) else None
    if recorder and recorder[0] != model:
        small = resolve(config, "helper", dict)["model"][0]
        if not model or model == small:
            if model:
                print(
                    f"claude-cloud-run: warning: --model {model} ignored: it is the helper's model"
                    f" (agents.helper.model) and the command writes a gate record, so it runs at the"
                    f" worker's model {recorder[0]} (agents.worker.model)",
                    file=sys.stderr,
                )
            flags = {"model": recorder[0], "effort": effort or recorder[1]}
    helper = resolve(config, "helper", dict, flags)
    if not helper["model"][0]:
        print(
            "claude-cloud-run: model: the harness default (no --model, and no config names one)",
            file=sys.stderr,
        )
    try:
        return cloud_run_route(
            root,
            branch,
            remote,
            merge,
            head,
            command,
            timeout,
            launch,
            server,
            cloud_env,
            helper,
            needs_mb=needs_mb,
        )
    except Interrupted:
        raise  # the caller stopped it: no route failure
    except Exception as e:  # any failure of the route is the route's, never the command's
        if isinstance(e, Fail) and e.code == CLOUD_RUN_FAILED:
            raise
        raise cloud_run_failed(
            f"claude-cloud-run: the cloud route failed: {reason(e)}", command
        ) from e


def timed_out(e: BaseException) -> bool:
    """Whether ``e`` is a request that timed out, wherever the cause sits in its chain."""
    while e:
        if isinstance(e, TimeoutError) or isinstance(getattr(e, "reason", None), TimeoutError):
            return True
        e = e.__cause__  # type: ignore[assignment]
    return False


def ambiguous(e: Fail) -> bool:
    """Whether a failed request may still have taken effect: the server gave no answer (timeout,
    connection lost), or a gateway answered for it (502, 504). Any other status is the server's own
    refusal, a 503 over capacity included (#5621)."""
    if e.status is not None:
        return e.status in (502, 504)
    return any(isinstance(c, (OSError, http.client.HTTPException)) for c in _causes(e))


def configures_cloud(row: dict, harness: str = CLOUD_HARNESS) -> bool | None:
    """Whether a ``GET /v1/hosts`` row configures ``harness`` (default ``CLOUD_HARNESS``; its
    ``configured_harnesses``, a map or a list of names); None when the row names no harnesses,
    as an older server's."""
    found = row.get("configured_harnesses")
    return harness in found if isinstance(found, (dict, list)) else None


class Unverified(Fail):
    """A host's file that a cloud start depends on can't be read, so its content is unknown."""


def _causes(e: BaseException) -> Iterator[BaseException]:
    """``e`` and the exceptions it was raised from, nearest first."""
    while e is not None:
        yield e
        e = e.__cause__  # type: ignore[assignment]


def far_json(og: Omnigent, host_id: str, path: str, what: str, bad: type[Fail] = Fail) -> dict:
    """The JSON object in ``path`` on host ``host_id``, read through a live session there
    (``read_on_host``); ``Unverified`` when it can't be read, ``bad`` when it is not JSON."""
    host = host_name(og, host_id)
    try:
        text = read_on_host(og, host_id, path)
    except (Fail, Gone) as e:
        raise Unverified(f"{what}: {path} on host {host} can't be read ({e})") from e
    try:
        data = json.loads(text)
    except ValueError as e:
        raise bad(f"{what}: {path} on host {host} is not JSON ({e})") from e
    return data if isinstance(data, dict) else {}


def check_far_workspace(
    og: Omnigent, host_id: str, row: dict, workspace: Path, explicit_env: bool = False
) -> None:
    """What a cloud session on another host needs of ``workspace`` (#838), read through the host's
    file API and a live session there: it is on the host (#5089), and ``SETTINGS`` sets
    ``remote.defaultEnvironmentId`` (else the session lands in the account's default environment
    without the repository's tools), which ``explicit_env`` (``--cloud-env`` names the environment,
    #3500) makes unneeded. ``Fail`` when it is wrong or not JSON, ``Unverified`` when a file or the
    folder can't be read."""
    host, what = host_name(og, host_id), "cloud workspace check"
    if explicit_env:
        try:
            host_listing(og, host_id, str(workspace), what)
        except Gone as e:
            raise Fail(f"workspace {workspace} is not on host {host}") from e
        except Fail as e:
            raise Unverified(str(e)) from e
        return
    try:
        listed = SETTINGS.name in host_listing(og, host_id, str(workspace / SETTINGS.parent), what)
    except Gone:
        listed = False
    if not listed:
        raise Fail(f"{workspace / SETTINGS} on host {host} is missing: pin an environment there")
    if not environment_pin(far_json(og, host_id, str(workspace / SETTINGS), what)):
        raise Fail(
            f"{workspace / SETTINGS} on host {host} names no remote.defaultEnvironmentId: the"
            " session would land in the account's default environment without the repository's tools"
        )


def cloud_places(og: Omnigent, host: str, workspace: Path | None, far: bool) -> Iterator[Path]:
    """The workspaces a cloud child may take on ``host``: ``workspace``, then with ``far`` the
    launch dirs ``far_launch_dirs`` finds there, read only once the workspace itself failed."""
    if workspace:
        yield workspace
    if far:
        yield from (Path(p) for p in far_launch_dirs(og, host) if Path(p) != workspace)


def pick_cloud_host(
    og: Omnigent, workspace: Path | None, harness: str = CLOUD_HARNESS, explicit_env: bool = False
) -> tuple[str, Path] | None:
    """The host and workspace a cloud child started with no ``--host`` goes to (#838): the online
    host configuring ``harness`` (default ``CLOUD_HARNESS``) with the most ``memory_available_mb``
    whose workspace passes ``check_far_workspace`` (Claude cloud only), since each bridge holds
    memory on its host. When this host offers no cloud harness or says nothing of it (#1693), a
    far host is tried with ``workspace`` and then with each launch dir ``far_launch_dirs`` finds
    there, since the launcher's own path (``/Users/<me>/<repo>``, a gate's temporary dir) is
    seldom on the bridge host. With ``explicit_env`` (``--cloud-env`` names the environment, #3500)
    the workspace needs no pin, only to be on the host. A host that fails or can't be verified is skipped with the reason
    printed. None, so the start stays here, when none qualifies or the hosts call fails, but a
    ``Fail`` naming each reason when this host is known to offer no cloud harness, since a start
    here would only be the server's 412. The choice is printed."""
    try:
        rows = og.call("GET", "/v1/hosts")["hosts"]
    except (Fail, KeyError):
        return None
    offered, why = offers_cloud(og, rows, harness), []
    mapped = offered is not True
    for row in sorted(rows, key=lambda r: float(r.get("memory_available_mb") or 0), reverse=True):
        host, name = str(row.get("host_id")), str(row.get("name") or row.get("host_id"))
        named = configures_cloud(
            row, harness
        )  # None: an older server's row, which lists no harnesses
        if row.get("status") != "online" or named is False or (named is None and not mapped):
            continue
        for place in cloud_places(og, host, workspace, mapped and host != og.host_id):
            try:
                if host != og.host_id and harness == CLOUD_HARNESS:
                    check_far_workspace(og, host, row, place, explicit_env)
            except Fail as e:
                why.append(f"host {name}: {e}")
                print(f"host {name} skipped for a cloud child: {e}", file=sys.stderr)
                continue
            mb = row.get("memory_available_mb")  # absent on a server that lists none
            room = "memory not listed" if mb is None else f"{float(mb):.0f} MB available"
            print(f"cloud child placed on host {name} at {place} ({room})", file=sys.stderr)
            return host, place
    if offered is False:
        raise Fail(
            f"this host configures no {harness} and no other host can take the cloud session"
            f" ({'; '.join(why) or 'no online host configures it'}): pass --host <name> --workspace"
            " <its pinned launch dir>"
        )
    return None


UNREADY_HARNESS = (
    "needs-auth",
    "binary-missing",
)  # a host's `configured_harnesses` values (besides false) for a harness that can't start


def refuse_unready_harness(
    og: Omnigent, host_id: str | None, harness: str, agent: str = ""
) -> None:
    """Before a session is created on ``host_id`` (default: this host) (#4537): refuse when the host's
    ``configured_harnesses`` reports ``harness`` as ``"needs-auth"``, ``"binary-missing"`` or ``false``, since
    the session would only fail after startup and leave a dead one behind. Fails open (no refusal) when the
    host row, the map or the harness entry is absent, or the host list can't be read, as an older server's."""
    try:
        rows = og.call("GET", "/v1/hosts").get("hosts") or []
    except Fail:
        return
    row = next((h for h in rows if h.get("host_id") == (host_id or og.host_id)), None)
    ready = row.get("configured_harnesses") if row else None
    if not isinstance(ready, dict):
        return
    agy = AGY_AGENT if {agent, harness} & {"agy", AGY_AGENT} else ""
    native = AGENTS.get(agent) or agy
    if native:  # a native agent's harness is its registered agent's, as the host names it (agy's is not "agy", #4611)
        with contextlib.suppress(Fail):
            harness = og.harness(native) or (AGY_HARNESS if native == AGY_AGENT else harness)
    if harness not in ready:
        return
    state = ready[harness]
    if state is not False and state not in UNREADY_HARNESS:
        return
    host = str(row.get("name") or row.get("host_id"))
    why = f"is {state}" if isinstance(state, str) else "is not ready"
    fix = "log in again" if state == "needs-auth" else "install it"
    raise Fail(
        f"host {host}: harness {harness} {why}; run `omni setup` on the host to {fix}"
        " (or pick another with --host); no session was created"
    )


def refuse_unfit_cloud_host(
    og: Omnigent,
    host_id: str,
    workspace: Path,
    harness: str = CLOUD_HARNESS,
    explicit_env: bool = False,
) -> None:
    """Before a cloud session is created on host ``host_id`` (#838): refuse a host whose configured
    harnesses lack ``harness``, and for ``CLOUD_HARNESS`` on another host than this one a workspace
    that fails ``check_far_workspace``; with ``explicit_env`` (``--cloud-env`` names the environment,
    #3500) the workspace needs no pin, only to be there. What can't be verified is refused too, saying how to go on."""
    row = next((h for h in og.call("GET", "/v1/hosts")["hosts"] if h["host_id"] == host_id), {})
    host = str(row.get("name") or host_id)
    if configures_cloud(row, harness) is False:
        have = row["configured_harnesses"]
        raise Fail(
            f"host {host} configures no {harness} (it has: {', '.join(have) or 'none'}):"
            " pick another with --host"
        )
    if host_id == og.host_id or harness != CLOUD_HARNESS:
        return
    try:
        check_far_workspace(og, host_id, row, workspace, explicit_env)
    except Unverified as e:
        raise Fail(
            f"{e}: start any session on {host} so the file can be read, or omit --host to"
            " place the child by what can be verified"
        ) from e


def offers_cloud(og: Omnigent, hosts: list[dict], harness: str = CLOUD_HARNESS) -> bool | None:
    """Whether this host offers ``harness`` (default ``acp:claude-cloud``), by its
    ``configured_harnesses`` (harness to readiness, ``True`` when ready): on its row in ``hosts``
    (``GET /v1/hosts``), else on the record of the session this runs in, which describes its
    host's: False when that map lacks it. None when neither has a map."""
    rows = [h for h in hosts if h.get("host_id") == og.host_id]
    found = [r.get("configured_harnesses") for r in rows]
    if not any(isinstance(f, dict) for f in found) and (me := own_id() or parent_id()):
        try:
            found = [og.info(me).get("configured_harnesses")]
        except Fail:
            found = []
    maps = [f for f in found if isinstance(f, dict)]
    named = [f[harness] for f in maps if harness in f]
    return (named[0] is True) if named else (False if maps else None)


def far_launch_dirs(og: Omnigent, host_id: str) -> list[str]:
    """The workspaces of the repository's project's cloud sessions (``GET
    /v1/sessions?project=<name>``) on host ``host_id`` (by any of its ``host_aliases``), the dir
    most of them ran in first, newest first among equals: its launch dirs there, the standing one
    ahead of a one-off verifier worktree that is removed when its review ends. The project is the one named for the repository
    (``project_name``), never the caller's session's (``home``), which can file under another
    project. It reads only the server's records, so no host or path is configured: a project's
    cloud lead, started with ``start --top-level --host``, names both."""
    try:
        project = quote((og.project(project_name()) or {}).get("name", ""))
        if not project:
            return []
        path = f"/v1/sessions?kind=default&project={project}&limit=100"
        rows = og.call("GET", path).get("data", [])
    except Fail:
        return []
    runs: dict[str, tuple[int, float]] = {}  # each dir's session count and newest start
    named = host_aliases(og, host_id)
    for row in rows:
        place = str(row.get("workspace") or "")
        if str(row.get("host_id") or "") in named and place and cloud_session(og, row):
            count, newest = runs.get(place, (0, 0.0))
            runs[place] = (count + 1, max(newest, float(row.get("created_at") or 0)))
    return sorted(runs, key=lambda p: runs[p], reverse=True)


def cloud_placement(og: Omnigent) -> tuple[str, str] | None:
    """Where a ``claude-cloud`` session this host can't run goes: the host and launch dir
    ``pick_cloud_host`` maps it to (#1693). None when this host offers the cloud harness
    (``offers_cloud``), or says nothing of it and has run the project's cloud sessions or no host
    is found: the caller then starts here, as before. Any launch dir of the repository will do,
    since a cloud run's brief checks out its own head."""
    offered = offers_cloud(og, og.call("GET", "/v1/hosts")["hosts"])
    if offered or (offered is None and far_launch_dirs(og, og.host_id)):
        return None  # this host runs cloud sessions: the local launch dir, as before
    placed = pick_cloud_host(og, None)
    return (placed[0], str(placed[1])) if placed and placed[0] != og.host_id else None


def with_heartbeat(launch: Callable[[list[str]], int], argv: list[str]) -> int:
    """``launch(argv)`` while a line with the elapsed time is printed every ``CLOUD_RUN_HEARTBEAT`` seconds, since a
    silent run is indistinguishable from a hung one (#2510)."""
    done, began = threading.Event(), time.monotonic()

    def beat() -> None:
        while not done.wait(CLOUD_RUN_HEARTBEAT):
            print(
                f"claude-cloud-run: still running, {time.monotonic() - began:.0f}s elapsed",
                flush=True,
            )

    ticker = threading.Thread(target=beat, daemon=True)
    ticker.start()
    try:
        return launch(argv)
    finally:
        done.set()
        ticker.join()


def cloud_run_route(
    root: Path,
    branch: str,
    remote: str,
    merge: str,
    head: str,
    command: str,
    timeout: float,
    launch: Callable[[list[str]], int],
    server: str,
    cloud_env: str,
    helper: dict[str, tuple[Any, str]],
    needs_mb: float | None = None,
) -> int:
    """``cloud_run`` past its refusals: the placement, the brief, the ``run`` and the ``EXIT:`` line.
    On a host without the cloud harness the session starts on the host ``cloud_placement`` finds,
    from its launch dir there, and its report still lands here."""
    placed = cloud_placement(Omnigent(server) if server else Omnigent())
    try:
        place = root / "tmp" / "loop" if placed else cloud_run_dir(root, branch, remote, merge)
    except Fail as e:
        raise cloud_run_failed(f"claude-cloud-run: no launch dir: {e}", command) from e
    worker, _ = agent_config(str(root)).value("cloud", "worker")
    agent = worker or "claude-cloud"
    named = cloud_env or configured_env(root)[0]  # --env beats the config
    if not named:
        raise cloud_run_failed(f"claude-cloud-run: {unpinned_refusal(root)}", command)
    cloud_env = named if named.startswith("env_") else resolve_environment(named, "")[0]
    stamp = time.strftime("%Y%m%d-%H%M%S")
    report = (place if placed else place / "tmp" / "loop") / f"claude-cloud-run-{stamp}.md"
    brief = report.with_suffix(".brief.md")
    brief.parent.mkdir(parents=True, exist_ok=True)
    brief.write_text(cloud_run_brief(command, merge, head))
    argv = [
        *(["--server", server] if server else []),
        "run",
        agent,
        f"claude-cloud-run {branch} {head[:8]}",
        str(brief),
        str(report),
        *(
            ["--host", placed[0], "--workspace", placed[1]]
            if placed
            else ["--workspace", str(place)]
        ),
        *(["--remote-url", url] if (url := git_out(root, "remote", "get-url", remote)) else []),
        *(["--cloud-env", cloud_env] if cloud_env else []),
        "--cloud-ref",
        merge,
        # whose `harnesses:` must allow the start too: a launch dir's copy of the list can be older
        "--calling-checkout",
        str(root),
        *(["--setup", SETUP_FLAG[0]] if SETUP_FLAG[0] else []),
        "--no-keep",
        "--no-subscribe",  # waited on here: a notice would be a second wake
        *helper_flags(helper),
        "--permission-mode",
        BYPASS,
        "--timeout",
        str(timeout),
        "--one-command",
        *([] if needs_mb is None else ["--needs-mb", str(needs_mb)]),
    ]
    try:
        code = with_heartbeat(launch, argv)
    except OverCapacity as e:  # no host fallback: the host is what is full (#4985)
        raise cloud_run_failed(
            "claude-cloud-run: this host stayed over capacity (its reading is above): wait a few minutes and run"
            " the same claude-cloud-run again, not the command on this host"
        ) from e
    if code != 0:
        raise cloud_run_failed(
            f"claude-cloud-run: the cloud session gave no result (run exited {code}; its reason is above)",
            command,
        )
    exit_code = cloud_run_exit(report)
    if exit_code is None:
        raise cloud_run_failed(
            f"claude-cloud-run: the report {report} names no `EXIT: <n>` line, so the command's result is unknown;"
            f" the session's last lines, which say why:\n{cloud_run_report_tail(report)}",
            command,
        )
    log = cloud_run_log(report)
    if log is None:
        print(
            f"claude-cloud-run: the report {report} carries no LOG-TAIL block, so the command's output is"
            " not shown: read the report",
            file=sys.stderr,
        )
    else:
        print(
            f"claude-cloud-run: the log's last lines, verbatim:\n{log}",
            end="" if log.endswith("\n") else "\n",
        )
    proof = cloud_run_proof(report, head, command, exit_code, log)
    print(f"claude-cloud-run: {command} exited {exit_code} on {head[:12]}; report {report}")
    print(f"claude-cloud-run: proof log {proof} (pass it to `loop.py brief --proof`)")
    if exit_code == 0 and cloud_run_records(command):
        recorded = cloud_run_recorded(root, remote, head)
        if recorded is None:
            print(
                f"claude-cloud-run: warning: {remote}'s gate records could not be read, so whether the run"
                f" recorded {head[:12]} is unchecked: read `gate-record {head[:12]}`",
                file=sys.stderr,
            )
        elif not recorded:
            print(
                f"claude-cloud-run: warning: the command exited 0 but {remote} holds no gate record on"
                f" {head[:12]}'s tree: the session may have run it without recording, so the head still needs"
                " one (unless the command's log says it records nothing for this change)",
                file=sys.stderr,
            )
    return exit_code


def briefed_by_file(og: Omnigent, agent: str, host_id: str | None) -> bool:
    """Whether the child reads its brief from a file on this host: a native harness (a TUI in a
    pane here, the two aliases included) can. Inline, a TUI takes the brief as one long paste, and
    agy's check that the paste rendered reads its first line, which a long paste scrolls away."""
    if host_id and host_id != og.host_id:
        return False
    return agent in AGENTS or og.harness(agent).endswith("-native")


EFFORT_NAMES = ("minimal", "low", "medium", "high", "xhigh", "max")


def model_effort(model: str | None) -> str | None:
    """The effort a model's own name carries: agy's ids end in it (`gemini-helium-medium`) and its
    settings name it in brackets (`Gemini 3.8 Flash (Low)`)."""
    names = "|".join(EFFORT_NAMES)
    found = re.search(rf"(?:-|\()({names})\)?\s*$", (model or "").strip(), re.IGNORECASE)
    return found[1].lower() if found else None


def config_effort(harness: str, env: dict[str, str], home: Path) -> tuple[str | None, list[str]]:
    """The effort a harness picks itself when a start names none, from its own config, with each place
    looked at: Codex's `model_reasoning_effort` in `$CODEX_HOME/config.toml`, Claude Code's `effortLevel` in
    `settings.json` of `$CLAUDE_CONFIG_DIR` (after `$CLAUDE_EFFORT`, `$CLAUDE_CODE_EFFORT_LEVEL`). agy keeps
    its effort in its model, so it has no file here."""
    looked: list[str] = []
    if "codex" in harness:
        path = Path(env.get("CODEX_HOME") or home / ".codex") / "config.toml"
        key = "model_reasoning_effort"
        try:
            value = tomllib.loads(path.read_text()).get(key)
        except (OSError, ValueError):
            value = None
        looked.append(f"{path} ({key})")
        return (str(value) if value else None), looked
    if "claude" in harness:
        for var in ("CLAUDE_EFFORT", "CLAUDE_CODE_EFFORT_LEVEL"):
            looked.append(f"${var}")
            if env.get(var):
                return env[var], looked
        path = Path(env.get("CLAUDE_CONFIG_DIR") or home / ".claude") / "settings.json"
        try:
            value = json.loads(path.read_text()).get("effortLevel")
        except (OSError, ValueError, AttributeError):
            value = None
        looked.append(f"{path} (effortLevel)")
        return (str(value) if value else None), looked
    return None, looked


def resolve_effort(
    harness: str,
    model: str | None,
    effort: str | None = None,
    config: tuple[dict[str, str], Path] | None = None,
) -> tuple[str | None, list[str]]:
    """The effort a session runs at, with the places looked at when there is none: the start's own effort, else
    the model's name, else (given `config`, the environment and home of the machine the harness runs on) the
    harness's config. One place for every route's signature."""
    if effort:
        return effort, []
    looked = [f"the start arguments (no effort), the model id {model or '(none)'}"]
    if found := model_effort(model):
        return found, looked
    if config is None:
        return None, looked
    found, more = config_effort(harness, *config)
    return found, looked + more


def signature(
    harness: str,
    model: str | None,
    effort: str | None = None,
    config: tuple[dict[str, str], Path] | None = None,
    agent_name: str = "",
) -> str:
    """``<harness>/<model>/<effort>``: ``cc``, ``codex``, ``agy`` or ``omp`` by harness (falling back
    to ``agent_name`` when ``harness`` is a transport such as ``acp``), the model id without its vendor
    prefix and dotted (``<vendor>-<name>-5-5`` is ``<name>-5.5``, ``<vendor>-6.1-<name>`` is ``<name>-6.1``), the effort
    (``medium`` is ``med``), and ``?`` for anything unknown. A session about to start knows only what it is
    started with, as the server recorded it (``model_override``, ``reasoning_effort``); the effort it was not given
    comes from the model's name, then from the harness's own config (``config``: see ``resolve_effort``).
    ``running_signature`` reads the rest once it runs."""
    name = _harness_signature_name(harness) or _harness_signature_name(agent_name) or "?"
    short = re.sub(r"^(claude|gpt)-", "", model or "")
    if found := re.fullmatch(r"(\d+)[.-](\d+)-([a-z]+)", short):  # <vendor>-6.1-<name>
        short = f"{found[3]}-{found[1]}.{found[2]}"
    elif found := re.fullmatch(r"([a-z]+)-(\d+)-(\d+)", short):  # <vendor>-<name>-5-5
        short = f"{found[1]}-{found[2]}.{found[3]}"
    effort = resolve_effort(harness, model, effort, config)[0]
    return f"{name}/{short or '?'}/{ ({'medium': 'med'}.get(effort or '', effort) or '?') }"


def last_line(path: Path | None, pick: Callable[[dict[str, Any]], Any]) -> Any:
    """The last non-None ``pick(entry)`` over a JSONL file's entries, None when there is none."""
    found = None
    for line in path.read_text(errors="replace").splitlines() if path else []:
        try:
            found = pick(json.loads(line)) or found
        except (ValueError, AttributeError):
            continue
    return found


def _record_model(session: dict, rows: list) -> str | None:
    """The model id a record names when its `llm_model` is not one of `model_options`' ids (#3784): the start's
    `model_override`, else `llm_model` as a model's display name (agy's `Gemini 4 Neon (Medium)`, the effort
    in brackets, which is the id `gemini-4-neon-medium`), else a plain `model` field of a record with no options."""
    if isinstance(over := session.get("model_override"), str) and over:
        return over
    names = {
        str(r.get("displayName") or "").lower(): str(r.get("id") or r.get("model") or "")
        for r in rows
        if isinstance(r, dict)
    }
    shown = str(session.get("llm_model") or "")
    base = re.sub(r"\s*\([A-Za-z]+\)\s*$", "", shown).lower()
    if shown and base and base in names:
        return re.sub(r"[^a-z0-9]+", "-", shown.lower()).strip("-")
    plain = session.get("model")
    if not rows and not session.get("llm_model") and isinstance(plain, str) and plain:
        return plain
    return None


def running_signature(
    env: dict[str, str] | None = None, home: Path | None = None, session: dict | None = None
) -> str:
    """The signature of the session this runs in, from what runs, so it holds however the session
    started (Omnigent's own tools, a default model, an id the harness ignored). First its Omnigent
    record (``session``, ``sys_session_get_info``'s): ``llm_model`` once it is one of the session's
    ``model_options`` (the harness reported it; before that it is the agent spec's), and
    ``reasoning_effort``. Else what the harness exposes: Codex's rollout of ``$CODEX_THREAD_ID``, whose last
    ``turn_context`` names model and effort (under a private ``$CODEX_HOME``, gone with the session); Claude
    Code's ``$CLAUDE_EFFORT`` and the model of the last reply in its ``$CLAUDE_CODE_SESSION_ID`` transcript.
    An effort the record lacks (Claude's) comes from the harness."""
    local = harness_signature(env, home)
    rows = (session or {}).get("model_options") or []
    listed = {i for r in rows if isinstance(r, dict) for i in (r.get("id"), r.get("model")) if i}
    model = (session or {}).get("llm_model")
    if model not in listed:
        model = _record_model(session or {}, rows)
        if not model:
            return local
    env, home = os.environ if env is None else env, home or Path.home()
    effort = session.get("reasoning_effort") or None
    agent_name = str(session.get("agent_name") or session.get("agent_id") or "")
    sig = signature(str(session.get("harness") or ""), model, effort, (env, home), agent_name)
    if sig.startswith("?/"):  # no family named: the harness files decide
        return local
    return sig if not sig.endswith("/?") else sig.rsplit("/", 1)[0] + "/" + local.rsplit("/", 1)[1]


def harness_signature(env: dict[str, str] | None = None, home: Path | None = None) -> str:
    """``running_signature`` from the harness's own files alone."""
    env, home = os.environ if env is None else env, home or Path.home()
    if thread := env.get("CODEX_THREAD_ID"):
        sessions = Path(env.get("CODEX_HOME") or home / ".codex") / "sessions"
        rollout = next(sessions.glob(f"**/rollout-*-{thread}.jsonl"), None)
        turn = last_line(
            rollout, lambda d: d["payload"] if d.get("type") == "turn_context" else None
        )
        return signature(
            "codex", (turn or {}).get("model"), (turn or {}).get("effort"), (env, home)
        )
    if env.get("CLAUDECODE"):
        projects = Path(env.get("CLAUDE_CONFIG_DIR") or home / ".claude") / "projects"
        session = env.get("CLAUDE_CODE_SESSION_ID")
        transcript = session and next(projects.glob(f"*/{session}.jsonl"), None)
        model = last_line(
            transcript or None,
            lambda d: d["message"].get("model") if d.get("type") == "assistant" else None,
        )
        return signature("claude", model, env.get("CLAUDE_EFFORT"), (env, home))
    return signature("?", None)


_CODEX_FRONTIER_SUFFIXES = frozenset({"astra"})


def newer_generation(model: str, listed: list[str]) -> list[str]:
    """The listed models of the newest generation, when it is newer than ``model``'s: Codex's ids
    are ``gpt-<generation>-<tier>`` and a generation may drop tiers (6.2 lists only sol), so any
    tier of a newer generation supersedes a tier ``model``. Frontier models above ``top`` (such as
    ``astra``) are not tiers, so they compare only against other frontier models and never push a
    tier model onto an older generation (#5865). Empty for an id of another shape, since Claude's
    tiers carry versions of their own (fable 5.2 beside sonnet 5.5) and never supersede each other.
    ponytail: Codex's naming only; add a family's pattern here when another needs it."""

    def parse(i: str) -> tuple[tuple[int, ...], bool] | None:
        found = re.fullmatch(r"gpt-(\d+(?:\.\d+)*)-([a-z]+)", i)
        if not found:
            return None
        return tuple(map(int, found[1].split("."))), found[2] in _CODEX_FRONTIER_SUFFIXES

    mine = parse(model)
    if not mine:
        return []
    my_gen, my_frontier = mine
    newer = sorted(
        (
            (g, i)
            for i in listed
            if (p := parse(i)) and p[1] == my_frontier and (g := p[0]) > my_gen
        ),
        reverse=True,
    )
    return [i for g, i in newer if g == newer[0][0]]


def family_alias(
    og: Omnigent, agent: str, model: str, listed: list[str], host_id: str | None
) -> str:
    """``model``, or the Claude family alias to send for it: a versioned Claude ID
    that ``listed`` lacks becomes its family (``sonnet``) where the list has that alias (#4633). Refused when the
    alias's row names another concrete model, since a pin never changes version silently."""
    found = re.fullmatch(r"claude-(sonnet|opus|haiku)-\d+(?:-\d+)*", model)
    if model in listed or not found or (family := found[1]) not in listed:
        return model
    for row in og.model_options(agent, host_id)["models"]:
        resolved = str(row.get("model") or "")
        if row.get("id") == family and resolved.startswith("claude-") and resolved != model:
            raise Fail(f"{agent}'s {family} resolves to {resolved}, not {model}")
    return family


_CLAUDE_MODEL_RE = re.compile(r"^(?:claude(?:[-_.]|$)|(?:opus|sonnet|haiku|fable)(?:[-_.\[]|$))")
_GEMINI_MODEL_RE = re.compile(r"^(?:gemini(?:[-_.]|$)|helium|neon|carbon|hydrogen|argon)")
_CODEX_MODEL_RE = re.compile(r"^(?:gpt[-_.]|codex(?:[-_.]|$)|o[134](?:$|[-_.\da-z]))")


def model_family(model: str | None) -> str:
    """The vendor model family a model id belongs to (`claude`, `gemini`, `codex`), else ''."""
    low = (model or "").strip().lower()
    if not low:
        return ""
    if _CLAUDE_MODEL_RE.match(low):
        return "claude"
    if _GEMINI_MODEL_RE.match(low):
        return "gemini"
    if _CODEX_MODEL_RE.match(low):
        return "codex"
    return ""


def target_harness_family(agent: str, harness: str = "") -> str:
    """The expected model family for `agent`/`harness` (`claude`, `gemini`, `codex`), else ''."""
    for candidate in (harness, agent):
        if not candidate:
            continue
        bare = re.match(r"[^/,\s]*", candidate.strip())[0].lower().removeprefix("acp:")  # type: ignore[index]
        if bare in LOOP_CONFIG.HARNESS_IDS["claude"]:
            return "claude"
        if bare in LOOP_CONFIG.HARNESS_IDS["agy"]:
            return "gemini"
        if bare in LOOP_CONFIG.HARNESS_IDS["codex"]:
            return "codex"
        canonical = harness_for(candidate)
        if canonical in ("claude", "claude-cloud"):
            return "claude"
        if canonical in ("agy", "agy-cloud"):
            return "gemini"
        if canonical == "codex":
            return "codex"
    return ""


def model_compatible_with_harness(model: str, agent: str, harness: str = "") -> bool:
    """Whether `model` belongs to a model family compatible with `agent`/`harness`.
    Returns True when either the model family or the target harness family is unknown."""
    mf = model_family(model)
    hf = target_harness_family(agent, harness)
    if not mf or not hf:
        return True
    return mf == hf


def refuse_incompatible_model(
    model: str, agent: str, harness: str = "", source: str = "model"
) -> None:
    """Refuse a model from another vendor family pre-launch, naming both the model and target harness."""
    if model_compatible_with_harness(model, agent, harness):
        return
    mf = model_family(model)
    target = harness_for(harness) or harness_for(agent) or agent
    raise Fail(
        f"{source}: model {model!r} ({mf}) is incompatible with harness {target} ({agent});"
        f" pass a compatible --model for {target}"
    )


def _extract_model_ids(raw: Any) -> list[str]:
    """Extract string model ids from a list of model strings or model-option dicts."""
    if not isinstance(raw, list):
        return []
    ids: list[str] = []
    for item in raw:
        if isinstance(item, str) and item.strip():
            ids.append(item.strip())
        elif isinstance(item, dict):
            for key in ("id", "model"):
                val = item.get(key)
                if isinstance(val, str) and val.strip():
                    ids.append(val.strip())
    return list(dict.fromkeys(ids))


def _host_harness_models(og: Omnigent, agent: str, harness: str, host_id: str | None) -> list[str]:
    """Check selected host `/v1/hosts` info first, then the server agent record, for available
    models when `/model-options` is unsupported (e.g., `agy-cloud`), returning [] when none are
    exposed."""
    target_host = host_id or getattr(og, "host_id", None)
    keys = tuple(dict.fromkeys(k for k in (harness, harness.removeprefix("acp:"), agent) if k))
    with contextlib.suppress(Fail, KeyError, TypeError, AttributeError):
        rows = og.call("GET", "/v1/hosts").get("hosts") or []
        ordered = (
            [r for r in rows if isinstance(r, dict) and r.get("host_id") == target_host]
            + [r for r in rows if isinstance(r, dict) and r.get("host_id") is None]
            if target_host
            else [r for r in rows if isinstance(r, dict)]
        )
        for row in ordered:
            for container_key in (
                "harness_models",
                "available_models",
                "harnesses",
                "configured_harnesses",
            ):
                container = row.get(container_key)
                if not isinstance(container, dict):
                    continue
                for k in keys:
                    entry = container.get(k)
                    if isinstance(entry, list):
                        if found := _extract_model_ids(entry):
                            return found
                    elif isinstance(entry, dict):
                        for sub in ("available_models", "models", "model_options"):
                            if found := _extract_model_ids(entry.get(sub)):
                                return found
    if hasattr(og, "record"):
        with contextlib.suppress(Fail, KeyError, TypeError, AttributeError):
            rec = og.record(agent)
            if isinstance(rec, dict):
                for key in ("available_models", "models", "model_options"):
                    if found := _extract_model_ids(rec.get(key)):
                        return found
    return []


def _resolve_model_for_harness(
    got: dict[str, tuple[Any, str]],
    config: Any,
    agent: str,
    harness: str,
    *,
    explicit_model: str | None,
    explicit_effort: str | None,
    og: Omnigent | None = None,
    host_id: str | None = None,
    load_catalog: Callable[[], list[str] | None] | None = None,
) -> dict[str, tuple[Any, str]]:
    """Apply a role's default model from `loop.yml` only when it belongs to the harness being
    started and is available in the target catalog (when exposed); otherwise fall back to a
    compatible, available harness-specific default (`fallback` or `cloud.pools`), or fail fast
    naming `--model` before launch (#5492)."""
    if explicit_model:
        return got
    target = harness_for(harness) or harness_for(agent) or agent
    target_fam = target_harness_family(agent, harness)
    role_model, role_source = got["model"]
    role_model_id = role_model.strip() if isinstance(role_model, str) else ""
    role_harness = got.get("harness", (None, ""))[0]
    role_harness_fam = target_harness_family(role_harness, role_harness) if role_harness else ""

    def _in_catalog(candidate: str) -> bool:
        if load_catalog is None:
            return True
        catalog = load_catalog()
        if catalog is None:
            return True
        if candidate in catalog:
            return True
        if og is not None and re.fullmatch(r"claude-(sonnet|opus|haiku)-\d+(?:-\d+)*", candidate):
            with contextlib.suppress(Fail):
                return family_alias(og, agent, candidate, catalog, host_id) in catalog
        return False

    def _candidate_ok(candidate: str) -> bool:
        return bool(
            candidate
            and model_compatible_with_harness(candidate, agent, harness)
            and _in_catalog(candidate)
        )

    incompatible = bool(
        role_model_id
        and (
            not model_compatible_with_harness(role_model_id, agent, harness)
            or (role_harness_fam and target_fam and role_harness_fam != target_fam)
        )
    )
    role_unavailable = bool(role_model_id and not incompatible and not _in_catalog(role_model_id))

    fallback_entries, fb_layer = got.get("fallback", (None, ""))
    has_target_fallback = any(
        isinstance(entry, dict) and entry.get("harness") == target
        for entry in (fallback_entries or [])
    )
    has_target_pool = False

    def _find_harness_default() -> tuple[bool, str | None, str | None, str]:
        nonlocal has_target_pool
        for entry in fallback_entries or []:
            if not isinstance(entry, dict):
                continue
            if entry.get("harness") != target:
                continue
            fb_model = entry.get("model")
            fb_id = fb_model.strip() if isinstance(fb_model, str) else ""
            if not fb_id:
                continue
            if _candidate_ok(fb_id):
                return True, fb_id, entry.get("effort"), f"{fb_layer} fallback"
        for pool in configured_cloud_pools(config):
            matches_pool = target in (
                pool.name,
                harness_for(pool.harness_id),
                harness_for(pool.agent),
            ) or (harness and harness == pool.harness_id)
            if matches_pool:
                has_target_pool = True
            pool_id = pool.model.strip() if isinstance(pool.model, str) else ""
            if matches_pool and _candidate_ok(pool_id):
                return True, pool_id, pool.effort, pool.source or "cloud.pools"
        return False, None, None, ""

    def _configured_incompatible_model() -> tuple[str, str] | None:
        leaves_fn = getattr(config, "leaves", None)
        if not callable(leaves_fn):
            return None
        for key, val, _src in leaves_fn():
            if not (key.startswith("agents.") and key.endswith(".model")):
                continue
            if key.startswith("agents.verifier."):
                continue
            val_id = val.strip() if isinstance(val, str) else ""
            if val_id and not model_compatible_with_harness(val_id, agent, harness):
                return key, val_id
        return None

    if incompatible or role_unavailable:
        found, fb_model, fb_effort, fb_source = _find_harness_default()
        if found and fb_model:
            updated = dict(got)
            updated["model"] = (fb_model, fb_source)
            updated["effort"] = (
                (explicit_effort, "flag")
                if explicit_effort
                else (fb_effort, fb_source if fb_effort else "harness")
            )
            return updated
        if incompatible:
            mf = model_family(role_model_id) or role_harness_fam or "another harness"
            raise Fail(
                f"{role_source} model {role_model_id!r} ({mf}) is incompatible with harness {target}"
                f" ({agent}), and loop.yml sets no compatible default model for {target}:"
                f" pass --model <id> or configure a default for {target} in loop.yml"
            )
        catalog = load_catalog() if load_catalog is not None else None
        listed_str = ", ".join(catalog) if catalog else "none"
        raise Fail(
            f"{role_source} model: {agent} lists no such model {role_model_id!r};"
            f" it lists {listed_str}; pass --model <id> or configure a default for {target}"
            " in loop.yml"
        )

    if not role_model_id:
        found, fb_model, fb_effort, fb_source = _find_harness_default()
        if found and fb_model:
            updated = dict(got)
            updated["model"] = (fb_model, fb_source)
            if not explicit_effort and not got["effort"][0] and fb_effort:
                updated["effort"] = (fb_effort, fb_source)
            return updated
        other = _configured_incompatible_model()
        if has_target_fallback or has_target_pool or other is not None:
            if other is not None:
                detail = (
                    f" (configured model {other[1]!r} at {other[0]} is incompatible with {target})"
                )
            elif has_target_fallback and has_target_pool:
                detail = (
                    f" (matching fallback and cloud.pools for {target} specify no usable model)"
                )
            elif has_target_pool:
                detail = f" (matching cloud.pools for {target} specifies no usable model)"
            else:
                detail = f" (matching fallback for {target} specifies no usable model)"
            raise Fail(
                f"loop.yml sets no compatible default model for harness {target} ({agent})"
                f"{detail}: pass --model <id> or configure a default for {target} in loop.yml"
            )

    return got


def granted_mode(info: dict) -> str:
    """The permission mode session record ``info`` says the session got: the server's own
    ``permission_mode`` field (a cloud session's), else its ``omnigent.acp.permission_mode`` label
    or metadata, else the ``--permission-mode`` in its launch args (a Claude terminal's); else says
    the record names none, as one never read back does. Antigravity's ``skip`` (its
    ``--dangerously-skip-permissions``) reads as ``bypassPermissions``, the same grant, so a cloud
    child of a skip-mode starter is not cut down to ``auto`` (#4362)."""
    for where in (info, info.get("labels") or {}, info.get("metadata") or {}):
        if isinstance(where, dict):
            for key in ("permission_mode", "omnigent.acp.permission_mode"):
                if where.get(key):
                    return BYPASS if str(where[key]) == AGY_SKIP_MODE else str(where[key])
    args = [str(a) for a in info.get("terminal_launch_args") or []]
    if named := flag_value(args, "--permission-mode"):
        return named
    if CODEX_BYPASS in args or AGY_BYPASS in args:  # codex's and antigravity's own bypass flags
        return BYPASS
    return UNNAMED_MODE


UNNAMED_MODE = "not named in the session record (the harness default)"
AGY_SKIP_MODE = "skip"  # antigravity-native's name for its --dangerously-skip-permissions


def flag_value(args: list[str], flag: str) -> str:
    """The value after ``flag`` in launch ``args``, else empty."""
    at = args.index(flag) + 1 if flag in args else len(args)
    return str(args[at]) if at < len(args) else ""


def start(
    og: Omnigent,
    agent: str,
    title: str,
    brief: str,
    report: Path,
    role: str | None,
    confirm_seconds: float,
    attempts: int = 2,
    model: str | None = None,
    top_level: bool = False,
    workspace: str | None = None,
    permission_mode: str | None = None,
    host_id: str | None = None,
    effort: str | None = None,
    subscribe: bool = True,
    pr: int | None = None,
    files: list[Path] | None = None,
    allow_older_model: bool = False,
    chosen: tuple[str | None, str | None, str] | None = None,
    about: int | None = None,
    keep: bool = False,
    manager: bool = False,
    mcp_registry_services: Iterable[str] | None = None,
    direct: bool = False,
    cloud_body: dict[str, str] | None = None,
    needs_mb: float | None = None,
    one_command: bool = False,
    caller: str = "",
) -> tuple[str, list[str]]:
    """Return the confirmed session id and any abandoned sessions whose finish failed. Unless
    ``subscribe`` is false (``--no-subscribe``, or a lead the owner drives, whose ends the owner reads
    there), the caller is subscribed to the new session: a top-level lead to its starter's root
    session, any other child to the caller itself, but for one the caller is already the parent of.
    With ``pr``, the child reports as a comment on that PR (``PR_PREAMBLE``), top-level or not. A
    session on another host or in the cloud is held to the capacity of the host it lands on
    (``host_id``, else this one) since #849, not to this host's load. ``files`` (local
    paths, for a session on another host) are written beside ``report`` on that host through the
    session's file API before its brief is sent, so it finds them when it starts. ``about`` is the PR a
    verifier reviews, labelled ``PR_LABEL`` on it as a ``--pr`` worker is, so its spend groups by PR (#945).
    A Claude session denies instead of prompting unless
    ``direct``, a lead the owner drives in person (``Omnigent.create``)."""
    agent = alias(agent)
    harness = agent if agent in AGENTS else og.harness(agent)
    # `harnesses:`, on the registered harness, the two aliases' too, before anything else is asked of the agent: a
    # lookup that fails or names none ends the start
    start_configs = harness_configs(workspace or os.getcwd(), og, host_id, caller)
    refused = harness_refusal(start_configs, og.harness(agent))
    if refused:
        raise Fail(refused)
    agy = harness == AGY_HARNESS
    cloud = is_cloud_harness(harness, configured_cloud_pools(start_configs[0]))
    # a session has its parent's runner, so a cloud one placed on another host (run --host) has none
    parentless = top_level or (cloud and bool(host_id) and host_id != og.host_id)

    def applied(mode: str) -> bool:
        """Whether ``agent``'s session can start in ``mode``: ``create`` sends it only then."""
        return (
            agent == "claude"
            or (agent == "codex" and mode in (BYPASS, CODEX_DEFAULT))
            or (agy and mode == BYPASS)
            or (harness == CLOUD_HARNESS and mode in CLOUD_MODES)
        )

    if cloud and not permission_mode and (named := os.environ.get("OMNIGENT_PERMISSION_MODE")):
        if named in CLOUD_MODES and harness == CLOUD_HARNESS:
            # a coordinator that runs unattended sets the variable so its children never stop on a prompt;
            # the flag still wins, and the starter's own mode only fills in when neither is given
            permission_mode = named
        else:
            # the variable is often set for a host's native children: a cloud start takes its mode from the flag or its starter
            print(
                f"OMNIGENT_PERMISSION_MODE={named} is not applied to a {harness} start"
                + (
                    f"; pass --permission-mode {' or '.join(CLOUD_MODES)} to set its mode"
                    if harness == CLOUD_HARNESS
                    else ""
                ),
                file=sys.stderr,
            )
    # Neither flag nor variable: a Claude child takes its Claude starter's own mode. Neither flag: a claude-cloud
    # child (its own throwaway VM) takes any starter's, mapped to a cloud mode, so a lead that skips prompts
    # starts no child that stops on one (#3812). Any other harness keeps its own explicit opt-in (the agy
    # --role guard).
    claude_child = agent == "claude" and not os.environ.get("OMNIGENT_PERMISSION_MODE")
    claude_cloud = harness == CLOUD_HARNESS
    if not permission_mode and (claude_child or claude_cloud):
        inherited, from_sid = starter_mode(og, cloud=claude_cloud)
        if inherited:
            print(
                f"permission mode {inherited} inherited from this session ({from_sid})",
                file=sys.stderr,
            )
            permission_mode = inherited
    if permission_mode and not applied(permission_mode):
        raise Fail(
            f"--permission-mode is for claude sessions ({BYPASS} or {CODEX_DEFAULT} for codex, {BYPASS} for antigravity, and"
            f" {' or '.join(CLOUD_MODES)} for {CLOUD_HARNESS}); a {agent} session fails to"
            " launch with it"
        )
    if agy and role and (permission_mode or os.environ.get("OMNIGENT_PERMISSION_MODE")) != BYPASS:
        raise Fail(
            f"{agent} asks for approval of every command, and its only other mode skips them all,"
            f" so a --role child blocks unattended; pass --permission-mode {BYPASS} to allow that"
        )
    # The flag was refused above, so a mode not applied here came from the environment (an inherited
    # one is a Claude or claude-cloud child's, always applied): the session starts in its harness's default stance,
    # which a run counting on the mode is told (#987). Codex is left out: it starts in no-approvals
    # whatever the variable says, so there is nothing to tell.
    mode = permission_mode or (None if cloud else os.environ.get("OMNIGENT_PERMISSION_MODE"))
    if mode and agent != "codex" and not applied(mode):
        print(
            f"{agent} takes no permission mode: {mode} was not applied; its session starts in"
            " the harness default",
            file=sys.stderr,
        )
    if agent == "claude" and host_id and host_id != og.host_id and (top_level or lean(role)):
        # the project's .agents/loop.yml, once, on the host the session runs on: a host that can't be read
        # stops the start here, before a session exists
        og.loop_text(workspace or os.getcwd(), host_id)
    # the one read of the loop config, on the host the session runs on, before any session exists
    role_name = Path(role).stem if role else "lead" if top_level else ""
    local = not host_id or host_id == og.host_id
    config = agent_config(workspace or os.getcwd(), og, host_id)
    got = resolve(
        config,
        role_name,
        lambda: job_attributes(role_name, brief, workspace or os.getcwd(), local, about),
        {"model": model, "effort": effort},
    )
    catalog_loaded = False
    catalog_models: list[str] | None = None
    catalog_error: Fail | None = None

    def _load_target_catalog() -> list[str] | None:
        nonlocal catalog_loaded, catalog_models, catalog_error
        if not catalog_loaded:
            catalog_loaded = True
            try:
                catalog_models = og.models(agent, host_id)
            except Fail as e:
                # a current host answers an ACP harness with HTTP 501; an older one says "unsupported for harness" (#2797)
                if e.status != 501 and "unsupported for harness" not in str(e):
                    catalog_error = e
                    catalog_models = None
                else:
                    found = _host_harness_models(og, agent, harness, host_id)
                    catalog_models = found if found else None
        return catalog_models

    if chosen is not None:
        # a verifier's candidate (verifier_candidates): its own entry's model and effort, never another harness's
        own_model, own_effort, own_source = chosen
        got["model"] = (
            (model, "flag") if model else (own_model, own_source if own_model else "harness")
        )
        got["effort"] = (
            (effort, "flag") if effort else (own_effort, own_source if own_effort else "harness")
        )
    else:
        got = _resolve_model_for_harness(
            got,
            config,
            agent,
            harness,
            explicit_model=model,
            explicit_effort=effort,
            og=og,
            host_id=host_id,
            load_catalog=_load_target_catalog,
        )
    (chosen, source), (picked, effort_source) = got["model"], got["effort"]
    print(
        f"model: {chosen or 'the harness default'} (from {source}), effort:"
        f" {picked or 'the harness default'} (from {effort_source})",
        file=sys.stderr,
    )
    model = chosen
    source = f"{source} model"
    if chosen:
        refuse_incompatible_model(chosen, agent, harness, source)
        listed_catalog = _load_target_catalog()
        if catalog_error is not None:
            raise Fail(
                f"{source}: can't read {agent}'s model list ({catalog_error}), so can't check it"
            ) from catalog_error
        if listed_catalog is None:
            # An ACP agent's catalog comes from its own session/new, which the host can't ask
            # before a session exists; the agent refuses or ignores an id it doesn't take.
            print(
                f"{source}: the host has no model list for {agent}; passing it unchecked",
                file=sys.stderr,
            )
            listed = [chosen]
        else:
            listed = listed_catalog
        try:
            named = family_alias(og, agent, chosen, listed, host_id)
        except Fail as e:
            raise Fail(f"{source}: {e}") from e
        if named != chosen:
            print(
                f"{source}: {agent} lists {named}, not {chosen}; sending {named}", file=sys.stderr
            )
            model = chosen = named
        if chosen not in listed:
            raise Fail(f"{source}: {agent} lists no such model; it lists {', '.join(listed)}")
        if (newer := newer_generation(chosen, listed)) and not allow_older_model:
            raise Fail(
                f"{source}: {chosen} is an older generation; {agent} lists {', '.join(newer)}."
                " Run on the newest generation's model of the tier, else of the next tier up"
                f" ({LOOP} SKILL.md, Models), or pass --allow-older-model for a"
                " deliberate pin"
            )
    if picked:
        source = f"{effort_source} effort"
        if harness not in EFFORTS:
            raise Fail(
                f"{source}: {agent} runs {harness}, which applies no effort,"
                " so its signature would name an effort it doesn't run"
            )
        if fixed := EFFORTS[harness]:
            if picked not in fixed:
                raise Fail(
                    f"{source}: {agent} runs only {', '.join(fixed)} and drops any other"
                    " level, so its signature would name an effort it doesn't run"
                )
        else:
            try:
                levels = og.effort_levels(agent, chosen, host_id)
            except Fail as e:
                raise Fail(
                    f"{source}: can't read {agent}'s model list ({e}), so can't check it"
                ) from e
            # a model whose row names no levels leaves nothing to check against
            if levels and picked not in levels:
                raise Fail(
                    f"{source}: {chosen or 'the default model'} on {agent} runs only"
                    f" {', '.join(levels)} and launches any other level as one of those,"
                    " so its signature would name an effort it doesn't run"
                )
    effort = picked
    # only claude-cloud: elsewhere the model id or the server's record can still give the effort, so the check after the
    # create decides
    if reviews(role) and harness == CLOUD_HARNESS and not resolve_effort(harness, model, effort)[0]:
        raise Fail(
            f"the verifier's effort can't be resolved on {harness}: it runs in the cloud, where no harness config is"
            " readable from here. Pass --effort, or set agents.verifier.effort in loop.yml; no session was created"
        )
    # its load lands on the host --host names, else this one; a cloud start's bridge runs there
    # too, but its work runs in the VM, so it is judged on memory alone (#868)
    target = host_id or og.host_id
    where = host_name(og, target)  # its limits' key; ``name`` below is the session's title
    refuse_orchestration_host(og, where, agy, role, manager=manager)
    wait_for_room(og, target, where, cloud, needs_mb)
    # blanking preserves newlines, so the line number below stays exact
    if span := EMPTY_SPAN.search(_blank_code_spans(brief)):
        line = brief[: span.start()].count("\n") + 1
        raise Fail(
            f"brief line {line} has an empty `` span: a name lost in an unquoted heredoc; quote it (<<'EOF')"
        )
    by_file = briefed_by_file(og, agent, host_id)
    # agy on another host takes the same short message: its render check reads the pasted brief's
    # first line, which a long paste scrolls away, so the brief goes to a file on that host
    far_file = agy and not by_file and bool(host_id and host_id != og.host_id)
    # a cloud VM or another host has its own cores, and a top-level lead caps its own children
    lock = heavy_lock() if by_file and not top_level else ""
    # The AGENT_SIGNATURE line goes atop it once the session exists: its model is the one the
    # server took for it, never the id asked for.
    body = (f"LOOP_HEAVY_LOCK={lock}\n" if lock else "") + first_message(
        cloud,
        top_level,
        pr,
        report,
        role,
        brief,
        inline_role=cloud or bool(host_id and host_id != og.host_id),
        one_command=one_command,
    )
    brief_file = brief_of(report)

    def message(full: str) -> str:
        # Omnigent labels a child by a model summary of this first message, not by its title, so
        # the title leads: a generic line gets labels like "Read Brief and Execute".
        if not (by_file or far_file):
            # A file here is not on that host, nor where a non-native agent runs its tools (a
            # cloud VM); inline, a Claude lead may read it as pasted text and ask its starter for a
            # go-ahead.
            return f"Work on {title}. Your brief:\n\n{full}"
        # The brief goes in a file beside the report and the message only names it: a child can
        # receive an inline brief as pasted text, which it will not take instructions from.
        return f"Work on {title}: read {brief_file} and do what it says."

    digest = hashlib.sha256(message(body).encode() + b"\0" + body.encode()).hexdigest()
    if not top_level and (held := holder(og, title, digest, report)):
        return held, []
    # A role child changes the tree it runs in, so two on one host and workspace move it under
    # each other (#750); a cloud session's workspace only seeds its own clone in a VM, and a start
    # without a role (a lead) coordinates from a shared checkout.
    if role and not cloud:
        place, on = workspace or os.getcwd(), host_id or og.host_id
        if reviews(role) and on != og.host_id:
            # it fetches and works in a detached worktree of its own under the clone, never
            # switching the clone's branch, so the leads that hold the clone keep it
            print(
                f"workspace {place} on host {on} may be in use: the verifier works in its own worktree",
                file=sys.stderr,
            )
        elif users := og.users(place, on):
            named = ", ".join(f"{s.get('id')} {s.get('title') or ''}".rstrip() for s in users)
            raise Fail(
                f"workspace {place} is in use on host {on} by live session {named}: give each"
                " child its own worktree, the project's layout (under the engineering loop,"
                " .agents/loop.md § Worktree)"
            )
    reasons: list[str] = []
    survivors: list[str] = []

    def abandon(sid: str) -> None:
        try:
            og.archive(sid)
        except Fail as e:
            survivors.append(sid)
            print(f"abandoned session {sid} survives: {e}", file=sys.stderr)

    def died(sid: str) -> str:
        """The error a session failed with, for the start's own failure: a vendor's refusal is only there."""
        try:
            error = (og.info(sid).get("last_task_error") or {}).get("message")
        except Fail:
            return ""
        return f" ({error})" if error else ""

    def failed(reason: str) -> Fail:
        left = f"; abandoned sessions survive: {', '.join(survivors)}" if survivors else ""
        return Fail(reason + left)

    refuse_unready_harness(og, host_id, harness, agent)
    # the PR's repository, before any session exists: a failure here leaves nothing to abandon (#1167)
    slug = pr_repo(*pr_where(og, pr, workspace, host_id)) if pr and not reviews(role) else ""
    # a verifier's PR label, set at create: a repository that doesn't resolve leaves the bare number,
    # since on a verifier the label is telemetry only (reap holds no verifier) and never stops a start
    label = ""
    if about and reviews(role):
        try:
            label = f"{pr_repo(*pr_where(og, about, workspace, host_id))}#{int(about)}"
        except Fail:
            label = f"#{int(about)}"
    # one running session per PR and role (#1806): a second worker or verifier started while the first runs repeats its
    # whole run on the same head, so the start waits until the first ends or is stopped
    kind = Path(role).stem if role else ""
    held = f"{slug}#{pr}" if slug else label
    head = (
        pr_head_sha(label) if label and reviews(role) else ""
    )  # a repo-less label has none (#2987)
    # a Codex verifier on a PR head an earlier verifier session already took (running or not): the same pass
    # again, refused with that session's link before the running-twin refusal, which names no link (#2987)
    again = bool(head and label and reviews(role) and "codex" in harness)
    if again and (first := earlier_verifier_session(og, label, head, harness=harness)):
        raise Fail(second_pass_refusal(og, label, head, first))
    if (
        declares(role_fields(role), "one-per-pr")
        and held
        and (twin := running_twin(og, held, kind))
    ):
        raise Fail(
            f"PR {held} already has a running {kind}, {twin}: wait on it, or stop it with"
            f" `reap --force {twin}`, then start again"
        )
    # Omnigent refuses a sibling with a title an earlier child holds, archived or not, abandoned
    # here or left by an earlier run: each refusal and each abandon moves to the next <title>-r<n>.
    n = 0
    for attempt in range(attempts):
        if attempt:  # the host that just missed a brief takes no second session while it is over capacity (#4778)
            try:
                wait_for_room(og, target, where, cloud, needs_mb)
            except Fail as e:
                failure = failed("start failed: " + "; ".join([*reasons, str(e)]))
                raise (
                    OverCapacity(str(failure)) if isinstance(e, OverCapacity) else failure
                ) from e
        # ponytail: whole seconds of the server's clock against this host's; a skewed server
        # misses the match and fails as before. Upgrade: an idempotency key, once Omnigent has one.
        began, found = int(time.time()), None
        while True:
            name = title if n == 0 else f"{title}-r{n + 1}"
            n += 1
            try:
                sid, error = (
                    og.create(
                        agent,
                        name,
                        model,
                        parentless,
                        workspace,
                        permission_mode,
                        host_id,
                        role,
                        effort,
                        label,
                        mcp_registry_services,
                        direct,
                        **({"cloud": cloud_body} if cloud_body else {}),
                        **({"head": head} if head and label else {}),
                    ),
                    None,
                )
            except Fail as e:
                if not taken(e):
                    error = e
                elif n < TITLES:
                    print(f"title {name} is taken", file=sys.stderr)
                    continue
                else:
                    raise failed(f"start failed: titles {title} to {name} are taken") from e
            break
        if error:  # a create lost in transit can have made the session: brief that one
            if not ambiguous(error):
                raise failed(f"start failed: {error}") from error
            found = og.find(name, began, parentless)
            # the server can still be making a claude-cloud session on another host after the
            # timeout, so look again before a rerun creates a second one (#838)
            for _ in range(
                int(HTTP_SECONDS / (POLL_SECONDS or 1)) if timed_out(error) and not found else 0
            ):
                time.sleep(POLL_SECONDS)
                if found := og.find(name, began, parentless):
                    break
            if not found:
                raise failed(f"start failed: {error}") from error
            print(
                f"create failed ({error}); briefing session {found}, made anyway", file=sys.stderr
            )
            sid = found
        if name != title:
            print(f"session {sid} is titled {name}", file=sys.stderr)
        # two starts within one second both passed the check above: the earlier-created session keeps the head,
        # the other is abandoned (#2987)
        if again and (first := earlier_verifier_session(og, label, head, own=sid, harness=harness)):
            abandon(sid)
            raise failed(second_pass_refusal(og, label, head, first))
        try:
            took = og.info(sid)
        except Fail as e:  # the session is there, so a brief signed "?" beats none
            took = {}
            print(f"no session record read back for {sid} ({e}): it signs ?", file=sys.stderr)
        # what the session got, never what was asked: the server's default can differ from both
        got = granted_mode(took) if took else "unknown (its record could not be read)"
        print(f"session {sid}: permission mode {got}", file=sys.stderr)
        if pr and not reviews(role):
            # the PR `reap` reads to hold this worker until it closes: an unlabelled one can be
            # neither held nor found by `reap --merged`, so a failed label fails the start
            try:
                had = (took.get("labels") or {}).get(PR_LABEL, "")
                og.label(sid, {PR_LABEL: with_refs(had, [f"{slug}#{pr}"])})
            except Fail as e:
                abandon(sid)
                raise failed(f"start failed: {sid}: not labelled with PR #{pr}: {e}") from e
        if keep:  # finish_delivered reads it, whoever takes the result
            try:
                og.label(sid, {KEEP_LABEL: "1"})
            except Fail as e:
                abandon(sid)
                raise failed(f"start failed: {sid}: not labelled --keep: {e}") from e
        used = took.get("model_override") or took.get("llm_model")
        # this machine's config speaks only for a harness that runs here: a cloud VM or another host has its own
        local = not cloud and (not host_id or host_id == og.host_id)
        config = (dict(os.environ), Path.home()) if local else None
        agent_name = str(took.get("agent_name") or agent or "")
        sig = signature(harness, used, took.get("reasoning_effort"), config, agent_name)
        if reviews(role) and sig.endswith("/?"):
            # a verifier's report names the effort it ran at: one that can't be told is refused, never signed `?`
            looked = resolve_effort(harness, used, took.get("reasoning_effort"), config)[1]
            if not local:
                looked.append(
                    "no harness config (it runs in the cloud or on another host, not readable from here)"
                )
            how = (
                "Pass --model with an id that carries its effort (gemini-helium-medium)"
                if harness in (AGY_HARNESS, AGY_CLOUD_HARNESS)
                else "Pass --effort"
            )
            abandon(sid)
            raise failed(
                f"start failed: {sid}: the verifier's effort can't be resolved on {harness}; looked at"
                f" {'; '.join(looked)}. {how}"
            )
        # a lead's signature carries its session (`Impl: <signature> · Session: <link>`), so the one line it copies into
        # its PR body names the session behind the PR (#2825), a convention nothing gates on (#4679)
        named = (
            f" · Session: {lead_link(og, sid, workspace, host_id)}" if top_level and not pr else ""
        )
        full = f"AGENT_SIGNATURE={sig}{named}\n" + body
        text = message(full)
        if by_file:
            brief_file.parent.mkdir(parents=True, exist_ok=True)
            brief_file.write_text(full)
        try:
            if far_file:
                file_write(og, sid, brief_file, full, True)
            for local in files or []:  # before the brief, which names them
                file_write(og, sid, report.parent / local.name, local.read_text(), True)
        except Fail as e:
            abandon(sid)
            raise failed(f"start failed: {sid}: a --file did not reach its host: {e}") from e
        if subscribe and top_level:
            # A top-level lead has no parent to tell: the root of the starter's session tree hears
            # its turn ends and prompts instead, revived if its runner was reaped. Not the starter:
            # a lead's helper child goes idle or is closed long before then.
            try:
                if not (me := own_id()):
                    raise Fail("this shell does not name its Omnigent session")
                try:
                    me = og.info(me).get("root_conversation_id") or me
                except Fail as e:  # the starter, as before, rather than no one
                    print(f"no root session for {me} ({e}); subscribing it", file=sys.stderr)
                og.subscribe(me, sid)
            except Fail as e:
                print(f"not subscribed to {sid} ({e}); follow it with watch", file=sys.stderr)
        elif subscribe and (me := own_id()) and (parentless or me != parent_id()):
            # a sub-agent's own child is its primary session's sub-agent, so Omnigent tells that one, not the caller;
            # the parent hears its child unasked, and a second subscription would wake it twice (#5158)
            try:
                og.subscribe(me, sid)
            except Fail as e:
                print(f"not subscribed to {sid} ({e}); follow it with watch", file=sys.stderr)
        try:
            if not (found and delivered(og, sid, text, 0)):  # a found one may hold the brief
                # claude-cloud-run's brief goes unprefixed; BRIEF still marks it as agent-posted
                send_to_confirm(og, sid, text, prefix=not one_command)
            # a slow server can miss the confirm window yet take the brief a moment later
            if delivered(og, sid, text, confirm_seconds) or started_late(og, sid, text):
                if not top_level:
                    try:
                        held_of(report).parent.mkdir(parents=True, exist_ok=True)
                    except OSError as exc:
                        raise Fail(
                            f"cannot create report directory {held_of(report).parent}: {exc}"
                        ) from exc
                    held_of(report).write_text(json.dumps({"sid": sid, "brief": digest}))
                return sid, survivors
        except Interrupted:  # the brief may be in: archiving would lose the child's work
            print(sid)
            print(
                f"interrupted while confirming delivery: session {sid} may hold the brief;"
                f" check `status {sid}` before starting another",
                file=sys.stderr,
            )
            raise
        except Fail as e:
            why = died(sid)
            abandon(sid)
            raise failed(f"start failed: {sid}: {e}{why}") from e
        reasons.append(f"{sid}: brief not in history after {confirm_seconds:.0f}s{died(sid)}")
        abandon(sid)
    raise failed("start failed: " + "; ".join(reasons))


def holder(og: Omnigent, title: str, digest: str, report: Path) -> str | None:
    """The live child of the parent, titled ``title`` or one of its ``-r<n>`` retries, that the last
    start for ``report`` briefed with this same text (``digest``): a second start of the same brief,
    usually after a ``run`` that failed on its own while the child worked on, would pay for the
    same work twice. The record names the child, since neither its history (a rolling page) nor
    the brief file (rewritten by the next start) still shows what it was given. A failed child is
    no holder. One that already wrote ``report`` since it was made has finished: refused, so the
    caller reads that report rather than waiting on a turn that has ended."""
    try:
        held = json.loads(held_of(report).read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(held, dict) or held.get("brief") != digest:
        return None
    for child in og.siblings(title):
        sid = str(child["id"])
        if sid != held.get("sid") or og.info(sid).get("status") == "failed":
            continue
        if (
            report.is_file()
            and report.stat().st_mtime > float(child.get("created_at") or 0)
            and not launcher_failed(report)
        ):
            raise Fail(f"session {sid} already wrote {report} for this brief: read it")
        print(f"session {sid} already holds this brief: attaching to it", file=sys.stderr)
        return sid
    return None


def wait(
    og: Omnigent,
    sid: str,
    report: Path,
    timeout: float = 3 * 3600,
    verdict: bool = False,
    since: int | None = None,
    pr: int | None = None,
    baseline: list[str] | None = None,
    relaunch: Callable[[], str] | None = None,
    home: bool = False,
) -> str:
    """Return the report path, or raise with the child's last message once it cannot deliver one.

    With ``verdict`` (a verifier), the report counts only once it has a ``SATISFIED:`` line: a
    verifier can write its findings before its gate run ends. Raises ``Asked`` with the question's
    path when the child wrote one instead. Fails when the turn ends without a report, when the
    child is blocked on a prompt it already declined, or after ``timeout`` seconds. Each other prompt
    holding the child's input is declined (``decline_prompts``), and the wait goes on. With ``since``
    (a follow-up), only a report modified after that ``st_mtime_ns`` counts: the one from the earlier turn is still there. A report that counts is returned once
    ``settled``, read again first, since the child can rewrite it until its turn ends. With ``pr``
    (a cloud worker), a turn whose last message links a comment on that PR (created after ``since``)
    has that comment's body written to ``report`` as the report; a file already there never counts,
    since only this wait writes it. A host child's report fails the wait while its workspace holds
    a tracked change missing from ``baseline`` (its ``tracked_changes`` at the start; without one,
    any), naming each path: the child left a mutation or an edit behind. A cloud child (``pr``) or
    one on another host is not checked here, since its tree is not this one. A child
    recovers once from each failure that is no fault of its own (``recovery``): a cloud one that failed in setup goes to ``relaunch``, which briefs a fresh
    session the same way (``run``'s; without it, it fails), a cloud one that stalled gets one continue
    message, and one that crashed (its terminal exited, its runner gone) is resumed in place, a
    ``revive`` and one ``CRASHED`` message (#3360); a second of any fails, naming the first, and a
    failed revive fails at once. Every failure line but a setup failure's names the resume,
    ``relay --unarchive <sid> <message>``, before a fresh run (``resume_advice``). An ``acp:claude-cloud`` child without
    ``pr`` reports in its last message (``CLOUD_REPLIES``), since its files stay in its VM: a turn
    ending on a marked report (``cloud_reply``) has it written to ``report`` (on the session's
    host), one ending on a marked question has it written to ``<report>.question`` and raises
    ``Asked``, and any other gets the nudge; a file already there never counts, as with ``pr``.
    With ``home`` (a cloud ``run --host``, whose caller reads it) that reply is written here instead.
    An ``acp:claude-cloud`` child (with or without ``pr``) whose idle turn waits on its own
    background run (``pending_runs``) is working: no nudge and no fail, a ``CLOUD_CHECK_IN`` every
    ``CLOUD_CHECK_IN_SECONDS`` instead, and a fail only at ``timeout``, naming the runs (#959).
    """
    deadline = time.monotonic() + timeout
    far = False  # on another host (no ``pr``): its files are read through its file API, not here
    cloud = False  # an acp:claude-cloud child without ``pr``: its last message is the report
    idle_since, nudged = None, False
    told: list[str] = []  # the background runs last named as what an idle cloud child waits on
    checked = 0.0  # when the idle cloud child was last checked in on (or first seen pending)
    recovered: dict[str, str] = {}  # what each recovery so far did, by its kind
    continued: float | None = None  # when the stalled or crashed session was told to continue
    resumed = ""  # the kind of that continue: ``stall`` or ``crash``
    ended: dict[str, float] = {}
    pane_ids: set[str] | None = (
        None  # the Error IDs an Antigravity pane showed when this wait attached
    )
    question = question_of(report)
    declined: set[str] = set()  # the prompts this wait declined
    repo = ""  # the PR's repository, from the session's workspace as ``start`` names it (#3223)
    dropped: set[str] = set()  # the links to PR ``pr`` in another repository, told once each

    def repo_of(info: dict) -> str:
        nonlocal repo
        repo = repo or pr_repo(*pr_where(og, pr, info.get("workspace"), info.get("host_id")))
        return repo

    missing = (
        f"a verdict in {report}"
        if verdict
        else f"a report comment on PR #{pr}"
        if pr
        else str(report)
    )

    def stamp(path: Path) -> int | None:
        return file_mtime(og, sid, path, far)

    def counts() -> bool:
        if pr or cloud or (mtime := stamp(report)) is None:
            return False
        text = file_text(og, sid, report, far)
        return (
            (since is None or mtime > since)
            and not FAILED_LINE.fullmatch(text)
            and (not verdict or bool(VERDICT.search(text)))
        )

    while True:
        info = og.info(sid)
        far = not pr and elsewhere(og, info)
        on_cloud = cloud_session(og, info)
        cloud = not pr and on_cloud
        runs: list[str] = []
        if stamp(question) is not None:
            raise Asked(str(question))
        status = str(info.get("status"))
        error = (info.get("last_task_error") or {}).get("message") or ""
        code = str((info.get("last_task_error") or {}).get("code") or "")
        if status in RUNNING or continued and time.monotonic() - continued >= CONTINUE_SECONDS:
            continued = None
        elif (
            continued
            and status == "failed"
            and recovery(error, [], code) == resumed  # another error is a new failure
            and time.monotonic() < deadline
        ):  # the stall's or crash's own end: its new turn is to come
            time.sleep(POLL_SECONDS)
            continue
        items = og.items(sid)
        last = last_message(items)
        said = last_said(items)
        if counts() and settled(stamp(report), info, items, ended, sid) and counts():
            if status in RUNNING and not prompts_of(info):
                print(
                    f"session {sid} still reads {status}, but its report and history were quiet"
                    f" for {SETTLE_SECONDS:.0f}s: taking the report (a lost turn end)",
                    file=sys.stderr,
                )
            break
        if pane_ids is None and agy_session(info):
            pane_ids = agy_pane_ids(sid)
        if not counts() and (banner := agy_silent_banner(sid, info, items, pane_ids)):
            raise agy_quota_failure(sid, banner)
        # a report that counts is taken once settled; past the deadline the timeout below ends the wait
        if (
            not counts()
            and time.monotonic() < deadline
            and decline_prompts(og, sid, info, declined)
        ):
            time.sleep(POLL_SECONDS)  # its turn goes on with the denial
            continue
        # Idle with the brief last is a turn that ended with no output (codex forwarder maps an
        # empty completed turn to idle), unless it is the launch idle, the gap before a follow-up's
        # turn or a mid-turn idle: so only once the idle outlasted IDLE_GRACE_SECONDS.
        idle_since = (idle_since or time.monotonic()) if status not in RUNNING else None
        empty_turn = idle_since is not None and time.monotonic() - idle_since >= IDLE_GRACE_SECONDS
        turn_ended = status not in RUNNING and (
            status == "failed" or (last is not None and last.get("role") != "user") or empty_turn
        )
        if turn_ended and not counts():
            time.sleep(POLL_SECONDS)  # a report written just before the turn ended
        # before pr_report: an unposted report may link earlier comments on its PR
        if turn_ended and pr and (marked := UNPOSTED_LINE.match(said.lstrip())):
            body = said.lstrip()[marked.end() :].lstrip("\n")
            # a re-attached wait finds the report it already posted
            if not (report.exists() and report.read_text() == body):
                denied(body)
                url = gh(
                    "api",
                    f"repos/{repo_of(info)}/issues/{pr}/comments",
                    "-f",
                    f"body={body}",
                    "--jq",
                    ".html_url",
                )
                print(
                    f"session {sid} could not post its report; posted it: {url.strip()}",
                    file=sys.stderr,
                )
                report.parent.mkdir(parents=True, exist_ok=True)
                report.write_text(body)
                carry_files(body, report)
            break
        if (
            turn_ended
            and pr
            and (body := pr_report(said, pr, repo_of(info), since, dropped)) is not None
        ):
            denied(body)  # posted already, but neither it nor its files land here
            report.parent.mkdir(parents=True, exist_ok=True)
            report.write_text(body)
            carry_files(body, report)
            break  # the turn has ended on the comment's URL: nothing rewrites it now
        if (
            turn_ended
            and cloud
            and status != "failed"
            and (reply := cloud_reply(items, verdict))
            and not on_own_run(items)
        ):
            kind, body = reply
            path = question if kind == "question" else report
            there = far and not home
            if not there:
                path.parent.mkdir(parents=True, exist_ok=True)
            file_write(og, sid, path, body, there)
            if kind == "question":
                raise Asked(str(question))
            break  # the turn has ended on it: a later turn is a follow-up's
        # a report that counts is final once settled, at a later look, within the deadline
        if turn_ended and not counts():
            if stamp(question) is not None:
                raise Asked(str(question))
            if banner := agy_quota_banner(info, items):
                raise agy_quota_failure(sid, banner)
            cooled = ""  # the pool a spent daily quota just cooled down
            if status == "failed":
                error = (info.get("last_task_error") or {}).get("message") or "(no last_task_error)"
                if cooled := record_session_cooldown(info, items):
                    print(cooled, file=sys.stderr)
                elif harness_name := harness_of_session(info):
                    texts = [error] + [
                        text_of(i)
                        for i in reversed(items)
                        if i.get("role") != "assistant" and i.get("role") != "user"
                    ]
                    for snippet in texts:
                        if failure := classify_harness_failure(snippet):
                            record_harness_unavailable(
                                harness_name, failure[0], reset=failure[1], detail=snippet
                            )
                            break
                # a fresh or resumed session on a spent allowance fails the same way
                kind = None if cooled else recovery(error, items, code)
                if kind == "setup" and kind not in recovered and relaunch:
                    old, sid = sid, relaunch()
                    recovered[kind] = (
                        f"session {old} failed in setup before its first turn ({error});"
                        f" its brief went once to a fresh session {sid}"
                    )
                    ended, nudged = {}, False
                    print(recovered[kind], file=sys.stderr)
                elif kind == "stall" and kind not in recovered:
                    send_to_confirm(og, sid, CONTINUE)
                    delivered(og, sid, CONTINUE, 60.0)
                    recovered[kind] = (
                        f"session {sid} stalled ({error}); sent it one continue message"
                    )
                    continued, resumed = time.monotonic(), kind
                    print(recovered[kind], file=sys.stderr)
                elif kind == "crash" and kind not in recovered:
                    try:
                        revive(og, sid)
                    except Gone as e:
                        raise Fail(
                            "".join(f"{r}\n" for r in recovered.values())
                            + f"session {sid} crashed ({error}) and its resume in place failed: {e}"
                            "\nthe resume in place failed, so start a fresh run (or relay to the session"
                            " that started it)"
                            f"\nrunner log: {runner_log(info)}\nlast message: {said}"
                        ) from e
                    send_to_confirm(og, sid, CRASHED)
                    delivered(og, sid, CRASHED, 60.0)
                    recovered[kind] = (
                        f"session {sid} crashed ({error}); resumed it in place and sent it one"
                        " continue message"
                    )
                    continued, resumed = time.monotonic(), kind
                    print(recovered[kind], file=sys.stderr)
                else:
                    # a session that failed before its first turn holds nothing to resume
                    advice = (
                        "it failed before its first turn, so it holds nothing to resume: a fresh run"
                        if kind == "setup"
                        else resume_advice(sid)
                    )
                    raise Fail(
                        "".join(f"{r}\n" for r in recovered.values())
                        + f"session {sid} ended (failed): {error}\n{advice}"
                        f"\nrunner log: {runner_log(info)}\nlast message: {said}"
                    )
                idle_since = None
                continue
            runs = pending_runs(items) if on_cloud else []
            if runs:  # working on its own run, not failed: no nudge, no fail until the deadline
                now = time.monotonic()
                if runs != told:
                    print(
                        f"session {sid} is idle on its own background run {', '.join(runs)}:"
                        " waiting for its report",
                        file=sys.stderr,
                    )
                    told, checked = runs, checked or now
                if now - checked >= CLOUD_CHECK_IN_SECONDS and now < deadline:
                    check = CLOUD_CHECK_IN.format(runs=", ".join(runs))
                    send_to_confirm(og, sid, check)
                    # else its old last message reads as this turn's
                    delivered(og, sid, check, 60.0)
                    checked, idle_since = time.monotonic(), None
                    continue
            elif not nudged:  # often a turn ended on a background command: one reminder
                nudge = (
                    (HELD_NUDGE if os.environ.get(DENY_LIST) else PR_NUDGE).format(
                        pr=pr, unposted=UNPOSTED
                    )
                    if pr
                    else CLOUD_NUDGE
                    if cloud
                    else NUDGE.format(report=report)
                )
                print(
                    f"session {sid} ended ({status}) without {missing}; nudging once",
                    file=sys.stderr,
                )
                send_to_confirm(og, sid, nudge)
                delivered(og, sid, nudge, 60.0)  # else its old last message ends the wait at once
                idle_since, nudged = None, True
                continue
            else:
                raise Fail(
                    f"session {sid} ended ({status}) without {missing}\nlast message: {said}"
                )
        if time.monotonic() >= deadline:
            on = f", still idle on its own background run {', '.join(runs)}" if runs else ""
            raise Fail(
                f"session {sid} gave no {'verdict' if verdict else 'report'} after {timeout:.0f}s{on}\nlast message: {said}"
            )
        time.sleep(POLL_SECONDS)
    workspace = info.get("workspace")
    if verdict and elsewhere(og, info) and not pr:
        # the file API reads and writes files, it runs no git: its own worktree is the verifier's
        print(
            f"session {sid} runs on another host: its worktree's tracked changes are not checked here",
            file=sys.stderr,
        )
    if workspace and not elsewhere(og, info) and not pr and not cloud:
        before = set(baseline or [])
        if left := [line for line in tracked_changes(Path(workspace)) if line not in before]:
            raise Fail(
                f"session {sid} reported, but tracked files in {workspace} changed while it ran: "
                + ", ".join(line[3:].split("\t")[0] for line in left)
                + " (its own mutation, or another edit in that tree since it started)"
                + f"\nreport: {report}"
            )
    # the repository is read only for a session that names a claude/ branch: one with none has no side branch
    if (
        pr
        and str(info.get("git_branch") or "").startswith("claude/")
        and (line := side_branch(info, pr, repo_of(info)))
    ):
        print(f"session {sid}: {line}", file=sys.stderr)
    if pr:
        report_text = (
            report.read_text(encoding="utf-8", errors="replace") if report.is_file() else ""
        )
        reported_text = f"{said}\n{report_text}" if report_text else said
        if mismatch := reported_head_mismatch(
            reported_text, repo_of(info), pr, str(info.get("git_branch") or "")
        ):
            raise Fail(f"session {sid}: {mismatch}")
    return str(report)


REPORTED_HEAD = re.compile(
    r"(?im)^[\s*_#>-]*(?:DONE:|READY(?:\s+FOR\s+VERIFIER)?:)(?P<line>[^\n]*)"
)
COMMIT_SHA = re.compile(r"\b((?=[0-9a-f]*[0-9])[0-9a-f]{7,40})\b", re.IGNORECASE)


def reported_head_mismatch(said: str, repo: str, pr: int, session_branch: str = "") -> str:
    """When a ``DONE:`` or ``READY`` line in ``said`` names a commit SHA that isn't PR ``repo#pr``'s open head,
    return a refusal naming the PR head and the branch holding the reported SHA (#947); else ``""``.
    Lines naming ``merged`` are ignored, and an unreadable PR lookup returns ``""`` rather than failing a watch."""
    candidates: list[str] = []
    for m in REPORTED_HEAD.finditer(said or ""):
        line = m.group("line")
        if re.search(r"\bmerged\b", line, re.IGNORECASE):
            continue
        cleaned = re.sub(r"https?://\S+", "", line)
        if matches := [sm.group(1).lower() for sm in COMMIT_SHA.finditer(cleaned)]:
            candidates = matches
            break
    if not candidates:
        return ""
    try:
        pull = json.loads(gh("api", f"repos/{repo}/pulls/{pr}"))
        if str(pull.get("state") or "").lower() != "open":
            return ""
        head_ref, head_sha = str(pull["head"]["ref"]), str(pull["head"]["sha"]).lower()
    except (Fail, ValueError, KeyError, TypeError):
        return ""
    if any(head_sha.startswith(sha) or sha.startswith(head_sha) for sha in candidates):
        return ""
    found_sha = candidates[-1]
    branches: list[str] = []
    try:
        raw = json.loads(gh("api", f"repos/{repo}/commits/{found_sha}/branches-where-head"))
        if isinstance(raw, list):
            branches = [str(b["name"]) for b in raw if isinstance(b, dict) and b.get("name")]
    except (Fail, ValueError, KeyError, TypeError):
        pass
    if not branches and session_branch and session_branch != head_ref:
        branches = [session_branch]
    held = f" (held by {', '.join(branches)})" if branches else ""
    return (
        f"reported head {found_sha[:12]}{held} is not PR {repo}#{pr}'s head"
        f" {head_ref} at {head_sha[:12]}"
    )


def side_branch(info: dict, pr: int, repo: str) -> str:
    """The warning a cloud worker's report on PR ``pr`` of ``repo`` gets when the ``claude/…`` branch its session pushed
    (its record's ``git_branch``) is not the PR's head branch and holds commits the head lacks: a cloud session pushes
    only to ``claude/*``, so on a PR whose head is ``loop/…`` or ``fix/…`` its fix round lands beside the PR and the
    head never moves, and a lead waiting on the head waits for nothing (#4392). It names the branch, its tip, the head
    and the fast-forward (or, where they diverged, the merge). ``""`` when the session names no ``claude/`` branch, the
    branch is the head, it pushed nothing new or is gone; a read that fails is said, never an error."""
    branch = str(info.get("git_branch") or "")
    if not branch.startswith("claude/"):
        return ""
    try:
        pull = json.loads(gh("api", f"repos/{repo}/pulls/{pr}"))
        head_ref, head_sha = str(pull["head"]["ref"]), str(pull["head"]["sha"])
        if head_ref == branch:
            return ""
        try:
            tip = str(json.loads(gh("api", f"repos/{repo}/branches/{branch}"))["commit"]["sha"])
        except Fail as e:
            if "404" in str(e) or "Not Found" in str(e) or "Branch not found" in str(e):
                return ""  # never pushed, or already deleted
            raise
        if tip == head_sha:
            return ""
        status = json.loads(gh("api", f"repos/{repo}/compare/{head_sha}...{tip}")).get("status")
    except (Fail, ValueError, KeyError, TypeError) as e:
        return (
            f"warning: whether its branch {branch} moved PR #{pr}'s head was not read"
            f" ({' '.join(str(e).split())[:200]}): check that the PR's head holds its commits"
        )
    if status in ("identical", "behind"):
        return ""  # the head already holds every commit of the branch
    said = (
        f"WARNING: it pushed {branch} at {tip[:12]}, but PR #{pr}'s head branch is {head_ref}, still at"
        f" {head_sha[:12]}: the PR did not move, since a cloud session pushes only to claude/* branches."
    )
    fix = (
        f" It fast-forwards: `gh api -X PATCH repos/{repo}/git/refs/heads/{head_ref} -f sha={tip}`."
        if status == "ahead"
        else f" It does not fast-forward ({status}): merge origin/{branch} into {head_ref} and push."
    )
    return (
        said + fix + " A PR whose fix rounds run in the cloud does best on a claude/… head branch."
    )


def recovery(error: str, items: list[dict], code: str = "") -> str | None:
    """Which failure of a child's ``last_task_error`` (its ``message``, and its ``code``) is no
    fault of its own: ``setup``, a cloud bridge's bootstrap failing before the brief reached the
    cloud (no assistant message yet; one after it may have written, so it is no setup failure),
    ``stall``, the cloud session left as it is past the bridge's stall limit, which the next
    message continues, or ``crash``, its terminal exited or its runner went away (``CRASH_CODES``,
    ``CRASHED_ERROR``), which a revive resumes in place with its context; else None."""
    said = any(i.get("type") == "message" and i.get("role") == "assistant" for i in items)
    if SETUP_FAILED in error and not said:
        return "setup"
    if all(s in error for s in STALLED):
        return "stall"
    return "crash" if code in CRASH_CODES or CRASHED_ERROR.search(error) else None


def resume_advice(sid: str) -> str:
    """What a lead does with dead child ``sid``: resume it in place, with its context and
    half-done work, and only once that resume fails start a fresh run (#3360)."""
    return (
        f"resume it in place: `omnigent_agent.py relay --unarchive {sid} <message>`"
        " (it keeps its history and worktree); start a fresh run only if that resume fails"
    )


# A file a cloud worker's report names under tmp/loop/ rides in its comment as this marker line and a
# fenced block (PR_PREAMBLE), since the VM's files never reach the host.
CARRIED = re.compile(
    r"^<!-- file: tmp/loop/(\w(?:[\w.-]*[\w-])?)( \(last lines\))? -->\n(`{3,}|~{3,})[^\n]*\n"
    r"((?:(?!^<!-- file: ).)*?)\n?^\3[ \t]*$",  # a block never runs into the next file's
    re.MULTILINE | re.DOTALL,
)
NAMED_FILE = re.compile(r"\btmp/loop/(\w(?:[\w.-]*[\w-])?)")


def carry_files(body: str, report: Path) -> None:
    """Write each file the cloud report ``body`` carries beside ``report``, saying where it landed;
    a file it names under ``tmp/loop/`` without carrying it, or one that can't be written here, is
    listed as missing. Never raises: the report is in already."""
    carried, tails = {}, set()
    for m in CARRIED.finditer(body):
        carried[m[1]] = m[4]
        if m[2]:
            tails.add(m[1])
    for name in dict.fromkeys(NAMED_FILE.findall(body) + list(carried)):
        path = report.parent / name
        if name == report.name:
            continue
        if name in tails:
            # a cut file under its own name would run or read as the whole one
            print(
                f"missing: tmp/loop/{name} (too long for a comment; its last lines are {path}.tail)",
                file=sys.stderr,
            )
            path = path.with_name(name + ".tail")
        elif name not in carried:
            # a copy here may be the lead's own or a stale one: it can't stand in for the cloud's
            mine = "; this host's own copy stays" if path.exists() else ""
            print(
                f"missing: tmp/loop/{name} (the report names it, its comment does not carry it{mine})",
                file=sys.stderr,
            )
            continue
        try:
            if path.is_symlink():
                path.unlink()  # else the write lands wherever it points
            path.write_text(carried[name] + "\n")
        except OSError as e:
            print(f"missing: tmp/loop/{name} (carried, but not written here: {e})", file=sys.stderr)
        else:
            if name not in tails:
                print(f"brought {path}", file=sys.stderr)


def tracked_changes(workspace: Path) -> list[str]:
    """``git status --porcelain --untracked-files=no`` of ``workspace``, a line per changed tracked
    path with a tab and its content's hash, so a further edit to a file already changed at the
    start shows; none outside a checkout. Untracked files are a verifier's repro files and gate
    staging, not a mutation it left."""
    # -z: raw paths, never quoted; a rename's old path follows as a field of its own
    out = subprocess.run(
        ["git", "-C", str(workspace), "status", "--porcelain", "-z", "--untracked-files=no"],
        capture_output=True,
        check=False,
    )
    fields = out.stdout.decode(errors="surrogateescape").split("\0") if out.returncode == 0 else []
    changed, i = [], 0
    while i < len(fields) and fields[i]:
        line, i = fields[i], i + (2 if fields[i][0] in "RC" else 1)
        try:
            digest = hashlib.sha256((workspace / line[3:]).read_bytes()).hexdigest()[:16]
        except OSError:  # deleted, or a directory
            digest = "-"
        changed.append(f"{line}\t{digest}")
    return changed


def wait_until(cmd: list[str], every: float, limit: float) -> int:
    """Run ``cmd`` every ``every`` seconds until it exits 0 (return 0) or ``limit`` seconds pass
    (return ``LIMIT``). No shell unless ``cmd`` is one."""
    deadline = time.monotonic() + limit
    while True:
        try:
            if subprocess.run(cmd, check=False).returncode == 0:
                return 0
        except OSError as e:
            usage = Fail(f"wait-until: {cmd[0]}: {e.strerror}")
            usage.code = 2
            raise usage from e
        left = deadline - time.monotonic()
        if left <= 0:
            print(f"wait-until: {' '.join(cmd)} did not hold within {limit:.0f}s", file=sys.stderr)
            return LIMIT
        time.sleep(min(every, left))


def pid_of(pid: str) -> int | None:
    """``--pid``'s process while it runs: the number itself, else the one in that file. None for a
    file missing or empty, or a process younger than the file, which is another one the system gave
    the run's pid to."""
    if pid.isdigit():
        return int(pid) if alive(int(pid)) else None
    try:
        text = Path(pid).read_text().strip()
        written = time.time() - Path(pid).stat().st_mtime
    except OSError:
        return None
    if not text.isdigit() or not alive(int(text)):
        return None
    age = elapsed(int(text))
    return int(text) if age is not None and age + PID_SLACK >= written else None


PROC = Path("/proc")  # Linux's process table, read for a process's state; absent on macOS


def alive(pid: int, group: bool = False) -> bool:
    """Whether ``pid`` still runs, or with ``group`` any member of the process group it leads. A
    zombie does not: a PID 1 that never reaps (a container's) keeps one for good, and signal 0 still
    answers for it (#3867). Linux reads each state from ``/proc``; elsewhere signal 0 decides, EPERM
    meaning another user's live pid, but for a group what macOS answers once only zombies are left."""
    if (PROC / "self/stat").exists():
        for stat in PROC.glob("[0-9]*/stat") if group else [PROC / str(pid) / "stat"]:
            try:  # after the name in brackets, which may hold any byte: state, ppid, pgrp
                state, _, pgrp = stat.read_bytes().rsplit(b")", 1)[1].split()[:3]
            except (OSError, IndexError, ValueError):  # ended meanwhile
                continue
            if state not in (b"Z", b"X") and (not group or int(pgrp) == pid):
                return True
        return False
    try:
        (os.killpg if group else os.kill)(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return not group
    return True


def elapsed(pid: int) -> float | None:
    """Seconds since ``pid`` started, from ``ps -o etime=`` (``[[dd-]hh:]mm:ss``), or None once it
    is gone. A ``Fail`` when ``ps`` cannot say for a live one, since a pid of unknown age may be
    another process the system gave it to."""
    try:
        ps = subprocess.run(
            ["ps", "-o", "etime=", "-p", str(pid)], capture_output=True, text=True, check=False
        )
        out, why = ps.stdout.strip(), ps.stderr.strip() or f"exit {ps.returncode}"
    except OSError as e:
        out, why = "", str(e)
    if not (m := re.fullmatch(r"(?:(?:(\d+)-)?(\d+):)?(\d+):(\d+)", out)):
        if not alive(pid):
            return None
        raise Fail(f"cannot tell whether pid {pid} is the run's: ps -o etime= failed: {why}")
    days, hours, minutes, seconds = (int(g or 0) for g in m.groups())
    return ((days * 24 + hours) * 60 + minutes) * 60 + seconds


def run_of(pid: str) -> str | None:
    """The pid ``--pid`` names: the number itself, else the one in that file; None for a file
    missing or empty."""
    if pid.isdigit():
        return pid
    try:
        text = Path(pid).read_text().strip()
    except OSError:
        return None
    return text if text.isdigit() else None


def run_lines(log: Path, run: str | None) -> list[str] | None:
    """The log's non-blank lines, or with ``run`` only those after its last ``run <run>`` line, the
    marker the detached recipe (the loop's verifier role) writes before its command starts; None when it is
    unreadable or holds no such marker, since a reused log path holds the previous run's lines."""
    try:
        lines = [line for line in log.read_text(errors="replace").splitlines() if line.strip()]
    except OSError:
        return None
    if run is None:
        return lines
    starts = [i for i, line in enumerate(lines) if line.strip() == f"run {run}"]
    return lines[starts[-1] + 1 :] if starts else None


def _exit_match(
    lines: list[str], run: str | None = None, *, legacy: bool = False
) -> tuple[int, int] | None:
    """``(index, code)`` of the run's exit marker in ``lines``, or None.

    With ``run`` (a ``--pid`` wait), only ``loop-exit <run> <n>`` counts while the process lives,
    so a command printing ``exit 0`` never ends the wait early (#1607); with ``legacy=True`` (once
    the pid is gone), a final bare ``exit <n>`` line still counts so logs written by the old recipe
    keep working. Without ``run`` (``--log`` alone), ``loop-exit <pid> <n>`` is preferred and bare
    ``exit <n>`` still matches.
    """
    token = rf"loop-exit {re.escape(run)} (\d+)" if run is not None else r"loop-exit \d+ (\d+)"
    for i in range(len(lines) - 1, -1, -1):
        if m := re.fullmatch(token, lines[i].strip()):
            return i, int(m[1])
    if run is None:
        for i in range(len(lines) - 1, -1, -1):
            if m := re.fullmatch(r"exit (\d+)", lines[i].strip()):
                return i, int(m[1])
    elif legacy and lines and (m := re.fullmatch(r"exit (\d+)", lines[-1].strip())):
        return len(lines) - 1, int(m[1])
    return None


def exit_of(log: Path, run: str | None = None, *, legacy: bool = False) -> int | None:
    """The code on the run's exit line in ``run_lines(log, run)``, or None."""
    found = _exit_match(run_lines(log, run) or [], run, legacy=legacy)
    return found[1] if found else None


def lock_wait(log: Path, run: str | None = None) -> str | None:
    """The lock path of a run's last ``lock <path>`` line when no ``locked`` line follows it (the
    run waits on the host's gate slot, so its budget has not started), else None."""
    lines = run_lines(log, run) or []
    for line in reversed(lines):
        if line.strip() == "locked":
            return None
        if line.startswith("lock "):
            return line[5:].strip()
    return None


def lock_holder(lock: str) -> str:
    """The pid the lock file names while that process lives, else ``unknown``."""
    try:
        text = Path(lock).read_text().strip()
    except OSError:
        return "unknown"
    return text if text.isdigit() and alive(int(text)) else "unknown"


def lock_text(log: Path, run: str | None) -> str | None:
    """``waiting on the gate lock (held by <pid>)`` while the log shows a lock wait, else None."""
    lock = lock_wait(log, run)
    return None if lock is None else f"waiting on the gate lock (held by {lock_holder(lock)})"


PROGRESS_LINES = 3  # the log lines wait-for prints with ``still running``
LOG_MARKERS = re.compile(r"(run \d+|lock .*|locked)")  # the detached recipe's own lines


def log_progress(log: Path, run: str | None) -> list[str]:
    """The last ``PROGRESS_LINES`` lines of the run's log that are its command's output, not the
    detached recipe's markers, so a ``still running`` shows how far the run has got."""
    lines = [x for x in run_lines(log, run) or [] if not LOG_MARKERS.fullmatch(x.strip())]
    return lines[-PROGRESS_LINES:]


def log_outcome(log: Path, code: int, run: str | None = None, *, legacy: bool = False) -> str:
    """``exit <n>``, then on green the last line before it (the gate's summary), on red its last
    ``LOG_TAIL`` lines, all from ``run_lines(log, run)``."""
    lines = run_lines(log, run) or []
    found = _exit_match(lines, run, legacy=legacy)
    body = lines[: found[0]] if found and found[1] == code else lines
    return "\n".join([f"exit {code}", *(body[-LOG_TAIL:] if code else body[-1:])])


def pr_view(pr: int, timeout: float, repo: str = "") -> dict:
    """PR ``pr``'s state and checks, in ``gh pr view``'s shape, from ETag reads (``pr_rest_view``): a poll where the PR
    did not move answers 304, which costs no quota (#2068). The read gets ``timeout`` seconds."""
    return pr_rest_view(pr, "checks", timeout, repo)


def pr_outcome(
    pr: int, until: str, timeout: float, repo: str = "", data: dict | None = None
) -> tuple[int, str] | None:
    """PR ``pr``'s ``until`` condition, once it is settled: 0 and a line when it holds, 1 and a line
    when it never will (closed unmerged, a check red); None while it is pending. The query gets
    ``timeout`` seconds; ``data`` is a ``pr_view`` already read, which spares the query."""
    data = data or pr_view(pr, timeout, repo)
    state = data["state"]
    if until in ("merged", "closed") and state != "OPEN":
        held = state == "MERGED" or until == "closed"
        return (0 if held else 1), f"PR #{pr} {state.lower()}"
    if until != "checks":
        return None
    checks = data.get("statusCheckRollup") or []
    if not checks:  # a run CI has not registered yet is not a pass
        return None
    pending = [
        c
        for c in checks
        if c.get("status", "COMPLETED") != "COMPLETED" or c.get("state") in ("PENDING", "EXPECTED")
    ]
    if pending:
        return None
    red = [
        c.get("name") or c.get("context") or "?"
        for c in checks
        if (c.get("conclusion") or c.get("state") or "").upper() not in GREEN_CHECKS
    ]
    if red:
        return 1, f"PR #{pr} checks red: {', '.join(red)}"
    return 0, f"PR #{pr} checks green ({len(checks)})"


def kill_group(pid: int) -> None:
    """SIGTERM ``pid``'s process group (the detached recipe's ``setsid`` makes the pid its leader;
    any other pid gets the signal alone, never this process's own group), then SIGKILL after
    ``KILL_GRACE`` seconds if it is still there."""
    try:
        group = os.getpgid(pid)
        lone = group != pid or group == os.getpgrp()
        send = (lambda sig: os.kill(pid, sig)) if lone else (lambda sig: os.killpg(group, sig))
        send(signal.SIGTERM)
    except ProcessLookupError:
        return
    deadline = time.monotonic() + KILL_GRACE
    while time.monotonic() < deadline:
        time.sleep(0.1)
        if not alive(pid, group=not lone):  # not lone: pid leads the group
            return
    with contextlib.suppress(ProcessLookupError, PermissionError):  # zombies only: nothing to kill
        send(signal.SIGKILL)


COMMITS: dict[
    str, Any
] = {}  # git/commits/<sha> answers, kept for the process: a sha's commit is immutable


ETAGS: dict[
    str, tuple[str, Any]
] = {}  # rest_if_changed's last answer for each REST path: (its ETag, the parsed body)
ETAGS_KEPT = 256  # the most paths ETAGS keeps; the oldest read goes first
# a 304 as gh reports it: the status line `gh api -i` prints, or its error `gh: HTTP 304` where it exits 1 on one
NOT_MODIFIED = re.compile(r"\bHTTP(?:/[\d.]+)? 304\b")


def rest_if_changed(path: str, timeout: float = HTTP_SECONDS) -> tuple[bool, Any]:
    """REST ``path`` (``repos/...``) read with the ETag of its last read (``If-None-Match``): (False, the kept answer) on
    GitHub's 304, which costs no quota, else (True, the answer), keeping its ETag (#1984). The first read of a path is a
    plain one."""
    known = ETAGS.get(path)
    args = ["api", "-i", *(["-H", f"If-None-Match: {known[0]}"] if known else []), path]
    try:
        out = gh(*args, timeout=timeout)
    except Fail as e:
        if known and NOT_MODIFIED.search(f"{getattr(e.__cause__, 'stdout', '') or ''}\n{e}"):
            return False, known[1]
        raise
    out = out.replace("\r\n", "\n")
    if not out.startswith(
        "HTTP/"
    ):  # no status line (a gh that prints no headers): the body alone, no ETag kept
        return True, json.loads(out or "{}")
    head, _, body = out.partition("\n\n")
    if known and NOT_MODIFIED.search(head.split("\n", 1)[0]):
        return False, known[1]
    found = json.loads(body or "{}")
    if tag := re.search(r"(?im)^etag:[ \t]*(\S[^\n]*?)[ \t]*$", head):
        ETAGS.pop(path, None)  # newest last, so the oldest goes first
        ETAGS[path] = (tag[1], found)
        while len(ETAGS) > ETAGS_KEPT:  # a long wait sees one head after another
            del ETAGS[next(iter(ETAGS))]
    return True, found


# the most pages rest_pages reads of one list (5,000 items), whatever the endpoint answers
REST_PAGES_MAX = 50


def rest_pages(path: str, key: str = "", timeout: float = HTTP_SECONDS) -> list:
    """Every item of the paged REST list at ``path`` (``repos/...``; the items under ``key`` when the body is an object,
    as a check-runs list is), each page read with its last ETag (``rest_if_changed``), so a poll of a list where nothing
    moved costs a 304 per page, which spends no quota (#2070)."""
    items: list = []
    last: list | None = None
    base = path if "per_page=" in path else path + ("&" if "?" in path else "?") + "per_page=100"
    for page in range(1, REST_PAGES_MAX + 1):
        body = rest_if_changed(f"{base}&page={page}", timeout)[1]
        got = (body.get(key) if key else body) or []
        # an endpoint that ignores page= (git/matching-refs) answers the same page again (#2343)
        if got == last:
            return items
        items += got
        if len(got) < 100:
            return items
        last = got
    return items  # the backstop: no list the loop reads runs to this many pages


def pr_rest_view(pr: int, until: str, timeout: float, repo: str = "") -> dict:
    """PR ``pr``'s state and, for ``until`` ``checks``, its head's checks, in ``pr_view``'s shape, from ETag reads
    (rest_if_changed) of the pull, its head's check runs and its combined status, so a round where none moved costs no
    quota (#1984). The answer is GitHub's REST alone, never a second read that could trail it."""
    slug = repo or "{owner}/{repo}"
    pull = rest_if_changed(f"repos/{slug}/pulls/{pr}", timeout)[1]
    state = "MERGED" if pull.get("merged") or pull.get("merged_at") else str(pull["state"]).upper()
    data: dict = {
        "state": state,
        "headRefOid": pull["head"]["sha"],
        "headRefName": pull["head"].get("ref"),
        "baseRefName": (pull.get("base") or {}).get("ref"),
    }
    if until != "checks":
        return data
    head = pull["head"]["sha"]
    runs = rest_if_changed(f"repos/{slug}/commits/{head}/check-runs?per_page=100", timeout)[1]
    status = rest_if_changed(f"repos/{slug}/commits/{head}/status", timeout)[1]
    # a re-run leaves the old run on the commit: only the newest of one check counts (#3956). A check is its app, its
    # workflow and its name: two apps or two workflows may each name a check `ci`, and one's pass never hides the
    # other's failure, while every run of one workflow is a check suite of its own and a newer run replaces the old.
    # The workflow is read only when two suites hold one app's check of one name, one ETag read of the head's workflow
    # runs; a suite with no workflow run there stays apart, so what is not known reads red, never green.
    # ponytail: the first 100 workflow runs of the head; a suite past them stays apart
    checks = sorted(runs.get("check_runs") or [], key=lambda r: r.get("id") or 0)
    app = lambda r: (r.get("app") or {}).get("id")
    suite = lambda r: (r.get("check_suite") or {}).get("id")
    suites: dict[Any, set] = {}
    for r in checks:
        suites.setdefault((app(r), r.get("name")), set()).add(suite(r))
    workflow: dict[Any, Any] = {}
    if any(len(ids) > 1 for ids in suites.values()):
        url = f"repos/{slug}/actions/runs?head_sha={head}&per_page=100"
        wruns = rest_if_changed(url, timeout)[1].get("workflow_runs") or []
        workflow = {w.get("check_suite_id"): w.get("workflow_id") for w in wruns}
    newest: dict[Any, dict] = {}
    for r in checks:
        newest[app(r), workflow.get(suite(r), ("suite", suite(r))), r.get("name")] = r
    data["statusCheckRollup"] = [
        {
            "name": r.get("name"),
            "status": str(r.get("status") or "").upper(),
            "conclusion": str(r.get("conclusion") or "").upper(),
        }
        for r in newest.values()
    ] + [
        {"context": c.get("context"), "state": str(c.get("state") or "").upper()}
        for c in status.get("statuses") or []
    ]
    return data


def pr_rest(path: str, end: float, pages: bool = False) -> Any:
    """``repos/{owner}/{repo}/<path>`` through REST (``{owner}/{repo}`` from this clone, which a launch dir with no
    working tree holds), cut at the monotonic ``end``; with ``pages``, every item of a paged list. A single read
    carries its last ETag (rest_if_changed), so a poll of an unchanged path costs no quota."""
    timeout = max(0.01, min(HTTP_SECONDS, end - time.monotonic()))
    if not pages:
        if path in COMMITS:  # a commit never changes
            return COMMITS[path]
        got = rest_if_changed(f"repos/{{owner}}/{{repo}}/{path}", timeout)[1]
        if path.startswith("git/commits/"):
            COMMITS[path] = got
        return got
    return rest_pages(f"repos/{{owner}}/{{repo}}/{path}", timeout=timeout)


def gate_outcome(pr: int, end: float, since: float | None = None) -> tuple[int, str] | None:
    """Whether PR ``pr``'s current head has a gate pass, by its newest signal: a ``loop-gate/<tree>-`` record branch
    for its tree (``approvals.py local-ci --record`` pushes it; its commit's committer date is the pass's time) or a
    green ``gate`` status is 0, a ``gate`` status failed or errored (a failed ``--record`` run writes it) is 1, so a
    failure after a recorded pass (a later ``gate_steps`` step, a rerun) is not read as a pass, and a record after a
    failure (a restart where the status can't be written) is. Signals older than ``since`` (seconds) are ignored;
    None while there is none."""
    head = pr_rest(f"pulls/{pr}", end)["head"]["sha"]
    tree = pr_rest(f"git/commits/{head}", end)["tree"]["sha"]
    signals: list[tuple[float, int, str]] = []
    # refs/loop/gate/ first, then the branch a cloud session pushes before the record workflow moves it (#2821)
    records = pr_rest(f"git/matching-refs/loop/gate/{tree}-", end)
    names = {str(r["ref"]).rsplit("/", 1)[1] for r in records}
    records += [
        r
        for r in pr_rest(f"git/matching-refs/heads/loop-gate/{tree}-", end)
        if str(r["ref"]).rsplit("/", 1)[1] not in names
    ]  # an ETag read, free while unchanged
    for record in records:
        at = pr_rest(f"git/commits/{record['object']['sha']}", end)["committer"]["date"]
        signals.append((stamp(at), 0, f"passed, record branch {record['ref']}"))
    for status in pr_rest(f"commits/{head}/statuses?per_page=100", end):
        if status.get("context") != "gate" or status.get("state") == "pending":
            continue
        said = f"{status.get('description') or ''} {status.get('target_url') or ''}".strip()
        if status.get("state") == "success":
            signals.append((stamp(status["created_at"]), 0, f"passed, gate status: {said}"))
        else:
            signals.append((stamp(status["created_at"]), 1, f"gate {status.get('state')}: {said}"))
    fresh = [x for x in signals if since is None or x[0] >= since]
    if not fresh:
        return None
    _, code, text = max(
        fresh, key=lambda x: x[0]
    )  # a tie keeps the first: a record over its own status
    return code, f"PR #{pr} head {head}: {text}"


# a failed call, or an answer not shaped as REST's (a proxy's error page): the next poll asks again
BLIPS = (Fail, KeyError, TypeError, ValueError)
QUESTION = re.compile(r"\s*## Verifier question\b")
SATISFIED = re.compile(r"^SATISFIED:\s*(\S+)", re.MULTILINE)


def verdict_outcome(
    pr: int, end: float, since: float | None = None, seen: dict | None = None
) -> tuple[int, str] | None:
    """The newest verifier word on PR ``pr``'s current head, from its comments and reviews: a report whose ``Head:``
    line names the head and that holds a ``SATISFIED:`` line (0 for yes, 1 otherwise), or a ``## Verifier question``
    comment posted after the head's commit (1); None while there is neither. A report on an older head, and any word
    posted before ``since`` (seconds), is ignored. ``seen`` is one wait's memo: a PR whose head and ``updated_at``
    (a comment or review bumps it) are those of the last empty look is not read again."""
    view = pr_rest(f"pulls/{pr}", end)
    head = view["head"]["sha"]
    if seen is not None and seen.get("stamp") == (head, view.get("updated_at")):
        return None
    result = _verdict(pr, head, end, since)
    if seen is not None:
        seen["stamp"] = None if result else (head, view.get("updated_at"))
    return result


def _verdict(pr: int, head: str, end: float, since: float | None) -> tuple[int, str] | None:
    committed = pr_rest(f"git/commits/{head}", end)["committer"]["date"]
    said = [(c["created_at"], c) for c in pr_rest(f"issues/{pr}/comments", end, pages=True)]
    said += [
        (r["submitted_at"], r)
        for r in pr_rest(f"pulls/{pr}/reviews", end, pages=True)
        if r.get("submitted_at")
    ]
    for when, item in sorted(said, key=lambda x: stamp(x[0]), reverse=True):
        if since is not None and stamp(when) < since:
            break  # newest first: the rest are older still
        body, url = item.get("body") or "", item.get("html_url") or ""
        if QUESTION.match(body):
            if stamp(when) > stamp(committed):
                return 1, f"PR #{pr} head {head}: the verifier asked a question: {url}"
            continue
        heads = {
            line[len("Head:") :].strip().lower()
            for line in body.splitlines()
            if line.startswith("Head:")
        }
        if head.lower() in heads and (found := SATISFIED.search(body)):
            word = found[1].lower()
            return (0 if word == "yes" else 1), f"PR #{pr} head {head}: SATISFIED: {word}: {url}"
    return None


def stamp(when: str) -> float:
    """A GitHub ISO time as seconds."""
    return datetime.fromisoformat(when.replace("Z", "+00:00")).timestamp()


def gate_stall(log: Path, run: str | None) -> float | None:
    """The stall limit of a gate run, the project's ``timeouts.run`` in seconds, else None (not one, or no policy to
    read). A gate run is a log that shows the gate lock (``lock <path>``, which ``approvals.py local-ci`` writes), since
    the project already says how long a gate may take and a second, shorter clock contradicts it (#2510).
    ponytail: narrower reading of the issue's open question: ``claude-cloud-run`` is no gate run here, its heartbeat
    keeps its log growing; a gate that never takes the lock keeps the default. Upgrade: a marker line the gate writes."""
    if not any(line.startswith("lock ") for line in run_lines(log, run) or []):
        return None
    gk = _load_gatekeeper()
    root = checkout_root(str(Path.cwd()))
    if not gk:
        return gate_stall_fallback(
            "the gatekeeper module did not load (PyYAML missing, or not installed)"
        )
    if not root:
        return gate_stall_fallback(
            f"{Path.cwd()} is no git checkout, so there is no policy to read"
        )
    try:  # the policy as the gatekeeper reads it: the working tree's .gatekeeper.yml
        return float(gk.timeouts(gk.tree_policy(Path(root)))["run"])
    except gk.Refused as e:  # a malformed .gatekeeper.yml: the default stands
        return gate_stall_fallback(f"the policy was refused: {e}")


_STALL_SAID: set[str] = set()


def gate_stall_fallback(why: str) -> None:
    """None, after saying once on stderr (stdout and the machine output stay as they were) that a gate run's stall
    limit fell back to ``WAIT_FOR_STALL`` and why: a silent fallback killed quiet gate steps at 300 s (#3208)."""
    if why not in _STALL_SAID:
        _STALL_SAID.add(why)
        print(
            f"wait-for: gate run's stall limit falls back to {WAIT_FOR_STALL:.0f}s: {why}"
            " (pass --stall <seconds> to set it)",
            file=sys.stderr,
        )


def wait_for(
    log: Path | None,
    pid: str | None,
    pr: int | None,
    until: str,
    budget: float,
    stall: float | None = None,
    since: float | None = None,
) -> tuple[int, str] | None:
    """Block up to ``budget`` seconds on a run's log exit line, its pid, or PR ``pr``'s ``until``
    condition (a ``gate`` or ``verdict`` signal older than ``since`` ignored), printing nothing
    meanwhile; return the exit code and the outcome text: the run's own code (0 or 1 for a PR, 1
    for a pid gone with no exit line or killed for a ``stall`` of silence in its log, 0 turns that
    off, None the default: a gate run's ``timeouts.run``, else ``WAIT_FOR_STALL``), or None once the budget passes, since a run may itself exit ``LIMIT``."""
    deadline = time.monotonic() + budget
    every = WAIT_FOR_PR_EVERY if pr is not None else WAIT_FOR_EVERY
    settled = {"gate": gate_outcome, "verdict": verdict_outcome}.get(until)
    seen: dict = {}

    def ended(*, legacy: bool = False) -> tuple[int, str] | None:
        """The log's exit line: with ``--pid``, only ``loop-exit <pid> <n>`` after the run's marker
        while the pid lives, plus a final bare ``exit <n>`` once the pid is gone (``legacy=True``)."""
        run = run_of(pid) if pid else None
        if not log or (pid and run is None) or (code := exit_of(log, run, legacy=legacy)) is None:
            return None
        return code, log_outcome(log, code, run, legacy=legacy)

    def silent() -> tuple[int, str] | None:
        """The run's log age, read once, against two limits: a lock wait past ``LOCK_CEILING`` (the
        lock line is the log's last write) has no verdict; a live run that is not on the lock
        and has written nothing for ``stall`` seconds is hung, so its process group is killed."""
        if not log:
            return None
        run = run_of(pid) if pid else None
        try:
            age = time.time() - log.stat().st_mtime
        except OSError:
            return None
        if lock_wait(log, run) is not None:
            if age > LOCK_CEILING:
                return (
                    LIMIT,
                    f"gave up waiting on the gate lock after {age:.0f}s: the check has not run",
                )
            return None
        limit = stall
        if limit is None:
            limit = gate_stall(log, run) or WAIT_FOR_STALL
        if not limit or not pid or age <= limit or (target := pid_of(pid)) is None:
            return None
        kill_group(target)
        tail = (run_lines(log, run) or [])[-LOG_TAIL:]
        return 1, "\n".join(
            [
                (
                    f"stalled: no output in {log} for {age:.0f}s; killed pid {target}'s group"
                    " (rerun with a longer --stall, or --stall 0)"
                ),
                *tail,
            ]
        )

    queued = False
    while True:
        if outcome := ended() or silent():
            return outcome
        waiting = bool(log) and lock_wait(log, run_of(pid) if pid else None) is not None
        if queued and not waiting:  # the lock came during this wait: the budget starts here
            deadline = time.monotonic() + budget
        queued = waiting
        if pr is not None:
            if (left := deadline - time.monotonic()) <= 0:
                return None
            try:  # a query may not outlast the budget
                if settled is not None:
                    extra = {"seen": seen} if until == "verdict" else {}
                    if outcome := settled(pr, time.monotonic() + left, since, **extra):
                        return outcome
                # REST alone, through ETags: a round where nothing moved costs no quota (#1984)
                elif outcome := pr_outcome(
                    pr, until, left, data=pr_rest_view(pr, until, min(HTTP_SECONDS, left))
                ):
                    return outcome
            except RateLimited as e:  # retrying keeps the limit drained: sleep to its reset
                print(
                    f"GitHub rate limit: waiting {e.wait:.0f}s for its reset",
                    file=sys.stderr,
                    flush=True,
                )
                time.sleep(min(e.jittered(), max(deadline - time.monotonic(), 0)))
                continue
            except BLIPS:  # a GitHub blip: the next poll asks again
                pass
        elif pid and pid_of(pid) is None:
            if outcome := ended(legacy=True):  # written on its way out (or old-style bare exit)
                return outcome
            if log:
                return 1, f"gone: pid {pid} ended with no exit line in {log}"
            return 0, f"pid {pid} ended"
        left = deadline - time.monotonic()
        if left <= 0:
            return None
        time.sleep(min(every, left))


def notify_command() -> list[str]:
    """The command ``notify`` runs: ``$LOOP_NOTIFY``, else a relay to the session this runs in, as
    Omnigent names it to its own shells (a detached run's on-exit hook inherits it), since nothing
    sets ``$LOOP_NOTIFY`` in a session ``start`` launches and a silent ``--notify`` left a verifier
    unwoken (#3872); ``[]`` outside a session, never the primary, which did not start the run."""
    if command := os.environ.get("LOOP_NOTIFY"):
        return shlex.split(command)
    sid = os.environ.get("OMNIGENT_SESSION_ID") or os.environ.get(
        "OMNIGENT_TERMINAL_LAUNCH_SESSION_ID"
    )
    return (
        [sys.executable, str(Path(__file__).resolve()), "relay", "--from", "gate", sid]
        if sid
        else []
    )


def notify(text: str) -> None:
    """Tell the session that started a run its outcome through ``notify_command``, run as
    ``<command> <text>``, as a merge queue tells a lane; with none, the outcome is only printed."""
    command = notify_command()
    if not command:
        return
    code = subprocess.run([*command, text], check=False).returncode
    if code:
        print(f"warning: LOOP_NOTIFY exited {code}", file=sys.stderr)


def pr_report(
    said: str, pr: int, repo: str, since: int | None = None, told: set[str] | None = None
) -> str | None:
    """The body of the comment ``said`` links that GitHub files on PR ``pr`` of ``repo``, created
    after ``since`` (a ``st_mtime_ns``) when given, or None when it links none: the comment's own
    ``issue_url`` decides, since the link's repository and number are only what the worker typed.
    A link to PR ``pr`` of another repository is named on stderr, once per link in ``told``, since
    dropping it unsaid leaves the wait to time out with the report in plain sight."""
    told = set() if told is None else told
    for m in (m for m in COMMENT_URL.finditer(said) if int(m[2]) == pr):
        if m[1].lower() != repo.lower():
            if m[0] not in told:
                told.add(m[0])
                print(
                    f"{m[0]} is a comment on {m[1]}#{pr}, not on {repo}#{pr}: not the report"
                    f" (wait with --pr {m[1]}#{pr} if that is the PR)",
                    file=sys.stderr,
                )
            continue
        comment = json.loads(gh("api", f"repos/{repo}/issues/comments/{m[3]}"))
        # ponytail: GitHub's clock against this host's file clock; a host clock ahead by more than
        # a turn rejects a fresh comment. Upgrade: compare with the old report's comment id.
        created = str(comment.get("created_at")).replace("Z", "+00:00")
        if since is not None and datetime.fromisoformat(created).timestamp() * 1e9 <= since:
            continue  # the turn before's report
        if str(comment.get("issue_url")).lower().endswith(f"/repos/{repo}/issues/{pr}".lower()):
            return comment.get("body") or ""
    return None


def pr_preamble() -> str:
    """PR_PREAMBLE, or with a deny list on this host its held form (HELD_POST): the worker replies with the report."""
    if not os.environ.get(DENY_LIST):
        return PR_PREAMBLE
    held = SELF_POSTED.sub(lambda _found: HELD_POST, PR_PREAMBLE, count=1)
    return WHEN_POSTED.sub(lambda _found: "When done, reply as above.", held, count=1)


# the variable naming the local deny list the loop's approvals.py reads (denied)
DENY_LIST = "LOOP_DENY_LIST"


def denied(text: str) -> None:
    """A ``Fail`` when ``text`` names a term of the local deny list (``LOOP_DENY_LIST``'s file), outside an Omnigent
    session link: the one check, ``denylist.py`` beside the loop's gatekeeper.py, loaded by path. With a deny list on this host
    and that skill absent the check can't run, so it refuses."""
    if not os.environ.get(DENY_LIST):
        return
    folder = installed("gatekeeper")
    try:
        assert folder
        spec = importlib.util.spec_from_file_location(
            f"{__name__}_denylist", folder / "denylist.py"
        )
        assert spec and spec.loader
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    except (Exception, SystemExit) as e:  # absent or broken: refuse, never let a post through
        raise Fail(f"{DENY_LIST} is set but its denylist.py can't be loaded: nothing posted") from e
    try:
        module.check(text)
    except module.Denied as e:
        raise Fail(str(e)) from e


def gh(*args: str, timeout: float = HTTP_SECONDS, cwd: Path | None = None) -> str:
    """``gh``'s output, run in this checkout (or ``cwd``) with its login; a failure is a ``Fail``."""
    try:
        return subprocess.run(
            ["gh", *args], capture_output=True, text=True, timeout=timeout, check=True, cwd=cwd
        ).stdout
    except (OSError, subprocess.SubprocessError) as e:
        why = (getattr(e, "stderr", "") or str(e)).strip()
        if wait := rate_wait(why):
            raise RateLimited(f"gh {' '.join(args)}: {why}", wait) from e
        raise Fail(f"gh {' '.join(args)}: {why}") from e


DRY: dict[str, float] = {}  # a bucket rate_wait read as empty -> its reset (epoch seconds)


def rate_wait(stderr: str) -> float | None:
    """Seconds until GitHub's limit resets when ``stderr`` is a 403/429 rate-limit refusal, else None. A secondary
    limit waits the ``Retry-After`` its text shows, else a minute; a primary one reads its bucket (GraphQL's for
    a ``GraphQL:`` error, else REST's) from ``gh api rate_limit``, which costs no quota: an empty bucket waits to
    its reset, one with calls left was refused for the per-minute limit and waits a minute."""
    if not re.search(r"rate limit|HTTP 429", stderr, re.IGNORECASE):
        return None
    if found := re.search(r"retry[- ]after:? *(\d+)", stderr, re.IGNORECASE):
        return float(found[1])
    if re.search(r"secondary|abuse|HTTP 429", stderr, re.IGNORECASE):
        return 60.0
    bucket = "graphql" if "GraphQL:" in stderr else "core"
    # already read as empty: no rate_limit read until its reset
    if (left := DRY.get(bucket, 0.0) - time.time()) > 0:
        return left + 1.0
    try:
        remaining, reset = subprocess.run(
            [
                "gh",
                "api",
                "rate_limit",
                "--jq",
                f'.resources.{bucket} | "\\(.remaining) \\(.reset)"',
            ],
            capture_output=True,
            text=True,
            timeout=HTTP_SECONDS,
            check=True,
        ).stdout.split()
        if int(remaining):
            return 60.0
        DRY[bucket] = float(reset)
        return max(float(reset) - time.time(), 0.0) + 1.0
    except (OSError, subprocess.SubprocessError, ValueError):
        return 60.0


def gitdir_from(workspace: str, top: str) -> str:
    """The git dir of ``workspace``, given the text of its ``.git`` when that is a file (``gitdir: <path>``, relative
    to the checkout unless absolute), else ``<workspace>/.git`` itself."""
    if top.startswith("gitdir:"):
        return posixpath.normpath(posixpath.join(workspace, top.split(":", 1)[1].strip()))
    return f"{workspace}/.git"


def workspace_head(og: Omnigent, sid: str, workspace: str) -> str:
    """The commit ``workspace`` (absolute, on ``sid``'s host) has checked out, resolved from its
    ``.git`` through the file API (a worktree's ``.git`` is a file naming its gitdir); a branch is
    read from the gitdir, else its common dir. Raises ``Gone`` when a file is not there."""
    top = og.read_file(sid, f"{workspace}/.git")
    gitdir = gitdir_from(workspace, top)
    head = og.read_file(sid, f"{gitdir}/HEAD").strip()
    if not head.startswith("ref:"):
        return head
    ref = head.split(":", 1)[1].strip()
    try:
        return og.read_file(sid, f"{gitdir}/{ref}").strip()
    except Gone:
        common = og.read_file(sid, f"{gitdir}/commondir").strip()
        return og.read_file(sid, posixpath.normpath(posixpath.join(gitdir, common, ref))).strip()


def require_budget(brief: str) -> None:
    """A verifier's brief carries `- Budget: N tool calls` (`loop.py brief` writes it): refuse, before any session
    exists, one that does not, since a pass with no budget explores the tree and runs far past the median (#2989)."""
    if not re.search(r"^- Budget: [1-9]\d* tool calls", brief, re.MULTILINE):
        raise Fail(
            "the verifier brief has no `- Budget: N tool calls` line: build it with `loop.py brief`, which adds one"
        )


SELF_WORKTREE_NOTE = """Self-worktree (zero-SSH start): this session starts in the main checkout at {workspace}, whose HEAD may
differ from `Reviewed head:` {head}. Do not review or run anything there, and leave it as you found it. First run
`git -C {workspace} fetch -q origin` if {head} is missing, then `git -C {workspace} worktree add --detach
"$(mktemp -d)/verify" {head}`, and run every check inside that worktree. When done, remove it with
`git -C {workspace} worktree remove --force <that path>`.

"""


def self_worktree_brief(brief: str, workspace: Path) -> str:
    """``brief`` with SELF_WORKTREE_NOTE before it, naming its `Reviewed head:`; unchanged when it names none or
    already carries the note (a resent start), since the note is the verifier's only way to a clean tree."""
    if not (m := re.search(r"^- Reviewed head: ([0-9a-f]{7,40})\s*$", brief, re.MULTILINE)):
        return brief
    if "Self-worktree (zero-SSH start)" in brief:
        return brief
    return SELF_WORKTREE_NOTE.format(workspace=workspace, head=m[1]) + brief


def refuse_stale_workspace(
    og: Omnigent,
    brief: str,
    workspace: Path,
    remote: bool,
    host_id: str,
    pr: int | None = None,
    self_worktree: bool = False,
) -> None:
    """A verifier's brief names the head it reviews (``- Reviewed head: <sha>``): refuse, before any
    session exists, a ``workspace`` whose HEAD is another commit, since the verifier would review
    what it sees. No such line, or a brief that makes its own worktree (``--far``'s ``- Worktree:``
    line), starts as before. A workspace on another host is read through a live session there, and
    a head that can't be read is said to be skipped, never passed silently."""
    if not (m := re.search(r"^- Reviewed head: ([0-9a-f]{7,40})\s*$", brief, re.MULTILINE)):
        return
    if re.search(r"^- Worktree: ", brief, re.MULTILINE):
        return
    if (
        self_worktree
    ):  # the verifier makes its own detached worktree at the head (SELF_WORKTREE_NOTE)
        return
    want, have, why = m[1], "", ""
    if remote:
        try:
            sid = next(str(s["id"]) for s in live_sessions(og, host_id))
            have = workspace_head(og, sid, str(workspace))
        except (StopIteration, Fail) as e:
            why = str(e) or "no live session there"
    else:
        done = subprocess.run(
            ["git", "-C", str(workspace), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            check=False,
        )
        have = done.stdout.strip() if done.returncode == 0 else ""
        why = done.stderr.strip()[-200:] or "git rev-parse HEAD failed"
    if not re.fullmatch(r"[0-9a-f]{40}", have):  # never a pass by reading nothing
        print(
            f"workspace {workspace}: HEAD not read ({why or 'no commit'}), so the brief's"
            " Reviewed head is not checked against it",
            file=sys.stderr,
        )
        return
    if not have.startswith(want):
        # a --pr start moved the workspace to the PR's current head: that is what moved past the brief
        fix = (
            f"the PR has moved past it: write a new brief for the current head (`approvals.py brief {pr}`)"
            if pr
            else f"put it there first (`git -C {workspace} checkout --detach {want}`, or a fresh"
            f" `git worktree add --detach <dir> {want}`)"
        )
        raise Fail(
            f"workspace {workspace} is at {have[:12]}, not the brief's Reviewed head {want[:12]}: {fix}"
        )


def workspace_repo(og: Omnigent, sid: str) -> str:
    """``owner/name`` of the origin remote of ``sid``'s workspace checkout, read through its file
    API, so on whichever host it runs; empty when the workspace holds no checkout or its config
    names no origin. A worktree's ``.git`` file leads to its common dir's config."""
    try:
        top = og.read_file(sid, ".git")
    except Gone:
        return ""
    config = ".git/config"
    if top.startswith("gitdir:"):
        gitdir = top.split(":", 1)[1].strip().rstrip("/")
        try:
            common = og.read_file(sid, f"{gitdir}/commondir").strip() or "."
        except Gone:
            common = "."  # a submodule's or a plain separate git dir: its own config
        config = posixpath.normpath(posixpath.join(gitdir, common)) + "/config"
    return origin_repo(og.read_file(sid, config))


def origin_repo(config: str) -> str:
    """``owner/name`` from the last two path segments of a git config's ``remote "origin"`` url,
    whatever its host or scheme (a proxy's url too), else empty."""
    section = None
    for line in config.splitlines():
        s = line.strip()
        if s.startswith("["):
            m = re.fullmatch(r'\[\s*remote\s+"([^"]*)"\s*\]', s)
            section = m[1] if m else None
        elif section == "origin" and (m := re.fullmatch(r"url\s*=\s*(\S+)", s)):
            parts = [p for p in re.split(r"[/:]", m[1]) if p]
            if len(parts) >= 2:
                return f"{parts[-2]}/{re.sub(r'[.]git$', '', parts[-1])}"
    return ""


def pr_label(label: object) -> tuple[str, int] | None:
    """The repository and PR number of a ``PR_LABEL`` value (``owner/name#7``), else None."""
    m = re.fullmatch(r"([^/\s#]+/[^/\s#]+)#(\d+)", str(label))
    return (m[1], int(m[2])) if m else None


def label_refs(label: object) -> list[str]:
    """The ``owner/name#N`` entries of a ``PR_LABEL`` value: one, or several joined by commas (a lead that lands
    several PRs, or took one over: ``own_pr`` adds each)."""
    return [p.strip() for p in str(label).split(",") if p.strip()]


def pr_labels(label: object) -> list[tuple[str, int]]:
    """The repository and PR number of every PR a ``PR_LABEL`` value names, in order; none that does not parse."""
    return [found for ref in label_refs(label) if (found := pr_label(ref))]


def with_refs(label: object, refs: Iterable[str]) -> str:
    """The ``PR_LABEL`` value ``label`` with ``refs`` added, each once, after those it holds."""
    return ",".join(dict.fromkeys([*label_refs(label), *refs]))


def label_sent_pr(og: Omnigent, session: dict, sid: str, ref: str) -> None:
    """Record PR ``ref`` on the helper (a worker or verifier) a ``send --pr`` just reached: one started before its PR
    existed has no ``PR_LABEL`` yet, so nothing could tell when its PR ended (#5343). Any other session keeps its own
    list (``own-pr``). The message is delivered, so a failed label only warns."""
    labels = session.get("labels") or {}
    if labels.get("omni.role") not in roles_with("one-per-pr"):
        return
    try:
        own_pr(og, sid, [ref])
    except Fail as e:
        print(f"session {sid}: not labelled with {ref}: {e}", file=sys.stderr)


def own_pr(og: Omnigent, sid: str, refs: list[str]) -> str:
    """Add PRs ``refs`` (``owner/name#N``) to ``sid``'s ``PR_LABEL`` list in one write, so a dequeue of any reaches
    ``sid``: what a lead's ``land`` and a takeover write. Idempotent; the labels it holds already are kept."""
    for ref in refs:
        if not pr_label(ref):
            raise Fail(f"own-pr needs owner/name#N, not {ref!r}")
    held = (og.info(sid).get("labels") or {}).get(PR_LABEL, "")
    added = [r for r in dict.fromkeys(refs) if r not in label_refs(held)]
    if not added:
        return f"{sid}: already owns {', '.join(refs)}"
    og.label(sid, {PR_LABEL: with_refs(held, added)})
    return f"{sid}: owns {', '.join(added)}"


def pr_hold(repo: str, pr: int) -> str | None:
    """Why a session labelled with PR ``pr`` of ``repo`` is still held: it is open; None once it is merged
    or closed. The issues endpoint answers for an issue number and a PR number alike (state ``open`` or
    ``closed``, a merged PR ``closed``), so a label naming an issue releases once it is closed, where
    ``gh pr view`` fails on one (#2823). A number that can't be read holds the session, saying so. The lookup
    names ``repo``, never the caller's checkout, since the label outlives it."""
    try:
        state = json.loads(gh("api", f"repos/{repo}/issues/{pr}")).get("state")
    except (Fail, ValueError, AttributeError) as e:
        return f"{repo}#{pr} not read ({e})"
    if not isinstance(state, str):
        return f"{repo}#{pr} not read (no state in the answer)"
    return f"{repo}#{pr} is open" if state.upper() == "OPEN" else None


def prune_demo_branch(repo: str, pr: int) -> None:
    """Delete the media-only branch ``claude/ready-demo-<pr>`` a cloud session pushed a PR's demo to (a cloud
    session can push a branch but not delete one), once the PR is merged or closed. A branch already gone
    or a failed delete is no error: the demo stays linked from the PR's comment until the next reap."""
    try:
        gh("api", "-X", "DELETE", f"repos/{repo}/git/refs/heads/claude/ready-demo-{pr}")
    except Fail:
        pass


def prune_worker_branch(info: dict, repo: str) -> str:
    """Delete the branch a worker session pushed (its record's `git_branch`, a `claude/…` name) once its PR is merged
    or closed: a cloud session can push a branch but not delete one, and a worker whose commits were merged under
    another PR's head leaves its own branch behind (#2821). Kept: a branch of a session still running (it may not have
    opened its PR yet) and a branch that is any open PR's head. A read or delete that fails is said, never an error.
    Returns the line to say, or an empty string when the session names no branch."""
    branch = str(info.get("git_branch") or "")
    if not branch.startswith("claude/"):
        return ""
    if str(info.get("status")) in RUNNING:
        return f"branch {branch} kept: its worker is still running"
    owner = repo.split("/")[0]
    try:
        live = json.loads(
            gh("api", f"repos/{repo}/pulls?state=open&per_page=1&head={owner}:{branch}") or "[]"
        )
    except (Fail, ValueError) as e:
        return f"branch {branch} kept: its open PRs were not read ({e})"
    if live:
        return f"branch {branch} kept: it is the head of an open PR"
    try:
        gh("api", "-X", "DELETE", f"repos/{repo}/git/refs/heads/{branch}")
    except Fail as e:
        text = str(e)
        if "Reference does not exist" in text or "404" in text:
            return ""
        return f"branch {branch} not deleted: {' '.join(text.split())[:200]}"
    return f"branch {branch} deleted"


def clear_closed_pr_events(repo: str, pr: int, workspace: object) -> None:
    """Remove the loop events (refs of every kind) of the head branch of PR ``pr`` of ``repo``, here and on origin,
    from the checkout ``workspace``: a closed PR's steps are over, and a ref no producer clears (an unmerged close, a
    killed ``land``) would stay. Nothing when this host has no such checkout, no events module, an open PR still has that head branch, or a read fails."""
    if EVENTS is None or not workspace or not Path(str(workspace)).is_dir():
        return
    try:
        branch = json.loads(gh("pr", "view", str(pr), "--repo", repo, "--json", "headRefName"))[
            "headRefName"
        ]
        if json.loads(
            gh(
                "pr",
                "list",
                "--repo",
                repo,
                "--head",
                branch,
                "--state",
                "open",
                "--json",
                "number",
            )
        ):
            return  # a PR opened from this branch since is live: its events are not the closed one's
        EVENTS.clear(branch, cwd=str(workspace))
    except Exception as e:  # noqa: BLE001 - the session is finished all the same; the refs wait for a later reap
        print(f"{repo}#{pr}: loop events not cleared: {e}", file=sys.stderr)


def held_by(session: dict) -> str:
    """The ``PR_LABEL`` that holds ``session`` until its PR closes: never a reviewing role's, whose
    label only groups its spend by PR (#945) and which ends with its verdict."""
    labels = session.get("labels") or {}
    return "" if labels.get("omni.role") in roles_with("reviews") else str(labels.get(PR_LABEL, ""))


def replaced(og: Omnigent, sid: str, info: dict) -> bool:
    """Whether ``sid``, a ``--pr`` session of a non-reviewing ``one-per-pr`` role, was replaced: live sessions of the
    same role made after it hold every PR its ``PR_LABEL`` lists, which is how ``start --pr`` replaces one; a proof run
    on the PR is no replacement. A session with no PR label, or whose lists can't be read, is not known to be
    replaced."""
    label, made = held_by(info), float(info.get("created_at") or 0)
    role = (info.get("labels") or {}).get("omni.role")
    if not label or not made or role not in roles_with("one-per-pr"):
        return False
    try:
        page = og.call("GET", "/v1/sessions?kind=any&limit=1000")
    except Exception:  # noqa: BLE001 - unread: not known to be replaced, so it stays news
        return False
    newer = {
        ref
        for s in page.get("data", [])
        if str(s.get("id")) != sid
        and not s.get("archived")
        and (s.get("labels") or {}).get("omni.role") == role
        and float(s.get("created_at") or 0) > made
        for ref in label_refs(held_by(s))
    }
    return set(label_refs(label)) <= newer


def pr_head_sha(ref: str) -> str:
    """The head commit of the PR ``ref`` (``owner/name#N``) names (REST), else empty: a ref with no repository, or a
    head that can't be read, leaves the start as it was, since the start itself is what the lead asked for."""
    if not (found := pr_label(ref)):
        return ""
    repo, number = found
    try:
        out = gh("api", f"repos/{repo}/pulls/{number}", "--jq", ".head.sha").strip()
    except Fail:
        return ""
    return out if re.fullmatch(r"[0-9a-f]{40}", out) else ""


def second_pass_refusal(og: Omnigent, label: str, head: str, first: dict) -> str:
    """Why a Codex verifier start on PR ``label`` at ``head`` is refused: session ``first`` already took that head,
    named with the harness it ran."""
    ran = harness_of_session(first)
    again = f"a second {ran} pass" if ran else "a second pass (its harness unknown)"
    return (
        f"PR {label} head {head[:12]} already has a verifier session, {og.base}/c/{first.get('id')}: {again}"
        " on an unchanged head repeats it. Read that session's report, push a fix and verify the new"
        " head, post new evidence after a SATISFIED: no verdict, or start the verifier on another"
        " harness (--harness)"
    )


def _turn_ending_assistant_desc(
    items_desc: list[dict], nxt: dict | None = None
) -> tuple[bool, dict | None]:
    """Scan a newest-first page ``items_desc`` for a completed assistant turn: a
    ``phase="final_answer"`` message, or an unphased (not ``"commentary"``) assistant message
    that ended a turn (at the end of non-``resource_event``/non-``reasoning`` items or followed
    by a user message, not a mid-turn preamble before a tool call). Carries ``nxt`` (the
    immediately following newer meaningful item) across page boundaries."""
    for item in items_desc:
        if item.get("type") in ("resource_event", "reasoning"):
            continue
        if item.get("type") == "message" and item.get("role") == "assistant":
            phase = item.get("phase")
            if phase == "final_answer":
                return True, item
            if phase != "commentary" and (
                nxt is None or (nxt.get("type") == "message" and nxt.get("role") == "user")
            ):
                return True, item
        nxt = item
    return False, nxt


def _turn_ending_assistant(items: list[dict]) -> bool:
    """Whether chronological (oldest-first) ``items`` contain a completed assistant turn: a
    ``phase="final_answer"`` message, or an unphased (not ``"commentary"``) assistant message
    that ended a turn (at the end of non-``resource_event``/non-``reasoning`` items or followed
    by a user message, not a mid-turn preamble before a tool call)."""
    return _turn_ending_assistant_desc(list(reversed(items)))[0]


def completed_pass(og: Omnigent, sid: str) -> bool:
    """Whether archived session ``sid`` produced a completed assistant turn (``phase="final_answer"``
    or a turn-ending unphased assistant reply, walking older history pages as needed). An archived
    verifier that never got its brief (#4778), only emitted ``phase="commentary"`` messages, or
    stalled after an unphased mid-turn preamble before a tool call (#5468) ran no pass. A history
    (or any older page of it) that can't be read counts as a pass, so the guard fails closed."""
    try:
        after, nxt = "", None
        while True:
            page = og.older(sid, after)
            data = page.get("data") or []
            found, nxt = _turn_ending_assistant_desc(data, nxt)
            if found:
                return True
            if not data or not page.get("has_more"):
                return False
            after = str(page.get("last_id") or data[-1].get("id") or "")
            if not after:
                return False
    except Exception:  # noqa: BLE001 - unread: counted as a pass
        return True


def _pr_author_login(pull: Any) -> str | None:
    """The non-empty PR author login from a GitHub pull object, else None."""
    if not isinstance(pull, dict):
        return None
    user = pull.get("user")
    if not isinstance(user, dict):
        return None
    login = user.get("login")
    return login if isinstance(login, str) and login.strip() else None


def _json_arrays(text: str) -> list[Any]:
    """Decode ``gh api --paginate``'s concatenated JSON arrays; raises ``ValueError`` or ``TypeError`` on blank or
    malformed JSON."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("empty JSON array response")
    items: list[Any] = []
    at, decoder = 0, json.JSONDecoder()
    found = False
    while at < len(text):
        if text[at].isspace():
            at += 1
            continue
        part, at = decoder.raw_decode(text, at)
        if not isinstance(part, list):
            raise TypeError("expected JSON array")
        found = True
        items.extend(part)
    if not found:
        raise ValueError("no JSON array in response")
    return items


def _parse_session_time(value: Any, parse_iso: Callable[[Any], datetime | None]) -> datetime | None:
    """Parse an Omnigent session's ``created_at`` (ISO-8601 string with timezone or positive epoch seconds) to UTC,
    else None (out-of-range epochs such as milliseconds or huge integers fail closed without raising)."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        try:
            num = float(value)
        except (ValueError, OverflowError, TypeError):
            return None
        if not math.isfinite(num) or num <= 0:
            return None
        try:
            return datetime.fromtimestamp(num, tz=timezone.utc)
        except (ValueError, OverflowError, OSError):
            return None
    return parse_iso(value)


def evidence_reverify_timestamp(label: str, head: str) -> datetime | None:
    """When PR ``label`` (``owner/name#N``) on ``head`` has a prior Codex verifier verdict ending ``SATISFIED: no``
    (and no ``SATISFIED: yes`` verdict on ``head``) with a newly created trusted non-verifier PR evidence comment
    posted strictly after every relevant verdict timestamp, return the newest such comment's UTC timestamp; otherwise
    return None. Fails closed (returns None) whenever GitHub metadata cannot be read, validated, or parsed (#5470)."""
    found = pr_label(label)
    if not found or not head:
        return None
    shared = _load_verifier_pass()
    if shared is None or not hasattr(shared, "evidence_reverify_at"):
        return None
    parse_arrays = getattr(shared, "parse_json_arrays", _json_arrays)
    author_of = getattr(shared, "pr_author_login", _pr_author_login)
    repo, number = found
    try:
        pull = json.loads(gh("api", f"repos/{repo}/pulls/{number}"))
        if not isinstance(pull, dict):
            return None
        pull_head = pull.get("head", {}).get("sha") if isinstance(pull.get("head"), dict) else None
        author_login = author_of(pull)
        if not isinstance(pull_head, str) or pull_head != head:
            return None
        if not author_login:
            return None
        reviews = parse_arrays(gh("api", "--paginate", f"repos/{repo}/pulls/{number}/reviews"))
        comments = parse_arrays(gh("api", "--paginate", f"repos/{repo}/issues/{number}/comments"))
        logins = {author_login}
    except (Fail, ValueError, KeyError, TypeError):
        return None
    try:  # the account running this: no answer only narrows who counts
        logins.add(json.loads(gh("api", "user"))["login"])
    except (Fail, ValueError, KeyError, TypeError):
        pass

    def writer(login: str) -> bool:
        try:
            got = gh("api", f"repos/{repo}/collaborators/{login}/permission", "--jq", ".permission")
        except Fail:
            return False
        return bool(shared.can_write(got))

    return shared.evidence_reverify_at(reviews, comments, head, logins, writer)


def earlier_verifier_session(
    og: Omnigent, label: str, head: str, own: str = "", harness: str = ""
) -> dict:
    """The first verifier session, archived or not, labelled ``PR_LABEL`` ``label`` and ``HEAD_LABEL`` ``head``, else
    {} (#2987). A second Codex pass on an unchanged head repeats the first, and the review comment the other guard
    reads may not be posted yet, or ever. With ``harness``, a session known to run on another harness is no earlier
    pass: a cross-family pass may follow a same-family fallback on one head (#4566); a session whose harness can't be
    read still counts. An archived session whose status is ``awaiting_approval`` or that never produced a completed
    assistant turn (``completed_pass``: ``phase="final_answer"`` or a turn-ending unphased reply, not
    ``phase="commentary"`` or a mid-turn preamble before a tool call) ran no pass (#4778, #5468); a live one still
    counts, since its start may be briefing it or waiting for approval now. When every earlier pass on ``head`` is
    archived, every recorded Codex verdict on ``head`` has a valid timestamp, the latest ended ``SATISFIED: no``
    (never ``SATISFIED: yes``, including ``same-family``), and a newly created trusted non-verifier PR evidence comment
    was posted strictly after every verdict timestamp and strictly after every earlier completed session's valid
    ``created_at``, a fresh evidence-only re-verify pass is permitted (#5470); missing/unparseable session timestamps
    or unreadable/incomplete PR metadata fail closed. Sessions that can't be listed are none known."""
    try:
        page = og.call(
            "GET", "/v1/sessions?kind=any&include_archived=true&include_side_chats=true&limit=1000"
        )
    except Exception:  # noqa: BLE001 - unread: no earlier session known
        return {}
    found = [
        s
        for s in page.get("data", [])
        if (labels := s.get("labels") or {}).get("omni.role") in roles_with("reviews")
        and label in label_refs(labels.get(PR_LABEL, ""))
        and labels.get(HEAD_LABEL) == head
        and str(s.get("status")) not in FAILED_STATUSES
        and (not harness or harness_of_session(s) in ("", harness_for(harness)))
    ]
    found.sort(key=lambda s: (str(s.get("created_at") or ""), str(s.get("id"))))
    completed: list[dict] = []
    for s in found:
        # with ``own`` (a session this start just made, not briefed yet): one named is another only when it came first
        if s.get("id") == own:
            break
        # ponytail: an unbriefed live session is a start in flight, so creation order arbitrates two starts as before;
        # one whose archive failed blocks the head until reaped. Upgrade: a server-side claim on the head.
        if not s.get("archived"):
            return s
        if str(s.get("status")) != "awaiting_approval" and completed_pass(og, str(s.get("id"))):
            completed.append(s)
    if not completed:
        return {}
    evidence_at = evidence_reverify_timestamp(label, head)
    if evidence_at is None:
        return completed[0]
    shared = _load_verifier_pass()
    parse_iso = getattr(shared, "parse_timestamp", lambda _: None)
    for s in completed:
        created = _parse_session_time(s.get("created_at"), parse_iso)
        if created is None or created >= evidence_at:
            return s
    return {}


def running_twin(og: Omnigent, label: str, role: str) -> str:
    """The id of a live session labelled ``PR_LABEL`` ``label`` and ``omni.role`` ``role`` whose turn is running, else
    empty: ``start`` refuses a second one beside it (#1806). An idle kept ``--pr`` worker is no twin, since ``start --pr``
    replaces it (``replaced``). Sessions that can't be listed are none known, so the start goes on."""
    try:
        page = og.call("GET", "/v1/sessions?kind=any&limit=1000")
    except Exception:  # noqa: BLE001 - unread: no twin known
        return ""
    for s in page.get("data", []):
        labels = s.get("labels") or {}
        if (
            not s.get("archived")
            and label in label_refs(labels.get(PR_LABEL, ""))
            and labels.get("omni.role") == role
            and str(s.get("status")) in RUNNING
        ):
            return str(s.get("id"))
    return ""


# a line that is itself an owner question or a wait on the owner's card: the line's own words, never a quoted (``>``) or
# bullet (``-``) line, and never a bare mention (``USER NEEDED`` takes its colon, as the others do)
OWNER_ASK = re.compile(
    r"[\s*_#]*(?:STILL WORKING\s*:\s*)?(?:(?:USER NEEDED|needs?[ -]owner|question for the owner)\s*:|"
    r"waiting on (?:a|the|an|its|your) (?:owner )?card\b|"
    r"waiting on (?:the )?owner'?s card\b|waits on card\s+" + CARD_ID + r")",
    re.IGNORECASE,
)


def asks_owner(text: str) -> bool:
    """Whether any line of ``text`` is an owner question (see ``OWNER_ASK``): a turn end puts it last, after its body."""
    return any(OWNER_ASK.match(line) for line in text.splitlines())


def withdraw(og: Omnigent, sid: str, card: str = "") -> list[str]:
    """Cancel the open question cards of ``sid`` (only ``card``, an elicitation id, when given): whoever settles a
    card's question withdraws it, so the owner never answers a moot one. A line per card; ``Fail`` when none is open."""
    info = og.info(sid)
    open_ = [
        e
        for e in info.get("pending_elicitations") or []
        if not holds_input(e) and (not card or str(e.get("elicitation_id")) == card)
    ]
    if not open_:
        raise Fail(f"session {sid}: no open question card{f' {card}' if card else ''}")
    lines = []
    for e in open_:
        og.resolve(sid, str(e["elicitation_id"]), "cancel")
        lines.append(f"session {sid}: withdrew card {e['elicitation_id']}: {_asks(e)}")
    return lines


def pr_workers(og: Omnigent, pr: int | None = None) -> list[str]:
    """The live sessions labelled with a PR (``PR_LABEL``), of PR number ``pr`` when given, that a merge may
    finish: never the caller (``own_id()``, the session that ran ``land``, which the detached reap inherits through
    its environment) and never a session whose ``omni.role`` is outside the ``lean`` roles (a lead, a manager),
    whatever its PR labels (#2794). A session with no role is a child and stays in."""
    page = og.call("GET", "/v1/sessions?kind=any&limit=1000")
    found = []
    caller = own_id()
    lean_roles = roles_with("lean")
    for s in page.get("data", []):
        role = str((s.get("labels") or {}).get("omni.role") or "")
        if str(s.get("id")) == caller or role not in ("", *lean_roles):
            continue
        labelled = pr_labels(held_by(s))
        named = getattr(pr, "repo", "")
        if (
            not s.get("archived")
            and labelled
            and (
                pr is None or any(n == pr and (not named or repo == named) for repo, n in labelled)
            )
        ):
            found.append(str(s["id"]))
    return found


# A session's final states that end its run without a result: each counts as finished, as ``DONE`` does.
FAILED_STATUSES = {"failed", "cancelled", "canceled", "errored", "error"}
KEEP_LABEL = "omni.keep"  # set by ``start --keep``: the session stays open once its result is taken


def cloud_child(og: Omnigent, info: dict) -> bool:
    """Whether ``info`` is a cloud child whose VM ends with its result (#2052): an ``acp:claude-cloud`` session of a
    ``lean`` role (``omni.role``), or a child session with no role (a ``claude-cloud-run`` gate). Any other role and a
    top-level session with no role are none: they live past one result."""
    role = str((info.get("labels") or {}).get("omni.role") or "")
    if role not in ("", *roles_with("lean")) or not (role or info.get("parent_session_id")):
        return False
    return cloud_session(og, info)


def _session_active_children(og: Omnigent, sid: str) -> list[str]:
    """Unarchived direct children of ``sid`` that are still running or blocked on work (#3697)."""
    try:
        kids = og.children(sid)
    except Exception:  # noqa: BLE001 - unreadable children: do not crash archive path
        return []
    # A session is never its own child; a listing containing ``sid`` itself comes from a cycle or
    # an unfiltered stub, so only entries explicitly naming ``sid`` as parent count there.
    self_listed = sid in kids
    active: list[str] = []
    for kid in kids:
        if kid == sid:
            continue
        try:
            kinfo = og.info(kid)
        except Exception:  # noqa: BLE001, S112 - unreadable child: skip
            continue
        if kinfo.get("archived"):
            continue
        parent_id = kinfo.get("parent_session_id")
        if parent_id and str(parent_id) != sid:
            continue
        if self_listed and str(parent_id or "") != sid:
            continue
        if (
            str(kinfo.get("status")) in RUNNING
            or live_tasks(kinfo)
            or prompts_of(kinfo)
            or cards_of(kinfo)
        ):
            active.append(kid)
    return active


# a PR's `Owner: <the lead's session link>` record, which the loop's `loop.py claim --pr` writes (#2494)
OWNER_LINK = re.compile(r"^Owner: \S*/c/([\w-]+)[ \t]*$")
# a claim record's `Session: <link>` details line, which the loop's `loop.py claim` writes (#2324, #4679)
SESSION_LINE = re.compile(r"^Session: (\S+)[ \t]*$", re.MULTILINE)


def owner_record(comments: list) -> str | None:
    """The session id in the PR's last ``Owner: <session link>`` comment (empty when it names none), else None.
    ponytail: a small copy of the gatekeeper's record format, not a shared module: the two plugins stay independent,
    and the record is one line."""
    for c in reversed(comments):
        body = str((c or {}).get("body") or "").lstrip()
        if body.startswith("Owner: "):
            found = OWNER_LINK.match(body.split("\n", 1)[0].rstrip())
            return found[1] if found else ""
    return None


def standing_claim(comments: list[dict]) -> str:
    """The body of the claim record that holds an issue: the last `Assigned:` or `Handover:` of its REST ``comments``,
    empty when there is none or a later `Released:` ended it."""
    claim = ""
    for comment in comments:
        body = str(comment.get("body") or "")
        first = body.strip().split("\n", 1)[0].strip()
        if first.startswith(("Assigned: @", "Handover: @")):
            claim = body
        elif first.startswith("Released: @"):
            claim = ""
    return claim


def _is_lead(info: dict) -> bool:
    """Whether a session is a lead: its ``omni.role`` declares ``leads``."""
    return (info.get("labels") or {}).get("omni.role") in roles_with("leads")


def handed_over(repo: str, pr: int, sid: str) -> bool:
    """Whether PR ``pr``'s last `Owner:` record names a session other than ``sid``; False when it can't be read."""
    try:
        return owner_record(rest_pages(f"repos/{repo}/issues/{pr}/comments")) not in (None, "", sid)
    except Exception:  # noqa: BLE001 - unread: not known to be handed over
        return False


def open_work(
    repo: str, sid: str, since: float, labelled: Collection[int], memo: dict
) -> list[str]:
    """What session ``sid`` still holds in GitHub ``repo`` (#5039): ``draft PR owner/name#N`` for each open draft whose
    `Owner:` record names it, or, with no such record, whose body links it or whose number is in ``labelled``; ``claim on
    owner/name#N`` for each open issue whose standing claim record names it. A PR or claim handed to another session, or
    released, is none.

    Two paged lists whatever the repo holds, kept in ``memo`` across a reap's sessions, and one read per issue claimed: a
    record naming the session is never older than it, so the comments are listed from ``since``, its creation. A list
    at the page cap is a ``Fail``, since a record past it would be missed."""
    link = re.compile(rf"/c/{re.escape(sid)}(?![0-9A-Za-z_-])")
    kept = memo.get(repo)
    if not kept or since < kept[0]:
        from_ = datetime.fromtimestamp(since, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        by_number: dict[int, list[dict]] = {}
        # plain reads, not ``rest_pages``: each session's ``since`` is its own url, which would crowd the kept ETags
        for page in range(1, REST_PAGES_MAX + 1):
            path = f"repos/{repo}/issues/comments?since={from_}&sort=created&direction=asc&per_page=100&page={page}"
            got = json.loads(gh("api", path) or "[]")
            for c in got:
                if m := re.search(r"/issues/(\d+)$", str(c.get("issue_url") or "")):
                    by_number.setdefault(int(m[1]), []).append(c)
            if len(got) < 100:
                break
        else:
            raise Fail(f"{repo}: too many comments since {from_} to read every record")
        kept = memo[repo] = (since, by_number, rest_pages(f"repos/{repo}/pulls?state=open"))
    _, by_number, pulls = kept
    found = []
    for pull in pulls:
        if not pull.get("draft"):
            continue
        n = int(pull["number"])
        owner = owner_record(by_number.get(n, []))
        named = n in labelled or bool(link.search(str(pull.get("body") or "")))
        if owner == sid or (not owner and named):
            found.append(f"draft PR {repo}#{n}")
    for n, comments in sorted(by_number.items()):
        # the holder's line, not the link anywhere: a `Handover:` also names the session it came `From:`
        holder = SESSION_LINE.search(standing_claim(comments))
        if not holder or not link.search(holder[1]):
            continue
        if rest_if_changed(f"repos/{repo}/issues/{n}")[1].get("state") != "closed":
            found.append(f"claim on {repo}#{n}")
    return found


def unhanded_work(og: Omnigent, sid: str, info: dict, lead: bool, memo: dict) -> list[str]:
    """``open_work`` of session ``sid`` in each repository its ``PR_LABEL`` or its workspace names, for the archive guard;
    none for a sub-agent that is no lead, or a worker or verifier, whose starter holds the work. A read that fails is
    itself the reason for a ``lead``, since its work is then unknown, and is only said for any other session."""
    role = (info.get("labels") or {}).get("omni.role")
    if not lead and (info.get("parent_session_id") or role in roles_with("one-per-pr")):
        return []
    label = pr_labels((info.get("labels") or {}).get(PR_LABEL, ""))
    try:
        repos = list(dict.fromkeys([r for r, _ in label] + [workspace_repo(og, sid)]))
        since = float(info.get("created_at") or 0)
        return [
            held
            for repo in repos
            if repo
            for held in open_work(repo, sid, since, {n for r, n in label if r == repo}, memo)
        ]
    except Exception as e:  # noqa: BLE001 - unread work is unknown work
        if lead:
            return [f"its claims and draft PRs were not read ({reason(e)})"]
        print(f"{sid}: claims and draft PRs not read: {reason(e)}", file=sys.stderr)
        return []


def _active_still_working_lead(og: Omnigent, sid: str, info: dict) -> bool:
    """Whether ``sid`` is a lead (labelled ``omni.role=lead``) whose
    latest assistant turn is an active ``STILL WORKING`` with no terminal ending (#3697)."""
    if not _is_lead(info):
        return False
    if str(info.get("status")) in ("failed", "cancelled", "errored"):
        return False
    try:
        items = og.items(sid)
    except Exception:  # noqa: BLE001 - unreadable history: fall back to other guards
        return False
    said = [i for i in items if i.get("type") == "message" and i.get("role") == "assistant"]
    text = text_of(said[-1]).strip() if said else ""
    return still_start(text) >= 0 and not ending_of(text)


def finish_delivered(
    og: Omnigent,
    sid: str,
    *,
    keep: bool = False,
    force: bool = False,
    settled: bool = True,
    hold_pr: bool = True,
    held: dict[tuple[str, int], str | None] | None = None,
    cleared: set[tuple[str, int]] | None = None,
    seen: set[str] | None = None,
    named: bool = False,
    work: Callable[[Omnigent, str, dict, bool, dict], list[str]] | None = None,
    work_read: dict | None = None,
) -> tuple[str, bool]:
    """The one place a taken result finishes its session (``Omnigent.archive``, which frees its agent
    process and runner file descriptors; the transcript stays and an unarchive covers follow-ups).
    ``run``, ``wait`` and ``reap`` all call it, so
    no path has its own rule for what stays open. Returns one line saying what happened
    (``archived``, ``already archived``, ``kept (why)``, ``finish failed``) and whether the
    finish failed; a failure is also printed, never raised, since the result is already taken.

    Kept, not archived: ``keep`` (the caller's ``--keep``) or a session labelled ``KEEP_LABEL``
    (``start --keep``); an open question card, whose answer needs the session; a worker whose PR
    is open or unreadable (``hold_pr``; a caller that decided with ``--no-keep`` passes False);
    a pending approval prompt; background work still running, unless the session is a cloud child
    (``cloud_child``) and ``settled``, since that work is what its VM keeps spending quota on. ``settled`` says the result was taken from
    the session itself (a report or verdict read, a ``DONE`` relayed), so a status still ``running``
    for a moment after it is no hold; ``reap``, which reads sessions it knows nothing of, passes
    False and keeps any running one or one with input pending. ``force`` stops a stuck running
    session first. ``held`` and ``cleared`` carry the PR lookups across a ``reap``'s sessions.

    ``named`` is a ``reap`` of this very session, its starter's acknowledgement of the result: the
    ``KEEP_LABEL`` is then no hold, ``force`` included (the children of
    a finished parent honour it). A stale ``omnigent.keep`` label, set when a round needs the owner
    and cleared by nothing, holds nothing here: only the open card it stood for does (``cards_of``).

    A session that still holds open work is kept too, unless ``force``: an issue claim or a draft PR its records name
    (``unhanded_work``; ``work`` replaces it in a test, ``work_read`` carries its reads across a ``reap``), which archiving
    it would orphan (#5039). It is finished once each is handed off, released, closed or landed.

    Once a session is archived its children are finished the same way (``settled`` False: one still
    running, with an open card, held or kept stays), since a parent that ended has nobody to take
    their results; ``seen`` stops a loop in the children listing. Their lines follow the parent's."""
    held = {} if held is None else held
    seen = {sid} if seen is None else seen | {sid}
    cleared = set() if cleared is None else cleared
    work_read = {} if work_read is None else work_read
    info = og.info(sid)
    status, name = str(info.get("status")), f"{sid} {info.get('title') or ''}"
    if info.get("archived"):
        return f"{name}: already archived", False
    if keep or (not named and (info.get("labels") or {}).get(KEEP_LABEL)):
        return f"{name}: kept (--keep)", False
    # a role session on a PR named to `reap --force`: what `start` names when it refuses a running twin (#1806)
    twin_stop = (
        force
        and named
        and str(info.get("status")) in RUNNING
        and bool((info.get("labels") or {}).get(PR_LABEL))
        and (info.get("labels") or {}).get("omni.role") in roles_with("one-per-pr")
    )
    if (
        hold_pr
        and (label := held_by(info))
        and not (force and (twin_stop or (named and _is_lead(info)) or replaced(og, sid, info)))
    ):
        found = pr_labels(label)
        for each in found:
            if each not in held:
                held[each] = pr_hold(*each)
        # a lead's open PR whose `Owner:` record names another session was handed over (#5039)
        moved = {e for e in found if held[e] and _is_lead(info) and handed_over(*e, sid)}
        if why := next((held[e] for e in found if held[e] and e not in moved), "") or (
            "" if found else f"label {label!r} names no PR"
        ):
            return f"{name}: kept ({why})", False
        for each in [e for e in found if e not in moved]:
            if said := prune_worker_branch(info, each[0]):
                print(f"{sid}: {said}", file=sys.stderr)
            if each not in cleared and not elsewhere(og, info):
                cleared.add(each)  # the PR is merged or closed: its steps' events are over
                prune_demo_branch(*each)
                clear_closed_pr_events(*each, info.get("workspace"))
    # an open card is the owner's question: archiving ends its way back, --force too
    if cards := cards_of(info):
        return f"{name}: kept (card open: {'; '.join(cards)})", False
    # Active-lead archive guard (#3697): never auto-archive a session with running children or an
    # active STILL WORKING lead unless explicitly force-reaped by name (`reap --force <sid>`).
    if not settled and not (force and named):
        if active_kids := _session_active_children(og, sid):
            return f"{name}: kept (running children: {', '.join(active_kids)})", False
        if _active_still_working_lead(og, sid, info):
            return f"{name}: kept (active STILL WORKING lead)", False
    stuck = force and status in RUNNING and stuck_minutes(info, og.items(sid)) is not None
    if stuck or twin_stop:
        try:
            og.interrupt(sid)
            og.archive(sid)
        except Fail as e:
            print(f"session {sid} was not finished: {e}", file=sys.stderr)
            return f"{name}: finish failed: {e}", True
        return (
            f"{name}: archived ({'stuck' if stuck else 'stopped'}); check git status in"
            f" {info.get('workspace') or '(workspace unknown)'}"
        ), False
    # a taken cloud child's background tasks are what its VM keeps spending quota on: they end with it
    ended = live_tasks(info) if settled and live_tasks(info) and cloud_child(og, info) else []
    busy = (
        "blocked on a prompt"
        if prompts_of(info)
        else "background work"
        if live_tasks(info) and not ended
        else status
        if not settled and status in RUNNING
        else "input pending"
        if not settled and info.get("pending_inputs")
        else ""
    )
    if busy:
        note = " (running with recent activity, not stuck)" if force and busy == status else ""
        return f"{name}: kept ({busy}){note}", False
    if not force and (left := (work or unhanded_work)(og, sid, info, _is_lead(info), work_read)):
        return (
            f"{name}: kept (open work with no handover: {', '.join(left)}; hand it off or release it,"
            f" or `reap --force {sid}`)"
        ), False
    try:
        og.archive(sid)
    except Fail as e:  # one refused finish leaves the rest to reap
        print(f"session {sid} delivered but was not finished: {e}", file=sys.stderr)
        return f"{name}: finish failed: {e}", True
    gone = f"; {len(ended)} background task(s) ended with its VM" if ended else ""
    lines, bad = [f"{name}: archived ({status}{gone})"], False
    try:
        kids = [k for k in og.children(sid) if k not in seen]
    except Fail:  # the children stay for a reap
        kids = []
    for kid in kids:
        seen.add(kid)
        kid_line, kid_bad = finish_delivered(
            og,
            kid,
            settled=False,
            held=held,
            cleared=cleared,
            seen=seen,
            work=work,
            work_read=work_read,
        )
        lines.append(f"  {kid_line}")
        bad |= kid_bad
    return "\n".join(lines), bad


SWEEP_IDLE_SECONDS = (
    86400  # a session idle this long is swept: archived unless a keep rule holds it
)


def keep_list(path: Path | None) -> set[str]:
    """The sweep's keep list (the file a caller names with ``--keep-file``): a session id or exact title per line,
    ``#`` starting a comment; an entry matches a whole id or a whole title, never a prefix. A missing file keeps nothing.
    A path that is there but can't be read as a file (a directory, no permission, not UTF-8) is a ``Fail``: the sweep
    then archives nothing, since it can't know what the list keeps."""
    if not path or not (path.exists() or path.is_symlink()):
        return set()
    try:
        text = path.read_text()
    except (OSError, UnicodeDecodeError) as e:
        raise Fail(f"keep list {path} can't be read ({type(e).__name__}): nothing swept") from None
    return {line.split("#", 1)[0].strip() for line in text.splitlines()} - {""}


# The server's session labels naming who started a session other than the owner: a scheduled task's run, and the
# session that created it (#3338). A stored message carries no origin of its own until #2827 lands.
STARTED_BY = ("omnigent.scheduled_task_origin", "omnigent.created_by_session_id")


def owner_talked(og: Omnigent, sid: str, info: dict) -> bool:
    """Whether the owner typed a message in ``sid``, anywhere in its history (paged back): a ``role: user`` message with
    a ``created_by``, not ``is_meta``, with no ``sender_session_id`` and opening as no agent's post (``agent_posted``),
    the rule ``owner_said`` reads typed words by. A brief, a relay or a notice is no talk.

    In a session a schedule or another session started (``info``'s ``parent_session_id`` or a ``STARTED_BY`` label),
    its opening user message is the starter's prompt or brief, as is every repeat of it, since a schedule that continues
    one session posts its prompt again each run (#3338).
    ponytail: a schedule whose prompt was edited between runs counts its newer prompt as talk; #2827's message origin
    replaces this text match."""
    labels = info.get("labels") or {}
    prompt = ""
    if info.get("parent_session_id") or any(labels.get(k) for k in STARTED_BY):
        first = next((i for i in og.first_items(sid) if from_user(i)), {})
        prompt = " ".join(text_of(first).split())
    after = ""
    while True:
        page = og.older(sid, after)
        data = page.get("data") or []
        for i in data:
            # a card answer is a click on an agent's question, not the owner talking (#3716, #4022)
            if (
                owner_message(i)
                and not CARD_ANSWER.match(text_of(i).lstrip())
                and not (prompt and " ".join(text_of(i).split()) == prompt)
            ):
                return True
        if not data or not page.get("has_more"):
            return False
        after = str(page.get("last_id") or data[-1].get("id"))


def hold_of(info: dict) -> str:
    """Why a session is held open now, else ``""``: running, an open question card, a pending prompt, background work or
    input pending. A label is no hold here: a stale ``omnigent.keep`` stands only for the card it was set for."""
    status = str(info.get("status"))
    if status in RUNNING:
        return status
    if cards := cards_of(info):
        return f"card open: {'; '.join(cards)}"
    if prompts_of(info):
        return "blocked on a prompt"
    if live_tasks(info):
        return "background work"
    if info.get("pending_inputs"):
        return "input pending"
    return ""


def sweep(
    og: Omnigent,
    *,
    idle_seconds: float = SWEEP_IDLE_SECONDS,
    keep: set[str] | frozenset[str] = frozenset(),
    now: float | None = None,
    dry_run: bool = False,
) -> tuple[list[str], list[dict], bool]:
    """The daily sweep (#1580): archive each unarchived session idle over ``idle_seconds`` through ``finish_delivered``,
    the DONE path's finish, so its rules hold here too (a failed, cancelled or errored session is finished; a stale
    ``omnigent.keep`` label holds nothing; ``omni.keep`` and an open PR hold). Kept besides: this session, a session on
    ``keep`` (by id or title), a standing manager (``MANAGER_ROLES``) and anything ``hold_of`` names. A session the owner
    talked to (``owner_talked``) is never archived here: it is returned for the one owner card (``sweep_card``).

    Each session is judged on its own, sub-agents first: a parent's finish takes none of its children (``seen`` holds every
    live session), so a child that is kept, talked to or not idle stays open when its parent is archived.
    Returns a line per idle session, the owner-talked ones (``{"id", "title"}``) and whether a read or finish failed."""
    now = time.time() if now is None else now
    me = own_id()
    rows = [
        r
        for r in og.listing()
        if not r.get("archived")
        and str(r.get("id")) != me
        and 0 < float(r.get("updated_at") or 0) < now - idle_seconds
    ]
    rows.sort(key=lambda r: not r.get("parent_session_id"))  # children before their parents
    live = {str(r.get("id")) for r in og.listing() if not r.get("archived")}
    lines: list[str] = []
    talked: list[dict] = []
    spared: set[str] = set()
    failed = False
    work_read: dict = {}
    for row in rows:
        sid, title = str(row["id"]), str(row.get("title") or "")
        name = f"{sid} {title}"
        if sid in keep or (title and title in keep):
            spared.add(sid)
            lines.append(f"{name}: kept (keep list)")
            continue
        try:
            info = og.info(sid)
        except Fail as e:
            failed = True
            lines.append(f"{name}: unreadable: {e}")
            continue
        if info.get("archived"):  # a parent's finish took it in this sweep
            continue
        if (info.get("labels") or {}).get("omni.role") in roles_with("manager"):
            lines.append(f"{name}: kept (a standing manager)")
            continue
        if why := hold_of(info):
            lines.append(f"{name}: kept ({why})")
            continue
        if active_kids := _session_active_children(og, sid):
            lines.append(f"{name}: kept (running children: {', '.join(active_kids)})")
            continue
        if _active_still_working_lead(og, sid, info):
            lines.append(f"{name}: kept (active STILL WORKING lead)")
            continue
        if owner_talked(og, sid, info):
            spared.add(sid)
            talked.append({"id": sid, "title": title})
            lines.append(f"{name}: kept (the owner talked to it: on the owner card)")
            continue
        if dry_run:
            hours = (now - float(row["updated_at"])) / 3600
            lines.append(f"{name}: would archive (idle {hours:.0f} h)")
            continue
        line, bad = finish_delivered(og, sid, settled=False, seen=live - {sid}, work_read=work_read)
        lines.append(line)
        failed |= bad
    return lines, talked, failed


def sweep_card(base: str, talked: list[dict]) -> dict | None:
    """The one owner card for the sessions the owner talked to, as ``sys_ask_user_question``'s input: one multiSelect
    question listing them as links, "Archive all" first and recommended, then a "Keep" option per session for the
    exceptions. None when there are none. Whoever posts it archives the rest with ``reap <id>...``."""
    if not talked:
        return None

    def link(t: dict) -> str:
        return f"[{t['title'] or t['id']}]({base}/c/{t['id']})"

    listed = "\n".join(f"- {link(t)}" for t in talked)
    return {
        "questions": [
            {
                "header": "Idle sessions",
                "multiSelect": True,
                "question": (
                    f"The daily sweep left {len(talked)} session(s) idle over a day open, since you talked to each:\n\n"
                    f"{listed}\n\nArchive them all, or pick the ones to keep?"
                ),
                "options": [
                    {
                        "label": "Archive all (Recommended)",
                        "description": "Archive every session listed; each transcript stays, and an unarchive brings one back.",
                    }
                ]
                + [
                    {
                        "label": f"Keep {t['title'] or t['id']} ({t['id']})",
                        "description": f"Keep {link(t)} open; the others are archived.",
                    }
                    for t in talked
                ],
            }
        ]
    }


def reap(
    og: Omnigent,
    sessions: list[str],
    parent: str | None = None,
    force: bool = False,
    merged: bool = False,
    pr: int | None = None,
    work: Callable[[Omnigent, str, dict, bool, dict], list[str]] | None = None,
) -> tuple[list[str], bool]:
    """Finish (``Omnigent.archive``) each finished session of ``sessions`` and, with ``parent``, of
    its sub-agents: not running, no prompt waiting, no open question card and no input pending. Return a line per session
    saying which: ``archived``, ``already archived``, or kept and why, and whether any finish
    failed.

    An idle child whose report is still to come looks finished here too, so reap only once the
    reports are in; a child whose ``run`` died is re-attached with ``wait``, which finishes it.

    ``force`` also finishes a stuck session (``stuck_minutes``): it stops the turn first, then
    archives it, and names the session's workspace, since a dead run can leave a patch applied
    there. A running worker or verifier on a PR (``omni.role`` and ``PR_LABEL``) named in ``sessions`` is stopped and
    finished with ``force`` whether stuck or not, its open PR included (#1806): that is what ``start`` names when it
    refuses a running twin. An idle one stays held by its open PR, and any other running session that is not stuck
    stays kept, and the line says so.

    A ``--pr`` worker (labelled ``PR_LABEL`` ``owner/name#N``) is kept, ``force`` included, while its PR
    is open (or can't be read), since a fix round or the next verifier pass reaches it warm; it is
    finished once the PR is merged or closed, and the loop events of its branch are cleared (``clear_closed_pr_events``). ``merged`` also takes every live worker of a
    PR number (``pr``'s, when given), finishing those whose PR is merged or closed and leaving the open ones.
    ``force`` also finishes a replaced worker (``replaced``) while its PR is open: its successor holds the PR.

    A session that still holds an issue claim or a draft PR is kept, naming each, unless ``force`` (``unhanded_work``,
    which ``work`` replaces in a test); a lead named in ``sessions`` is finished with ``force`` whatever it holds."""
    lines, failed = [], False
    work_read: dict = {}
    held: dict[tuple[str, int], str | None] = {}
    cleared: set[tuple[str, int]] = set()
    named = pr_workers(og, pr) if merged else []
    for sid in dict.fromkeys(sessions + (og.children(parent) if parent else []) + named):
        line, bad = finish_delivered(
            og,
            sid,
            force=force,
            settled=False,
            held=held,
            cleared=cleared,
            named=sid in sessions,
            work=work,
            work_read=work_read,
        )
        lines.append(line)
        failed |= bad
    return lines, failed


def agent_progress_at(items: list[dict]) -> float | None:
    """When the agent last wrote a history item, None when it wrote none (or none is dated). The
    one definition of progress, which ``stuck_minutes`` reads.
    The agent's items are an assistant message, a reasoning item, a tool call and its result (a
    type ending ``_call`` or ``_call_output``). Once the agent has written one, the newest user
    message (a new brief, a relay) counts too, since it starts the agent's turn; a session whose
    agent wrote nothing has no progress (``stuck_minutes`` counts it from its brief). Every server
    item (``resource_event``, a heartbeat, a status or system event) is never its progress,
    however recent: the server writes them whether or not the agent works."""
    dated = [i for i in items if i.get("created_at")]
    wrote = [
        float(i["created_at"])
        for i in dated
        if (i.get("type") == "message" and i.get("role") == "assistant")
        or str(i.get("type")).endswith(("_call", "_call_output"))
        or i.get("type") == "reasoning"
    ]
    if not wrote:
        return None
    # once it has acted, the newest instruction to it (a new brief, a relay) starts its turn: the
    # clock runs from there, not from the previous turn's last item. A revive line counts (it starts
    # a new runner); a nudge and every server item do not.
    briefs = [
        float(i["created_at"])
        for i in dated
        if i.get("type") == "message"
        and i.get("role") == "user"
        and not unwrapped(text_of(i)).startswith(NO_PROGRESS_LINES)
    ]
    return max(wrote + briefs)


def stuck_minutes(info: dict, items: list[dict]) -> int | None:
    """Whole minutes a running session has made no progress (``agent_progress_at``), once that
    passes ``STUCK_SECONDS``, else None. A session whose agent wrote nothing counts from its first
    item, the brief's arrival; a history with no dated item says nothing, so it is not stuck."""
    if str(info.get("status")) not in RUNNING:
        return None
    dated = [float(i["created_at"]) for i in items if i.get("created_at")]
    since = agent_progress_at(items)
    if since is None:
        since = min(dated, default=None)
    if since is None:
        return None
    quiet = time.time() - since
    return int(quiet // 60) if quiet > STUCK_SECONDS else None


def latest_item(items: list[dict]) -> str:
    """The line saying when the newest dated item of a history arrived, so an old last message beside a running turn
    doesn't read as its state (#953); ``""`` when none has a date."""
    dated = [float(i["created_at"]) for i in items if i.get("created_at")]
    if not dated:
        return ""
    at = time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime(max(dated)))
    return f"\nlatest item: {at}"


def observe(
    og: Omnigent,
    sid: str,
    idle_since: dict[str, tuple],
    baseline: bool = False,
    seen_state: dict[str, Any] | None = None,
) -> tuple[tuple, str]:
    """A session's state as a comparable key (``running``, ``blocked``, ``failed`` or ``ended``,
    with what makes this occurrence distinct) and the line that reports it.

    A turn has ended as ``wait`` judges it: not running, with the last message not the user's,
    or idle past ``IDLE_GRACE_SECONDS`` (an empty turn), so the launch idle wakes nobody. The
    grace runs from the last message's arrival, so a follow-up landing on an idle session gets
    its own. ``baseline`` starts a new idle already past the grace: idle at the start is no news.
    """
    info = og.info(sid)
    items = og.items(sid)
    if seen_state is not None:
        seen_state["info"] = info
        seen_state["items"] = items
    status = "idle" if ended_on_monitor(info, items) else str(info.get("status"))
    last = last_message(items)
    head = f"{sid} {info.get('title') or ''}".rstrip()
    if queued := len(info.get("pending_inputs") or []):
        head += f" ({queued} queued input{'s' if queued > 1 else ''})"
    tail = f"{latest_item(items)}\nlast message: {last_said(items)}"
    lid = last.get("id") if last else None
    if info.get("archived"):
        return ("archived",), f"{head}: archived{tail}"
    if status in RUNNING:
        idle_since.pop(sid, None)
    elif sid not in idle_since or idle_since[sid][0] != lid:  # (last message id, idle since)
        idle_since[sid] = (lid, time.monotonic() - (IDLE_GRACE_SECONDS if baseline else 0))
    if prompts := prompts_of(info):
        ids = ",".join(
            str(e.get("elicitation_id") or e)
            for e in info["pending_elicitations"]
            if holds_input(e)
        )
        return ("blocked", ids), f"{head}: blocked on a prompt: {'; '.join(prompts)}{tail}"
    if cards := cards_of(info):
        head += f" (card open: {'; '.join(cards)})"
    if status == "failed":
        e = info.get("last_task_error") or {}  # an object of strings: title, message, code, ...
        error = e.get("message") or e.get("title") or "(no error recorded)"
        return ("failed", str(error)), f"{head}: failed: {error}{tail}"
    if status not in RUNNING and (
        (last is not None and last.get("role") != "user")
        or time.monotonic() - idle_since[sid][1] >= IDLE_GRACE_SECONDS
    ):
        flag = f" {MISSED_ASK}" if missed_ask(info, items) else ""
        return ("ended", str(last.get("id")) if last else ""), f"{head}: turn ended{flag}{tail}"
    if (quiet := stuck_minutes(info, items)) is not None:
        # keyed by the newest item, so one stuck stretch is news once and a new item ends it
        return ("stuck", str(lid)), f"{head}: stuck (no activity for {quiet} min){tail}"
    return ("running",), f"{head}: {status}{tail}"


def watch(
    og: Omnigent, sessions: list[str], parent: str | None = None, timeout: float = 3 * 3600
) -> list[str]:
    """Return a line per session that ended a turn, blocked on a prompt or failed since the call.

    Watches ``sessions`` and, with ``parent``, its sub-agents, re-listed each poll so one started
    later is watched too. A state already there at the first poll is not news, except a prompt: a
    block waits on someone until it is answered. A session first seen later starts as running, so
    its first end is reported.
    """
    # ponytail: polls GET /v1/sessions/{id} per session. /v1/sessions/{id}/stream (SSE) pushes the
    # same changes within a second, but per session, without replay, and it registers a viewer;
    # upgrade when a wake must beat POLL_SECONDS or rosters grow past a few dozen sessions.
    deadline = time.monotonic() + timeout
    seen: dict[str, tuple] = {}
    idle_since: dict[str, tuple] = {}
    ending: dict[str, tuple[tuple, float]] = {}  # an end seen, not yet held TURN_END_SECONDS
    first = True
    while True:
        ids = list(dict.fromkeys(sessions + (og.children(parent) if parent else [])))
        changes = []
        for sid in ids:
            # idle at the start, empty turn or not, is the baseline, not a turn ending later
            state: dict[str, Any] = {}
            key, line = observe(og, sid, idle_since, baseline=first, seen_state=state)
            before = seen.get(sid, None if first else ("running",))
            # ponytail: a native Claude session reads idle while quiet mid-turn, and its last
            # message then is one from the middle of the turn, so an end counts once it holds.
            # A tool call quiet for longer still wakes early. Upgrade: Omnigent's session
            # subscriptions, which deliver only a confirmed turn end.
            if key[0] == "ended" and key != before and before is not None:
                held = ending.get(sid)
                if not held or held[0] != key:
                    held = ending[sid] = (key, time.monotonic())
                if time.monotonic() - held[1] < TURN_END_SECONDS:
                    continue
            ending.pop(sid, None)
            seen[sid] = key
            if (
                key != before
                and key[0] != "running"
                and (before is not None or key[0] == "blocked")
            ):
                changes.append(line)
                if key[0] == "ended":
                    info = state["info"]
                    refs = pr_labels((info.get("labels") or {}).get(PR_LABEL, ""))
                    if len(refs) == 1:
                        repo_name, pr_num = refs[0]
                        if mismatch := reported_head_mismatch(
                            last_said(state["items"]),
                            repo_name,
                            pr_num,
                            str(info.get("git_branch") or ""),
                        ):
                            raise Fail(f"session {sid}: {mismatch}")
                if key[0] == "failed":  # a failure ``wait`` never saw cools its pool too
                    with contextlib.suppress(Fail):
                        if cooled := record_session_cooldown(state["info"], state["items"]):
                            print(cooled, file=sys.stderr)
        if changes:
            return changes
        first = False
        if time.monotonic() >= deadline:
            raise Fail(f"no session changed in {timeout:.0f}s: {', '.join(ids) or '(none)'}")
        time.sleep(POLL_SECONDS)


def from_user(item: dict) -> bool:
    return item.get("type") == "message" and item.get("role") == "user"


def instruction(item: dict, resume: str) -> bool:
    """A user message that tells the session its task: not the resume line, nor the revive line."""
    text = unwrapped(text_of(item))
    return from_user(item) and text != unwrapped(resume) and not text.startswith(REVIVED)


def last_instruction(og: Omnigent, sid: str, items: list[dict], resume: str) -> float | None:
    """When ``sid`` was last given an instruction (``instruction``): the newest of ``items``
    (its newest page, oldest first), else read back a page at a time behind the page, as
    ``told_park`` does, so one behind the newest 100 items is found. A page short of 100 is the
    whole history. None when the history holds none; each caller keeps its own fallback."""
    for i in reversed(items):
        if instruction(i, resume):
            return float(i.get("created_at") or 0)
    # ponytail: one extra page read per call for a session with 100+ items and no instruction on
    # its newest page, never cached; upgrade: keep the time in the caller's state once found.
    after = str(items[0].get("id")) if len(items) >= 100 else ""
    while after:
        page = og.older(sid, after)
        data = page.get("data") or []
        for i in data:
            if instruction(i, resume):
                return float(i.get("created_at") or 0)
        after = str(page.get("last_id") or "") if data and page.get("has_more") else ""
    return None


def told_at(og: Omnigent, sid: str, info: dict, report: Path) -> int | None:
    """The ``st_mtime_ns`` floor for ``sid``'s report: when it was last given a message (its
    brief, or a later ``send`` or relay; not a nudge), else its ``created_at``,
    None when neither is known. A report from before it is the turn before's."""
    resume = CLOUD_NUDGE if cloud_session(og, info) else NUDGE.format(report=report)
    told = last_instruction(og, sid, og.items(sid), resume)
    at = told if told is not None else float(info.get("created_at") or 0)
    return int(at * 1e9) if at else None


def settled(
    stamp: int | None, info: dict, items: list[dict], ended: dict[str, float], sid: str
) -> bool:
    """Whether the report, one that counts, written at ``stamp`` (ns, None when absent) is final: the session has been out of its turn (not
    running, or blocked on a prompt nothing answers) at every look for ``TURN_END_SECONDS`` and the
    file unchanged as long, or the file and the history were both quiet for ``SETTLE_SECONDS``
    while it still reads running, a lost turn end. ``ended`` holds when each session was first seen
    out of its turn, the caller's across looks; a look that finds it running clears it. Until its
    turn ends a child can rewrite its report: a verifier revising its verdict, a lead writing
    progress there."""
    if stamp is None:
        return False
    mtime, now = stamp / 1e9, time.time()
    if str(info.get("status")) not in RUNNING or prompts_of(info):
        out = ended.setdefault(sid, now)
        return now - max(out, mtime) >= TURN_END_SECONDS
    ended.pop(sid, None)
    newest = max((float(i.get("created_at") or 0) for i in items), default=0.0)
    return now - max(mtime, newest) >= SETTLE_SECONDS


def elsewhere(og: Omnigent, info: dict) -> bool:
    """Whether the session ``info`` describes runs on another host than this one: its report and
    question are paths on that host, read through its file API (``far`` to ``file_mtime`` and
    ``file_text``), never resolved or read here."""
    return bool(info.get("host_id")) and str(info["host_id"]) != og.host_id


def file_mtime(og: Omnigent, sid: str, path: Path, far: bool) -> int | None:
    """``path``'s mtime in ns on ``sid``'s host (``far``: another one), None when it is not there."""
    if not far:
        try:
            return path.stat().st_mtime_ns
        except FileNotFoundError:
            return None
    try:
        return int(og.modified(sid, str(path)) * 1e9) or None
    except Gone:
        return None
    except Fail as e:  # the host's file API fails: a host that went away, whenever it did
        raise offline(og, sid, path) from e


def file_text(og: Omnigent, sid: str, path: Path, far: bool) -> str:
    """``path``'s text on ``sid``'s host (``far``: another one)."""
    if not far:
        return path.read_text(errors="replace")
    try:
        return og.read_file(sid, str(path))
    except Gone:
        raise
    except Fail as e:
        raise offline(og, sid, path) from e


def file_write(og: Omnigent, sid: str, path: Path, text: str, far: bool) -> None:
    """Write ``text`` to ``path`` on ``sid``'s host (``far``: another one)."""
    if far:
        og.filesystem(sid, str(path), "PUT", {"content": text})
    else:
        path.write_text(text)


def bring_home(og: Omnigent, sid: str, report: Path, keep: bool = False) -> Path:
    """Copy a report or question on another host (``report``, a path there) here and return the
    copy, since ``approvals.py verdict`` and the next step read a local file. A relative path is
    copied to itself, an absolute one (a path on that host) to ``tmp/loop/`` under its own name;
    ``keep`` returns the copy as written, else resolved. A host that cannot be read is named
    with the path left there (``offline``)."""
    home = Path("tmp/loop") / report.name if report.is_absolute() else report
    text = file_text(og, sid, report, far=True)
    home.parent.mkdir(parents=True, exist_ok=True)
    if home.is_symlink():
        home.unlink()  # else the write lands wherever it points
    home.write_text(text)
    return home if keep else home.resolve()


def offline(og: Omnigent, sid: str, path: Path) -> Fail:
    """The failure for a session whose host's file API can't be read: it names ``path``, which
    stays there, and says whether the runner reads offline, since a lead waiting on it would
    otherwise see only an HTTP error."""
    state = "is offline" if not og.info(sid).get("runner_online", True) else "did not answer"
    return Fail(
        f"session {sid}'s host {state}: {path} is on that host, and this one cannot read it"
    )


RECORD_BLOCKED = "record verdict BLOCKED:"


def record_verdict(pr: int, report: Path, repo: str = "") -> None:
    """Record a verifier's ``report`` on PR ``pr`` through the installed gatekeeper's ``record verdict``, the one path
    every harness's verdict takes (Codex, Claude, agy, a fallback): a review on the head the report names. When it
    can't be recorded the report gets a ``record verdict BLOCKED: <reason>`` line and a ``Fail`` carries the same line
    to the caller, so no route ends on a verdict nothing read (#2575)."""
    folder = installed("gatekeeper")
    why = ""
    if folder is None:
        why = "the gatekeeper is not installed beside this skill"
    elif not report.is_file():
        why = f"{report} is not on this host: copy it here (`wait --verdict` does) and run `approvals.py verdict {pr} <report>`"
    else:
        cmd = ["uv", "run", "-q", "--script", str(folder / "gatekeeper.py"), "record", "verdict"]
        try:
            done = subprocess.run(
                [*cmd, str(pr), str(report)],
                capture_output=True,
                text=True,
                stdin=subprocess.DEVNULL,
                timeout=300,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as e:
            why = f"record verdict did not run: {e}"
        else:
            if done.returncode:
                tail = (done.stderr or done.stdout).strip().splitlines()
                why = f"exit {done.returncode}: {tail[-1] if tail else 'no output'}"
    if not why:
        return
    line = f"{RECORD_BLOCKED} {why}"
    if report.is_file():
        with report.open("a") as out:
            out.write(f"\n{line}\n")
    raise Fail(line)


def copy_session_harnesses(sid: str, local: Path) -> None:
    """Copy a remote session's cached candidate record beside its brought-home report."""
    cached = session_harnesses_path(sid)
    if not cached.is_file():
        return
    dest = harnesses_of(local)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.is_symlink():
        dest.unlink()
    dest.write_text(cached.read_text())


def record_collected(og: Omnigent, sid: str, report: Path, pr: int, far: bool) -> None:
    """Record a collected verifier ``report`` on PR ``pr``, the one step ``run`` and ``wait`` share: a report on
    another host (``far``, a path there) is copied here first, as ``approvals.py verdict`` reads a local file."""
    local = bring_home(og, sid, report, keep=True) if far else report
    if far:
        copy_session_harnesses(sid, local)
    record_verdict(pr, local)


def is_manager(role: str | None) -> bool:
    """Whether a start is for a manager role: its role file declares ``manager``."""
    return declares(role_fields(role), "manager")


def refuse_orchestration_host(
    og: Omnigent, name: str, agy: bool, role: str | None, manager: bool = False
) -> None:
    """Refuse a verifier start, or a non-manager agy start, on an orchestration host (one whose Omnigent
    `capabilities` include `orchestration`). Any agy-capable worker host is allowed under its capacity guards. Only
    such a start reads the hosts, and one that can't read them fails."""
    if not (reviews(role) or (agy and not (manager or is_manager(role)))):
        return
    if name not in orchestration_hosts(host_records(og)):
        return
    if reviews(role):
        raise Fail(f"host {name} is the orchestration host: verifiers never start there")
    if agy and not (manager or is_manager(role)):
        raise Fail(
            f"host {name} is the orchestration host: only a manager role may start an agy session there"
        )


def local_offers_agy(og: Omnigent) -> bool:
    """Whether the local host can run `AGY_AGENT` (`antigravity-native-ui`) without `--host`:
    not a cloud VM, not an orchestration host (the `orchestration` capability on `/v1/hosts`), `AGY_AGENT`
    registered with `AGY_HARNESS`, and not marked unready in `/v1/hosts` `configured_harnesses`."""
    if os.environ.get("CLAUDE_CODE_REMOTE") == "true":
        return False
    try:
        if og.harness(AGY_AGENT) != AGY_HARNESS:
            return False
    except Fail:
        return False
    with contextlib.suppress(Fail):
        rows = og.call("GET", "/v1/hosts").get("hosts") or []
        for row in rows:
            if row.get("host_id") != og.host_id:
                continue
            if ORCHESTRATION in host_record(row)["capabilities"]:
                return False
            if isinstance(harnesses := row.get("configured_harnesses"), dict):
                return harnesses.get(AGY_HARNESS) is True
    return True


def cloud_agy_route(env: Mapping[str, str]) -> str:
    """Where an agy verifier pass runs, as cloud_verifier.py's `agy_route` decides it (the one check, loaded from the
    loop's skill installed beside this one): `same machine` or `host`. `host` too when that skill is not
    installed, since the VM then has no cloud pass to run."""
    folder = installed(LOOP)
    path = folder / "cloud_verifier.py" if folder else None
    if not path or not path.is_file():
        return "host"
    spec = importlib.util.spec_from_file_location(f"{__name__}_cloud_verifier", path)
    if not spec or not spec.loader:
        return "host"
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
    except (Exception, SystemExit):  # noqa: BLE001 - a verifier that won't load runs nothing
        sys.modules.pop(spec.name, None)
        return "host"
    return str(module.agy_route(env)[0])


def cloud_agy_pass(args: argparse.Namespace) -> str:
    """The one copy-pasteable line that runs the agy pass in this VM, in place of an Omnigent start."""
    brief = getattr(args, "brief", None)
    brief = brief if brief and Path(str(brief)).is_file() else "FILE"
    line = [
        "cloud_verifier.py",
        "verify",
        "--pr",
        str(getattr(args, "pr", None) or "N"),
        "--brief",
        str(brief),
    ]
    line += ["--harness", "agy"]
    for flag, value in (("--model", args.model), ("--effort", getattr(args, "effort", None))):
        if value:
            line += [flag, str(value)]
    return (
        "--harness agy in a cloud VM that holds the agy login runs in this VM, not through an Omnigent"
        f" session: run `{shlex.join(line)}` ({LOOP}'s cloud_verifier.py; its report goes to the usual path)"
    )


# the words a model id carries when it is below a verifier's floor: a light tier, or its lowest efforts
LOW_TIER = frozenset({"flash", "lite", "low", "minimal"})


def refuse_low_tier(model: str | None) -> None:
    """An `agy-cloud` verifier runs only a model the config or `--model` names, above the light tiers: the cloud
    agent's own default is nobody's choice, and a weak reviewer passes what a strong one finds."""
    if model and not LOW_TIER & set(re.split(r"[^a-z]+", model.lower())):
        return
    said = f"model {model} is below the verifier floor" if model else "no model is named"
    raise Fail(
        f"--harness agy-cloud: {said}: set a full-tier model at medium effort or higher on its"
        " `agents.verifier` entry, or pass --model"
    )


def cloud_verifier_gap(og: Omnigent, harness: str) -> str:
    """Why no online host can run the cloud verifier `harness` (`claude-cloud`, `agy-cloud`), so the next candidate
    takes the pass, else ''. A host list that can't be read, or a row listing no harnesses, leaves it to the start."""
    wanted = AGY_CLOUD_HARNESS if harness == "agy-cloud" else CLOUD_HARNESS
    try:
        if harness == "agy-cloud" and og.harness(HARNESS_AGENTS[harness]) != wanted:
            return f"no {HARNESS_AGENTS[harness]} agent on {wanted} is registered"
        rows = og.call("GET", "/v1/hosts").get("hosts") or []
    except Fail as e:
        return f"no {harness} cloud route: {e}" if harness == "agy-cloud" else ""
    for row in (r for r in rows if r.get("status") == "online"):
        found = row.get("configured_harnesses")
        if configures_cloud(row, wanted) is None:
            return ""
        state = found.get(wanted, False) if isinstance(found, dict) else wanted in found  # type: ignore[union-attr, operator]
        if state is not False and state not in UNREADY_HARNESS:
            return ""
    return f"no online host offers {wanted}" if rows else ""


def apply_verifier_harness(
    args: argparse.Namespace,
    harness: str,
    explicit: bool = False,
    mark_same_family: bool = True,
    model: str | None = None,
    pool: CloudPool | None = None,
) -> None:
    """Point a verifier start at the agent of its candidate `harness`, the one switch: `codex` runs Codex, `agy` agy
    (bypass mode, which agy needs to run unattended), `agy-cloud` agy in a cloud VM (no host login or `--host`, on a
    model at or above the floor, refuse_low_tier) and `claude` or `claude-cloud` a fresh Claude session of any
    model, the author's own included, marked same-family unless --author names another family (or `mark_same_family`
    is off: a positional claude agent, where --same-family stays the caller's): a fresh session given only the code and
    the spec is what makes a verifier independent. Refused where the harness can't run, naming the fix, since a
    verifier started wrong costs a pass. An `explicit` agy start (`--harness agy`) needs --host. agy's quota is read
    for the model that runs: --model, else the candidate's `model`."""
    if harness == "agy":
        if os.environ.get("CLAUDE_CODE_REMOTE") == "true":
            if cloud_agy_route(os.environ) != "same machine":
                raise Fail(
                    "--harness agy cannot start from a cloud VM without an agy login: it has no Omnigent"
                    " server route to drive agy. Opt the environment in to agy proxy auth (`agy_proxy_auth: true` in"
                    " .claude/claude-cloud-environment.json, #4655) to run cloud_verifier.py's agy pass in this VM,"
                    " or have the coordinator start the verifier on a host"
                    " with an Omnigent server route (--harness agy --host <name>); use"
                    " --harness claude only if it says agy can't run (#2572)"
                )
            # the login is here: the pass runs in this VM, not through an Omnigent session
            raise Fail(cloud_agy_pass(args))
        runs = args.model or model
        if (until := agy_quota_until(time.time(), agy_model_group(runs))) is not None:
            raise Fail(
                "--harness agy: Antigravity's quota is out until"
                f" {datetime.fromtimestamp(until, timezone.utc):%Y-%m-%d %H:%MZ} (a recorded banner); start the"
                " verifier on Codex (--harness codex) until then"
            )
        if not args.host and explicit:
            raise Fail("--harness agy runs agy on a host that has it logged in: pass --host")
        args.agent = AGY_AGENT
        args.permission_mode = args.permission_mode or BYPASS
        return
    if harness == "agy-cloud":
        runs = args.model or model
        refuse_low_tier(runs)
        if (until := agy_quota_until(time.time(), agy_model_group(runs))) is not None:
            raise Fail(
                "--harness agy-cloud: Antigravity's quota is out until"
                f" {datetime.fromtimestamp(until, timezone.utc):%Y-%m-%d %H:%MZ} (a recorded banner)"
            )
    if harness == "codex":
        if harness_for(args.agent) != "codex":
            args.agent = "codex"
        return
    agent_name = pool.agent if pool is not None else HARNESS_AGENTS.get(harness, harness)
    args.agent = alias(agent_name)
    if (
        mark_same_family
    ):  # a positional claude agent leaves --same-family to the caller, its break glass
        family = author_family(getattr(args, "author", None))
        own = (
            pool_family(pool, args.model or model)
            if pool is not None
            else harness_family(harness, args.model or model)
        )
        args.same_family = args.same_family or family in ("", own)


VERIFIER_WORDS = re.compile(r"\bverif(?:y|ier|iers|ication)\b", re.IGNORECASE)


def verifier_without_role(args: argparse.Namespace) -> bool:
    """Whether a start that is not a verifier's role reads as one: it names a PR and a verifier by ``--same-family`` or
    by its title or report name. A fallback started so posts a plain PR comment in no format the gatekeeper reads
    (#2573)."""
    return bool(
        args.pr
        and (
            getattr(args, "same_family", False)
            or VERIFIER_WORDS.search(args.title)
            or VERIFIER_WORDS.search(args.report.stem)
        )
    )


# a PR named in a title or a report's file name: `PR #12`, `pr-12-v1`, `PR owner/repo#12`
PR_NAMED = re.compile(r"(?<![a-z])pr[\s_-]*(?:[\w.-]+/[\w.-]+)?#?(\d+)(?!\d)", re.IGNORECASE)
# a brief that asks for a review of a PR (`Review PR #12 as the verifier`, a PR's link). A brief that only mentions one
# (`background: PR #12`) reviews something else, so the verb must come first in the same clause
PR_REVIEW_ASKED = re.compile(
    r"\b(?:re-?)?(?:review|verif)\w*\b[^\n.;:]{0,40}?"
    r"(?:https?://\S+/pull/|(?<![a-z])pr[\s_-]*(?:[\w.-]+/[\w.-]+)?#?)(\d+)",
    re.IGNORECASE,
)


def verifier_pr_unnamed(title: str, report: Path, brief: str) -> str:
    """The number of the PR a verifier's start is about when its title, its report's name or its brief names one, else
    empty: such a start without ``--pr`` is refused, since its session would carry no ``PR_LABEL`` and nothing could
    tell when its PR merged or closed (#5343). A verifier of something else (a spec, a local diff) names none."""
    for pattern, text in (
        (PR_NAMED, title),
        (PR_NAMED, report.stem),
        (PR_REVIEW_ASKED, brief),
    ):
        if m := pattern.search(text):
            return m[1]
    return ""


def reviews(role: str | None) -> bool:
    """Whether ``role`` is a reviewing role file (frontmatter ``reviews``): only that one reviews a PR,
    so only it takes ``--pr`` as the PR it reviews and may start on a clone other sessions hold."""
    return (
        bool(role)
        and Path(str(role)).suffix == ".md"
        and declares(role_fields(str(role)), "reviews")
    )


def report_pr(role: str | None, cloud: bool, pr: int | None) -> int | None:
    """The PR a child reports on, if any: a verifier's --pr names the PR it reviews, so one on a host
    writes its report file instead; only a cloud one, with no file the host can read, reports on it."""
    return None if reviews(role) and not cloud else pr


def file_unlink(og: Omnigent, sid: str, path: Path, far: bool) -> None:
    """Remove ``path`` on ``sid``'s host (``far``: another one), if it is there."""
    if not far:
        path.unlink(missing_ok=True)
        return
    try:
        og.filesystem(sid, str(path), "DELETE")
    except Gone as e:
        # a 404 is a missing file only if a read of the file agrees, since a host without the
        # route answers 404 too; the file itself, not its folder's listing, which pages
        try:
            og.read_file(sid, str(path))
        except Gone:
            return
        raise Undeleted(f"{path} was not deleted on the session's host: {e}") from e


def creators(row: dict) -> set[str]:
    """The sessions a session record or listing row names as its creator, wherever it names one."""
    labels = row.get("labels") or {}
    named = (
        row.get("created_by_session_id"),
        labels.get(OMNIGENT_CREATOR_LABEL),
        labels.get(CREATOR_LABEL),
    )
    return {str(n) for n in named if n}


def still_start(text: str) -> int:
    """Where a turn's own ``STILL WORKING`` starts, or -1: the phrase opening a line, outside a code fence, so one
    quoted in backticks, a ``>`` quote or a sentence is no state of the lead's (#2629). Every reader of the
    phrase goes through here."""
    masked = FENCE.sub(lambda m: re.sub(r"[^\n]", " ", m.group(0)), text)
    m = STILL_LINE.search(masked)
    return m.start(1) if m else -1


def ending_of(text: str) -> str | None:
    """The ending a message names: ``USER NEEDED`` when any line opens with it, since an ask
    after a ``DONE`` line still needs its answer; else the first line that opens with an ending word, so a
    ``DONE`` section after a ``STILL WORKING`` block leaves the turn still working: ``None``, as for any ``STILL
    WORKING`` message, which is no ending."""
    endings = [m.group(1) for m in STILL_OR_ENDING.finditer(text)]
    if "USER NEEDED" in endings:
        return "USER NEEDED"
    first = next(iter(endings), None)
    return None if first == "STILL WORKING" else first


COS_DECISIONS = "## Chief of staff decisions"


def add_standing(path: Path, text: str) -> None:
    """Add ``text`` as a bullet to the ``## Chief of staff decisions`` section of ``path``, created
    with the file when absent. It is never the ``## Standing decisions`` section, the owner's
    only, which the chief of staff treats as their authority; leads read both."""
    bullet = "- " + " ".join(text.split())
    try:
        old = path.read_text() if path.exists() else ""
        m = re.search(rf"^{COS_DECISIONS}\b.*?\n(.*?)(?=^## |\Z)", old, re.MULTILINE | re.DOTALL)
        if m:
            body = m.group(1).rstrip("\n")
            new = old[: m.start(1)] + (body + "\n" if body else "") + bullet + "\n\n"
            new += old[m.end(1) :].lstrip("\n")
        else:
            new = (
                old.rstrip("\n") + "\n\n" if old.strip() else ""
            ) + f"{COS_DECISIONS}\n{bullet}\n"
        path.write_text(new)
    except OSError as e:
        raise Fail(f"{path}: {reason(e)}") from e


def reason(e: Exception) -> str:
    return str(e) if isinstance(e, Fail) else f"{type(e).__name__}: {e}"


def text_or_file(arg: str) -> tuple[str, Path | None]:
    """A brief or message argument: the file it names, read, and that file; else the text itself
    and None, when it reads as text (it holds whitespace, or is too long for a file name). One word
    naming no file (nothing there, a directory, a path through a file) is a usage error (exit 2),
    since it is most likely a mistyped path; a file that exists but can't be read exits 1."""
    try:
        return Path(arg).read_text(), Path(arg)
    except OSError as e:
        no_file = isinstance(e, (FileNotFoundError, IsADirectoryError, NotADirectoryError))
        if e.errno == errno.ENAMETOOLONG or (no_file and re.search(r"\s", arg)):
            return arg, None
        error = Fail(
            f"{arg}: no such file; pass a file or the text itself"
            if no_file
            else f"{arg}: {reason(e)}"
        )
        error.code = 2 if no_file else 1
        raise error from e


def keeps(args: argparse.Namespace, verifier: bool) -> bool:
    """Whether ``run`` or ``wait`` leaves the session open once it returns: ``--keep``, or a worker
    started with ``--pr`` unless ``--no-keep`` (a verifier ends with its verdict)."""
    return bool(args.keep or (args.pr and not verifier and not args.no_keep))


def pack_behind(script: Path | str) -> str | None:
    """One line, or None: how many commits its upstream's last fetched tip holds that the checkout lacks and that
    changed ``script``, counted since the merge base, so a local commit to it, or upstream changes elsewhere, say
    nothing. Never fetches, so it stays fast and offline-safe; a checkout with no upstream,
    one not behind, or one whose script is unchanged upstream is None. A short copy of this lives in
    the loop's approvals.py (`pack_behind`), since skills install separately and neither may import
    the other: change both together."""
    here = Path(script).resolve()

    def ask(*args: str) -> str | None:
        try:  # a probe that fails for any reason says nothing, since it must never stop a command
            done = subprocess.run(
                ["git", "-C", str(here.parent), *args], capture_output=True, text=True, check=False
            )
        except Exception:  # noqa: BLE001
            return None
        return done.stdout.strip() if done.returncode == 0 else None

    behind = ask("rev-list", "--count", "HEAD..@{upstream}", "--", str(here))
    if behind is None or int(behind) == 0:
        return None
    return (
        f"{here.name}: this checkout is behind its upstream, where {behind} commit(s) changed this script: "
        "run `git pull`"
    )


SSH_CHECK = 75  # EX_TEMPFAIL: the host's SSH check asks the owner to approve; post the card, rerun
SSH_LOGIN = re.compile(r"To authenticate, visit:\s*(\S+)")


def ssh_step(host: str, why: str, command: list[str], server: str = "") -> int:
    """Run ``command`` on ``host`` over ``ssh -o BatchMode=yes``, its output and exit code passed
    through. When ssh prints the SSH check's ``To authenticate, visit:`` line, stop it (it hangs
    there, BatchMode or not) and print the question card text for the owner, naming who asks,
    the host, the command, why and the login link; exit ``SSH_CHECK``."""
    # ssh hands the remote shell one string: one word is a shell command as written, several are argv
    remote = command[0] if len(command) == 1 else shlex.join(command)
    proc = subprocess.Popen(
        ["ssh", "-o", "BatchMode=yes", host, remote],
        stderr=subprocess.PIPE,
        text=True,
    )
    link = None
    for line in proc.stderr:  # the banner is ssh's stderr; stdout passes through untouched
        sys.stderr.write(line)
        if m := SSH_LOGIN.search(line):
            link = m.group(1)
            proc.terminate()
            break
    code = proc.wait()
    if link is None:
        return code
    sid = own_id()
    try:  # outside a session, or no server: the id alone
        title = (Omnigent(server).info(sid).get("title") or "") if sid else ""
    except (Fail, OSError):
        title = ""
    who = " ".join(x for x in (title, f"({sid})" if sid else "", harness_signature()) if x)
    print(
        f"SSH check on {host}: approve this connection?\n\n"
        f"- Asking: {who or 'an agent outside Omnigent'}\n"
        f"- Host: {host}\n"
        f"- Command: {remote}\n"
        f"- Why: {why}\n"
        f"- Approve at: {link}\n\n"
        "Options: Done (approved; the agent runs it again)"
    )
    return SSH_CHECK


def main(argv: list[str] | None = None) -> int:
    """Run one command; with ``--notify`` on run, send or wait, tell ``$LOOP_NOTIFY`` how it ended."""
    ended: dict[str, str] = {}
    try:
        code = command(argv, ended)
    except BaseException as e:
        # an uncaught exception is an ending too: exit 1, as Python gives, and its first line
        if "report" in ended:
            ended.setdefault("failure", (str(e).splitlines() or [type(e).__name__])[0])
            tell(ended, f"exit {1 if isinstance(e, Exception) else 130}: {ended['failure']}", False)
        raise
    if "report" in ended:
        # the report is in (exit 0) or a question is (exit 3): the child's turn ended either way
        turn_end = code == ASKED or (code == 0 and "failure" not in ended)
        tell(ended, f"exit {code}: {ended.get('failure') or ended['report']}", turn_end)
    return code


def tell(ended: dict[str, str], text: str, turn_end: bool) -> None:
    """``notify``, unless this ending is the child's own turn end and Omnigent already wakes this
    session for the child (``cover``): a second line would start a second turn. Any other ending (a
    timeout, an undelivered send, a crash) is no turn end, so Omnigent says nothing of it."""
    if turn_end and ended.get("covered"):
        print(
            f"not telling $LOOP_NOTIFY: Omnigent tells this session when {ended['covered']} ends",
            file=sys.stderr,
        )
        return
    notify(text)


def cover(og: Omnigent, sid: str, ended: dict[str, str]) -> None:
    """Mark ``sid`` covered in ``ended`` when Omnigent tells this very session (the one
    ``$LOOP_NOTIFY`` names) when the child's turn ends: it is the child's parent, or subscribes to
    it. A failed lookup marks nothing, so the line is sent."""
    if "report" not in ended or not (me := own_id()):
        return
    try:
        if og.info(sid).get("parent_session_id") == me or any(
            str(s.get("session_id")) == sid
            for s in og.call("GET", f"/v1/sessions/{me}/subscriptions").get("data", [])
        ):
            ended["covered"] = sid
    except Fail:
        pass


EXPIRES_HELP = (
    f"minutes the message stays deliverable (default {EXPIRES_MINUTES}; 0 = never): a message queued"
    " behind a busy turn is dropped once it expires, and never lands out of context after its sender is gone"
)


def parser() -> argparse.ArgumentParser:
    """The command line, apart from ``command`` so a test that runs many commands builds it once (#5156)."""
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument(
        "--server",
        default="",
        help="Omnigent server URL to act on; default: this session's ($RUNNER_SERVER_URL), else the one login",
    )
    ap.add_argument(
        "--roles-file",
        type=Path,
        default=None,
        help="Path to file-based role routing directory (roles.json / roles.yml) for role:<name> resolution",
    )
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("run", "start"):
        p = sub.add_parser(
            name,
            description="start a child and wait for its report in one process; a lead (--top-level)"
            " uses start, then watch"
            if name == "run"
            else "start a child, or a lead with --top-level, and return once its brief landed",
        )
        p.add_argument(
            "agent",
            help="claude, codex, the name or id of any registered agent (your own included), or auto: the agent"
            " the loop config's agents.<role>.harness runs",
        )
        p.add_argument("title")
        p.add_argument("brief", help="the task specifics: a file, or the text itself")
        p.add_argument("report", type=Path)
        p.add_argument(
            "--role",
            help="worker/verifier role file the child reads first, or lead|worker|verifier for the pack's own",
        )
        p.add_argument("--confirm-seconds", type=float, default=START_CONFIRM_SECONDS)
        if (
            name == "run"
        ):  # claude-cloud-run's own: the checkout whose `harnesses:` must allow the start too
            p.add_argument("--calling-checkout", default="", help=argparse.SUPPRESS)
        p.add_argument(
            "--model",
            help="model id (default: the loop config's, else the harness default)",
        )
        p.add_argument(
            "--allow-older-model",
            action="store_true",
            help="run --model although the host lists a newer generation of its family",
        )
        p.add_argument(
            "--effort",
            help="reasoning effort, as the harness names its levels (claude: low, medium, high, xhigh, max)"
            " (default: the loop config's, else the harness default)",
        )
        p.add_argument(
            "--permission-mode",
            help="a claude session's mode, as claude --permission-mode takes it (default: $OMNIGENT_PERMISSION_MODE,"
            " else the harness default); claude-cloud takes auto or bypassPermissions from this flag, else from"
            " $OMNIGENT_PERMISSION_MODE when that is one of them, else from its starter (bypassPermissions stays,"
            " any other named mode gives auto; none named: the host's agent default), codex takes bypassPermissions (its default) or"
            " default (codex's own stance)",
        )
        p.add_argument(
            "--author",
            choices=AGENTS,
            help="model family that wrote the diff; a verifier of the same family needs --same-family; without --role"
            " the child takes the verifier role",
        )
        p.add_argument(
            "--author-model",
            help="the model that wrote the diff; not checked, since a verifier may run any --model",
        )
        p.add_argument(
            "--same-family",
            action="store_true",
            help="verify with the author's own family when the other is unavailable; the PR body says so",
        )
        p.add_argument(
            "--self-worktree",
            action="store_true",
            help="a verifier starts in the workspace as it is (a remote --host does so always): its brief tells it"
            " to make a detached worktree at `Reviewed head:` and verify there, so no pre-made worktree is needed",
        )
        p.add_argument(
            "--top-level",
            action="store_true",
            help="start a lead: no parent session, under the lead preamble (start only)",
        )
        p.add_argument(
            "--workspace",
            type=Path,
            help="the child's workspace (default: this directory); the report must be inside it",
        )
        p.add_argument(
            "--cloud-env",
            "--env",
            dest="cloud_env",
            default="",
            metavar="ID|NAME",
            help="a claude-cloud start's environment: an id (env_...), or a name on this host's claude login;"
            " default the loop config's cloud.envs.<owner/repo> or cloud.env;"
            " a checkout that names none is refused (#3751)",
        )
        p.add_argument(
            "--harness",
            help="the harness or configured cloud pool to run, beating the positional agent and the loop config's"
            " agents.<role>.harness; a verifier's runs only that candidate of agents.verifier (its own model and effort), no fallback",
        )
        p.add_argument(
            "--setup",
            metavar="FILE",
            help="a loop config setup file in place of ~/.agents/loop.yml",
        )
        p.add_argument(
            "--remote-url",
            default="",
            metavar="URL",
            help="a claude-cloud start's repository to clone; default the workspace's forge remote",
        )
        p.add_argument(
            "--cloud-ref",
            "--ref",
            default="",
            metavar="REF",
            help="a claude-cloud start's branch or ref; default the workspace's current branch",
        )
        p.add_argument(
            "--one-command", action="store_true", help=argparse.SUPPRESS
        )  # claude-cloud-run's own
        p.add_argument(
            "--needs-mb",
            type=whole_mb,
            metavar="MB",
            help="the memory this start needs free on its host, in place of the default (a local agent 1536, a cloud"
            " start 250)",
        )
        p.add_argument(
            "--needs",
            nargs="+",
            action="append",
            metavar="TAG",
            help="capabilities (`<namespace>:<name>` or a plain name, comma- or space-separated) the session needs of"
            " its host or cloud route, in place of the policy's `land.needs`: it is placed on a host whose Omnigent"
            " capabilities offer them, as a lead in a repo whose policy sets `land.needs` is, and refused before any"
            " session exists where none does",
        )
        p.add_argument(
            "--host",
            help="with --top-level, the Omnigent host (name or id) to start the lead, the --pr"
            " cloud worker, or a verifier on (any host, whatever its placement); without"
            " it, the host a cloud agent's run starts on (claude-cloud-run's bridge host)",
        )
        p.add_argument(
            "--file",
            type=Path,
            action="append",
            default=[],
            help="with --host on another host, a local file (a proof log, the previous report)"
            " written beside the report there before the brief",
        )
        p.add_argument(
            "--direct",
            action="store_true",
            help="with --top-level, a lead the owner drives in its own session: it may prompt, and its turn"
            " ends are not subscribed to this session",
        )
        p.add_argument(
            "--no-subscribe",
            action="store_true",
            help="do not subscribe this session to the new one's turn ends and prompts",
        )
        p.add_argument(
            "--mcp-registry-service",
            action="append",
            default=[],
            metavar="NAME",
            help="registered MCP gateway service to attach to the session (repeatable;"
            " also reads comma-separated $OMNIGENT_MCP_REGISTRY_SERVICES)",
        )
    p = sub.add_parser("send")
    p.add_argument("session")
    p.add_argument("brief", help="the answer or follow-up: a file, or the text itself")
    p.add_argument("report", type=Path)
    p.add_argument(
        "--unarchive",
        action="store_true",
        help="unarchive an archived session first; without it an archived one exits 4",
    )
    p.add_argument(
        "--wait",
        action="store_true",
        help="after delivering, wait for the report as `run` does (the default is to return once"
        " the message is accepted: delivery line, exit 0); --notify and --verdict imply it",
    )
    p.add_argument("--confirm-seconds", type=float, default=60.0)
    p.add_argument(
        "--expires", type=float, default=EXPIRES_MINUTES, metavar="MINUTES", help=EXPIRES_HELP
    )
    p.add_argument(
        "--delivery",
        choices=("steer", "queue_on_idle"),
        default=None,
        help="delivery mode for the message event (default: server default)",
    )
    p = sub.add_parser("relay")
    p.add_argument("session")
    p.add_argument("message", help="the message, a file or the text itself; it owes no report")
    p.add_argument(
        "--from",
        dest="source",
        default="",
        metavar="NAME",
        help="a notice from NAME (a task, an agent), not the owner's words: it says so in its first"
        " line and never answers an open question",
    )
    p.add_argument(
        "--answer",
        action="store_true",
        help="give the message as the answer to the session's open question; without it, a"
        " session waiting on a question holds the message behind it (exit 5); one held only"
        " by the session's running step exits 0 with the queued line",
    )
    p.add_argument(
        "--unarchive",
        action="store_true",
        help="unarchive an archived session first, so it resumes with its history; without it,"
        " an archived session exits 4",
    )
    p.add_argument("--confirm-seconds", type=float, default=60.0)
    p.add_argument(
        "--expires", type=float, default=EXPIRES_MINUTES, metavar="MINUTES", help=EXPIRES_HELP
    )
    p.add_argument(
        "--delivery",
        choices=("steer", "queue_on_idle"),
        default=None,
        help="delivery mode for the message event (default: server default)",
    )
    p.add_argument(
        "--roles-file",
        type=Path,
        default=argparse.SUPPRESS,
        help="Path to file-based role routing directory (roles.json / roles.yml)",
    )
    p = sub.add_parser(
        "resolve-role",
        description="resolve a role:<name> routing target via Omnigent alias or file-based role directory",
    )
    p.add_argument("target", help="role:<name> target (or raw session id)")
    p.add_argument(
        "--roles-file",
        type=Path,
        default=argparse.SUPPRESS,
        help="Path to file-based role routing directory (roles.json / roles.yml)",
    )
    p.add_argument(
        "--standalone",
        action="store_true",
        help="resolve strictly from the file-based role directory without querying Omnigent",
    )
    p = sub.add_parser("broadcast", description="relay one message file to many sessions at once")
    p.add_argument("message", help="the message, a file or the text itself; it owes no report")
    p.add_argument(
        "--leads",
        action="store_true",
        help="send to each of the caller's live top-level sessions labelled omni.role=lead",
    )
    p.add_argument(
        "--active-hours",
        type=float,
        metavar="N",
        help="also send to every top-level session updated within N hours",
    )
    p.add_argument("--include", action="append", default=[], metavar="ID", help="add a session")
    p.add_argument("--exclude", action="append", default=[], metavar="ID", help="drop a session")
    p.add_argument(
        "--project", action="append", default=[], metavar="NAME", help="only this project"
    )
    p.add_argument("--host", action="append", default=[], metavar="NAME", help="only this host")
    p.add_argument("--dry-run", action="store_true", help="list the targets, send nothing")
    how = p.add_mutually_exclusive_group()
    how.add_argument(
        "--stop",
        action="store_true",
        help="a stop order: post it to the sessions now (default: only add it to --decisions)",
    )
    how.add_argument(
        "--decisions",
        type=Path,
        metavar="FILE",
        help="the file a message without --stop is added to, under Chief of staff decisions",
    )
    p.add_argument("--confirm-seconds", type=float, default=60.0)
    p = sub.add_parser(
        "launch-dir",
        description="make a directory cloud sessions launch from, with no files checked out",
    )
    p.add_argument("remote")
    p.add_argument("branch")
    p.add_argument(
        "env",
        nargs="?",
        help="the claude.ai environment id to pin; default: the one the loop config's cloud.env"
        " names, else the main checkout's pin, else the repository's (never Default), on this host's claude login",
    )
    p.add_argument("path", type=Path)
    p.add_argument(
        "--trust", action="store_true", help="also write the folder-trust entry (the user's call)"
    )
    p.add_argument(
        "--clone", action="store_true", help="clone even inside a checkout of the repository"
    )
    p = sub.add_parser(
        "claude-cloud-run",
        description="run one shell command in a Claude cloud session on the checkout's HEAD and exit"
        f" with its code ({CLOUD_RUN_FAILED} when the cloud route itself fails)",
    )
    p.add_argument(
        "--needs-mb",
        type=whole_mb,
        metavar="MB",
        help="the memory the cloud start needs free on this host (default 250)",
    )
    p.add_argument(
        "--checkout",
        type=Path,
        default=Path("."),
        help="the checkout whose HEAD runs (default: this directory); its branch must be pushed",
    )
    p.add_argument(
        "--pr",
        type=int,
        default=0,
        help="on a detached HEAD, run on this PR's head branch (default: the one remote branch containing HEAD)",
    )
    p.add_argument(
        "--model",
        help="model id (default: the loop config's agents.helper.model, else the harness's own)",
    )
    p.add_argument(
        "--cloud-env",
        "--env",
        dest="cloud_env",
        default="",
        metavar="ID|NAME",
        help="the environment (default: the loop config's cloud.envs.<owner/repo> or cloud.env)",
    )
    p.add_argument(
        "--setup", metavar="FILE", help="a loop config setup file in place of ~/.agents/loop.yml"
    )
    p.add_argument(
        "--effort", help="reasoning effort (default: the loop config's agents.helper.effort)"
    )
    p.add_argument("run", nargs=argparse.REMAINDER, metavar="-- COMMAND")
    p = sub.add_parser(
        "claude-cloud-env",
        aliases=["cloud-env"],
        description="make the project's claude.ai environment, or bring it up to date, from the"
        " checkout's committed .agents/scripts/cloud-setup.sh (or the loop config's cloud.setup_script)"
        " and .claude/claude-cloud-environment.json: `claude_cloud.py setup` without"
        " its secrets and proof steps",
    )
    p.add_argument("checkout", type=Path)
    p = sub.add_parser(
        "capacity", description="exit 0 when this host, or --host, has room for another session"
    )
    p.add_argument(
        "--host", metavar="NAME|ID", help="judge that host, read through a session there"
    )
    p.add_argument(
        "--cloud",
        action="store_true",
        help="judge a claude-cloud start: memory alone, against what a cloud start needs",
    )
    p = sub.add_parser(
        "gate-host",
        description="print where a gate goes with the loop config's `placement: auto`: `PICK <host> here|far` for the"
        " host automatic placement may pick (online, not `placement: manual`, no `orchestration` capability, offering"
        " every need) with a free gate slot and the lowest load, else `STAY <why>` (any other placement, or no host"
        " fits: the gate stays where it started)",
    )
    p.add_argument(
        "--exclude",
        action="append",
        default=[],
        metavar="HOST",
        help="a host never to choose (name or id)",
    )
    p.add_argument(
        "--needs",
        nargs="+",
        action="append",
        metavar="CAPABILITY",
        help="capabilities the gate's host must offer, in place of the policy's `land.needs`",
    )
    p = sub.add_parser(
        "hosts",
        description="print Omnigent's hosts with their generic metadata (`name`, `host_id`, `status`,"
        " `capabilities`, `placement`, `max_load`), one line each; exit 1 when the server can't be read",
    )
    p.add_argument(
        "--json", action="store_true", help='print {"hosts": [...]} instead, one object a host'
    )
    p = sub.add_parser(
        "host-rows",
        description='print the Omnigent host rows, checked, as {"hosts": [...]} (null when standalone): the file'
        " LOOP_HOSTS_JSON names, else GET /v1/hosts where OMNIGENT_SERVER is set or ~/.omnigent/config.yaml exists;"
        " exit 1 naming where when they can't be read or a row is off its form",
    )
    p = sub.add_parser(
        "match-hosts",
        description="read-only: print the environments whose capabilities hold every need, one name a line (--json:"
        " {repo, needs, matches}): with Omnigent (host-rows) its online hosts that are neither `placement: manual`"
        " nor orchestration hosts, else this host as ~/.agents/loop.local.yml's `host:` says, then the built-in"
        " claude-cloud route. Needs are --needs capabilities, else the repo policy's `land.needs`. Exit 0 when at"
        " least one matches, 1 when none does or the policy, a capability, the host file or the host rows are"
        " invalid",
    )
    p.add_argument("--repo", metavar="OWNER/REPO")
    p.add_argument("--needs", nargs="+", action="append", metavar="TAG")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser(
        "place-gate",
        description="run a gate command on the Omnigent host with a free gate slot and the lowest load (gate-host,"
        " then gate-run there), else here; one line says where, or why it stays here; exit with its code",
    )
    p.add_argument("run", nargs=argparse.REMAINDER, metavar="-- COMMAND")
    p = sub.add_parser(
        "gate-run",
        description="run one gate command on --host, in --checkout's path there; exit with its code",
    )
    p.add_argument("--host", required=True)
    p.add_argument("--checkout", type=Path, default=Path("."))
    p.add_argument("run", nargs=argparse.REMAINDER, metavar="-- COMMAND")
    sub.add_parser(
        "signature", description="print <harness>/<model>/<effort> of the session this runs in"
    )
    p = sub.add_parser(
        "pool-cooldown",
        description="the cloud pools cooling down on a spent daily quota: show them, or clear one (or all) so starts"
        " pick it again",
    )
    p.add_argument("action", choices=["show", "clear"])
    p.add_argument("pool", nargs="?", help="the pool to clear; every cooling one when left out")
    p = sub.add_parser(
        "agy-quota",
        description="the recorded Antigravity quota-out, kept per model group (gemini, partner): show it, or clear it"
        " after a plan upgrade so a gemini start is no longer refused",
    )
    p.add_argument("action", choices=["show", "clear"])
    p = sub.add_parser(
        "brief",
        description="print, reading no server, the body of the first message start would send a"
        " child: its preamble and the brief, without the signature, lock and title lines start adds"
        " once the session exists. A cloud lead passes it as sys_session_create's message",
    )
    p.add_argument("brief", help="the task specifics: a file, or the text itself")
    p.add_argument("report", type=Path)
    p.add_argument("--role", help="worker/verifier role file, inlined for a cloud child")
    p.add_argument("--cloud", action="store_true", help="the child runs in a Claude cloud VM")
    p.add_argument("--top-level", action="store_true")
    p.add_argument("--pr", type=int)
    p.add_argument(
        "--remote",
        action="store_true",
        help="the child runs on another host (start's --host): REPORT is that host's path, kept as given",
    )
    p = sub.add_parser(
        "owner-said",
        description="exit 0 when the owner typed QUOTE in SESSION, printing the citation",
    )
    p.add_argument("session")
    p.add_argument("quote", help="the owner's words verbatim, a file or the text itself")
    p = sub.add_parser(
        "withdraw",
        description="cancel a session's open question cards (or one, by id): whoever settles a card's question"
        " withdraws it, so the owner never answers a moot card",
    )
    p.add_argument("session")
    p.add_argument(
        "card", nargs="?", default="", help="the card's question id; default: every open card"
    )
    p = sub.add_parser("approve")
    p.add_argument("session")
    p.add_argument("--decline", action="store_true", help="decline instead of accept")
    p = sub.add_parser(
        "own-pr",
        description="add a PR (owner/name#N) to this session's `omni.pr` label list, so the merge queue's"
        " dequeue of it reaches this lead: what `land` and a takeover write",
    )
    p.add_argument("pr", nargs="+", help="owner/name#N, each")
    p.add_argument("--session", default="", help="the session to label; default: this one")
    p = sub.add_parser("status")
    p.add_argument("sessions", nargs="+")
    p = sub.add_parser(
        "usage",
        description="tokens and cost of the session tree this runs in and of each session named,"
        " and the PR body's Tokens spent: line",
    )
    p.add_argument(
        "sessions", nargs="*", help="top-level sessions to add, such as a verifier on another host"
    )
    p = sub.add_parser("report", description="print a file of a session's workspace or host")
    p.add_argument("session")
    p.add_argument("path", help="the file: absolute on the session's host, else in its workspace")
    p = sub.add_parser("watch")
    p.add_argument("sessions", nargs="*")
    p.add_argument("--children", metavar="PARENT", help="also watch this session's sub-agents")
    p = sub.add_parser("reap")
    p.add_argument("sessions", nargs="*")
    p.add_argument("--children", metavar="PARENT", help="also reap this session's sub-agents")
    p.add_argument(
        "--force",
        action="store_true",
        help="also stop and finish a session that is running but stuck (no item past OMNIGENT_STUCK_SECONDS); a running worker or verifier on a PR named here is stopped and finished whether stuck or not, its open PR included",
    )
    p.add_argument(
        "--merged",
        action="store_true",
        help="also finish every kept --pr worker whose PR is merged or closed",
    )
    p.add_argument(
        "--pr", type=pr_ref, help="with --merged, only the workers of this PR (N or owner/repo#N)"
    )
    p = sub.add_parser(
        "sweep",
        description="archive the sessions idle over a day that no keep rule holds; print the owner card for those the owner talked to",
    )
    p.add_argument("--idle-hours", type=float, default=SWEEP_IDLE_SECONDS / 3600)
    p.add_argument("--keep-file", type=Path, help="the keep list: a session id or title per line")
    p.add_argument(
        "--dry-run", action="store_true", help="say what would be archived, archive nothing"
    )
    p = sub.add_parser("wait")
    p.add_argument("session")
    p.add_argument("report", type=Path)
    p = sub.add_parser(
        "wait-until",
        description=f"run CMD until it exits 0 (exit 0), or exit {LIMIT} once --limit passes",
    )
    p.add_argument(
        "--every", type=float, required=True, help=f"seconds between runs, at most {EVERY_MAX:.0f}"
    )
    p.add_argument("--limit", type=float, required=True, help="seconds before giving up")
    p.add_argument("until", nargs=argparse.REMAINDER, metavar="-- CMD")
    p = sub.add_parser(
        "ssh",
        description="run a host step over ssh -o BatchMode=yes; on the host's SSH check, print the"
        f" owner's question card and exit {SSH_CHECK}",
    )
    p.add_argument("host")
    p.add_argument(
        "--why", required=True, help="the step's purpose, shown to the owner on the card"
    )
    p.add_argument(
        "command",
        nargs="+",
        help="after --: the command to run on the host; one word is a shell command as written, several are argv",
    )
    p = sub.add_parser(
        "wait-for",
        description="block on a run's log or pid, or a PR condition, up to --budget; print only the outcome",
    )
    p.add_argument(
        "--log",
        type=Path,
        help="a run's log, ended by a `loop-exit <pid> <n>` line (with --pid, after its `run <pid>` line)",
    )
    p.add_argument("--pid", help="a run's pid, or the file holding it")
    p.add_argument("--pr", type=int, help="a PR, waited on until --until holds")
    p.add_argument(
        "--until", choices=("checks", "merged", "closed", "gate", "verdict"), default="checks"
    )
    p.add_argument(
        "--since",
        help="an ISO time: with --until gate|verdict, a signal older than it is ignored (a restarted run's start)",
    )
    p.add_argument(
        "--budget",
        type=float,
        default=WAIT_FOR_BUDGET,
        help=f"seconds before `still running`, exit {LIMIT}: the run's expected length for a background call, so it wakes once (default {WAIT_FOR_BUDGET:.0f}, a foreground call)",
    )
    p.add_argument(
        "--stall",
        type=float,
        default=None,
        help=f"with --log and --pid: kill a live run whose log is silent this many seconds, exit 1; 0 is off (default {WAIT_FOR_STALL:.0f}; a gate run, whose log shows the gate lock, the policy's timeouts.run)",
    )
    p.add_argument(
        "--notify",
        action="store_true",
        help="once it ends, run $LOOP_NOTIFY <outcome> (unset: nothing)",
    )

    class OnePr(argparse.Action):
        """Refuse a second --pr on one command (#947): argparse's default store drops the first silently."""

        def __call__(
            self,
            parser: argparse.ArgumentParser,
            namespace: argparse.Namespace,
            values: Any,
            option_string: str | None = None,
        ) -> None:
            first = getattr(namespace, self.dest, None)
            if first is not None:
                parser.error(
                    f"one {option_string} per session: got {first} and {values};"
                    " start one cloud worker per extra PR"
                )
            setattr(namespace, self.dest, values)

    for p in dict.fromkeys(sub.choices.values()):  # an alias names the same parser
        if p.prog.split()[-1] in ("run", "start", "send", "wait"):
            p.add_argument(
                "--pr",
                type=pr_ref,
                action=OnePr,
                help="a cloud worker's PR (N, or owner/repo#N from outside a checkout): it reports as a comment there, which wait writes to the report path",
            )
        if p.prog.split()[-1] in ("run", "send", "wait"):
            p.add_argument(
                "--notify",
                action="store_true",
                help="once it ends, run $LOOP_NOTIFY <outcome> (unset: nothing)",
            )
        if p.prog.split()[-1] in ("run", "start", "wait"):
            p.add_argument(
                "--keep",
                action="store_true",
                help="leave the session open once its report is in (the default with --pr)",
            )
        if p.prog.split()[-1] in ("run", "wait"):
            p.add_argument(
                "--no-keep",
                action="store_true",
                help="finish a --pr worker's session once its report is in, not keep it",
            )
        if p.prog.split()[-1] in ("send", "wait"):
            p.add_argument(
                "--verdict",
                action="store_true",
                help="a verifier's report: done only once it has a SATISFIED: line",
            )
        if p.prog.split()[-1] == "wait":
            p.add_argument(
                "--record-pr",
                type=int,
                help="with --verdict: record the report as PR N's verifier review (`record verdict`), as run does",
            )
        if p.prog.split()[-1] not in (
            "start",
            "reap",
            "relay",
            "broadcast",
            "approve",
            "status",
            "owner-said",
            "wait-until",
            "wait-for",
            "ssh",
        ):
            p.add_argument("--timeout", type=float, default=3 * 3600, help="seconds (default 3h)")
    return ap


def command(argv: list[str] | None, ended: dict[str, str]) -> int:
    ap = parser()
    args = ap.parse_args(argv)
    if args.cmd == "hosts":  # read by other skills' scripts: its output is the JSON alone
        return print_hosts(args.server, args.json)
    if args.cmd == "host-rows":  # its output is the JSON alone, for a caller that reads it
        return print_host_rows()
    if (
        args.cmd == "match-hosts"
    ):  # the host file, the host rows and the policy's needs only: no forge, no lock
        return match_hosts(
            args.repo, [t for group in args.needs for t in group] if args.needs else None, args.json
        )
    if args.cmd == "place-gate":
        return place_gate(list(args.run))
    # one setup file for every config read of this run (agent_config); a relative path is the caller's
    SETUP_FLAG[0] = (
        str(Path(args.setup).expanduser().resolve()) if getattr(args, "setup", None) else ""
    )
    if isinstance(getattr(args, "agent", None), str):
        args.agent = alias(args.agent)  # once, so every comparison below sees the AGENTS key
    if stale := pack_behind(__file__):
        print(stale, file=sys.stderr)  # only a warning: the refusal setting is approvals.py's
    if getattr(args, "notify", False) and args.cmd in ("run", "send", "wait"):
        ended["report"] = str(args.report.resolve())
    sid = getattr(args, "session", None)
    unreported: Path | None = None
    stops = (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)
    launches = args.cmd in ("run", "start")
    handlers = {s: signal.signal(s, interrupt) for s in stops} if launches else {}
    try:
        if getattr(args, "direct", False) and not args.top_level:
            raise Fail("--direct needs --top-level: it marks a lead the owner drives in person")
        if args.cmd == "ssh":
            return ssh_step(args.host, args.why, args.command, args.server)
        if args.cmd == "pool-cooldown":
            if args.action == "clear":
                for name in [args.pool] if args.pool else list(harness_availability_state()):
                    if pool_cooldown(name) is not None:
                        clear_harness_unavailable(name)
            print(cooldown_report())
            return 0
        if args.cmd == "agy-quota":
            if args.action == "clear":
                clear_agy_quota()
            print(agy_quota_show())
            return 0
        if args.cmd == "signature":
            try:  # outside a session, or no server: the harness's files alone
                session = Omnigent(args.server or "").info(own) if (own := own_id()) else None
            except (Fail, OSError):
                session = None
            print(running_signature(session=session))
            return 0
        if args.cmd == "wait-until":
            cmd = args.until[1:] if args.until[:1] == ["--"] else args.until
            if not cmd or not 0 < args.every <= EVERY_MAX:
                usage = Fail(f"wait-until needs -- CMD and 0 < --every <= {EVERY_MAX:.0f}")
                usage.code = 2
                raise usage
            if PR_POLL.search(" ".join(cmd)):
                usage = Fail(
                    "wait-until: a PR poll through gh spends a GitHub call every round; run "
                    "`wait-for --pr <n> --until checks|merged|closed`, whose ETag reads cost nothing while the PR doesn't move"
                )
                usage.code = 2
                raise usage
            return wait_until(cmd, args.every, args.limit)
        if args.cmd == "wait-for":
            if (args.pr is None) == (args.log is None and args.pid is None):
                usage = Fail("wait-for needs --log and/or --pid, or --pr")
                usage.code = 2
                raise usage
            since = None
            if args.since is not None:
                try:
                    since = stamp(args.since)
                except ValueError:
                    since = None
                if since is None or args.until not in ("gate", "verdict"):
                    usage = Fail(
                        "wait-for --since takes an ISO time, with --pr and --until gate|verdict"
                    )
                    usage.code = 2
                    raise usage
            ended = wait_for(
                args.log, args.pid, args.pr, args.until, args.budget, args.stall, since
            )
            if ended is None:
                waiting = args.log and lock_text(args.log, run_of(args.pid) if args.pid else None)
                progress = (
                    []
                    if waiting or not args.log
                    else log_progress(args.log, run_of(args.pid) if args.pid else None)
                )
                print("\n".join([waiting or "still running", *progress]))
                return LIMIT
            code, outcome = ended
            print(outcome)
            if args.notify:
                notify(outcome)
            elif own_notify_only(args.server):
                # #3453: nothing re-invokes this session for a background run that ends after its turn
                if notify_command():
                    notify(outcome)
                else:
                    print(
                        "warning: this session is woken by a finished background run only through"
                        " --notify with LOOP_NOTIFY set; restart the wait with both, or wait in the foreground",
                        file=sys.stderr,
                    )
            return code
        if args.cmd == "claude-cloud-run":
            words = args.run[1:] if args.run[:1] == ["--"] else args.run
            if not words:
                usage = Fail("claude-cloud-run needs -- COMMAND")
                usage.code = 2
                raise usage
            # one word is a shell command as written; several are joined as argv
            line = words[0] if len(words) == 1 else shlex.join(words)

            def run_child(argv: list[str]) -> int:
                ran: dict[str, str] = {}
                code = command(argv, ran)
                if ran.get("over_capacity"):
                    raise OverCapacity(ran["failure"])
                return code

            return cloud_run(
                args.checkout,
                line,
                args.timeout,
                run_child,
                args.server,
                args.pr,
                args.model,
                args.effort,
                args.cloud_env,
                args.needs_mb,
            )
        if args.cmd == "launch-dir":
            launch_dir(args.remote, args.branch, args.env, args.path, args.trust, clone=args.clone)
            return 0
        if args.cmd in ("claude-cloud-env", "cloud-env"):
            print(cloud_env(args.checkout))
            return 0
        if args.cmd == "capacity" and not args.host:
            ok, line = capacity(cpu=not args.cloud)
            print(line)
            return 0 if ok else 1
        if args.cmd in ("run", "start") and args.author and args.role is None:
            # only a verifier has an author to name; without the role its report has no format the gate reads (#948)
            args.role = resolve_role("verifier")
            print(f"--author without --role: a verifier, role file {args.role}", file=sys.stderr)
        if args.cmd in ("run", "start", "brief") and args.role is not None:
            args.role = resolve_role(args.role)
            if not declares(role_fields(args.role), "label-only"):
                role_file = Path(args.role)
                if not (role_file.is_file() and os.access(role_file, os.R_OK)):
                    raise Fail(f"--role {args.role}: not a readable file; the child reads it first")
        if args.cmd == "brief":
            # the body only: start adds its signature, lock and title lines once a session exists
            pr = report_pr(args.role, args.cloud, args.pr)
            # as start's: a path on another host is neither resolved nor checked here
            report = args.report if args.remote else args.report.resolve()
            body = first_message(
                args.cloud,
                args.top_level,
                pr,
                report,
                args.role,
                text_or_file(args.brief)[0],
            )
            sys.stdout.write(body)
            return 0
        if args.cmd == "resolve-role":
            roles_file = getattr(args, "roles_file", None)
            og_client: Omnigent | None = None
            if not args.standalone:
                try:
                    og_client = Omnigent(args.server) if args.server else Omnigent()
                except (Fail, OSError):
                    og_client = None
            print(resolve_role_target(args.target, og_client, roles_file=roles_file))
            return 0
        og = Omnigent(args.server) if args.server else Omnigent()
        og.roles_file = getattr(args, "roles_file", None)
        if args.cmd in ("send", "relay"):
            og.expires = args.expires
            og.delivery = args.delivery
        if args.cmd == "gate-host":
            placement, _ = agent_config(os.getcwd()).value("placement")
            if placement != "auto":
                print(
                    f"STAY the loop config's placement is {placement or 'same machine'}, not auto"
                )
                return 0
            given = flag_needs(args)
            needs = parse_needs(given, "--needs") if given else policy_needs(Path.cwd())[0]
            picked, why = pick_gate_host(og, needs, args.exclude)
            if picked is None:
                print("STAY " + ("; ".join(why) or "Omnigent lists no host"))
            else:
                print(f"PICK {picked} {'here' if picked == host_name(og, og.host_id) else 'far'}")
            return 0
        if args.cmd == "gate-run":
            words = args.run[1:] if args.run[:1] == ["--"] else args.run
            if not words:
                usage = Fail("gate-run needs -- COMMAND")
                usage.code = 2
                raise usage
            line = words[0] if len(words) == 1 else shlex.join(words)
            return gate_run(
                og,
                args.host,
                args.checkout.resolve(),
                line,
                args.timeout,
                lambda argv: command(argv, {}),
            )
        if args.cmd == "capacity":
            target = og.host(args.host)
            name = host_name(og, target)
            ok, line = host_capacity(og, target, name, cpu=not args.cloud)
            print(unchecked(name, line) if ok is None else f"{name}: {line}")
            return 1 if ok is False else 0
        if args.cmd in ("relay", "send", "report", "owner-said", "withdraw", "approve", "wait"):
            sid = args.session = og.session_id(args.session)
        if args.cmd == "broadcast":
            args.include = [og.session_id(s) for s in args.include]
            args.exclude = [og.session_id(s) for s in args.exclude]
        if args.cmd == "status":
            args.sessions = [og.session_id(s) for s in args.sessions]
        if args.cmd == "usage":
            sids = [s for s in [own_id(), *map(og.session_id, args.sessions)] if s]
            if not sids:
                raise Fail("usage names no session outside an Omnigent session")
            print("\n".join(usage_lines(og, sids)))
            return 0
        if args.cmd == "report":
            try:
                info = og.info(sid)
            except Fail:  # no record names its harness: the file read, as before, says what fails
                info = {}
            # a cloud session's report stays in its VM: its marked last message is the report,
            # written here; an unmarked one (a progress line, a question) is none
            if (
                cloud_session(og, info)
                and (reply := cloud_reply(og.items(sid)))
                and reply[0] == "report"
            ):
                body = reply[1]
                far = elsewhere(og, info)
                path = Path(args.path)
                if not path.is_absolute() and not far:  # as read_file takes it: the workspace's
                    path = Path(info.get("workspace") or ".") / path
                if not far:
                    path.parent.mkdir(parents=True, exist_ok=True)
                file_write(og, sid, path, body, far)
                print(body, end="")
                return 0
            print(og.read_file(sid, args.path))
            return 0
        if args.cmd in ("relay", "send") and (
            warning := off_request(
                og,
                args.session,
                text_or_file(args.message if args.cmd == "relay" else args.brief)[0],
            )
        ):
            print(warning, file=sys.stderr, flush=True)
        if args.cmd == "relay":
            if not (args.answer or args.source) and asks_owner(text_or_file(args.message)[0]):
                raise Fail(
                    "relay refused: the message carries a question for the owner, which is a card, never a relayed"
                    " line (post it with sys_ask_user_question); say the fact and the action wanted instead"
                )
            print(
                relay(
                    og,
                    args.session,
                    text_or_file(args.message)[0],
                    args.confirm_seconds,
                    answer=args.answer,
                    source=args.source,
                    by=own_id() or "an agent",
                    unarchive=args.unarchive,
                )
            )
            return 0
        if args.cmd == "broadcast":
            text = text_or_file(args.message)[0]
            if not args.stop and not args.dry_run:
                if not args.decisions:
                    raise Fail(
                        "broadcast posts only a stop order: give --stop, or --decisions FILE"
                    )
                add_standing(args.decisions, text)
                print(f"added to {args.decisions}; posted to no session")
                return 0
            targets, unsent = broadcast_targets(
                og,
                args.leads,
                args.active_hours,
                args.include,
                args.project,
                args.host,
                args.exclude,
            )
            for line in unsent + ([label for _, label in targets] if args.dry_run else []):
                print(line, flush=True)
            if not targets:
                print("no session to send to", file=sys.stderr)
            failed = any(": failed: " in line for line in unsent)
            if not args.dry_run:
                for line in hold_prs(og, targets):
                    print(line, flush=True)
                failed |= broadcast(og, targets, text, args.confirm_seconds, own_id() or "an agent")
            return 1 if failed else 0
        if args.cmd == "owner-said":
            said, line = owner_said(og, args.session, text_or_file(args.quote)[0])
            print(line)
            return 0 if said else 1
        if args.cmd == "withdraw":
            print("\n".join(withdraw(og, args.session, args.card)))
            return 0
        if args.cmd == "approve":
            lines, failed = approve(og, args.session, args.decline)
            print("\n".join(lines))
            return 1 if failed else 0
        if args.cmd == "own-pr":
            print(own_pr(og, args.session or own_id(), args.pr))
            return 0
        if args.cmd == "status":
            # a snapshot: an idle look reads as a turn ended, which a notice has confirmed
            print("\n".join(observe(og, s, {}, baseline=True)[1] for s in args.sessions))
            return 0
        if args.cmd == "watch":
            if not args.sessions and not args.children:
                raise Fail("watch needs a session or --children <parent>")
            print("\n".join(watch(og, args.sessions, args.children, args.timeout)))
            return 0
        if args.cmd == "reap":
            if not args.sessions and not args.children and not args.merged:
                raise Fail("reap needs a session, --children <parent> or --merged")
            lines, failed = reap(og, args.sessions, args.children, args.force, args.merged, args.pr)
            print("\n".join(lines))
            return 1 if failed else 0
        if args.cmd == "sweep":
            lines, talked, failed = sweep(
                og,
                idle_seconds=args.idle_hours * 3600,
                keep=keep_list(args.keep_file),
                dry_run=args.dry_run,
            )
            print("\n".join(lines))
            if card := sweep_card(og.base, talked):
                print("CARD: " + json.dumps(card))
            return 1 if failed else 0
        if args.cmd in ("send", "wait"):
            cover(og, args.session, ended)
        if args.cmd == "wait":
            # a path on the session's host, which this one neither resolves nor reads (as start's)
            far = not args.pr and elsewhere(og, og.info(args.session))
            report = args.report if far else args.report.resolve()
            if args.pr and args.report.is_absolute() and elsewhere(og, og.info(args.session)):
                # the comment's body comes here, where bring_home puts a path on that host's
                report = (Path("tmp/loop") / args.report.name).resolve()
            try:
                # --pr reads a comment, not a file
                since = (
                    None if args.pr else told_at(og, args.session, og.info(args.session), report)
                )
                got = wait(
                    og, args.session, report, args.timeout, args.verdict, since=since, pr=args.pr
                )
            except Asked as asked:
                if far:  # the question is on its host too: leave a copy here, as for a report
                    here = bring_home(og, args.session, Path(asked.args[0]), keep=True)
                    raise Asked(str(here)) from asked
                raise
            report_cold_start(og, args.session)
            if far:
                home = bring_home(og, args.session, report, keep=not args.verdict)
                if args.verdict:
                    copy_session_harnesses(args.session, home)
                print(home)
            else:
                print(got)
            finish_delivered(og, args.session, keep=keeps(args, args.verdict), hold_pr=False)
            if args.verdict and args.record_pr:
                record_collected(og, args.session, report, args.record_pr, far)
            return 0
        # A verifier's --pr names the PR it reviews, not a cloud worker's report channel: it
        # writes its report file as any child does (on another host, there, read back by wait).
        verifier = args.cmd in ("run", "start") and reviews(args.role)
        active_pools: list[CloudPool] = []
        active_pools_loaded = False

        def load_active_pools() -> list[CloudPool]:
            nonlocal active_pools, active_pools_loaded
            if active_pools_loaded:
                return active_pools
            active_pools_loaded = True
            h_cfg = og.host(args.host) if args.host else None
            if (
                h_cfg
                and h_cfg != og.host_id
                and not (args.workspace and args.workspace.is_absolute())
            ):
                h_cfg = (
                    None  # no far checkout to read: what this one names still says which are cloud
                )
            ws_cfg = str(args.workspace or os.getcwd())
            active_pools = configured_cloud_pools(agent_config(ws_cfg, og, h_cfg))
            return active_pools

        if (
            args.cmd in ("run", "start")
            and args.harness
            and args.harness not in LOOP_CONFIG.HARNESSES
        ):
            valid_harnesses = (*LOOP_CONFIG.HARNESSES, *(p.name for p in load_active_pools()))
            if args.harness not in valid_harnesses:
                err = Fail(
                    f"--harness {args.harness!r}: invalid choice (choose from {', '.join(dict.fromkeys(valid_harnesses))})"
                )
                err.code = 2
                raise err
        if args.cmd in ("run", "start") and not verifier:
            if args.harness or args.agent == "auto":
                args.agent = configured_agent(og, args)
            elif args.agent not in AGENTS and (
                not args.host or (args.workspace and args.workspace.is_absolute())
            ):
                args.agent = balanced_positional_agent(og, args)
            # every route, `auto` included, tells a third vendor's cloud agent from a host one by these
            if args.agent not in AGENTS:
                load_active_pools()
        if args.cmd in ("run", "start") and not verifier and verifier_without_role(args):
            raise Fail(
                f"--pr {args.pr} on a start that reads as a verifier's (--same-family, or a title or report named"
                f" for one) without --role <skills>/{LOOP}/verifier.md: its report would carry no `Head:`,"
                " `VERDICT:` or finding format, and `record verdict` would refuse it. Every verifier harness, a"
                " fallback included, starts with --role verifier"
            )
        harnesses_line = ""
        if verifier and not args.pr:
            asked = verifier_pr_unnamed(args.title, args.report, text_or_file(args.brief)[0])
            if asked:
                raise Fail(
                    f"a verifier of PR #{asked} started without --pr: pass --pr {asked} (or --pr owner/repo#{asked}),"
                    f" so the session records the PR as its `{PR_LABEL}` label, which its cleanup after the PR merges"
                    " or closes reads; a verifier of anything else names no PR in its title or report, nor asks for a"
                    " PR's review in its brief"
                )
        if verifier:
            # the candidates of the loop config's agents.verifier (harness, then fallback), each with its own model
            workspace_here = str(args.workspace or os.getcwd())
            host_here = og.host(args.host) if args.host else None
            brief_text = text_or_file(args.brief)[0]
            loop_cfg = agent_config(workspace_here, og, host_here)
            pools = configured_cloud_pools(loop_cfg)
            active_pools = pools
            active_pools_loaded = True
            pool_map = {p.name: p for p in pools}
            got = resolve(
                loop_cfg,
                "verifier",
                lambda: job_attributes(
                    "verifier",
                    brief_text,
                    workspace_here,
                    not host_here or host_here == og.host_id,
                    args.pr,
                ),
            )
            positional = harness_for(args.agent) if args.agent != "auto" else ""
            if not positional and args.agent in pool_map:
                positional = args.agent
            requested = args.harness or (positional if positional not in ("", "codex") else None)
            configs = harness_configs(workspace_here, og, host_here)
            allowed, _ = LOOP_CONFIG.allowed_harnesses(configs[0])

            def refusal(h: str) -> str:
                # a pool is judged by the ACP id it runs, which its name need not be
                return harness_refusal(configs, pool_map[h].harness_id if h in pool_map else h)

            if not allowed and not any(
                not refusal(p.harness_id) for p in pools
            ):  # no list and no known invoker: nothing may be chosen
                raise Fail(refusal(requested or got["harness"][0] or "claude"))
            # `cloud.worker: none` keeps this checkout's code off the cloud, verifiers' included
            cloud_worker, cloud_worker_source = loop_cfg.value("cloud", "worker")
            host_only = str(cloud_worker or "").strip().lower() == "none"
            policy_data: dict[str, Any] | None = None
            with contextlib.suppress(Exception):
                policy_data, _ = LOOP_CONFIG.load_gatekeeper(workspace_here)
            cf_mode = LOOP_CONFIG.verifier_cross_family_mode(loop_cfg, policy_data)
            if cf_mode == "preferred" and not got["harness"][0] and not pools:
                cf_mode = "off"
            pool_counts = active_cloud_counts(og, pools) if (pools and not requested) else None

            def _verifier_can_run(h: str) -> str:
                if host_only and (h in ("claude-cloud", "agy-cloud") or h in pool_map):
                    return "cloud.worker: none"
                if h in pool_map:
                    return cloud_pool_gap(og, pool_map[h])
                if h in ("claude-cloud", "agy-cloud"):
                    return cloud_verifier_gap(og, h)
                if h == "agy" and not args.host and not local_offers_agy(og):
                    return "no agy on this host: needs --host"
                return ""

            pick, states = select_verifier_harness(
                verifier_candidates(got, allowed),
                requested,
                refusal=refusal,
                author=args.author,
                model=args.model,
                cross_family=cf_mode,
                can_run=_verifier_can_run,
                cloud_pools=pools,
                pool_counts=pool_counts,
            )
            # a requested harness skips `can_run`, so the refusal is here
            if host_only and (
                pick["harness"] in ("claude-cloud", "agy-cloud") or pick["harness"] in pool_map
            ):
                raise Fail(
                    f"--harness {pick['harness']}: {cloud_worker_source} sets `cloud.worker: none`, so no cloud VM"
                    " takes this checkout's code: pick a host harness"
                )
            # the positional agent's own harness (no --harness) keeps --same-family the caller's break glass
            by_agent = bool(requested) and not args.harness
            picked_pool = pool_map.get(pick["harness"])
            apply_verifier_harness(
                args,
                pick["harness"],
                explicit=bool(requested),
                # a --harness flag beside --author is checked below, never marked for the caller (#1070)
                mark_same_family=not by_agent and not (args.harness and args.author),
                model=pick["model"],
                pool=picked_pool,
            )
            if pick["harness"] == "codex" and (again := codex_pass_on_head(args.pr)):
                raise Fail(again)
            if pick["harness"] == "agy" and not args.model and not pick["model"]:
                with contextlib.suppress(Fail):
                    listed = og.models(AGY_AGENT, host_here)
                    args.model = next((m for m in listed if model_effort(m)), None)
            ran = args.model or pick["model"]
            picked_fam = (
                pool_family(picked_pool, ran)
                if picked_pool is not None
                else harness_family(pick["harness"], ran)
            )
            if args.author and picked_fam == author_family(args.author):
                if args.harness and not args.same_family:
                    raise Fail(
                        f"--harness {args.harness} would verify {args.author}-written code; pass --same-family to"
                        " allow it"
                    )
                if not by_agent:  # the config's own walk fell back to the author's family
                    args.same_family = True
            # start() runs the candidate's own model and effort where no flag names one, never another harness's
            args.verifier_pick = (pick["model"], pick["effort"], pick["source"])
            harnesses_line = harness_record(states, ran)
            print(
                f"verifier harness: {pick['harness']} (from {'flag' if requested else pick['source']})"
                f"\n{harnesses_line}",
                file=sys.stderr,
            )
        verifies = args.pr if verifier else None
        if verifier:
            args.pr = report_pr(
                args.role, is_cloud_harness(og.harness(args.agent), active_pools), args.pr
            )
        place_by_needs(og, args)
        cloud = os.environ.get("CLAUDE_CODE_REMOTE") == "true"
        if (
            args.cmd in ("run", "start")
            and cloud
            and not args.host
            and not args.top_level
            and not is_cloud_harness(og.harness(args.agent), active_pools)
        ):
            # Omnigent runs a child on its parent's runner, the bridge's host: where that runs says
            # nothing about where heavy work should go
            raise Fail(
                "a child started from a cloud session runs on the runner's host, never"
                " there by default. "
                + (
                    "A verifier runs in this VM: `cloud_verifier.py verify --pr N --brief FILE`"
                    f" ({LOOP}'s references/cloud-worker.md, Cloud worker; `--harness agy` for an agy pass, exit 5 means no login there: use a host); or pass --top-level --host <name> for"
                    " a host"
                    if verifier
                    else "Pass --top-level --host <name> to run it on a host, or start a"
                    " claude-cloud agent to run it in its own VM"
                )
            )
        if args.cmd == "start" and args.top_level and not args.host and cloud:
            needs = getattr(args, "host_needs", None) or policy_needs(Path.cwd())[0]
            args.host = cloud_default_host(og, needs)
        if (
            args.cmd in ("run", "start")
            and args.cloud_env
            and (args.agent in AGENTS or og.harness(args.agent) != CLOUD_HARNESS)
        ):
            raise Fail(
                f"--cloud-env: {args.agent} is not a cloud agent; it names a claude-cloud start's environment"
            )
        if (
            args.cmd in ("run", "start")
            and not args.host
            and not args.top_level
            and args.agent not in AGENTS
            and is_cloud_harness(agent_harness := og.harness(args.agent), active_pools)
            and (args.workspace is None or args.workspace.is_absolute())
            and (
                (args.cmd == "start" and args.workspace is not None)
                or offers_cloud(og, og.call("GET", "/v1/hosts")["hosts"], agent_harness) is False
            )
        ):
            # a cloud child's bridge holds memory on its host, so spread them (#838), and one this
            # host can't run goes to a launch dir on a host that can (#1693): `run`, or no
            # --workspace, only then, so a launcher offering the harness keeps #838's behaviour; a
            # lead stays where it is until the server can move it (omnigent#539, #489)
            picked = (
                pick_cloud_host(og, args.workspace or Path.cwd(), explicit_env=bool(args.cloud_env))
                if agent_harness == CLOUD_HARNESS
                else pick_cloud_host(og, args.workspace or Path.cwd(), agent_harness)
            )
            if picked and picked[0] != og.host_id:
                args.host, args.workspace = picked
        # a follow-up's paths are its session's host's, wherever that runs
        session = og.info(args.session) if args.cmd == "send" else {}
        host = og.host(args.host) if getattr(args, "host", None) else og.host_id
        # paths on another host: neither resolved nor checked here
        remote = elsewhere(og, session) or host != og.host_id
        here = not remote  # on another host the report is a path there, with --pr or without
        # a cloud agent's run on another host: no parent, so placed where --host says, and its
        # report comes home, since the caller reads it (claude-cloud-run from any host)
        placed = (
            args.cmd in ("run", "start")
            and bool(args.host)
            and not args.top_level
            and args.agent not in AGENTS
            and is_cloud_harness(og.harness(args.agent), active_pools)
        )
        here = here or placed
        report = args.report.resolve() if here else args.report
        if args.cmd == "send" and remote and args.pr and report.is_absolute():
            report = (Path("tmp/loop") / report.name).resolve()  # where wait --pr wrote it
        # a child runs on its parent's runner, so --host naming that runner's own host is no move
        if args.cmd != "send" and remote and not args.top_level and not placed:
            raise Fail(
                "--host needs --top-level, or a cloud agent: Omnigent runs a child on its"
                " parent's runner"
            )
        if (
            remote
            and args.cmd != "send"
            and not (args.workspace and args.workspace.is_absolute() and report.is_absolute())
        ):
            if placed:
                raise Fail(
                    f"--host {args.host} is another host: --workspace is an absolute path there"
                    " (the report is written on this host)"
                )
            raise Fail(
                f"--host {args.host} is another host: --workspace and the report are absolute paths there"
            )
        if args.cmd == "send":  # a live session keeps its own workspace, wherever this runs
            workspace = Path(session.get("workspace") or Path.cwd())
            workspace = workspace if remote else workspace.resolve()  # a remote path is not here's
        else:
            workspace = getattr(args, "workspace", None) or Path.cwd()
            if not remote:
                workspace = workspace.resolve()
            if not remote and not workspace.is_dir():
                raise Fail(f"--workspace {workspace} is not a directory")
        # A new child's workspace is this directory unless --workspace names one; outside it a Codex
        # sandbox refuses the write and Claude Code prompts for the read (denies it in auto mode),
        # which nobody answers. The child also saves its repro files beside the report. A follow-up
        # with --pr goes inline and is answered on the PR: the child never touches the report, and
        # its workspace can be on another host.
        # On another host a relative report is the session's own, and an absolute one is checked
        # against its workspace the same way: else the follow-up file is written to a path the
        # session cannot see, and the only symptom is "<report>.followup: not found" (#1586).
        if (
            (not remote or (args.cmd == "send" and report.is_absolute()))
            and not (args.cmd == "send" and args.pr)
            and not report.is_relative_to(workspace)
        ):
            raise Fail(
                f"{report} is outside the child's workspace {workspace}; use tmp/loop/ in the worktree"
            )
        if args.cmd == "send":
            # A cloud session pushes only its own branch, so handing it a second PR stalls (#947).
            if args.pr and cloud_session(og, session):
                held_prs = label_refs((session.get("labels") or {}).get(PR_LABEL, ""))
                if held_prs:
                    target_ref = f"{pr_repo(*pr_where(og, args.pr, workspace, host))}#{args.pr}"
                    if other := [r for r in held_prs if r != target_ref]:
                        raise Fail(
                            f"--pr {target_ref}: cloud session {args.session} already owns"
                            f" {', '.join(other)} (one PR per cloud session; start one cloud"
                            " worker per extra PR)"
                        )
            # A report older than the question the follow-up answers, else than the send, is the
            # turn before's. The question first: a rerun after the first send died must not take
            # the report that answer already produced as the old one.
            far = remote and not args.pr  # its files are on its host: read there, written never
            since = None
            for path in (question_of(report), report):
                at = file_mtime(og, args.session, path, far)
                if at is None or FAILED_LINE.fullmatch(file_text(og, args.session, path, far)):
                    continue  # no report: whatever replaces it is new
                since = at
                break
            text, then = text_or_file(args.brief)
            # a file on its session's host, for a revive line to name
            if then is None or far:
                then = report.with_name(report.name + ".followup")
                file_write(og, args.session, then, text, far)
            # marked like a relay: the server stamps it as the owner's, and owner-said must skip it
            mark = RELAYED.format(who=own_id() or "an agent")
            baseline = tracked_changes(workspace) if not args.pr else None  # as run's
            waits = args.wait or args.notify or args.verdict
            undeleted = None
            try:
                outcome, _ = send(
                    og,
                    args.session,
                    f"{mark}\n{text}",
                    report,
                    args.confirm_seconds,
                    far=far,
                    unarchive=args.unarchive,
                    accepted=not waits,
                )
            except Undeleted as e:  # the answer landed: say so below, then fail on the question
                undeleted = e
            if args.pr:
                try:
                    sent_ref = f"{pr_repo(*pr_where(og, args.pr, workspace, host))}#{args.pr}"
                    label_sent_pr(og, session, args.session, sent_ref)
                except Fail as e:
                    print(f"session {args.session}: PR not labelled: {e}", file=sys.stderr)
            if undeleted:
                raise undeleted
            opened = still_open(og, args.session)  # a card blocks nothing: it stays open
            if not waits:
                held = " (queued until its current step ends)" if outcome == "queued" else ""
                print(
                    f"session {args.session}: delivered{held}{opened}; not waiting for the report:"
                    f" `wait {args.session} {report}` waits for it"
                )
                return 0
            if opened:
                print(f"session {args.session}: delivered{opened}")
            print(
                wait(og, args.session, report, args.timeout, args.verdict, since, args.pr, baseline)
            )
            return 0
        if args.cmd == "run" and args.top_level:
            raise Fail(
                "run --top-level: a lead asks the owner in its own session, so there is no question"
                " for run to return; use start --top-level, then watch <session>"
            )
        # --pr is a cloud worker's report channel; a native worker given it runs its build on this host
        if args.pr and not is_cloud_harness(og.harness(args.agent), active_pools):
            route = ""
            if "codex" in og.harness(args.agent).lower():  # the harness, never the agent's name
                route = (
                    f"; a cloud PR's verifier runs through {LOOP}'s cloud_verifier.py"
                    f" (`verify --pr {args.pr}` in the worker's VM, or `thread` from a host, per"
                    " the loop config's placement; references/cloud-worker.md, Cloud worker)"
                )
            raise Fail(
                f"--pr {args.pr}: {args.agent} is not a cloud agent; start claude-cloud for a cloud"
                f" worker, or drop --pr for one on this host{route}"
            )
        brief = text_or_file(args.brief)[0]
        if args.file and not remote:
            raise Fail("--file is for a session on another host: one here reads its own worktree")
        if missing := [str(f) for f in args.file if not f.is_file()]:
            raise Fail(f"--file: no file at {', '.join(missing)}")
        if args.author == args.agent and verifier and not args.same_family:
            raise Fail(
                f"{args.agent} would verify {args.author}-written code; pass --same-family to allow it"
            )
        # A report already there is a pass before (a fix pass reuses the path): only a newer one counts.
        # `wait` after a separate `start` has no launch time to compare, so `start` refuses it.
        if args.cmd == "start" and here and report.exists() and not launcher_failed(report):
            raise Fail(
                f"{report} already exists; wait would return at once (use run, or a new path)"
            )
        # The file's own mtime, never the clock: the kernel stamps files from a coarse clock that
        # lags time.time_ns() by up to a tick, so a report written that soon would read as older.
        launched = (
            report.stat().st_mtime_ns
            if here and report.exists() and not launcher_failed(report)
            else None
        )
        cloud_args: dict[str, str] = {}
        if launches and here:  # what ends it without a report writes FAILED there
            unreported = report
        if remote and (
            args.agent in AGENTS or not is_cloud_harness(og.harness(args.agent), active_pools)
        ):
            refuse_far_pinned_checkout(og, args.agent, workspace, host)
        elif (
            args.host
            and args.cmd in ("run", "start")
            and args.agent not in AGENTS
            and is_cloud_harness(agent_harness := og.harness(args.agent), active_pools)
        ):
            if agent_harness == CLOUD_HARNESS:
                refuse_unfit_cloud_host(og, host, workspace, explicit_env=bool(args.cloud_env))
            else:
                refuse_unfit_cloud_host(og, host, workspace, agent_harness)
        if remote and args.agent not in AGENTS and og.harness(args.agent) == CLOUD_HARNESS:
            # the workspace is on another host: only the flags are known here, and the server forwards them
            cloud_ref = args.cloud_ref
            if args.pr:
                # the bridge dir's own branch may sit on an older tip: send the PR's current branch
                # (an explicit --cloud-ref still wins) and have the session check the head (#4623)
                pr_slug = pr_repo(*pr_where(og, args.pr, workspace, host))
                pr_tip = pr_head(args.pr, Path.cwd(), pr_slug)
                cloud_ref = cloud_ref or pr_branch(args.pr, Path.cwd(), pr_slug)
                brief += expected_head_note(args.pr, pr_tip)
            cloud_args = cloud_target(
                workspace, args.remote_url, cloud_ref, args.cloud_env, infer=False
            )
        # The aliases are native harnesses.
        if not remote and args.agent not in AGENTS and og.harness(args.agent) == CLOUD_HARNESS:
            refuse_unpinned(workspace, args.cloud_env)  # before the head moves
            cloud_ref = args.cloud_ref
            if args.pr:
                named = getattr(args.pr, "repo", "")
                move_head(workspace, args.pr, named) if named else move_head(workspace, args.pr)
            if args.pr:  # the session checks the head the PR had at launch (#4623)
                named = getattr(args.pr, "repo", "")
                tip = pr_head(args.pr, workspace, named) if named else pr_head(args.pr, workspace)
                brief += expected_head_note(args.pr, tip)
                if not cloud_ref and not launch_shaped(workspace):
                    # move_head leaves a working-tree checkout alone; send the PR's branch directly (#947)
                    cloud_ref = (
                        pr_branch(args.pr, workspace, named)
                        if named
                        else pr_branch(args.pr, workspace)
                    )
            # after the move: a --pr start's ref is the PR's branch
            cloud_args = cloud_target(workspace, args.remote_url, cloud_ref, args.cloud_env)
        elif (
            not remote
            and args.agent not in AGENTS
            and is_cloud_harness(og.harness(args.agent), active_pools)
        ):
            if args.pr:
                named = getattr(args.pr, "repo", "")
                move_head(workspace, args.pr, named) if named else move_head(workspace, args.pr)
        elif not remote:
            refuse_pinned_checkout(args.agent, workspace)
            if verifies:
                named = getattr(verifies, "repo", "")
                check_out_head(workspace, verifies, named) if named else check_out_head(
                    workspace, verifies
                )
        elif verifies and not args.pr and args.cmd != "send":
            # nothing here can run git on that host, so the brief must pin the commit its verifier
            # checks out: a brief that names no head leaves the first turn to start at the base
            repo = pr_repo(*pr_where(og, verifies, workspace, host))
            head = pr_head(verifies, Path.cwd(), repo)
            if head[:12] not in brief:
                raise Fail(
                    f"--pr {verifies}: the brief names no checkout of the PR's head {head[:12]}: a"
                    " verifier on another host starts at that clone's base without it"
                    " (`approvals.py brief --far` writes it)"
                )
        elif (
            args.pr
            and args.agent not in AGENTS
            and is_cloud_harness(og.harness(args.agent), active_pools)
            and og.harness(args.agent)
            != CLOUD_HARNESS  # claude-cloud sends the PR's branch (#4623)
        ):
            print(
                f"--pr {args.pr}: the launch dir is on another host, so its HEAD is not moved here:"
                " the session starts on the branch that dir holds; name the PR's branch in the brief",
                file=sys.stderr,
            )
        if verifier:
            require_budget(brief)
            self_worktree = args.self_worktree or remote  # a remote start always gets the note
            refuse_stale_workspace(og, brief, workspace, remote, host, verifies, self_worktree)
            if self_worktree and not re.search(r"^- Worktree: ", brief, re.MULTILINE):
                brief = self_worktree_brief(brief, workspace)
        if here:  # a remote lead's report is written on its host, never read here
            if (
                placed
                and remote
                and workspace.is_absolute()
                and not workspace.is_dir()
                and report.is_relative_to(workspace)
            ):
                raise Fail(
                    f"{report} is inside the remote --workspace {workspace}: for a cloud session on"
                    f" --host {args.host}, the report is written on this host; pass a local path"
                    f" (such as tmp/loop/{report.name})"
                )
            try:
                report.parent.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                raise Fail(f"cannot create report directory {report.parent}: {exc}") from exc
        # what the child's tree held before it ran: wait fails only on a change it made
        baseline = tracked_changes(workspace) if not remote else None
        survivors: list[str] = []

        def launch() -> str:
            """Start the child; again (``wait``'s ``relaunch``) for a setup failure."""
            nonlocal sid
            try:
                sid, abandoned = start(
                    og,
                    args.agent,
                    args.title,
                    brief,
                    report,
                    args.role,
                    args.confirm_seconds,
                    model=args.model,
                    allow_older_model=args.allow_older_model,
                    needs_mb=args.needs_mb,
                    one_command=args.one_command,
                    chosen=getattr(args, "verifier_pick", None),
                    effort=args.effort,
                    permission_mode=args.permission_mode,
                    top_level=args.top_level,
                    workspace=str(workspace),
                    host_id=host,
                    # the owner reads a direct lead's ends in its own session
                    subscribe=not (args.direct or args.no_subscribe),
                    pr=args.pr,
                    files=args.file,
                    about=verifies,
                    keep=bool(args.keep),
                    manager=is_manager(args.role),
                    mcp_registry_services=args.mcp_registry_service,
                    direct=bool(getattr(args, "direct", False)),
                    cloud_body=cloud_args,
                    caller=getattr(args, "calling_checkout", ""),
                )
            except Fail as e:
                launched_pools = _known_cloud_pools(str(workspace))
                if cooled := record_pool_cooldown(launched_pools, (args.agent,), (str(e),)):
                    raise Fail(f"{e} ({cooled}; the next pool start picks another vendor)") from e
                if verifier and (failure := classify_harness_failure(str(e))):
                    harness_name = harness_for(args.agent) or args.agent
                    until = record_harness_unavailable(
                        harness_name, failure[0], reset=failure[1], detail=str(e)
                    )
                    note = format_unavailable(
                        {"reason": failure[0], "until": until, "has_reset": failure[1] is not None}
                    )
                    raise Fail(
                        f"{e} (recorded verifier harness {harness_name} unavailable: {note})"
                    ) from e
                raise
            survivors.extend(abandoned)
            if verifier and harnesses_line:
                clear_harness_unavailable(harness_for(args.agent) or args.agent)
                rpath = harnesses_of(report) if here else session_harnesses_path(sid)
                rpath.parent.mkdir(parents=True, exist_ok=True)
                rpath.write_text(harnesses_line + "\n")
            print(sid, flush=True)
            return sid

        sid = launch()
        cover(og, sid, ended)
        if args.cmd == "start":
            report_cold_start(og, sid, COLD_START_SECONDS)
        if args.cmd == "run":
            print(
                wait(
                    og,
                    sid,
                    report,
                    args.timeout,
                    verifier,
                    launched,
                    args.pr,
                    baseline,
                    launch,
                    home=placed,
                )
            )
            report_cold_start(og, sid)
            finish_delivered(og, sid, keep=keeps(args, verifier), hold_pr=False)
            if verifier and verifies:
                record_collected(og, sid, report, verifies, not here)
        if survivors:
            raise Fail(f"abandoned sessions survive: {', '.join(survivors)}")
        return 0
    except Fail as e:
        if e.code != ASKED or not sid:  # else the caller has the question
            if unreported:
                write_failed(og, sid, unreported, e)
            # a run that ended failed, cancelled or errored is finished too, its FAILED report written
            if sid and args.cmd in ("run", "wait"):
                try:
                    if str(og.info(sid).get("status")) in FAILED_STATUSES:
                        finish_delivered(og, sid, keep=bool(getattr(args, "keep", False)))
                except Fail:
                    pass  # the failure is what the caller reads
        print(e, file=sys.stderr)
        if isinstance(e, OverCapacity):
            ended["over_capacity"] = "1"
        ended["failure"] = (str(e).splitlines() or [""])[0]
        return e.code
    finally:
        for s, handler in handlers.items():
            signal.signal(s, handler)


if __name__ == "__main__":
    sys.exit(main())
