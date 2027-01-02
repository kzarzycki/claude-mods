#!/usr/bin/env python3
"""The one Claude Code hook command of this package: run the guards beside this file for one event and matcher (#4288).

    python3 dispatch.py PreToolUse Bash < <the tool call's JSON>

Claude Code caches a session's hook registrations, so the registration names only this file, and which guards run is
read from disk on every call (``GUARDS``): a guard an ``apm install`` adds, fixes or removes takes effect in a session
that is already running, with no ``/reload-plugins``.

Each guard runs in a process of its own, all at once, with the call's stdin, no arguments and its own
time limit, as Claude Code runs separately registered hooks: one that crashes or hangs never turns another off. Their
answers become one, by Claude Code's precedence:

- a guard that exits 2 blocks the call: exit 2;
- else a guard's JSON on stdout is passed on with exit 0, since Claude Code reads it on no other code; of several, the
  strictest decision (deny, ask, allow, none), as Claude Code itself takes it;
- else the first other non-zero code, which Claude Code reports and does not block on.

Every guard's stderr is passed on, in ``GUARDS`` order. A guard whose file is absent (an install half done) is named
on stderr and allows, and so is one that ran out of time. Stdlib only, Python 3.9+. Everything below ``GUARDS`` is the
same in each hooks package, which installs without the other (a test holds the copies equal).
"""

from __future__ import annotations

import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

PACKAGE = "guards-hooks"
# event and matcher, as the registration passes them -> each guard's file and its time limit in seconds, which stays
# under the registration's own timeout: Claude Code drops the whole answer of a command that outlives that
GUARDS = {
    ("PreToolUse", "Bash"): (
        ("poll_loop_guard.py", 10),
        ("secret_env_guard.py", 10),
        ("push_merge_guard.py", 10),
        ("hold_guard.py", 15),
        ("approve_guard.py", 10),
        ("leak_guard.py", 10),
    ),
    ("PreToolUse", "Read"): (("mega_file_guard.py", 10),),
    ("PostToolUse", "Bash"): (("secret_output_redact.py", 10),),
}

# --- the same in every hooks package from here on ---
HOOKS = Path(__file__).resolve().parent
STRICTNESS = {"deny": 3, "block": 3, "ask": 2, "allow": 1, "approve": 1}


def run(guard: str, limit: float, call: bytes) -> tuple[int, bytes, bytes]:
    """One guard's exit code, stdout and stderr."""
    script = HOOKS / guard
    missing = f"{PACKAGE}: hooks/{guard} is missing, so its guard is off\n".encode()
    if not script.is_file():
        return 0, b"", missing
    try:
        done = subprocess.run(
            [sys.executable, str(script)],
            input=call,
            capture_output=True,
            timeout=limit,
            check=False,
        )
    except subprocess.TimeoutExpired:
        late = f"{PACKAGE}: hooks/{guard} ran over {limit:g}s, so its guard is off for this call\n"
        return 0, b"", late.encode()
    except OSError as error:
        return 1, b"", f"{PACKAGE}: hooks/{guard} did not start: {error}\n".encode()
    if done.returncode == 2 and not script.is_file():
        return 0, b"", missing  # removed since the check: python exits 2 for a file it can't open
    return done.returncode, done.stdout, done.stderr


def strictness(answer: bytes) -> int:
    """How strict a guard's stdout is: its permission decision's rank, else 0."""
    try:
        data = json.loads(answer)
    except ValueError:
        return 0
    if not isinstance(data, dict):
        return 0
    if data.get("continue") is False:
        return 4  # stops the session, whatever the decision
    specific = data.get("hookSpecificOutput")
    decision = specific.get("permissionDecision") if isinstance(specific, dict) else None
    return STRICTNESS.get(str(decision or data.get("decision")), 0)


def main(argv: list[str]) -> int:
    guards = GUARDS.get((argv[0], argv[1])) if len(argv) == 2 else None
    if guards is None:
        print(f"{PACKAGE}: no guards for {' '.join(argv) or 'no event'}", file=sys.stderr)
        return 0
    call = sys.stdin.buffer.read()
    with ThreadPoolExecutor(max_workers=len(guards)) as pool:
        results = list(pool.map(lambda guard: run(*guard, call), guards))
    for _, _, err in results:
        sys.stderr.buffer.write(err)
    codes = [code for code, _, _ in results]
    if 2 in codes:
        return 2
    answers = [out for code, out, _ in results if code == 0 and out.strip()]
    if answers:
        sys.stdout.buffer.write(max(answers, key=strictness))
        return 0
    return next((code for code in codes if code), 0)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
