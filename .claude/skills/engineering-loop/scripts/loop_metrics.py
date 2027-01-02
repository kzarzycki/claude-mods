#!/usr/bin/env -S uv run -q --script
# /// script
# requires-python = ">=3.9"
# dependencies = []
# ///
"""loop-metrics: one weekly number pair per repo, so a migration that makes the loop slower or dearer shows
within a week (#2233, part of #2143). Read-only: it prints and posts nothing.

    uv run scripts/loop_metrics.py <owner/repo> [<owner/repo> ...] --since <YYYY-MM-DD> [--prs]

One line per repo for the 7 days from `--since`, with the 7 days before it beside it:

    owner/repo 2026-11-17..2026-11-23: merged 12, median ready->merged 1h12m, runner-min/PR 34.5 | week before 2026-11-10..2026-11-16: merged 9, ...

- merged: PRs merged in the week.
- median ready->merged: from the PR's last `ready_for_review` event (else its creation, when it was never a
  draft) to its merge.
- runner-min/PR: the sum of job durations (every attempt of a rerun counted) of every run on the PR's heads,
  on its queue entries and on the push of its merge commit, divided by the merged PRs. A queue batch (a
  Mergify draft PR from a `mergify/merge-queue/` branch) tests several PRs: its minutes split evenly over
  the batch's PRs that merged in the two weeks, and a line that holds such minutes says
  `batch minutes split evenly`.

- merged with no record: `merged with no record N of M` counts the merged PRs whose head's `land` status says
  `Landed: no record` (N) among those whose status names a record (`Landed: record <name>`) or says none (M, #2310). A
  record ref is deleted at landing, so `land` writes that status first; a PR landed before it did, or merged another
  way (the queue, the UI), has no such status and is left out of M, which the line says: `(K unread)`.
- reverts: merged PRs titled `Revert`, counted from the merged-PR search already made.
- red-nights: red-nightly issues (`Nightly red since ...`, one search) created in the week whose body names the
  number of a merged PR (`#<n>`).

After them the line says where the week's time went, from the timing entry `land` posts on each PR it lands (#5659,
gatekeeper's landing_timing.py): the mean per merged PR of `review`, `fixing`, `checks`, `waiting for a machine`,
`waiting to land` and `unknown`, which add up to the mean ready->merged time; the step runs and minutes per PR with an
entry; and how often a step ran more than once for one PR. At each moment the first of these that applies is counted:
a step was running (checks, or waiting for a machine during its queue wait); a red verdict or failed run had no new
commit and no run on another head yet (fixing); the last proof had arrived (waiting to land); a verdict was still to come (review); else unknown.
A phase no entry can tell is printed `unknown`, never 0; its time is in `unknown`. A PR landed before `land` kept
entries is all `unknown`. `--prs` adds one such line per merged PR.

A repo with no Actions workflows is skipped with a line that says so.

Quota, per repo: one search for the two weeks' merged PRs (a page per 100), one search for the queue-batch
PRs, one for the red-nightly issues, one `pulls/<n>` and one `commits/<head>/status` call per merged PR (its final
head's `land` status), one `timeline` call per merged PR (the only source of its ready events, heads and merge commit; never
per job), the runs listing in bulk, one day at a time (`created=<d>..<d>`, a page per 100 runs, indexed here by
`head_sha`; from the oldest merged PR's creation, at most 14 days before the two weeks, to the day after the
week's end), one comments listing per merged PR of the week (its timing entry), and one jobs listing per attributed run (`filter=all`, so every attempt). The runs listing serves
1000 results at most for a query and then answers empty pages without an error: a day with more runs than were
paged exits 1 naming the day, never a figure that is too low. A failed API call exits 1 naming the call.
Needs `gh`, nothing else.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import statistics
import subprocess
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable

BATCH_PREFIX = "mergify/merge-queue/"
PR_NUMBER = re.compile(r"#(\d+)")
RUNS_CAP = 1000  # what the runs listing serves for one query, however many pages are asked
LOOKBACK_DAYS = 14  # how far before the two weeks a PR's earlier heads are searched for runs
Gh = Callable[[str], Any]


def real_gh(path: str) -> Any:
    """`gh api <path>` as JSON; a failure that is not a client error (HTTP 4xx: a server error, a cut connection) is retried twice."""
    for attempt in range(3):
        out = subprocess.run(["gh", "api", path], capture_output=True, text=True, check=False)
        if out.returncode == 0:
            return json.loads(out.stdout)
        message = out.stderr.strip() or out.stdout.strip()
        if attempt == 2 or "HTTP 4" in message:
            raise RuntimeError(f"gh api {path}: {message}")
        time.sleep(2 * (attempt + 1))
    raise AssertionError("unreachable")


def parse_time(text: str) -> dt.datetime:
    return dt.datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)


def pages(gh: Gh, path: str, key: str | None = None) -> list[Any]:
    """Every item of a paginated listing (`key` names the list inside an object), 100 a page."""
    sep = "&" if "?" in path else "?"
    items: list[Any] = []
    page = 1
    while True:
        body = gh(f"{path}{sep}per_page=100&page={page}")
        chunk = body[key] if key else body
        items.extend(chunk)
        if len(chunk) < 100:
            return items
        page += 1


def has_actions(gh: Gh, repo: str) -> bool:
    """Whether the repo has Actions workflows. An API error raises: only a real empty answer is "no Actions"."""
    return gh(f"repos/{repo}/actions/workflows?per_page=1").get("total_count", 0) > 0


def runs_of_day(gh: Gh, repo: str, day: dt.date) -> list[dict[str, Any]]:
    """Every run created on `day`. The listing serves at most RUNS_CAP results for a query and then answers empty
    pages without an error, so a day whose `total_count` passes what was paged raises, naming the day."""
    runs: list[dict[str, Any]] = []
    page = 1
    while True:
        body = gh(f"repos/{repo}/actions/runs?created={day}..{day}&per_page=100&page={page}")
        runs.extend(body["workflow_runs"])
        if len(body["workflow_runs"]) < 100:
            break
        page += 1
    if body.get("total_count", len(runs)) > len(runs):
        raise RuntimeError(
            f"runs created on {day}: {body['total_count']} exist but the listing serves {len(runs)} "
            f"(its cap is {RUNS_CAP}), so the runner-minutes would be too low; narrow the window"
        )
    return runs


def merged_prs(gh: Gh, repo: str, first: dt.date, last: dt.date) -> dict[int, dict[str, Any]]:
    query = f"repo:{repo} is:pr is:merged merged:{first}..{last}"
    found = pages(gh, "search/issues?q=" + query.replace(" ", "+"), "items")
    return {
        item["number"]: {
            "title": item.get("title") or "",
            "created": parse_time(item["created_at"]),
            "merged": parse_time(item["pull_request"]["merged_at"]),
        }
        for item in found
        if (item.get("pull_request") or {}).get("merged_at")
    }


def batches(gh: Gh, repo: str, first: dt.date) -> dict[int, list[int]]:
    """Queue-batch draft PR number -> the PR numbers its body names."""
    query = f"repo:{repo} is:pr head:{BATCH_PREFIX} updated:>={first}"
    found = pages(gh, "search/issues?q=" + query.replace(" ", "+"), "items")
    return {
        item["number"]: sorted(
            {int(n) for n in PR_NUMBER.findall(item.get("body") or "")} - {item["number"]}
        )
        for item in found
    }


def read_timeline(gh: Gh, repo: str, number: int) -> dict[str, Any]:
    ready = None
    shas: set[str] = set()
    for event in pages(gh, f"repos/{repo}/issues/{number}/timeline"):
        kind = event.get("event")
        if kind == "ready_for_review":
            when = parse_time(event["created_at"])
            ready = when if ready is None or when > ready else ready
        elif kind == "committed" and event.get("sha"):
            shas.add(event["sha"])
        elif kind in ("head_ref_force_pushed", "merged") and event.get("commit_id"):
            shas.add(event["commit_id"])
    return {"ready": ready, "shas": shas}


LAND_RECORD = re.compile(r"^Landed: (no record|record \S+)")


def landed_without_record(gh: Gh, repo: str, number: int) -> bool | None:
    """Whether the merged PR's final head's newest `land` status says `Landed: no record` (True) or names a record
    (False); None when it says neither (a head landed before `land` wrote it, or merged another way)."""
    head = gh(f"repos/{repo}/pulls/{number}")["head"]["sha"]
    for each in gh(f"repos/{repo}/commits/{head}/status").get("statuses", []):
        if each.get("context") == "land":
            found = LAND_RECORD.match(each.get("description") or "")
            return found.group(1) == "no record" if found else None
    return None


TIMING = "<!-- loop-timing -->"
PHASES = ("review", "fixing", "checks", "waiting for a machine", "waiting to land", "unknown")
TRUSTED = ("OWNER", "MEMBER", "COLLABORATOR")


def timing_entry(gh: Gh, repo: str, number: int) -> dict[str, Any] | None:
    """The newest readable timing entry on the PR, from a writer of the repo or its Actions bot (anyone can comment on
    a public repo); None for a PR with none."""
    for note in reversed(pages(gh, f"repos/{repo}/issues/{number}/comments")):
        body = note.get("body") or ""
        trusted = note.get("author_association") in TRUSTED or (
            (note.get("user") or {}).get("login") == "github-actions[bot]"
        )
        if body.startswith(TIMING) and trusted and "```json\n" in body:
            try:
                return json.loads(body.split("```json\n", 1)[1].split("\n```", 1)[0])
            except ValueError:
                continue
    return None


def phases(
    entry: dict[str, Any] | None, ready: dt.datetime, merged: dt.datetime
) -> dict[str, float | None]:
    """Seconds of each of PHASES between `ready` and `merged`; None for one the entry can't tell. The known ones add up
    to the whole time."""
    total = max((merged - ready).total_seconds(), 0.0)
    unknown = dict.fromkeys(PHASES, None) | {"unknown": total}
    if entry is None:
        return unknown
    runs = entry.get("runs") or []
    verdicts = entry.get("verdicts")
    commits = sorted(parse_time(at) for at in entry.get("commits") or [])
    spans: list[tuple[int, str, dt.datetime, dt.datetime]] = []  # (priority, phase, from, to)
    waits_known = bool(runs)
    for run in runs:
        end = parse_time(run["at"])
        start = end - dt.timedelta(seconds=run["seconds"])
        wait = run.get("slot_wait")
        if wait is None:
            waits_known = False
            spans.append((0, "unknown", start, end))
            continue
        ran = start + dt.timedelta(seconds=min(wait, run["seconds"]))
        spans.append((0, "waiting for a machine", start, ran))
        spans.append((0, "checks", ran, end))
    reds = [(parse_time(r["at"]), r.get("head")) for r in runs if r["result"] == "failed"]
    reds += [
        (parse_time(v["at"]), v.get("head"))
        for v in verdicts or []
        if not v["satisfied"] and v["at"]
    ]
    starts = [
        (parse_time(r["at"]) - dt.timedelta(seconds=r["seconds"]), r.get("head"))
        for r in runs
        if not r.get("combined")  # on the combined commit, so its head says nothing of a fix
    ]
    for red, head in reds:
        # a rebase rewrites the commits' dates, so the first run on another head bounds the fix too
        ends = [at for at in commits if at > red]
        ends += [at for at, other in starts if at > red and head and other and other != head]
        fixed = min(ends, default=None)
        if fixed is not None:
            spans.append((1, "fixing", red, fixed))
    proof = parse_time(entry["proof"]) if entry.get("proof") else None
    if proof is not None:
        spans.append((2, "waiting to land", proof, merged))
    if verdicts:
        last = max((parse_time(v["at"]) for v in verdicts if v["at"]), default=None)
        if last is not None:
            spans.append((3, "review", ready, last))
    cuts = sorted(
        {ready, merged} | {at for _, _, a, b in spans for at in (a, b) if ready < at < merged}
    )
    found = dict.fromkeys(PHASES, 0.0)
    for a, b in zip(cuts, cuts[1:]):
        covering = [span for span in spans if span[2] <= a and span[3] >= b]
        phase = min(covering, key=lambda span: span[0])[1] if covering else "unknown"
        found[phase] += (b - a).total_seconds()
    known = {
        "review": bool(verdicts),
        "fixing": bool(runs) and verdicts is not None and bool(commits),
        "checks": bool(runs) and waits_known,
        "waiting for a machine": waits_known,
        "waiting to land": proof is not None,
        "unknown": True,
    }
    result: dict[str, float | None] = {}
    for phase in PHASES:
        result[phase] = found[phase] if known[phase] else None
        if not known[phase]:
            found["unknown"] += found[phase]
    result["unknown"] = found["unknown"]
    return result


def phase_text(rows: list[dict[str, Any]]) -> str:
    """The mean of each phase per PR in `rows`: a PR whose phase is unknown has that time in `unknown`, so the phases
    add up to the mean total."""
    if not rows:
        return "phases: no merged PR"
    parts = []
    for phase in PHASES:
        values = [r["phases"][phase] for r in rows if r["phases"][phase] is not None]
        if not values:
            parts.append(f"{phase} unknown")
            continue
        text = f"{phase} {duration(sum(values) / len(rows))}"
        parts.append(
            text if len(values) == len(rows) else f"{text} (known for {len(values)} of {len(rows)})"
        )
    total = duration(sum(r["seconds"] for r in rows) / len(rows))
    timed = [r["entry"] for r in rows if r["entry"] is not None and r["entry"].get("runs")]
    if not timed:
        runs = "step runs/PR unknown, step minutes/PR unknown, steps run more than once unknown"
    else:
        every = [run for entry in timed for run in entry["runs"]]
        counts = [
            count
            for entry in timed
            for count in Counter(run["step"] for run in entry["runs"]).values()
        ]
        runs = (
            f"step runs/PR {len(every) / len(timed):.1f}, "
            f"step minutes/PR {sum(run['seconds'] for run in every) / 60 / len(timed):.1f}, "
            f"steps run more than once {sum(c > 1 for c in counts)} of {len(counts)}"
        )
        if len(timed) < len(rows):
            runs += f" (from {len(timed)} of {len(rows)} PRs)"
    return f"mean time per PR {total} = {', '.join(parts)}; {runs}"


def red_nights(gh: Gh, repo: str, first: dt.date) -> list[dict[str, Any]]:
    query = f'repo:{repo} is:issue "Nightly red since" in:title created:>={first}'
    found = pages(gh, "search/issues?q=" + query.replace(" ", "+"), "items")
    return [
        {
            "created": parse_time(i["created_at"]),
            "names": {int(n) for n in PR_NUMBER.findall(i.get("body") or "")},
        }
        for i in found
    ]


def job_minutes(gh: Gh, repo: str, run_id: int) -> float:
    total = 0.0
    for job in pages(gh, f"repos/{repo}/actions/runs/{run_id}/jobs?filter=all", "jobs"):
        if job.get("started_at") and job.get("completed_at"):
            total += (
                parse_time(job["completed_at"]) - parse_time(job["started_at"])
            ).total_seconds() / 60
    return total


def collect(gh: Gh, repo: str, since: dt.date) -> dict[str, Any]:
    """Per merged PR (the week and the week before): merged-at, ready->merged seconds, runner-minutes."""
    first, last = since - dt.timedelta(days=7), since + dt.timedelta(days=6)
    prs = merged_prs(gh, repo, first, last)
    batch_prs = batches(gh, repo, first)
    with ThreadPoolExecutor(8) as pool:  # the same calls, 8 at a time
        timelines = dict(zip(prs, pool.map(lambda n: read_timeline(gh, repo, n), prs)))
        norecord = dict(zip(prs, pool.map(lambda n: landed_without_record(gh, repo, n), prs)))
        week = [n for n in prs if prs[n]["merged"].date() >= since]
        entries = dict(zip(week, pool.map(lambda n: timing_entry(gh, repo, n), week)))
    owner_of_sha: dict[str, set[int]] = {}
    for number, timeline in timelines.items():
        for sha in timeline["shas"]:
            owner_of_sha.setdefault(sha, set()).add(number)
    runs: list[dict[str, Any]] = []
    if prs:
        # a day at a time, from the oldest merged PR's creation (at most LOOKBACK_DAYS before the two weeks) to the
        # day after the week's end, when its merge commit's push run still lands
        floor = max(
            min(p["created"] for p in prs.values()).date() - dt.timedelta(days=1),
            first - dt.timedelta(days=LOOKBACK_DAYS),
        )
        day = floor
        while day <= last + dt.timedelta(days=1):
            runs += runs_of_day(gh, repo, day)
            day += dt.timedelta(days=1)
    minutes = {n: 0.0 for n in prs}
    batched = False
    attributed: list[tuple[dict[str, Any], set[int], set[int]]] = []
    for run in runs:
        owners = set(owner_of_sha.get(run.get("head_sha", ""), ()))
        share: set[int] = set()
        for pull in run.get("pull_requests") or []:
            number = pull["number"]
            if number in prs:
                owners.add(number)
            elif number in batch_prs:
                share |= {n for n in batch_prs[number] if n in prs}
        if owners or share:
            attributed.append((run, owners, share))
    with ThreadPoolExecutor(8) as pool:  # one jobs listing per attributed run, 8 at a time
        spent = list(pool.map(lambda item: job_minutes(gh, repo, item[0]["id"]), attributed))
    for (_run, owners, share), used in zip(attributed, spent):
        for number in owners:
            minutes[number] += used
        for number in share:
            minutes[number] += used / len(share)
            batched = True
    nights = red_nights(gh, repo, since - dt.timedelta(days=7))
    rows = []
    for number, pr in prs.items():
        ready = timelines[number]["ready"] or pr["created"]
        rows.append(
            {
                "number": number,
                "merged": pr["merged"],
                "seconds": (pr["merged"] - ready).total_seconds(),
                "minutes": minutes[number],
                "revert": pr["title"].lstrip().lower().startswith("revert"),
                "no_record": norecord[number],
                "entry": entries.get(number),
                "phases": phases(entries.get(number), ready, pr["merged"]),
            }
        )
    return {"rows": rows, "batched": batched, "nights": nights, "merged_numbers": set(prs)}


def duration(seconds: float) -> str:
    whole = round(seconds)
    hours, rest = divmod(whole, 3600)
    mins = rest // 60
    return f"{hours}h{mins:02d}m" if hours else f"{mins}m"


def no_record(rows: list[dict[str, Any]]) -> str:
    read = [r for r in rows if r["no_record"] is not None]
    text = f"merged with no record {sum(r['no_record'] for r in read)} of {len(read)}"
    return text + (f" ({len(rows) - len(read)} unread)" if len(read) < len(rows) else "")


def summary(rows: list[dict[str, Any]], red_nights: int) -> str:
    quality = f"{no_record(rows)}, red-nights {red_nights}"
    if not rows:
        return f"merged 0, reverts 0, {quality}"
    median = duration(statistics.median(r["seconds"] for r in rows))
    per_pr = sum(r["minutes"] for r in rows) / len(rows)
    return (
        f"merged {len(rows)}, median ready->merged {median}, runner-min/PR {per_pr:.1f}, "
        f"reverts {sum(r['revert'] for r in rows)}, {quality}"
    )


def line(gh: Gh, repo: str, since: dt.date, each: bool = False) -> str:
    if not has_actions(gh, repo):
        return f"{repo}: skipped, no Actions workflows"
    data = collect(gh, repo, since)
    week = [r for r in data["rows"] if since <= r["merged"].date() < since + dt.timedelta(days=7)]
    before = [r for r in data["rows"] if since - dt.timedelta(days=7) <= r["merged"].date() < since]
    prior = since - dt.timedelta(days=7)

    def nights(first: dt.date, end: dt.date) -> int:
        return sum(
            1
            for n in data["nights"]
            if first <= n["created"].date() < end and n["names"] & data["merged_numbers"]
        )

    one = since + dt.timedelta(days=6)
    text = f"{repo} {since}..{one}: " + summary(week, nights(since, since + dt.timedelta(days=7)))
    text += f" | week before {prior}..{since - dt.timedelta(days=1)}: " + summary(
        before, nights(prior, since)
    )
    if data["batched"]:
        text += " (batch minutes split evenly across each queue batch's PRs)"
    text += f" | where the week's time went: {phase_text(week)}"
    if each:
        for row in sorted(week, key=lambda r: r["number"]):
            text += f"\n{repo}#{row['number']}: {phase_text([row])}"
    return text


def main(argv: list[str] | None = None, gh: Gh = real_gh) -> int:
    parser = argparse.ArgumentParser(
        prog="loop-metrics",
        description="Weekly ready->merged time and runner-minutes per merged PR.",
    )
    parser.add_argument("repos", nargs="+", metavar="owner/repo")
    parser.add_argument(
        "--since",
        required=True,
        type=dt.date.fromisoformat,
        help="first day of the week, YYYY-MM-DD",
    )
    parser.add_argument("--prs", action="store_true", help="also one line of phases per merged PR")
    args = parser.parse_args(argv)
    code = 0
    for repo in args.repos:
        try:
            print(line(gh, repo, args.since, args.prs))
        except RuntimeError as error:
            print(f"{repo}: error, {error}", file=sys.stderr)
            code = 1
    return code


if __name__ == "__main__":
    sys.exit(main())
