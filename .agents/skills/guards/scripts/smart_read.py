#!/usr/bin/env python3
"""Read one symbol of a source file instead of the whole file (#4942). Stdlib only, no index.

    smart_read.py --list FILE                            the outline, one `line: kind name` each
    smart_read.py FILE SYMBOL [--context N] [--max-lines N]
                                                         `path:start-end`, then those lines, numbered

SYMBOL is a bare name (`save`), a qualified one (`Store.save`) or its tail; every match is printed.
Exit 0 found, 1 no such symbol, 2 a file it can't read or a language it doesn't know. The guards
skill's SKILL.md, Smart reader, has the languages and limits.
"""

from __future__ import annotations

import argparse
import gc
import os
import re
import sys
import warnings
from bisect import bisect_right
from collections import namedtuple
from pathlib import Path

# start and end are 1-based, decorators and attributes included; line is the one that names it; name is
# qualified (Outer.inner). A namedtuple, not typing's: its import is a fifth of a run.
Symbol = namedtuple("Symbol", "start end line kind name")


# --- Python -----------------------------------------------------------------------------------


def python_symbols(text: str) -> list[Symbol]:
    import ast  # only a Python file pays for it

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", SyntaxWarning)  # the file's own, not ours
        tree = ast.parse(text)
    found: list[Symbol] = []

    def walk(node, prefix: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                name = prefix + child.name
                kind = "class" if isinstance(child, ast.ClassDef) else "func"
                start = min([child.lineno] + [d.lineno for d in child.decorator_list])
                found.append(Symbol(start, child.end_lineno or start, child.lineno, kind, name))
                walk(child, name + ".")
            elif isinstance(child, (ast.stmt, ast.excepthandler)) or (
                type(child).__name__ == "match_case"
            ):
                walk(child, prefix)

    walk(tree, "")
    return found


# --- brace languages: blank out comments and literals, then match declarations and braces ------

LANGUAGES = {
    ".swift": "swift",
    ".ts": "js",
    ".tsx": "js",
    ".js": "js",
    ".jsx": "js",
    ".go": "go",
    ".rs": "rust",
    ".c": "c",
    ".cpp": "c",
    ".java": "java",
    ".kt": "kotlin",
}
NESTED_COMMENTS = {"swift", "rust", "kotlin"}
# the next place where code may stop being code
TOKEN = re.compile(r"//|/\*|[\"'`/]|[{}()]")
BLOCK = re.compile(r"/\*|\*/")
# a `/` after one of these starts a JavaScript regex literal, not a division
REGEX_AFTER = set("(,=:[!&|?{;+-*%^~")
REGEX_WORDS = re.compile(r"(?:^|[^\w.$])(?:return|typeof|case|yield|await|delete|in|of)$")
REGEX_BODY = re.compile(r"/(?:\\.|\[(?:\\.|[^\]\\\n])*\]|[^/\\\[\n])+/")
CHAR_LITERAL = re.compile(r"'(?:\\[^'\n]{1,10}|[^\\'\n])'")


def _blank(piece: str) -> str:
    return re.sub(r"[^\n]", " ", piece)


class _Masker:
    """`text` with the insides of comments and string literals turned to spaces, offsets kept."""

    def __init__(self, text: str, lang: str) -> None:
        self.text, self.lang = text, lang
        self.out: list[str] = []
        self.done = 0  # text before here is in `out`

    def blank(self, start: int, end: int) -> None:
        self.out.append(self.text[self.done : start])
        self.out.append(_blank(self.text[start:end]))
        self.done = end

    def run(self) -> str:
        self.code(0, None)
        self.out.append(self.text[self.done :])
        return "".join(self.out)

    def code(self, pos: int, closer: str | None, depth: int = 0) -> int:
        """Scan code from `pos`; inside an interpolation, return just past its `closer`."""
        text, lang = self.text, self.lang
        opener = {"}": "{", ")": "("}.get(closer or "")
        nested = 0
        while True:
            found = TOKEN.search(text, pos)
            if not found:
                return len(text)
            token, at = found[0], found.start()
            pos = found.end()
            if token == "//":
                end = text.find("\n", at)
                pos = len(text) if end < 0 else end
                self.blank(at, pos)
            elif token == "/*":
                pos = self.block_end(at)
                self.blank(at, pos)
            elif token == '"':
                pos = self.double(at, depth)
            elif token == "'":
                pos = self.single(at)
            elif token == "`":
                pos = self.backtick(at, depth)
            elif token == "/":
                if lang == "js" and self.regex_here(at):
                    body = REGEX_BODY.match(text, at)
                    if body:
                        self.blank(at + 1, body.end() - 1)
                        pos = body.end()
            elif token == opener:
                nested += 1
            elif token == closer:
                if not nested:
                    return pos
                nested -= 1

    def block_end(self, at: int) -> int:
        if self.lang not in NESTED_COMMENTS:
            end = self.text.find("*/", at + 2)
            return len(self.text) if end < 0 else end + 2
        depth, pos = 0, at
        while True:
            found = BLOCK.search(self.text, pos)
            if not found:
                return len(self.text)
            depth += 1 if found[0] == "/*" else -1
            pos = found.end()
            if not depth:
                return pos

    def regex_here(self, at: int) -> bool:
        before = self.text[max(0, at - 40) : at].rstrip()
        return not before or before[-1] in REGEX_AFTER or bool(REGEX_WORDS.search(before))

    def raw_until(self, start: int, body: int, end_mark: str) -> int:
        end = self.text.find(end_mark, body)
        stop = len(self.text) if end < 0 else end
        self.blank(body, stop)
        return len(self.text) if end < 0 else end + len(end_mark)

    def double(self, at: int, depth: int) -> int:
        text, lang = self.text, self.lang
        hashes = 0
        while at - hashes > 0 and text[at - hashes - 1] == "#":
            hashes += 1
        if lang == "rust":
            lead = at - hashes - 1
            if lead >= 0 and text[lead] == "r":
                return self.raw_until(at, at + 1, '"' + "#" * hashes)
        if lang == "c" and at and text[at - 1] == "R":
            opening = re.compile(r'"([^()\\\s]{0,16})\(').match(text, at)
            if opening:
                return self.raw_until(at, opening.end(), ")" + opening[1] + '"')
        hashes = hashes if lang == "swift" else 0
        triple = text.startswith('"""', at) and lang in ("swift", "kotlin", "java")
        quote = ('"""' if triple else '"') + "#" * hashes
        escape = None if lang == "kotlin" and triple else "\\" + "#" * hashes
        interpolation = (
            (escape + "(", ")")
            if lang == "swift" and escape
            else ("${", "}")
            if lang == "kotlin"
            else None
        )
        start = pos = at + (3 if triple else 1)
        single_line = not triple and lang not in ("rust", "kotlin")
        marks = [quote] + [m for m in (interpolation and interpolation[0], escape) if m]
        marks += ["\n"] if single_line else []
        stop = re.compile("|".join(map(re.escape, marks)))
        while found := stop.search(text, pos):
            mark, here = found[0], found.start()
            if mark == quote:
                self.blank(start, here)
                return found.end()
            if interpolation and mark == interpolation[0] and depth < 20:
                self.blank(start, here)
                pos = start = self.code(found.end(), interpolation[1], depth + 1)
            elif mark == "\n":
                return at + 1  # no string: a quote in JSX text, say
            else:  # an escape takes the next character with it
                pos = found.end() + (mark == escape)
        return at + 1

    def single(self, at: int) -> int:
        text, lang = self.text, self.lang
        if lang == "swift":
            return at + 1
        if lang in ("rust", "go", "c", "java", "kotlin"):
            literal = CHAR_LITERAL.match(text, at)
            if not literal:
                return at + 1  # a lifetime, a digit separator
            self.blank(at + 1, literal.end() - 1)
            return literal.end()
        if at and text[at - 1].isalnum():  # an apostrophe in JSX text
            return at + 1
        pos = at + 1
        while pos < len(text) and text[pos] != "\n":
            if text[pos] == "\\":
                pos += 2
            elif text[pos] == "'":
                self.blank(at + 1, pos)
                return pos + 1
            else:
                pos += 1
        return at + 1

    def backtick(self, at: int, depth: int) -> int:
        text = self.text
        if self.lang == "go":
            return self.raw_until(at, at + 1, "`")
        if self.lang != "js":  # a quoted identifier
            return at + 1
        start = pos = at + 1
        while pos < len(text):
            if text[pos] == "`":
                self.blank(start, pos)
                return pos + 1
            if text[pos] == "\\":
                pos += 2
            elif text.startswith("${", pos) and depth < 20:
                self.blank(start, pos)
                pos = start = self.code(pos + 2, "}", depth + 1)
            else:
                pos += 1
        self.blank(start, len(text))
        return len(text)


CONTAINERS = {
    "class",
    "struct",
    "enum",
    "protocol",
    "interface",
    "actor",
    "extension",
    "trait",
    "impl",
    "namespace",
    "object",
    "record",
    "union",
}
TYPE_WORDS = {
    "swift": "class|struct|enum|protocol|actor|extension",
    "js": "class|interface|enum|namespace",
    "rust": "struct|enum|trait|union|mod",
    "c": "class|struct|enum|union|namespace",
    "java": "class|interface|enum|record",
    "kotlin": "class|interface|object",
}
FUNC_WORDS = {
    "swift": r"\bfunc[ \t]+`?(?P<name>[^\s(<`]+)",
    "js": r"\bfunction\b[ \t]*\*?[ \t]*(?P<name>[\w$]+)",
    "go": r"^func[ \t]+(?:\([^)\n]*?(?P<recv>\w+)(?:\[[^\]\n]*\])?\)[ \t]*)?(?P<name>\w+)",
    "rust": r"\bfn[ \t]+(?P<name>\w+)",
    "kotlin": r"\bfun[ \t]+(?:<[^>\n]*>[ \t]*)?(?:(?P<recv>\w+)(?:<[^>\n]*>)?\??\.)?(?P<name>\w+)",
}
NOT_NAMES = {
    "if",
    "for",
    "while",
    "switch",
    "catch",
    "return",
    "else",
    "do",
    "sizeof",
    "new",
    "throw",
    "func",
    "var",
    "let",
    "fun",
    "val",
    "synchronized",
}
JS_MODIFIERS = (
    r"(?:(?:public|private|protected|static|readonly|abstract|override|async|get|set|declare|export"
    r"|default)[ \t]+)*"
)
PATTERNS: dict[str, list[tuple[str, str]]] = {
    "js": [
        (
            "func",
            (
                r"\b(?:const|let|var)[ \t]+(?P<name>[\w$]+)[ \t]*(?::[^=\n]+)?=[ \t\n]*(?:async[ \t]+)?"
                r"(?=function\b|\([^()]*(?:\([^()]*\)[^()]*)*\)[ \t]*(?::[^=\n]+)?=>|[\w$]+[ \t]*=>)"
            ),
        ),
        ("type", r"^[ \t]*(?:export[ \t]+)?type[ \t]+(?P<name>[\w$]+)[^=\n]*="),
    ],
    "go": [("", r"^type[ \t]+(?P<name>\w+)(?:\[[^\]\n]*\])?[ \t]+(?P<kind>struct|interface)\b")],
    "rust": [
        (
            "impl",
            (
                r"^[ \t]*(?:unsafe[ \t]+)?impl\b(?:<[^{\n]*?>)?[ \t]+(?:[^{\n]*?[ \t]for[ \t]+)?"
                r"(?:\w+::)*(?P<name>\w+)"
            ),
        )
    ],
    "swift": [
        (
            "func",
            (
                r"^[ \t]*(?:(?:@\w+(?:\([^)\n]*\))?|public|private|internal|fileprivate|open|override"
                r"|required|convenience|nonisolated|static|class)[ \t]+)*(?P<name>init|deinit|subscript)"
                r"(?=[ \t]*[?!]?[ \t]*[(<{])"
            ),
        )
    ],
}
# declarations with no keyword: only directly inside a type (or, outside JavaScript, at top level)
METHODS = {
    "js": rf"^[ \t]*{JS_MODIFIERS}\*?#?(?P<name>[\w$]+)\??[ \t]*(?:<[^()\n]*>)?\(",
    "c": r"^[ \t]*(?:(?![ \t]*(?:return|else|new|throw|case|goto|using|typedef)\b)[\w:<>,\[\]*&~ \t]+?"
    r"[ \t*&\n]+)?(?P<name>(?:\w+(?:<[^()\n]*?>)?::)*~?\w+)[ \t]*\(",
    "java": r"^[ \t]*(?:@\w+(?:\([^)\n]*\))?[ \t]+)*(?:[\w<>,\[\]?.]+[ \t]+|<[^()\n]*>[ \t]*)*"
    r"(?P<name>\w+)[ \t]*\(",
}
STRUCTURE = re.compile(r"[{}()\[\];\n]|=>")
NEXT_DECLARATION = re.compile(
    r"[ \t\n]*(?:\}|@\w|(?:(?:public|private|protected|internal|fileprivate|override|static|mutating|open"
    r"|abstract|final|data|sealed|suspend|inline)[ \t]+)*"
    r"(?:func|fun|var|val|let|init|associatedtype|typealias|case|class|struct|object|interface)\b)"
)
ATTRIBUTE_LINE = re.compile(r"[ \t]*(?:@|#\[|template\b)")


def _brace_pairs(masked: str) -> dict[int, int]:
    pairs, stack = {}, []
    for found in re.finditer(r"[{}]", masked):
        if found[0] == "{":
            stack.append(found.start())
        elif stack:
            pairs[stack.pop()] = found.start()
    return pairs


def _trimmed(masked: str, at: int) -> int:
    """The offset of the last non-blank character before `at`."""
    while at > 0 and masked[at - 1].isspace():
        at -= 1
    return at - 1


def _body(masked: str, pos: int, pairs: dict[int, int], kind: str, lang: str):
    """`(open brace or None, last offset)` of the declaration whose name ends at `pos`; None
    when what follows is no declaration (a call)."""
    depth, arrow = 0, False
    last = len(masked) - 1
    while True:
        found = STRUCTURE.search(masked, pos)
        if not found:
            return None, last
        token, at = found[0], found.start()
        pos = found.end()
        if token in ("(", "["):
            depth += 1
        elif token in (")", "]"):
            depth -= 1
            if depth < 0:
                return None
        elif depth:
            continue
        elif token == "=>":
            arrow = True
        elif token == "{":
            before = masked[max(0, at - 200) : at].rstrip()
            # a brace inside the signature: a return type's object or an empty struct{}
            typed = kind == "func" and (
                (before[-1:] in (":", "<", "|", "&", ",") and lang == "js")
                or (lang == "go" and re.search(r"\b(?:struct|interface)$", before))
            )
            if typed and at in pairs:
                pos = pairs[at] + 1
                continue
            return at, pairs.get(at, last)
        elif token == ";":
            return None, at
        elif token == "}":
            return None, _trimmed(masked, at)
        elif token == "\n":
            if kind == "type" or (
                arrow and not masked[max(0, at - 200) : at].rstrip().endswith("=>")
            ):
                if not re.match(r"[ \t\n]*[.?:|&{+]", masked[pos : pos + 200]):
                    return None, at - 1
            elif lang in ("swift", "kotlin", "go") and NEXT_DECLARATION.match(masked, pos):
                return None, at - 1


def brace_symbols(text: str, lang: str) -> list[Symbol]:
    masked = _Masker(text, lang).run().rstrip()  # offsets hold; an open body ends on real text
    pairs = _brace_pairs(masked)
    starts = [0] + [m.end() for m in re.finditer("\n", text)]
    lines = masked.split("\n")

    def line_of(offset: int) -> int:
        return bisect_right(starts, offset)

    patterns = list(PATTERNS.get(lang, []))
    if lang in TYPE_WORDS:
        patterns.append(
            (
                "",
                rf"\b(?P<kind>{TYPE_WORDS[lang]})[ \t]+(?!(?:class|func|var|let)\b)(?P<name>[\w.]+)",
            )
        )
    if lang in FUNC_WORDS:
        patterns.append(("func", FUNC_WORDS[lang]))
    if lang in METHODS:
        patterns.append(("method", METHODS[lang]))

    candidates = []
    for kind, pattern in patterns:
        for found in re.finditer(pattern, masked, re.MULTILINE):
            candidates.append((found.start("name"), kind == "method", kind, found))
    candidates.sort(key=lambda c: (c[0], c[1]))

    found_symbols: list[Symbol] = []
    open_bodies: list[tuple[int, int, str, str]] = []  # open brace, close, kind, qualified name
    seen: set[int] = set()
    for at, is_method, kind, found in candidates:
        name = found["name"]
        if at in seen or name in NOT_NAMES:
            continue
        while open_bodies and open_bodies[-1][1] < at:
            open_bodies.pop()
        parent = open_bodies[-1] if open_bodies else None
        kind = kind or found["kind"]
        if is_method:
            if parent and parent[2] not in CONTAINERS:
                continue  # a call inside a function's body
            if lang == "js" and not parent:
                continue
            kind = "func"
        # C: `struct point make(void)` uses a type, it declares none
        if (
            lang == "c"
            and kind in ("struct", "enum", "union", "class")
            and not re.match(
                r"[ \t\n]*(?:final[ \t\n]*)?(?:\{|:(?!:))", masked[found.end() :][:200]
            )
        ):
            continue
        body = _body(masked, found.end("name"), pairs, kind, lang)
        if body is None or (is_method and body[0] is None and not parent):
            continue
        opened, last = body
        seen.add(at)
        short = name.replace("::", ".")
        short = re.sub(r"<[^.]*>", "", short)
        receiver = found.groupdict().get("recv")
        if receiver:
            short = f"{receiver}.{short}"
        qualified = f"{parent[3]}.{short}" if parent else short
        first = line = line_of(at)
        while first > 1 and ATTRIBUTE_LINE.match(lines[first - 2]):
            first -= 1
        # a return type on the line above (C)
        first = min(first, line_of(found.start() + len(found[0]) - len(found[0].lstrip())))
        end = line_of(max(last, at))
        if kind != "impl" and kind != "extension" or opened is not None:
            found_symbols.append(Symbol(first, end, line, kind, qualified))
        if opened is not None:
            open_bodies.append((opened, last, kind, qualified))
    return found_symbols


# --- SQL ----------------------------------------------------------------------------------------

SQL_NOISE = re.compile(
    r"--[^\n]*|/\*.*?(?:\*/|\Z)|'(?:''|[^'])*(?:'|\Z)|\$(\w*)\$.*?(?:\$\1\$|\Z)"
    r'|"[^"\n]*"|`[^`\n]*`',
    re.DOTALL,
)
SQL_NAME = r'(?:"[^"\n]*"|`[^`\n]*`|\[[^\]\n]*\]|[\w$]+)'
SQL_CREATE = re.compile(
    r"\bCREATE\s+(?:OR\s+(?:REPLACE|ALTER)\s+)?"
    r"(?:(?:GLOBAL|LOCAL|TEMP|TEMPORARY|UNLOGGED|EXTERNAL|SECURE|RECURSIVE)\s+)*"
    r"(?:MATERIALIZED\s+)?(?P<kind>VIEW|TABLE|FUNCTION)\s+(?:IF\s+NOT\s+EXISTS\s+)?"
    rf"(?P<name>{SQL_NAME}(?:\.{SQL_NAME})*)",
    re.IGNORECASE,
)


def sql_symbols(text: str) -> list[Symbol]:
    def mask(found: re.Match) -> str:
        piece = found[0]
        if piece[0] in '"`':  # an identifier: kept, but a `;` in it ends nothing
            return piece.replace(";", " ")
        return _blank(piece)

    masked = SQL_NOISE.sub(mask, text)
    starts = [0] + [m.end() for m in re.finditer("\n", text)]
    found_symbols = []
    for found in SQL_CREATE.finditer(masked):
        end = masked.find(";", found.end())
        end = _trimmed(masked, len(masked)) if end < 0 else end
        first = bisect_right(starts, found.start())
        name = re.sub(r'["`\[\]]', "", found["name"])
        found_symbols.append(
            Symbol(first, bisect_right(starts, end), first, found["kind"].lower(), name)
        )
    return found_symbols


# --- CLI ----------------------------------------------------------------------------------------

SUPPORTED = {".py", ".sql", *LANGUAGES}


def symbols(path: Path, text: str) -> list[Symbol]:
    suffix = path.suffix.lower()
    if suffix == ".py":
        return python_symbols(text)
    if suffix == ".sql":
        return sql_symbols(text)
    return brace_symbols(text, LANGUAGES[suffix])


def matching(found: list[Symbol], wanted: str) -> list[Symbol]:
    wanted = wanted.replace("::", ".")
    exact = [s for s in found if s.name == wanted]
    return exact or [s for s in found if s.name.endswith("." + wanted)]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("file")
    parser.add_argument("symbol", nargs="?")
    parser.add_argument("--list", action="store_true", help="print the file's symbols")
    parser.add_argument("--context", type=int, default=0, help="extra lines around the body")
    parser.add_argument("--max-lines", type=int, help="print at most N lines of each match")
    args = parser.parse_args(argv)
    gc.disable()  # one short run; collecting while it builds a large tree only costs time
    if args.list == bool(args.symbol):
        parser.error("give either a symbol or --list")

    path = Path(args.file)
    if path.suffix.lower() not in SUPPORTED:
        known = " ".join(sorted(SUPPORTED))
        print(f"smart_read: {path}: unknown language; it reads {known}", file=sys.stderr)
        return 2
    try:
        text = path.read_text(encoding="utf-8-sig", errors="replace")
        text = text.replace("\r\n", "\n")
        found = symbols(path, text)
    except (OSError, SyntaxError, ValueError, RecursionError) as error:
        print(f"smart_read: {path}: {error}", file=sys.stderr)
        return 2

    if args.list:
        for s in sorted(found, key=lambda s: s.line):
            print(f"{s.line}: {s.kind} {s.name}")
        return 0

    hits = matching(found, args.symbol)
    if not hits:
        print(f"smart_read: no symbol {args.symbol!r} in {path}; see --list", file=sys.stderr)
        return 1
    lines = text.split("\n")
    if lines and not lines[-1]:
        lines.pop()
    for s in hits:
        first = max(1, s.start - max(0, args.context))
        last = min(len(lines), s.end + max(0, args.context))
        print(f"{path}:{first}-{last}")
        shown = last if args.max_lines is None else min(last, first + max(0, args.max_lines) - 1)
        for number in range(first, shown + 1):
            print(f"{number}: {lines[number - 1]}")
        if shown < last:
            print(f"... {last - shown} more lines: read {path} from line {shown + 1} to {last}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except BrokenPipeError:  # piped into `head`
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        sys.exit(0)
