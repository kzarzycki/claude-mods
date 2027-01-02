#!/usr/bin/env -S uv run -q --script
# /// script
# requires-python = ">=3.9"
# dependencies = ["PyYAML==6.0.3"]
# ///
"""The loop's own operations, which decide nothing, so they are not the gatekeeper's.

    uv run scripts/loop.py brief <pr> [--pass <n>] [--same-family] [--priorities <file>] [--proof <log>]... [--far <dir>] [--allow-conflict] [--angle <name>]  # a verifier pass's brief
    uv run scripts/loop.py angles-due <pr> [--json]   # which verifier angles of the base's .agents/loop.yml the PR triggers; no model call
    uv run scripts/loop.py deviations <pr>            # the PR body's `Spec deviations:` line, checked as `brief` will
    uv run scripts/loop.py claim <issue> [--takeover|--release]  # an early claim: an `Assigned: @` record naming this session
    uv run scripts/loop.py claim --pr <pr>            # building starts: claim the PR's issues, assign them, write its `Owner:` record; refused while a plan is due
    uv run scripts/loop.py record waiting <pr> --on <what> [--within 4h|2d]  # a `Waiting on:` record and its `Deadline:`; --clear ends it
    uv run scripts/loop.py session-field              # the account's `Session` issue field: a note, else its id recorded in the policy
    uv run scripts/loop.py ask-guard <report> [--ref <ref>]  # a turn that ends `USER NEEDED` has an open ask
    uv run scripts/loop.py release <issue>            # parked or dropped: release the early claim, remove the assignee the loop added
    uv run scripts/loop.py spec-challenge <issue>     # the skill that challenges its spec once, or `none (<why>)`
    uv run scripts/loop.py stamp <report> --pass <n> [--signature S] [--same-family] [--qualifier Q] [--angle <name>]  # a verifier report's lines

`brief`, `angles-due`, `deviations`, `claim`, `record`, `session-field`, `release` and `spec-challenge` read the PR or the issue through the `gatekeeper` skill's gatekeeper.py and its ports, found
where the host installed that skill (`installed` below); `stamp` reads the report and the checkout. Each exits as
gatekeeper.py does: 0 done, 1 refused with the reason.
"""

from __future__ import annotations

import argparse
import fnmatch
import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import Any, Callable
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _installed import found, installed


def load(skill: str, name: str, folder: Path | None = None) -> ModuleType:
    """`<name>.py` from `skill`'s scripts (`folder`, else where the host installed it), loaded by path; Python writes no
    bytecode into the installed skill."""
    sys.dont_write_bytecode = True
    spec = importlib.util.spec_from_file_location(name, (folder or installed(skill)) / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


gatekeeper = load("gatekeeper", "gatekeeper")


# --- Agent tracking: who holds an issue and which session leads a PR (#4679). The gatekeeper decides whether a change
# may build or merge and reads none of these records; the loop writes them so several agent trees can tell their work
# apart through GitHub alone. Each record's format is unchanged from when the gatekeeper wrote it, so open issues and PRs
# read the same.

# the issue field naming the session that holds an issue, which the account's owner creates (claim sets it)
SESSION_FIELD = "Session"
# why this run sets no `Session` field, once a lookup found it missing or unreadable: later claims skip it unasked
unfielded: str | None = None

# the variables a lead is given its own session link in, in the order they win (a cloud lead has no server
# variables), and the form it must have: the generic `LOOP_SESSION_URL`, then `OMNIGENT_SESSION_URL`, then the
# legacy `OMNIGENT_SESSION_LINK`
SESSION_LINK_ENVS = ("LOOP_SESSION_URL", "OMNIGENT_SESSION_URL", "OMNIGENT_SESSION_LINK")
SESSION_LINK_FORM = re.compile(
    r"https?://[A-Za-z0-9.-]+(?::[0-9]+)?(?:/[A-Za-z0-9._~-]+)*/c/[A-Za-z0-9_-]+"
)
# the form a public repository's brief and records give a private host's session (posted_link)
HOSTLESS_FORM = re.compile(r"/c/[A-Za-z0-9_-]+")


def valid_session_url(token: str | None) -> bool:
    """The one test of a session link, `<server>/c/<session id>` (a trailing slash allowed), for every reader of one
    (`Handover:`, `Owner:`, the env): SESSION_LINK_FORM, an http(s) scheme, a host, a port that parses and no
    whitespace, so a link one reader takes and another refuses cannot switch a check off (#4287)."""
    if not token or token != token.strip() or any(c.isspace() for c in token):
        return False
    link = token.rstrip("/")
    if not SESSION_LINK_FORM.fullmatch(link):
        return False
    try:
        parts = urlsplit(link)
        parts.port  # noqa: B018 - raises ValueError for a port that is not one
    except ValueError:
        return False
    return parts.scheme in ("http", "https") and bool(parts.hostname)


def session_links() -> list[str]:
    """Each session link this run was given, `<server>/c/<session id>` or the hostless `/c/<session id>` (#5741),
    without a trailing slash, in SESSION_LINK_ENVS order: every variable that holds a link of the right form. `OMNIGENT_RUNNER_PRIMARY_SESSION_ID` is never read:
    it names the root of the session tree, a manager when the lead was started under it, so a claim built on it
    would credit the manager with the lead's work (#4287)."""
    given = (os.environ.get(name, "").strip().rstrip("/") for name in SESSION_LINK_ENVS)
    return [link for link in given if HOSTLESS_FORM.fullmatch(link) or valid_session_url(link)]


def session_link() -> str | None:
    """The lead's session link, the first of session_links(); None where the run was given none."""
    return next(iter(session_links()), None)


def hostless(link: str) -> str:
    """`link` as `/c/<session id>`, which still names the session to every reader of a record and names no server."""
    return f"/c/{link.rstrip('/').rpartition('/c/')[2]}"


def spellings(links: list[str]) -> set[str]:
    """Each way a record may name one of `links`' sessions: the link itself, or hostless (posted_link)."""
    return {*links, *map(hostless, links)}


def posted_link(link: str) -> str:
    """`link` as a record or the `Session` field may say it: hostless where its host is private
    (gatekeeper.private_link) and the forge does not say the repository is private, since what a public one shows
    stays in its edit history (#5739)."""
    if gatekeeper.private_link(link) and gatekeeper.public_repo():
        return hostless(link)
    return link


def own_link(issues: list[dict[str, Any]]) -> str | None:
    """The link this run claims under: whichever of its links already holds a claim on one of `issues`, else
    session_link(). A runner's own `OMNIGENT_SESSION_URL` wins over the `OMNIGENT_SESSION_LINK` a lead sets, so the
    first link alone would refuse the claiming session as another one (#5118)."""
    links = session_links()
    for issue in issues:
        if holder := claim_holder(issue):
            for link in links:
                if holder[1] in spellings([link]):
                    return link
    return session_link()


def issue_field(number: int, name: str) -> tuple[str | None, str]:
    found: tuple[str | None, str] = gatekeeper.github.issue_field(number, name)
    return found


def set_issue_field(issue: str, field: str, text: str) -> None:
    gatekeeper.github.set_issue_field(issue, field, text)


def issue_field_database_id(name: str) -> int | None:
    found: int | None = gatekeeper.github.issue_field_database_id(name)
    return found


def rest_has_issue_field(name: str) -> bool:
    found: bool = gatekeeper.github.rest_has_issue_field(name)
    return found


def rest_issue_field_id(name: str) -> int | None:
    found: int | None = gatekeeper.github.rest_issue_field_id(name)
    return found


def rest_set_issue_field(number: int, field: int, text: str) -> None:
    gatekeeper.github.rest_set_issue_field(number, field, text)


# the `Session` field's REST id once a run where GitHub refuses GraphQL found it, so later claims write unasked
rest_field: int | None = None
# what `session-field` and a claim print where the account lacks the field: GitHub's steps to create it
SESSION_STEPS = (
    f"To add it, on GitHub: your profile picture (or the organization) > Settings > Planning > Issue fields > New field;"
    f" Field name `{SESSION_FIELD}`, Field type Text; Create."
)


# the loop's workflow keys (#4755): the repo's committed .agents/loop.yml, then the checkout's own loop.local.yml, below
# which a linked worktree reads its main checkout's (#4991)
WORKFLOW_FILES = (Path(".agents") / "loop.yml", Path(".agents") / "loop.local.yml")


def main_checkout(root: Path) -> Path | None:
    """The main checkout of the linked worktree at `root`, read from its `.git` file (`gitdir: <main>/.git/worktrees/<name>`);
    None for a main checkout, a submodule and a worktree of a bare repository. A copy of loop_config.py's rule, since
    this package runs without omnigent-agents (tests/test_loop_worktree_4991.py holds the two alike)."""
    try:
        text = (root / ".git").read_text() if (root / ".git").is_file() else ""
    except OSError:
        return None
    found = re.match(r"gitdir:[ \t]*(.+?)[ \t]*$", text.strip())
    if not found:
        return None
    gitdir = Path(os.path.normpath(root / found[1]))
    linked = gitdir.parent.name == "worktrees" and gitdir.parents[1].name == ".git"
    return gitdir.parents[2] if linked else None


def workflow_files(root: Path) -> list[Path]:
    """The repo's loop config files for the checkout at `root`, lowest first, present or not."""
    repo, local = WORKFLOW_FILES
    main = main_checkout(root)
    return [root / repo, *([main / local] if main else []), root / local]


def workflow() -> dict[str, Any]:
    """The loop config's `workflow:` section, the local files over the repo's .agents/loop.yml (workflow_files) key by
    key; {} outside a checkout or where no file sets it. A file that does not parse sets nothing here, since
    `loop_config.py check` refuses it in pre-commit, naming it."""
    try:
        root = gatekeeper.toplevel()
    except (gatekeeper.Refused, OSError, subprocess.CalledProcessError):
        return {}
    found: dict[str, Any] = {}
    for path in workflow_files(root):
        try:
            data = gatekeeper.yaml.load(
                path.read_text(encoding="utf-8"), Loader=gatekeeper.yaml12()
            )
        except (OSError, UnicodeDecodeError, gatekeeper.yaml.YAMLError):
            continue
        section = data.get("workflow") if isinstance(data, dict) else None
        if isinstance(section, dict):
            found.update(section)
    return found


# the verifier pass budget (#4832): `workflow.max_passes` in .agents/loop.yml, which only the loop reads, since the
# gatekeeper judges a head on its verdict alone and never counts passes
MAX_PASSES_DEFAULT = 3


def max_passes() -> int:
    """The loop's pass budget: `workflow.max_passes`, else MAX_PASSES_DEFAULT; a value that is no whole number of at least
    1 is refused, naming the key, since a silent default would let a typo spend passes the project capped."""
    value = workflow().get("max_passes", MAX_PASSES_DEFAULT)
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise gatekeeper.Refused(
            f".agents/loop.yml's `workflow.max_passes` must be a whole number of at least 1, not {value!r}"
        )
    return value


def unlandable_passes(pull: dict[str, Any], loop: str | None, only: set[int] | None = None) -> int:
    """How many verifier passes (#4589) the repo's family policy cannot land, which the budget does not count: a pass whose
    every verdict is the author's own family (kindred), under `verifier.cross_family: required` (legacy `same_family:
    never`), or under `preferred` (legacy `when_unavailable`) with no valid `Harnesses:` record showing every
    other-family candidate unavailable at verifier start. A risk-level limit, `off` or an omitted setting and a pass of
    another family land as the budget counts them. With `only`, just those pass numbers."""
    limit = gatekeeper.cross_family_limit(gatekeeper.settings(loop).get("verifier", {}))
    verdicts = gatekeeper.passes(pull)
    if limit not in ("never", "when_unavailable") or isinstance(verdicts, str):
        return 0
    author = gatekeeper.author_family(pull)
    by_number: dict[int, list[dict[str, str]]] = {}
    for _, number, lines in verdicts:
        if only is None or number in only:
            by_number.setdefault(number, []).append(lines)
    return sum(
        all(gatekeeper.kindred(lines["Family"], author) for lines in in_pass)
        and (limit == "never" or gatekeeper.other_family_gap(in_pass, author) is not None)
        for in_pass in by_number.values()
    )


def contained_passes(pull: dict[str, Any]) -> tuple[set[int], set[int]]:
    """The verifier pass numbers on the PR, and those among them with a verdict on a commit the head contains (the head
    itself, or an ancestor by GitHub's compare). A commit GitHub can't compare counts as contained, so a forge failure
    never frees a pass."""
    verdicts = gatekeeper.passes(pull)
    if isinstance(verdicts, str):
        return set(), set()
    head, every, kept = pull["headRefOid"].lower(), set(), set()
    for commit, number, _ in verdicts:
        every.add(number)
        try:
            inside = commit == head or gatekeeper.compare(commit, head)["behind_by"] == 0
        except Exception:  # noqa: BLE001 - any forge failure keeps the pass counted
            inside = True
        if inside:
            kept.add(number)
    return every, kept


def base_only_passes(pull: dict[str, Any], number: int) -> set[int]:
    """The verifier passes (#5173), `number` (on the head) among them, whose commit only takes the base in since the pass
    before it, by the gatekeeper's `catch_up` (a rebase `git range-diff` shows unchanged, or merges of the base with no
    hand edit): they reviewed no new change. Anything it can't prove is not one, so the pass stays counted."""
    verdicts = gatekeeper.passes(pull)
    if isinstance(verdicts, str):
        return set()
    reviewed: dict[int, list[str]] = {}
    for commit, n, _ in verdicts:
        reviewed.setdefault(n, []).append(commit)
    reviewed.setdefault(number, [pull["headRefOid"].lower()])
    order = sorted(reviewed)
    return {
        n
        for before, n in zip(order, order[1:])
        if all(
            gatekeeper.catch_up(pull | {"headRefOid": commit}, reviewed[before][-1])
            for commit in reviewed[n]
        )
    }


def merged_after_satisfied(pull: dict[str, Any]) -> tuple[int, str] | None:
    """When the newest pass is satisfied (with no blocker or major open) and every commit the PR adds since its commit is
    a merge of the base branch, conflict resolutions included (#5116), return ``(pass_number, commit)``; else None."""
    verdicts = gatekeeper.passes(pull)
    if isinstance(verdicts, str) or not verdicts:
        return None
    last = max(n for _, n, _ in verdicts)
    latest = [(commit, lines) for commit, n, lines in verdicts if n == last]
    if not all(gatekeeper.held(lines) for _, lines in latest):
        return None
    since = latest[-1][0]
    if since == pull["headRefOid"].lower():
        return None
    walked = gatekeeper.base_merges(pull, since)
    if isinstance(walked, str) or not walked:
        return None
    return last, since


def pass_budget_extensions(pull: dict[str, Any], number: int) -> int:
    """How many extra passes (#5566) recorded owner `Approved: pass` comments on `pull` grant, strictly +1 per
    recorded go (never unlimited). Only comments by an approver (`gatekeeper.approver_note`) with `By: owner` count;
    an optional `Pass: <n>` line must be a positive integer <= `number` and is deduplicated per pass number so a
    repeated record for the same pass cannot grant a second extra pass. An approver's `Withdrawn: pass` (`By: owner`)
    cancels its named `Pass:` or the newest extension."""
    unnumbered = 0
    numbered: set[int] = set()
    for note in gatekeeper.notes(pull):
        if not gatekeeper.approver_note(note):
            continue
        body = note.get("body") or ""
        if (found := gatekeeper.parsed_withdrawn(body, "pass")) is not None:
            if found.get("by") != "owner":
                continue
            raw_pass = found.get("pass")
            if raw_pass is None:
                if unnumbered > 0:
                    unnumbered -= 1
                elif numbered:
                    numbered.remove(max(numbered))
            elif re.fullmatch(r"[1-9]\d*", raw_pass):
                numbered.discard(int(raw_pass))
            continue
        if (found := gatekeeper.parsed(body, "pass")) is None or found.get("by") != "owner":
            continue
        raw_pass = found.get("pass")
        if raw_pass is None:
            unnumbered += 1
        elif re.fullmatch(r"[1-9]\d*", raw_pass):
            target = int(raw_pass)
            if target <= number:
                numbered.add(target)
    return unnumbered + len(numbered)


def over_budget(pull: dict[str, Any], number: int, loop: str | None) -> str | None:
    """Why pass `number` may not start: past `workflow.max_passes` plus one scoped pass (and any recorded owner
    `Approved: pass` extensions, strictly +1 pass per recorded go), the lead stops or redirects (narrow the change and
    file the rest as a follow-up issue, escalate for a go, or park or close the PR) instead of spending another pass.
    Passes the family policy cannot land (unlandable_passes) and passes on a commit the head no longer contains (a
    force-push, as Renovate does onto a reused PR, replaced the change they reviewed) are not counted, nor are passes
    on a head that only takes the base in (base_only_passes) or a re-check after a satisfied pass when every added
    commit is a merge of the base (merged_after_satisfied), which still need their verdict; the numbering stays as it
    is."""
    budget = max_passes()
    if number <= budget + 1 or merged_after_satisfied(pull) is not None:
        return None
    every, kept = contained_passes(pull)
    free = base_only_passes(pull, number)
    extensions = pass_budget_extensions(pull, number)
    if (
        number - len((every - kept) | free) - unlandable_passes(pull, loop, kept - free)
        <= budget + 1 + extensions
    ):
        return None
    extra = (
        f" and {extensions} recorded owner extension{'s' if extensions != 1 else ''}"
        if extensions
        else ""
    )
    return (
        f"pass {number} is past `workflow.max_passes` ({budget}) plus its one scoped pass{extra}: stop or redirect"
        " (SKILL.md, The pass budget): narrow the change and file the rest as a follow-up issue, escalate to the"
        " owner to record `Approved: pass` (`By: owner`) on this PR for one more pass, or park or close the PR"
        " (never open a replacement PR to reset the pass budget)"
    )


def recorded_session_field() -> int | None:
    """The `Session` field's REST id the loop config records (`workflow.session_field_id` in .agents/loop.yml, written
    by `session-field`), None without one: REST shows the id only on an issue that carries a value, so a repo where
    none does yet needs it recorded to be set from a cloud session, where GraphQL is refused."""
    found = workflow().get("session_field_id")
    return found if isinstance(found, int) and not isinstance(found, bool) else None


def record_session_field(root: Path) -> list[str]:
    """`session-field`'s record of the `Session` field's REST id in the working tree's .agents/loop.yml as
    `workflow.session_field_id` (#4755), for a commit: one line saying what it did or why not. Nothing where the loop
    config records an id already; the id is read over GraphQL, else REST off an issue that carries a
    value, else one line says so."""
    path = root / WORKFLOW_FILES[0]
    try:
        if recorded_session_field() is not None:
            return []
        try:
            found = issue_field_database_id(
                SESSION_FIELD
            )  # GraphQL: no issue needs to hold a value
        except (subprocess.CalledProcessError, KeyError, TypeError, ValueError):
            found = None
        if found is None:
            found = rest_issue_field_id(SESSION_FIELD)
    except (subprocess.CalledProcessError, gatekeeper.Refused, OSError):
        return []
    if found is None:
        return [
            (
                f"setup: no issue carries a `{SESSION_FIELD}` value yet, so its id is not recorded: set it on one"
                " issue, then run `session-field` again, so a claim from a cloud session can set the field"
            )
        ]
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    entry = f"  session_field_id: {found}   # the `{SESSION_FIELD}` issue field's REST id\n"
    section = re.search(r"^workflow:[ \t]*\n", text, re.MULTILINE)
    if section:
        new = text[: section.end()] + entry + text[section.end() :]
    else:
        new = (
            f"{text.rstrip(chr(10))}\n\nworkflow:\n{entry}"
            if text.strip()
            else f"workflow:\n{entry}"
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(new, encoding="utf-8")
    said = (
        f"setup: recorded the `{SESSION_FIELD}` field's id {found} as workflow.session_field_id in"
    )
    return [f"{said} {WORKFLOW_FILES[0]}: commit it"]


def session_field(number: int, link: str) -> str | None:
    """Set issue `number`'s `Session` field to `link`: None once set, else the line saying why not. Best effort, like a
    board move, since the claim's record carries the link too. GraphQL reads the field and the issue's id in one call
    and sets it; where GitHub refuses GraphQL, REST checks the field exists, reads its id once a run and sets it. A
    field the account lacks, or one no lookup can read, is said once a run and asked no more (unfielded), so an account
    without the field pays one lookup."""
    global unfielded
    link = posted_link(link)  # the field shows wherever the issue does
    if unfielded is not None or gatekeeper.port("tracker") is not gatekeeper.github.tracker:
        return None
    missing = f"the account has no `{SESSION_FIELD}` issue field"

    def graphql() -> Callable[[], None] | None:
        field, node = issue_field(number, SESSION_FIELD)
        return None if field is None else lambda: set_issue_field(node, field, link)

    def rest() -> Callable[[], None] | None:
        global rest_field
        if rest_field is None:
            rest_field = recorded_session_field()
        if rest_field is None:
            if not rest_has_issue_field(SESSION_FIELD):
                return None
            rest_field = rest_issue_field_id(SESSION_FIELD)
            if rest_field is None:
                raise LookupError(
                    f"GitHub refuses GraphQL here, and REST names the `{SESSION_FIELD}` field's id only once an issue"
                    " carries a value: record it once with `loop.py session-field` where GraphQL works, and commit it"
                )
        field = rest_field
        return lambda: rest_set_issue_field(number, field, link)

    try:
        write = gatekeeper.github.fast(graphql, rest)
    except (subprocess.CalledProcessError, LookupError, KeyError, TypeError, ValueError) as exc:
        unfielded = (getattr(exc, "stderr", "") or "").strip() or str(exc)
    else:
        if write is None:
            unfielded = missing
        else:
            try:
                write()
                return None
            except subprocess.CalledProcessError as exc:
                why = (exc.stderr or "").strip() or str(exc)
                return f"#{number}: could not set the `{SESSION_FIELD}` field ({why}); its `Assigned:` record names the session"
    said = f"no issue's `{SESSION_FIELD}` field set ({unfielded}); the `Assigned:` record names the session"
    return f"{said}. {SESSION_STEPS}" if unfielded == missing else said


def session_notice() -> list[str]:
    """`session-field`'s note on the optional `Session` issue field: one line and GitHub's steps when the account
    lacks it, a line when GitHub can't say, nothing when it has it."""
    try:
        if rest_has_issue_field(SESSION_FIELD):
            return []
    except (subprocess.CalledProcessError, gatekeeper.Refused, OSError) as exc:
        why = (getattr(exc, "stderr", "") or "").strip() or str(exc)
        return [
            f"setup: could not tell whether the account has a `{SESSION_FIELD}` issue field ({why})"
        ]
    return [
        (
            f"setup: the account has no `{SESSION_FIELD}` issue field (optional), so a claim's `Assigned:` record"
            " alone names the lead's Omnigent session."
        ),
        SESSION_STEPS,
    ]


def session_field_verb(root: Path) -> int:
    """`session-field`: the note on the account's `Session` issue field (session_notice), else its id recorded in
    the working tree's policy (record_session_field). Informational: exit 0."""
    for line in session_notice() or record_session_field(root):
        print(line)
    return 0


class Fatal(str):
    """A line claim() or session_field() returns that `claim --pr` counts as a failure, not a note: a write the
    tracking rules need (the claim's record, an assignee, the `Session` field once the policy names one) that
    GitHub refused (#4287)."""


def session_opted_in() -> bool:
    """Whether the loop requires a session URL: `workflow.session_required: true` in .agents/loop.yml (#4755), and
    nothing else. A recorded `workflow.session_field_id` only names where a session link is written when a run has
    one, so a repo with it and no `session_required` (plain Claude Code, a local team) still needs no session URL."""
    return workflow().get("session_required") is True


# the first lines of a claim's records on the issue: `Assigned: @<login>` (the line older tooling reads), the
# takeover's `Handover: @<login>` and the release's `Released: @<login>`, each with its `Session:` link folded under it
ASSIGNED, HANDOVER, RELEASED = "Assigned: @", "Handover: @", "Released: @"


def claim_record(issue: dict[str, Any]) -> tuple[str, str] | None:
    """The newest `Assigned:`, `Handover:` or `Released:` record of `issue` that is a claim, as (first line, session
    link or ""), None when none or the last is a release or the issue is closed. Unlike claim_holder it counts a
    record with no `Session:` line, since a repo with no sessions claims without one."""
    if issue.get("state") == "CLOSED":
        return None
    kept = []
    for note in gatekeeper.notes(issue):
        first = note["body"].strip().split("\n", 1)[0].strip()
        if first.startswith((ASSIGNED, HANDOVER, RELEASED)):
            session = re.search(r"^Session: (\S+)", gatekeeper.machine(note["body"]), re.MULTILINE)
            kept.append((first, session[1].rstrip("/") if session else ""))
    if not kept or kept[-1][0].startswith(RELEASED):
        return None
    return kept[-1]


def claim(pull: dict[str, Any], issues: list[dict[str, Any]], loop: str | None = None) -> list[str]:
    """Building starts, and each part of the claim is made good on its own, so a retry repairs what an earlier run left
    (#4287): an `Assigned:` record on each issue with no active claim (an issue already assigned, to the viewer or a
    person, included); an assignee, the issue's approver else the account running the loop, on each issue with none,
    whether or not the record was written now (an early `claim` writes a record and no assignee); the PR's
    assignees, its issues'; and, under a session link, the issue's `Session` field (session_field). The record comes
    first, so a refused comment leaves no assignment assigned_by_loop would read as a person's, and a record over
    an assignee the account already held says `Preassigned:`, which release never undoes. A policy that asks for
    sessions (session_opted_in: `workflow.session_required`) and a run with no link fail before any write; a recorded
    `session_field_id` alone does not, it only makes a failed `Session` field write fatal when a link exists. A
    write GitHub refuses comes back as a Fatal line, which `claim --pr` fails on; a missing `Session` field is a
    plain line, since an account may not have one."""
    found, held = [], set()
    links, link = session_links(), own_link(issues)
    pinned = recorded_session_field() is not None
    if link is None and session_opted_in():
        return [
            Fatal(
                "this run names no session, and the loop config asks for one (`workflow.session_required`):"
                " set `LOOP_SESSION_URL` to the lead's session link"
            )
        ]
    for issue in issues:
        number, owners = issue["number"], gatekeeper.assignees(issue)
        record = claim_record(issue)
        if record is not None and link and record[1] not in {"", *spellings(links)}:
            held |= owners  # another session's claim: held_claims refuses it, and claim() leaves it alone
            continue
        login = (
            gatekeeper.approver(issue) or (min(owners) if owners else None) or gatekeeper.viewer()
        )
        if not login:
            found.append(
                Fatal(f"#{number}: no one to record the claim for: the forge names no account")
            )
            continue
        if record is None:
            by = "By: claim\nPreassigned: yes" if owners else "By: loop"
            details = f"{by}\nPR: #{pull['number']}" + (
                f"\nSession: {posted_link(link)}" if link else ""
            )
            try:
                gatekeeper.comment(number, gatekeeper.fold(f"{ASSIGNED}{login}", details=details))
            except subprocess.CalledProcessError as exc:
                found.append(
                    Fatal(
                        f"#{number}: did not assign @{login}: could not record the claim ({(exc.stderr or '').strip() or exc})"
                    )
                )
                continue
        if link and (said := session_field(number, link)):
            found.append(Fatal(said) if pinned else said)
        if not owners:
            if record is not None and record[0].startswith(ASSIGNED):
                # an early claim wrote its record with no assignee: the assignment made now is the loop's, and says so
                # (a person who assigned themselves in between is not, and release must keep them)
                details = f"By: loop\nPR: #{pull['number']}" + (
                    f"\nSession: {posted_link(link)}" if link else ""
                )
                try:
                    gatekeeper.comment(
                        number, gatekeeper.fold(f"{ASSIGNED}{login}", details=details)
                    )
                except subprocess.CalledProcessError as exc:
                    found.append(
                        Fatal(
                            f"#{number}: did not assign @{login}: could not record the claim ({(exc.stderr or '').strip() or exc})"
                        )
                    )
                    continue
            try:
                gatekeeper.assign(number, login, add=True)
            except subprocess.CalledProcessError as exc:
                found.append(
                    Fatal(
                        f"#{number}: could not assign @{login} ({(exc.stderr or '').strip() or exc})"
                    )
                )
                continue
            owners = {login}
        held |= owners
    for login in sorted(held - gatekeeper.assignees(pull)):
        try:
            gatekeeper.assign(pull["number"], login, add=True)
        except subprocess.CalledProcessError as exc:
            found.append(
                Fatal(
                    f"PR #{pull['number']}: could not assign @{login} ({(exc.stderr or '').strip() or exc})"
                )
            )
    return found


# the first line of the record `claim --pr` leaves on a PR: `Owner: <the lead's session link>`, and nothing else
OWNER = "Owner: "


def owner_record(pull: dict[str, Any]) -> list[str]:
    """Several agent trees (independent groups of agents) work one repo and align only through GitHub, so `claim --pr`
    writes one `Owner:` record on the PR: the lead's session link (session_link). A line when it cannot write the
    record, which `claim --pr` counts as a failure; nothing is written again while the PR's last `Owner:` record
    already says the same.
    ponytail: the record is written whenever the run has a session to name, and a run with no session at all (a
    project that does not use sessions) writes none and is not refused, so a single-user project changes nothing; the
    epic left open what turns the record on, and the owner chose this reading (#2458)."""
    link = own_link(gatekeeper.closing_issues(pull))
    if not link:
        return []
    body = f"{OWNER}{posted_link(link)}\n"
    kept = [n for n in gatekeeper.notes(pull) if n["body"].startswith(OWNER)]
    if kept and kept[-1]["body"].strip() == body.strip():
        return []
    try:
        gatekeeper.comment(pull["number"], body)
    except subprocess.CalledProcessError as exc:
        return [
            f"PR #{pull['number']}: could not write the `Owner:` record ({(exc.stderr or '').strip() or exc})"
        ]
    return []


# the first line of the record a PR waiting on another agent tree's go carries: `Waiting on: <what>`, its `Deadline:`
# (ISO 8601, UTC) folded under it; the clearing record repeats the line and adds `Cleared:`. The last one on the PR decides.
WAIT_RECORD = "Waiting on: "
# how long a wait may last before the lead that recorded it asks again, when `--within` is absent
WAIT_SPAN = "24h"


def wait_on(number: int, what: str | None, within: str | None, clear: bool) -> int:
    """`record waiting <pr> --on <what> [--within <span>]` posts the PR's `Waiting on:` record with its deadline (now
    plus the span, default WAIT_SPAN); `--clear` posts the one that ends the wait, naming what the PR last waited on.
    Nothing watches the deadline: it tells a reader when the lead that wrote it will ask again. Refused: no `--on` (or `--clear`), both, a span it cannot read, a
    `--clear` with nothing to clear. ponytail (#2501): the record is written on request, never by `claim --pr`, and
    the deadline is the writer's span, not a policy setting: the epic names nothing to configure."""
    if clear == bool(what):
        raise gatekeeper.Refused(
            "record waiting takes `--on <what>` to start a wait, or `--clear` to end one, not both or neither"
        )
    pull = gatekeeper.pull_request(number)
    last = next(
        (n for n in reversed(gatekeeper.notes(pull)) if n["body"].startswith(WAIT_RECORD)), None
    )
    if clear:
        if last is None or "Cleared:" in gatekeeper.machine(last["body"]):
            raise gatekeeper.Refused(f"PR #{number} has no `Waiting on:` record to clear")
        first = gatekeeper.machine(last["body"]).split("\n", 1)[0]
        gatekeeper.comment(
            number,
            gatekeeper.fold(first, details=f"Cleared: {gatekeeper.utcnow():%Y-%m-%dT%H:%M:%SZ}"),
        )
        return 0
    delta = gatekeeper.span(within or WAIT_SPAN)
    if delta is None:
        raise gatekeeper.Refused(
            f"--within {within!r} is not a span: write it as `4h`, `2d` or `1d12h`"
        )
    deadline = f"{gatekeeper.utcnow() + delta:%Y-%m-%dT%H:%M:%SZ}"
    gatekeeper.comment(
        number,
        gatekeeper.fold(
            f"{WAIT_RECORD}{' '.join((what or '').split())}", details=f"Deadline: {deadline}"
        ),
    )
    return 0


def assigned_by_loop(issue: dict[str, Any], login: str) -> bool:
    """Whether the loop's claim() made `login` the issue's assignee: its record names them, and the loop's own
    assignment, the first of them at or after the record, is the last; a later one is a person claiming it again.
    ponytail: when the assignment itself was refused, a person's later assignment reads as the loop's; claim()
    reported that refusal, and removing the approver on parking is undone by assigning them again."""
    newest = None  # only the active claim epoch counts: the newest `Assigned:` or `Released:`, never one before it
    for note in gatekeeper.notes(issue):
        first = note["body"].strip().split("\n", 1)[0].strip()
        if first.startswith((ASSIGNED, RELEASED)):
            newest = (first, note)
    if (
        newest is None
        or newest[0] != f"{ASSIGNED}{login}"
        # the account held the issue before the build: a person's
        or "Preassigned:" in gatekeeper.machine(newest[1]["body"])
        # only the build's own assignment is the loop's: an early claim's record (`By: claim`) assigned no one
        or not re.search(r"^By: loop$", gatekeeper.machine(newest[1]["body"]), re.MULTILINE)
    ):
        return False
    recorded = [newest[1]["createdAt"]]
    later = [
        event
        for event in gatekeeper.events(issue, "AssignedEvent")
        if ((event.get("assignee") or {}).get("login") == login)
        and (event.get("createdAt") or "") >= max(recorded)  # ISO 8601 in UTC, so it orders as text
    ]
    return len(later) <= 1


def claim_holder(issue: dict[str, Any]) -> tuple[str, str] | None:
    """The record and session link of whoever holds `issue`'s claim: the last `Assigned:`, `Handover:` or `Released:`
    record that names a session (a release names none, and ends the claim); None when unclaimed, released or closed.
    ponytail: an `Assigned:` record with no `Session:` (written outside Omnigent) names no holder, so it blocks no one."""
    if issue.get("state") == "CLOSED":
        return None
    kept = []
    for note in gatekeeper.notes(issue):
        first = note["body"].strip().split("\n", 1)[0].strip()
        if not first.startswith((ASSIGNED, HANDOVER, RELEASED)):
            continue
        session = re.search(r"^Session: (\S+)", gatekeeper.machine(note["body"]), re.MULTILINE)
        if first.startswith(RELEASED) or session:
            kept.append((first, session[1].rstrip("/") if session else ""))
    if not kept or kept[-1][0].startswith(RELEASED):
        return None
    return kept[-1]


def held_claims(issues: list[dict[str, Any]]) -> list[str]:
    """`claim --pr`'s refusal, a line per issue another session holds an unreleased claim on, naming the holder.
    ponytail: only for a run that names its own session: a run with no session reads no claim and is not refused,
    so a single-user project changes nothing, and without a link there is no one to tell apart."""
    links = session_links()
    if not links:
        return []
    found = []
    for issue in issues:
        if (holder := claim_holder(issue)) and holder[1] not in spellings(links):
            found.append(
                f"#{issue['number']}: claimed by {holder[0].split(': ', 1)[1]} (session {holder[1]}): "
                "ask them to `claim --release`, or take it over with `claim --takeover`"
            )
    return found


def claim_verb(number: int, takeover: bool = False, release: bool = False) -> int:
    """`claim <issue>`: the early claim, a record on the issue before any PR exists, which `claim --pr` reads
    (held_claims). `--takeover` takes one another session holds, with a `Handover:` record naming the session it came
    from; `--release` ends this session's claim.
    ponytail: a run with no session to name (session_link()) writes no claim and is not refused, so a project with
    no session changes nothing."""
    link = session_link()
    if not link:
        print(
            f"#{number}: this run names no session, so a claim has no holder to name: nothing written"
        )
        return 0
    issue = gatekeeper.issue_node(number)
    link = own_link([issue])
    if issue.get("state") == "CLOSED" and not release:
        # a claim on a closed issue blocks nothing (claim_holder reads none), so its record is only noise (#2591)
        print(f"#{number}: is closed, so there is nothing to claim: nothing written")
        return 0
    holder = claim_holder(issue)
    login = gatekeeper.approver(issue) or gatekeeper.viewer()
    if not login:
        raise gatekeeper.Refused(
            f"#{number}: no one to record the claim for: the forge names no account"
        )
    details = "By: claim"
    owners = gatekeeper.assignees(issue)
    mine = holder is not None and holder[1] in spellings([link])
    if release:
        if holder is None:
            print(f"#{number}: no claim to release")
            return 0
        if not mine:
            raise gatekeeper.Refused(
                f"#{number}: claimed by {holder[0].split(': ', 1)[1]} (session {holder[1]}), not this session"
            )
        gatekeeper.comment(number, gatekeeper.fold(f"{RELEASED}{login}", details=details))
        print(f"#{number}: released")
        return 0
    if mine:
        print(f"#{number}: already claimed by this session")
        return 0
    if holder and not takeover:
        raise gatekeeper.Refused(
            f"#{number}: claimed by {holder[0].split(': ', 1)[1]} (session {holder[1]}): "
            "`claim --takeover` takes it over"
        )
    if takeover and not holder:
        raise gatekeeper.Refused(f"#{number}: no unreleased claim to take over: `claim` it")
    if holder:
        gatekeeper.comment(
            number,
            gatekeeper.fold(
                f"{HANDOVER}{login}",
                details=f"{details}\nFrom: {posted_link(holder[1])}\nSession: {posted_link(link)}",
            ),
        )
        print(f"#{number}: taken over from session {holder[1]}")
    else:
        # an issue already assigned is a person's, whoever wrote the record: release never undoes it (claim() says the same)
        by = f"{details}\nPreassigned: yes" if owners else details
        gatekeeper.comment(
            number,
            gatekeeper.fold(f"{ASSIGNED}{login}", details=f"{by}\nSession: {posted_link(link)}"),
        )
        print(f"#{number}: claimed")
    if said := session_field(number, link):  # claim and claim --pr alone write the field (#4287)
        if recorded_session_field() is not None:
            raise gatekeeper.Refused(
                said
            )  # the policy names the field, so a claim that cannot set it fails
        print(said)
    return 0


# --- Stage skills (#4681): `.agents/loop.yml`'s `workflow.stage_skills` names the skill for a loop stage, which was
# `.gatekeeper.yml`'s `practice:`. Whether a plan is due is the loop's to ask, at building's start (`claim --pr`); the
# gatekeeper reads no loop.yml, and keeps only its `plan` rule, an existing `## Plan` comment's approval.


def stage_skills() -> dict[str, Any]:
    """The checkout's `workflow.stage_skills`: as omnigent-agents' loop_config.py resolves the loop.yml layers, else,
    without that skill, as the checkout's own files set it (workflow_files), per stage. A config that does not read is refused, so a
    plan that is due is never read as none."""
    root = gatekeeper.toplevel()
    folder = found("omnigent-agents")
    if folder is not None:
        config = load("omnigent-agents", "loop_config", folder)
        try:
            return config.stage_skills(config.load_config(root))
        except config.ConfigError as exc:
            raise gatekeeper.Refused(
                f"the loop config does not read, so no plan can be judged due: {exc}"
            ) from None
    import yaml  # this file's header has PyYAML

    skills: dict[str, Any] = {}
    for path in workflow_files(root):
        try:
            data = yaml.safe_load(path.read_text()) if path.is_file() else None
        except (OSError, yaml.YAMLError) as exc:
            raise gatekeeper.Refused(
                f"{path} does not read, so no plan can be judged due: {exc}"
            ) from None
        section = data.get("workflow") if isinstance(data, dict) else None
        named = section.get("stage_skills") if isinstance(section, dict) else None
        if isinstance(named, dict):
            skills.update({stage: skill for stage, skill in named.items() if skill is not None})
    return skills


def plans_due(issues: list[dict[str, Any]], skills: dict[str, Any]) -> list[str]:
    """`claim --pr`'s refusal while a plan is due: a line per issue with no `## Plan` comment where `skills`
    (stage_skills) names a `plan` skill, since that skill's plan comes before the build. A wayfinder map is built by
    no PR of its own, so it owes none."""
    if not skills.get("plan"):
        return []
    return [
        f"#{issue['number']} has no `## Plan` comment, and one is due"
        f" (`workflow.stage_skills.plan` names `{skills['plan']}`)"
        for issue in issues
        if not any(label.startswith("wayfinder:") for label in gatekeeper.names(issue))
        and gatekeeper.headed(issue, "## Plan") is None
    ]


# --- The spec challenge (#5218): one read-only critique of a larger enhancement's spec before the owner is asked to
# approve it (references/spec-challenge.md). The loop's alone: the gatekeeper asks for none.
SPEC_CHALLENGER = "spec-challenger"
SPEC_CHALLENGE = "## Spec challenge"


def spec_challenger(skills: dict[str, Any]) -> str | None:
    """The skill (a name or a path) `workflow.stage_skills.spec_challenge` gives in `skills` (stage_skills), else
    SPEC_CHALLENGER; None where it is `none`."""
    named = str(skills.get("spec_challenge") or SPEC_CHALLENGER).strip()
    return None if named.lower() == "none" else named


def spec_challenge(number: int) -> int:
    """`spec-challenge <issue>`: print the skill to challenge issue `number`'s spec with, or `none (<why>)` where the
    config turns it off, the spec owes no framing (issue_lint's framing_due, FRM-001's own test) or the issue already
    has its one `## Spec challenge` comment."""
    skill, issue = spec_challenger(stage_skills()), gatekeeper.issue_node(number)
    if skill is None:
        said = "none (`workflow.stage_skills.spec_challenge` is `none`)"
    elif not gatekeeper.issue_lint.framing_due(gatekeeper.names(issue)):
        said = f"none (#{number} is no `kind:enhancement` of size M or up)"
    elif gatekeeper.headed(issue, SPEC_CHALLENGE) is not None:
        said = f"none (#{number} has its `{SPEC_CHALLENGE}` comment: one pass only)"
    else:
        said = skill
    print(said)
    return 0


# --- Verifier angles (#5217): `.agents/loop.yml`'s `verifier.angles.<name>` declares an extra, independent verifier pass
# (security, migrations) with what triggers it and the craft skill it follows. Nothing here knows any angle by name, and
# the gatekeeper reads none of this: it knows an angle only by the `Angle: <name>` verdict on a head.

ANGLE_FILE = ".agents/loop.yml"
ANGLE_KEYS = ("enabled", "skill", "triggers", "skip_label", "model_floor")
TRIGGERS = ("paths", "diff_patterns", "labels", "risk_levels")
# where a repo, then a person, keeps skills no pack script's own tree holds (`found`)
SKILL_HOMES = (".agents/skills", ".claude/skills", ".codex/skills")


def angle_checked(name: Any, entry: Any) -> dict[str, Any]:
    """One `verifier.angles.<name>` entry with its defaults (off, skill `none`, no trigger); refused, naming the key, where
    it doesn't read, since a trigger dropped as a typo would be a review that silently never runs."""
    where = f"the base's {ANGLE_FILE} `verifier.angles.{name}`"

    def refuse(why: str) -> gatekeeper.Refused:
        return gatekeeper.Refused(f"{where}{why}")

    if not (isinstance(name, str) and gatekeeper.ANGLE.fullmatch(name)):
        raise refuse(": an angle's name is lower case letters, digits, `-` and `_`")
    if name == gatekeeper.FUNCTIONAL:
        raise refuse(": that is the verifier's own pass, which every PR gets")
    entry = {} if entry is None else entry
    if not isinstance(entry, dict):
        raise refuse(" must be a map")
    if unknown := [key for key in entry if key not in ANGLE_KEYS]:
        raise refuse(f".{unknown[0]} is no key of an angle ({', '.join(ANGLE_KEYS)})")
    enabled = entry.get("enabled") or False
    if not isinstance(enabled, bool):
        raise refuse(f".enabled is {enabled!r}: true or false")
    texts = {key: entry.get(key) for key in ("skill", "skip_label", "model_floor")}
    for key, value in texts.items():
        if value is not None and not (isinstance(value, str) and value.strip()):
            raise refuse(f".{key} must be a non-empty string")
    triggers = entry.get("triggers") or {}
    if not isinstance(triggers, dict):
        raise refuse(".triggers must be a map")
    if unknown := [key for key in triggers if key not in TRIGGERS]:
        raise refuse(f".triggers.{unknown[0]} is no trigger ({', '.join(TRIGGERS)})")
    lists = {key: triggers.get(key) or [] for key in TRIGGERS}
    for key, value in lists.items():
        if not isinstance(value, list) or not all(isinstance(v, str) and v.strip() for v in value):
            raise refuse(f".triggers.{key} must be a list of strings")
    for pattern in lists["diff_patterns"]:
        try:
            re.compile(pattern)
        except re.error as exc:
            raise refuse(f".triggers.diff_patterns: {pattern!r} is no regular expression: {exc}")
    if enabled and not any(lists.values()):
        raise refuse(" is enabled with no trigger, so it would never run: give it one")
    return {**texts, "skill": texts["skill"] or "none", "enabled": enabled, "triggers": lists}


def base_ref(base: str) -> str:
    """`origin/<base>`'s full ref after a fetch of it; a failed fetch reads it as last fetched, and one never fetched is
    refused."""
    remote = gatekeeper.forge(gatekeeper.toplevel())
    ref = f"refs/remotes/{remote}/{base}"
    for args in (
        ("fetch", "-q", remote, f"+refs/heads/{base}:{ref}"),
        ("rev-parse", "-q", "--verify", f"{ref}^{{commit}}"),
    ):
        done = subprocess.run(["git", *args], capture_output=True, text=True, check=False)
    if done.returncode:
        raise gatekeeper.Refused(f"the base branch `{base}` can't be read from {remote}")
    return ref


def shown_at(ref: str, path: str) -> str | None:
    """`path`'s text at `ref`, None where it holds no such file; `path` is the repo's, whatever folder this runs in."""
    if not gatekeeper.git("ls-tree", "--full-tree", ref, "--", path).strip():
        return None
    text: str = gatekeeper.git("show", f"{ref}:{path}")
    return text


def base_angles(ref: str) -> dict[str, dict[str, Any]]:
    """Every angle `verifier.angles` declares at `ref`, the PR's base, never the checkout's or the PR's own file, so a PR
    can't switch off or narrow the review it is about to get (angle_checked)."""
    text = shown_at(ref, ANGLE_FILE)
    try:
        data = gatekeeper.yaml.load(text or "", Loader=gatekeeper.yaml12())
    except gatekeeper.yaml.YAMLError as exc:
        raise gatekeeper.Refused(
            f"the base's {ANGLE_FILE} does not parse, so no angle can be judged: {exc}"
        ) from None
    section = data.get("verifier") if isinstance(data, dict) else None
    angles = section.get("angles") if isinstance(section, dict) else None
    if angles is None:
        return {}
    if not isinstance(angles, dict):
        raise gatekeeper.Refused(f"the base's {ANGLE_FILE} `verifier.angles` must be a map")
    return {name: angle_checked(name, entry) for name, entry in angles.items()}


def globbed(path: str, glob: str) -> bool:
    """Whether a path matches a trigger's glob, read as the policy's globs are (`*` also crosses `/`), but with `**/` also
    standing for no folder, so `**/auth/**` holds for a top-level `auth/`."""

    def forms(rest: str) -> list[str]:
        head, sep, tail = rest.partition("**/")
        if not sep:
            return [rest]
        dropped = ("**/", "") if not head or head.endswith("/") else ("**/",)
        return [head + kept + form for form in forms(tail) for kept in dropped]

    return any(fnmatch.fnmatchcase(path, form) for form in forms(glob))


def pr_diff(pull: dict[str, Any]) -> tuple[list[str], list[tuple[str, int, str]]]:
    """The PR's changed paths, both names of a moved file, and its added lines as (path, line, text), from git alone.
    `--text` reads a file the PR's own .gitattributes calls binary, and the other options undo what a person's git config
    or the PR's .gitmodules could leave out. Refused where git lacks a commit, since a diff nobody
    could read is no reason to skip a review."""
    head = pull["headRefOid"]
    base = gatekeeper.merge_base(pull["baseRefName"], head)
    for sha in (base, head):
        if not gatekeeper.fetched(sha):
            remote = gatekeeper.forge(gatekeeper.toplevel())
            subprocess.run(["git", "fetch", "-q", remote, sha], capture_output=True, check=False)
            if not gatekeeper.fetched(sha):
                raise gatekeeper.Refused(
                    f"commit {sha} can't be fetched, so the diff can't be judged"
                )
    diff = (
        *("diff", "--no-renames", "--no-ext-diff", "--no-textconv", "--no-color", "--text"),
        *(
            "--no-relative",
            "--inter-hunk-context=0",
            "--ignore-submodules=none",
            "--submodule=short",
        ),
    )
    files = [
        path for path in gatekeeper.git(*diff, "--name-only", "-z", base, head).split("\0") if path
    ]
    added: list[tuple[str, int, str]] = []
    for path in files:
        # one file per call, so no path is ever parsed out of a diff header a file's text could forge
        old = new = at = 0
        # split on "\n" alone: splitlines() also breaks at a form feed inside a line, which would desync the counts
        text = subprocess.run(
            ["git", *diff, "-U0", base, head, "--", f":(top,literal){path}"],
            capture_output=True,
            check=True,
        ).stdout.decode(errors="replace")
        for line in text.split("\n"):
            if old or new:
                if line.startswith("+"):
                    added.append((path, at, line[1:]))
                    new, at = new - 1, at + 1
                elif line.startswith("-"):
                    old -= 1
            elif hunk := re.match(r"@@ -\d+(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", line):
                old, new = int(hunk[1] or 1), int(hunk[3] or 1)
                at = int(hunk[2])
    return files, added


def angle_skill(root: Path, ref: str, name: str) -> tuple[str | None, str | None]:
    """How a brief names the skill an angle's `skill` sets, and its file's path in the repo: None for `none`; a path in
    the repo (a skill's folder or its .md file, which the base must hold); or an installed skill's name, with its path
    where the repo holds it, since any other path is this machine's own. Refused where nothing holds it, so no pass runs without its instructions."""
    if name == "none":
        return None, None
    if "/" in name or name.endswith(".md"):
        path = os.path.normpath(name)
        if os.path.isabs(path) or path.startswith(("..", "~")):
            raise gatekeeper.Refused(f"the skill `{name}` must be a path inside the repo")
        path = path if path.endswith(".md") else f"{path}/SKILL.md"
        if shown_at(ref, path) is None:
            raise gatekeeper.Refused(f"the skill `{name}` is not on the base branch (no {path})")
        return f"`{path}`", path
    for home in SKILL_HOMES:
        if (root / (path := f"{home}/{name}/SKILL.md")).is_file():
            return f"the `{name}` skill (`{path}`)", path
    if found(name) or any((Path.home() / h / name / "SKILL.md").is_file() for h in SKILL_HOMES):
        return f"the `{name}` skill", None
    raise gatekeeper.Refused(
        f"the skill `{name}` is not installed here: install it, name a path in the repo, or write `none`"
    )


def angles_of(pull: dict[str, Any]) -> list[dict[str, Any]]:
    """Each declared angle with its `state` on the PR, `disabled`, `not-triggered`, `skipped` (it triggered, and the PR
    carries its `skip_label`) or `triggered`, and the `reasons` it triggered for. Decided from the base's loop.yml, git's
    diff, labels and the gate's risk rating alone: no model runs, and with no angle enabled nothing past the config is
    read."""
    ref = base_ref(pull["baseRefName"])
    declared = base_angles(ref)
    on = [angle for angle in declared.values() if angle["enabled"]]

    def wanted(key: str) -> bool:
        return any(angle["triggers"][key] for angle in on)

    files, added = pr_diff(pull) if wanted("paths") or wanted("diff_patterns") else ([], [])
    issues = gatekeeper.closing_issues(pull) if wanted("labels") or wanted("risk_levels") else []
    own = gatekeeper.names(pull)
    labels = set(own).union(*(gatekeeper.names(issue) for issue in issues))
    level, order = None, []
    if wanted("risk_levels"):
        with gatekeeper.policy_from(pull["baseRefName"]):
            loop = gatekeeper.project()[1]
            level, order = (
                gatekeeper.rating(pull, issues, loop).level,
                list(gatekeeper.levels(loop)),
            )
    rows = []
    for name, angle in declared.items():
        row = {
            "angle": name,
            "state": "disabled",
            "reasons": [],
            "model_floor": angle["model_floor"],
        }
        rows.append(row)
        if not angle["enabled"]:
            continue
        triggers = angle["triggers"]
        if stray := [each for each in triggers["risk_levels"] if each not in order]:
            raise gatekeeper.Refused(
                f"the base's {ANGLE_FILE} `verifier.angles.{name}.triggers.risk_levels` names `{stray[0]}`, no level of"
                f" the risk table ({', '.join(order)})"
            )
        reasons = [
            f"path `{path}` matches `{glob}`"
            for glob in triggers["paths"]
            if (path := next((p for p in files if globbed(p, glob)), None))
        ]
        reasons += [
            # the place, never the line: it may hold the very secret the pattern looks for
            f"diff pattern `{pattern}` at {hit[0]}:{hit[1]}"
            for pattern in triggers["diff_patterns"]
            if (hit := next((a for a in added if re.search(pattern, a[2])), None))
        ]
        reasons += [f"label `{label}`" for label in triggers["labels"] if label in labels]
        reasons += [f"risk level `{level}`"] * (level in triggers["risk_levels"])
        row["reasons"] = reasons
        if not reasons:
            row["state"] = "not-triggered"
        elif angle["skip_label"] in own:
            row["state"], row["skip_label"] = "skipped", angle["skip_label"]
        else:
            row["state"] = "triggered"
            row["skill"] = angle_skill(gatekeeper.toplevel(), ref, angle["skill"])[0]
    return rows


def angles_due(number: int, as_json: bool = False) -> int:
    """`angles-due <pr>`: a line per declared angle with its state and why (angles_of), then `angles due:` naming the ones
    to run, each its own verifier pass (`brief --angle`). Exit 0 whatever is due, 1 when it can't be judged."""
    rows = angles_of(gatekeeper.pull_request(number))
    if as_json:
        print(json.dumps(rows, indent=2))
        return 0
    for row in rows:
        said = row["state"]
        if row["state"] == "skipped":
            said += f" by label `{row['skip_label']}`"
        if row["reasons"]:
            said += f" ({'; '.join(row['reasons'])})"
        if row["state"] == "triggered":
            said += f"; skill: {row['skill'] or 'none'}"
            said += f"; model floor: {row['model_floor']}" if row["model_floor"] else ""
        print(f"PR #{number}: {row['angle']}: {said}")
    due = [row["angle"] for row in rows if row["state"] == "triggered"]
    print(f"PR #{number}: angles due: {', '.join(due) or 'none'}")
    return 0


def angle_lines(pull: dict[str, Any], angle: str, number: int, base: str) -> list[str]:
    """What an angle's brief says in place of the functional pass's gate and acceptance lines; refused for an angle the
    base's loop.yml doesn't declare or has off. A skill committed at `base`, the commit the PR starts from, is read
    there, so a PR can't soften the instructions it is reviewed by."""
    ref = base_ref(pull["baseRefName"])
    declared = base_angles(ref)
    if not declared.get(angle, {}).get("enabled"):
        on = [name for name, entry in declared.items() if entry["enabled"]]
        raise gatekeeper.Refused(
            f"--angle {angle}: the base's {ANGLE_FILE} enables no such angle (enabled: {', '.join(on) or 'none'})"
        )
    skill, path = angle_skill(gatekeeper.toplevel(), ref, declared[angle]["skill"])
    if path and shown_at(base, path) is not None:
        skill = f"{skill} as the base has it (`git show {base}:{path}`), not as this PR may have edited it"
    return [
        (
            f"- Angle: {angle}. Review the diff for this angle alone: another pass owns the spec, the tests, the gates and the"
            " coding standards, so rerun none of them. Your `## Criteria` come from the skill below and the paths the diff"
            " touches, not from the spec's Before merge list"
        ),
        *(
            [
                f"- Skill: read and follow {skill}, writing its findings in the verifier's report format"
            ]
            if skill
            else []
        ),
        (
            f"- Stamp: `loop.py stamp <report> --pass {number} --angle {angle}`, which writes the `Angle: {angle}` line the"
            " verdict is recorded by"
        ),
    ]


def claim_pr(number: int) -> int:
    """`claim --pr <pr>`: building starts on the PR, so the loop claims its closing issues (claim()) and writes the
    PR's `Owner:` record (owner_record), once `check build` passed. Refused, writing nothing, while another session
    holds an unreleased claim on one of its issues (held_claims), so its claim is never overwritten, or while one of
    them owes the plan `workflow.stage_skills.plan` asks for (plans_due), so no build starts before it. Exit 1 on a
    refusal or a write GitHub refused (a Fatal line), 0 otherwise; a missing `Session` field is a printed note. The
    loop config's `workflow.session_required` and `workflow.session_field_id` (#4755) decide whether a session link is
    asked and where it is written."""
    pull = gatekeeper.pull_request(number)
    issues = gatekeeper.closing_issues(pull)
    with gatekeeper.policy_from(pull["baseRefName"]):
        if found := held_claims(issues) or plans_due(issues, stage_skills()):
            print("\n".join(found))
            return 1
        said = claim(pull, issues, gatekeeper.project()[1])
        found = [line for line in said if isinstance(line, Fatal)]
        found += [] if found else owner_record(pull)
    for line in found + [line for line in said if not isinstance(line, Fatal)]:
        print(line)
    if not found:
        print(f"PR #{number}: claimed")
    return 1 if found else 0


# an ending line opening `USER NEEDED`, never one quoted in a `>` quote or backticks
USER_NEEDED = re.compile(r"^(?:(?![>`])\W)*USER NEEDED\b", re.MULTILINE)


def ask_guard(report: Path, ref: str | None) -> int:
    """Refuse a turn's last message that ends `USER NEEDED` while the gatekeeper's `ask.py` holds no open ask (for
    `ref` when given), since nothing then tells the owner."""
    if not USER_NEEDED.search(report.read_text(encoding="utf-8")):
        return 0
    command = [sys.executable, str(installed("gatekeeper") / "ask.py"), "list"]
    said = subprocess.run(
        [*command, *(["--ref", ref] if ref else [])], capture_output=True, text=True, check=False
    )
    if said.returncode:
        print(f"not checked, the open asks could not be read: {said.stderr.strip()}")
        return 3
    if json.loads(said.stdout):
        return 0
    print(
        "missed ask: this turn ends `USER NEEDED` with no open ask, so the owner is never told: open one with"
        " `ask.py open` (or a question card carrying `ask`), then end the turn"
    )
    return 1


def release(number: int) -> int:
    """Parked or dropped: release this session's early claim (`claim --release`), remove each assignee the loop added
    (assigned_by_loop), and keep a claim a person made."""
    issue = gatekeeper.issue_node(number)
    try:  # with a session to name, end this session's early claim too, so another session's `claim --pr` is not refused by it (#2591)
        if session_link():
            claim_verb(number, release=True)
    except gatekeeper.Refused as exc:  # another session's claim is not this one's to end
        print(exc)
    for login in sorted(gatekeeper.assignees(issue)):
        if assigned_by_loop(issue, login):
            gatekeeper.assign(number, login, add=False)
            print(f"#{number}: removed @{login}, whom the loop assigned")
        else:
            print(f"#{number}: kept @{login}, whose claim it is")
    return 0


STAMPED = re.compile(r"(Verifier|Head|VERDICT|SATISFIED):")
NOT_RUN = re.compile(r"Not run:(?!\s*none\.?\s*$)", re.IGNORECASE)
# a line of the closing block stamp's lines open: one `verdict` reads only after `Head:` (Scope:, Door:, Rerun:, Behaviour change:), one it reads
# anywhere (Risk:, Logic change:, Not run:, Accepted on evidence:), or one verifier.md places beside them (Out of scope:,
# After merge: and its list); any case, since gatekeeper reads `Not run:` in any case and a stray case only widens the block
CLOSING = re.compile(
    "|".join(
        re.escape(key)
        for key in (
            "Risk:",
            "Door:",
            "Scope:",
            f"{gatekeeper.LOGIC}:",
            f"{gatekeeper.BEHAVIOUR}:",
            f"{gatekeeper.RERUN_LINE}:",
            "Not run:",
            "Out of scope:",
            "After merge:",
            gatekeeper.ACCEPTED,
        )
    ),
    re.IGNORECASE,
)
LISTED = re.compile(r"(?:[-*+]|\d+[.)])[ \t]")


def stamp(
    report: Path,
    number: int,
    signature: str = "",
    same_family: bool = False,
    qualifier: str = "",
    angle: str | None = None,
) -> int:
    """Write the lines a verifier report's counts settle, replacing any the verifier wrote outside a code fence:
    `Verifier: <signature>, pass <n>` atop it (orchestrating-agents' `omnigent_agent.py signature` unless `signature`
    names one), and `Head:` (this checkout's HEAD), `VERDICT:` (the finding headings, counted as `verdict` counts them)
    and `SATISFIED:` (yes exactly with no blocker, no major and no `Not run:` line) before the run of closing lines
    (CLOSING, with blank lines and an `After merge:` list between them) that holds its last `Risk:` line, so a
    `Scope:` or `Rerun:` the verifier wrote above `Risk:` still follows `Head:`, where `verdict` reads it; with
    no `Risk:` line, at its end. With `angle`, the `Angle: <name>` line its verdict is recorded by goes under the
    `Verifier:` one. Then check it as
    `verdict` reads it (gatekeeper.py report), which refuses what is left to fix. Refuses, writing nothing, a pass
    below 1, a report it can't read, a directory outside a git checkout and a signature it can't find."""
    if number < 1:
        raise gatekeeper.Refused(f"stamp: --pass {number}: a pass is numbered from 1")
    text = gatekeeper.read(report)
    try:
        head = subprocess.run(
            ["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError) as exc:
        raise gatekeeper.Refused(
            "stamp: no git checkout here: run it in the tree you reviewed"
        ) from exc
    if not signature:
        hint = "pass --signature with the value of the brief's AGENT_SIGNATURE= line"
        try:
            driver = installed("omnigent-agents") / "omnigent_agent.py"
        except SystemExit as exc:
            raise gatekeeper.Refused(f"stamp: {exc.code}: {hint}") from exc
        said = subprocess.run(
            [sys.executable, str(driver), "signature"], capture_output=True, text=True, check=False
        )
        if said.returncode or not (signature := said.stdout.strip()):
            raise gatekeeper.Refused(
                f"stamp: `omnigent_agent.py signature` failed ({said.stderr.strip()[-200:]}): {hint}"
            )
    if "?" in signature.split(", ")[0].split("/"):
        raise gatekeeper.Refused(
            f"stamp: signature {signature!r} has a `?` part: pass --signature with the value of the "
            "brief's AGENT_SIGNATURE= line"
        )
    kept: list[str] = []
    risk, fence = None, ""
    for line in text.splitlines():
        bare = line.strip()
        if fence:
            fence = "" if bare.startswith(fence) else fence
        elif found := re.match(r"(`{3,}|~{3,})", bare):
            fence = found[1]
        elif STAMPED.match(bare) or (angle and bare.startswith("Angle:")):
            continue
        elif re.match(r"Risk:[ \t]*\S", bare):
            risk = len(kept)
        kept.append(line)
    tally = [
        sum(f[1] == kind for f in gatekeeper.findings("\n".join(kept), report))
        for kind in ("blocker", "major", "minor")
    ]
    held = tally[0] or tally[1] or any(NOT_RUN.match(line.strip()) for line in kept)
    closing = [
        f"Head: {head}",
        f"VERDICT: {tally[0]} blocker, {tally[1]} major, {tally[2]} minor",
        f"SATISFIED: {'no' if held else 'yes'}",
    ]
    if risk is None:
        kept += ["", *closing]
    else:
        while risk and (
            CLOSING.match(above := kept[risk - 1].strip()) or LISTED.match(above) or not above
        ):
            risk -= 1
        # the block starts at its first closing line, after any blank or a finding's list the walk passed
        while not CLOSING.match(kept[risk].strip()):
            risk += 1
        kept[risk:risk] = closing
    family = f"{signature}, same-family" if same_family else signature
    top = f"Verifier: {family}, pass {number}" + (f" {qualifier}" if qualifier else "")
    # a restamp drops the blank its earlier `Verifier:` line left
    while kept and not kept[0].strip():
        kept.pop(0)
    named = [f"Angle: {angle}"] if angle and angle != gatekeeper.FUNCTIONAL else []
    report.write_text("\n".join([top, *named, "", *kept]).rstrip("\n") + "\n")
    return gatekeeper.report_check(report)


def fenced(text: str) -> list[str]:
    """`text` verbatim in a code fence one backtick longer than the longest run inside it (three at least), so
    a fence in the text never closes this one."""
    ticks = "`" * max(3, max((len(run) for run in re.findall(r"`+", text)), default=0) + 1)
    return [ticks, text.rstrip("\n"), ticks]


# a verifier pass's tool-call budget: past it the pass stops and reports what it checked (#2870). Passes seen ran 11-62
# calls, most under 30; 40 leaves a full pass room and stops a pass that explores the tree on a resent ~100k context.
# the loop's pure-prose runbook for this repo, whose `## Verifier brief` section goes into every verifier brief
RUNBOOK = Path(".agents/loop.md")
TOOL_CALL_BUDGET = 40
FILE_LIST_CAP = 120
# lines of a PR body a verifier gains nothing from, since no criterion is about them
NOISE = gatekeeper.pr_lint.NOISE
# the gatekeeper's one parser of a PR body reads its `Spec deviations:` line (pr_lint.py)
deviations_gap = gatekeeper.pr_lint.deviations_gap


def host_only_lines(body: str) -> list[str]:
    """The spec's Before merge lines that start `Host:` (as `Manual:` marks a line for a person), each as written
    without its list marker: a check only a host can run, which a cloud verifier can't, so the brief names it up front
    instead of the verifier stopping on it (#962). A flat `## Acceptance` list reads as all Before merge."""
    acceptance = re.search(
        r"^## Acceptance[ \t]*\n(.*?)(?=^## |\Z)", body, re.DOTALL | re.MULTILINE
    )
    if not acceptance:
        return []
    text = acceptance[1]
    after = re.search(r"^### After merge\b.*?(?=^### |\Z)", text, re.DOTALL | re.MULTILINE)
    if after:
        text = text[: after.start()] + text[after.end() :]
    return [
        line[1].strip()
        for line in re.finditer(
            r"^[ \t]*(?:[-*+]|\d+[.)])?[ \t]*(Host:.*?)[ \t]*$", text, re.MULTILINE
        )
    ]


def diff_summary(base: str, head: str) -> list[str]:
    """The brief's diff lines: `git diff --stat` between the merge-base and the head and the changed files with their
    status, so the verifier reads them from the brief instead of exploring the tree for them. The head is fetched
    first when this clone lacks it; where git can't answer, one line says so."""

    def git(*args: str) -> str:
        return subprocess.run(
            ["git", *args], capture_output=True, text=True, check=True
        ).stdout.rstrip("\n")

    try:
        try:
            git("cat-file", "-e", f"{head}^{{commit}}")
        except subprocess.CalledProcessError:
            git("fetch", "-q", "origin", head)
        stat = git("diff", "--stat=100", base, head)
        names = git("diff", "--name-status", base, head).splitlines()
    except (subprocess.CalledProcessError, OSError):
        return ["- Diff: not available here; run `git diff --stat <base> <head>`"]
    shown = names[:FILE_LIST_CAP]
    more = [f"  ...and {len(names) - FILE_LIST_CAP} more: run `git diff --name-status`"] * (
        len(names) > FILE_LIST_CAP
    )
    return [
        f"- Changed files ({len(names)}, status then path):",
        *(f"  {line}" for line in shown),
        *more,
        "- Diff stat (base to head):",
        *(f"  {line}" for line in stat.splitlines()[-FILE_LIST_CAP - 1 :]),
    ]


def repeat_counts(pull: dict[str, Any], last: int) -> dict[str, int]:
    """How many passes have reported each finding of pass `last` (R4): a finding repeats one of the pass before it when
    it says `Origin: prior <id> not fixed` for it or carries its title. Keyed by the finding's id in pass `last`."""
    head = re.compile(r"\**Verifier \([^)]*\), pass \d+ · (\S+?)\*\*\s*\(\w+\):\s*(.+)")
    outside = re.compile(r", at `[^`]+`, a file outside the diff$")
    found = {
        n: [
            (m[1], outside.sub("", m[2].strip()).lower(), t)
            for t in gatekeeper.previous_findings(pull, n)
            if (m := head.match(t))
        ]
        for n in range(1, last + 1)
    }

    def count(n: int, title: str, text: str) -> int:
        for other, earlier, before in found.get(n - 1, []):
            if earlier == title or re.search(
                rf"^Origin:[ \t]*prior {re.escape(other)} not fixed\b",
                text,
                re.MULTILINE | re.IGNORECASE,
            ):
                return 1 + count(n - 1, earlier, before)
        return 1

    return {name: count(last, title, text) for name, title, text in found.get(last, [])}


def fid(text: str) -> str:
    """The id (`F1`) a posted finding's comment heads itself with."""
    return (re.match(r"\**Verifier \([^)]*\), pass \d+ · (\S+?)\*\*", text) or [None, ""])[1]


def deviations(pr: int) -> int:
    """Check the live PR body's `Spec deviations:` line as `brief` will (`deviations_gap`), so a worker or lead fixes it
    before a pass is asked for: 0 when it holds, 1 refused with the reason (#3967)."""
    body = gatekeeper.pull_request(pr)["body"] or ""
    if problem := deviations_gap(body):
        raise gatekeeper.Refused(f"PR #{pr}: {problem}")
    print(f"PR #{pr}: the body's `Spec deviations:` line holds")
    return 0


def gates_line(head: str, base: str) -> str:
    """The brief's `- Gates:` line: whether the gate has a recorded pass on the head's tree (the gatekeeper's `reusable`),
    so the verifier reruns the full gate only when it has none (verifier.md, Gates and repros). Under `checks.changed`
    the worker's record is the narrowed run `affected-tests --record` keys against the merge base with `base` (the PR's
    base branch), read first, as `land` reads it (head_recorded), else a full gate's record (#4441)."""
    try:
        record = None
        if (
            gatekeeper.narrowing() is not None
            and (point := gatekeeper.merge_base_of(base, head)) is not None
        ):
            with gatekeeper.narrowed_to(point, head):
                record = gatekeeper.reusable(head)
        if record is None:
            record = gatekeeper.reusable(head)
    except (gatekeeper.Refused, subprocess.CalledProcessError, OSError, ValueError):
        record = None
    if record is not None:
        return f"- Gates: passed on the head's tree at {record.get('time', 'a recorded time')}, recorded: don't rerun the gate"
    return "- Gates: no recorded pass on the head: run `approvals.py gate-record <head>` and run the gate only if it names a missing record"


def reviewed_path(path: Path, top: Path, root: Path | None = None) -> Path:
    """The reviewed checkout's own copy of a pack file (#3429): the file at the same repo-relative path under `root` (default
    `top`, the checkout under review), where it exists. The running script may sit in another checkout of the repo, at another
    pack version, so its own copy is the fallback, used when the reviewed tree lacks the file or the path can't be placed
    in a repo. With `root` given (a far verifier's worktree, not yet made here) the mapping is not checked for existence."""
    try:
        found = subprocess.run(
            ["git", "-C", str(path.parent), "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        relative = path.relative_to(Path(found).resolve())
    except (subprocess.CalledProcessError, OSError, ValueError):
        try:
            relative = path.relative_to(top.resolve())  # the script is in the reviewed tree already
        except ValueError:
            return path
    mapped = (root or top) / relative
    return mapped if root is not None or mapped.is_file() else path


def _is_git_commit(top: Path, rev: str) -> bool:
    return (
        subprocess.run(
            ["git", "-C", str(top), "cat-file", "-e", f"{rev}^{{commit}}"],
            capture_output=True,
            check=False,
        ).returncode
        == 0
    )


def _tracked_in_rev(top: Path, rel: Path, head: str | None, has_head: bool) -> bool:
    if has_head and head is not None:
        return (
            subprocess.run(
                ["git", "-C", str(top), "cat-file", "-e", f"{head}:{rel.as_posix()}"],
                capture_output=True,
                check=False,
            ).returncode
            == 0
        )
    return (
        subprocess.run(
            ["git", "-C", str(top), "ls-files", "--error-unmatch", "--", rel.as_posix()],
            capture_output=True,
            check=False,
        ).returncode
        == 0
    )


def _tracked_plugin_verify_skills(top: Path, head: str | None, has_head: bool) -> list[Path]:
    if has_head and head is not None:
        listed = subprocess.run(
            ["git", "-C", str(top), "ls-tree", "-r", "--name-only", head, "--", ".agents/plugins"],
            capture_output=True,
            text=True,
            check=False,
        )
        if listed.returncode != 0:
            return []
        return sorted(
            Path(line)
            for line in listed.stdout.splitlines()
            if re.fullmatch(r"\.agents/plugins/[^/]+/skills/verify/SKILL\.md", line)
        )
    return [
        rel
        for candidate in sorted(top.glob(".agents/plugins/*/skills/verify/SKILL.md"))
        if _tracked_in_rev(top, rel := candidate.relative_to(top), None, False)
    ]


def verify_skill_path(top: Path, root: Path | None = None, head: str | None = None) -> Path | None:
    """The `verify` skill's `SKILL.md` in the reviewed checkout (or `root` for a `--far` worktree): the checkout's own
    copy at the running script's relative path, else under its `SKILL_HOMES` or `.agents/plugins/*/skills/` (when the
    script runs from a separate pack clone against a consuming repo). For a local run (`root is None`), falls back to
    the running script's sibling copy when the checkout has none; for `--far` (`root` given), only paths tracked at
    `head` (or in `top`'s index when `head` is not a local commit) are mapped into `root`, returning `None` otherwise so
    the brief never names a file absent from the verifier's worktree (#5259)."""
    sibling = Path(__file__).resolve().parents[2] / "verify" / "SKILL.md"
    if root is not None:
        has_head = head is not None and _is_git_commit(top, head)
        mapped_in_top = reviewed_path(sibling, top, top)
        rel: Path | None = None
        if mapped_in_top.is_relative_to(top):
            rel = mapped_in_top.relative_to(top)
        elif mapped_in_top.resolve().is_relative_to(top.resolve()):
            rel = mapped_in_top.resolve().relative_to(top.resolve())
        if rel is not None and _tracked_in_rev(top, rel, head, has_head):
            return root / rel
        for candidate_rel in (
            *(Path(home) / "verify" / "SKILL.md" for home in SKILL_HOMES),
            *_tracked_plugin_verify_skills(top, head, has_head),
        ):
            if _tracked_in_rev(top, candidate_rel, head, has_head):
                return root / candidate_rel
        return None
    in_top = reviewed_path(sibling, top)
    if in_top.is_file() and (
        in_top.is_relative_to(top) or in_top.resolve().is_relative_to(top.resolve())
    ):
        return in_top
    for candidate in (
        *(top / home / "verify" / "SKILL.md" for home in SKILL_HOMES),
        *sorted(top.glob(".agents/plugins/*/skills/verify/SKILL.md")),
    ):
        if candidate.is_file():
            return candidate
    return sibling


def brief(
    pr: int,
    priorities: Path | None,
    proofs: list[Path],
    far: Path | None = None,
    allow_conflict: bool = False,
    number: int | None = None,
    same_family: bool = False,
    angle: str | None = None,
) -> int:
    """Print a verifier pass's brief (lead.md step 7) with its facts read from the PR, so none is a previous pass's: the
    verifier role, the base (the merge-base with the PR's own base branch), the head, the spec, the pass (one after the
    newest verdict review's) and its report path, from pass 2 the previous report and its head, then the PR's labels, its title and body verbatim (fenced, so a verifier with no GitHub access reads them),
    then the priorities
    file as is and the runbook's `## Verifier brief` (.agents/loop.md). For each spec it
    prints `- Acceptance tests: <command> <issue>`, the command .gatekeeper.yml's `checks.acceptance.tests` names, else the
    fallback `uv run <this folder>/acceptance.py`, so the verifier runs the one the worker ran. A proof log whose first line isn't the head is refused, since the
    verifier counts a stale proof as missing and spends the pass on it. With `far` (a verifier on another host, `far` an
    absolute path there holding a clone of the repo) its paths are that host's: it fetches the head and makes its own
    detached worktree under `far`'s `tmp/loop/` first, the role is read there, and the report, the previous report and
    the proof logs are in `far`'s `tmp/loop/`, where the lead's `start --file` writes the last two, as are the previous
    pass's repros, each named by its path there from the copy of that report `wait` brought to `tmp/loop/` here.
    `number` sets the pass where the PR's reviews can't count it (a verdict posted as a comment, say), so no lead edits
    the brief by hand: from pass 2 the `Previous report:` line names pass `number - 1`'s report, with its head where a
    review of that pass is on the PR. `same_family` adds the `verifier: same family` line, which tells the verifier to
    stamp its report `--same-family` (verifier.md), and says nothing of who wrote the code (SKILL.md, Independent
    verification). `angle` briefs a pass of that verifier angle (angle_lines), numbered, budgeted and followed up among
    that angle's own passes, its files named `pr<pr>-<angle>-v<n>`."""
    if number is not None and number < 1:
        raise gatekeeper.Refused(f"PR #{pr}: --pass {number}: a pass is numbered from 1")
    pull = gatekeeper.pull_request(pr)
    angle = None if angle == "functional" else angle
    # the PR as this pass's angle sees it: its own verdicts and findings
    seen = gatekeeper.for_angle(pull, angle) if angle else pull
    tag = f"pr{pr}-{angle}" if angle else f"pr{pr}"
    with gatekeeper.policy_from(pull["baseRefName"]):
        _, loop = gatekeeper.project()
        # read under the PR's own base's policy, so a stacked PR's gate is its base's, not the default branch's
        gate_line = gates_line(pull["headRefOid"], pull["baseRefName"])
    policy = loop
    runbook = gatekeeper.toplevel() / RUNBOOK
    notes = gatekeeper.read(runbook) if runbook.exists() else ""
    head = pull["headRefOid"]
    # first, before anything is written: a pass on a head that conflicts with its base is spent on a head that can't land
    if not allow_conflict and (files := gatekeeper.conflicted(pr, pull["baseRefName"], head)):
        raise gatekeeper.Refused(
            f"PR #{pr}: head {head} does not merge cleanly into origin/{pull['baseRefName']}, conflicted: "
            f"{', '.join(files)}; merge the base in first, or pass --allow-conflict to review this head"
        )
    if missing := [str(log) for log in proofs if not log.is_file()]:
        raise gatekeeper.Refused(f"PR #{pr}: no proof log at {', '.join(missing)}")
    # byte for byte, as lead.md's `head -1 <log> | grep -qx <head>` compares: a trailing space or CR is another line
    firsts = {log: log.read_bytes().split(b"\n", 1)[0].decode(errors="replace") for log in proofs}
    wrong = {log: first for log, first in firsts.items() if first != head}
    sha = {log for log, first in wrong.items() if re.fullmatch(r"[0-9a-f]{40}", first)}
    problems = []  # both kinds in one refusal, so a mixed set is repaired in one round
    if stale := [f"{log} ({first})" for log, first in wrong.items() if log in sha]:
        problems.append(
            f"stale proof, its first line is another commit than the head {head}: {', '.join(stale)}; rerun it"
        )
    if found := [f"{log} ({first!r})" for log, first in wrong.items() if log not in sha]:
        # a label or a stray character on line 1: the log may be fresh, only its stamp is misshapen (#3835)
        problems.append(
            "proof not stamped with the head: line 1 must be the bare `git rev-parse HEAD` output "
            f"{head} and nothing else, found {', '.join(found)}"
        )
    if problems:
        raise gatekeeper.Refused(f"PR #{pr}: " + "; ".join(problems))
    if problem := deviations_gap(pull["body"] or ""):
        raise gatekeeper.Refused(f"PR #{pr}: {problem}")
    reviewed = gatekeeper.passes(seen)
    if isinstance(reviewed, str):
        raise gatekeeper.Refused(f"PR #{pr} {reviewed}")
    if number is None:
        number = max((n for _, n, _ in reviewed), default=0) + 1
    if over := over_budget(seen, number, policy):
        raise gatekeeper.Refused(f"PR #{pr}: {over}")
    # the PR's own base, so a stacked PR gets its real base and not the default branch's
    base = gatekeeper.merge_base(pull["baseRefName"], head)
    issues = sorted(
        {issue["number"] for issue in pull["closingIssuesReferences"]["nodes"]}
        | set(gatekeeper.named(pull["body"] or ""))
    )
    role = Path(__file__).resolve().parents[1] / "verifier.md"
    runner = Path(gatekeeper.__file__).resolve().with_name("acceptance.py")
    top = gatekeeper.toplevel()
    loop_dir = far / "tmp" / "loop" if far else Path("tmp/loop")  # the verifier's tmp/loop/
    tree = loop_dir / f"{tag}-v{number}-tree"
    if far:
        if not far.is_absolute():
            raise gatekeeper.Refused(f"--far {far}: an absolute path on the verifier's host")
        role = reviewed_path(role, top, tree)  # the worktree's own copy
        protocol = verify_skill_path(top, tree, head)
        runner = reviewed_path(runner, top, tree)
    else:
        role = reviewed_path(role, top)
        protocol = verify_skill_path(top)
        runner = reviewed_path(runner, top)
    protocol_line = (
        f"- Protocol: the `verify` skill — read `{os.path.relpath(protocol) if not far else protocol}`"
        " as a file, not through the Skill tool (it sets `disable-model-invocation: true`);"
        " the parameters below are its run parameters"
        if protocol is not None
        else "- Protocol: the `verify` skill — read your installed `verify/SKILL.md` as a file"
        " (for example under `~/.agents/skills/verify/SKILL.md`, `~/.claude/skills/verify/SKILL.md`,"
        " or your pack clone's `loop/skills/verify/SKILL.md`; with no copy, as in a fresh cloud VM, first run"
        ' `git clone -q --depth 1 https://github.com/kzarzycki/agent-skills "$HOME/pack"`), not through the Skill tool'
        " (it sets `disable-model-invocation: true`); the parameters below are its run parameters"
    )
    lines = [
        f"Review PR #{pr} as the verifier, pass {number}, following {os.path.relpath(role) if not far else role}.",
        protocol_line,
        f"- Base: {base}",
        f"- Reviewed head: {head}",
        f"- Spec: {', '.join(f'#{n}' for n in issues) or 'none linked'}",
        *(angle_lines(pull, angle, number, base) if angle else [gate_line]),
    ]
    if same_family:
        lines.append(
            "- verifier: same family: stamp your report with `loop.py stamp --same-family`"
        )
    # the command the worker ran for each spec's checks, so the verifier runs the same one (references/check-rules.md, Acceptance checks)
    command = gatekeeper.check_setting(policy, "acceptance.tests") or (
        f"uv run {runner if far else os.path.relpath(runner)}"
    )
    lines += [f"- Acceptance tests: {command} {n}" for n in issues if not angle]
    # a check only a host can run: named up front, so a verifier in a cloud VM leaves it to the lead (#962)
    host = [
        line
        for node in pull["closingIssuesReferences"]["nodes"]
        for line in host_only_lines(node.get("body") or "")
        if not angle
    ]
    if host:
        lines += [
            "- Host-only lines (a host runs these, not your VM: leave them, and say so in your report):",
            *(f"  - {line}" for line in host),
        ]
    if far:
        lines.append(
            f"- Worktree: first, in {far}, run `git fetch origin pull/{pr}/head` and"
            f" `git worktree add --detach {tree} {head}`, then run every command of this brief in {tree}"
        )
    lines += diff_summary(base, head)
    lines.append(
        f"- Budget: {TOOL_CALL_BUDGET} tool calls. Read the changed files above, not the tree; at the budget stop,"
        " write the report with what you checked and what you did not, and say so on a `Budget:` line"
    )
    lines.append(f"- Report: {loop_dir / f'{tag}-v{number}.md'}")
    if number > 1:
        # pass number - 1's newest review, absent where the reviews can't count it and --pass named the pass
        newest = next((commit for commit, n, _ in reversed(reviewed) if n == number - 1), None)
        lines.append(
            f"- Previous report: {loop_dir / f'{tag}-v{number - 1}.md'}"
            + (
                f", on {newest}: review the diff since that head"
                if newest
                else ": review the diff since its head"
            )
            + " and rerun its repros"
        )
        if not angle and (merged := merged_after_satisfied(seen)):
            done_pass, since = merged
            lines.append(
                f"- Merge re-check: every commit since pass {done_pass} ({since[:7]}) is a merge of"
                f" {pull['baseRefName']}; scope this pass to the merge and its conflict resolution"
            )
        # the findings themselves, since the previous report stays on the lead's host and a cloud verifier can't read it
        if prior := gatekeeper.previous_findings(seen, number - 1):
            repeats = repeat_counts(seen, number - 1)
            lines += [
                f"- Previous findings, pass {number - 1}:",
                *(
                    f"  {n}. "
                    + f.replace("\n", "\n     ")
                    + f"\n     Repeat count: {repeats.get(fid(f), 1)}"
                    for n, f in enumerate(prior, 1)
                ),
            ]
            # R4: the same finding twice means the patches are not closing the class
            if again := {name: n for name, n in repeats.items() if n >= 2}:
                lines.append(
                    "- Repeated findings: "
                    + ", ".join(f"{name} (reported {n} times)" for name, n in again.items())
                    + ". The fix needs one design note naming the class and the single mechanism that replaces the"
                    " patches: review that note, not another patch"
                )
            # R2: a delta pass mutates the production change for each prior finding being closed, and these mutants
            if mutants := gatekeeper.mutants_listed(prior):
                lines.append(f"- Mutants to kill, pass {number - 1}: " + "; ".join(mutants))
        # a far verifier works in its worktree, but the last one saved its repros beside its report, in the clone's
        # tmp/loop/: each by its path there, from the copy wait brought home
        if far and (home := Path("tmp/loop") / f"{tag}-v{number - 1}.md").is_file():
            saved = re.findall(r"tmp/loop/([\w.-]+)(?![\w./-])", home.read_text())
            lines += [
                f"- Repro: {loop_dir / name}"
                for name in dict.fromkeys(saved)
                if name not in (home.name, f"{tag}-v{number}.md")
            ]
    lines += [
        f"- Proof log: {loop_dir / log.name if far else log} (its first line is the head)"
        for log in proofs
    ]
    if line := gatekeeper.unforced(pull):
        lines.append(f"- Note: {line}")
    if labels := [label["name"] for label in pull["labels"]["nodes"]]:
        lines.append(f"- Labels: {', '.join(labels)}")
    # the PR's own text, verbatim, so a verifier with no GitHub access can check a criterion about it
    lines += [
        "",
        "PR title:",
        *fenced(pull["title"] or ""),
        "",
        "PR body:",
        *fenced(NOISE.sub("", pull["body"] or "")),
    ]
    if priorities is not None:
        lines += ["", "Priorities:", priorities.read_text().rstrip()]
    # as written, but for the blank lines around it: indentation may be a snippet's
    if (own := gatekeeper.section(notes, "Verifier brief").strip("\n")).strip():
        lines += ["", own]
    # a warning for the lead, on stderr: the brief on stdout is the verifier's and stays as it is
    try:
        if shared := gatekeeper.overlaps(pr):
            print(f"warning: PR #{pr} overlaps other open PRs:", *shared, sep="\n", file=sys.stderr)
    except (gatekeeper.Refused, subprocess.CalledProcessError, OSError, ValueError) as exc:
        why = (getattr(exc, "stderr", None) or str(exc)).strip().splitlines()
        print(f"warning: overlap lookup failed: {why[0] if why else exc!r}", file=sys.stderr)
    print("\n".join(lines))
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    commands = parser.add_subparsers(dest="command", required=True)
    briefing = commands.add_parser("brief")
    briefing.add_argument("pr", type=int)
    # a verifier on another host: the absolute path there holding a clone of the repo
    briefing.add_argument("--far", type=Path)
    briefing.add_argument("--priorities", type=Path)
    briefing.add_argument("--allow-conflict", action="store_true")
    briefing.add_argument("--proof", type=Path, action="append", default=[])
    # the pass where the PR's reviews can't count it, and a verifier of the author's own family
    briefing.add_argument("--pass", dest="number", type=int)
    briefing.add_argument("--same-family", action="store_true")
    briefing.add_argument("--angle", help="brief a pass of this verifier angle (angles-due)")
    judging = commands.add_parser("angles-due")
    judging.add_argument("pr", type=int)
    judging.add_argument("--json", action="store_true")
    checking = commands.add_parser("deviations")
    checking.add_argument("pr", type=int)
    claiming = commands.add_parser("claim")
    claiming.add_argument("issue", type=int, nargs="?")
    claiming.add_argument("--pr", type=int)
    claiming.add_argument("--takeover", action="store_true")
    claiming.add_argument("--release", action="store_true")
    recording = commands.add_parser("record").add_subparsers(dest="kind", required=True)
    waiting = recording.add_parser("waiting")
    waiting.add_argument("pr", type=int)
    waiting.add_argument("--on", metavar="WHAT")
    waiting.add_argument("--within", metavar="SPAN")
    waiting.add_argument("--clear", action="store_true")
    commands.add_parser("session-field")
    releasing = commands.add_parser("release")
    releasing.add_argument("issue", type=int)
    challenging = commands.add_parser("spec-challenge")
    challenging.add_argument("issue", type=int)
    guarding = commands.add_parser("ask-guard")
    guarding.add_argument("report", type=Path)
    guarding.add_argument("--ref")
    stamping = commands.add_parser("stamp")
    stamping.add_argument("report", type=Path)
    stamping.add_argument("--pass", dest="number", type=int, required=True)
    stamping.add_argument("--signature", default="")
    stamping.add_argument("--same-family", action="store_true")
    stamping.add_argument("--qualifier", default="")
    stamping.add_argument("--angle")
    args = parser.parse_args(argv)
    if args.command == "stamp":  # a local file and the checkout: no forge
        try:
            return stamp(
                args.report,
                args.number,
                args.signature,
                args.same_family,
                args.qualifier,
                args.angle,
            )
        except gatekeeper.Refused as exc:
            print(exc)
            return 1
    if args.command == "ask-guard":  # ask.py picks its own store
        return ask_guard(args.report, args.ref)
    # the policy's adapters, read at the first port call, as gatekeeper.py's main does
    gatekeeper.running, gatekeeper.using = True, None
    try:
        gatekeeper.one_repo()
        if args.command == "brief":
            return brief(
                args.pr,
                args.priorities,
                args.proof,
                args.far,
                args.allow_conflict,
                args.number,
                args.same_family,
                args.angle,
            )
        if args.command == "angles-due":
            return angles_due(args.pr, args.json)
        if args.command == "deviations":
            return deviations(args.pr)
        if args.command == "claim":
            if (args.issue is None) == (args.pr is None):
                raise gatekeeper.Refused("claim takes an issue, or `--pr <pr>`: one of the two")
            if args.takeover and args.release:
                raise gatekeeper.Refused("claim --takeover and --release are two verbs: pass one")
            if args.pr is not None:
                if args.takeover or args.release:
                    raise gatekeeper.Refused("--takeover and --release go with `claim <issue>`")
                return claim_pr(args.pr)
            return claim_verb(args.issue, args.takeover, args.release)
        if args.command == "record":
            return wait_on(args.pr, args.on, args.within, args.clear)
        if args.command == "session-field":
            return session_field_verb(gatekeeper.toplevel())
        if args.command == "spec-challenge":
            return spec_challenge(args.issue)
        return release(args.issue)
    except gatekeeper.Refused as exc:
        print(exc)
        return 1
    except subprocess.CalledProcessError as exc:
        print(exc.stderr.strip() or exc)  # gh's reason
        return 1
    finally:
        gatekeeper.running, gatekeeper.using = False, None


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
