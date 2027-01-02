#!/usr/bin/env python3
"""A Claude Code PreToolUse hook on Bash: refuse a command that prints the whole environment or a
secret variable's value (#2359).

A session's tool output lands in a transcript the agent server stores and shows in its UI, so a
secret printed there leaves the VM. A cloud environment carries secrets by design (the Codex login
`cloud_verifier.py seed` stores as ``CODEX_AUTH_JSON``, a Claude Code token, tokens a project adds),
and nothing redacts a transcript after the fact: this is the check in code. It reads the tool
call's JSON on stdin and refuses (exit 2, the reason on stderr, as Claude Code's PreToolUse
contract takes it) a command one of whose segments:

- prints the whole environment: ``env``, ``printenv``, ``set``, ``export``/``export -p``,
  ``declare -p``/``-x``, ``typeset``, ``compgen -e`` is not one (it lists names only), or reads
  ``/proc/<pid>/environ``; or an interpreter one-liner (``python -c``, ``node -e``, ...) that
  prints ``os.environ`` or ``process.env`` whole;
- prints a variable whose name looks like a secret (``*_TOKEN``, ``*_KEY``, ``*_SECRET``,
  ``*AUTH*``, ``*PASSWORD*``, ``*CREDENTIAL*``): ``printenv NAME``, ``echo "$NAME"``, ``printf``,
  ``declare -p NAME``, or an interpreter one-liner that prints it.

Output that goes into a hasher or a counter (``| wc -c``, ``| sha256sum``, ``| grep -q``), a
variable's length (``${#NAME}``), a test (``[ -n "$NAME" ]``), ``env FOO=1 cmd``, ``printenv HOME``
and every command that merely has the variable in its environment pass. The refusal says why and
how to check a variable without printing it. Anything it can't read or parse is allowed (exit 0),
so a bug here never blocks work. Stdlib only, no subprocess: it runs on every Bash call.
"""

from __future__ import annotations

import ast
import json
import re
import shlex
import stat
import sys
import textwrap
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    from poll_loop_guard import (
        HEREDOC,
        SEPARATORS,
        SHELL_DEPTH,
        SHELLS,
        drop_heredocs,
        shell_string,
        strip_leading,
    )
except (
    ImportError
) as missing:  # the shell parser is the guards skill's: fail open without it, saying so
    if __name__ != "__main__":
        raise
    print(missing, file=sys.stderr)
    sys.exit(0)

# a name holds a secret when one of its `_`-parts is, or ends in, one of these words (so GH_TOKEN,
# GITHUBTOKEN, CODEX_AUTH_JSON, ANDROID_KEYSTORE_B64 and AWS_SECRET_ACCESS_KEY do; TOKENIZER,
# AUTHOR and SSH_AUTH_SOCK do not)
SECRET_ENDINGS = (
    "TOKEN",
    "SECRET",
    "PASSWORD",
    "PASSWD",
    "CREDENTIAL",
    "CREDENTIALS",
    "APIKEY",
    "KEYSTORE",
)
SECRET_PARTS = {"KEY", "AUTH", "AUTHORIZATION", "OAUTH"}
NOT_SECRET = {"SSH_AUTH_SOCK"}
# a command that reduces its input to a length or a digest, or only tests it: no value comes out
REDUCERS = {"wc", "sha1sum", "sha224sum", "sha256sum", "sha384sum", "sha512sum", "shasum", "md5sum"}
REDUCERS |= {"cksum", "b3sum"}
QUIET_GREP = {"-q", "-c", "--quiet", "--silent", "--count", "-l", "-L"}
PRINTERS = {"echo", "printf", "print"}
# programs that print what they read; a command that only names /proc/<pid>/environ (echo, git,
# ls, a quiet grep) shows none of it
READERS = {"cat", "tac", "less", "more", "head", "tail", "strings", "xxd", "od", "hexdump", "tr"}
READERS |= {"cut", "paste", "sort", "uniq", "nl", "base64", "xargs", "awk", "gawk", "sed", "rev"}
READERS |= {"cp", "dd", "tee", "grep", "egrep", "fgrep", "rg", "ag", "ack", "column", "fold"}
# programs that run the rest of the line as a command, which strip_leading does not know
EXTRA_WRAPPERS = {"nice", "ionice", "stdbuf", "busybox", "setsid", "builtin", "chrt", "taskset"}
EXTRA_WRAPPER_VALUED = {
    "nice": {"-n", "--adjustment"},
    "ionice": {"-c", "-n", "-p", "-P", "-u"},
    "stdbuf": {"-i", "-o", "-e", "--input", "--output", "--error"},
    "taskset": {"-c", "--cpu-list"},
    "chrt": {"-p"},
}
STRIP_LEADING_WRAPPERS = {"env", "time", "sudo", "xargs", "timeout"}
INTERPRETERS = re.compile(r"^(python[\d.]*|node|nodejs|deno|bun|perl|ruby|php|lua)$")
CODE_FLAGS = {"-c", "-e", "-p", "-r", "--eval", "--print"}
# `-E` is inline code in Perl (`perl -E '...'`) and PHP (`php -E '...'`),
# but ignore-env (no argument) in Python
E_CODE_INTERPS = {"perl", "php"}
IMPLICIT_PRINT_FLAGS = {"-p", "--print"}
IMPLICIT_PRINT_INTERPS = {"node", "nodejs", "perl", "ruby"}
# flags that consume the next argument as a module/option value rather than a script path
# (`-I` is a valued include-path flag in perl/ruby, NOT Python where `-I` is isolated mode)
INTERP_VALUED_FLAGS = {
    "-W",
    "-X",
    "--require",
    "--import",
    "--loader",
    "--conditions",
    "--env-file",
    "--check-hash-based-pycs",
}
INTERP_I_VALUED_INTERPS = {"perl", "ruby"}
# `-r` loads a module in node/ruby (not inline code, unlike `php -r`)
MODULE_R_INTERPS = {"node", "nodejs", "ruby"}
# uv run flags that take a following argument before the command to execute
UV_RUN_VALUED_FLAGS = {
    "-p",
    "--python",
    "--with",
    "--with-editable",
    "--with-requirements",
    "--directory",
    "--project",
    "--env-file",
    "--extra",
    "--group",
    "--only-group",
    "--no-group",
    "--index",
    "--default-index",
    "--index-url",
    "--extra-index-url",
    "-C",
    "--config-setting",
}
# maximum script file size (bytes) read when an interpreter runs `<file>`
MAX_SCRIPT_BYTES = 65536
SHELL_CALLS = frozenset(
    {"system", "popen", "getoutput", "getstatusoutput", "create_subprocess_shell"}
)
ARGV_CALLS = frozenset(
    {"run", "Popen", "call", "check_call", "check_output", "create_subprocess_exec", "spawn"}
)
# quoted string literal (single, double, or JS template backticks) for non-Python fallback
_QSTR = r"""(?:'(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*"|`(?:\\.|[^`\\])*`)"""
_FALLBACK_SHELL_CALL = re.compile(
    rf"\b(?P<fn>execSync|exec|system|popen|getoutput|getstatusoutput|shell_exec|passthru)"
    rf"\s*\(\s*(?P<cmd>{_QSTR})"
)
_FALLBACK_SUBPROC_SHELL = re.compile(
    rf"\b(?:run|Popen|call|check_call|check_output)\s*\(\s*(?P<cmd>{_QSTR})[^)]{{0,500}}\bshell\s*=\s*True\b"
)
_FALLBACK_SHELL_LIST = re.compile(
    rf"[\[(]\s*(?P<sh>{_QSTR})\s*,\s*(?:{_QSTR}\s*,\s*){{0,32}}(?P<flag>{_QSTR})\s*,\s*(?P<cmd>{_QSTR})"
)
_FALLBACK_SPAWN_SHELL = re.compile(
    rf"\b(?:spawn\w*|execFile\w*|system)\s*\(\s*(?P<sh>{_QSTR})\s*,\s*(?:\[\s*)?"
    rf"(?:{_QSTR}\s*,\s*){{0,32}}(?P<flag>{_QSTR})\s*,\s*(?P<cmd>{_QSTR})"
)
_FALLBACK_SPAWN_DIRECT = re.compile(
    rf"\b(?:spawn\w*|execFile\w*)\s*\(\s*(?P<prog>{_QSTR})(?:\s*,\s*\[(?P<args>[^\]]{{0,500}})\])?"
)
_FALLBACK_DIRECT_PROGS = frozenset(
    {"env", "printenv", "cat", "head", "tail", "strings", "grep", "awk", "gawk"}
)
_REGEX_DOT = re.compile(r"/[a-z]*\.\s*$")
ENV_RUN = re.compile(r"/proc/[^\s'\"]*\benviron\b")  # also /proc/self/task/1/environ
# code that starts a command that dumps, or opens the file
# (`set`, `export` and `env` count only as the whole string or list, with nothing but options and
# NAME=value words after `env` (no command to run), before `-p`/`-0`, a pipe, a redirect (`2>&1`
# too) or `;`: `set -e; make` and `['env', 'FOO=1', 'ls']` run something else, #2429)
ENV_OPT = r"(?:-u\s+\w+|-[^\s'\"]+|\w+=[^\s'\"]*)"
ENV_ITEM = r"(?:-u['\"]\s*,\s*['\"]\w+|-[^\s'\",]+|\w+=[^'\",]*)"
CODE_EXEC = re.compile(
    r"(?:popen|system|check_output|check_call|\brun|\bcall|exec\w*|spawn\w*)\(\s*[\[(]?\s*['\"]"
    r"(?:printenv\b"
    rf"|env(?:\s+{ENV_OPT})*\s*['\"]\s*(?:[\])]|,(?!\s*[\['\"]))"
    rf"|env['\"]\s*(?:,\s*['\"]{ENV_ITEM}['\"]\s*)*[\])]"
    r"|(?:env|set|export)(?:\s*['\"]\s*(?:[\])]|,(?!\s*[\['\"]))|\s+-[0p]\b|\s*(?:\d*[<>]|[;&|\n])))"
)
_JS_REGEX_EXEC = re.compile(r"/[^/\n]+/[a-z]*\.\s*exec\s*\(")
# code that reduces a value to a length, a digest or a test, or only assigns the environment:
# the parts that leave no value in the output
CODE_REDUCED = re.compile(
    r"\blen\(|hashlib|\bsha\d+|\bmd5\b|\bbool\(|\bis\s+(?:not\s+)?None\b|[!=]=\s*None\b"
    r"|(?:['\"]\s*(?:not\s+)?|\bnot\s+)in\s+(?:(?:os\.)?environb?|process\.env)\b|\.length\b|\bhasOwnProperty\b"
)
CODE_ASSIGNED = re.compile(
    r"(?:=|\*\*|\.\.\.)\s*(?:dict\(\s*)?(?:(?:os\.)?environb?|process\.env)(?:\.copy\(\))?"
)
# `from os import environ`: the bare name then is the whole environment (#2429)
CODE_IMPORT_ENVIRON = re.compile(r"\bfrom\s+os\s+import\b[^\n;]*\benvironb?\b[^\n;]*")
CODE_BARE_ENVIRON = re.compile(
    r"(?<![\w.$])environb?\b(?!\s*(?:\[|\.get\b|\.setdefault\b|\.pop\b))"
)
CODE_STRING = re.compile(r"'[^'\n]*'|\"[^\"\n]*\"")
# the first quoted name a lookup call takes: os.environ.get('NAME'), os.getenv("NAME"), ENV.fetch
CODE_GET = re.compile(
    r"(?:environ\.get|environ\.setdefault|getenv|env\.get|ENV\.fetch|ENV\.dig)\(\s*['\"]([A-Za-z0-9_]+)['\"]"
)
AWK_NAMED = re.compile(r"\bENVIRON\s*\[\s*[\"']([A-Za-z0-9_]+)[\"']")
AWK_ENV = re.compile(r"\bENVIRON\b(?!\s*\[\s*[\"'])")
# the whole environment inside code: os.environ / process.env / ENV / %ENV not indexed or looked up
CODE_WHOLE = re.compile(
    r"\bos\.environb?\b(?!\s*(?:\[|\.get\b|\.setdefault\b|\.pop\b))"
    r"|\bprocess\.env\b(?![\w.\[])"
    r"""|\bprocess\s*\[\s*['"]env['"]\s*\]"""
    r"|\b(?:Deno\.env\.toObject|environ\.items|getenv\(\s*\))"
    r"|(?<![\w$])%ENV\b|\bENV\.(?:to_h|to_hash|each|inspect|to_a|map|values|values_at|select|filter|reject)\b"
    r"|\bENV(?![\w\[.])|\$_ENV\b|\$_SERVER\b|\bgetenv\(\)"
)
CODE_NAMED = re.compile(
    r"(?:environb?|getenv|process\.env|ENV|env\.get)\W{1,4}(?:b(?=['\"]))?\W?([A-Za-z0-9_]+)"
)
CODE_PRINTS = re.compile(
    r"print|console\.|echo|puts|write|say\b|dump|stringify|log\b|inspect|\bpp?\b"
)
# $NAME and ${NAME}, with ${NAME:-x}, ${NAME#x} and the like (which can print the value); not
# ${#NAME} (a length) nor ${NAME:+x} / ${NAME+x} (which print x, never the value)
VAR_USE = re.compile(
    r"\$([A-Za-z_][A-Za-z0-9_]*)|\$\{!?([A-Za-z_][A-Za-z0-9_]*)(?![A-Za-z0-9_]|:?\+)"
)

# curl options that print the request, headers included (a short flag among others: `-sv`)
CURL_VERBOSE = re.compile(r"--verbose|--trace[\w-]*|-[A-Za-z]*v[A-Za-z]*")
FIND_EXEC = {"-exec", "-execdir", "-ok", "-okdir"}
ASSIGN_VALUE = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)\+?=(.*)", re.DOTALL)

HOW = (
    "Check a variable without printing it: `printenv NAME | wc -c` (its length), `printenv NAME |"
    ' sha256sum | cut -c1-8` (a short hash), `[ -n "${NAME-}" ] && echo set`, or list the names'
    " only with `compgen -e`. A transcript is stored by the agent server and shown in its UI, so a"
    " value printed there is no longer secret."
)


def secret(name: str) -> bool:
    if name in NOT_SECRET:
        return False
    if name != name.upper():  # environment names are upper case; `$key` is a loop variable
        return False
    parts = name.split("_")
    if "PUBLIC" in parts:  # PUBLIC_KEY holds no secret
        return False
    return any(p.endswith(SECRET_ENDINGS) or p in SECRET_PARTS for p in name.split("_"))


def _scan_shell_text(
    text: str,
    *,
    drop_comments: bool = True,
    normalize_ansi_c: bool = False,
    stack: list[str] | None = None,
    in_backtick: bool = False,
) -> tuple[str, list[str], bool]:
    """Join bash ``\\`` + newline continuations and optionally drop ``#`` comments outside quotes,
    parameter expansions (``${...}``), and escaped characters, preserving each comment's
    terminating newline so ``shlex`` still splits the following command line (#5812). Returns
    ``(text, stack, in_backtick)`` so multi-line scanners can carry quote state across lines."""
    out: list[str] = []
    i = 0
    n = len(text)
    in_comment = False
    word_start = True
    # Nesting stack of '"', "'", "$(", "${" so nested quotes in "$(... "...")" and
    # `#` inside ${x# #} do not falsely trigger comment mode (#5812).
    stack = list(stack) if stack is not None else []
    while i < n:
        ch = text[i]
        if in_comment:
            if not drop_comments:
                out.append(ch)
            if ch == "\n":
                if drop_comments:
                    out.append(ch)
                in_comment = False
                word_start = True
            i += 1
            continue
        top = stack[-1] if stack else ""
        if top == "'":
            out.append(ch)
            if ch == "'":
                stack.pop()
            word_start = False
            i += 1
            continue
        if top == "$'":
            if ch == "\\" and i + 1 < n:
                nxt = text[i + 1]
                if normalize_ansi_c and nxt == "'":
                    out.append("'\\''")
                else:
                    out.append(ch)
                    out.append(nxt)
                word_start = False
                i += 2
                continue
            out.append(ch)
            if ch == "'":
                stack.pop()
            word_start = False
            i += 1
            continue
        if ch == "\\":
            if i + 1 < n and text[i + 1] == "\n":
                i += 2
                continue
            if i + 2 < n and text[i + 1] == "\r" and text[i + 2] == "\n":
                i += 3
                continue
            if i + 1 < n:
                out.append(ch)
                out.append(text[i + 1])
                word_start = False
                i += 2
                continue
        if top == '"':
            if ch == '"':
                stack.pop()
                out.append(ch)
                word_start = False
                i += 1
                continue
            if ch == "$" and i + 1 < n and text[i + 1] in ("(", "{"):
                stack.append("$(" if text[i + 1] == "(" else "${")
                out.append(ch)
                out.append(text[i + 1])
                word_start = text[i + 1] == "("
                i += 2
                continue
            out.append(ch)
            word_start = False
            i += 1
            continue
        if top == "${":
            if ch == "}":
                stack.pop()
            elif ch == "$" and i + 1 < n and text[i + 1] in ("(", "{"):
                stack.append("$(" if text[i + 1] == "(" else "${")
                out.append(ch)
                out.append(text[i + 1])
                word_start = text[i + 1] == "("
                i += 2
                continue
            elif ch == "$" and i + 1 < n and text[i + 1] == "'":
                stack.append("$'")
                out.append("'" if normalize_ansi_c else "$'")
                word_start = False
                i += 2
                continue
            elif ch == '"':
                stack.append('"')
            elif ch == "'":
                stack.append("'")
            out.append(ch)
            word_start = False
            i += 1
            continue
        if ch == "#" and word_start:
            in_comment = True
            if not drop_comments:
                out.append(ch)
            i += 1
            continue
        if ch == "$" and i + 1 < n and text[i + 1] in ("(", "{"):
            stack.append("$(" if text[i + 1] == "(" else "${")
            out.append(ch)
            out.append(text[i + 1])
            word_start = text[i + 1] == "("
            i += 2
            continue
        if ch == "$" and i + 1 < n and text[i + 1] == "'":
            stack.append("$'")
            out.append("'" if normalize_ansi_c else "$'")
            word_start = False
            i += 2
            continue
        if ch == ")" and top == "$(":
            stack.pop()
            out.append(ch)
            word_start = False
            i += 1
            continue
        if ch == '"':
            stack.append('"')
            out.append(ch)
            word_start = False
            i += 1
            continue
        if ch == "'":
            stack.append("'")
            out.append(ch)
            word_start = False
            i += 1
            continue
        if ch == "`":
            in_backtick = not in_backtick
            out.append(ch)
            word_start = in_backtick
            i += 1
            continue
        out.append(ch)
        word_start = ch in (" ", "\t", "\r", "\n", ";", "|", "&", "(", ")")
        i += 1
    return "".join(out), stack, in_backtick


def _join_line_continuations(
    text: str, *, drop_comments: bool = True, normalize_ansi_c: bool = False
) -> str:
    """Join bash ``\\`` + newline continuations and optionally drop ``#`` comments outside quotes,
    parameter expansions (``${...}``), and escaped characters (#5812)."""
    return _scan_shell_text(text, drop_comments=drop_comments, normalize_ansi_c=normalize_ansi_c)[0]


def _join_line_continuations_legacy(text: str) -> str:
    """Pre-#5812 line-continuation joiner keeping ``#`` comments intact for the additive legacy
    ``shlex`` parse floor (so nested ``#'`` quotes cannot hide lines ``main`` refused)."""
    out: list[str] = []
    i = 0
    n = len(text)
    in_single = False
    in_double = False
    in_comment = False
    prev = ""
    while i < n:
        ch = text[i]
        if in_comment:
            out.append(ch)
            if ch == "\n":
                in_comment = False
            prev = ch
            i += 1
            continue
        if in_single:
            out.append(ch)
            if ch == "'":
                in_single = False
            prev = ch
            i += 1
            continue
        if (
            not in_double
            and ch == "#"
            and prev in ("", " ", "\t", "\r", "\n", ";", "|", "&", "(", ")", "`")
        ):
            in_comment = True
            out.append(ch)
            prev = ch
            i += 1
            continue
        if ch == "\\":
            if i + 1 < n and text[i + 1] == "\n":
                i += 2
                continue
            if i + 2 < n and text[i + 1] == "\r" and text[i + 2] == "\n":
                i += 3
                continue
            if i + 1 < n:
                out.append(ch)
                out.append(text[i + 1])
                prev = text[i + 1]
                i += 2
                continue
        if ch == '"':
            in_double = not in_double
        elif ch == "'" and not in_double:
            in_single = True
        out.append(ch)
        prev = ch
        i += 1
    return "".join(out)


def _drop_heredocs(command: str) -> str:
    """``command`` without its here-documents' bodies, ignoring ``<<WORD`` inside ``#`` comments (#5812)."""
    out: list[str] = []
    ending: str | None = None
    stack: list[str] = []
    in_backtick = False
    for line in command.split("\n"):
        if ending is not None:
            if line.strip() == ending:
                ending = None
            continue
        out.append(line)
        code, stack, in_backtick = _scan_shell_text(line, stack=stack, in_backtick=in_backtick)
        if found := HEREDOC.search(code.replace("<<<", "   ")):
            ending = found.group(2)
    return "\n".join(out)


def pipelines(
    command: str, *, _hash_comments: bool = False, _raw_heredocs: bool = True
) -> list[tuple[list[str], str, list[str]]]:
    """Each simple command's words, the separator that follows it ("" at the end) and the files it
    reads with ``<``, split as ``poll_loop_guard.segments`` splits them (a backtick substitution
    is a ``( … )`` group, a ``<(`` or ``$(`` token a separator). Raises ValueError on a quote it
    can't close."""
    without_hd = (
        drop_heredocs(command) if (_hash_comments and _raw_heredocs) else _drop_heredocs(command)
    )
    text = (
        _join_line_continuations_legacy(without_hd)
        if _hash_comments
        else _join_line_continuations(without_hd, drop_comments=True, normalize_ansi_c=True)
    )
    text = re.sub(r"`([^`]*)`", r" ( \1 ) ", text)
    lex = shlex.shlex(text, posix=True, punctuation_chars="();<>|&\n")
    lex.whitespace = " \t\r"
    lex.whitespace_split = True
    lex.commenters = "#" if _hash_comments else ""
    try:
        tokens = list(lex)
    except ValueError:
        if _hash_comments:
            raise
        return pipelines(command, _hash_comments=True)
    parts: list[list[str]] = [[]]
    reads: list[list[str]] = [[]]
    seps: list[str] = []
    target = ""  # "<" or ">" while the next word is a redirection's file
    for token in tokens:
        punct = bool(token) and set(token) <= set("();<>|&\n")  # an operator, never a quoted word
        if token in SEPARATORS or (
            punct and (set(token) <= set(";&|\n") or set(token) & set("()"))
        ):
            seps.append(token.replace("\n", "") or "\n")
            parts.append([])
            reads.append([])
            target = ""
        elif token and set(token) <= set("<>&") and set(token) & set("<>"):
            if parts[-1] and parts[-1][-1].isdigit():
                parts[-1].pop()
            if token.endswith("<<<"):
                target = "h"  # a here-string: the next word is the command's input
            else:
                target = "<" if token.endswith("<") and "<<" not in token else ">"
        elif target:
            if target == "<":
                reads[-1].append(token)
            elif target == "h":
                reads[-1].append("<<<" + token)
            target = ""
        else:
            parts[-1].append(token)
    seps.append("")
    return [(p, s, r) for p, s, r in zip(parts, seps, reads) if p or r]


def reduces(words: list[str]) -> bool:
    """Whether a command turns its input into a length, a digest or an exit status."""
    rest, _, _ = strip_leading(words, None)
    if not rest:
        return False
    prog, args = Path(rest[0]).name, rest[1:]
    if prog in REDUCERS:
        return True
    if prog in ("grep", "egrep", "fgrep", "rg"):
        return any(a in QUIET_GREP or re.fullmatch(r"-[a-zA-Z]*[qc][a-zA-Z]*", a) for a in args)
    if prog == "openssl":
        return args[:1] == ["dgst"]
    return False


def names_used(words: list[str], tainted: frozenset = frozenset()) -> list[str]:
    """The secret-shaped variables a command line reads with ``$NAME`` or ``${NAME}``, never
    ``${#NAME}`` (a length). ``tainted``: names assigned from a secret earlier in the command."""
    found: list[str] = []
    for word in words:
        for m in VAR_USE.finditer(word):
            name = m.group(1) or m.group(2)
            if name and (secret(name) or name in tainted):
                found.append(name)
    return found


def _unquote(token: str) -> str:
    """Unwrap a matched quoted string literal from non-Python source."""
    inner = token[1:-1]
    return re.sub(
        r"\\([\\\"'`nt])",
        lambda m: {"n": "\n", "t": "\t"}.get(m.group(1), m.group(1)),
        inner,
    )


def _call_attr(func: ast.AST) -> str:
    if isinstance(func, ast.Attribute):
        return func.attr
    if isinstance(func, ast.Name):
        return func.id
    return ""


def _kw_arg(call: ast.Call, names: tuple[str, ...]) -> ast.AST | None:
    for kw in call.keywords:
        if kw.arg in names:
            return kw.value
    return None


def _kw_truthy(call: ast.Call, name: str) -> bool:
    node = _kw_arg(call, (name,))
    return isinstance(node, ast.Constant) and bool(node.value)


def _eval_str(node: ast.AST, bindings: dict[str, object], depth: int = 0) -> str | None:
    if depth > 64:
        return None
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Name):
        val = bindings.get(node.id)
        return val if isinstance(val, str) else None
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left = _eval_str(node.left, bindings, depth + 1)
        right = _eval_str(node.right, bindings, depth + 1)
        if left is not None and right is not None:
            return left + right
        return None
    if isinstance(node, ast.JoinedStr):
        parts: list[str] = []
        has_const = False
        for value in node.values:
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                parts.append(value.value)
                has_const = True
            else:
                parts.append("x")
        return "".join(parts) if has_const else None
    return None


def _eval_argv(node: ast.AST, bindings: dict[str, object]) -> list[str] | None:
    if isinstance(node, (ast.List, ast.Tuple)):
        items: list[str] = []
        for elt in node.elts:
            s = _eval_str(elt, bindings)
            if s is None:
                return None
            items.append(s)
        return items or None
    if isinstance(node, ast.Name):
        val = bindings.get(node.id)
        return list(val) if isinstance(val, list) else None
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "split"
    ):
        if (
            isinstance(node.func.value, ast.Name)
            and node.func.value.id == "shlex"
            and node.args
            and (s := _eval_str(node.args[0], bindings)) is not None
        ):
            try:
                return shlex.split(s) or None
            except ValueError:
                return None
        if not node.args and (s := _eval_str(node.func.value, bindings)) is not None:
            return s.split() or None
    return None


def _argv_to_command(argv: list[str]) -> str | None:
    if not argv:
        return None
    if (inner := shell_string(argv)) is not None:
        return inner
    return shlex.join(argv)


def _python_embedded_commands(code: str) -> list[str] | None:
    """Return shell commands executed by Python ``code`` via AST, or None when ``code`` isn't
    valid Python (so the caller falls back to regex extraction for other languages)."""
    try:
        tree = ast.parse(textwrap.dedent(code))
    except (SyntaxError, ValueError, MemoryError, RecursionError):
        return None
    bindings: dict[str, object] = {}
    for _ in range(2):
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Assign)
                and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name)
            ):
                name = node.targets[0].id
                if (s := _eval_str(node.value, bindings)) is not None:
                    bindings[name] = s
                elif (argv := _eval_argv(node.value, bindings)) is not None:
                    bindings[name] = argv
    out: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        attr = _call_attr(node.func)
        if not attr:
            continue
        first = node.args[0] if node.args else _kw_arg(node, ("args", "cmd", "command"))
        shell_true = _kw_truthy(node, "shell")
        if attr in SHELL_CALLS or (attr in ARGV_CALLS and shell_true):
            if first is not None:
                if (s := _eval_str(first, bindings)) is not None:
                    out.append(s)
                elif (argv := _eval_argv(first, bindings)) is not None:
                    out.append(argv[0])
        elif attr in ARGV_CALLS:
            if attr == "create_subprocess_exec":
                items = [_eval_str(a, bindings) for a in node.args]
                if (
                    items
                    and all(x is not None for x in items)
                    and (cmd := _argv_to_command([x for x in items if x is not None])) is not None
                ):
                    out.append(cmd)
            elif first is not None:
                if (argv := _eval_argv(first, bindings)) is not None:
                    if (cmd := _argv_to_command(argv)) is not None:
                        out.append(cmd)
                elif (s := _eval_str(first, bindings)) is not None and not any(
                    c.isspace() for c in s
                ):
                    out.append(shlex.join([s]))
        elif attr.startswith(("exec", "spawn")):
            found_argv = False
            for arg in node.args:
                if (argv := _eval_argv(arg, bindings)) is not None:
                    if (cmd := _argv_to_command(argv)) is not None:
                        out.append(cmd)
                    found_argv = True
                    break
            if not found_argv:
                strs = [s for a in node.args if (s := _eval_str(a, bindings)) is not None]
                if (
                    len(strs) >= 2
                    and Path(strs[0]).name == Path(strs[1]).name
                    and (cmd := _argv_to_command(strs[1:])) is not None
                ):
                    out.append(cmd)
    return out


def _fallback_embedded_commands(code: str) -> list[str]:
    """Best-effort extraction of embedded shell/env commands for non-Python interpreters
    (Node, Ruby, Perl, PHP) or unparseable snippets."""
    out: list[str] = []
    for m in _FALLBACK_SHELL_CALL.finditer(code):
        if m.group("fn") == "exec":
            before = code[max(0, m.start() - 200) : m.start()]
            if _REGEX_DOT.search(before):
                continue
        out.append(_unquote(m.group("cmd")))
    for m in _FALLBACK_SUBPROC_SHELL.finditer(code):
        out.append(_unquote(m.group("cmd")))
    for pattern in (_FALLBACK_SHELL_LIST, _FALLBACK_SPAWN_SHELL):
        for m in pattern.finditer(code):
            sh = Path(_unquote(m.group("sh"))).name
            flag = _unquote(m.group("flag"))
            if sh in SHELLS and re.fullmatch(r"-[a-zA-Z]*c[a-zA-Z]*", flag):
                out.append(_unquote(m.group("cmd")))
    for m in _FALLBACK_SPAWN_DIRECT.finditer(code):
        prog = _unquote(m.group("prog"))
        if Path(prog).name not in _FALLBACK_DIRECT_PROGS:
            continue
        raw_args = m.group("args") or ""
        argv = [prog] + [_unquote(tok) for tok in re.findall(_QSTR, raw_args)]
        out.append(shlex.join(argv))
    return out


def embedded_commands(prog: str, code: str) -> list[str]:
    """Shell commands launched from inside interpreter ``code``."""
    if prog.startswith("python"):
        parsed = _python_embedded_commands(code)
        if parsed is not None:
            return parsed
    return _fallback_embedded_commands(code)


def read_script(path_str: str, cwd: str | None) -> str:
    """Read a small regular script file (<= MAX_SCRIPT_BYTES), else empty string (fail-open)."""
    try:
        p = Path(path_str)
        if not p.is_absolute():
            p = (Path(cwd) if cwd else Path.cwd()) / p
        st = p.stat()
        if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_SCRIPT_BYTES:
            return ""
        with p.open("rb") as fh:
            data = fh.read(MAX_SCRIPT_BYTES + 1)
        if len(data) > MAX_SCRIPT_BYTES:
            return ""
        return data.decode("utf-8", errors="ignore")
    except OSError:
        return ""


_JS_ENV_KEY_ACCESS = r"""(?:\.[A-Za-z0-9_]+|\[\s*(?:['"][A-Za-z0-9_]+['"]|[A-Za-z_$][\w$]*)\s*\])"""
# Non-Python (JS/Node, Ruby, Perl, PHP) safe in-place reductions and alias detection
_NP_SAFE_PATTERNS = (
    re.compile(r"\bObject\.keys\(\s*process\.env\s*\)"),
    re.compile(r"\bObject\.(?:entries|values)\(\s*process\.env\s*\)\.length\b"),
    re.compile(r"\bfor\s*\(\s*(?:(?:const|let|var)\s+)?[A-Za-z_$][\w$]*\s+in\s+process\.env\s*\)"),
    re.compile(r"\bENV\.keys\b"),
    re.compile(r"\bkeys\s+%ENV\b"),
    re.compile(r"\barray_keys\(\s*\$_(?:ENV|SERVER)\s*\)"),
    re.compile(r"""['"][^'"\n]*['"]\s+in\s+process\.env\b"""),
    re.compile(r"\bprocess\.env\.hasOwnProperty\(\s*[^)\n]{0,200}\)"),
    re.compile(r"\bObject\.prototype\.hasOwnProperty\.call\(\s*process\.env\s*,[^)\n]{0,200}\)"),
    re.compile(rf"\bBoolean\(\s*process\.env{_JS_ENV_KEY_ACCESS}\s*\)"),
    re.compile(rf"!\s*process\.env{_JS_ENV_KEY_ACCESS}"),
    re.compile(rf"\bif\s*\(\s*process\.env{_JS_ENV_KEY_ACCESS}\s*\)"),
    re.compile(
        rf"""(?:\(\s*)?process\.env{_JS_ENV_KEY_ACCESS}"""
        r"""(?:\s*\|\|\s*['"]['"]\s*\))?\??\.length\b"""
    ),
    re.compile(
        rf"""\.update\(\s*process\.env{_JS_ENV_KEY_ACCESS}"""
        r"""(?:\s*\|\|\s*['"]['"]\s*)?\)"""
    ),
)
# Child-process calls whose options object may legitimately pass `env: process.env` / `env: alias`
_JS_SPAWN_NAMES = frozenset(
    {"spawn", "spawnSync", "exec", "execSync", "execFile", "execFileSync", "fork"}
)
# Local command-runner helper names trusted by name (never `logger`, `show`, `debug`, `fmt`, etc.)
_JS_RUNNER_HELPER_NAME = re.compile(r"^(?:run|execa?|spawn|launch|sh|cmd)(?:$|[_A-Z0-9])")
_JS_CALL_OPEN = re.compile(r"\b([A-Za-z_$][\w$]*)\s*\(")
_JS_SPAWN_RECEIVER = re.compile(
    r"(?:\b(?:child_process|childProcess|cp|child|proc)|"
    r"""\brequire\s*\(\s*['"](?:node:)?child_process['"]\s*\))\s*\.\s*$"""
)
_JS_REGEX_PREV_CHARS = frozenset("(=:,[!&|?{};\n~+-*%^<>")
_JS_REGEX_PREV_KEYWORDS = frozenset(
    {"return", "case", "in", "of", "typeof", "throw", "yield", "await", "void", "delete", "new"}
)
_JS_KEYWORDS = frozenset(
    {
        "return",
        "if",
        "for",
        "while",
        "switch",
        "catch",
        "typeof",
        "await",
        "yield",
        "throw",
        "new",
        "void",
        "delete",
        "case",
    }
)
_JS_COMMENT_OR_STR = re.compile(
    r"""'(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*"|`(?:\\.|[^`\\])*`|//[^\n]*|/\*[\s\S]*?\*/"""
)
_JS_PROCESS_ALIAS = re.compile(r"\b(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*process\b(?![.\[])")
_JS_DESTRUCTURED_KEYS = re.compile(
    r"\b(?:const|let|var)\s*\{([^{}]+)\}\s*=\s*process\.env\b(?![.\[])"
)
_JS_ENV_DICT_ALIAS = re.compile(
    r"\b(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*"
    r"(?:process\.env\b(?![.\[])|\{\s*\.\.\.\s*process\.env\b[^}]{0,1000}\}|"
    r"Object\.assign\([^();\n]{0,200}\bprocess\.env\b[^();\n]{0,200}\))"
    r"(?!(?:\s|//[^\n]*(?:\n|\Z)|/\*(?:[^*]|\*(?!/))*\*/)*(?:\.|\?\.|\[|\())"
)
_JS_ENV_COLLECTION_ALIAS = re.compile(
    r"\b(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*"
    r"Object\.(?:entries|values|fromEntries)\([^();\n]{0,200}\bprocess\.env\b[^();\n]{0,200}\)"
    r"(?!(?:\s|//[^\n]*(?:\n|\Z)|/\*(?:[^*]|\*(?!/))*\*/)*(?:\.|\?\.|\[|\())"
    r"(?=\s*(?:;|\n|$|//|/\*))"
)
_JS_DESTRUCTURED_ENV_ALIAS = re.compile(
    r"\b(?:const|let|var)\s*\{[^}\n]{0,120}\benv(?:\s*:\s*([A-Za-z_$][\w$]*))?[^}\n]{0,120}\}\s*=\s*process\b"
)
_JS_IMPORT_ENV_ALIAS = re.compile(
    r"""\bimport\s*\{[^}\n]{0,120}\benv(?:\s+as\s+([A-Za-z_$][\w$]*))?[^}\n]{0,120}\}\s*from\s*['"](?:node:)?process['"]"""
)
_JS_DYNAMIC_ENV_INDEX = re.compile(r"""\bprocess\.env\s*\[\s*(?!['"])""")
_JS_PROCESS_INDEX_ENV = re.compile(r"""\bprocess\s*\[\s*['"]env['"]\s*\]""")
_PERL_DYNAMIC_ENV_INDEX = re.compile(r"""\$ENV\s*\{\s*(?!['"][A-Za-z0-9_]+['"]\s*\})""")
_RUBY_DYNAMIC_ENV_INDEX = re.compile(r"""\bENV\s*\[\s*(?!['"][A-Za-z0-9_]+['"]\s*\])""")
_RUBY_DYNAMIC_ENV_FETCH = re.compile(r"""\bENV\.(?:fetch|dig)\s*\(\s*(?!['"][A-Za-z0-9_]+['"])""")
_PHP_DYNAMIC_GETENV = re.compile(r"\bgetenv\s*\(\s*\$")


def _skip_js_regex_literal(code: str, slash_pos: int) -> int | None:
    """If ``code[slash_pos]`` starts a JS regex literal, return the index just past its closing
    ``/`` and flags; otherwise return ``None``."""
    j = slash_pos - 1
    while j >= 0 and code[j] in " \t\r":
        j -= 1
    if j >= 1 and code[j] in "+-" and code[j - 1] == code[j]:
        return None
    if j >= 0 and code[j] not in _JS_REGEX_PREV_CHARS:
        k = j
        while k >= 0 and (code[k].isalnum() or code[k] in "_$"):
            k -= 1
        if code[k + 1 : j + 1] not in _JS_REGEX_PREV_KEYWORDS:
            return None
    n = len(code)
    k = slash_pos + 1
    in_class = False
    rx_esc = False
    while k < n:
        c = code[k]
        if c == "\n":
            return None
        if rx_esc:
            rx_esc = False
        elif c == "\\":
            rx_esc = True
        elif in_class:
            if c == "]":
                in_class = False
        elif c == "[":
            in_class = True
        elif c == "/":
            k += 1
            while k < n and code[k].isalpha():
                k += 1
            return k
        k += 1
    return None


def _find_print_call_spans(code: str) -> list[tuple[int, int]]:
    """Return sorted merged ``(open_paren, close_paren)`` spans of printing/serializing calls
    in a single O(n) pass, ignoring parentheses inside strings, comments, and regex literals."""
    raw_spans: list[tuple[int, int]] = []
    stack: list[tuple[int, bool]] = []
    i = 0
    n = len(code)
    in_str: str | None = None
    escaped = False
    while i < n:
        ch = code[i]
        if in_str is not None:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == in_str:
                in_str = None
            i += 1
            continue
        if ch in ("'", '"', "`"):
            in_str = ch
            i += 1
            continue
        if ch == "/" and i + 1 < n:
            nxt = code[i + 1]
            if nxt == "/":
                nl = code.find("\n", i + 2)
                i = n if nl == -1 else nl + 1
                continue
            if nxt == "*":
                end = code.find("*/", i + 2)
                i = n if end == -1 else end + 2
                continue
            rx_end = _skip_js_regex_literal(code, i)
            if rx_end is not None:
                i = rx_end
                continue
        if ch == "(":
            before = code[max(0, i - 64) : i].rstrip()
            m = re.search(r"([A-Za-z_$][\w$.]*)$", before)
            is_print = bool(m and CODE_PRINTS.search(m.group(1)))
            stack.append((i, is_print))
        elif ch == ")" and stack:
            open_pos, is_print = stack.pop()
            if is_print:
                raw_spans.append((open_pos, i))
        i += 1
    for open_pos, is_print in stack:
        if is_print:
            raw_spans.append((open_pos, n))
    if not raw_spans:
        return []
    raw_spans.sort()
    merged: list[tuple[int, int]] = [raw_spans[0]]
    for s, e in raw_spans[1:]:
        if s <= merged[-1][1]:
            if e > merged[-1][1]:
                merged[-1] = (merged[-1][0], e)
        else:
            merged.append((s, e))
    return merged


def _split_js_top_level_commas(body: str) -> list[str]:
    parts: list[str] = []
    start = 0
    depth = 0
    in_str: str | None = None
    escaped = False
    for i, ch in enumerate(body):
        if in_str is not None:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == in_str:
                in_str = None
        elif ch in ("'", '"', "`"):
            in_str = ch
        elif ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth = max(0, depth - 1)
        elif ch == "," and depth == 0:
            parts.append(body[start:i])
            start = i + 1
    parts.append(body[start:])
    return parts


def _expand_js_env_destructuring(code: str) -> str:
    """Rewrite ``const { PORT = 3000 } = process.env`` (with no ``...rest`` spread, computed
    keys, or quoted keys) into explicit named property reads so non-secret keys pass and secret
    keys are still caught."""

    def _repl(m: re.Match[str]) -> str:
        body = _JS_COMMENT_OR_STR.sub(
            lambda cm: " " if cm.group(0).startswith("/") else cm.group(0),
            m.group(1),
        )
        if "..." in body:
            return m.group(0)
        keys: list[str] = []
        for raw_entry in _split_js_top_level_commas(body):
            entry = raw_entry.strip()
            if not entry:
                continue
            em = re.match(
                r"^([A-Za-z_$][\w$]*)(?:\s*:\s*[A-Za-z_$][\w$]*)?(?:\s*=.*)?$",
                entry,
                re.DOTALL,
            )
            if not em:
                return m.group(0)
            keys.append(em.group(1))
        if not keys:
            return m.group(0)
        expanded = ", ".join(f"{k}: process.env.{k}" for k in keys)
        return m.group(0)[: m.group(0).rfind("process.env")] + "{" + expanded + "}"

    return _JS_DESTRUCTURED_KEYS.sub(_repl, code)


def _strip_top_level_obj_env(obj_text: str, env_re: re.Pattern[str], allow_shorthand: bool) -> str:
    """Replace ``env: <value_pat>`` (and optional ``env`` shorthand) ONLY at top-level property
    depth (``brace_depth == 1, paren_depth == 0, bracket_depth == 0``) of an options object
    literal, never inside nested objects, calls, or callback bodies."""
    out: list[str] = []
    pos = 0
    i = 0
    n = len(obj_text)
    brace_depth = 0
    paren_depth = 0
    bracket_depth = 0
    in_str: str | None = None
    escaped = False
    while i < n:
        ch = obj_text[i]
        if in_str is not None:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == in_str:
                in_str = None
            i += 1
            continue
        if ch in ("'", '"', "`"):
            in_str = ch
            i += 1
            continue
        if ch == "/" and i + 1 < n:
            nxt = obj_text[i + 1]
            if nxt == "/":
                nl = obj_text.find("\n", i + 2)
                i = n if nl == -1 else nl + 1
                continue
            if nxt == "*":
                end = obj_text.find("*/", i + 2)
                i = n if end == -1 else end + 2
                continue
        if ch == "{":
            brace_depth += 1
            i += 1
            continue
        if ch == "}":
            brace_depth = max(0, brace_depth - 1)
            i += 1
            continue
        if ch == "(":
            paren_depth += 1
            i += 1
            continue
        if ch == ")":
            paren_depth = max(0, paren_depth - 1)
            i += 1
            continue
        if ch == "[":
            bracket_depth += 1
            i += 1
            continue
        if ch == "]":
            bracket_depth = max(0, bracket_depth - 1)
            i += 1
            continue
        if (
            brace_depth == 1
            and paren_depth == 0
            and bracket_depth == 0
            and ch == "e"
            and obj_text[i : i + 3] == "env"
            and (i == 0 or not (obj_text[i - 1].isalnum() or obj_text[i - 1] in "_$"))
        ):
            em = env_re.match(obj_text, i)
            if em:
                out.append(obj_text[pos:i])
                out.append("_env: {}")
                i = em.end()
                pos = i
                continue
            if allow_shorthand and (
                i + 3 == n or not (obj_text[i + 3].isalnum() or obj_text[i + 3] in "_$")
            ):
                p = i - 1
                while p >= 0 and obj_text[p].isspace():
                    p -= 1
                q = i + 3
                while q < n and obj_text[q].isspace():
                    q += 1
                if p >= 0 and obj_text[p] in "{," and q < n and obj_text[q] in ",}":
                    out.append(obj_text[pos:i])
                    out.append("_env: {}")
                    i += 3
                    pos = i
                    continue
        i += 1
    out.append(obj_text[pos:])
    return "".join(out)


def _strip_js_spawn_env(code: str, value_pat: str, allow_shorthand: bool = False) -> str:
    """Strip ``env: <value_pat>`` (and optionally ``{ env }`` shorthand) ONLY when it sits
    directly in an options object literal passed as argument >= 1 of a ``child_process``
    spawn/exec call or a local command-runner helper (``run``, ``exec``, ``spawn``, ``launch``,
    ``sh``, ``cmd``), never inside printing calls, callbacks, ``db.exec(...)``, ``new ...``,
    ``logger(...)``, ``show(...)``, or single-argument calls."""
    env_re = re.compile(rf"\benv\s*:\s*(?:{value_pat})")
    shorthand_re = re.compile(r"(?<=[{,])\s*\benv\b(?=\s*[,}])") if allow_shorthand else None
    if not env_re.search(code) and (shorthand_re is None or not shorthand_re.search(code)):
        return code
    print_spans = _find_print_call_spans(code)
    span_idx = 0
    out: list[str] = []
    pos = 0
    n = len(code)
    for m in _JS_CALL_OPEN.finditer(code):
        if m.start() < pos:
            continue
        fn = m.group(1)
        if fn in _JS_KEYWORDS:
            continue
        before = code[max(0, m.start() - 200) : m.start()]
        if re.search(r"\bnew\s+$", before):
            continue
        has_dot = bool(re.search(r"\.\s*$", before))
        qualified_spawn = (
            fn in _JS_SPAWN_NAMES and has_dot and bool(_JS_SPAWN_RECEIVER.search(before))
        )
        if not qualified_spawn:
            while span_idx < len(print_spans) and print_spans[span_idx][1] < m.start():
                span_idx += 1
            in_print = (
                span_idx < len(print_spans)
                and print_spans[span_idx][0] < m.start() < print_spans[span_idx][1]
            )
            if in_print:
                continue
        if fn in _JS_SPAWN_NAMES:
            if has_dot and not qualified_spawn:
                continue
        elif _JS_RUNNER_HELPER_NAME.match(fn):
            if has_dot or CODE_PRINTS.search(fn):
                continue
        else:
            continue
        # Scan inside the call, collecting only direct options object literal arguments
        # (starting with `{` at arg_index >= 1, never callback bodies) after a command-like
        # first argument.
        depth = 1
        brace_depth = 0
        bracket_depth = 0
        first_arg_char = ""
        arg_first_char = ""
        obj_start: int | None = None
        obj_spans: list[tuple[int, int]] = []
        i = m.end()
        in_str: str | None = None
        escaped = False
        while i < n and depth > 0:
            ch = code[i]
            if in_str is not None:
                if escaped:
                    escaped = False
                elif ch == "\\":
                    escaped = True
                elif ch == in_str:
                    in_str = None
                i += 1
                continue
            if ch in ("'", '"', "`"):
                if not first_arg_char:
                    first_arg_char = ch
                if not arg_first_char:
                    arg_first_char = ch
                in_str = ch
                i += 1
                continue
            if ch == "/" and i + 1 < n:
                nxt = code[i + 1]
                if nxt == "/":
                    nl = code.find("\n", i + 2)
                    i = n if nl == -1 else nl + 1
                    continue
                if nxt == "*":
                    end = code.find("*/", i + 2)
                    i = n if end == -1 else end + 2
                    continue
            if not ch.isspace():
                if not first_arg_char:
                    first_arg_char = ch
                if not arg_first_char:
                    arg_first_char = ch
            if ch == "{":
                if depth == 1 and brace_depth == 0 and bracket_depth == 0 and arg_first_char == "{":
                    obj_start = i
                brace_depth += 1
            elif ch == "}":
                brace_depth = max(0, brace_depth - 1)
                if obj_start is not None and depth == 1 and brace_depth == 0 and bracket_depth == 0:
                    obj_spans.append((obj_start, i + 1))
                    obj_start = None
            elif ch == "[":
                bracket_depth += 1
            elif ch == "]":
                bracket_depth = max(0, bracket_depth - 1)
            elif ch == "," and depth == 1 and brace_depth == 0 and bracket_depth == 0:
                arg_first_char = ""
            elif ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
            i += 1
        first_arg_ok = bool(first_arg_char) and (
            first_arg_char in ("'", '"', "`", "[", "(")
            or first_arg_char.isalpha()
            or first_arg_char in ("_", "$")
        )
        if not first_arg_ok or not obj_spans:
            continue
        cursor = pos
        for os_start, os_end in obj_spans:
            out.append(code[cursor:os_start])
            out.append(_strip_top_level_obj_env(code[os_start:os_end], env_re, allow_shorthand))
            cursor = os_end
        out.append(code[cursor:i])
        pos = i
    out.append(code[pos:])
    return "".join(out)


def _non_python_check_env(prog: str, code: str, implicit_print: bool = False) -> str | None:
    """Default-deny check for non-Python snippets (Node/JS, Ruby, Perl, PHP).

    Only explicit in-place name-only extractions (``Object.keys(process.env)``, ``ENV.keys``),
    presence checks, length/hash reductions, named non-secret destructuring/property reads, and
    ``env:`` options inside child_process/helper calls are exempted — never a global
    ``len``/``.length`` or blanket ``env:`` exemption.
    """
    if not (implicit_print or CODE_PRINTS.search(code)):
        return None
    cleaned = code
    # Rewrite JS aliases of `process` (`const p = process; p.env[k]`) to `process.env`
    proc_aliases = list(_JS_PROCESS_ALIAS.finditer(cleaned))
    for pm in reversed(proc_aliases):
        alias = pm.group(1)
        after = re.sub(rf"\b{re.escape(alias)}\.env\b", "process.env", cleaned[pm.end() :])
        after = re.sub(
            rf"""\b{re.escape(alias)}\s*\[\s*['"]env['"]\s*\]""", 'process["env"]', after
        )
        cleaned = cleaned[: pm.end()] + after
    cleaned = _expand_js_env_destructuring(cleaned)
    for pat in _NP_SAFE_PATTERNS:
        cleaned = pat.sub(" 0 ", cleaned)
    # Strip `env: process.env` / `env: {...process.env}` inside spawn/helper options objects
    cleaned = _strip_js_spawn_env(
        cleaned,
        r"process\.env\b(?![.\[])|\{\s*\.\.\.\s*process\.env\b[^}]{0,1000}\}",
    )
    # Track JS aliases of process.env:
    # - dict aliases (`= process.env`, `{...process.env}`, `Object.assign`, `{env} = process`):
    #   allow `Object.keys(e)`, writes (`delete e.K`, `e.K = ...`), non-secret `e.NAME`, or
    #   `env: e` / `{env}` inside a spawn/helper call.
    # - collection aliases (`Object.entries`/`values`/`fromEntries` of `process.env`):
    #   allow ONLY `e.length`, never `.forEach`/`.map`/`.join`/`.filter`/`.sort`.
    js_aliases: list[tuple[int, int, str, bool]] = [
        (m.start(), m.end(), m.group(1), False) for m in _JS_ENV_DICT_ALIAS.finditer(cleaned)
    ]
    js_aliases.extend(
        (m.start(), m.end(), m.group(1), True) for m in _JS_ENV_COLLECTION_ALIAS.finditer(cleaned)
    )
    js_aliases.extend(
        (m.start(), m.end(), m.group(1) or "env", False)
        for m in _JS_DESTRUCTURED_ENV_ALIAS.finditer(cleaned)
    )
    js_aliases.extend(
        (m.start(), m.end(), m.group(1) or "env", False)
        for m in _JS_IMPORT_ENV_ALIAS.finditer(cleaned)
    )
    js_aliases.sort(key=lambda item: item[0], reverse=True)
    for start, end, alias, is_collection in js_aliases:
        after = cleaned[end:]
        if is_collection:
            around = cleaned[:start] + "\n" + after
            around_safe = re.sub(rf"\b{re.escape(alias)}\.length\b", "0", around)
            if re.search(rf"\b{re.escape(alias)}\b", around_safe):
                return f"`{prog}` code prints values from the whole environment"
            cleaned = cleaned[:start] + cleaned[end:]
            continue
        after_safe = re.sub(rf"\bObject\.keys\(\s*{re.escape(alias)}\s*\)", "[]", after)
        after_safe = _strip_js_spawn_env(
            after_safe, rf"{re.escape(alias)}\b", allow_shorthand=(alias == "env")
        )
        # Treat `delete alias.NAME` and `alias.NAME = ...` as writes, not reads
        alias_prop = rf"""\b{re.escape(alias)}(?:\.[A-Za-z0-9_]+|\[\s*['"][A-Za-z0-9_]+['"]\s*\])"""
        after_safe = re.sub(rf"\bdelete\s+{alias_prop}", "true", after_safe)
        after_safe = re.sub(rf"{alias_prop}\s*=(?!=)", "_ =", after_safe)
        # Allow reading single named non-secret properties (`env.PORT`, `env["CI"]`)
        alias_named = re.compile(
            rf"""\b{re.escape(alias)}(?:\.([A-Za-z0-9_]+)|\[\s*['"]([A-Za-z0-9_]+)['"]\s*\])"""
        )
        secret_hit = False

        def _strip_named_prop(nm: re.Match[str]) -> str:
            nonlocal secret_hit
            key = nm.group(1) or nm.group(2)
            if secret(key):
                secret_hit = True
                return nm.group(0)
            return "0"

        after_safe = alias_named.sub(_strip_named_prop, after_safe)
        if secret_hit:
            return f"`{prog}` code prints a variable that looks like a secret"
        if re.search(rf"\b{re.escape(alias)}\b", after_safe):
            return f"`{prog}` code prints values from the whole environment"
        cleaned = cleaned[:start] + cleaned[end:]
    bare = CODE_STRING.sub("''", cleaned)
    if (
        CODE_WHOLE.search(bare)
        or _JS_DYNAMIC_ENV_INDEX.search(cleaned)
        or _JS_PROCESS_INDEX_ENV.search(cleaned)
        or _PERL_DYNAMIC_ENV_INDEX.search(cleaned)
        or _RUBY_DYNAMIC_ENV_INDEX.search(cleaned)
        or _RUBY_DYNAMIC_ENV_FETCH.search(cleaned)
        or _PHP_DYNAMIC_GETENV.search(cleaned)
    ):
        return f"`{prog}` code prints values from the whole environment"
    named = CODE_NAMED.findall(cleaned) + CODE_GET.findall(cleaned)
    if any(secret(n) for n in named):
        return f"`{prog}` code prints a variable that looks like a secret"
    return None


def _norm_script_key(path_str: str, cwd: str | None) -> str:
    p = Path(path_str)
    if not p.is_absolute():
        p = (Path(cwd) if cwd else Path.cwd()) / p
    return str(p.resolve(strict=False))


def _read_script_or_inline(
    path_str: str, cwd: str | None, inline_files: dict[str, list[str]] | None = None
) -> list[str]:
    """Return all candidate script texts for ``path_str``: any inline writes to that path in the
    same command AND the file currently on disk, so an append, a write after the run, or a
    same-named file in another directory never masks the script on disk."""
    texts: list[str] = []
    if inline_files:
        for key in (path_str, _norm_script_key(path_str, cwd)):
            for t in inline_files.get(key, ()):
                if t and t not in texts:
                    texts.append(t)
    if (disk := read_script(path_str, cwd)) and disk not in texts:
        texts.append(disk)
    return texts


def _stdin_sources(
    stdin: str,
    reads: list[str] | tuple[str, ...] = (),
    piped: list[str] | tuple[str, ...] = (),
    cwd: str | None = None,
    inline_files: dict[str, list[str]] | None = None,
) -> list[tuple[str, bool]]:
    sources: list[tuple[str, bool]] = []
    for text in piped:
        if text:
            sources.append((text, False))
    for r in reads:
        if r.startswith("<<<"):
            sources.append((r[3:], False))
        else:
            for text in _read_script_or_inline(r, cwd, inline_files):
                sources.append((text, False))
    bodies = heredoc_bodies(stdin)
    if bodies:
        sources.extend((b, False) for b in bodies)
    elif not sources and stdin:
        sources.append((stdin, False))
    return sources


def _is_code_flag(prog: str, flag: str) -> tuple[bool, bool]:
    """Return ``(takes_code_arg, implicit_print)`` for an interpreter option flag."""
    if flag in CODE_FLAGS:
        return True, (flag in IMPLICIT_PRINT_FLAGS and prog in IMPLICIT_PRINT_INTERPS)
    if flag == "-E" and prog in E_CODE_INTERPS:
        return True, False
    # Combined short flags: e.g. python3 -Ic, node -pe / -ep, perl -ne / -pe, ruby -pe
    if re.fullmatch(r"-[a-zA-Z]{2,}", flag):
        letters = flag[1:]
        if prog.startswith("python"):
            # Only `-...c` takes inline code in Python (`-I`, `-E`, `-u`, `-B` are boolean flags)
            return letters.endswith("c"), False
        if prog == "perl":
            if letters[-1] in ("e", "E"):
                return True, ("p" in letters)
            return False, False
        if prog in ("node", "nodejs", "ruby"):
            if letters[-1] in ("e", "p") or ("p" in letters and "e" in letters):
                return True, ("p" in letters)
            return False, False
        if letters[-1] in ("c", "e"):
            return True, False
    return False, False


def _attached_code(prog: str, arg: str) -> tuple[str, bool] | None:
    """Extract inline code attached directly to a short code flag (e.g. ``python3 -c'...'``
    or ``perl -e'print %ENV'``) when ``arg`` is not a plain flag cluster."""
    if len(arg) <= 2 or not arg.startswith("-") or arg.startswith("--"):
        return None
    if re.fullmatch(r"-[a-zA-Z]{2,}", arg):
        return None
    prefix = arg[:2]
    if prog.startswith("python") and prefix == "-c":
        return arg[2:], False
    if prog == "perl" and prefix in ("-e", "-E"):
        return arg[2:], False
    if prog in ("node", "nodejs", "ruby") and prefix in ("-e", "-p"):
        return arg[2:], prefix == "-p"
    if prog == "php" and prefix in ("-r", "-E"):
        return arg[2:], False
    return None


def _interpreter_sources(
    prog: str,
    args: list[str],
    stdin: str,
    cwd: str | None,
    reads: list[str] | tuple[str, ...] = (),
    piped: list[str] | tuple[str, ...] = (),
    inline_files: dict[str, list[str]] | None = None,
) -> list[tuple[str, bool]]:
    """The ``(code, implicit_print)`` snippets an interpreter invocation executes (inline
    ``-c``/``-e``/``-p``/``--eval=``/``--print=``, stdin/heredoc/pipe, or a small readable
    script file)."""
    i = 0
    while i < len(args):
        a = args[i]
        if a == "-r" and prog in MODULE_R_INTERPS:
            i += 2
            continue
        if a.startswith("--eval="):
            return [(a.split("=", 1)[1], False)]
        if a.startswith("--print="):
            return [(a.split("=", 1)[1], prog in IMPLICIT_PRINT_INTERPS)]
        is_code, implicit_print = _is_code_flag(prog, a)
        if is_code:
            rest = args[i + 1 :]
            if not rest:
                return []
            if len(rest) == 1:
                return [(rest[0], implicit_print)]
            return [(rest[0], implicit_print), (" ".join(rest), implicit_print)]
        if (attached := _attached_code(prog, a)) is not None:
            return [attached]
        if a == "-":
            return _stdin_sources(stdin, reads, piped, cwd, inline_files)
        if a == "-m":
            return []
        if a in INTERP_VALUED_FLAGS or (a == "-I" and prog in INTERP_I_VALUED_INTERPS):
            i += 2
            continue
        if a == "--":
            if i + 1 < len(args):
                nxt = args[i + 1]
                if nxt == "-":
                    return _stdin_sources(stdin, reads, piped, cwd, inline_files)
                return [(t, False) for t in _read_script_or_inline(nxt, cwd, inline_files)]
            return []
        if a.startswith("-"):
            i += 1
            continue
        return [(t, False) for t in _read_script_or_inline(a, cwd, inline_files)]
    return _stdin_sources(stdin, reads, piped, cwd, inline_files)


def check_code(
    prog: str,
    code: str,
    depth: int,
    tainted: frozenset,
    cwd: str | None,
    implicit_print: bool = False,
) -> str | None:
    """Check one interpreter code snippet for direct env dumps, secret prints, or embedded
    shell/subprocess commands."""
    if ENV_RUN.search(code) or CODE_EXEC.search(_JS_REGEX_EXEC.sub("(", code)):
        return f"`{prog}` code reads or dumps the whole environment"
    if prog.startswith("python"):
        if CODE_PRINTS.search(code) and not CODE_REDUCED.search(code):
            bare = CODE_ASSIGNED.sub("=", CODE_STRING.sub("''", code))
            if CODE_IMPORT_ENVIRON.search(bare):
                bare = CODE_BARE_ENVIRON.sub("os.environ", CODE_IMPORT_ENVIRON.sub("", bare))
            if CODE_WHOLE.search(bare):
                return f"`{prog}` code prints the whole environment"
            named = CODE_NAMED.findall(code) + CODE_GET.findall(code)
            if any(secret(n) for n in named):
                return f"`{prog}` code prints a variable that looks like a secret"
    else:
        if why := _non_python_check_env(prog, code, implicit_print):
            return why
    if depth < SHELL_DEPTH:
        for embedded in embedded_commands(prog, code):
            try:
                why = judge(embedded, depth + 1, tainted, cwd)
            except ValueError:
                why = None
            if why:
                return why
    return None


def judge_words(
    rest: list[str],
    reduced: bool,
    stdin: str = "",
    tainted: frozenset = frozenset(),
    depth: int = 0,
    cwd: str | None = None,
    reads: list[str] | tuple[str, ...] = (),
    piped: list[str] | tuple[str, ...] = (),
    inline_files: dict[str, list[str]] | None = None,
) -> str | None:
    """The refusal for one command (its leading words stripped), else None. ``reduced``: its output
    goes into a hasher or counter; ``stdin``: the whole command line, the code an interpreter with
    no script reads from a here-document."""
    prog, args = Path(rest[0]).name, rest[1:]
    plain = [a for a in args if not a.startswith("-")]
    flags = "".join(a[1:] for a in args if re.fullmatch(r"-[A-Za-z]+", a))
    # a search's first plain word is its pattern, which names no file it reads
    files = plain[1:] if prog in ("grep", "egrep", "fgrep", "rg", "ag", "ack") else args
    if ENV_RUN.search(" ".join(files)) and prog in READERS and not reduced:
        quiet = prog in ("grep", "egrep", "fgrep", "rg") and any(
            a in QUIET_GREP or re.fullmatch(r"-[a-zA-Z]*[qc][a-zA-Z]*", a) for a in args
        )
        if not quiet:
            return "it reads a process's whole environment (/proc/<pid>/environ)"
    if prog in ("awk", "gawk") and not reduced:
        program = " ".join(args)
        if AWK_ENV.search(program):
            return f"`{prog}` prints the whole environment (ENVIRON)"
        if any(secret(n) for n in AWK_NAMED.findall(program)):
            return f"`{prog}` prints ENVIRON of a variable that looks like a secret"
    if prog == "printenv":
        if reduced:
            return None
        named = [a for a in plain]
        if not named:
            return "`printenv` with no variable named prints the whole environment"
        if bad := [n for n in named if secret(n)]:
            return f"`printenv {bad[0]}` prints a secret's value"
        return None
    if prog in ("set",) and not args:
        return None if reduced else "`set` with no argument prints every variable and function"
    if prog == "export" and (not args or "p" in flags and not plain):
        return None if reduced else "`export -p` prints every exported variable"
    if prog in ("declare", "typeset"):
        dump = not plain and ("p" in flags or "x" in flags or not args)
        if dump:
            return None if reduced else f"`{prog}` with no variable named prints every variable"
        if "p" in flags and (bad := [n for n in plain if secret(n)]) and not reduced:
            return f"`{prog} -p {bad[0]}` prints a secret's value"
    if prog == "env" and not plain and not any("=" in a for a in args):
        return None if reduced else "`env` with no command prints the whole environment"
    if prog in PRINTERS and not reduced and (bad := names_used(args, tainted)):
        return f"`{prog}` prints ${bad[0]}, which looks like a secret"
    if (
        prog == "curl"
        and any(CURL_VERBOSE.fullmatch(a) for a in args)
        and names_used(args, tainted)
    ):
        return "`curl` in verbose or trace mode prints the request headers, a secret included"
    if INTERPRETERS.match(prog) and not reduced:
        for code, implicit_print in _interpreter_sources(
            prog, args, stdin, cwd, reads, piped, inline_files
        ):
            if why := check_code(prog, code, depth, tainted, cwd, implicit_print):
                return why
    return None


def unwrap(rest: list[str]) -> list[str]:
    """``rest`` without leading wrappers ``strip_leading`` does not know (``nice``, ``busybox``,
    ``stdbuf``, ``uv run``, path-qualified ``/usr/bin/timeout`` / ``/usr/bin/env``), with their
    options."""
    while rest:
        head = Path(rest[0]).name
        if head == "uv" and len(rest) >= 2 and rest[1] == "run":
            i = 2
            while i < len(rest):
                tok = rest[i]
                if tok == "--":
                    i += 1
                    break
                if tok in UV_RUN_VALUED_FLAGS:
                    i += 2
                elif tok.startswith("-") and tok != "-":
                    i += 1
                else:
                    break
            inner = rest[i:]
            if not inner:
                return []
            if inner[0] == "-" or inner[0].endswith(".py"):
                rest = ["python3", *inner]
            else:
                rest = inner
            continue
        if head in EXTRA_WRAPPERS:
            valued = EXTRA_WRAPPER_VALUED.get(head, ())
            i = 1
            while i < len(rest):
                if rest[i] == "--":
                    i += 1
                    break
                if rest[i] in valued:
                    i += 2
                elif rest[i].startswith("-") or rest[i].isdigit():
                    i += 1
                else:
                    break
            rest = rest[i:]
            continue
        if ASSIGN_VALUE.fullmatch(rest[0]):
            rest = rest[1:]
            continue
        if head in STRIP_LEADING_WRAPPERS:
            candidate = [head, *rest[1:]]
            stripped, _, _ = strip_leading(candidate, None)
            if not stripped:
                return ["env"] if any(Path(w).name == "env" for w in candidate) else []
            if stripped == candidate:
                break
            rest = stripped
            continue
        break
    return rest


def find_commands(rest: list[str]) -> list[str]:
    """The command lines a ``find`` runs with ``-exec``, ``-execdir``, ``-ok`` or ``-okdir``
    (up to ``;`` or ``+``, without the ``{}`` placeholder)."""
    found: list[str] = []
    i = 0
    while i < len(rest):
        if rest[i] in FIND_EXEC:
            j = i + 1
            while j < len(rest) and rest[j] not in (";", "+", "\\;"):
                j += 1
            if inner := [w for w in rest[i + 1 : j] if w != "{}"]:
                found.append(shlex.join(inner))
            i = j
        i += 1
    return found


def taint(words: list[str], tainted: frozenset) -> frozenset:
    """``tainted`` plus every name ``words`` assign from a secret variable (``x=$GITHUB_TOKEN``,
    also after ``export``, ``declare``, ``local`` or ``readonly``); a name assigned from
    anything else is no longer tainted."""
    out = set(tainted)
    for word in words:
        m = ASSIGN_VALUE.fullmatch(word)
        if m and names_used([m.group(2)], tainted):
            out.add(m.group(1))
        elif m:  # a plain reassignment clears the name
            out.discard(m.group(1))
    return frozenset(out)


def heredoc_bodies(command: str) -> list[str]:
    """The bodies of ``command``'s here-documents (what ``_drop_heredocs`` removes)."""
    bodies: list[str] = []
    ending: str | None = None
    stack: list[str] = []
    in_backtick = False
    for line in command.split("\n"):
        if ending is not None:
            if line.strip() == ending:
                ending = None
            else:
                bodies[-1] += line + "\n"
            continue
        code, stack, in_backtick = _scan_shell_text(line, stack=stack, in_backtick=in_backtick)
        if found := HEREDOC.search(code.replace("<<<", "   ")):
            ending = found.group(2)
            bodies.append("")
    return bodies


_HEREDOC_WRITE_FILE = re.compile(
    r"""(?:>>?\s*|\btee(?:\s+-[a-zA-Z]+)*\s+)(?:'([^'\n]+)'|"([^"\n]+)"|([^\s;&|<>]+))"""
)
_INLINE_PRINT_TO_FILE = re.compile(
    rf"""\b(?:printf|echo(?:\s+-[neE]+)*)\s+(?P<str>{_QSTR})\s*>>?\s*(?:'([^'\n]+)'|"([^"\n]+)"|([^\s;&|<>]+))"""
)


def inline_heredoc_files(command: str, cwd: str | None = None) -> dict[str, list[str]]:
    """Map filenames written inline in ``command`` via heredoc (``cat > new.py <<'EOF'``) or
    ``printf``/``echo`` redirection (``printf '...' > new.py``) to their written content(s) so a
    subsequent ``python3 new.py`` in the same command is inspected."""
    files: dict[str, list[str]] = {}

    def _record(target: str, body: str) -> None:
        if not target or not body:
            return
        for key in (target, _norm_script_key(target, cwd)):
            bucket = files.setdefault(key, [])
            if body not in bucket:
                bucket.append(body)

    ending: str | None = None
    cur_targets: list[str] = []
    cur_lines: list[str] = []
    stack: list[str] = []
    in_backtick = False
    for line in command.split("\n"):
        if ending is not None:
            if line.strip() == ending:
                body = "".join(cur_lines)
                for target in cur_targets:
                    _record(target, body)
                ending = None
                cur_targets = []
                cur_lines = []
            else:
                cur_lines.append(line + "\n")
            continue
        code, stack, in_backtick = _scan_shell_text(line, stack=stack, in_backtick=in_backtick)
        cleaned_line = code.replace("<<<", "   ")
        if found := HEREDOC.search(cleaned_line):
            ending = found.group(2)
            cur_lines = []
            # Remove the `<<DELIM` part before scanning for `> file` or `tee file`
            without_hd = cleaned_line[: found.start()] + " " + cleaned_line[found.end() :]
            cur_targets = [
                m.group(1) or m.group(2) or m.group(3)
                for m in _HEREDOC_WRITE_FILE.finditer(without_hd)
            ]
        else:
            for m in _INLINE_PRINT_TO_FILE.finditer(cleaned_line):
                body = _unquote(m.group("str"))
                target = m.group(2) or m.group(3) or m.group(4)
                if target:
                    _record(target, body)
    return files


def _piped_stdin_sources(
    items: list,
    i: int,
    cwd: str | None,
    inline_files: dict[str, list[str]] | None = None,
    stdin: str = "",
) -> list[str]:
    """Code piped into ``items[i]`` from ``echo '...' | ...`` or ``cat file | ...``."""
    if not i or items[i - 1][1] not in ("|", "|&"):
        return []
    before, _, _ = strip_leading(items[i - 1][0], None)
    before = unwrap(before)
    if not before:
        return []
    prog = Path(before[0]).name
    if prog in PRINTERS:
        # Strip leading echo flags (-n, -e, -E)
        args = before[1:]
        while args and re.fullmatch(r"-[neE]+", args[0]):
            args = args[1:]
        return [" ".join(args)] if args else []
    if prog in ("cat", "head", "tail"):
        out: list[str] = []
        skip_next = False
        for a in before[1:]:
            if skip_next:
                skip_next = False
                continue
            if a == "-":
                upstream = _piped_stdin_sources(items, i - 1, cwd, inline_files, stdin)
                if upstream:
                    out.extend(upstream)
                elif stdin:
                    out.append(stdin)
                continue
            if a.startswith("-"):
                if prog in ("head", "tail") and a in ("-n", "-c"):
                    skip_next = True
                continue
            texts = _read_script_or_inline(a, cwd, inline_files)
            if texts:
                out.extend(texts)
            else:
                upstream = _piped_stdin_sources(items, i - 1, cwd, inline_files, stdin)
                if upstream:
                    out.extend(upstream)
                if stdin and stdin not in out:
                    out.append(stdin)
        if len(out) > 1:
            out.append("\n".join(out))
        return out
    return []


def _shell_script_arg(rest: list[str]) -> str | None:
    """First script path argument of a shell invocation (e.g. ``bash -e dump.sh``), else None."""
    if not rest or Path(rest[0]).name not in SHELLS or shell_string(rest) is not None:
        return None
    i = 1
    while i < len(rest):
        a = rest[i]
        if a == "--":
            return rest[i + 1] if i + 1 < len(rest) else None
        if a in ("-o", "+o"):
            i += 2
            continue
        if a.startswith(("-", "+")):
            i += 1
            continue
        return a
    return None


def stdin_shell(rest: list[str]) -> bool:
    """Whether ``rest`` is a shell that reads its commands from stdin (no ``-c``, no script)."""
    return (
        Path(rest[0]).name in SHELLS
        and shell_string(rest) is None
        and not [a for a in rest[1:] if not a.startswith("-")]
    )


def judge_stdin_shell(
    items: list,
    i: int,
    reads: list[str],
    command: str,
    depth: int,
    tainted: frozenset,
    cwd: str | None = None,
) -> str | None:
    """The refusal for a shell at ``items[i]`` that runs what is fed to it: a here-string, a
    here-document or the echo before a pipe."""
    if depth >= SHELL_DEPTH:
        return None
    fed = [r[3:] for r in reads if r.startswith("<<<")]
    fed += heredoc_bodies(command)
    if i and items[i - 1][1] in ("|", "|&"):
        before, _, _ = strip_leading(items[i - 1][0], None)
        if before and Path(before[0]).name in PRINTERS | {"cat"}:
            fed.append(" ".join(before[1:]))
    for text in fed:
        try:
            why = judge(text, depth + 1, tainted, cwd)
        except ValueError:
            why = None
        if why:
            return why
    return None


def judge(
    command: str,
    depth: int = 0,
    tainted: frozenset = frozenset(),
    cwd: str | None = None,
    *,
    _legacy_comments: bool = False,
    _raw_heredocs: bool = True,
) -> str | None:
    """The reason ``command`` is refused, else None. ``tainted``: names assigned from a secret
    variable by an outer command line."""
    items = pipelines(command, _hash_comments=_legacy_comments, _raw_heredocs=_raw_heredocs)
    orig_tainted = tainted
    inline_files = inline_heredoc_files(command, cwd)
    cur_path: Path | None = Path(cwd) if cwd else Path.cwd()
    for i, (words, _sep, reads) in enumerate(items):
        # a segment whose output a later segment of its pipeline reduces to a length or a digest
        j, reduced = i, False
        while j < len(items) and items[j][1] in ("|", "|&"):
            j += 1
            reduced = reduced or reduces(items[j][0])
        if not reduced and any(ENV_RUN.search(r) for r in reads):
            return "it reads a process's whole environment (/proc/<pid>/environ)"
        rest, _, cur_path = strip_leading(words, cur_path)
        cur_cwd = str(cur_path) if cur_path is not None else cwd
        prefix = words[: len(words) - len(rest)]
        tainted = taint(prefix, tainted)
        rest = unwrap(rest)
        if rest and Path(rest[0]).name in ("export", "declare", "typeset", "local", "readonly"):
            tainted = taint(rest[1:], tainted)
        if rest and Path(rest[0]).name == "unset":
            tainted = tainted - set(rest[1:])
        if not rest:
            if any(Path(w).name == "env" for w in prefix) and not reduced:
                return "`env` with no command prints the whole environment"
            continue
        if Path(rest[0]).name == "eval":
            if depth < SHELL_DEPTH:
                try:
                    why = judge(" ".join(rest[1:]), depth + 1, tainted, cur_cwd)
                except ValueError:
                    why = None
                if why:
                    return why
            continue
        if (inner := shell_string(rest)) is not None:
            if depth < SHELL_DEPTH:
                try:
                    why = judge(inner, depth + 1, tainted, cur_cwd)
                except ValueError:
                    why = None
                if why:
                    return why
            continue
        if stdin_shell(rest) and not reduced:
            if why := judge_stdin_shell(items, i, reads, command, depth, tainted, cur_cwd):
                return why
            continue
        if (
            (sh_script := _shell_script_arg(rest)) is not None
            and not reduced
            and depth < SHELL_DEPTH
        ):
            for script_text in _read_script_or_inline(sh_script, cur_cwd, inline_files):
                try:
                    why = judge(script_text, depth + 1, tainted, cur_cwd)
                except ValueError:
                    why = None
                if why:
                    return why
            continue
        if Path(rest[0]).name == "find" and not reduced and depth < SHELL_DEPTH:
            for found in find_commands(rest):
                if why := judge(found, depth + 1, tainted, cur_cwd):
                    return why
        fed = [r[3:] for r in reads if r.startswith("<<<")]
        if fed and not reduced and Path(rest[0]).name in READERS and names_used(fed, tainted):
            return f"`{Path(rest[0]).name}` prints ${names_used(fed, tainted)[0]}, which looks like a secret"
        piped = _piped_stdin_sources(items, i, cur_cwd, inline_files, command)
        if why := judge_words(
            rest, reduced, command, tainted, depth, cur_cwd, reads, piped, inline_files
        ):
            return why
    if not _legacy_comments and "#" in command:
        for raw_hd in (True, False):
            if not raw_hd and drop_heredocs(command) == _drop_heredocs(command):
                break
            try:
                why = judge(
                    command,
                    depth,
                    orig_tainted,
                    cwd,
                    _legacy_comments=True,
                    _raw_heredocs=raw_hd,
                )
            except ValueError:
                continue
            if why:
                return why
    return None


def verdict(payload: dict) -> tuple[int, str]:
    """The hook's exit code and its stderr line for one tool call."""
    if payload.get("tool_name") not in (None, "Bash"):
        return 0, ""
    command = (payload.get("tool_input") or {}).get("command")
    if not isinstance(command, str) or not command.strip():
        return 0, ""
    raw_cwd = payload.get("cwd")
    cwd = raw_cwd if isinstance(raw_cwd, str) and raw_cwd else None
    why = judge(command, cwd=cwd)
    if why is None:
        return 0, ""
    return 2, f"secret_env_guard: refused, {why}. {HOW}"


def main() -> int:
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
