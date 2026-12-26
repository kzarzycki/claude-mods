#!/usr/bin/env python3
"""A Claude Code PreToolUse hook on Bash: the guards skill's ``approve_guard.py`` in ``--hook`` mode, which refuses a
worker, verifier or land session's command that records an approval (#4679, #5113).

The rule is the guards skill's (stdlib only, so Codex and plain-shell entry points run the same file with
``--check-role``); this file runs it through ``poll_loop_guard``'s ``run_guard``, which finds it where APM installed
the guards skill beside these hooks. Without the guards skill it prints one stderr line and allows (exit 0), as a
missing hook script does.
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
    return run_guard("approve_guard")


if __name__ == "__main__":
    sys.exit(main())
