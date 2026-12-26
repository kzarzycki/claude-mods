#!/usr/bin/env python3
"""Cut a long pytest, ruff or `git diff --stat` output down to its failures (#5183). Stdlib only.

    set -o pipefail; COMMAND 2>&1 | condense_output.py     pipefail keeps COMMAND's exit code
    condense_output.py LOG [--max-bytes N] [--spill-dir DIR]

Output of at most --max-bytes (8192) passes through unchanged. Longer output is written whole to a
spill file, and what is printed, within --max-bytes, ends with that file's path. Exit 0, or 2 for a LOG
it can't read. The guards skill's SKILL.md, Output condenser, has what each kind keeps.
"""

from __future__ import annotations

import argparse
import re
import sys
import tempfile
from pathlib import Path

MAX_BYTES = 8192
LINE_CHARS = 400  # one assertion diff or base64 blob must not take the whole budget
TAIL_LINES = 5  # kept whatever was recognized: a later step of the same command may have failed
ERROR_LINES = 8  # `E` lines kept per failure
STAT_FILES = 40

ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")

SECTION = re.compile(r"^={3,} (.*?) ={3,}$")
BLOCK = re.compile(r"^_{3,} (.*?) _{3,}$")
LOCATION = re.compile(r"^\S[^:]*\.py:\d+:")
# the last line of a run: `== 1 failed, 2 passed in 0.5s ==`, or bare under -q
RESULT = re.compile(
    r"^(=+ )?(no tests ran|\d+ (passed|failed|errors?|skipped|deselected|xfailed|xpassed))\b"
    r".* in [\d.]+s"
)

CONCISE = re.compile(r"^\S.*?:\d+:\d+: ([A-Z]+\d+|invalid-syntax)\b")
HEADLINE = re.compile(r"^(?:([A-Z]+\d+)|invalid-syntax:)( .*)$")
ARROW = re.compile(r"^\s*--> (.+:\d+:\d+)$")
RUFF_TOTAL = re.compile(
    r"^(Found \d+ errors?|\[\*\] \d+ fixable|Would reformat: |\d+ files? would be reformatted|ruff failed)"
)

STAT_ROW = re.compile(r"^ (.+?) +\| +(\d+|Bin\b.*?)(?: [+-]+)?$")
STAT_TOTAL = re.compile(r"^ \d+ files? changed")


def pytest_block(title: str, body: list[str]) -> list[str]:
    errors = [line for line in body if line.startswith("E ")]
    where = [line for line in body if LOCATION.match(line)]
    source = [line for line in body if line.startswith(">")]
    if not errors and not where:  # --tb=native, a timeout dump: no shape to rely on
        return [title, *body[-ERROR_LINES:]]
    more = len(errors) - ERROR_LINES
    cut = [f"E   ... {more} more lines"] if more > 0 else []
    return [title, *source[:1], *errors[:ERROR_LINES], *cut, *where[-3:]]


def pytest_lines(lines: list[str]) -> list[str]:
    found: list[str] = []
    title, body = "", []
    failing = summary = False

    def close() -> None:
        nonlocal title, body
        if title:
            found.extend(pytest_block(title, body))
        title, body = "", []

    for line in lines:
        section, block = SECTION.match(line), BLOCK.match(line)
        if section or RESULT.match(line):
            close()
            name = section.group(1) if section else ""
            failing = name in ("FAILURES", "ERRORS")
            summary = name == "short test summary info"
            if failing or summary or RESULT.match(line):
                found.append(line)
        elif failing and block:
            close()
            title = line
        elif title:
            body.append(line)
        elif summary:
            found.append(line)
    close()
    return found


def ruff_lines(lines: list[str]) -> list[str]:
    found: list[str] = []
    headline = ""
    for line in lines:
        arrow = ARROW.match(line)
        if CONCISE.match(line) or RUFF_TOTAL.match(line):
            found.append(line)
        elif HEADLINE.match(line):
            headline = line
        elif arrow and headline:  # the full format, folded to the concise one
            found.append(f"{arrow.group(1)}: {headline}")
            headline = ""
    return found


def stat_lines(lines: list[str]) -> list[str]:
    totals = [line for line in lines if STAT_TOTAL.match(line)]
    if not totals:
        return []
    rows = [match for match in map(STAT_ROW.match, lines) if match]
    rows.sort(key=lambda row: int(row[2]) if row[2].isdigit() else 0, reverse=True)
    found = totals + [f" {row[1].rstrip()} | {row[2]}" for row in rows[:STAT_FILES]]
    if len(rows) > STAT_FILES:
        found.append(f" ... {len(rows) - STAT_FILES} more files, each with fewer changed lines")
    return found


def size(lines: list[str]) -> int:
    return sum(len(line.encode()) + 1 for line in lines)


def fit(lines: list[str], budget: int) -> list[str]:
    """`lines` within `budget` bytes: the start and, with the larger share, the end."""
    lines = [line if len(line) <= LINE_CHARS else line[:LINE_CHARS] + " ..." for line in lines]
    if size(lines) <= budget:
        return lines
    budget -= 40  # the omission line
    head: list[str] = []
    used = 0
    for line in lines:
        used += len(line.encode()) + 1
        if used > budget * 2 // 5:
            break
        head.append(line)
    tail: list[str] = []
    used = size(head)
    for line in reversed(lines[len(head) :]):
        used += len(line.encode()) + 1
        if used > budget:
            break
        tail.append(line)
    omitted = len(lines) - len(head) - len(tail)
    return [*head, f"... {omitted} lines omitted ...", *reversed(tail)]


def condense(text: str, budget: int) -> list[str]:
    lines = ANSI.sub("", text).replace("\r\n", "\n").rstrip("\n").split("\n")
    # every kind that matches, since one command often runs ruff and then pytest
    found = [*ruff_lines(lines), *pytest_lines(lines), *stat_lines(lines)]
    if not found:
        return fit(lines, budget)
    seen = set(found)
    last = [line for line in lines[-TAIL_LINES:] if line.strip() and line not in seen]
    if last and not all(STAT_ROW.match(line) for line in last):
        found += ["--- last lines ---", *last]
    return fit(found, budget)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("log", nargs="?", help="a saved output; stdin without one")
    parser.add_argument("--max-bytes", type=int, default=MAX_BYTES)
    parser.add_argument("--spill-dir", help="where the whole output goes (default: the temp dir)")
    args = parser.parse_args(argv)
    try:
        raw = Path(args.log).read_bytes() if args.log else sys.stdin.buffer.read()
    except OSError as error:
        print(f"condense_output: {error}", file=sys.stderr)
        return 2
    out = sys.stdout.buffer
    if len(raw) <= args.max_bytes:
        out.write(raw)
        return 0
    try:
        with tempfile.NamedTemporaryFile(
            prefix="condense-", suffix=".log", dir=args.spill_dir, delete=False
        ) as spill:
            spill.write(raw)
    except OSError as error:  # nowhere to keep it whole, so nothing is dropped
        print(f"condense_output: no spill file ({error}); printing all", file=sys.stderr)
        out.write(raw)
        return 0
    footer = f"[condensed from {len(raw)} bytes; full output: {spill.name}]"
    body = condense(raw.decode("utf-8", "replace"), args.max_bytes - len(footer.encode()) - 1)
    out.write(("\n".join([*body, footer]) + "\n").encode())
    return 0


if __name__ == "__main__":
    sys.exit(main())
