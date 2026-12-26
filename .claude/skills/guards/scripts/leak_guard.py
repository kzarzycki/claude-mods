#!/usr/bin/env python3
"""leak_guard.py: refuse text that leaks a local home path or a private term into a public place (#4937).

Two high-precision rules, nothing else (it is no general linter):

- ``home-path``: a hardcoded home directory, ``/Users/<name>/...`` or ``/home/<name>/...``. A placeholder name
  (``user``, ``<name>``, ``$USER``, ...) and the names ``leak_allow_homes`` lists are no leak.
- ``private-term``: a term of the deny list, one per line (``#`` starts a comment), the plain-text format of the
  gatekeeper's ``denylist.py`` (matched the same way: ignoring case, at word boundaries). The list is the file the
  environment variable ``LOOP_DENY_LIST`` names plus the files ``leak_denylist:`` names in ``.agents/guards.yml``
  layers; with none, only ``home-path`` runs. A list that is named but can't be read is a hit, since an unread list
  would let everything through.

Modes (the default is ``--staged``)::

    leak_guard.py [--staged]            the staged blobs of the repository at the current directory
    leak_guard.py PATH...               these files
    leak_guard.py --diff [FILE]         the added lines of a unified diff (stdin when no FILE)
    leak_guard.py --text TEXT|-         this text (``-`` is stdin)
    leak_guard.py --hook                a Claude Code PreToolUse hook on Bash: the call's JSON on stdin, exit 2 to
                                        refuse an outbound ``gh`` post whose title or body leaks

Each hit prints ``file:line:col: [rule] why - fix`` and the exit code is 1 (2 in ``--hook`` mode). A binary file is
skipped. A line carrying ``leak-guard: allow`` is exempt. ``leak_guard: off`` in ``.agents/guards.yml`` (or
``guards.local.yml``, or their home copies) turns the guard off, and it follows only that key (#4595). Stdlib
only, Python 3.9+, imports nothing of the gatekeeper: it runs from git's hook and the hook wrapper alike.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _guard_common import (
    HEREDOC,
    SHELL_DEPTH,
    git,
    guard_off,
    guards_layers,
    repo_root,
    segments,
    shell_string,
    strip_leading,
)

SWITCH = "leak_guard"
DENY_LIST = "LOOP_DENY_LIST"
ALLOW_MARKER = "leak-guard: allow"
# a chat link (`<scheme>://<host>[:port]/c/<32 hex id>`) may be posted, as denylist.py allows
CHAT_LINK = re.compile(r"\b[a-z][a-z0-9+.-]*://[^\s/<>()\[\]]+/c/[0-9a-f]{32}\b", re.IGNORECASE)
HOME_PATH = re.compile(r"(?<![\w.~$-])(?<![\w.~$-]/)/(?:Users|home)/([A-Za-z0-9][A-Za-z0-9._-]*)/")
# names that stand for "someone", not a person: no leak
PLACEHOLDER_HOMES = {
    "user", "username", "name", "you", "me", "example", "foo", "bar", "runner", "yourname", "your-name",
    "someone", "alice-example",
}  # fmt: skip
BINARY_PROBE = 8000
MAX_BYTES = 2_000_000
WHY = {
    "home-path": "a hardcoded home path names a local user and machine layout",
    "private-term": "a deny-list term must not appear in a public repo or post",
}
FIX = {
    "home-path": "write a repo-relative path or `~`, or mark the line `leak-guard: allow`",
    "private-term": "describe it generically, or mark the line `leak-guard: allow`",
}


def _scalar(value: str) -> str:
    value = re.sub(r"\s+#.*$", "", value).strip()
    if len(value) > 1 and value[0] == value[-1] and value[0] in "'\"":
        value = value[1:-1]
    return value


def layer_values(root: Path | None, key: str) -> list[str]:
    """The values ``key`` has across the guards.yml layers, highest first: a scalar (``key: value``) or a flow list
    (``key: [a, b]``), read line by line with no YAML. Layers add up (a list is a union), except that this reader never
    treats an unreadable line as a value."""
    if root is None:
        return []
    out: list[str] = []
    for path in guards_layers(root):
        try:
            text = path.read_text(errors="replace")
        except OSError:
            continue
        for line in text.splitlines():
            found = re.match(rf"^{re.escape(key)}[ \t]*:(.*)$", line)
            if not found:
                continue
            value = _scalar(found.group(1))
            if value.startswith("[") and value.endswith("]"):
                out += [_scalar(v) for v in value[1:-1].split(",") if _scalar(v)]
            elif value:
                out.append(value)
    return out


class Denylist:
    """The terms to refuse; ``error`` is set when a named list can't be read."""

    def __init__(self, root: Path | None, environ=None) -> None:
        environ = os.environ if environ is None else environ
        self.terms: list[str] = []
        self.error: str | None = None
        named = [environ[DENY_LIST]] if environ.get(DENY_LIST) else []
        named += [
            str(root / v) if root and not os.path.isabs(os.path.expanduser(v)) else v
            for v in layer_values(root, "leak_denylist")
        ]
        for where in named:
            try:
                lines = Path(where).expanduser().read_text().splitlines()
            except OSError as exc:
                self.error = f"the deny list {where} can't be read ({exc.strerror})"
                continue
            self.terms += [t for line in lines if (t := line.split("#", 1)[0].strip())]
        self.patterns = [
            (t, re.compile(rf"(?<!\w){re.escape(t)}(?!\w)", re.IGNORECASE)) for t in self.terms
        ]


def scan_line(line: str, deny: Denylist, allow_homes: set[str]) -> list[tuple[int, str, str]]:
    """The hits ``(column, rule, matched text)`` in one line, columns from 1; none for a line with the allow marker."""
    if ALLOW_MARKER in line:
        return []
    hits: list[tuple[int, str, str]] = []
    for m in HOME_PATH.finditer(line):
        name = m.group(1).lower()
        if name in PLACEHOLDER_HOMES or name in allow_homes:
            continue
        hits.append((m.start() + 1, "home-path", m.group(0).rstrip("/")))
    plain = CHAT_LINK.sub(lambda m: " " * len(m.group(0)), line)  # same length, so columns hold
    for term, pattern in deny.patterns:
        for m in pattern.finditer(plain):
            hits.append((m.start() + 1, "private-term", term))
    return sorted(hits)


def scan_text(
    text: str, name: str, deny: Denylist, allow_homes: set[str], only: set[int] | None = None
) -> list[str]:
    """The report lines for ``text``; ``only`` limits it to those line numbers (a diff's added lines)."""
    out = []
    for number, line in enumerate(text.splitlines(), 1):
        if only is not None and number not in only:
            continue
        for col, rule, what in scan_line(line, deny, allow_homes):
            out.append(f"{name}:{number}:{col}: [{rule}] {WHY[rule]} ({what}) - {FIX[rule]}")
    return out


def decode(data: bytes) -> str | None:
    """The text of ``data``, or None for a binary or oversized file."""
    if b"\0" in data[:BINARY_PROBE] or len(data) > MAX_BYTES:
        return None
    return data.decode("utf-8", errors="replace")


def scan_diff(diff: str, deny: Denylist, allow_homes: set[str]) -> list[str]:
    """Report lines for the lines a unified diff adds, named by their file and their line in the new file."""
    out: list[str] = []
    name, number = "<diff>", 0
    for line in diff.splitlines():
        if line.startswith("+++ "):
            name = line[4:].split("\t")[0]
            name = name.removeprefix("b/")
        elif line.startswith("@@"):
            m = re.search(r"\+(\d+)", line)
            number = int(m.group(1)) if m else 0
        elif line.startswith("+") and not line.startswith("+++"):
            for col, rule, what in scan_line(line[1:], deny, allow_homes):
                out.append(f"{name}:{number}:{col}: [{rule}] {WHY[rule]} ({what}) - {FIX[rule]}")
            number += 1
        elif line.startswith(" "):
            number += 1
    return out


# --- outbound gh posts (the hook) -------------------------------------------------------------------------

POST_VERBS = {
    "issue": {"create", "edit", "comment", "new"},
    "pr": {"create", "edit", "comment", "review", "new"},
}
TEXT_FLAGS = {"--body", "-b", "--title", "-t", "--message", "-m"}
FILE_FLAGS = {"--body-file", "-F"}


def gh_post_words(words: list[str]) -> list[str] | None:
    """The words after ``gh`` when ``words`` posts text to GitHub (``issue``/``pr`` create, edit, comment, review; ``api``
    with a field or ``--input``), else None."""
    words, _, _ = strip_leading(words, None)
    if len(words) < 2 or Path(words[0]).name != "gh":
        return None
    rest = [w for w in words[1:]]
    positional = [w for w in rest if not w.startswith("-")]
    if positional and positional[0] in POST_VERBS and len(positional) > 1:
        return rest if positional[1] in POST_VERBS[positional[0]] else None
    if positional and positional[0] == "api":
        fields = {"-f", "-F", "--field", "--raw-field", "--input"}
        long = ("--field=", "--raw-field=", "--input=")
        return rest if any(w in fields or w.startswith(("-f", "-F") + long) for w in rest) else None
    return None


def outbound_texts(command: str, cwd: Path, depth: int = 0) -> list[tuple[str, str]]:
    """``(name, text)`` for each outbound ``gh`` post in ``command``: the post's own words and any body file it reads,
    plus the here-document bodies of a command that has such a post (a ``--body "$(cat <<EOF ...)"``). Words of other
    commands, a ``cd`` path among them, are never read."""
    try:
        parts = segments(command)
    except ValueError:
        return []
    found: list[tuple[str, str]] = []
    posts = False
    here: Path | None = cwd  # the directory a relative body file is read from, moved by each `cd`
    for words in parts:
        _, _, here_now = strip_leading(words, here)
        here, there = here_now, here_now
        if depth < SHELL_DEPTH and (inner := shell_string(words)):
            found += outbound_texts(inner, cwd, depth + 1)
        if (post := gh_post_words(words)) is None:
            continue
        posts = True
        found.append(("gh command", "\n".join(post)))
        for i, word in enumerate(post):
            value = None
            if word in FILE_FLAGS or word == "--input":
                value = post[i + 1] if i + 1 < len(post) else None
            elif word.startswith(("--body-file=", "--input=")):
                value = word.split("=", 1)[1]
            elif word.startswith(("--field=", "--raw-field=")) and "=@" in word or "=@" in word:
                value = word.split("=@", 1)[1]
            elif word in ("-f", "-F") and i + 1 < len(post) and "=@" in post[i + 1]:
                value = post[i + 1].split("=@", 1)[1]
            if value and value != "-":
                path = Path(os.path.expanduser(value))
                if not path.is_absolute():
                    if there is None:  # a `cd` to a place it can't know: the file can't be found
                        continue
                    path = there / path
                try:
                    if (text := decode(path.read_bytes())) is not None:
                        found.append((value, text))
                except OSError:
                    pass
    if posts:
        found += [("heredoc", body) for body in heredoc_bodies(command)]
    return found


def heredoc_bodies(command: str) -> list[str]:
    bodies: list[str] = []
    ending: str | None = None
    current: list[str] = []
    for line in command.split("\n"):
        if ending is not None:
            if line.strip() == ending:
                bodies.append("\n".join(current))
                ending, current = None, []
            else:
                current.append(line)
            continue
        if found := HEREDOC.search(line.replace("<<<", "   ")):
            ending = found.group(2)
    return bodies


def hook_verdict(payload: dict) -> tuple[int, str]:
    """``(2, <refusal>)`` for a Bash call that posts a leak to GitHub, else ``(0, "")``."""
    if payload.get("tool_name", "Bash") != "Bash":
        return 0, ""
    command = (payload.get("tool_input") or {}).get("command")
    if not isinstance(command, str) or "gh" not in command:
        return 0, ""
    cwd = Path(payload.get("cwd") or os.getcwd())
    if guard_off(cwd, SWITCH):
        return 0, ""
    root = repo_root(cwd)
    deny = Denylist(root)
    allow_homes = {h.lower() for h in layer_values(root, "leak_allow_homes")}
    lines: list[str] = []
    for name, text in outbound_texts(command, cwd):
        lines += scan_text(text, name, deny, allow_homes)
    if deny.error and not lines and outbound_texts(command, cwd):
        lines.append(f"leak_guard: {deny.error}, so nothing is posted")
    if not lines:
        return 0, ""
    head = "leak_guard: refused an outbound `gh` post that leaks (public text keeps its first version in GitHub's history):"
    tail = f"Turn it off with `{SWITCH}: off` in .agents/guards.yml if this is no leak."
    return 2, "\n".join([head, *lines, tail])


# --- cli ------------------------------------------------------------------------------------------------------


def staged_files(cwd: Path) -> list[tuple[str, bytes]]:
    import subprocess

    names = git(cwd, "diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z").stdout
    out = []
    for name in [n for n in names.split("\0") if n]:
        blob = subprocess.run(
            ["git", "show", f":{name}"], cwd=cwd, capture_output=True, check=False
        ).stdout
        out.append((name, blob))
    return out


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if "--hook" in args:
        try:
            payload = json.load(sys.stdin)
            code, line = hook_verdict(payload) if isinstance(payload, dict) else (0, "")
        except Exception:  # noqa: BLE001  (a parse bug must never block a command)
            return 0
        if line:
            print(line, file=sys.stderr)
        return code
    cwd = Path.cwd()
    if guard_off(cwd, SWITCH):
        return 0
    root = repo_root(cwd)
    deny = Denylist(root)
    allow_homes = {h.lower() for h in layer_values(root, "leak_allow_homes")}
    hits: list[str] = []
    if args[:1] == ["--text"] and len(args) == 2:
        text = sys.stdin.read() if args[1] == "-" else args[1]
        hits = scan_text(text, "<text>", deny, allow_homes)
    elif args[:1] == ["--diff"]:
        data = Path(args[1]).read_text(errors="replace") if len(args) > 1 else sys.stdin.read()
        hits = scan_diff(data, deny, allow_homes)
    else:
        paths = [a for a in args if a != "--staged"]
        if paths:
            files = []
            for p in paths:
                try:
                    files.append((p, Path(p).read_bytes()))
                except OSError as exc:
                    print(f"leak_guard: {p}: {exc.strerror}", file=sys.stderr)
        else:
            files = staged_files(cwd)
        for name, data in files:
            if (text := decode(data)) is not None:
                hits += scan_text(text, name, deny, allow_homes)
    if deny.error:
        hits.append(f"leak_guard: {deny.error}, so private terms were not checked")
    for hit in hits:
        print(hit)
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main())
