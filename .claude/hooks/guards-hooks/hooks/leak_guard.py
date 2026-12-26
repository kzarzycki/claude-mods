#!/usr/bin/env python3
"""A Claude Code PreToolUse hook on Bash: the guards skill's ``leak_guard.py`` in ``--hook`` mode, which refuses an
outbound ``gh`` post (``issue``/``pr`` create, edit, comment, review; ``gh api`` with a field) whose title or body names
a local home path or a deny-list term (#4937).

The rule is the guards skill's (stdlib only, so git's pre-commit hook runs the same file on staged files); this file
runs it through ``poll_loop_guard``'s ``run_guard``, which finds it where APM installed the guards skill beside these
hooks. ``leak_guard: off`` in ``.agents/guards.yml`` turns it off. Without the guards skill it prints one stderr line
and allows (exit 0), as a missing hook script does.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))


def main() -> int:
    try:
        from poll_loop_guard import run_guard
    except ImportError as missing:
        print(missing, file=sys.stderr)
        return 0
    if "--hook" not in sys.argv:
        sys.argv.append("--hook")
    return run_guard("leak_guard")


if __name__ == "__main__":
    sys.exit(main())
