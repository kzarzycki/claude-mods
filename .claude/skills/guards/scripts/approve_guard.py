#!/usr/bin/env python3
"""Refuse a worker, verifier or land session's command that records an approval (#4679, #5113).

An approval is the owner's go, which an agent session records only on the owner's word;
a worker, a verifier or a land session never does. The runner names a session's role in ``AGENT_ROLE``.

Modes::

    approve_guard.py [--hook]                 a Claude Code PreToolUse hook on Bash: the call's JSON on stdin, exit 2
                                              to refuse a command one of whose segments runs `approve` or
                                              `record approval` under a refused role
    approve_guard.py --check-role <args...>   check the gatekeeper CLI arguments `<args...>` against the session's
                                              `AGENT_ROLE` directly (used outside Claude Code, e.g. from the loop's
                                              entry points on Codex or plain shells)

The refused roles are ``land``, ``worker`` and ``verifier`` (any case). In hook mode it reads the session's own
``AGENT_ROLE``, or the last one the segment assigns itself, and matches the verb on the command line with the guards
skill's shell parsing (``_guard_common.py``), through ``bash -c`` strings too. An unset role, or any other, passes: the
owner's shell has none. In hook mode anything it can't read or parse is allowed (exit 0), so a bug here never blocks
work. Stdlib only, no subprocess: it runs on every Bash call.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    from _guard_common import SHELL_DEPTH, segments, shell_string, strip_leading
except (
    ImportError
) as missing:  # the shell parser is in this folder: fail open without it, saying so
    if __name__ != "__main__":
        raise
    print(missing, file=sys.stderr)
    sys.exit(0)

ROLE = "AGENT_ROLE"
REFUSED_ROLES = ("land", "worker", "verifier")
SCRIPTS = ("gatekeeper.py", "approvals.py")


def refusal(role: str) -> str:
    """The refusal message for a refused ``AGENT_ROLE`` value."""
    return (
        f"guards-hooks: refused for {ROLE}={role}: a {role.lower()} session must not record"
        " approvals; an approval is the owner's go, which their lead records on their word"
    )


def approves_args(args: list[str]) -> bool:
    """Whether gatekeeper arguments run the `approve` or `record approval` verb."""
    return args[:1] == ["approve"] or args[:2] == ["record", "approval"]


def approves(words: list[str]) -> bool:
    """Whether a simple command's words run a gatekeeper script's `approve` or `record approval` verb: the word after
    the script (`uv run [--script] <path>/approvals.py approve spec 7`, `python3 gatekeeper.py record approval ...`)."""
    for i, word in enumerate(words):
        if Path(word).name in SCRIPTS:
            return approves_args(words[i + 1 :])
    return False


def role_refusal(args: list[str], role: str | None = None) -> str:
    """The refusal line when gatekeeper ``args`` record an approval under a refused role, else ""."""
    if not approves_args(args):
        return ""
    value = (os.environ.get(ROLE, "") if role is None else role).strip()
    return refusal(value) if value.lower() in REFUSED_ROLES else ""


def assigned_role(words: list[str], rest: list[str]) -> str:
    """The `AGENT_ROLE=<role>` a segment assigns itself before its command, else "": the last one, since the shell
    runs the command with the last of several assignments to one name (`AGENT_ROLE=lead AGENT_ROLE=worker ...` runs
    as a worker)."""
    found = ""
    for word in words[: len(words) - len(rest)]:
        name, sep, value = word.partition("=")
        if sep and name == ROLE:
            found = value.strip()
    return found


def judge(command: str, role: str, depth: int = 0) -> str:
    """The refusal line when a segment of ``command`` records an approval under a refused role, else ""."""
    for words in segments(command):
        rest, _, _ = strip_leading(words, Path.cwd())
        if not rest:
            continue
        mine = assigned_role(words, rest)
        refused = next(
            (r for r in (role, mine) if r.lower() in REFUSED_ROLES), ""
        )  # a segment can't unset the session's role
        if (inner := shell_string(rest)) is not None:
            if depth < SHELL_DEPTH and (line := judge(inner, refused or role, depth + 1)):
                return line
            continue
        if refused and approves(rest):
            return refusal(refused)
    return ""


def verdict(payload: dict) -> tuple[int, str]:
    if payload.get("tool_name") not in (None, "Bash"):
        return 0, ""
    command = (payload.get("tool_input") or {}).get("command")
    if not isinstance(command, str) or not re.search(r"approve|approval", command):
        return 0, ""
    line = judge(command, os.environ.get(ROLE, "").strip())
    return (2, line) if line else (0, "")


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args[:1] == ["--check-role"]:
        line = role_refusal(args[1:])
        if line:
            print(line, file=sys.stderr)
            return 2
        return 0
    try:
        payload = json.load(sys.stdin)
        code, line = verdict(payload) if isinstance(payload, dict) else (0, "")
    except Exception:  # noqa: BLE001  (a parse bug must never block a command)
        return 0
    if line:
        print(line, file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main())
