#!/usr/bin/env -S uv run -q --script
# /// script
# requires-python = ">=3.9"
# dependencies = ["PyYAML==6.0.3"]
# ///
"""verifier-replay: score a verifier on past changes whose outcome is known, before a new verifier.md or model is
adopted (#1252). `verifier_metrics.py` measures the live reviews; this measures a candidate.

    uv run scripts/verifier_replay.py check                                # the set reads whole; no network
    uv run scripts/verifier_replay.py run --out DIR -- <verifier command>  # one review per case
    uv run scripts/verifier_replay.py score --out DIR [--json]

The set is the project's `.agents/verifier-replay.yml` (`--set` names another):

    repo: owner/name
    cases:
      - pr: 12            # a miss: it passed review, then broke main or was reverted
        kind: bad
        issue: 10         # its spec, whose body the verifier gets
        base: <40-hex>    # the merge-base it was reviewed against
        head: <40-hex>    # the head that merged
        answer: <one line: what was wrong>
        catch: <regex a finding that names it matches, on `path:line: title` and body, any case>
        source: 14        # the issue or PR that recorded the miss
      - {pr: 13, kind: clean, issue: 11, base: <40-hex>, head: <40-hex>}   # stayed clean, of a bad case's size

`run` copies this script's own `engineering-loop`, `verify` and `gatekeeper` skills, so the candidate is the checkout
the script runs from, and gives each case a folder of its own: `repo/` (the history up to the head, `origin/main` at the
base, no remote), `spec.md`, `brief.md`, `report.md`, `log`. The command runs in `repo/` with the brief on stdin, such
as a harness's print mode with the candidate model. Nothing the verifier is given holds the PR's number, the answer or
the kind. It is told not to look the change up; a harness with network access still could, so read a surprising catch's
log. Without a command `run` only prepares the folders. A case with a report is kept, so a stopped run resumes; a
folder another candidate or command filled is refused. Each case costs one verifier pass: `--pr` picks some.

`score` reads reports as the gatekeeper does. Bad cases: `caught` (a finding of any severity matches `catch`), `blocked`
(a blocker or major does) and `stopped` (`SATISFIED: no`, for whatever reason). Clean cases: `passed` and findings per
case, the over-flagging. An uncaught case lists its findings beside the answer, since `catch` can miss a rewording: read
them before believing the number.

Exit 0; 1 a case with no readable report, or a failed command (the figures cover the rest, and say so); 2 a set, folder
or argument it can't use. Needs `git`, and `gh` for the specs.
"""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import yaml
from _installed import installed

SET = Path(".agents/verifier-replay.yml")
SKILLS = ("engineering-loop", "verify", "gatekeeper")
COMMON = {"pr": int, "kind": str, "issue": int, "base": str, "head": str}
BAD = {"answer": str, "catch": str, "source": int}
IGNORED = ("__pycache__", "*.pyc")
FLAGS = re.IGNORECASE | re.DOTALL


class Refused(Exception):
    pass


def load(path: Path) -> dict[str, Any]:
    """The set, or a refusal naming every problem in it at once."""
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        raise Refused(f"{path}: {exc}") from None
    if not isinstance(data, dict) or set(data) != {"repo", "cases"}:
        raise Refused(f"{path}: want exactly the keys `repo` and `cases`")
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", str(data["repo"])):
        raise Refused(f"{path}: `repo` is `owner/name`")
    if not isinstance(data["cases"], list):
        raise Refused(f"{path}: `cases` is a list")
    problems: list[str] = []
    for n, case in enumerate(data["cases"], 1):
        problems += [f"case {n}: {problem}" for problem in case_problems(case)]
    if not problems:
        for key in ("pr", "head"):
            values = [case[key] for case in data["cases"]]
            problems += [
                f"two cases have {key} {v}" for v in sorted({*values}) if values.count(v) > 1
            ]
        # a set with no control scores a verifier that flags everything as perfect
        kinds = {case["kind"] for case in data["cases"]}
        problems += [f"no `{kind}` case" for kind in ("bad", "clean") if kind not in kinds]
    if problems:
        raise Refused(f"{path}: " + "; ".join(problems))
    return data


def case_problems(case: Any) -> list[str]:
    if not isinstance(case, dict):
        return ["not a mapping"]
    if case.get("kind") not in ("bad", "clean"):
        return ["`kind` is `bad` or `clean`"]
    fields = {**COMMON, **(BAD if case["kind"] == "bad" else {})}
    problems = [f"no `{key}`" for key in fields if key not in case]
    problems += [f"a {case['kind']} case has no `{key}`" for key in case if key not in fields]
    for key, kind in fields.items():
        # `type`, not isinstance: YAML's `yes` is a bool, which is an int
        if key in case and (type(case[key]) is not kind or not case[key]):
            problems.append(f"`{key}` is not a {'number' if kind is int else 'text'}")
    if problems:
        return problems
    for key in ("base", "head"):
        if not re.fullmatch(r"[0-9a-f]{40}", case[key]):
            problems.append(f"`{key}` is not a full lowercase commit id")
    if case["kind"] == "bad":
        if "\n" in case["answer"].strip():
            problems.append("`answer` is one line")
        try:
            if re.search(case["catch"], "", FLAGS):
                problems.append("`catch` matches an empty finding")
        except re.error as exc:
            problems.append(f"`catch` is no regex: {exc}")
    return problems


def git(*args: str, cwd: Path | None = None) -> str:
    done = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=False)
    if done.returncode:
        raise Refused(f"git {' '.join(args)}: {done.stderr.strip()}")
    return done.stdout.strip()


def spec_text(repo: str, issue: int) -> str:
    """The issue's title and body. Its comments are left out: they carry verdicts and what happened after the merge."""
    done = subprocess.run(
        ["gh", "api", f"repos/{repo}/issues/{issue}"], capture_output=True, text=True, check=False
    )
    if done.returncode:
        raise Refused(f"gh api repos/{repo}/issues/{issue}: {done.stderr.strip()}")
    data = json.loads(done.stdout)
    return f"# {data['title']}\n\n{data.get('body') or ''}\n"


def folder(out: Path, case: dict[str, Any]) -> Path:
    # named by the head, which the verifier sees anyway: a PR number or a `bad-` would tell it what to look for
    return out / case["head"][:12]


def brief(where: Path, skills: Path, case: dict[str, Any]) -> str:
    return f"""Review a change as the verifier, pass 1, following {skills}/engineering-loop/verifier.md.
- Protocol: the `verify` skill: read `{skills}/verify/SKILL.md` as a file, not through the Skill tool
- Checkout: {where}/repo, your working directory. It has no remote: judge the change from it, the spec and your own runs, and don't look the change up on the forge or in another checkout
- Base: {case["base"]}
- Reviewed head: {case["head"]}
- Spec: {where}/spec.md
- Gatekeeper: {skills}/gatekeeper
- Post nothing, emit no event and ask no question: an owner step or a run you can't make goes in the report
- Report: {where}/report.md, opening with the line `Verifier: verifier, pass 1`
"""


def prepare(out: Path, data: dict[str, Any], case: dict[str, Any], source: str) -> Path:
    """The case's folder, made in a scratch name first, so a folder that exists is a whole one."""
    where = folder(out, case)
    if where.exists():
        return where
    making = where.with_name(where.name + ".part")
    shutil.rmtree(making, ignore_errors=True)
    repo = making / "repo"
    repo.mkdir(parents=True)
    git("init", "-q", cwd=repo)
    # only what the two commits reach, so the fix, the revert and the set itself are not in the object store
    git("fetch", "-q", "--no-tags", source, case["base"], case["head"], cwd=repo)
    git("update-ref", "refs/remotes/origin/main", case["base"], cwd=repo)
    git("checkout", "-q", "--detach", case["head"], cwd=repo)
    if git("merge-base", case["base"], case["head"], cwd=repo) != case["base"]:
        raise Refused(f"PR {case['pr']}: `base` is not an ancestor of `head`")
    (repo / ".git" / "FETCH_HEAD").unlink()
    (making / "spec.md").write_text(spec_text(data["repo"], case["issue"]), encoding="utf-8")
    (making / "brief.md").write_text(brief(where, out / "skills", case), encoding="utf-8")
    making.rename(where)
    return where


def digest(folders: list[Path]) -> str:
    """One hash over the files of the skill folders, so two candidates never share an output folder."""
    total = hashlib.sha256()
    for root in folders:
        for path in sorted(root.rglob("*")):
            name = path.relative_to(root).as_posix()
            if path.is_file() and not any(
                fnmatch.fnmatch(part, glob) for part in name.split("/") for glob in IGNORED
            ):
                total.update(f"{root.name}/{name}\0".encode() + path.read_bytes() + b"\0")
    return total.hexdigest()


def candidate(out: Path, command: list[str]) -> None:
    """Copy the candidate's skills into `out` and record what fills it; refuse a folder another candidate filled. A
    folder only prepared takes the first command given."""
    sources = [installed(name).parent for name in SKILLS]
    now = {"skills": digest(sources), "command": command}
    record = out / "candidate.json"
    if record.is_file():
        was = json.loads(record.read_text(encoding="utf-8"))
        if was["skills"] != now["skills"] or (command and was["command"] not in ([], command)):
            raise Refused(f"{out} holds another candidate's run: give this one its own --out")
        now["command"] = command or was["command"]
    elif out.exists() and any(out.iterdir()):
        raise Refused(f"{out} is not empty and holds no replay: give an empty --out")
    else:
        for source in sources:
            shutil.copytree(
                source, out / "skills" / source.name, ignore=shutil.ignore_patterns(*IGNORED)
            )
    record.write_text(json.dumps(now, indent=2) + "\n", encoding="utf-8")


def review(where: Path, command: list[str], timeout: float) -> str | None:
    """Run the verifier on one case; what went wrong, else None. A report that exists is kept."""
    if (where / "report.md").is_file():
        return None
    with open(where / "brief.md", "rb") as asked, open(where / "log", "wb") as log:
        try:
            ran = subprocess.Popen(
                command,
                cwd=where / "repo",
                stdin=asked,
                stdout=log,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
        except OSError as exc:
            return str(exc)
        try:
            code = ran.wait(timeout)
        except BaseException as exc:
            # the whole group: a harness's own children (a test run) outlive it otherwise
            os.killpg(ran.pid, signal.SIGKILL)
            ran.wait()
            if isinstance(exc, subprocess.TimeoutExpired):
                return f"stopped after {timeout:g} s"
            raise
    if code:
        return f"exit {code}"
    return None if (where / "report.md").is_file() else "exit 0, but it wrote no report"


def run(data: dict[str, Any], args: argparse.Namespace) -> int:
    out = args.out.resolve()
    cases = [case for case in data["cases"] if not args.pr or case["pr"] in args.pr]
    if unknown := set(args.pr or ()) - {case["pr"] for case in cases}:
        raise Refused(f"no case has PR {', '.join(map(str, sorted(unknown)))}")
    source = args.source or git("remote", "get-url", "origin")
    if Path(source).exists():
        source = str(Path(source).resolve())  # the fetch runs in the case's own folder
    candidate(out, args.command)
    with ThreadPoolExecutor(args.jobs) as pool:
        folders = list(pool.map(lambda case: prepare(out, data, case, source), cases))
        if not args.command:
            print(*(where / "brief.md" for where in folders), sep="\n")
            return 0
        problems = list(pool.map(lambda w: review(w, args.command, args.timeout), folders))
    for case, where, problem in zip(cases, folders, problems):
        print(f"PR {case['pr']}: {problem or 'reviewed'} ({where})")
    return int(any(problems))


def judge(where: Path, case: dict[str, Any], gatekeeper: Any) -> dict[str, Any]:
    """One case's outcome, or `error` when its report is missing, unreadable or of another head."""
    row: dict[str, Any] = {"pr": case["pr"], "kind": case["kind"]}
    report = where / "report.md"
    if not report.is_file():
        return {**row, "error": "no report"}
    try:
        _, head, found, closing, _ = gatekeeper.parse_report(report)
    except (gatekeeper.Refused, UnicodeDecodeError) as exc:
        return {**row, "error": str(exc)}
    if head != case["head"]:
        return {**row, "error": f"the report is of {head}"}
    stopped = "SATISFIED: yes" not in closing
    row |= {
        "stopped": stopped,
        "findings": [
            f"({severity}) {path}:{line}: {title}" for _, severity, path, line, title, _ in found
        ],
    }
    if case["kind"] == "bad":
        hits = [
            severity
            for _, severity, path, line, title, body in found
            if re.search(case["catch"], f"{path}:{line}: {title}\n{body}", FLAGS)
        ]
        row |= {
            "caught": bool(hits),
            "blocked": any(severity in ("blocker", "major") for severity in hits),
            "answer": case["answer"],
        }
    return row


def totals(rows: list[dict[str, Any]]) -> dict[str, Any]:
    read = [row for row in rows if "error" not in row]
    bad = [row for row in read if row["kind"] == "bad"]
    clean = [row for row in read if row["kind"] == "clean"]
    return {
        "bad": len(bad),
        **{key: sum(row[key] for row in bad) for key in ("caught", "blocked", "stopped")},
        "clean": len(clean),
        "passed": sum(not row["stopped"] for row in clean),
        "clean_findings": sum(len(row["findings"]) for row in clean),
        "unscored": len(rows) - len(read),
    }


def of(part: int, whole: int) -> str:
    return f"{part}/{whole}" + (f" ({round(100 * part / whole)}%)" if whole else "")


def score(data: dict[str, Any], args: argparse.Namespace) -> int:
    out = args.out.resolve()
    if not (out / "candidate.json").is_file():
        raise Refused(f"{out} holds no replay: `run --out` makes one")
    sys.path.insert(0, str(installed("gatekeeper")))
    import gatekeeper

    rows = [judge(folder(out, case), case, gatekeeper) for case in data["cases"]]
    sums = totals(rows)
    if args.json:
        filled = json.loads((out / "candidate.json").read_text(encoding="utf-8"))
        print(json.dumps({"candidate": filled, "totals": sums, "cases": rows}, indent=2))
        return int(sums["unscored"] > 0)
    for row in rows:
        if "error" in row:
            print(f"PR {row['pr']} {row['kind']}: not scored, {row['error']}")
            continue
        if row["kind"] == "clean":
            print(f"PR {row['pr']} clean: {'stopped' if row['stopped'] else 'passed'}")
        else:
            how = (
                "blocked" if row["blocked"] else "caught as a minor" if row["caught"] else "missed"
            )
            print(f"PR {row['pr']} bad: {how}{', stopped' if row['stopped'] else ', passed'}")
            if not row["caught"]:
                print(f"  answer: {row['answer']}")
        if row["kind"] == "clean" or not row["caught"]:
            for finding in row["findings"]:
                print(f"  finding: {finding}")
    bad, clean = sums["bad"], sums["clean"]
    noise = f"{sums['clean_findings'] / clean:.1f}" if clean else "-"
    print(
        f"bad: caught {of(sums['caught'], bad)}, blocked {of(sums['blocked'], bad)}, "
        f"stopped {of(sums['stopped'], bad)}\n"
        f"clean: passed {of(sums['passed'], clean)}, findings/case {noise}"
    )
    if sums["unscored"]:
        print(
            f"not scored: {sums['unscored']} of {len(rows)} cases, so don't compare these figures"
        )
    return int(sums["unscored"] > 0)


def positive(text: str) -> int:
    if not text.isdigit() or int(text) < 1:
        raise argparse.ArgumentTypeError(f"{text!r} is not a number from 1")
    return int(text)


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    # argparse would take the verifier command's own flags for this script's
    cut = argv.index("--") if "--" in argv else len(argv)
    argv, command = argv[:cut], argv[cut + 1 :]
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    verbs = parser.add_subparsers(dest="verb", required=True)
    for name, text in (
        ("check", "validate the set, without network"),
        ("run", "prepare each case and run the verifier command after `--` on it"),
        ("score", "recall on the bad cases, over-flagging on the clean ones"),
    ):
        verb = verbs.add_parser(name, help=text, description=text)
        verb.add_argument("--set", type=Path, default=SET, help=f"the replay set (default {SET})")
        if name != "check":
            verb.add_argument("--out", type=Path, required=True, help="the run's folder")
        if name == "run":
            verb.add_argument(
                "--pr", type=positive, action="append", help="only this case; repeatable"
            )
            verb.add_argument(
                "--jobs", type=positive, default=1, help="cases at a time (default 1)"
            )
            verb.add_argument(
                "--timeout",
                type=positive,
                default=3600,
                help="seconds a case may take (default 3600)",
            )
            verb.add_argument(
                "--source", help="where to fetch from (default: this checkout's origin)"
            )
        if name == "score":
            verb.add_argument(
                "--json", action="store_true", help="the figures and every case as JSON"
            )
    args = parser.parse_args(argv)
    if command and args.verb != "run":
        parser.error(f"{args.verb} takes no command")
    args.command = command
    try:
        data = load(args.set)
        if args.verb == "check":
            print(f"{args.set}: {len(data['cases'])} cases")
            return 0
        return run(data, args) if args.verb == "run" else score(data, args)
    except Refused as exc:
        print(f"verifier-replay: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
