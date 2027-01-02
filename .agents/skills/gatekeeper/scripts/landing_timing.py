"""Where a landed PR's time went (#5659), kept on GitHub alone, so it needs no collector.

Each gate step run, passing or not, is pushed as its own small ref (`push_run`): `refs/loop/run/<tree>-<id>`, or the
`loop-run/` branch where the session may only push branches. Its commit has an empty tree and no parent, and its
message is `[skip ci]` (the branch must start no workflow) and then the run as JSON. When the PR lands, `land` gathers the PR's runs into one timing entry and posts it as a
PR comment (`comment_body`) before it deletes the PR's records; `loop_metrics.py` reads that comment.

An entry names no machine, since a PR comment may be public: `runner` is the record's `cloud/linux` or
`host/non-linux`, and `host` is a short hash of the machine's name (`host_id`), which tells machines apart. It hides
the name from a reader, not from one who guesses it, and machines with one name (cloud VMs may) share an id.
Stdlib only."""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import subprocess
import time
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

MARKER = "<!-- loop-timing -->"
RUN_REF = "refs/loop/run/{}"
RUN_BRANCH = "refs/heads/loop-run/{}"
# the file a GATEKEEPER_RUN_PREFIX (the resources package's `heavy`) writes its queue wait to, in seconds
WAIT_FILE = "GATEKEEPER_WAIT_FILE"
RUN_AGE = 30 * 24 * 60 * 60  # a run of a PR that never landed is deleted after this long
MAX_RUNS = 200  # the newest runs an entry keeps, so its comment stays within GitHub's limit
Git = Callable[..., str]


def host_id(name: str) -> str:
    """A short, stable id of the machine called `name`, which is not itself posted."""
    return hashlib.sha256(name.encode()).hexdigest()[:8]


def read_wait(path: Path, prefixed: bool) -> int | None:
    """The seconds a run waited for a machine: what its prefix wrote to `path`; 0 with no prefix, since nothing
    queued it; else None, unknown."""
    try:
        return round(float(path.read_text().split()[-1]))
    except (OSError, ValueError, IndexError):
        return None if prefixed else 0


def push_run(git: Git, remote: str, run: dict[str, Any], tree: str, env: dict[str, str]) -> None:
    """Push `run` of a step on `tree` to `remote`. Raises CalledProcessError when both names are refused."""
    empty = subprocess.run(
        ["git", "mktree"], input="", check=True, capture_output=True, text=True
    ).stdout.strip()
    commit = subprocess.run(
        [
            "git",
            "commit-tree",
            empty,
            "-m",
            "loop step run [skip ci]",
            "-m",
            json.dumps(run | {"tree": tree}, sort_keys=True),
        ],
        check=True,
        capture_output=True,
        text=True,
        env=os.environ | env,
    ).stdout.strip()
    name = f"{tree}-{secrets.token_hex(6)}"
    try:
        git("push", "-q", "--no-verify", remote, f"{commit}:{RUN_REF.format(name)}")
    except subprocess.CalledProcessError:
        git("push", "-q", "--no-verify", remote, f"{commit}:{RUN_BRANCH.format(name)}")


def read_runs(git: Git, remote: str) -> list[tuple[str, int, dict[str, Any]]]:
    """Every run `remote` holds, as (its ref there, when its commit was made, the run)."""
    git(
        "fetch",
        "-q",
        "--prune",
        "--no-tags",
        remote,
        f"+{RUN_REF.format('*')}:refs/loop/runs-ref/*",
        f"+{RUN_BRANCH.format('*')}:refs/loop/runs-branch/*",
    )
    raw = git(
        "for-each-ref",
        "--format=%(refname)%00%(committerdate:unix)%00%(contents)%00",
        "refs/loop/runs-ref/",
        "refs/loop/runs-branch/",
    )
    parts = raw.split("\0")
    found = []
    for at in range(0, len(parts) - 2, 3):
        mirror, when, body = parts[at].lstrip("\n"), parts[at + 1], parts[at + 2]
        if mirror.startswith("refs/loop/runs-ref/"):
            target = RUN_REF.format(mirror.removeprefix("refs/loop/runs-ref/"))
        else:
            target = RUN_BRANCH.format(mirror.removeprefix("refs/loop/runs-branch/"))
        try:
            run = json.loads(body.partition("\n\n")[2])
        except ValueError:
            continue
        if isinstance(run, dict) and when.isdigit():
            found.append((target, int(when), run))
    return found


def of_pull(
    runs: list[tuple[str, int, dict[str, Any]]],
    heads: Iterable[str],
    trees: Iterable[str],
    branch: str,
    opened: str,
    number: int,
) -> list[tuple[str, int, dict[str, Any]]]:
    """The runs of one PR: on one of its commits or their trees, on its branch since it was opened (a head since
    force-pushed away), or a combined run that held it."""
    heads, trees = set(heads), set(trees)
    return [
        one
        for one in runs
        if one[2].get("head") in heads
        or one[2].get("tree") in trees
        or (one[2].get("branch") == branch and str(one[2].get("at", "")) >= opened)
        or number in (one[2].get("pulls") or ())
    ]


def entry(
    opened: str,
    merged: str,
    verdicts: list[dict[str, Any]] | None,
    commits: list[str] | None,
    runs: Iterable[dict[str, Any]],
    proofs: Iterable[str] = (),
) -> dict[str, Any]:
    """A landed PR's timing entry. `proof` is when its last proof arrived: the newest of `proofs` (its records), a
    passing run and a satisfied verdict; None when it has none."""
    fields = ("step", "head", "runner", "host", "seconds", "slot_wait", "result", "at")
    kept = sorted(
        (
            {key: run.get(key) for key in fields}
            # a `batch-run` run is on the combined commit, which is no new head of this PR
            | ({"combined": True} if run.get("pulls") else {})
            for run in runs
        ),
        key=lambda run: str(run["at"]),
    )[-MAX_RUNS:]
    proved = [*proofs]
    proved += [run["at"] for run in kept if run["result"] == "passed"]
    proved += [verdict["at"] for verdict in verdicts or [] if verdict["satisfied"]]
    return {
        "v": 1,
        "opened": opened,
        "merged": merged,
        "proof": max((at for at in proved if at and at <= merged), default=None),
        "verdicts": verdicts,
        "commits": None if commits is None else sorted(commits),
        "runs": kept,
    }


def comment_body(found: dict[str, Any]) -> str:
    data = json.dumps(found, separators=(",", ":"), sort_keys=True)
    return (
        f"{MARKER}\nLanding timing: {len(found['runs'])} step run(s)\n\n"
        f"<details><summary>Data</summary>\n\n```json\n{data}\n```\n\n</details>\n"
    )


def aged(runs: list[tuple[str, int, dict[str, Any]]]) -> list[str]:
    """The refs of runs old enough to delete though no PR of theirs landed."""
    cutoff = time.time() - RUN_AGE
    return [ref for ref, when, _ in runs if when < cutoff]
