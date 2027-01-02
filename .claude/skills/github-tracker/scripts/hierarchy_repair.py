#!/usr/bin/env -S uv run -q --script
# /// script
# requires-python = ">=3.9"
# dependencies = ["PyYAML==6.0.3"]
# ///
"""Repair missing native parent links on newly opened GitHub issues (#5777).

    uv run scripts/hierarchy_repair.py <issue-number> [--dry-run] [--json]

Repair-not-refuse: leaves already-parented issues and top-level Goals, Standing Promises, and
triage-inbox containers untouched. Otherwise links `Part of #<n>` (when #<n> is an open parent
below GitHub's 100-sub-issue ceiling) or routes the issue to the active triage-inbox parent issue,
rolling over to a new inbox container before 100 total (open + closed) sub-issues.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Protocol

sys.dont_write_bytecode = True

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _installed import installed

sys.path.insert(0, str(installed("gatekeeper")))
from gatekeeper import HYGIENE_DEFAULTS, Refused, hygiene_settings, project, toplevel

REPO = "repos/{owner}/{repo}"
GITHUB_SUB_ISSUE_LIMIT = 100
DEFAULT_ROLLOVER_AT = 90
ROOT_LABELS = frozenset({"kind:goal", "kind:promise"})
ROOT_ISSUE_TYPES = frozenset({"goal", "promise"})

_QUOTED_RE = re.compile(
    r"^[ \t>]*(`{3,})(?![^\n]*`).*?^[ \t>]*\1`*[ \t]*\r?$"
    r"|^[ \t>]*(~{3,}).*?^[ \t>]*\2~*[ \t]*\r?$"
    r"|`[^`\n]*`|<!--.*?-->",
    re.DOTALL | re.MULTILINE,
)
_PART_OF_RE = re.compile(r"(?i)\bpart\s+of\s+#(\d+)\b")


@dataclass(frozen=True)
class RepairResult:
    action: str
    issue: int
    parent: int | None = None
    rolled_over: bool = False
    detail: str = ""


class TrackerClient(Protocol):
    def get_issue(self, number: int) -> dict[str, Any] | None: ...
    def list_inbox_issues(self, label: str) -> list[dict[str, Any]]: ...
    def link_sub_issue(self, parent_number: int, child_id: int) -> None: ...
    def create_inbox_issue(self, title: str, body: str, label: str) -> dict[str, Any]: ...


def parse_issue_numbers(raw: list[str] | tuple[str, ...]) -> set[int]:
    """Parse configured issue numbers like ['101', '#202'] into positive ints."""
    out: set[int] = set()
    for item in raw:
        cleaned = str(item).strip().lstrip("#")
        if cleaned.isdigit() and int(cleaned) > 0:
            out.add(int(cleaned))
    return out


def parse_part_of(body: str, self_number: int | None = None) -> int | None:
    """Return the first `Part of #<n>` reference outside code blocks/spans/comments, ignoring self-links."""
    stripped = _QUOTED_RE.sub("", body or "")
    for match in _PART_OF_RE.finditer(stripped):
        num = int(match.group(1))
        if num > 0 and num != self_number:
            return num
    return None


def is_root_issue(
    issue: dict[str, Any],
    inbox_label: str,
    configured_inboxes: set[int],
    configured_goals: set[int] | None = None,
) -> bool:
    """Whether an issue is a hierarchy root (Goal, Standing Promise, or triage-inbox container)."""
    num = issue.get("number")
    if num in configured_inboxes:
        return True
    if configured_goals and num in configured_goals:
        return True
    labels = {str(lbl).lower() for lbl in issue.get("labels") or ()}
    if labels & (ROOT_LABELS | {inbox_label.lower()}):
        return True
    issue_type = str(issue.get("issue_type") or "").strip().lower()
    return issue_type in ROOT_ISSUE_TYPES


def choose_inbox_container(
    candidates: list[dict[str, Any]], rollover_at: int = DEFAULT_ROLLOVER_AT
) -> dict[str, Any] | None:
    """Pick the newest open triage-inbox container with total (open+closed) sub-issues below rollover_at."""
    ceiling = min(max(1, rollover_at), GITHUB_SUB_ISSUE_LIMIT)
    eligible = [
        item
        for item in candidates
        if str(item.get("state") or "").upper() == "OPEN"
        and not item.get("is_pr")
        and int(item.get("sub_issues_total", 0)) < ceiling
    ]
    if not eligible:
        return None
    return max(eligible, key=lambda item: int(item["number"]))


def repair_issue(
    number: int,
    client: TrackerClient,
    settings: dict[str, Any],
    *,
    dry_run: bool = False,
) -> RepairResult:
    """Ensure issue `#number` has a native GitHub parent without ever refusing creation."""
    issue = client.get_issue(number)
    if issue is None:
        return RepairResult(action="not_found", issue=number, detail="issue could not be loaded")
    if issue.get("is_pr"):
        return RepairResult(action="skipped_pr", issue=number)

    inbox_label = str(settings.get("triage_inbox_label") or "triage:inbox")
    configured_inboxes = parse_issue_numbers(settings.get("triage_inbox") or ())
    configured_goals = parse_issue_numbers(settings.get("goals") or ())
    rollover_at = int(settings.get("sub_issue_rollover_at") or DEFAULT_ROLLOVER_AT)

    if is_root_issue(issue, inbox_label, configured_inboxes, configured_goals):
        return RepairResult(action="skipped_root", issue=number)

    existing_parent = issue.get("parent_number")
    if isinstance(existing_parent, int) and existing_parent > 0:
        return RepairResult(action="already_parented", issue=number, parent=existing_parent)

    child_id = int(issue["id"])
    part_of = parse_part_of(str(issue.get("body") or ""), self_number=number)
    if part_of is not None:
        parent = client.get_issue(part_of)
        if (
            parent is not None
            and not parent.get("is_pr")
            and str(parent.get("state") or "").upper() == "OPEN"
            and int(parent.get("sub_issues_total", 0)) < GITHUB_SUB_ISSUE_LIMIT
        ):
            if dry_run:
                return RepairResult(action="linked_part_of", issue=number, parent=part_of)
            try:
                client.link_sub_issue(part_of, child_id)
                return RepairResult(action="linked_part_of", issue=number, parent=part_of)
            except subprocess.CalledProcessError:
                # GitHub refused the link (e.g. nesting depth or parent just filled up): fall back to inbox
                pass

    # Collect triage-inbox containers from config and label discovery, deduplicated by number
    by_number: dict[int, dict[str, Any]] = {}
    for num in sorted(configured_inboxes):
        found = client.get_issue(num)
        if found is not None:
            by_number[num] = found
    for found in client.list_inbox_issues(inbox_label):
        by_number[int(found["number"])] = found

    active = choose_inbox_container(list(by_number.values()), rollover_at=rollover_at)
    if active is None:
        seq = len(by_number) + 1
        stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        title = f"Triage Inbox #{seq} ({stamp})"
        body = (
            "Automated triage inbox container for unparented issues.\n\n"
            f"Rolled over before GitHub's {GITHUB_SUB_ISSUE_LIMIT}-sub-issue ceiling "
            f"(counting open + closed sub-issues, rollover threshold {rollover_at}).\n"
            "Daily sorting moves children to their proper Goal/Epic."
        )
        if dry_run:
            return RepairResult(
                action="linked_inbox_rollover",
                issue=number,
                parent=None,
                rolled_over=True,
                detail=f"would create '{title}' and link #{number}",
            )
        created = client.create_inbox_issue(title, body, inbox_label)
        inbox_num = int(created["number"])
        client.link_sub_issue(inbox_num, child_id)
        return RepairResult(
            action="linked_inbox_rollover",
            issue=number,
            parent=inbox_num,
            rolled_over=True,
        )

    inbox_num = int(active["number"])
    if not dry_run:
        client.link_sub_issue(inbox_num, child_id)
    return RepairResult(action="linked_inbox", issue=number, parent=inbox_num)


def _gh(*args: str) -> str:
    return subprocess.run(["gh", *args], check=True, capture_output=True, text=True).stdout


def _is_not_found(exc: subprocess.CalledProcessError) -> bool:
    text = f"{exc.stderr or ''}\n{exc.output or ''}"
    return bool(
        re.search(
            r'\bHTTP(?:/[\d.]+)?\s+(?:404|410)\b|"status"\s*:\s*"?(?:404|410)\b|\bNot Found\b|\bThis issue was deleted\b',
            text,
            re.IGNORECASE,
        )
    )


class GhRestClient:
    """GitHub REST client backed by `gh api`."""

    def __init__(self, runner: Any = _gh) -> None:
        self._gh = runner

    def _normalize(self, raw: dict[str, Any], parent_number: int | None) -> dict[str, Any]:
        summary = raw.get("sub_issues_summary") or {}
        issue_type = raw.get("type")
        type_name = issue_type.get("name") if isinstance(issue_type, dict) else None
        return {
            "id": int(raw["id"]),
            "number": int(raw["number"]),
            "state": str(raw.get("state") or "").upper(),
            "is_pr": "pull_request" in raw,
            "body": raw.get("body") or "",
            "labels": [lbl["name"] for lbl in raw.get("labels") or [] if isinstance(lbl, dict)],
            "issue_type": type_name,
            "parent_number": parent_number,
            "sub_issues_total": int(summary.get("total") or 0),
        }

    def get_issue(self, number: int) -> dict[str, Any] | None:
        try:
            raw = json.loads(self._gh("api", f"{REPO}/issues/{number}"))
        except subprocess.CalledProcessError as exc:
            if _is_not_found(exc):
                return None
            raise
        parent_number: int | None = None
        if "pull_request" not in raw:
            try:
                parent_raw = json.loads(self._gh("api", f"{REPO}/issues/{number}/parent"))
                if isinstance(parent_raw, dict) and isinstance(parent_raw.get("number"), int):
                    parent_number = parent_raw["number"]
            except subprocess.CalledProcessError as exc:
                if _is_not_found(exc):
                    parent_number = None
                else:
                    raise
        return self._normalize(raw, parent_number)

    def list_inbox_issues(self, label: str) -> list[dict[str, Any]]:
        out = self._gh(
            "api",
            "--paginate",
            "-X",
            "GET",
            f"{REPO}/issues",
            "-f",
            f"labels={label}",
            "-f",
            "state=open",
            "-f",
            "per_page=100",
        )
        items = json.loads(out) if out.strip() else []
        return [
            self._normalize(raw, None)
            for raw in items
            if isinstance(raw, dict) and "pull_request" not in raw
        ]

    def link_sub_issue(self, parent_number: int, child_id: int) -> None:
        self._gh(
            "api",
            "-X",
            "POST",
            f"{REPO}/issues/{parent_number}/sub_issues",
            "-F",
            f"sub_issue_id={child_id}",
            "--silent",
        )

    def create_inbox_issue(self, title: str, body: str, label: str) -> dict[str, Any]:
        # Ensure label exists (ignore error if already present)
        try:
            self._gh(
                "api",
                "-X",
                "POST",
                f"{REPO}/labels",
                "-f",
                f"name={label}",
                "-f",
                "color=fbca04",
                "-f",
                "description=Active triage inbox parent issue for unparented issues",
                "--silent",
            )
        except subprocess.CalledProcessError:
            pass
        raw = json.loads(
            self._gh(
                "api",
                "-X",
                "POST",
                f"{REPO}/issues",
                "-f",
                f"title={title}",
                "-f",
                f"body={body}",
                "-f",
                f"labels[]={label}",
            )
        )
        return self._normalize(raw, None)


def load_settings() -> dict[str, Any]:
    try:
        toplevel()
    except Refused:
        return dict(HYGIENE_DEFAULTS)
    _, loop = project()
    return hygiene_settings(loop)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("number", type=int, help="issue number to check and repair")
    parser.add_argument("--dry-run", action="store_true", help="compute action without writing")
    parser.add_argument("--json", action="store_true", dest="as_json", help="emit JSON result")
    args = parser.parse_args(argv)
    result = repair_issue(args.number, GhRestClient(), load_settings(), dry_run=args.dry_run)
    if args.as_json:
        print(json.dumps(asdict(result)))
    else:
        parent = f" -> #{result.parent}" if result.parent else ""
        extra = f" ({result.detail})" if result.detail else ""
        print(f"hierarchy-repair #{result.issue}: {result.action}{parent}{extra}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
