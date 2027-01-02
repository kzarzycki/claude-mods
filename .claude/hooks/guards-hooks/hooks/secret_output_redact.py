#!/usr/bin/env python3
"""A Claude Code PostToolUse hook on Bash: redact private key blocks and long base64 strings
from Bash tool output via ``hookSpecificOutput.updatedToolOutput`` (#5780).

Defense-in-depth behind ``secret_env_guard.py`` (PreToolUse). Claude Code 2.1.121+ replaces a
tool's output before sending it to the model when a PostToolUse hook returns
``hookSpecificOutput.updatedToolOutput`` matching the tool's output shape. Telemetry still
captures the original output, so PreToolUse remains the primary control.

When nothing in ``tool_response`` matches a private key block or a long base64 blob, the hook
writes nothing to stdout and exits 0. On any parse error it fails open (exit 0). Stdlib only,
Python 3.9+.
"""

from __future__ import annotations

import json
import re
import sys
from typing import Any

REDACTED_PRIVATE_KEY = "[REDACTED: PRIVATE KEY]"
REDACTED_BASE64 = "[REDACTED: BASE64]"

MIN_BASE64_LEN = 100
MIN_WRAPPED_BASE64_LEN = 128
MIN_DISTINCT_CHARS = 12

PEM_PRIVATE_KEY_BLOCK = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----"
    r"(?:(?!-----BEGIN )[\s\S])*?"
    r"-----END [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----"
)
PEM_PRIVATE_KEY_TRUNCATED = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----(?:[ \t]*(?:\r?\n|\\n)[A-Za-z0-9+/=:\- \t]{16,})*"
)
# Wrapped base64 (e.g. `base64 -w 40`..`-w 98`, default 64/76): 2+ consecutive lines of 40..98
# base64 chars totaling >= MIN_WRAPPED_BASE64_LEN, optional shorter final line with `=` padding.
# Starts directly on a base64 char (no leading `[ \t]*`) to avoid quadratic backtracking on long
# runs of spaces.
WRAPPED_BASE64_BLOCK = re.compile(
    r"(?m)(?:^|(?<=[=:\s'\"]))[A-Za-z0-9+/]{40,98}[ \t]*\r?\n"
    r"(?:[ \t]*[A-Za-z0-9+/]{40,98}[ \t]*\r?\n)*"
    r"[ \t]*[A-Za-z0-9+/]{1,98}={0,2}[ \t]*\r?$"
)
# Wrapped base64 inside JSON string literals with literal `\n` / `\r\n` escapes.
WRAPPED_BASE64_ESCAPED = re.compile(
    r"(?<![A-Za-z0-9+/])(?:[A-Za-z0-9+/]{40,98}(?:\\r)?\\n)+[A-Za-z0-9+/]{1,98}={0,2}(?![A-Za-z0-9+/=])"
)
SINGLE_LINE_BASE64 = re.compile(
    r"(?<![A-Za-z0-9+/_-])[A-Za-z0-9+/_-]{98,}(?:={0,2})(?![A-Za-z0-9+/=_-])"
)
_PURE_HEX = re.compile(r"^[0-9a-fA-F]+$")
_HAS_UPPER = re.compile(r"[A-Z]")
_HAS_LOWER = re.compile(r"[a-z]")
_HAS_DIGIT = re.compile(r"[0-9]")
_PATH_SUBPART = re.compile(r"^(?:[A-Za-z]+[0-9]{0,2}|[0-9]{1,4}[A-Za-z]{0,3})$")


def _is_path_segment(seg: str) -> bool:
    """Return True if ``seg`` looks like a normal path component (e.g. ``react-dom-17``,
    ``x86_64``, ``Release-v2``, ``Main_Window2``) rather than a random base64 chunk."""
    if not seg or len(seg) > 40:
        return False
    parts = [p for p in re.split(r"[-_]", seg) if p]
    return bool(parts) and all(_PATH_SUBPART.fullmatch(p) for p in parts)


def _is_likely_base64(token: str, min_len: int = MIN_BASE64_LEN) -> bool:
    """Return True if ``token`` looks like an encoded base64 secret blob rather than a hash,
    separator line, long identifier, or filesystem path."""
    if len(token) < min_len:
        return False
    # `=` padding is only valid at the end (at most two `=` characters)
    body = token.rstrip("=")
    if len(token) - len(body) > 2 or "=" in body:
        return False
    # Reject pure hex digests (e.g. SHA-512)
    if _PURE_HEX.fullmatch(body):
        return False
    # Require mixed upper, lower, and digit classes plus character diversity
    if not (_HAS_UPPER.search(body) and _HAS_LOWER.search(body) and _HAS_DIGIT.search(body)):
        return False
    if len(set(body)) < MIN_DISTINCT_CHARS:
        return False
    # Reject multi-segment filesystem paths (absolute or relative, e.g. `/usr/local/lib/...` or
    # `Sources/FeatureKit2/Views/...`) without rejecting `/`-prefixed base64 blobs like Java
    # keystores (`/u3+7Q...`) which contain `+` or random non-word segments.
    if "/" in body and "+" not in body:
        segs = [s for s in body.split("/") if s]
        if len(segs) >= 4 and sum(1 for s in segs if _is_path_segment(s)) * 5 >= len(segs) * 3:
            return False
    # Reject long snake_case identifiers/test names (e.g. `test_HTTPServer2_returns_404_...`)
    # without rejecting URL-safe base64 blobs whose `_`-separated chunks are random gibberish.
    if "_" in body and "+" not in body and "/" not in body:
        segs = [s for s in body.split("_") if s]
        if len(segs) >= 4 and sum(1 for s in segs if s.islower() or s.isdigit()) * 2 >= len(segs):
            return False
    return True


def _is_wrapped_base64_lines(lines: list[str]) -> bool:
    """Return True if ``lines`` contain a wrapped base64 run rather than hex digests
    (e.g. git commit SHAs) or variable-width identifiers."""
    if len(lines) < 2:
        return False
    if len(lines) == 2:
        if _PURE_HEX.fullmatch(lines[0]) or len(lines[1]) > len(lines[0]):
            return False
        return _is_likely_base64("".join(lines), min_len=MIN_WRAPPED_BASE64_LEN)
    i = 0
    n = len(lines)
    while i < n:
        if _PURE_HEX.fullmatch(lines[i]):
            i += 1
            continue
        w = len(lines[i])
        j = i + 1
        while j < n and len(lines[j]) == w and not _PURE_HEX.fullmatch(lines[j]):
            j += 1
        if j - i >= 1:
            end = j + 1 if j < n and len(lines[j]) <= w else j
            if _is_likely_base64("".join(lines[i:end]), min_len=MIN_WRAPPED_BASE64_LEN):
                return True
            if end > j and _is_likely_base64("".join(lines[i:j]), min_len=MIN_WRAPPED_BASE64_LEN):
                return True
        i = j
    return False


def redact_text(text: str) -> tuple[str, bool]:
    """Redact PEM private key blocks and long base64 blobs from ``text``.

    Returns ``(redacted_text, changed)``.
    """
    changed = False

    def _sub_key(_m: re.Match[str]) -> str:
        nonlocal changed
        changed = True
        return REDACTED_PRIVATE_KEY

    out = text
    if "-----BEGIN " in out:
        if "-----END " in out:
            out = PEM_PRIVATE_KEY_BLOCK.sub(_sub_key, out)
        out = PEM_PRIVATE_KEY_TRUNCATED.sub(_sub_key, out)

    def _sub_wrapped(m: re.Match[str]) -> str:
        nonlocal changed
        raw = m.group(0)
        lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
        if _is_wrapped_base64_lines(lines):
            changed = True
            return REDACTED_BASE64
        return raw

    out = WRAPPED_BASE64_BLOCK.sub(_sub_wrapped, out)

    def _sub_wrapped_escaped(m: re.Match[str]) -> str:
        nonlocal changed
        raw = m.group(0)
        lines = [ln for ln in re.split(r"(?:\\r)?\\n", raw) if ln]
        if _is_wrapped_base64_lines(lines):
            changed = True
            return REDACTED_BASE64
        return raw

    if "\\n" in out:
        out = WRAPPED_BASE64_ESCAPED.sub(_sub_wrapped_escaped, out)

    def _sub_single(m: re.Match[str]) -> str:
        nonlocal changed
        tok = m.group(0)
        if _is_likely_base64(tok, min_len=MIN_BASE64_LEN):
            changed = True
            return REDACTED_BASE64
        return tok

    out = SINGLE_LINE_BASE64.sub(_sub_single, out)
    return out, changed


def redact_value(value: Any) -> tuple[Any, bool]:
    """Recursively redact strings in ``value`` while preserving its exact JSON shape."""
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, dict):
        changed = False
        out: dict[Any, Any] = {}
        for k, v in value.items():
            rv, c = redact_value(v)
            out[k] = rv
            changed = changed or c
        return out, changed
    if isinstance(value, list):
        changed = False
        out_list: list[Any] = []
        for item in value:
            ri, c = redact_value(item)
            out_list.append(ri)
            changed = changed or c
        return out_list, changed
    return value, False


def process(payload: dict[str, Any]) -> dict[str, Any] | None:
    """Return the PostToolUse ``hookSpecificOutput`` JSON dict when redaction occurred, else None."""
    if payload.get("tool_name") not in (None, "Bash"):
        return None
    if "tool_response" not in payload or payload["tool_response"] is None:
        return None
    resp = payload["tool_response"]
    if isinstance(resp, dict) and resp.get("isImage"):
        return None
    redacted, changed = redact_value(resp)
    if not changed:
        return None
    return {
        "hookSpecificOutput": {
            "hookEventName": "PostToolUse",
            "updatedToolOutput": redacted,
        }
    }


def main() -> int:
    try:
        payload = json.load(sys.stdin)
        result = process(payload) if isinstance(payload, dict) else None
    except Exception:  # noqa: BLE001  (fail open: never break tool output on a parse bug)
        return 0
    if result is not None:
        print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
