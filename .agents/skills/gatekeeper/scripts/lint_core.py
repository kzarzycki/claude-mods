"""lint_core.py: what issue_lint.py and pr_lint.py share, so a heading, a labelled line, a sticky comment and a policy
mode mean the same to both.

Pure stdlib (Python 3.9+), reaching no tracker. `lf`, `unfenced`, `visible`, `HEADING` and `labelled` read the text,
`Findings` holds what a linter found, `gated` applies `off`/`warn`/`enforce`, and `sticky` and `is_sticky` write and find the one
comment a linter keeps on an item. It imports only its siblings `denylist.py` and `folding.py`, loaded by path.
"""

from __future__ import annotations

import importlib.util
import re
import sys
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any

ERROR, WARNING = "error", "warning"
# a linter's policy modes (.gatekeeper.yml's `issue_lint.mode` and `pr_lint.mode`): see gated()
MODES = ("off", "warn", "enforce")


def _sibling(name: str) -> ModuleType:
    """Sibling `<name>.py`, loaded by path under this module's own name, so two copies of the pack never share one."""
    spec = importlib.util.spec_from_file_location(
        f"{__name__}_{name}", Path(__file__).with_name(f"{name}.py")
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


denylist = _sibling("denylist")
folding = _sibling("folding")

BANNER = re.compile(r"\A\s*> 🤖 AI[^\n]*\n\s*")
COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
FENCE = re.compile(r"^[ \t]{0,3}(`{3,}|~{3,})(.*)$")
HEADING = re.compile(r"^[ \t]{0,3}(#{1,6})[ \t]+(.+?)[ \t#]*$")
# a code span, whose text is shown as written, or the start of an HTML comment
SPAN_OR_COMMENT = re.compile(r"(?<!`)(`+)(?!`).+?(?<!`)\1(?!`)|<!--")
LIST_ITEM = re.compile(r"^[ \t]*(?:[-*+]|\d+[.)])[ \t]")


@dataclass
class Violation:
    rule: str
    severity: str
    message: str
    section: str | None = None
    # the message as a public comment may say it: no deny-list term, path, host or quoted text of the item (`shown`)
    public: str | None = None

    @property
    def shown(self) -> str:
        return self.public if self.public is not None else self.message

    def as_dict(self) -> dict[str, Any]:
        return {
            "rule": self.rule,
            "severity": self.severity,
            "message": self.message,
            "section": self.section,
        }


class Findings:
    """What a linter's result answers about its `violations`; the linter's own dataclass holds the list."""

    violations: list[Violation]

    @property
    def errors(self) -> list[Violation]:
        return [v for v in self.violations if v.severity == ERROR]

    @property
    def warnings(self) -> list[Violation]:
        return [v for v in self.violations if v.severity == WARNING]

    @property
    def ok(self) -> bool:
        return not self.errors

    def add(
        self,
        rule: str,
        message: str,
        severity: str = ERROR,
        section: str | None = None,
        public: str | None = None,
    ) -> None:
        self.violations.append(Violation(rule, severity, message, section, public))


def lf(text: str) -> str:
    """`text` with each line end made `\\n`: GitHub's web editor saves `\\r\\n`, and a `\\r` left on a line reads as part
    of its text."""
    return text.replace("\r\n", "\n").replace("\r", "\n")


def strip_banner(text: str) -> str:
    """The text with line ends made `\\n` and without a leading `> 🤖 AI` line, trailing words included
    (github-tracker's marker of an agent's text). gatekeeper.py's headed() reads a comment's heading through
    issue_lint's first_line(), so the two never pick different `## Spec` comments."""
    return BANNER.sub("", lf(text), count=1)


def _uncommented(line: str, hidden: bool) -> tuple[str, bool]:
    """`line` without its HTML comments, and whether one is still open at its end; `hidden`, whether it starts in one."""
    kept = ""
    while True:
        if hidden:
            _, closed, line = line.partition("-->")
            if not closed:
                return kept, True
            hidden = False
        mark = SPAN_OR_COMMENT.search(line)
        if mark is None:
            return kept + line, False
        end = mark.end() if mark[1] else mark.start()
        kept, line, hidden = kept + line[:end], line[mark.end() :], not mark[1]


def unfenced(text: str, comments: bool = True) -> list[str]:
    """`text`'s lines with each line of a fenced code block (``` or ~~~, its fence lines too) blanked. Without
    `comments`, HTML comments are dropped in the same pass, so neither a fence inside a comment nor a comment opened
    inside a fence hides what follows; one never closed hides the rest, as GitHub renders it. Line ends are lf()'s."""
    lines: list[str] = []
    fence: str | None = None
    hidden = False
    for line in lf(text).split("\n"):
        if fence is None and not comments:
            line, hidden = _uncommented(line, hidden)
        mark = FENCE.match(line)
        if fence is not None:
            if (
                mark
                and mark[1][0] == fence[0]
                and len(mark[1]) >= len(fence)
                and not mark[2].strip()
            ):
                fence = None
            lines.append("")
        elif mark:
            fence = mark[1]
            lines.append("")
        else:
            lines.append(line)
    return lines


def visible(text: str) -> list[str]:
    """The lines a reader sees as prose: fenced and indented code blanked, HTML comments gone."""
    lines: list[str] = []
    listed = False  # inside a list, where an indent nests and is no code block
    for line in unfenced(text, comments=False):
        wide = line.expandtabs(4)
        indent = len(wide) - len(wide.lstrip())
        if indent >= 4 and not listed:
            line = ""
        elif line.strip():
            listed = bool(LIST_ITEM.match(line)) or (listed and indent >= 2)
        lines.append(line)
    return lines


def labelled(name: str) -> re.Pattern[str]:
    """A line that is `<name>: <value>`: the label plain, or bold or underscored with its colon inside or outside the
    marks, after an optional `-` or `*` list bullet; the groups `indent`, `bullet` and `value` are what it holds."""
    said = re.escape(name)
    return re.compile(
        r"^(?P<indent>[ \t]*)(?P<bullet>[-*][ \t]+)?"
        rf"(?:(?P<mark>\*\*|__){said}(?::(?P=mark)|(?P=mark):)|{said}:)[ \t]*(?P<value>.*?)[ \t]*$",
        re.IGNORECASE,
    )


def line_of(violation: Violation, public: bool = False) -> str:
    return (
        f"{violation.severity} {violation.rule}: {violation.shown if public else violation.message}"
    )


def report_lines(result: Findings, public: bool = False) -> list[str]:
    """One line per violation, errors first; `public`, each as a public comment may say it (Violation.shown)."""
    return [line_of(v, public) for v in result.errors + result.warnings]


def gated(
    result: Findings, mode: str, always: Iterable[str] = ()
) -> tuple[list[Violation], list[Violation]]:
    """What a gate does with a result under a policy `mode`: the violations it refuses on and those it only prints.
    `enforce` refuses each error, `warn` prints them all, `off` drops them; an error of a rule in `always` is refused
    whatever the mode, since the gate held it before the linter had one."""
    fixed = [v for v in result.errors if v.rule in set(always)]
    rest = [v for v in result.errors + result.warnings if v not in fixed]
    if mode == "off":
        return fixed, []
    if mode == "enforce":
        return fixed + [v for v in rest if v.severity == ERROR], result.warnings
    return fixed, rest


def sticky(
    marker: str, heading: str, summary: str, result: Findings, lead: Sequence[str] = ()
) -> str:
    """A linter's sticky comment: `marker` on its first line, the heading, the summary, then `lead` and every violation
    folded (folding.py)."""
    details = "\n".join([*lead, *(f"- {line}" for line in report_lines(result, public=True))])
    try:  # a public message never names a listed term; a label or a reason might, so the rule ids alone then
        denylist.check(heading + "\n" + summary + "\n" + details)
    except denylist.Denied:
        summary = "A label or an exemption names a term of the deny list: run the lint locally for the details."
        details = "\n".join(
            [*lead, *(f"- {v.severity} {v.rule}" for v in result.errors + result.warnings)]
        )
    return folding.fold(f"{marker}\n{heading}", summary, details)


def is_sticky(marker: str, body: str) -> bool:
    """Whether a comment is the sticky one `marker` opens."""
    return strip_banner(body or "").lstrip().startswith(marker)
