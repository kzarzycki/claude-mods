#!/usr/bin/env -S uv run -q --script
# /// script
# requires-python = ">=3.9"
# dependencies = ["PyYAML==6.0.3"]
# ///
"""Deterministic nightly backlog & PR hygiene report (#5777, #5778, #5781).

    uv run scripts/hygiene_report.py [--issue <n>] [--out <path>] [--json] [--now <iso>]
                                     [--measurements <path>] [--wake-plan] [--wake]
                                     [--team-sessions <path>] [--wake-cmd <cmd>] [--restart-cmd <cmd>]

Counts and lists unparented issues, triage-inbox items, parents nearing GitHub's 100-sub-issue
ceiling (total open + closed), closed parents with open children, Goals/Standing Promises
(missing fields, owning team or unowned, and `green`/`near-limit`/`red`/`unknown` measurement
states), stale-issue close proposals (exempting data-loss/privacy/security bugs), open PRs per
team (closest to done + blockers), and unmoved draft PRs. Pure deterministic code; never blocks
starts or auto-closes issues or PRs.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import shlex
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gatekeeper import HYGIENE_DEFAULTS, Refused, hygiene_settings, project, toplevel

REPO = "repos/{owner}/{repo}"
REPORT_MARKER = "<!-- hygiene-report -->"
GITHUB_SUB_ISSUE_LIMIT = 100
GITHUB_ISSUE_BODY_LIMIT = 65_536
MAX_ISSUE_BODY_CHARS = 60_000
DEFAULT_MAX_SECTION_ITEMS = 50
DEFAULT_TEAM_SOFT_LIMIT = 20
DEFAULT_MEASUREMENT_FRESHNESS_HOURS = 48.0
MAX_CLOCK_SKEW_SECONDS = 300.0
DEFAULT_MEASUREMENTS_FILE = ".agents/hygiene-measurements.json"

# Goal & Standing Promise measurement states (#5781): `unknown` is NEVER treated as `green`.
MEASUREMENT_STATES = ("green", "near-limit", "red", "unknown")
WAKE_STATES = frozenset({"red", "near-limit", "unknown"})
RATCHET_STATES = frozenset({"target", "kept"})

ROOT_LABELS = frozenset({"kind:goal", "kind:promise"})
ROOT_ISSUE_TYPES = frozenset({"goal", "promise"})

_HEADING_LINE_RE = re.compile(r"^\s*#{1,6}\s+")
_TABLE_ROW_RE = re.compile(r"^\s*\|.*\|")
_TABLE_SEP_RE = re.compile(r"^[\s:-]+$")
_GOAL_MEASURE_KEYS = r"(?:measurement|measure|metrics?|success\s+metrics?|measured\s+by|kpis?)"
_GOAL_END_KEYS = r"(?:end|done(?:\s+when)?|closes?\s+when|target\s+date|exit(?:\s+criteria)?)"
_PROMISE_LIMIT_KEYS = r"(?:limit|target|slo|threshold|budget|ceiling)"
_PROMISE_MEASUREMENT_KEYS = r"(?:measurement|measure|metrics?|measured\s+by|turns\s+red)"
_OWNER_TEAM_KEYS = r"(?:owning\s+team|owner\s+team|team\s+owner|owner|team)"
_OUTCOME_KEYS = r"(?:outcome|objective)"
_NEAR_LIMIT_KEYS = r"(?:near[- ]?limit(?:\s+threshold)?|warn(?:ing)?(?:\s+threshold)?)"
_AUTONOMOUS_SCOPE_KEYS = (
    r"(?:decision\s+boundary|autonomous\s+scope|autonomy(?:\s+boundary)?|escalation\s+boundary)"
)
_RATCHET_KEYS = r"(?:ratchet(?:\s+state)?|outcome\s+state|promise\s+state)"
_FRESHNESS_KEYS = r"(?:freshness(?:\s+window)?|max\s+age)"
_KNOWN_FIELD_KEYS = (
    rf"(?:{_GOAL_MEASURE_KEYS}|{_GOAL_END_KEYS}|{_PROMISE_LIMIT_KEYS}|{_PROMISE_MEASUREMENT_KEYS}"
    rf"|{_OWNER_TEAM_KEYS}|{_OUTCOME_KEYS}|{_NEAR_LIMIT_KEYS}|{_AUTONOMOUS_SCOPE_KEYS}"
    rf"|{_RATCHET_KEYS}|{_FRESHNESS_KEYS})"
)
_HEADING_STOP_LIMIT_KEYS = r"(?:limit|slo|threshold|budget|ceiling)"
_HEADING_STOP_KEYS = (
    rf"(?:{_GOAL_MEASURE_KEYS}|{_GOAL_END_KEYS}|{_HEADING_STOP_LIMIT_KEYS}"
    rf"|{_PROMISE_MEASUREMENT_KEYS}|{_OWNER_TEAM_KEYS}|{_OUTCOME_KEYS}|{_NEAR_LIMIT_KEYS}"
    rf"|{_AUTONOMOUS_SCOPE_KEYS}|{_RATCHET_KEYS}|{_FRESHNESS_KEYS})"
)
_KNOWN_FIELD_LABEL = rf"(?:\*\*|__)?{_KNOWN_FIELD_KEYS}(?:\*\*|__)?[ \t]*:(?!//)(?:\*\*|__)?"
_KNOWN_FIELD_LINE_RE = re.compile(
    rf"(?i)^[ \t]*(?:[-*+][ \t]+)?(?:\*\*|__)?{_HEADING_STOP_KEYS}(?:\*\*|__)?[ \t]*:(?!//)(?:\*\*|__)?"
)
_FIELD_LABEL_LINE_RE = re.compile(
    rf"(?i)^[ \t]*(?:[-*+][ \t]+)?(?:"
    rf"{_KNOWN_FIELD_LABEL}"
    rf"|\*\*[^:\n\s*](?:(?!\*\*)[^:\n])*(?::\*\*|\*\*[ \t]*:)"
    rf"|__[^:\n\s_](?:(?!__)[^:\n])*(?::__|__[ \t]*:)"
    rf"|[A-Za-z][A-Za-z_-]{{0,24}}(?:[ \t]*\([^)\n]{{1,24}}\))?[ \t]*:(?:[ \t]|$)"
    rf")"
)
_UNOWNED_VALUES = frozenset({"none", "unowned", "tbd", "n/a", "nobody", "-", "—"})
_UNOWNED_RE = re.compile(
    r"(?i)^(?:(?:none|unowned|tbd|n/a|nobody|no\s+response|no\s+owner|unassigned)"
    r"(?:$|\s|/|\(|—|–|-+\s)|[-—–]+$)"
)
_NUM_PATTERN = r"-?\d+(?:,\d{3})*(?:\.\d+)?"
_STRICT_OP_PATTERN = r"<=|>=|≤|≥|<|>|=="
_STRICT_THRESHOLD_RE = re.compile(
    rf"^(?P<op>{_STRICT_OP_PATTERN})\s*(?P<num>{_NUM_PATTERN})(?P<unit>[A-Za-z%µ]+)?$"
)
_STRICT_NEAR_THRESHOLD_RE = re.compile(
    rf"^(?:(?P<op>{_STRICT_OP_PATTERN})\s*)?(?P<num>{_NUM_PATTERN})(?P<unit>[A-Za-z%µ]+)?$"
)
_DURATION_HOURS_RE = re.compile(r"(?i)(\d+(?:\.\d+)?)\s*(d|days?|h|hours?|hrs?|m|min(?:utes?)?)\b")
_PROMISE_TITLE_RE = re.compile(
    r"(?i)(?:"
    r"^\s*\[(?:standing\s+)?promise\]"
    r"|^\s*(?:standing\s+)?promise(?:\s*[:—–]|\s+-\s+|$)"
    r"|\bstanding\s+promise\b"
    r"|\bpromise\s*$"
    r")"
)
_STANDING_END_RE = re.compile(r"(?i)^(?:never|none|n/a|ongoing|standing|indefinite|no\s+end)\b")
_EXEMPT_STALE_LABELS = frozenset(
    {
        "security",
        "privacy",
        "data-loss",
        "area:security",
        "area:privacy",
        "kind:security",
        "risk:critical",
    }
)
_EXEMPT_STALE_TEXT_RE = re.compile(
    r"(?i)(?:"
    r"\b(?:data[\s-]?loss|privacy|security|vulnerability|cve-\d{4}-\d+|pii)\b"
    r"|\b(?:token|secret|password|credential|api[\s-]?key|private[\s-]?key)s?\b[^\n]*\bleak(?:s|ed|ing)?\b"
    r"|\bleak(?:s|ed|ing)?\b[^\n]*\b(?:token|secret|password|credential|api[\s-]?key|private[\s-]?key)s?\b"
    r"|\b(?:deletes?|wipes?|corrupts?)\b[^\n]*\b(?:user(?:'s)?\s+)?(?:files?|data|records?|database)\b"
    r")"
)
_QUOTED_RE = re.compile(
    r"^[ \t>]*(`{3,})(?![^\n]*`).*?^[ \t>]*\1`*[ \t]*\r?$"
    r"|^[ \t>]*(~{3,}).*?^[ \t>]*\2~*[ \t]*\r?$"
    r"|`[^`\n]*`|<!--.*?-->",
    re.DOTALL | re.MULTILINE,
)
_CLOSING_RE = re.compile(
    r"(?i)\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?):?[ \t]+"
    r"(?:(?:([\w.-]+/[\w.-]+))?#|https?://github\.com/([\w.-]+/[\w.-]+)/issues/)(\d+)\b"
)


@dataclass(frozen=True)
class GoalCharter:
    """Charter fields parsed directly from a Goal or Standing Promise issue body (#5781)."""

    issue_number: int
    title: str
    kind: str  # "goal" or "promise"
    owner: str | None = None
    outcome: str | None = None
    measure: str | None = None
    end: str | None = None
    limit: str | None = None
    near_limit: str | None = None
    autonomous_scope: str | None = None
    ratchet_state: str | None = None
    freshness_hours: float | None = None


@dataclass(frozen=True)
class GoalGovernanceRecord:
    """Goal/Standing Promise health entry (#5777, #5781)."""

    number: int
    title: str
    kind: str  # "goal" or "promise"
    missing: tuple[str, ...]
    owner: str | None = None
    measurement_state: str = "unknown"
    measurement_reason: str = ""
    ratchet_state: str | None = None
    charter: GoalCharter | None = None


@dataclass(frozen=True)
class WakeAction:
    """One wake message to send to an owning team for non-green Goal/Promise states (#5781)."""

    team: str
    issue_numbers: tuple[int, ...]
    states: tuple[str, ...]
    message: str


@dataclass(frozen=True)
class WakeResult:
    """Outcome of dispatching one wake action to a team session or coordinator restart (#5781)."""

    team: str
    issue_numbers: tuple[int, ...]
    states: tuple[str, ...]
    action: str  # "messaged" or "restart_requested"
    session_id: str | None = None
    message: str = ""


@dataclass(frozen=True)
class PrReadiness:
    number: int
    title: str
    team: str
    is_draft: bool
    blockers: tuple[str, ...]
    score: int
    updated_days_ago: int
    head_ref: str = ""


@dataclass(frozen=True)
class HygieneReport:
    generated_at: str
    unparented_issues: list[dict[str, Any]]
    inbox_items: list[dict[str, Any]]
    parents_near_limit: list[dict[str, Any]]
    closed_parents_with_open_children: list[dict[str, Any]]
    incomplete_goals: list[GoalGovernanceRecord]
    stale_issues: list[dict[str, Any]]
    team_prs: dict[str, dict[str, Any]]
    stale_drafts: list[dict[str, Any]]
    goal_governance: list[GoalGovernanceRecord] = field(default_factory=list)
    unowned_goals: list[GoalGovernanceRecord] = field(default_factory=list)
    extra_sections: list[tuple[str, list[str]]] = field(default_factory=list)


def _parse_iso(ts: str | None) -> datetime | None:
    if not ts:
        return None
    cleaned = ts.strip().replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(cleaned)
    except ValueError:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def _parse_issue_numbers(raw: Sequence[Any]) -> set[int]:
    out: set[int] = set()
    for item in raw:
        cleaned = str(item).strip().lstrip("#")
        if cleaned.isdigit() and int(cleaned) > 0:
            out.add(int(cleaned))
    return out


def _labels_lower(item: dict[str, Any]) -> set[str]:
    out: set[str] = set()
    for lbl in item.get("labels") or ():
        name = lbl["name"] if isinstance(lbl, dict) else str(lbl)
        out.add(name.strip().lower())
    return out


def is_root_issue(
    issue: dict[str, Any],
    *,
    inbox_label: str = "triage:inbox",
    configured_inboxes: set[int] | None = None,
    configured_goals: set[int] | None = None,
) -> bool:
    """Whether an issue is a hierarchy root (Goal, Standing Promise, or triage-inbox container)."""
    num = issue.get("number")
    if configured_inboxes and num in configured_inboxes:
        return True
    if configured_goals and num in configured_goals:
        return True
    labels = _labels_lower(issue)
    if labels & (ROOT_LABELS | {inbox_label.lower()}):
        return True
    issue_type = str(issue.get("issue_type") or "").strip().lower()
    return issue_type in ROOT_ISSUE_TYPES


def check_closing_issue_parent(
    issue: dict[str, Any],
    *,
    inbox_label: str = "triage:inbox",
    configured_inboxes: set[int] | None = None,
    configured_goals: set[int] | None = None,
) -> str | None:
    """Helper for `pr_lint` (#5775) and `--check-pr`: verify a closing issue has a native parent (or is a root)."""
    if is_root_issue(
        issue,
        inbox_label=inbox_label,
        configured_inboxes=configured_inboxes,
        configured_goals=configured_goals,
    ):
        return None
    parent = issue.get("parent_number")
    if isinstance(parent, int) and parent > 0:
        return None
    num = issue.get("number")
    return f"#{num} has no native parent issue (repaired on open by hierarchy-repair.yml or set via --parent)"


def closing_issues_missing_parent(
    issues: Sequence[dict[str, Any]],
    *,
    inbox_label: str = "triage:inbox",
    configured_inboxes: set[int] | None = None,
    configured_goals: set[int] | None = None,
) -> list[int]:
    """Return sorted issue numbers from `issues` that lack a native parent."""
    missing = [
        int(item["number"])
        for item in issues
        if check_closing_issue_parent(
            item,
            inbox_label=inbox_label,
            configured_inboxes=configured_inboxes,
            configured_goals=configured_goals,
        )
        is not None
    ]
    return sorted(missing)


def is_stale_exempt(issue: dict[str, Any]) -> bool:
    """Data-loss, privacy, and security bugs are unconditionally exempt from staleness proposals."""
    labels = _labels_lower(issue)
    if labels & _EXEMPT_STALE_LABELS:
        return True
    text = f"{issue.get('title') or ''}\n{issue.get('body') or ''}"
    return bool(_EXEMPT_STALE_TEXT_RE.search(text))


def _strip_html_comments(raw: str) -> str:
    return _HTML_COMMENT_RE.sub("", raw).strip()


def _extract_field_value(body: str, keys_pattern: str, *, multiline: bool = True) -> str | None:
    """Return the first non-empty value for a field written inline, on the next line, under a heading, or in a table."""
    inline_re = re.compile(
        rf"(?im)^[ \t]*(?:[-*+][ \t]+)?(?:\*\*|__)?{keys_pattern}(?:\*\*|__)?[ \t]*:(?:\*\*|__)?[ \t]*(?!(?:\*\*|__)\s*$)(\S.*)$"
    )
    for match in inline_re.finditer(body):
        val = _strip_html_comments(match.group(1))
        if val:
            return val

    table_re = re.compile(rf"(?im)^\s*\|\s*(?:\*\*|__)?{keys_pattern}(?:\*\*|__)?\s*\|\s*([^|]+)\|")
    for tmatch in table_re.finditer(body):
        val = _strip_html_comments(tmatch.group(1))
        if val and not _TABLE_SEP_RE.match(val):
            return val

    label_only_re = re.compile(
        rf"(?i)^[ \t]*(?:[-*+][ \t]+)?(?:\*\*|__)?{keys_pattern}(?:\*\*|__)?[ \t]*:(?:\*\*|__)?[ \t]*$"
    )
    heading_re = re.compile(rf"(?i)^\s*#{{1,6}}\s*{keys_pattern}\b")
    lines = body.splitlines()
    for idx, line in enumerate(lines):
        if heading_re.match(line):
            collected: list[str] = []
            for nxt in lines[idx + 1 :]:
                if not nxt.strip():
                    continue
                if _HEADING_LINE_RE.match(nxt) or _KNOWN_FIELD_LINE_RE.match(nxt):
                    break
                cleaned_nxt = _strip_html_comments(nxt)
                if not cleaned_nxt:
                    continue
                collected.append(cleaned_nxt)
                if not multiline:
                    break
            if collected:
                return "\n".join(collected)
        elif label_only_re.match(line):
            collected = []
            for nxt in lines[idx + 1 :]:
                if not nxt.strip():
                    continue
                if (
                    _HEADING_LINE_RE.match(nxt)
                    or _FIELD_LABEL_LINE_RE.match(nxt)
                    or _TABLE_ROW_RE.match(nxt)
                ):
                    break
                cleaned_nxt = _strip_html_comments(nxt)
                if not cleaned_nxt:
                    continue
                collected.append(cleaned_nxt)
                if not multiline:
                    break
            if collected:
                return "\n".join(collected)
    return None


def _has_field(body: str, keys_pattern: str) -> bool:
    """Return True when body has a non-empty value for `keys_pattern`."""
    return _extract_field_value(body, keys_pattern) is not None


def detect_goal_kind(issue: dict[str, Any]) -> str:
    """Return 'promise' or 'goal' from labels, issue type, title, or body fields (#5781)."""
    labels = _labels_lower(issue)
    raw_type = issue.get("issue_type")
    if not raw_type and isinstance(issue.get("type"), dict):
        raw_type = issue["type"].get("name")
    issue_type = str(raw_type or "").strip().lower()
    if "kind:promise" in labels or issue_type == "promise":
        return "promise"
    if "kind:goal" in labels or issue_type == "goal":
        return "goal"
    title = str(issue.get("title") or "")
    body = str(issue.get("body") or "")
    end_val = _extract_field_value(body, _GOAL_END_KEYS)
    has_finite_end = end_val is not None and not _STANDING_END_RE.match(end_val)
    if _PROMISE_TITLE_RE.search(title) or (
        _has_field(body, _PROMISE_LIMIT_KEYS) and not has_finite_end
    ):
        return "promise"
    return "goal"


def _goal_kind(issue: dict[str, Any], configured_goals: set[int]) -> str | None:
    labels = _labels_lower(issue)
    raw_type = issue.get("issue_type")
    if not raw_type and isinstance(issue.get("type"), dict):
        raw_type = issue["type"].get("name")
    issue_type = str(raw_type or "").strip().lower()
    if (
        "kind:promise" in labels
        or "kind:goal" in labels
        or issue_type in ROOT_ISSUE_TYPES
        or issue.get("number") in configured_goals
    ):
        return detect_goal_kind(issue)
    return None


def _normalize_owner(raw: str | None) -> str | None:
    if not raw:
        return None
    first_line = next((ln.strip() for ln in raw.splitlines() if ln.strip()), "")
    cleaned = first_line.strip("`'\"*_").strip()
    if cleaned.startswith("@"):
        cleaned = cleaned[1:].strip()
    if cleaned.lower().startswith("team:"):
        cleaned = cleaned[5:].strip()
    cleaned = cleaned.strip("`'\"*_").strip()
    if not cleaned or cleaned.lower() in _UNOWNED_VALUES or _UNOWNED_RE.match(cleaned):
        return None
    return cleaned


def parse_freshness_hours(raw: str | None) -> float | None:
    """Parse a freshness duration string (e.g. `24h`, `7d`, `90m`) into positive hours."""
    if not raw:
        return None
    match = _DURATION_HOURS_RE.search(raw)
    if not match:
        return None
    amount = float(match.group(1))
    if not math.isfinite(amount) or amount <= 0:
        return None
    unit = match.group(2).lower()
    if unit.startswith("d"):
        return amount * 24.0
    if unit.startswith("m"):
        return amount / 60.0
    return amount


_OP_MAP: dict[str, str] = {
    "<=": "<=",
    "≤": "<=",
    "<": "<",
    ">=": ">=",
    "≥": ">=",
    ">": ">",
    "==": "==",
}
_HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_ALLOWED_ATTACHED_UNITS = frozenset(
    {
        "%",
        "ms",
        "us",
        "µs",
        "ns",
        "s",
        "sec",
        "secs",
        "second",
        "seconds",
        "m",
        "min",
        "mins",
        "minute",
        "minutes",
        "h",
        "hr",
        "hrs",
        "hour",
        "hours",
        "d",
        "day",
        "days",
    }
)


def _to_finite_float(raw: Any) -> float | None:
    """Convert a JSON int/float to a finite float without raising OverflowError on huge ints."""
    if raw is None or isinstance(raw, bool) or not isinstance(raw, (int, float)):
        return None
    try:
        val = float(raw)
    except (OverflowError, ValueError):
        return None
    return val if math.isfinite(val) else None


def parse_threshold(text: str | None, *, default_op: str | None = None) -> tuple[str, float] | None:
    """Parse a strict machine-readable `<op> <number>[unit]` threshold string (#5781).

    Accepted operators: `<=`, `>=`, `<`, `>`, `==`, `≤`, `≥` (operator optional only when
    `default_op` is supplied for `Near-limit`). Accepted optional attached units are known
    time/percentage units in `_ALLOWED_ATTACHED_UNITS` (no scale suffixes such as `k`/`million`).
    Any free-text prose, negated wording, compound expression, or unknown unit returns `None`
    so `classify_measurement` fails closed as `unknown` (never `green`).
    """
    if not text:
        return None
    cleaned = _strip_html_comments(text)
    for delim in ("**", "`"):
        if len(cleaned) >= 2 * len(delim) and cleaned.startswith(delim) and cleaned.endswith(delim):
            cleaned = cleaned[len(delim) : -len(delim)].strip()
    if not cleaned:
        return None

    pattern = _STRICT_NEAR_THRESHOLD_RE if default_op is not None else _STRICT_THRESHOLD_RE
    match = pattern.match(cleaned)
    if not match:
        return None
    unit = match.group("unit")
    if unit is not None and unit not in _ALLOWED_ATTACHED_UNITS:
        return None
    raw_op = match.group("op")
    op = _OP_MAP[raw_op] if raw_op is not None else default_op
    if op is None:
        return None
    try:
        val = float(match.group("num").replace(",", ""))
    except (OverflowError, ValueError):
        return None
    return (op, val) if math.isfinite(val) else None


def parse_goal_charter(issue: dict[str, Any], kind: str) -> GoalCharter:
    """Parse owning team and charter fields directly from a Goal or Standing Promise issue."""
    body = str(issue.get("body") or "")
    owner = _normalize_owner(str(issue.get("owner") or ""))
    if owner is None:
        owner = _normalize_owner(_extract_field_value(body, _OWNER_TEAM_KEYS, multiline=False))
    if owner is None:
        for lbl in sorted(_labels_lower(issue)):
            if lbl.startswith("team:"):
                owner = _normalize_owner(lbl)
                if owner is not None:
                    break

    ratchet_raw = _extract_field_value(body, _RATCHET_KEYS, multiline=False)
    ratchet_state: str | None = None
    if ratchet_raw:
        first_word = ratchet_raw.strip().strip("`'\"").split()[0].lower().rstrip(".,;:")
        if first_word in RATCHET_STATES:
            ratchet_state = first_word

    measure_pattern = _PROMISE_MEASUREMENT_KEYS if kind == "promise" else _GOAL_MEASURE_KEYS
    return GoalCharter(
        issue_number=int(issue["number"]),
        title=str(issue.get("title") or ""),
        kind=kind,
        owner=owner,
        outcome=_extract_field_value(body, _OUTCOME_KEYS),
        measure=_extract_field_value(body, measure_pattern),
        end=_extract_field_value(body, _GOAL_END_KEYS),
        limit=_extract_field_value(body, _PROMISE_LIMIT_KEYS),
        near_limit=_extract_field_value(body, _NEAR_LIMIT_KEYS),
        autonomous_scope=_extract_field_value(body, _AUTONOMOUS_SCOPE_KEYS),
        ratchet_state=ratchet_state,
        freshness_hours=parse_freshness_hours(
            _extract_field_value(body, _FRESHNESS_KEYS, multiline=False)
        ),
    )


def classify_measurement(
    charter: GoalCharter,
    reading: Mapping[str, Any] | None,
    *,
    now: datetime,
    default_freshness_hours: float = DEFAULT_MEASUREMENT_FRESHNESS_HOURS,
) -> tuple[str, str]:
    """Classify a Goal/Promise measurement into green, near-limit, red, or unknown (#5781).

    Missing, fake-only, unproven, future-dated, stale, or errored checks ALWAYS return `unknown` — never `green`.
    """
    if reading is None:
        return "unknown", "missing measurement"
    if not isinstance(reading, Mapping):
        return "unknown", "invalid measurement reading (expected object)"

    check_missing = reading.get("check_missing")
    if check_missing is not None and not isinstance(check_missing, bool):
        return "unknown", "invalid check_missing flag (must be boolean)"
    if check_missing is True:
        return "unknown", "measurement check missing"

    ok = reading.get("ok")
    if ok is not None and not isinstance(ok, bool):
        return "unknown", "invalid ok flag (must be boolean)"
    if reading.get("error") or ok is False:
        err = str(reading.get("error") or "runner failed").strip()
        return "unknown", f"measurement check errored: {err}"

    fake_only = reading.get("fake_only")
    if fake_only is not None and not isinstance(fake_only, bool):
        return "unknown", "invalid fake_only flag (must be boolean)"
    real = reading.get("real")
    if real is not None and not isinstance(real, bool):
        return "unknown", "invalid real provenance flag (must be boolean)"
    if fake_only is True or real is False:
        return "unknown", "fake-only measurement (no real check)"
    if real is not True:
        return "unknown", "unproven measurement (missing real: true provenance)"

    val = _to_finite_float(reading.get("value"))
    if val is None:
        return "unknown", "missing measurement value"

    measured_at = _parse_iso(str(reading.get("measured_at") or ""))
    if measured_at is None:
        return "unknown", "missing measurement timestamp"

    age_seconds = (now - measured_at).total_seconds()
    if age_seconds < -MAX_CLOCK_SKEW_SECONDS:
        return "unknown", f"future measurement timestamp ({measured_at.isoformat()})"

    max_freshness_h = (
        charter.freshness_hours if charter.freshness_hours is not None else default_freshness_hours
    )
    freshness_h = max_freshness_h
    if "freshness_hours" in reading and reading["freshness_hours"] is not None:
        reading_fresh = _to_finite_float(reading["freshness_hours"])
        if reading_fresh is None or reading_fresh <= 0:
            return "unknown", "invalid reading freshness_hours"
        if reading_fresh > max_freshness_h:
            return (
                "unknown",
                f"reading freshness_hours ({reading_fresh:g}h) loosens limit ({max_freshness_h:g}h)",
            )
        freshness_h = reading_fresh

    age_hours = age_seconds / 3600.0
    if age_hours > freshness_h:
        return "unknown", f"stale measurement ({age_hours:.1f}h > {freshness_h:g}h)"

    threshold_text = charter.limit
    if threshold_text is None and charter.kind == "goal":
        threshold_text = charter.measure
    limit_parsed = parse_threshold(threshold_text)
    if limit_parsed is None:
        return "unknown", "no parseable limit threshold on issue"
    limit_op, limit_val = limit_parsed

    breached = (
        (limit_op == "<=" and val > limit_val)
        or (limit_op == "<" and val >= limit_val)
        or (limit_op == ">=" and val < limit_val)
        or (limit_op == ">" and val <= limit_val)
        or (limit_op == "==" and val != limit_val)
    )
    if breached:
        return "red", f"value {val:g} breached limit {limit_op} {limit_val:g}"

    if charter.near_limit:
        near_parsed = parse_threshold(charter.near_limit, default_op=limit_op)
        if near_parsed is None:
            return "unknown", f"unparseable near-limit threshold: {charter.near_limit}"
        _, near_val = near_parsed
        if limit_op in ("<=", "<"):
            crossed_near = val >= near_val
        elif limit_op in (">=", ">"):
            crossed_near = val <= near_val
        else:
            crossed_near = False
        if crossed_near:
            return "near-limit", f"value {val:g} crossed near-limit {near_val:g}"

    return "green", f"value {val:g} within limit {limit_op} {limit_val:g}"


def evaluate_goal_governance(
    issue: dict[str, Any],
    kind: str,
    *,
    now: datetime | None = None,
    measurement: Mapping[str, Any] | None = None,
    evaluator: Callable[[dict[str, Any], str], tuple[str | None, str]] | None = None,
) -> GoalGovernanceRecord:
    """Check Goal/Promise charter fields, owning team, and 4-state measurement (#5777, #5781)."""
    body = str(issue.get("body") or "")
    missing: list[str] = []
    if kind == "promise":
        if not _has_field(body, _PROMISE_LIMIT_KEYS):
            missing.append("limit/SLO")
        if not _has_field(body, _PROMISE_MEASUREMENT_KEYS):
            missing.append("measurement")
    else:
        if not _has_field(body, _GOAL_MEASURE_KEYS):
            missing.append("measure")
        if not _has_field(body, _GOAL_END_KEYS):
            missing.append("end")

    charter = parse_goal_charter(issue, kind)
    owner = charter.owner
    measurement_reason = ""
    if evaluator is not None:
        owner, measurement_state = evaluator(issue, kind)
    elif measurement is not None:
        ref_now = now or datetime.now(timezone.utc)
        measurement_state, measurement_reason = classify_measurement(
            charter, measurement, now=ref_now
        )
    else:
        raw_state = str(issue.get("measurement_state") or "").strip().lower()
        if raw_state in MEASUREMENT_STATES:
            measurement_state = raw_state
        else:
            measurement_state = "unknown"
            measurement_reason = "missing measurement"

    if measurement_state not in MEASUREMENT_STATES:
        measurement_state = "unknown"
        measurement_reason = "invalid measurement state"

    return GoalGovernanceRecord(
        number=int(issue["number"]),
        title=str(issue.get("title") or ""),
        kind=kind,
        missing=tuple(missing),
        owner=owner,
        measurement_state=measurement_state,
        measurement_reason=measurement_reason,
        ratchet_state=charter.ratchet_state,
        charter=charter,
    )


def plan_wakes(records: Sequence[GoalGovernanceRecord]) -> list[WakeAction]:
    """Build exactly one wake message per owning team with any red, near-limit, or unknown state.

    `green` records and `unowned` (`owner is None`) records produce no wake actions.
    Team names are grouped case-insensitively.
    """
    by_team: dict[str, list[GoalGovernanceRecord]] = {}
    for rec in records:
        if rec.owner is None:
            continue
        if rec.measurement_state not in WAKE_STATES:
            continue
        by_team.setdefault(rec.owner.lower(), []).append(rec)

    actions: list[WakeAction] = []
    for team in sorted(by_team):
        items = sorted(by_team[team], key=lambda r: r.number)
        lines = [f"Nightly hygiene wake for team `{team}`:"]
        for rec in items:
            reason = f" ({rec.measurement_reason})" if rec.measurement_reason else ""
            hint = (
                " — build or fix the real measurement (unknown is never green)"
                if rec.measurement_state == "unknown"
                else ""
            )
            lines.append(
                f"- #{rec.number} [{rec.kind}] {rec.title}: state `{rec.measurement_state}`{reason}{hint}"
            )
        actions.append(
            WakeAction(
                team=team,
                issue_numbers=tuple(rec.number for rec in items),
                states=tuple(rec.measurement_state for rec in items),
                message="\n".join(lines),
            )
        )
    return actions


def dispatch_wakes(
    records: Sequence[GoalGovernanceRecord],
    *,
    resolve_session: Callable[[str], str | None],
    send_message: Callable[[str, str], bool | str],
    request_restart: Callable[[str, tuple[int, ...], str], bool | None],
) -> list[WakeResult]:
    """Send one wake message to each owning team on red/near-limit/unknown, or trigger restart.

    `send_message` returns True / `"messaged"` when delivered (or queued for a live session),
    `"retry_later"` when the host is offline (do NOT restart a live session), or False / `"gone"`
    when the session is gone. Only a missing or gone session hands off to `request_restart`;
    if `request_restart` returns False, the outcome is recorded as `"restart_failed"`.
    """
    results: list[WakeResult] = []
    for action in plan_wakes(records):
        session_id = resolve_session(action.team)
        status: bool | str = False
        if session_id:
            status = send_message(session_id, action.message)
        if status is True or status == "messaged":
            results.append(
                WakeResult(
                    team=action.team,
                    issue_numbers=action.issue_numbers,
                    states=action.states,
                    action="messaged",
                    session_id=session_id,
                    message=action.message,
                )
            )
        elif status == "retry_later":
            results.append(
                WakeResult(
                    team=action.team,
                    issue_numbers=action.issue_numbers,
                    states=action.states,
                    action="retry_later",
                    session_id=session_id,
                    message=action.message,
                )
            )
        else:
            restart_ok = request_restart(action.team, action.issue_numbers, action.message)
            results.append(
                WakeResult(
                    team=action.team,
                    issue_numbers=action.issue_numbers,
                    states=action.states,
                    action="restart_failed" if restart_ok is False else "restart_requested",
                    session_id=None,
                    message=action.message,
                )
            )
    return results


def _match_team(pr: dict[str, Any], team_names: set[str]) -> str:
    labels = _labels_lower(pr)
    for name in sorted(team_names):
        low = name.lower()
        if f"team:{low}" in labels or f"area:{low}" in labels or low in labels:
            return name
    return "default"


def evaluate_pr_readiness(pr: dict[str, Any], team: str, now: datetime) -> PrReadiness:
    """Compute deterministic closeness-to-done score and concrete blockers for an open PR."""
    is_draft = bool(pr.get("is_draft"))
    blockers: list[str] = []
    score = 0

    if is_draft:
        blockers.append("draft")
    else:
        score += 40

    checks = str(pr.get("checks_state") or "UNKNOWN").upper()
    if checks == "SUCCESS":
        score += 30
    elif checks in ("FAILURE", "ERROR"):
        blockers.append("failing checks")
    elif checks in ("PENDING", "EXPECTED"):
        blockers.append("pending checks")
        score += 10
    else:
        blockers.append("checks unknown")

    mergeable = str(pr.get("mergeable") or "UNKNOWN").upper()
    if mergeable == "MERGEABLE":
        score += 15
    elif mergeable == "CONFLICTING":
        blockers.append("merge conflict")
    else:
        blockers.append("mergeability unknown")

    review = str(pr.get("review_decision") or "").upper()
    if review == "APPROVED":
        score += 20
    elif review == "CHANGES_REQUESTED":
        blockers.append("changes requested")
    elif review == "REVIEW_REQUIRED":
        blockers.append("awaiting review")

    if not blockers:
        blockers.append("ready to merge")

    updated = _parse_iso(pr.get("updated_at"))
    days_ago = max(0, (now - updated).days) if updated else 0
    return PrReadiness(
        number=int(pr["number"]),
        title=str(pr.get("title") or ""),
        team=team,
        is_draft=is_draft,
        blockers=tuple(blockers),
        score=score,
        updated_days_ago=days_ago,
        head_ref=str(pr.get("head_ref") or ""),
    )


def _lookup_measurement(measurements: Mapping[int | str, Any] | None, issue_number: int) -> Any:
    if not isinstance(measurements, Mapping) or not measurements:
        return None
    if issue_number in measurements:
        return measurements[issue_number]
    return measurements.get(str(issue_number))


def analyze(
    issues: Sequence[dict[str, Any]],
    prs: Sequence[dict[str, Any]],
    settings: dict[str, Any],
    *,
    now: datetime | None = None,
    measurements: Mapping[int | str, Mapping[str, Any]] | None = None,
    goal_evaluator: Callable[[dict[str, Any], str], tuple[str | None, str]] | None = None,
    extra_sections: Sequence[tuple[str, list[str]]] = (),
) -> HygieneReport:
    """Build the deterministic nightly hygiene report from normalized issue and PR snapshots."""
    ref_now = now or datetime.now(timezone.utc)
    inbox_label = str(settings.get("triage_inbox_label") or "triage:inbox")
    configured_inboxes = _parse_issue_numbers(settings.get("triage_inbox") or ())
    configured_goals = _parse_issue_numbers(settings.get("goals") or ())
    warn_at = int(settings.get("sub_issue_warn_at") or HYGIENE_DEFAULTS["sub_issue_warn_at"])
    stale_issue_days = int(settings.get("stale_issue_days") or HYGIENE_DEFAULTS["stale_issue_days"])
    stale_draft_days = int(settings.get("stale_draft_days") or HYGIENE_DEFAULTS["stale_draft_days"])

    by_number = {int(item["number"]): item for item in issues}
    inbox_numbers = set(configured_inboxes)
    for item in issues:
        if inbox_label.lower() in _labels_lower(item):
            inbox_numbers.add(int(item["number"]))

    open_issues = [item for item in issues if str(item.get("state") or "").upper() == "OPEN"]
    unparented: list[dict[str, Any]] = []
    inbox_items: list[dict[str, Any]] = []
    stale_issues: list[dict[str, Any]] = []
    goal_records: list[GoalGovernanceRecord] = []

    children_by_parent: dict[int, list[dict[str, Any]]] = {}
    for item in open_issues:
        parent_num = item.get("parent_number")
        if isinstance(parent_num, int) and parent_num > 0:
            children_by_parent.setdefault(parent_num, []).append(item)

    for item in open_issues:
        parent_num = item.get("parent_number")
        item_num = int(item["number"])
        is_root = is_root_issue(
            item,
            inbox_label=inbox_label,
            configured_inboxes=inbox_numbers,
            configured_goals=configured_goals,
        )

        if not is_root and not (isinstance(parent_num, int) and parent_num > 0):
            unparented.append(
                {
                    "number": item_num,
                    "title": str(item.get("title") or ""),
                    "labels": sorted(_labels_lower(item)),
                }
            )

        if isinstance(parent_num, int) and parent_num in inbox_numbers:
            updated = _parse_iso(item.get("updated_at"))
            inbox_items.append(
                {
                    "number": item_num,
                    "title": str(item.get("title") or ""),
                    "inbox": parent_num,
                    "age_days": max(0, (ref_now - updated).days) if updated else 0,
                }
            )

        if kind := _goal_kind(item, configured_goals):
            goal_records.append(
                evaluate_goal_governance(
                    item,
                    kind,
                    now=ref_now,
                    measurement=_lookup_measurement(measurements, item_num),
                    evaluator=goal_evaluator,
                )
            )

        has_open_children = item_num in children_by_parent or (
            int(item.get("sub_issues_total") or 0) > int(item.get("sub_issues_completed") or 0)
        )
        updated = _parse_iso(item.get("updated_at"))
        if (
            updated is not None
            and (ref_now - updated).days >= stale_issue_days
            and not is_root
            and not has_open_children
            and not is_stale_exempt(item)
        ):
            stale_issues.append(
                {
                    "number": item_num,
                    "title": str(item.get("title") or ""),
                    "idle_days": (ref_now - updated).days,
                }
            )

    # Parents nearing 100 total (open + closed) sub-issues
    parents_near_limit: list[dict[str, Any]] = []
    for item in issues:
        total = int(item.get("sub_issues_total") or 0)
        if total >= warn_at:
            completed = int(item.get("sub_issues_completed") or 0)
            open_count = max(0, total - completed)
            parents_near_limit.append(
                {
                    "number": int(item["number"]),
                    "title": str(item.get("title") or ""),
                    "state": str(item.get("state") or "").upper(),
                    "total": total,
                    "open": open_count,
                    "closed": completed,
                }
            )
    parents_near_limit.sort(key=lambda row: (-row["total"], row["number"]))

    # Closed parents with open children
    closed_parents: list[dict[str, Any]] = []
    for parent_num, open_children in sorted(children_by_parent.items()):
        parent = by_number.get(parent_num)
        if parent is not None and str(parent.get("state") or "").upper() != "OPEN":
            closed_parents.append(
                {
                    "number": parent_num,
                    "title": str(parent.get("title") or ""),
                    "open_children": sorted(int(child["number"]) for child in open_children),
                }
            )

    goal_records.sort(key=lambda rec: rec.number)
    incomplete_goals = [rec for rec in goal_records if rec.missing]
    unowned_goals = [rec for rec in goal_records if rec.owner is None]

    # PRs (#5778): per-team soft WIP + closest to done + blockers + stale drafts (never auto-closed)
    team_limits: dict[str, int] = {
        str(row["name"]): int(row["max_open_prs"]) for row in settings.get("teams") or ()
    }
    team_names = set(team_limits)
    grouped: dict[str, list[PrReadiness]] = {name: [] for name in team_limits}
    stale_drafts: list[dict[str, Any]] = []

    open_prs = [pr for pr in prs if str(pr.get("state") or "OPEN").upper() == "OPEN"]
    for pr in open_prs:
        team = _match_team(pr, team_names)
        readiness = evaluate_pr_readiness(pr, team, ref_now)
        grouped.setdefault(team, []).append(readiness)
        if readiness.is_draft and readiness.updated_days_ago >= stale_draft_days:
            stale_drafts.append(
                {
                    "number": readiness.number,
                    "title": readiness.title,
                    "team": team,
                    "idle_days": readiness.updated_days_ago,
                    "head_ref": readiness.head_ref,
                }
            )

    team_prs: dict[str, dict[str, Any]] = {}
    for team, entries in sorted(grouped.items()):
        soft_limit = team_limits.get(team, DEFAULT_TEAM_SOFT_LIMIT)
        ranked = sorted(entries, key=lambda item: (-item.score, item.updated_days_ago, item.number))
        team_prs[team] = {
            "open_count": len(ranked),
            "soft_limit": soft_limit,
            "over_soft_limit": len(ranked) >= soft_limit,
            "closest_to_done": [asdict(item) for item in ranked],
        }

    stale_drafts.sort(key=lambda row: (-row["idle_days"], row["number"]))
    stale_issues.sort(key=lambda row: (-row["idle_days"], row["number"]))
    unparented.sort(key=lambda row: row["number"])
    inbox_items.sort(key=lambda row: (-row["age_days"], row["number"]))

    return HygieneReport(
        generated_at=ref_now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        unparented_issues=unparented,
        inbox_items=inbox_items,
        parents_near_limit=parents_near_limit,
        closed_parents_with_open_children=closed_parents,
        incomplete_goals=incomplete_goals,
        stale_issues=stale_issues,
        team_prs=team_prs,
        stale_drafts=stale_drafts,
        goal_governance=goal_records,
        unowned_goals=unowned_goals,
        extra_sections=list(extra_sections),
    )


def _cap_rows(rows: Sequence[str], limit: int) -> list[str]:
    """Return at most `limit` rows plus an accurate `... and N more` overflow line."""
    if not rows:
        return ["- None."]
    if len(rows) <= limit:
        return list(rows)
    omitted = len(rows) - limit
    return [*rows[:limit], f"- ... and {omitted} more"]


def _clip_title(title: str, title_limit: int | None) -> str:
    if title_limit is None or len(title) <= title_limit:
        return title
    return title[: max(1, title_limit - 3)].rstrip() + "..."


def _render_with_limit(
    report: HygieneReport, item_limit: int, title_limit: int | None = None
) -> str:
    def t(raw: str) -> str:
        return _clip_title(raw, title_limit)

    lines = [
        REPORT_MARKER,
        "# Nightly Backlog & PR Hygiene Report",
        "",
        f"Updated: `{report.generated_at}` (deterministic code report — no issues or PRs modified).",
        "",
        f"## Unparented issues ({len(report.unparented_issues)})",
    ]
    lines += _cap_rows(
        [f"- #{item['number']} {t(item['title'])}" for item in report.unparented_issues],
        item_limit,
    )

    lines += ["", f"## Triage inbox items ({len(report.inbox_items)})"]
    lines += _cap_rows(
        [
            f"- #{item['number']} {t(item['title'])} (inbox #{item['inbox']}, {item['age_days']}d)"
            for item in report.inbox_items
        ],
        item_limit,
    )

    lines += [
        "",
        f"## Parents nearing {GITHUB_SUB_ISSUE_LIMIT}-sub-issue ceiling ({len(report.parents_near_limit)})",
    ]
    lines += _cap_rows(
        [
            f"- #{item['number']} {t(item['title'])} — **{item['total']}/{GITHUB_SUB_ISSUE_LIMIT} total** "
            f"({item['open']} open, {item['closed']} closed)"
            for item in report.parents_near_limit
        ],
        item_limit,
    )

    lines += [
        "",
        f"## Closed parents with open children ({len(report.closed_parents_with_open_children)})",
    ]
    closed_rows: list[str] = []
    for item in report.closed_parents_with_open_children:
        kids = ", ".join(f"#{n}" for n in item["open_children"])
        closed_rows.append(f"- #{item['number']} {t(item['title'])} -> open children: {kids}")
    lines += _cap_rows(closed_rows, item_limit)

    lines += [
        "",
        f"## Goals missing measure/end or Promises missing limit/measurement ({len(report.incomplete_goals)})",
    ]
    lines += _cap_rows(
        [
            f"- #{rec.number} [{rec.kind}] {t(rec.title)} — missing: {', '.join(rec.missing)}"
            for rec in report.incomplete_goals
        ],
        item_limit,
    )

    lines += [
        "",
        f"## Goals & Standing Promises — ownership & measurement state ({len(report.goal_governance)})",
    ]
    if any(rec.measurement_state == "unknown" for rec in report.goal_governance):
        lines.append(
            "_`unknown` is never treated as `green` — it keeps the owning team awake to build or fix the real measurement._"
        )
    if report.unowned_goals:
        lines.append(
            f"_Unowned ({len(report.unowned_goals)}): surfaced for conscious choice (never an error or block)._"
        )
    goal_state_rows: list[str] = []
    for rec in report.goal_governance:
        owner_str = f"owner: `{rec.owner}`" if rec.owner else "**unowned / nobody holds this**"
        ratchet_str = f", ratchet: `{rec.ratchet_state}`" if rec.ratchet_state else ""
        reason_str = f" — {rec.measurement_reason}" if rec.measurement_reason else ""
        goal_state_rows.append(
            f"- #{rec.number} [{rec.kind}] {t(rec.title)} — state: **{rec.measurement_state}** "
            f"({owner_str}{ratchet_str}){reason_str}"
        )
    lines += _cap_rows(goal_state_rows, item_limit)

    lines += [
        "",
        f"## Stale issues — propose to close ({len(report.stale_issues)})",
    ]
    if report.stale_issues:
        lines.append(
            "_Propose closing with a concrete reason; data-loss, privacy, and security bugs are exempt._"
        )
    lines += _cap_rows(
        [
            f"- #{item['number']} {t(item['title'])} ({item['idle_days']}d untouched)"
            for item in report.stale_issues
        ],
        item_limit,
    )

    lines += ["", "## Open PRs per team (soft WIP — closest to done first)"]
    if report.team_prs:
        for team, info in report.team_prs.items():
            status = " **over soft limit**" if info["over_soft_limit"] else ""
            lines.append(
                f"### Team `{team}`: {info['open_count']}/{info['soft_limit']} open{status}"
            )
            if info["closest_to_done"]:
                pr_rows = [
                    f"- #{pr['number']}{' [draft]' if pr['is_draft'] else ''} {t(pr['title'])} — held by: {', '.join(pr['blockers'])}"
                    for pr in info["closest_to_done"]
                ]
                lines += _cap_rows(pr_rows, item_limit)
            else:
                lines.append("- No open PRs.")
    else:
        lines.append("- No open PRs.")

    lines += [
        "",
        f"## Stale draft PRs — reminder only, never auto-closed ({len(report.stale_drafts)})",
    ]
    if report.stale_drafts:
        lines.append("_Finish or close draft (keep linked issue and branch intact)._")
    stale_draft_rows: list[str] = []
    for draft in report.stale_drafts:
        branch = f", branch `{draft['head_ref']}`" if draft["head_ref"] else ""
        stale_draft_rows.append(
            f"- #{draft['number']} {t(draft['title'])} ({draft['idle_days']}d unmoved{branch})"
        )
    lines += _cap_rows(stale_draft_rows, item_limit)

    for heading, body_lines in report.extra_sections:
        lines += ["", f"## {heading}", *_cap_rows(body_lines, item_limit)]

    return "\n".join(lines) + "\n"


def render_markdown(
    report: HygieneReport,
    *,
    max_chars: int | None = MAX_ISSUE_BODY_CHARS,
    max_section_items: int = DEFAULT_MAX_SECTION_ITEMS,
) -> str:
    """Render the deterministic Markdown report, capped strictly below GitHub's 65,536-char issue body limit."""
    if max_chars is None:
        return _render_with_limit(report, item_limit=10**9)

    cap = min(max_chars, GITHUB_ISSUE_BODY_LIMIT - 1)
    item_limit = max(1, max_section_items)
    rendered = _render_with_limit(report, item_limit=item_limit)
    while len(rendered) > cap and item_limit > 1:
        item_limit = max(1, item_limit // 2)
        rendered = _render_with_limit(report, item_limit=item_limit)

    if len(rendered) > cap:
        rendered = _render_with_limit(report, item_limit=item_limit, title_limit=80)
    if len(rendered) > cap:
        rendered = _render_with_limit(report, item_limit=0, title_limit=60)
    if len(rendered) > cap:
        notice = "\n\n_Report truncated to fit GitHub's issue body size limit._\n"
        keep = max(0, cap - len(notice))
        rendered = rendered[:keep].rstrip() + notice
    return rendered


def _gh(*args: str) -> str:
    return subprocess.run(["gh", *args], check=True, capture_output=True, text=True).stdout


_ISSUES_GRAPHQL = """
query($owner: String!, $name: String!, $cursor: String) {
  repository(owner: $owner, name: $name) {
    issues(first: 100, after: $cursor, orderBy: {field: UPDATED_AT, direction: DESC}) {
      pageInfo { hasNextPage endCursor }
      nodes {
        number
        title
        body
        state
        updatedAt
        issueType { name }
        labels(first: 20) { nodes { name } }
        assignees(first: 5) { nodes { login } }
        parent { number }
        subIssuesSummary { total completed }
      }
    }
  }
}
"""

_PRS_GRAPHQL = """
query($owner: String!, $name: String!, $cursor: String) {
  repository(owner: $owner, name: $name) {
    pullRequests(first: 100, after: $cursor, states: [OPEN], orderBy: {field: UPDATED_AT, direction: DESC}) {
      pageInfo { hasNextPage endCursor }
      nodes {
        number
        title
        state
        isDraft
        updatedAt
        mergeable
        reviewDecision
        headRefName
        labels(first: 20) { nodes { name } }
        commits(last: 1) {
          nodes {
            commit {
              statusCheckRollup { state }
            }
          }
        }
      }
    }
  }
}
"""


def fetch_snapshot(runner: Any = _gh) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Fetch issues and open PRs from GitHub GraphQL via `gh api graphql`."""
    issues: list[dict[str, Any]] = []
    cursor: str | None = None
    while True:
        args = [
            "api",
            "graphql",
            "-F",
            "owner={owner}",
            "-F",
            "name={repo}",
            "-f",
            f"query={_ISSUES_GRAPHQL}",
        ]
        if cursor:
            args += ["-f", f"cursor={cursor}"]
        data = json.loads(runner(*args))
        conn = data["data"]["repository"]["issues"]
        for node in conn["nodes"]:
            summary = node.get("subIssuesSummary") or {}
            issues.append(
                {
                    "number": node["number"],
                    "title": node.get("title") or "",
                    "body": node.get("body") or "",
                    "state": node.get("state") or "OPEN",
                    "updated_at": node.get("updatedAt") or "",
                    "issue_type": (node.get("issueType") or {}).get("name"),
                    "labels": [n["name"] for n in (node.get("labels") or {}).get("nodes") or []],
                    "assignees": [
                        n["login"] for n in (node.get("assignees") or {}).get("nodes") or []
                    ],
                    "parent_number": (node.get("parent") or {}).get("number"),
                    "sub_issues_total": int(summary.get("total") or 0),
                    "sub_issues_completed": int(summary.get("completed") or 0),
                }
            )
        if not conn["pageInfo"]["hasNextPage"]:
            break
        cursor = conn["pageInfo"]["endCursor"]

    prs: list[dict[str, Any]] = []
    cursor = None
    while True:
        args = [
            "api",
            "graphql",
            "-F",
            "owner={owner}",
            "-F",
            "name={repo}",
            "-f",
            f"query={_PRS_GRAPHQL}",
        ]
        if cursor:
            args += ["-f", f"cursor={cursor}"]
        data = json.loads(runner(*args))
        conn = data["data"]["repository"]["pullRequests"]
        for node in conn["nodes"]:
            commits = (node.get("commits") or {}).get("nodes") or []
            rollup = (commits[0]["commit"].get("statusCheckRollup") or {}) if commits else {}
            prs.append(
                {
                    "number": node["number"],
                    "title": node.get("title") or "",
                    "state": node.get("state") or "OPEN",
                    "is_draft": bool(node.get("isDraft")),
                    "updated_at": node.get("updatedAt") or "",
                    "mergeable": node.get("mergeable") or "UNKNOWN",
                    "review_decision": node.get("reviewDecision") or "",
                    "checks_state": rollup.get("state") or "UNKNOWN",
                    "head_ref": node.get("headRefName") or "",
                    "labels": [n["name"] for n in (node.get("labels") or {}).get("nodes") or []],
                }
            )
        if not conn["pageInfo"]["hasNextPage"]:
            break
        cursor = conn["pageInfo"]["endCursor"]

    return issues, prs


def update_report_issue(issue_number: int, markdown: str, runner: Any = _gh) -> None:
    """Edit the designated report issue body in place."""
    runner(
        "api",
        "-X",
        "PATCH",
        f"{REPO}/issues/{issue_number}",
        "-f",
        f"body={markdown}",
        "--silent",
    )


def _is_not_found(exc: subprocess.CalledProcessError) -> bool:
    text = f"{exc.stderr or ''}\n{exc.output or ''}"
    return bool(
        re.search(
            r'\bHTTP(?:/[\d.]+)?\s+(?:404|410)\b|"status"\s*:\s*"?(?:404|410)\b|\bNot Found\b|\bThis issue was deleted\b',
            text,
            re.IGNORECASE,
        )
    )


def parse_closing_issue_numbers(body: str, *, repo: str | None = None) -> list[int]:
    """Return unique closing issue numbers referenced in a PR body outside code fences/spans/comments.

    Matches `#n`, `owner/repo#n`, and `https://github.com/owner/repo/issues/n`. When `repo` is given,
    cross-repository references to a different `owner/repo` are ignored.
    """
    cleaned = _QUOTED_RE.sub("", body or "")
    target_repo = repo.strip().lower() if repo else None
    seen: list[int] = []
    for match in _CLOSING_RE.finditer(cleaned):
        ref_repo = match.group(1) or match.group(2)
        if target_repo and ref_repo and ref_repo.lower() != target_repo:
            continue
        num = int(match.group(3))
        if num > 0 and num not in seen:
            seen.append(num)
    return seen


def fetch_pr_closing_issues(pr_number: int, runner: Any = _gh) -> list[dict[str, Any]]:
    """Fetch a PR's closing issues and their native parent links via REST."""
    pr_raw = json.loads(runner("api", f"{REPO}/pulls/{pr_number}"))
    base_repo = ((pr_raw.get("base") or {}).get("repo") or {}).get("full_name")
    numbers = parse_closing_issue_numbers(
        str(pr_raw.get("body") or ""),
        repo=str(base_repo) if base_repo else None,
    )
    issues: list[dict[str, Any]] = []
    for num in numbers:
        raw = json.loads(runner("api", f"{REPO}/issues/{num}"))
        parent_number: int | None = None
        if "pull_request" not in raw:
            try:
                parent_raw = json.loads(runner("api", f"{REPO}/issues/{num}/parent"))
                if isinstance(parent_raw, dict) and isinstance(parent_raw.get("number"), int):
                    parent_number = parent_raw["number"]
            except subprocess.CalledProcessError as exc:
                if _is_not_found(exc):
                    parent_number = None
                else:
                    raise
        issue_type = raw.get("type")
        issues.append(
            {
                "number": int(raw["number"]),
                "title": raw.get("title") or "",
                "labels": [lbl["name"] for lbl in raw.get("labels") or [] if isinstance(lbl, dict)],
                "issue_type": issue_type.get("name") if isinstance(issue_type, dict) else None,
                "parent_number": parent_number,
            }
        )
    return issues


def check_pr_closing_parents(
    pr_number: int, settings: dict[str, Any], runner: Any = _gh
) -> list[str]:
    """Verify every closing issue of `pr_number` has a native parent (or is a hierarchy root)."""
    inbox_label = str(settings.get("triage_inbox_label") or "triage:inbox")
    configured_inboxes = _parse_issue_numbers(settings.get("triage_inbox") or ())
    configured_goals = _parse_issue_numbers(settings.get("goals") or ())
    issues = fetch_pr_closing_issues(pr_number, runner=runner)
    violations: list[str] = []
    for item in issues:
        err = check_closing_issue_parent(
            item,
            inbox_label=inbox_label,
            configured_inboxes=configured_inboxes,
            configured_goals=configured_goals,
        )
        if err is not None:
            violations.append(err)
    return violations


def load_settings() -> dict[str, Any]:
    try:
        toplevel()
    except Refused:
        return dict(HYGIENE_DEFAULTS)
    _, loop = project()
    return hygiene_settings(loop)


def load_measurements(path: Path) -> tuple[dict[str, Any] | None, str | None]:
    """Load a measurements JSON mapping `{issue_number: reading}` without crashing on bad input (#5781)."""
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        msg = f"hygiene_report.py: measurements file unreadable ({path}): {exc}"
        print(msg, file=sys.stderr)
        return None, msg
    if not raw.strip():
        msg = f"hygiene_report.py: measurements file is empty ({path})"
        print(msg, file=sys.stderr)
        return None, msg
    try:
        data = json.loads(raw)
    except ValueError as exc:
        msg = f"hygiene_report.py: measurements file is invalid JSON ({path}): {exc}"
        print(msg, file=sys.stderr)
        return None, msg
    if not isinstance(data, dict):
        msg = f"hygiene_report.py: measurements file must be a JSON object ({path})"
        print(msg, file=sys.stderr)
        return None, msg
    return data, None


def load_team_sessions(path: Path | None) -> dict[str, str]:
    """Load a case-insensitive `{team: session_id}` JSON mapping for wake dispatch (#5781)."""
    if path is None:
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"hygiene_report.py: team sessions file unreadable ({path}): {exc}", file=sys.stderr)
        return {}
    if not isinstance(data, dict):
        print(
            f"hygiene_report.py: team sessions file must be a JSON object ({path})", file=sys.stderr
        )
        return {}
    return {
        str(k).strip().lower(): str(v).strip()
        for k, v in data.items()
        if str(k).strip() and isinstance(v, str) and v.strip()
    }


WAKE_DELIVERED_EXITS = frozenset({0, 5, 7})
WAKE_GONE_EXIT = 4
WAKE_OFFLINE_EXIT = 8
_WAKE_GONE_STDERR_RE = re.compile(
    r"(?i)(?:/v1/sessions/[^\s:]+[^\n]*\bHTTP\s+404\b|\bsession\s+not\s+found\b|\bWAKE_SESSION_GONE\b)"
)


def classify_wake_exit(returncode: int, stderr: str = "") -> str:
    """Classify a wake/relay command exit code into `messaged`, `gone`, or `retry_later` (#5781).

    - Exit `0` (delivered), `5` (queued behind prompt), `7` (posted, delivery unconfirmed):
      session is live -> `"messaged"` (never restart).
    - Exit `4` (gone/archived/closed), or exit `1` with an explicit session-not-found /
      `WAKE_SESSION_GONE` marker in stderr (e.g. HTTP 404 on `/v1/sessions/<id>`):
      session is gone -> `"gone"` (trigger coordinator restart).
    - Exit `8` (host offline) or any other non-zero exit (including generic exit `1` such as
      HTTP 503, timeout, or auth error): transient/unknown failure -> `"retry_later"` (log and
      exit non-zero without starting a duplicate session).
    """
    if returncode in WAKE_DELIVERED_EXITS:
        return "messaged"
    if returncode == WAKE_GONE_EXIT:
        return "gone"
    if returncode == 1 and _WAKE_GONE_STDERR_RE.search(stderr or ""):
        return "gone"
    return "retry_later"


def _build_wake_callbacks(
    *,
    sessions: Mapping[str, str],
    wake_cmd: str | None,
    restart_cmd: str | None,
) -> tuple[
    Callable[[str], str | None],
    Callable[[str, str], str],
    Callable[[str, tuple[int, ...], str], bool],
]:
    normalized_sessions = {k.strip().lower(): v for k, v in sessions.items()}

    def resolve_session(team: str) -> str | None:
        return normalized_sessions.get(team.strip().lower())

    def send_message(session_id: str, message: str) -> str:
        if not wake_cmd:
            print(
                f"hygiene_report.py: cannot message session {session_id}; no --wake-cmd configured",
                file=sys.stderr,
            )
            return "retry_later"
        argv = [*shlex.split(wake_cmd), session_id, message]
        env = {
            **os.environ,
            "HYGIENE_WAKE_SESSION": session_id,
            "HYGIENE_WAKE_MESSAGE": message,
        }
        try:
            res = subprocess.run(argv, capture_output=True, text=True, check=False, env=env)
        except OSError as exc:
            print(f"hygiene_report.py: wake command failed to start: {exc}", file=sys.stderr)
            return "retry_later"
        status = classify_wake_exit(res.returncode, res.stderr)
        if res.returncode != 0:
            print(
                f"hygiene_report.py: wake command exited {res.returncode} ({status}): "
                f"{res.stderr.strip()}",
                file=sys.stderr,
            )
        return status

    def request_restart(team: str, issue_numbers: tuple[int, ...], message: str) -> bool:
        issues_csv = ",".join(str(n) for n in issue_numbers)
        if not restart_cmd:
            print(
                f"hygiene_report.py: restart requested for team `{team}` (issues #{issues_csv}); "
                "no --restart-cmd configured",
                file=sys.stderr,
            )
            return False
        argv = [*shlex.split(restart_cmd), team, issues_csv, message]
        env = {
            **os.environ,
            "HYGIENE_RESTART_TEAM": team,
            "HYGIENE_RESTART_ISSUES": issues_csv,
            "HYGIENE_WAKE_MESSAGE": message,
        }
        try:
            res = subprocess.run(argv, capture_output=True, text=True, check=False, env=env)
        except OSError as exc:
            print(f"hygiene_report.py: restart command failed to start: {exc}", file=sys.stderr)
            return False
        if res.returncode != 0:
            print(
                f"hygiene_report.py: restart command exited {res.returncode}: {res.stderr.strip()}",
                file=sys.stderr,
            )
            return False
        return True

    return resolve_session, send_message, request_restart


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--issue", type=int, help="issue number to update in place with the report")
    parser.add_argument("--out", type=Path, help="write rendered markdown to a file")
    parser.add_argument("--json", action="store_true", dest="as_json", help="emit JSON report")
    parser.add_argument("--now", help="override current UTC timestamp (ISO 8601) for determinism")
    parser.add_argument(
        "--measurements",
        type=Path,
        help="JSON file mapping Goal/Promise issue numbers to measurement readings",
    )
    parser.add_argument(
        "--wake-plan",
        action="store_true",
        help="include planned team wake messages (with --json) or print them to stdout",
    )
    parser.add_argument(
        "--wake",
        action="store_true",
        help="dispatch team wakes via dispatch_wakes using configured session/wake/restart hooks",
    )
    parser.add_argument(
        "--team-sessions",
        type=Path,
        help="JSON file mapping team names to active session IDs for --wake",
    )
    parser.add_argument(
        "--wake-cmd",
        help="command prefix executed as `<cmd> <session_id> <message>` to wake an active team",
    )
    parser.add_argument(
        "--restart-cmd",
        help="command prefix executed as `<cmd> <team> <issues_csv> <message>` to restart a gone team",
    )
    parser.add_argument(
        "--check-pr",
        type=int,
        help="strictly check that every closing issue of PR <n> has a native parent (exit 1 if missing)",
    )
    args = parser.parse_args(argv)

    cfg = load_settings()
    if args.check_pr is not None:
        violations = check_pr_closing_parents(args.check_pr, cfg)
        if args.as_json:
            print(
                json.dumps(
                    {"pr": args.check_pr, "ok": not violations, "violations": violations},
                    indent=2,
                )
            )
        elif violations:
            for msg in violations:
                print(f"hygiene_report.py: {msg}", file=sys.stderr)
        else:
            print(f"PR #{args.check_pr}: closing issues have native parents")
        return 1 if violations else 0

    now = _parse_iso(args.now) if args.now else None
    measurements: dict[str, Any] | None = None
    measurements_path: Path | None = args.measurements
    if measurements_path is None and cfg.get("measurements_file"):
        measurements_path = Path(str(cfg["measurements_file"]))
    elif measurements_path is None and Path(DEFAULT_MEASUREMENTS_FILE).is_file():
        measurements_path = Path(DEFAULT_MEASUREMENTS_FILE)
    if measurements_path is not None:
        measurements, _ = load_measurements(measurements_path)

    issues, prs = fetch_snapshot()
    report = analyze(issues, prs, cfg, now=now, measurements=measurements)
    wakes = plan_wakes(report.goal_governance)

    wake_cmd = args.wake_cmd or cfg.get("wake_command")
    restart_cmd = args.restart_cmd or cfg.get("restart_command")
    sessions_raw = args.team_sessions or cfg.get("team_sessions")
    sessions_path = Path(sessions_raw) if sessions_raw else None
    should_dispatch = bool(args.wake and (wake_cmd or restart_cmd))
    wake_results: list[WakeResult] = []
    if should_dispatch:
        resolve_session, send_message, request_restart = _build_wake_callbacks(
            sessions=load_team_sessions(sessions_path),
            wake_cmd=str(wake_cmd) if wake_cmd else None,
            restart_cmd=str(restart_cmd) if restart_cmd else None,
        )
        wake_results = dispatch_wakes(
            report.goal_governance,
            resolve_session=resolve_session,
            send_message=send_message,
            request_restart=request_restart,
        )

    dispatch_failed = any(r.action in ("restart_failed", "retry_later") for r in wake_results)

    if args.as_json:
        payload = asdict(report)
        if args.wake_plan or should_dispatch:
            payload["wakes"] = [asdict(w) for w in wakes]
        if should_dispatch:
            payload["wake_results"] = [asdict(r) for r in wake_results]
        print(json.dumps(payload, indent=2))
        return 1 if dispatch_failed else 0

    rendered = render_markdown(report)
    target_issue = args.issue if args.issue is not None else cfg.get("report_issue")
    if target_issue is not None:
        update_report_issue(int(target_issue), rendered)
    if args.out is not None:
        args.out.write_text(rendered, encoding="utf-8")
    if args.wake_plan:
        for wake in wakes:
            sys.stdout.write(wake.message + "\n\n")
    elif target_issue is None and args.out is None:
        sys.stdout.write(rendered)
    return 1 if dispatch_failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
