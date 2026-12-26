#!/usr/bin/env python3
"""A Claude Code PreToolUse hook on Read and read_file: refuse reading a huge text file whole (#4942).

A read with no line range of a file over 100,000 bytes or 2000 lines is refused, naming the ways to
read a part: the guards skill's ``smart_read.py`` for one symbol, or a line range. ``mega_file: off``
in ``.agents/guards.yml`` turns it off; ``mega_file_max_bytes`` and ``mega_file_max_lines`` there set
the limits. Anything it can't read or parse is allowed. The guards skill's SKILL.md has the rest.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

MAX_BYTES = 100_000
MAX_LINES = 2000
TOOLS = {"Read", "read_file"}
PATH_KEYS = ("file_path", "path", "absolute_path", "AbsolutePath")
# a read that names any of these asks for a part of the file
RANGE_KEYS = ("offset", "limit", "StartLine", "EndLine", "start_line", "end_line", "pages")
# files Read renders rather than prints, which no line range or symbol narrows
# the suffixes smart_read.py reads (its SUPPORTED; a test holds them equal)
SYMBOL_READS = {
    ".c",
    ".cpp",
    ".go",
    ".java",
    ".js",
    ".jsx",
    ".kt",
    ".py",
    ".rs",
    ".sql",
    ".swift",
} | {
    ".ts",
    ".tsx",
}
RENDERED = {".bmp", ".gif", ".ipynb", ".jpeg", ".jpg", ".pdf", ".png", ".webp"}


def limit(layers: list[Path], key: str, default: int) -> int:
    """The positive integer ``key`` of the highest guards.yml layer that sets it, else ``default``; a value
    that is none keeps ``default``, so a typo never lifts the limit."""
    for path in layers:
        try:
            text = path.read_text(errors="replace")
        except OSError:
            continue
        found = re.search(rf"^{key}[ \t]*:(.*)$", text, re.MULTILINE)
        if found:
            value = re.sub(r"(?:^|[ \t]+)#.*$", "", found[1]).strip()
            digits = re.fullmatch(r"[1-9][0-9_]*", value)
            return int(value.replace("_", "")) if digits else default
    return default


def too_big(path: Path, max_bytes: int, max_lines: int) -> str:
    """Why ``path`` is too big to read whole, else ``""``; a binary file never is."""
    size = path.stat().st_size
    with path.open("rb") as file:
        head = file.read(8192)
        if b"\0" in head:
            return ""
        if size > max_bytes:
            return f"{size} bytes, over {max_bytes}"
        data = head + file.read(max_bytes)
    lines = data.count(b"\n") + (not data.endswith(b"\n") and bool(data))
    return f"{lines} lines, over {max_lines}" if lines > max_lines else ""


def verdict(payload: dict) -> tuple[int, str]:
    """The hook's exit code and stderr text: ``(2, <refusal>)`` for a whole read of a mega file."""
    from _guard_common import guard_off, guards_layers, repo_root

    tool_input = payload.get("tool_input")
    if payload.get("tool_name") not in TOOLS or not isinstance(tool_input, dict):
        return 0, ""
    if any(tool_input.get(key) not in (None, "") for key in RANGE_KEYS):
        return 0, ""
    name = next((tool_input[k] for k in PATH_KEYS if isinstance(tool_input.get(k), str)), "")
    if not name:
        return 0, ""
    cwd = Path(payload.get("cwd") or os.getcwd())
    path = cwd / Path(name).expanduser()
    if path.suffix.lower() in RENDERED or not path.is_file():
        return 0, ""
    root = repo_root(cwd) or cwd
    if guard_off(root, "mega_file", anywhere=True):
        return 0, ""
    layers = guards_layers(root)
    why = too_big(
        path,
        limit(layers, "mega_file_max_bytes", MAX_BYTES),
        limit(layers, "mega_file_max_lines", MAX_LINES),
    )
    return (2, refusal(path, why)) if why else (0, "")


def refusal(path: Path, why: str) -> str:
    from poll_loop_guard import SCRIPTS_DIR

    target = shlex.quote(str(path))
    lines = [f"mega_file_guard: {path} is too big to read whole ({why}). Read the part you need:"]
    script = SCRIPTS_DIR / "smart_read.py"
    if path.suffix.lower() in SYMBOL_READS and script.is_file():
        run = f"python3 {shlex.quote(str(script))}"
        lines += [
            f"  {run} --list {target}    # its symbols and their line numbers",
            f"  {run} {target} <symbol>    # one function or type",
        ]
    lines.append("  Read with offset and limit    # a line range, after grep for the line numbers")
    return "\n".join(lines)


def main() -> int:
    try:
        import poll_loop_guard  # noqa: F401  (puts the guards skill's scripts on sys.path)
    except ImportError as missing:
        print(missing, file=sys.stderr)
        return 0
    try:
        payload = json.load(sys.stdin)
        code, text = verdict(payload) if isinstance(payload, dict) else (0, "")
    except Exception:  # noqa: BLE001  (a parse or read error must never block a read)
        return 0
    if text:
        print(text, file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main())
