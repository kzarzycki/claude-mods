"""issue_lint.py: the deterministic linter of an issue or its spec, and the seam a Stage 2 agentic spec verifier reads.

Pure stdlib (Python 3.9+), reaching no tracker: it reads a title, a body, labels and comment bodies as text, so the
gatekeeper's `lint-issue` verb and any tracker's adapter import it alike. It imports only its sibling `lint_core.py`,
loaded by path: what it shares with pr_lint.py (headings, findings, the sticky comment, the policy modes).

Two stages: `intent` (hygiene, a title and a body, labels) and `spec` (the size-tiered canonical spec); `auto` reads
`spec` when the item carries `approved:spec` or a `size:*` label, has a `## Spec` comment, or its text has an
`Acceptance` or `Before merge` heading. `lint()` returns a Result; `payload()` its JSON for the Stage 2 verifier. The
rules, by id:

    HYG-001  the text names a term of the deny list (LOOP_DENY_LIST; a chat link is let through)
    HYG-002  public_repo_hygiene: a local user path or a private hostname or address outside a fenced block
    HYG-003  unedited placeholder text (a TODO, TBD or <...> line), or a required section left empty
    LBL-001  with the tracker's labels: exactly one known kind:* and at least one known area:* (warning in intent)
    LBL-002  spec: exactly one size:* label; size:XL only on an epic
    LBL-003  creating: approved:spec is an owner's approval, never set at creation
    INT-001  a title of at least 10 characters
    INT-002  a body saying something
    INT-003  (warning) an imperative title: its clause after an optional `<area>:` and `Exx-yy ·` opens with a verb
             of IMPERATIVES; a `Flaky:` or `Nightly red` title is exempt
    SPEC-001 the canonical headings of the spec's size (Problem, Solution, Acceptance with Before and After merge,
             Out of Scope; size:M and size:L also Implementation Decisions and Testing Decisions)
    SPEC-002 every Before merge bullet ends with its check, or is Manual: with its Evidence:
    SPEC-003 After merge says none or lists what happens after merge
    SPEC-004 with a signoff policy: a Sign-off: owner or Sign-off: none line
    SPEC-005 a body opening with a Part of #<n> (row <name>) line writes it as the gatekeeper's ROW reads it
    FRM-001  kind:enhancement of size:M, L or XL: a Framing section with its Prior Art / Adopt-vs-Build, Generalization &
             Boundary and YAGNI points, each saying something (kind:bug, size:XS and size:S are exempt)
    SPEC-006 (warning) every Before merge bullet cites the same one meta or lint check on a non-doc change

Exempt: a `wayfinder:*` item, and one carrying a label or kind the policy's `exempt_labels` or `exempt_kinds` names.
An `epic` is held to its own profile (Problem, Solution or Outcome, a kind and an area). An intent titled `Flaky:` or
`Nightly red`, which the loop files itself, is held to hygiene alone.
"""

from __future__ import annotations

import hashlib
import importlib.util
import re
import sys
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Any

SCHEMA_VERSION = 1
STAGES = ("intent", "spec", "auto")
READY, EPIC, DOCS = "approved:spec", "epic", "kind:documentation"
SIZES = ("size:XS", "size:S", "size:M", "size:L", "size:XL")
TIERED = {"size:M", "size:L"}
# FRM-001: the kind and sizes whose spec frames the ask before it proposes a build; a bug of any size never does
ENHANCEMENT, BUG = "kind:enhancement", "kind:bug"
FRAMED = TIERED | {"size:XL"}
# the sticky comment lint-issue keeps on an item: found by this marker on its first line, edited in place
STICKY = "<!-- issue-lint -->"
VERDICT_HEADING = "Spec Verdict"


def _core() -> ModuleType:
    """lint_core.py, loaded by path under this module's own name, so this file imports cleanly from any caller."""
    spec = importlib.util.spec_from_file_location(
        f"{__name__}_lint_core", Path(__file__).with_name("lint_core.py")
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


core = _core()
denylist, folding = core.denylist, core.folding
ERROR, WARNING, COMMENT, HEADING = core.ERROR, core.WARNING, core.COMMENT, core.HEADING
Violation, Findings = core.Violation, core.Findings
strip_banner, unfenced, report_lines = core.strip_banner, core.unfenced, core.report_lines

# the gatekeeper's migration row line (gatekeeper.py's ROW, which a test keeps this equal to)
ROW = re.compile(r"\A\s*Part of #(\d+) \(row ([^)\n]+)\)", re.IGNORECASE)
# a first line that means to be a row line: `Part of`, then `row` in parentheses
ROW_LIKE = re.compile(r"\A\s*Part of\b[^\n]*\(\s*row\b", re.IGNORECASE)
# the spec's sign-off line (gatekeeper.py's SIGNOFF, which a test keeps this equal to)
SIGNOFF = re.compile(
    r"^[ \t>*-]*\**Sign-off\**:?\**[ \t]*`?(owner|none)\b", re.MULTILINE | re.IGNORECASE
)
RULE = re.compile(r"^[ \t]{0,3}([-*_])(?:[ \t]*\1){2,}[ \t]*$")
BULLET = re.compile(r"^([ \t]*)(?:[-*+]|\d+[.)])[ \t]+(?:\[[ xX]\][ \t]+)?(.*)$")

# canonical section names, by the heading text that names them (lower case)
CANONICAL = {
    "problem": "Problem",
    "problem statement": "Problem",
    "solution": "Solution",
    "outcome": "Outcome",
    "framing": "Framing",
    "acceptance": "Acceptance",
    "out of scope": "Out of Scope",
    "implementation decisions": "Implementation Decisions",
    "testing decisions": "Testing Decisions",
    "user stories": "User Stories",
    "further notes": "Further Notes",
    "before merge": "Before merge",
    "after merge": "After merge",
}
SUBSECTIONS = ("Before merge", "After merge")
BASE_REQUIRED = ("Problem", "Solution", "Out of Scope")
TIERED_REQUIRED = ("Implementation Decisions", "Testing Decisions")

# HYG-002: what a public repo's issue should not name
LOCAL_PATH = re.compile(
    r"(?<![\w.~])(?:/Users/|/home/)[A-Za-z0-9_][\w.-]*|\b[A-Za-z]:\\Users\\[A-Za-z0-9_]"
)
TAILNET = re.compile(
    r"\b[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9-]+)*\.ts\.net\b", re.IGNORECASE
)
MDNS = re.compile(r"\b[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.local\b(?![\w-]|\.\w)", re.IGNORECASE)
CGNAT = re.compile(
    r"(?<![\d.])100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d{1,3}\.\d{1,3}(?![\d.]*\d)"
)
PRIVATE = (
    ("a local user path", LOCAL_PATH),
    ("a private tailnet hostname", TAILNET),
    ("a .local hostname", MDNS),
    ("an RFC 6598 address", CGNAT),
)

# HYG-003: a line that is only a placeholder (an HTML tag such as <br> is none)
PLACEHOLDER = re.compile(r"^(?:TODO|TBD)\b|^<[^<>\n]*(?:\s|\.\.\.)[^<>\n]*>[.:]?$")
TAG = re.compile(r"^</?[a-zA-Z][\w-]*(?:\s+[\w-]+=\S+)*\s*/?>$")

# SPEC-002: a check target a Before merge bullet ends with
TARGET = re.compile(
    r"\**Check\**:\**\s*`[^`\n]+`"
    r"|acceptance/\d+/[\w./-]*"
    r"|[\w./-]*\btest_\w+(?:\.py)?(?:::[\w\[\]-]+)*"
    r"|[\w./-]+(?:_test|\.test|\.spec)\.\w+(?:::[\w\[\]-]+)*"
    r"|\btests?/[\w./-]+"
)
TRAILING = re.compile(r"^[\s`.,;)\]]*$")
MANUAL = re.compile(r"^\**Manual\**:", re.IGNORECASE)
EVIDENCE = re.compile(r"\bEvidence\**:", re.IGNORECASE)
# SPEC-006: a check that proves the repo's shape, not the change's behaviour
META = re.compile(
    r"lint|check-fast|check:fast|ruff|format|test_skill_|test_meta|pre-?commit", re.IGNORECASE
)
# FRM-001: the points a `## Framing` section makes, each on a line that opens with its name as a bullet, a heading or
# bold text, or that has a colon, so a wrapped sentence that only mentions a name opens no point
FRAMING = (
    (
        "Prior Art / Adopt-vs-Build",
        re.compile(r"prior[- ]art\b|adopt[- ](?:vs\.?|or)[- ]build\b", re.IGNORECASE),
    ),
    (
        "Generalization & Boundary",
        re.compile(r"generali[sz]ation\b|boundar(?:y|ies)\b", re.IGNORECASE),
    ),
    ("YAGNI", re.compile(r"yagni\b", re.IGNORECASE)),
)
POINT = re.compile(r"^[ \t]*((?:#{1,6}[ \t]+|(?:[-*+]|\d+[.)])[ \t]+)?[*_`]*)(.*)$")
# the point's own name, where no colon ends it: what follows is what the point says
POINT_NAME = re.compile(
    r"^(?:(?:prior|art|adopt|vs|or|build|generali[sz]ation|boundar(?:y|ies)|yagni|and|check)\b|[\W_])+",
    re.IGNORECASE,
)
# titles the loop files itself, which pass intent on hygiene alone
AUTOFILED = re.compile(r"^\s*(?:Flaky:|Nightly red\b)", re.IGNORECASE)

# INT-003: what precedes a title's clause (a ticket number as `E18 —` or `E07-03 ·`, then an `<area>:` of one word)
TITLE_PREFIX = re.compile(r"^\s*(?:E\d+(?:-\d+)?\s*[·—–-]\s*)?(?:[^\s:]+:\s+)?")
# the verbs a title may open with: a repair verb for a bug, a build or change verb for the rest. A verb this lacks is
# added here; one that mostly opens a title as a noun (`client`, `state`) stays out
IMPERATIVES = frozenset(
    """accept add adopt advise align allow answer apply archive attach audit automate avoid backfill backport batch
    block bound break build bump cache cap capture carry centralize change check choose claim clarify clean
    clear close collapse collect combine compare compress compute configure confirm connect consolidate convert
    copy correct count cover create cut deduplicate default defer define delegate delete deliver deny deprecate
    derive describe detach detect disable discard dispatch display do document downgrade drop emit enable encode
    end enforce ensure escalate exclude exempt exit expand expire explain expose extend extract fail fetch file
    fill filter finish fix flag fold follow forbid force format forward free gate generate give group guard
    handle harden hide hold honor honour ignore implement import improve include increase index inform
    initialize inject inline insert install integrate introduce investigate isolate judge keep kill land launch
    let lift limit link lint list load lock log lower make mark mask match measure merge migrate mirror move
    name narrow never normalize notify offer omit onboard open opt optimize order overhaul own package paginate
    park parse pass persist pick pin place plan poll port post prefer prepare preserve prevent print probe
    promote prompt propagate protect prove provide prune publish pull push put query queue quote raise rank rate
    reach read reap rebase rebuild recheck reclaim record recover redact reduce refactor reflect refresh refuse
    regenerate register reject relax release rely remind remove rename render reopen reorder repair replace
    report reproduce require rerun research reserve reset resolve respect restart restore restrict resume
    rethink retire retry return reuse reveal revert review revisit reword rework rewrite rotate route run
    sandbox save say scaffold scan schedule scope seed select send separate serialize serve set settle shard
    share shift ship shorten show shrink sign simplify skip slim sort spawn spec speed split stabilize stage
    stamp standardize start stop store stream streamline strip stub submit support suppress surface swap switch
    sync tag take teach tell terminate test throttle tidy tighten time track treat trigger trim trust try tune
    turn unblock uncap unify uninstall unpin update upgrade upload use validate vendor verify wait wake warn
    watch wire wrap write""".split()  # noqa: SIM905  # one word per element would be 250 lines
)


@dataclass
class Result(Findings):  # type: ignore[valid-type, misc]  # a class of a module loaded by path
    stage: str
    labels: list[str]
    spec_source: str
    spec_text: str
    sections: dict[str, str] = field(default_factory=dict)
    signoff: str | None = None
    violations: list[Violation] = field(default_factory=list)
    exempt: str | None = None

    @property
    def spec_sha256(self) -> str:
        """The hex digest gatekeeper.py's texted() names the spec by: its text as stored, line ends made \\n."""
        return sha256(self.spec_text)


def sha256(text: str) -> str:
    return hashlib.sha256(text.replace("\r\n", "\n").encode()).hexdigest()


def first_line(text: str) -> str:
    """A comment's first line as its heading: after any AI banner, CRLF read as LF."""
    return strip_banner(text).strip().split("\n", 1)[0].rstrip()


def spec_comment(comments: Iterable[str]) -> str | None:
    """The last comment whose first line is `## Spec` (gatekeeper.py's spec_holder), or None."""
    found = [body for body in comments if first_line(body or "") == "## Spec"]
    return found[-1] if found else None


def canonical(heading: str) -> str | None:
    name = re.sub(r"[*_`]", "", heading).strip().rstrip(":").strip().lower()
    return CANONICAL.get(name)


def parse_sections(text: str) -> dict[str, str]:
    """The canonical sections of a spec, each name's text. A heading outside fenced code names a section at any level
    (`### Problem` from an issue form, `## Before merge` written flat, which implies `Acceptance`); an unknown heading
    deeper than the section it sits in stays part of it, one at its level or above ends it. A leading AI banner is
    skipped. A thematic break (`---`, `***`, `___`) outside fenced code ends the section, so a trailing footer after
    one is not part of it."""
    raw = strip_banner(text).split("\n")
    shown = unfenced("\n".join(raw))
    sections: dict[str, list[str]] = {}
    current: str | None = None
    level = 0
    for line, plain in zip(raw, shown):
        if RULE.match(plain):
            current = None
            continue
        head = HEADING.match(plain)
        if head:
            depth, name = len(head[1]), canonical(head[2])
            if name is not None:
                current, level = name, depth
                sections.setdefault(name, [])
                if name in SUBSECTIONS:
                    sections.setdefault("Acceptance", [])
                continue
            if current is None or depth <= level:
                current, level = None, depth
                continue
        if current is not None:
            sections[current].append(line)
    return {name: "\n".join(lines).strip("\n") for name, lines in sections.items()}


def meaningful(text: str) -> str:
    """`text` with HTML comments and blank space gone: what a reader sees."""
    return COMMENT.sub("", text).strip()


def bullets(section: str) -> list[str]:
    """The top-level bullets of a section, each with its continuation lines joined, fenced code left out."""
    found: list[str] = []
    for line in unfenced(COMMENT.sub("", section)):
        item = BULLET.match(line)
        if item and not item[1]:
            found.append(item[2].strip())
        elif found and line.strip() and line[:1] in " \t":
            found[-1] += " " + line.strip()
    return found


def check_target(bullet: str) -> str | None:
    """The check a bullet ends with (its last check target, nothing but punctuation after it), or None."""
    matches = list(TARGET.finditer(bullet))
    if not matches or not TRAILING.match(bullet[matches[-1].end() :]):
        return None
    return matches[-1][0]


def infer_stage(labels: Sequence[str], body: str, has_spec_comment: bool) -> str:
    """`spec` for an item carrying `approved:spec` or a `size:*` label, with a `## Spec` comment, or with an
    `Acceptance` or `Before merge` heading; `intent` otherwise."""
    if READY in labels or any(name.startswith("size:") for name in labels) or has_spec_comment:
        return "spec"
    sections = parse_sections(body)
    return "spec" if "Acceptance" in sections or "Before merge" in sections else "intent"


def lint(
    title: str,
    body: str,
    labels: Iterable[str] = (),
    *,
    comments: Iterable[str] = (),
    stage: str = "auto",
    strict: bool = False,
    creating: bool = False,
    tracker_labels: Mapping[str, set[str]] | None = None,
    policy: Mapping[str, Any] | None = None,
    exempt: str | None = None,
) -> Result:
    """Lint an item: its title, body, labels and comment bodies (oldest first). `tracker_labels` is gatekeeper.py's
    label_names(tracker), None without a `tracker:` section in .gatekeeper.yml; `policy` holds the issue_lint settings (exempt_kinds,
    exempt_labels, require_after_merge, require_before_merge_checks, public_repo_hygiene) and require_signoff. `exempt`,
    a caller's reason (lint-issue's `since:<date>`), returns the parsed item with no rule run."""
    if stage not in STAGES:
        raise ValueError(f"stage must be one of {', '.join(STAGES)}, not {stage!r}")
    policy = dict(policy or {})
    names = sorted(set(labels))
    title, body = title or "", (body or "").replace("\r\n", "\n")
    found = spec_comment(comments)
    spec_text = body if found is None else found.replace("\r\n", "\n")
    if stage == "auto":
        stage = infer_stage(names, body, found is not None)
    spec_body = body
    if found is not None:
        spec_body = (strip_banner(found).split("\n", 1) + [""])[1]
    signed = SIGNOFF.search(COMMENT.sub("", "\n".join(unfenced(spec_text))))
    result = Result(
        stage=stage,
        labels=names,
        spec_source="body" if found is None else "comment",
        spec_text=spec_text,
        sections=parse_sections(spec_body),
        signoff=signed[1].lower() if signed else None,
    )
    if exempt is not None:
        result.exempt = exempt
        return result
    if wayfinder := next((name for name in names if name.startswith("wayfinder:")), None):
        result.exempt = wayfinder
        return result
    exempt_kinds = {
        kind if kind.startswith("kind:") else f"kind:{kind}"
        for kind in policy.get("exempt_kinds") or ()
    }
    if hit := sorted((set(policy.get("exempt_labels") or ()) | exempt_kinds) & set(names)):
        result.exempt = hit[0]
        return result
    hygiene(result, title, body, found, policy)
    if not (stage == "intent" and AUTOFILED.match(title)):
        if len(title.strip()) < 10:
            result.add(
                "INT-001", "the title needs at least 10 characters saying what the item is about"
            )
        if found is None and not meaningful(strip_banner(body)):
            result.add("INT-002", "the body is empty: say the problem or the context")
        labels_rule(result, tracker_labels, strict)
    title_rule(result, title)
    if creating and READY in names:
        result.add(
            "LBL-003", f"`{READY}` is the owner's approval: an item is never created with it"
        )
    opening = strip_banner(body).lstrip().split("\n", 1)[0]
    if ROW_LIKE.match(opening) and not ROW.match(opening):
        result.add(
            "SPEC-005",
            f"the row line `{opening.strip()[:80]}` must read `Part of #<parent> (row <name>)`",
            public="the body's row line must read `Part of #<parent> (row <name>)`",
        )
    if stage == "spec":
        (epic_profile if EPIC in names else spec_rules)(result, policy)
        framing_rule(result)
    return result


def hygiene(
    result: Result, title: str, body: str, found: str | None, policy: Mapping[str, Any]
) -> None:
    """HYG-001..003 on the title, the body and a `## Spec` comment."""
    texts = [("title", title), ("body", body)] + (
        [("spec comment", found)] if found is not None else []
    )
    for where, text in texts:
        try:
            denylist.check(text)
        except denylist.Denied as exc:
            said = str(exc).replace("refused to post: ", "", 1).replace("; nothing posted", "")
            result.add(
                "HYG-001",
                f"the {where}: {said}",
                public=f"the {where} names a term from the deny list (redacted)",
            )
    if policy.get("public_repo_hygiene"):
        for where, text in texts:
            for number, line in enumerate(unfenced(text), 1):
                line = denylist.CHAT_LINK.sub(" ", line)
                for kind, pattern in PRIVATE:
                    if hit := pattern.search(line):
                        result.add(
                            "HYG-002",
                            f"the {where}'s line {number} names {kind} (`{hit[0]}`): anonymize it, or fence it as"
                            " an example",
                            public=f"the {where}'s line {number} names {kind} (redacted): anonymize it, or fence"
                            " it as an example",
                        )
    linted = result.spec_text if result.stage == "spec" else body
    for number, line in enumerate(unfenced(COMMENT.sub("", linted)), 1):
        item = BULLET.match(line)
        said = (item[2] if item else line).strip()
        if said and PLACEHOLDER.search(said) and not TAG.match(said):
            result.add(
                "HYG-003",
                f"line {number} is an unedited placeholder: `{said[:60]}`",
                public=f"line {number} is an unedited placeholder",
            )


def title_rule(result: Result, title: str) -> None:
    """INT-003, a warning: the title's clause opens with an imperative verb, so it names the change to make. An empty
    title is INT-001's alone."""
    if not title.strip() or AUTOFILED.match(title):
        return
    clause = title[TITLE_PREFIX.match(title).end() :]  # type: ignore[union-attr]  # every part is optional
    first = re.match(r"(?:[Rr]e-)?([A-Za-z]+)(?![\w'])", clause.strip())
    if first is None or first[1].lower() not in IMPERATIVES:
        result.add(
            "INT-003",
            "the title opens with no imperative verb: name the change to make, as `<area>: <Verb> ...` (`Fix` or"
            " `Stop` for a bug, `Add` or `Support` for the rest)",
            WARNING,
        )


def labels_rule(result: Result, known: Mapping[str, set[str]] | None, strict: bool) -> None:
    """LBL-001: exactly one `kind:*` and at least one `area:*`, each a label the tracker knows; with no tracker only
    an epic is held to it, by prefix. An error in `spec` or `strict`, a warning in `intent`."""
    if known is None and EPIC not in result.labels:
        return
    severity = ERROR if result.stage == "spec" or strict else WARNING
    kinds = [name for name in result.labels if name.startswith("kind:")]
    areas = [name for name in result.labels if name.startswith("area:")]
    if len(kinds) != 1:
        result.add(
            "LBL-001",
            f"an item needs exactly one `kind:*` label, not {', '.join(kinds) or 'none'}",
            severity,
        )
    if not areas:
        result.add("LBL-001", "an item needs at least one `area:*` label", severity)
    hierarchy_kinds = {"kind:goal", "kind:promise", "kind:epic"}
    if known is not None and (
        unknown := [
            name
            for name in kinds
            if name not in known.get("category", set()) and name not in hierarchy_kinds
        ]
        + [name for name in areas if name not in known.get("component", set())]
    ):
        result.add(
            "LBL-001", f".gatekeeper.yml's `tracker:` knows no label {', '.join(unknown)}", severity
        )


def framing_due(labels: Iterable[str]) -> bool:
    """Whether an item's spec owes its framing: `kind:enhancement` of `size:M`, `size:L` or `size:XL`, never a
    `kind:bug`. The one test of it: FRM-001 and the loop's spec challenge both ask here."""
    names = set(labels)
    return ENHANCEMENT in names and BUG not in names and bool(FRAMED & names)


def framing_gaps(section: str) -> list[str]:
    """The FRAMING points a `## Framing` section lacks, or names and says nothing under."""
    said: dict[str, str] = {}
    current: str | None = None
    for line in unfenced(COMMENT.sub("", section)):
        point = POINT.match(line)
        assert point  # every line matches: each part of POINT may be empty
        opens = next((name for name, named in FRAMING if named.match(point[2])), None)
        if opens is not None and (point[1] or ":" in line):
            _, colon, rest = point[2].partition(":")
            current, line = opens, rest if colon else POINT_NAME.sub("", point[2])
        if current is not None:
            said[current] = said.get(current, "") + line
    return [name for name, _ in FRAMING if not re.search(r"\w", said.get(name, ""))]


def framing_rule(result: Result) -> None:
    """FRM-001: a spec that owes its framing (framing_due) has a `## Framing` section making each FRAMING point."""
    if not framing_due(result.labels):
        return
    gaps = framing_gaps(result.sections.get("Framing", ""))
    if gaps:
        where = (
            "`## Framing` lacks" if "Framing" in result.sections else "the spec lacks `## Framing`:"
        )
        result.add(
            "FRM-001",
            f"{where} {', '.join(gaps)} (a `{ENHANCEMENT}` of size M or up says each on a bullet or subsection"
            " opening with that name)",
            section="Framing",
        )


def flag_empty_sections(result: Result, names: Iterable[str]) -> None:
    """HYG-003 for each present section that is empty or holds only an HTML comment."""
    for name in names:
        if name in result.sections and not meaningful(result.sections[name]):
            result.add("HYG-003", f"`## {name}` is empty or holds only a comment", section=name)


def epic_profile(result: Result, _policy: Mapping[str, Any]) -> None:
    """An epic's spec: `Problem` and `Solution` or `Outcome`; no size, and no PR-level check."""
    if "Problem" not in result.sections:
        result.add("SPEC-001", "an epic needs a `## Problem` section", section="Problem")
    if "Solution" not in result.sections and "Outcome" not in result.sections:
        result.add(
            "SPEC-001", "an epic needs a `## Solution` or `## Outcome` section", section="Solution"
        )
    flag_empty_sections(result, ("Problem", "Solution", "Outcome"))


def spec_rules(result: Result, policy: Mapping[str, Any]) -> None:
    """LBL-002 and SPEC-001..004 and 006 on a spec that is no epic's."""
    sections, labels = result.sections, result.labels
    sizes = [name for name in labels if name.startswith("size:")]
    if len(sizes) != 1 or sizes[0] not in SIZES:
        result.add(
            "LBL-002",
            f"a spec needs exactly one size label of {', '.join(SIZES)}, not {', '.join(sizes) or 'none'}",
        )
    elif sizes[0] == "size:XL":
        result.add("LBL-002", "`size:XL` is an epic's size: split the item, or label it `epic`")
    required = list(BASE_REQUIRED) + (list(TIERED_REQUIRED) if TIERED & set(sizes) else [])
    for name in required:
        if name not in sections:
            result.add("SPEC-001", f"the spec lacks `## {name}`", section=name)
    after_required = policy.get("require_after_merge", True)
    for name in ("Before merge",) + (("After merge",) if after_required else ()):
        if name not in sections:
            result.add(
                "SPEC-001", f"the spec lacks `### {name}` under `## Acceptance`", section=name
            )
    # Before merge too, whether or not SPEC-002 is waived (documentation, require_before_merge_checks: false)
    flag_empty_sections(result, [*required, "Before merge"])

    docs = DOCS in labels
    before = bullets(sections.get("Before merge", ""))
    if policy.get("require_before_merge_checks", True) and "Before merge" in sections:
        if not before and not docs:
            result.add(
                "SPEC-002", "`Before merge` needs at least one check", section="Before merge"
            )
        for number, item in enumerate(before, 1):
            if MANUAL.match(item):
                if not EVIDENCE.search(item):
                    result.add(
                        "SPEC-002",
                        f"Before merge bullet {number} is `Manual:` with no `Evidence:`",
                        section="Before merge",
                    )
            elif check_target(item) is None:
                result.add(
                    "SPEC-002",
                    f"Before merge bullet {number} ends with no check (a `Check:` command, a test, or"
                    f" `acceptance/<n>/...`): `{item[:60]}`",
                    section="Before merge",
                    public=f"Before merge bullet {number} ends with no check (a `Check:` command, a test, or"
                    " `acceptance/<n>/...`)",
                )
    if after_required and "After merge" in sections:
        after = meaningful(sections["After merge"])
        if not (re.fullmatch(r"none\.?", after, re.IGNORECASE) or bullets(sections["After merge"])):
            result.add(
                "SPEC-003",
                "`After merge` must say `none` or list what happens after merge",
                section="After merge",
            )
    if policy.get("require_signoff") and result.signoff is None:
        result.add(
            "SPEC-004", "the policy has a sign-off rule: say `Sign-off: owner` or `Sign-off: none`"
        )
    targets = [check_target(item) for item in before]
    if (
        len(before) >= 2
        and not docs
        and len(set(targets)) == 1
        and targets[0] is not None
        and META.search(targets[0])
    ):
        result.add(
            "SPEC-006",
            f"every Before merge bullet cites the same check `{targets[0]}`, which proves no behaviour of the change",
            WARNING,
            "Before merge",
            "every Before merge bullet cites the same meta or lint check, which proves no behaviour of the change",
        )


def split_title(text: str) -> tuple[str, str]:
    """A text's title and body: its first line when that is a `# ` heading, the rest (blank lines before it dropped)
    the body, as an issue made from it would store them; else no title and the whole text."""
    stripped = strip_banner(text).lstrip("\n")
    head, _, rest = stripped.partition("\n")
    if re.match(r"^#[ \t]+\S", head):
        return head.lstrip("#").strip(), rest.lstrip("\n")
    return "", text


def payload(result: Result, item: Any = None, spec_sha256: str | None = None) -> dict[str, Any]:
    """The Stage 2 verifier's input, schema_version 1; `spec_sha256` defaults to the linted spec text's digest."""
    return {
        "schema_version": SCHEMA_VERSION,
        "item": item,
        "stage": result.stage,
        "spec_source": result.spec_source,
        "spec_sha256": spec_sha256 or result.spec_sha256,
        "labels": list(result.labels),
        "sections": dict(result.sections),
        "signoff": result.signoff,
        "ok": result.ok,
        "exempt": result.exempt,
        "violations": [v.as_dict() for v in result.violations],
    }


def format_comment(result: Result, spec_sha256: str | None = None) -> str:
    """The sticky comment: the marker, a one-line state and its summary, then the spec's digest and every violation
    folded (folding.py)."""
    if result.violations:
        heading = f"Issue lint ({result.stage}): {len(result.errors)} error(s), {len(result.warnings)} warning(s)"
        summary = "Fix each line under Details and run `gatekeeper.py lint-issue` again: this comment updates in place."
    else:
        heading = f"Issue lint ({result.stage}): passed"
        summary = "No violations." if result.exempt is None else f"Exempt: `{result.exempt}`."
    digest = f"Spec: sha256 {spec_sha256 or result.spec_sha256}"
    return core.sticky(STICKY, heading, summary, result, [digest])


def is_sticky(body: str) -> bool:
    """Whether a comment is lint-issue's sticky one."""
    return core.is_sticky(STICKY, body)


VERDICT = re.compile(rf"^{VERDICT_HEADING} \((.+?), pass (\d+)\)$")
VERDICT_SPEC = re.compile(r"^Spec: sha256 ([0-9a-f]{64})$", re.MULTILINE)


def format_spec_verdict(
    verifier: str,
    pass_number: int,
    spec_sha256: str,
    verdict: str,
    findings: Sequence[str] = (),
    summary: str = "",
) -> str:
    """The Stage 2 verifier's folded record, `Spec Verdict (<verifier>, pass <n>)`, bound to the spec's text by
    `Spec: sha256 <64 hex>`, so an edit of the spec voids it as it voids an approval."""
    if not re.fullmatch(r"[0-9a-f]{64}", spec_sha256):
        raise ValueError("spec_sha256 must be 64 lower-case hex digits")
    details = "\n".join(
        [f"Spec: sha256 {spec_sha256}", f"Verdict: {verdict}", *(f"- {line}" for line in findings)]
    )
    return folding.fold(f"{VERDICT_HEADING} ({verifier}, pass {pass_number})", summary, details)


def parse_spec_verdict(body: str) -> dict[str, Any] | None:
    """A Spec Verdict record's facts (verifier, pass, spec_sha256, verdict, findings); None for any other comment and
    for one bound to no spec digest."""
    lines = folding.machine(strip_banner(body or "").strip()).strip().split("\n")
    head = VERDICT.match(lines[0].strip())
    rest = "\n".join(lines[1:])
    bound = VERDICT_SPEC.search(rest)
    if head is None or bound is None:
        return None
    said = re.search(r"^Verdict:[ \t]*(\S[^\n]*)$", rest, re.MULTILINE)
    return {
        "verifier": head[1],
        "pass": int(head[2]),
        "spec_sha256": bound[1],
        "verdict": said[1].strip() if said else None,
        "findings": [line[2:].strip() for line in lines[1:] if line.startswith("- ")],
    }
