"""verifier_pass.py: the one predicate for "this is a Codex verifier pass on this head", read from a PR's REST reviews and
issue comments, so the guards that refuse a repeat Codex pass (cloud_verifier.py's `verify` and `thread`, and
omnigent_agent.py's `start`) cannot drift from each other or from gatekeeper's `passes()` (#3003).

The rules are `passes()`'s: the verifier heading is the start of the body (a review that only quotes or discusses an
earlier verdict is no pass) and the author is trusted, since anyone can review a public repo: the PR's author, the
account running the guard, or a writer (a collaborator permission of write or more, which the caller reads). A
comment of cloud_verifier.py's own counts on its own format: a body that starts `## Verifier report` (its folded
report) or `Head:` (a thread's), with a `Head: <sha>` line and a `Verifier: codex/..., pass <n>` line in it.
No imports beyond the standard library and the gatekeeper skill's folding.py, found where the host installed that
skill when the caller has not put it on the path, so a VM that has the pack's scripts can run it.
"""

from __future__ import annotations

import json
import re
import sys
from collections.abc import Callable, Iterable, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, NamedTuple

try:
    from folding import machine
except (
    ImportError
):  # a caller that loaded this file alone: the gatekeeper skill's folding.py, beside this tree's
    # importing it would cache its bytecode in the installed skill folder, an untracked change there
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from _installed import installed

    sys.path.insert(0, str(installed("gatekeeper")))
    from folding import machine

# gatekeeper.py's PASS, with the Codex family (including qualifiers such as `, same-family`): a review's heading,
# which is the start of the body
HEADING = re.compile(r"Verifier \((codex[^)\n]*)\), pass (\d+)")
# any verifier family's review heading, so another family's verdict never counts as new evidence
ANY_HEADING = re.compile(r"Verifier \([^)\n]+\), pass \d+")
# cloud_verifier.py's comment headings and thread signatures
VERIFIER_REPORT_HEADING = re.compile(r"^## Verifier report\s*$", re.MULTILINE)
VERIFIER_QUESTION_HEADING = re.compile(r"^## Verifier question\s*$", re.MULTILINE)
OWN_START = re.compile(r"## Verifier report\s*$|Head: ", re.MULTILINE)
SIGNATURE = re.compile(r"^Verifier: (codex[^\n]*?), pass (\d+)\s*$", re.MULTILINE)
ANY_SIGNATURE = re.compile(r"^Verifier: [^\n]+, pass \d+\s*$", re.MULTILINE)
VERDICT_LINE = re.compile(r"^VERDICT:\s*\S", re.MULTILINE)
SATISFIED_LINE = re.compile(r"^SATISFIED:\s*(\S+)", re.MULTILINE)
# gatekeeper's fold() always puts the visible verdict summary before the first <details> tag, so anything
# inside or after the first <details> tag (nested folds, inline-coded or fenced </details>) never overrides it
_DETAILS_OPEN = re.compile(r"<details(?=[\s/>])", re.IGNORECASE)
# explicit proof/evidence markers required for a newly created PR comment to authorize evidence-only re-verify (#5470)
EVIDENCE_HEADING = re.compile(r"^[ ]{0,3}#{1,6}[ \t]+Evidence[ \t]*$", re.IGNORECASE)
NEXT_HEADING = re.compile(r"^[ ]{0,3}#{1,6}(?:[ \t]+|$)")
EVIDENCE_LABEL = re.compile(
    r"^(?:(?:[-*+]|[0-9]+[.)])\s+)?(?:Manual|Evidence|Proof):\s+\S", re.IGNORECASE
)
EMPTY_EVIDENCE_LABEL = re.compile(
    r"^(?:(?:[-*+]|[0-9]+[.)])\s+)?(?:Manual|Evidence|Proof):$", re.IGNORECASE
)
HEAD_STAMP_LINE = re.compile(
    r"^[ ]{0,3}Head:[ \t]+(?:`([0-9a-fA-F]{7,40})`(?!`)|([0-9a-fA-F]{7,40})\b(?!`))"
)
_FENCE_OPEN = re.compile(r"^[ ]{0,3}(`{3,}|~{3,})(.*)$")
_THEMATIC_BREAK = re.compile(r"^[ ]{0,3}(?:(?:\*[ \t]*){3,}|(?:-[ \t]*){3,}|(?:_[ \t]*){3,})$")
_SETEXT_UNDERLINE = re.compile(r"^[ ]{0,3}(?:=+|-+)[ \t]*$")
_BLOCKQUOTE_LINE = re.compile(r"^[ ]{0,3}>")
_LIST_ITEM_INTERRUPT = re.compile(r"^[ ]{0,3}(?:[-+*]|1[.)])[ \t]+\S")
_LIST_MARKER_TOKEN = re.compile(r"[-+*]|[0-9]{1,9}[.)]")
_LIST_SIBLING_MARKER = re.compile(r"^[ ]{0,3}(?:[-+*]|[0-9]{1,9}[.)])(?:[ \t]|$)")
_HTML_BLOCK_OPEN = re.compile(
    r"^[ ]{0,3}(?:"
    r"<!--"
    r"|<\?"
    r"|<![A-Za-z]"
    r"|<!\[CDATA\["
    r"|<(?:pre|script|style|textarea)(?:[ \t>]|$)"
    r"|</?(?:address|article|aside|base|basefont|blockquote|body|caption|center|col|colgroup|"
    r"dd|details|dialog|dir|div|dl|dt|fieldset|figcaption|figure|footer|form|frame|frameset|"
    r"h[1-6]|head|header|hr|html|iframe|legend|li|link|main|menu|menuitem|nav|noframes|ol|"
    r"optgroup|option|p|param|search|section|summary|table|tbody|td|tfoot|th|thead|title|tr|"
    r"track|ul)(?:[ \t]|$|/?>)"
    r")",
    re.IGNORECASE,
)
_ASCII_PUNCT = frozenset(r"""!"#$%&'()*+,-./:;<=>?@[\]^_`{|}~""")
# GitHub's collaborator permissions that write
WRITE = ("admin", "maintain", "write")
_MIN_UTC = datetime.min.replace(tzinfo=timezone.utc)


class _PassInfo(NamedTuple):
    family: str
    pass_num: int
    satisfied: str
    timestamp: datetime | None


def parse_timestamp(value: Any) -> datetime | None:
    """Parse an ISO-8601 timestamp with an explicit timezone (e.g. GitHub's `2026-12-27T01:00:00Z`) to UTC,
    else None (missing or ambiguous timestamps fail closed)."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return None
    try:
        return dt.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        return None


def parse_json_arrays(text: str) -> list[Any]:
    """Decode `gh api --paginate`'s concatenated JSON arrays; raises `ValueError` or `TypeError` on blank or
    malformed JSON (distinguishing blank output from a literal `[]`)."""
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


def pr_author_login(pull: Any) -> str | None:
    """The non-empty PR author login from a GitHub pull object, else None."""
    if not isinstance(pull, dict):
        return None
    user = pull.get("user")
    if not isinstance(user, dict):
        return None
    login = user.get("login")
    return login if isinstance(login, str) and login.strip() else None


def _visible_body(body: str) -> str:
    """The visible prefix of `body` strictly before the first `<details` tag."""
    return _DETAILS_OPEN.split(body, maxsplit=1)[0]


def _satisfied_value(body: str) -> str:
    """The lowercased first token of the last `SATISFIED:` line in `body`, else ''."""
    matches = SATISFIED_LINE.findall(body)
    return matches[-1].lower() if matches else ""


def _verdict_comment_timestamp(item: dict[str, Any]) -> datetime | None:
    """The UTC timestamp of a verifier comment (`created_at`, or the latest of `created_at` and `updated_at` when
    `created_at` is present), else None."""
    created = parse_timestamp(item.get("created_at"))
    if created is None:
        return None
    updated = parse_timestamp(item.get("updated_at"))
    return max(created, updated) if updated is not None else created


def _is_verifier_comment(body: str) -> bool:
    """Whether a PR comment is a verifier report, verifier question, or verdict heading rather than newly posted
    evidence. A comment starting with `Head: ` counts as a verifier thread report only when it carries identifying
    verifier fields (`Verifier:`, `VERDICT:`, or `SATISFIED:`), so head-stamped proof comments are not discarded."""
    text = machine(body)
    if (
        VERIFIER_REPORT_HEADING.match(text)
        or VERIFIER_QUESTION_HEADING.match(text)
        or ANY_HEADING.match(body)
    ):
        return True
    return bool(
        text.startswith("Head: ")
        and (ANY_SIGNATURE.search(text) or VERDICT_LINE.search(text) or SATISFIED_LINE.search(text))
    )


def _fence_open(line: str) -> tuple[str, int] | None:
    """If `line` opens a CommonMark fenced code block (``` or ~~~ with 0-3 leading spaces), return `(char, length)`."""
    m = _FENCE_OPEN.match(line)
    if not m:
        return None
    marker, info = m.group(1), m.group(2)
    if marker[0] == "`" and "`" in info:
        return None
    return marker[0], len(marker)


def _is_fence_close(line: str, fence: tuple[str, int]) -> bool:
    """Whether `line` closes `fence` (0-3 leading spaces, same char, >= length, optional trailing spaces)."""
    char, length = fence
    return bool(re.match(rf"^[ ]{{0,3}}{re.escape(char)}{{{length},}}[ \t]*$", line))


def _find_closing_backticks(line: str, start: int, count: int) -> int:
    """Return the index of the next run of exactly `count` backticks at or after `start`, else -1."""
    pos = start
    length = len(line)
    while pos < length:
        idx = line.find("`", pos)
        if idx == -1:
            return -1
        run_end = idx
        while run_end < length and line[run_end] == "`":
            run_end += 1
        if run_end - idx == count:
            return idx
        pos = run_end
    return -1


def _interrupts_paragraph(
    line: str, *, allow_setext: bool = True, allow_sibling_list: bool = False
) -> bool:
    """Whether `line` terminates a CommonMark paragraph (blank line, ATX heading, fenced code opener,
    thematic break, setext heading underline when not a lazy continuation, blockquote, list item
    — including sibling ordered/bullet markers at an active list's margin — or HTML block types 1-6)."""
    return bool(
        not line.strip()
        or NEXT_HEADING.match(line)
        or _fence_open(line) is not None
        or _THEMATIC_BREAK.match(line)
        or (allow_setext and _SETEXT_UNDERLINE.match(line))
        or _BLOCKQUOTE_LINE.match(line)
        or _LIST_ITEM_INTERRUPT.match(line)
        or (allow_sibling_list and _LIST_SIBLING_MARKER.match(line))
        or _HTML_BLOCK_OPEN.match(line)
    )


def _consume_columns(
    line: str, pos: int, col: int, vs: int, count: int
) -> tuple[int, int, int] | None:
    """Consume exactly `count` columns of leading spaces/tabs (4-column tab stops, per CommonMark
    0.31.2 #tabs) from `(pos, col, vs)`, returning the updated `(pos, col, vs)` or None."""
    take = min(vs, count)
    vs -= take
    col += take
    count -= take
    length = len(line)
    while count > 0 and pos < length:
        ch = line[pos]
        if ch == " ":
            pos += 1
            col += 1
            count -= 1
        elif ch == "\t":
            step = 4 - (col % 4)
            pos += 1
            if step <= count:
                col += step
                count -= step
            else:
                col += count
                vs = step - count
                count = 0
        else:
            return None
    return (pos, col, vs) if count == 0 else None


def _leading_ws(line: str, pos: int, col: int, vs: int) -> tuple[int, int, int]:
    """Return `(ws_cols, end_pos, end_col)` for all leading spaces/tabs from `(pos, col, vs)`."""
    ws_cols = vs
    cur_col = col + vs
    length = len(line)
    while pos < length:
        ch = line[pos]
        if ch == " ":
            ws_cols += 1
            cur_col += 1
            pos += 1
        elif ch == "\t":
            step = 4 - (cur_col % 4)
            ws_cols += step
            cur_col += step
            pos += 1
        else:
            break
    return ws_cols, pos, cur_col


def _expand_leading_indent(line: str, pos: int, col: int, vs: int) -> str:
    """Expand leading spaces/tabs (including virtual spaces from a partially consumed tab) from
    `(pos, col, vs)` into exact column spaces, leaving the remainder of `line` verbatim."""
    ws_cols, end_pos, _ = _leading_ws(line, pos, col, vs)
    return (" " * ws_cols) + line[end_pos:]


def _match_blockquote_prefix(line: str, pos: int, col: int, vs: int) -> tuple[int, int, int] | None:
    """Match a CommonMark blockquote marker (0-3 leading columns, `>`, optional 1 column of
    whitespace) from `(pos, col, vs)`, returning the updated `(pos, col, vs)` or None."""
    ws_cols, non_ws, non_ws_col = _leading_ws(line, pos, col, vs)
    if ws_cols > 3 or non_ws >= len(line) or line[non_ws] != ">":
        return None
    next_pos, next_col, next_vs = non_ws + 1, non_ws_col + 1, 0
    after_opt = _consume_columns(line, next_pos, next_col, next_vs, 1)
    return after_opt if after_opt is not None else (next_pos, next_col, next_vs)


def _match_list_marker(
    line: str, pos: int, col: int, vs: int, *, can_interrupt_only: bool
) -> tuple[int, int, int, int] | None:
    """Match a CommonMark list item marker at `(pos, col, vs)`, returning
    `(indent_cols, next_pos, next_col, next_vs)` or None."""
    ws_cols, marker_pos, marker_col = _leading_ws(line, pos, col, vs)
    if ws_cols > 3 or marker_pos >= len(line):
        return None
    m = _LIST_MARKER_TOKEN.match(line, marker_pos)
    if not m:
        return None
    marker = m.group(0)
    after_marker_pos = m.end()
    after_marker_col = marker_col + len(marker)
    post_ws_cols, content_pos, content_col = _leading_ws(
        line, after_marker_pos, after_marker_col, 0
    )
    if content_pos == len(line):
        if can_interrupt_only:
            return None
        return ws_cols + len(marker) + 1, content_pos, content_col, 0
    if post_ws_cols == 0:
        return None
    if can_interrupt_only and marker[0].isdigit() and marker[:-1] != "1":
        return None
    if post_ws_cols <= 4:
        return ws_cols + len(marker) + post_ws_cols, content_pos, content_col, 0
    consumed = _consume_columns(line, after_marker_pos, after_marker_col, 0, 1)
    assert consumed is not None
    next_pos, next_col, next_vs = consumed
    return ws_cols + len(marker) + 1, next_pos, next_col, next_vs


def _match_containers(
    line: str, containers: Sequence[tuple[str, int]]
) -> tuple[int, int, int, int]:
    """Match as many open CommonMark containers from `containers` (outer to inner) as `line`
    satisfies, returning `(matched_count, pos, col, virtual_spaces)`."""
    pos = col = vs = 0
    matched = 0
    for kind, indent in containers:
        if kind == "quote":
            nxt = _match_blockquote_prefix(line, pos, col, vs)
        else:
            nxt = _consume_columns(line, pos, col, vs, indent)
        if nxt is None:
            break
        pos, col, vs = nxt
        matched += 1
    return matched, pos, col, vs


def _advance_containers(
    line: str, containers: Sequence[tuple[str, int]], in_paragraph: bool
) -> tuple[list[tuple[str, int]], str, bool]:
    """Update the active CommonMark container stack for `line`, returning
    `(next_containers, inner_line, next_in_paragraph)`."""
    matched_count, pos, col, vs = _match_containers(line, containers)
    active = list(containers[:matched_count])
    new_containers: list[tuple[str, int]] = []
    at_list_margin = matched_count < len(containers) and containers[matched_count][0] == "list"
    can_interrupt_only = in_paragraph and not at_list_margin
    while True:
        rem = _expand_leading_indent(line, pos, col, vs)
        if not rem.strip():
            break
        q = _match_blockquote_prefix(line, pos, col, vs)
        if q is not None:
            new_containers.append(("quote", 0))
            pos, col, vs = q
            can_interrupt_only = False
            continue
        if _THEMATIC_BREAK.match(rem):
            break
        lm = _match_list_marker(line, pos, col, vs, can_interrupt_only=can_interrupt_only)
        if lm is not None:
            indent, pos, col, vs = lm
            new_containers.append(("list", indent))
            can_interrupt_only = False
            continue
        break
    inner = _expand_leading_indent(line, pos, col, vs)
    if new_containers:
        next_containers = active + new_containers
        allow_setext = False
    elif matched_count < len(containers):
        if not inner.strip():
            preserved = list(active)
            for kind, indent in containers[matched_count:]:
                if kind != "list":
                    break
                preserved.append((kind, indent))
            return preserved, inner, False
        if in_paragraph and not _interrupts_paragraph(inner, allow_setext=False):
            return list(containers), inner, True
        next_containers = active
        allow_setext = False
    else:
        next_containers = active
        allow_setext = in_paragraph
    next_in_paragraph = bool(
        inner.strip() and not _interrupts_paragraph(inner, allow_setext=allow_setext)
    )
    return next_containers, inner, next_in_paragraph


def _find_closing_backticks_in_paragraph(
    lines: list[str],
    line_idx: int,
    start: int,
    count: int,
    containers: Sequence[tuple[str, int]] = (),
    line_inner: str | None = None,
) -> tuple[int, int] | None:
    """Return `(close_line, close_end)` for the next run of exact length `count` backticks within
    the current paragraph (stopping at a blank line or any CommonMark block-interrupting line
    relative to `containers`, and never crossing out of a single-line ATX heading), else None."""
    close_idx = _find_closing_backticks(lines[line_idx], start, count)
    if close_idx != -1:
        return line_idx, close_idx + count
    head_check = lines[line_idx] if line_inner is None else line_inner
    if NEXT_HEADING.match(head_check):
        return None
    for j in range(line_idx + 1, len(lines)):
        nxt = lines[j]
        matched_count, inner_pos, inner_col, inner_vs = _match_containers(nxt, containers)
        rem = _expand_leading_indent(nxt, inner_pos, inner_col, inner_vs)
        at_list_margin = matched_count < len(containers) and containers[matched_count][0] == "list"
        if _interrupts_paragraph(
            rem,
            allow_setext=(matched_count == len(containers)),
            allow_sibling_list=at_list_margin,
        ):
            return None
        close_idx = _find_closing_backticks(nxt, inner_pos, count)
        if close_idx != -1:
            return j, close_idx + count
    return None


def _iter_markdown_lines(body: str) -> Iterable[tuple[str, bool]]:
    """Yield `(line, in_fence)` for each content line in `body`, tracking fenced code blocks,
    HTML comments (`<!-- ... -->`, including multiline), backslash-escaped ASCII punctuation, and
    inline backtick code spans (including spans wrapped across soft line breaks within a paragraph)."""
    lines = body.splitlines()
    fence: tuple[str, int] | None = None
    in_comment = False
    code_span_close: tuple[int, int] | None = None
    containers: list[tuple[str, int]] = []
    in_paragraph = False
    for line_idx, line in enumerate(lines):
        if fence is not None:
            if _is_fence_close(line, fence):
                fence = None
            else:
                yield line, True
            continue
        if not in_comment and code_span_close is None:
            opened = _fence_open(line)
            if opened is not None:
                fence = opened
                containers = []
                in_paragraph = False
                continue
        if code_span_close is not None and line_idx < code_span_close[0]:
            yield line, False
            continue
        line_inner = line
        if not in_comment and code_span_close is None:
            containers, line_inner, in_paragraph = _advance_containers(
                line, containers, in_paragraph
            )
        out: list[str] = []
        pos = 0
        length = len(line)
        if code_span_close is not None:
            _, close_end = code_span_close
            out.append(line[:close_end])
            pos = close_end
            code_span_close = None
        while pos < length:
            if in_comment:
                end = line.find("-->", pos)
                if end == -1:
                    break
                pos = end + 3
                in_comment = False
                continue
            ch = line[pos]
            if ch == "\\" and pos + 1 < length and line[pos + 1] in _ASCII_PUNCT:
                out.append(line[pos : pos + 2])
                pos += 2
                continue
            if ch == "`":
                run_end = pos
                while run_end < length and line[run_end] == "`":
                    run_end += 1
                count = run_end - pos
                match = _find_closing_backticks_in_paragraph(
                    lines, line_idx, run_end, count, containers, line_inner
                )
                if match is not None:
                    close_line, close_end = match
                    if close_line == line_idx:
                        out.append(line[pos:close_end])
                        pos = close_end
                    else:
                        out.append(line[pos:])
                        code_span_close = (close_line, close_end)
                        pos = length
                else:
                    out.append(line[pos:run_end])
                    pos = run_end
                continue
            if line.startswith("<!--", pos):
                pos += 4
                in_comment = True
                continue
            out.append(ch)
            pos += 1
        cleaned = "".join(out)
        if code_span_close is None:
            opened = _fence_open(cleaned)
            if opened is not None:
                fence = opened
                containers = []
                in_paragraph = False
                continue
        yield cleaned, False


def _has_evidence_marker(body: str) -> bool:
    """Whether `body` explicitly carries proof/evidence via a documented marker (a complete `## Evidence` heading
    with non-blank, non-comment, non-`Head:`-stamp, non-empty-label content before the next markdown heading, or a
    `Manual:`, `Evidence:`, or `Proof:` line with non-whitespace content on the same line), ignoring headings,
    labels, and HTML comments outside fenced code blocks while counting non-blank fenced log blocks inside an
    already-opened `## Evidence` section as valid evidence content."""
    in_evidence = False
    for line, in_fence in _iter_markdown_lines(body):
        if in_fence:
            if in_evidence and line.strip():
                return True
            continue
        if EVIDENCE_LABEL.match(line):
            return True
        if EVIDENCE_HEADING.match(line):
            in_evidence = True
            continue
        if in_evidence:
            if NEXT_HEADING.match(line):
                in_evidence = False
                continue
            head_match = HEAD_STAMP_LINE.match(line)
            if head_match and not line[head_match.end() :].strip():
                continue
            stripped = line.strip()
            if not stripped or EMPTY_EVIDENCE_LABEL.match(stripped):
                continue
            return True
    return False


def _has_mismatched_head_stamp(body: str, head: str) -> bool:
    """Whether `body` carries an unfenced `Head: <sha>` line targeting a different commit than `head`."""
    target = head.strip().lower()
    if not target:
        return False
    for line, in_fence in _iter_markdown_lines(body):
        if in_fence:
            continue
        m = HEAD_STAMP_LINE.match(line)
        if m:
            stamp = (m.group(1) or m.group(2)).lower()
            if not (target.startswith(stamp) or stamp.startswith(target)):
                return True
    return False


def _is_bot(user: Any) -> bool:
    """Whether a GitHub user object represents a bot account."""
    if not isinstance(user, dict):
        return False
    if str(user.get("type") or "").lower() == "bot":
        return True
    login = user.get("login")
    return isinstance(login, str) and login.lower().endswith("[bot]")


def can_write(permission: str) -> bool:
    """Whether a collaborator permission (`gh api .../collaborators/<login>/permission --jq .permission`) writes."""
    return permission.strip() in WRITE


def trusted(item: Any, logins: Iterable[str], writer: Callable[[str], bool]) -> bool:
    """Whether the review or comment `item` is by the PR's author or the account running the guard (`logins`), or by
    a login `writer` says can write."""
    user = item.get("user") if isinstance(item, dict) else None
    login = user.get("login") if isinstance(user, dict) else None
    return bool(login) and (login in set(logins) or writer(login))


def _trusted_evidence_author(
    item: Any, logins: Iterable[str], writer: Callable[[str], bool]
) -> bool:
    """Whether the author of an evidence comment is trusted: a bot account never bypasses write-permission checks
    merely by matching the PR author's login."""
    user = item.get("user") if isinstance(item, dict) else None
    login = user.get("login") if isinstance(user, dict) else None
    if not isinstance(login, str) or not login:
        return False
    if _is_bot(user):
        return writer(login)
    return login in set(logins) or writer(login)


def _codex_pass_info(
    item: Any,
    head: str,
    logins: Iterable[str],
    writer: Callable[[str], bool],
    comment: bool = False,
) -> _PassInfo | None:
    if not isinstance(item, dict):
        return None
    body = item.get("body") or ""
    if comment:
        text = machine(body)
        found = (
            OWN_START.match(text)
            and re.search(rf"^Head: {re.escape(head)}\s*$", text, re.MULTILINE)
            and SIGNATURE.search(text)
        )
        # prefer visible verdict lines over folded details so an example inside <details> never overrides it
        satisfied = _satisfied_value(_visible_body(body)) or _satisfied_value(text)
        timestamp = _verdict_comment_timestamp(item)
    else:
        found = HEADING.match(body) if item.get("commit_id") == head else None
        # read ONLY the visible review body (outside <details>...</details>) so folded examples never override it
        satisfied = _satisfied_value(_visible_body(body))
        timestamp = parse_timestamp(item.get("submitted_at"))
    # the cheap reads first: the writer lookup is a request
    if not found or not trusted(item, logins, writer):
        return None
    return _PassInfo(found[1], int(found[2]), satisfied, timestamp)


def codex_pass(
    item: Any,
    head: str,
    logins: Iterable[str],
    writer: Callable[[str], bool],
    comment: bool = False,
) -> tuple[str, int] | None:
    """The (family, pass number) of the Codex verifier pass that `item` (a review, or with `comment` an issue
    comment) is on `head`, else None."""
    info = _codex_pass_info(item, head, logins, writer, comment=comment)
    return (info.family, info.pass_num) if info else None


def latest_evidence_after(
    comments: Iterable[Any],
    verdict_at: datetime,
    logins: Iterable[str] = (),
    writer: Callable[[str], bool] = lambda login: False,
    head: str = "",
) -> datetime | None:
    """The newest UTC `created_at` timestamp of a newly created trusted non-verifier PR comment carrying an explicit
    evidence marker (`## Evidence`, `Manual:`, `Evidence:`, or `Proof:`) strictly after `verdict_at`, else None.
    Comment edits (`updated_at` alone), plain status updates, `## Verifier question` comments, and comments whose
    explicit `Head: <sha>` stamp targets another commit do not qualify."""
    logins = set(logins)
    newest: datetime | None = None
    for item in comments:
        if not isinstance(item, dict):
            continue
        body = item.get("body") or ""
        if (
            not body.strip()
            or _is_verifier_comment(body)
            or _has_mismatched_head_stamp(body, head)
            or not _has_evidence_marker(body)
        ):
            continue
        ts = parse_timestamp(item.get("created_at"))
        if ts is None or ts <= verdict_at:
            continue
        if not _trusted_evidence_author(item, logins, writer):
            continue
        if newest is None or ts > newest:
            newest = ts
    return newest


def _codex_passes(
    reviews: list[Any],
    comments: list[Any],
    head: str,
    logins: set[str],
    writer: Callable[[str], bool],
) -> list[_PassInfo]:
    return [
        info
        for info in (
            *(_codex_pass_info(r, head, logins, writer) for r in reviews),
            *(_codex_pass_info(c, head, logins, writer, comment=True) for c in comments),
        )
        if info is not None
    ]


def _evidence_reverify_from_passes(
    passes: list[_PassInfo],
    comments: list[Any],
    head: str,
    logins: set[str],
    writer: Callable[[str], bool],
) -> datetime | None:
    if not passes or any(p.satisfied == "yes" for p in passes):
        return None
    # Fail closed if any relevant verdict on `head` lacks a valid parseable timestamp
    if any(p.timestamp is None for p in passes):
        return None
    latest_ts = max(p.timestamp for p in passes if p.timestamp is not None)
    # Every verdict at the latest timestamp and the highest-numbered verdict must be `SATISFIED: no`
    if any(p.satisfied != "no" for p in passes if p.timestamp == latest_ts):
        return None
    highest_pass = max(passes, key=lambda p: (p.pass_num, p.timestamp or _MIN_UTC))
    if highest_pass.satisfied != "no":
        return None
    # Require evidence strictly newer than EVERY relevant verdict timestamp on `head`
    return latest_evidence_after(comments, latest_ts, logins, writer, head=head)


def evidence_reverify_at(
    reviews: list[Any],
    comments: list[Any],
    head: str,
    logins: Iterable[str] = (),
    writer: Callable[[str], bool] = lambda login: False,
) -> datetime | None:
    """Whether an evidence-only Codex re-verify is permitted on `head` (#5470): returns the newest newly created
    trusted non-verifier evidence comment timestamp strictly after every relevant Codex verdict timestamp on `head`
    when every verdict has a valid timestamp, the latest verdict ended `SATISFIED: no`, and no Codex pass on `head`
    ended `SATISFIED: yes`; else None (fail closed)."""
    logins_set = set(logins)
    passes = _codex_passes(reviews, comments, head, logins_set, writer)
    return _evidence_reverify_from_passes(passes, comments, head, logins_set, writer)


def earlier_codex_pass(
    reviews: list[Any],
    comments: list[Any],
    head: str,
    logins: Iterable[str] = (),
    writer: Callable[[str], bool] = lambda login: False,
    *,
    allow_evidence_reverify: bool = True,
) -> tuple[str, str] | None:
    """The (family, pass) of the newest Codex verifier pass already on `head`, else None. A second pass on an
    unchanged head repeats the first one's reading at the same cost, so the lead pushes a fix, or starts another
    route, instead (#2870), unless `allow_evidence_reverify` is true, every Codex verdict on `head` has a valid
    timestamp, the latest ended `SATISFIED: no` (with no `SATISFIED: yes` pass on `head`), and newly created trusted
    PR evidence was posted strictly after every verdict timestamp (#5470). `logins` are the PR's author and the
    account running the guard."""
    logins_set = set(logins)
    passes = _codex_passes(reviews, comments, head, logins_set, writer)
    if not passes:
        return None
    if (
        allow_evidence_reverify
        and _evidence_reverify_from_passes(passes, comments, head, logins_set, writer) is not None
    ):
        return None
    best = max(passes, key=lambda p: (p.pass_num, p.timestamp or _MIN_UTC))
    return best.family, str(best.pass_num)
