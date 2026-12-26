#!/usr/bin/env -S uv run -q --script
# /// script
# requires-python = ">=3.9"
# dependencies = ["PyYAML==6.0.3"]
# ///
"""CI job duration monitor and slow-job alerting via `gh api`.

  ci_duration.py --repo owner/repo [--window 24h] [--format markdown|json|prom]
  ci_duration.py --config budgets.yml [--window 24h] [--baseline-window 7d]

Queries GitHub Actions workflow runs, jobs, and steps via `gh api` (fetching current
and baseline windows separately, splitting ranges when hitting GitHub's 1000-run cap),
splits each job into queue wait (`started_at - created_at`) and execution time
(`completed_at - started_at`), excludes skipped/cancelled/neutral jobs from duration
percentiles and baselines while still counting their runner minutes, and alerts on YAML
budget breaches or >2x trailing-baseline regressions. Exit codes: 0 clean, 1 alert(s)
fired, 2 config/API error or truncated data. See SKILL.md for config format.
"""

from __future__ import annotations

import argparse
import collections
import dataclasses
import fnmatch
import json
import math
import re
import subprocess
import sys
from collections.abc import Callable, Iterable, Sequence
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

DEFAULT_WINDOW_HOURS = 24.0
DEFAULT_BASELINE_WINDOW_HOURS = 168.0
DEFAULT_REGRESSION_FACTOR = 2.0
DEFAULT_REGRESSION_MIN_SAMPLES = 2
DEFAULT_REGRESSION_MIN_DURATION_S = 10.0
DEFAULT_TOP_STEPS = 5
DEFAULT_MAX_RUNS_PER_REPO = 200
GITHUB_RUNS_SEARCH_CAP = 1000
MIN_RANGE_SPLIT_SECONDS = 60.0

# Completed jobs with these conclusions never ran to completion (or never ran at all), so
# including their 0s / truncated durations in p50/p95 or baselines would mask real slowdowns.
# Their actual execution time (e.g. a cancelled job) is still counted in runner minutes.
NON_DURATION_CONCLUSIONS = frozenset({"skipped", "cancelled", "neutral"})

ALLOWED_CONFIG_KEYS = frozenset(
    {
        "repos",
        "window_hours",
        "window",
        "baseline_window_hours",
        "baseline_window",
        "regression_factor",
        "regression_min_samples",
        "regression_min_duration_s",
        "top_steps",
        "budgets",
    }
)
ALLOWED_BUDGET_KEYS = frozenset(
    {
        "repo",
        "workflow",
        "job",
        "max_exec_seconds",
        "max_seconds",
        "max_queue_seconds",
        "max_wall_seconds",
    }
)

ApiRunner = Callable[[str], Any]


class MonitorError(RuntimeError):
    """Raised on configuration or GitHub API query errors."""


@dataclasses.dataclass(frozen=True)
class StepTiming:
    name: str
    number: int
    duration_s: float
    conclusion: str


@dataclasses.dataclass(frozen=True)
class JobRecord:
    repo: str
    workflow: str
    run_id: int
    job_id: int
    name: str
    status: str
    conclusion: str
    created_at: datetime
    started_at: datetime
    completed_at: datetime
    queue_wait_s: float
    exec_s: float
    wall_s: float
    runner_type: str
    labels: tuple[str, ...]
    html_url: str
    steps: tuple[StepTiming, ...]


@dataclasses.dataclass(frozen=True)
class BudgetRule:
    repo: str = "*"
    workflow: str = "*"
    job: str = "*"
    max_exec_seconds: float | None = None
    max_queue_seconds: float | None = None
    max_wall_seconds: float | None = None


@dataclasses.dataclass(frozen=True)
class MonitorConfig:
    repos: tuple[str, ...] = ()
    window_hours: float = DEFAULT_WINDOW_HOURS
    baseline_window_hours: float = DEFAULT_BASELINE_WINDOW_HOURS
    regression_factor: float = DEFAULT_REGRESSION_FACTOR
    regression_min_samples: int = DEFAULT_REGRESSION_MIN_SAMPLES
    regression_min_duration_s: float = DEFAULT_REGRESSION_MIN_DURATION_S
    top_steps: int = DEFAULT_TOP_STEPS
    budgets: tuple[BudgetRule, ...] = ()


@dataclasses.dataclass(frozen=True)
class Alert:
    kind: str  # "budget_breach" | "regression"
    repo: str
    workflow: str
    job: str
    message: str
    details: dict[str, Any]
    slowest_steps: tuple[dict[str, Any], ...] = ()


def parse_window_hours(raw: str | float) -> float:
    """Parse a lookback duration into hours (e.g. '24', '24h', '7d', '90m')."""
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        val = float(raw)
        if val < 0 or not math.isfinite(val):
            raise ValueError(f"invalid duration hours: {raw!r}")
        return val
    text = str(raw).strip().lower()
    match = re.fullmatch(r"(\d+(?:\.\d+)?)\s*([smhd]?)", text)
    if not match:
        raise ValueError(f"invalid duration {raw!r}; expected e.g. '24', '24h', '7d', '90m'")
    amount = float(match.group(1))
    unit = match.group(2) or "h"
    if not math.isfinite(amount) or amount < 0:
        raise ValueError(f"invalid duration {raw!r}")
    factors = {"s": 1.0 / 3600.0, "m": 1.0 / 60.0, "h": 1.0, "d": 24.0}
    return amount * factors[unit]


def parse_iso_utc(value: str | None) -> datetime | None:
    """Parse an ISO-8601 timestamp string into a UTC-aware datetime (Python 3.9+ safe)."""
    if not value or not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def classify_runner(labels: Iterable[str] | None) -> str:
    """Return 'self_hosted' if runner labels indicate a self-hosted runner, else 'github_hosted'."""
    if not labels:
        return "github_hosted"
    for label in labels:
        low = str(label).strip().lower()
        if low == "self-hosted" or low.startswith("self-hosted-"):
            return "self_hosted"
    return "github_hosted"


def is_duration_sample(job: JobRecord) -> bool:
    """Return True if `job` should be counted in duration percentiles, budgets, and baselines."""
    return job.conclusion.strip().lower() not in NON_DURATION_CONCLUSIONS


def percentile(values: Sequence[float], pct: float) -> float:
    """Linear-interpolated percentile over a sequence of floats (0.0 for empty)."""
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return float(ordered[0])
    pos = (pct / 100.0) * (len(ordered) - 1)
    lo = math.floor(pos)
    hi = math.ceil(pos)
    if lo == hi:
        return float(ordered[lo])
    frac = pos - lo
    return float(ordered[lo] + (ordered[hi] - ordered[lo]) * frac)


def _positive_float(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise MonitorError(f"config field {name!r} must be a finite number")
    num = float(value)
    if not math.isfinite(num) or num <= 0:
        raise MonitorError(f"config field {name!r} must be a finite number > 0")
    return num


def _non_negative_float(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise MonitorError(f"config field {name!r} must be a finite number")
    num = float(value)
    if not math.isfinite(num) or num < 0:
        raise MonitorError(f"config field {name!r} must be a finite number >= 0")
    return num


def _optional_positive_float(value: Any, name: str) -> float | None:
    if value is None:
        return None
    return _positive_float(value, name)


def load_config(path: Path) -> MonitorConfig:
    """Load and strictly validate a YAML monitor/budget configuration file."""
    try:
        import yaml
    except ImportError as exc:
        raise MonitorError(
            "PyYAML is required to load --config; run via `uv run` or install PyYAML"
        ) from exc

    try:
        raw_text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise MonitorError(f"cannot read config {path}: {exc}") from exc

    try:
        data = yaml.safe_load(raw_text)
    except yaml.YAMLError as exc:
        raise MonitorError(f"invalid YAML in {path}: {exc}") from exc

    if data is None:
        return MonitorConfig()
    if not isinstance(data, dict):
        raise MonitorError(f"config {path} must be a YAML mapping")

    unknown_top = sorted(str(k) for k in data if k not in ALLOWED_CONFIG_KEYS)
    if unknown_top:
        raise MonitorError(f"unknown config key(s) in {path}: {', '.join(unknown_top)}")

    repos_raw = data.get("repos", [])
    if repos_raw is None:
        repos_raw = []
    if not isinstance(repos_raw, list) or not all(isinstance(r, str) for r in repos_raw):
        raise MonitorError("config field 'repos' must be a list of 'owner/repo' strings")

    window_hours = DEFAULT_WINDOW_HOURS
    if "window_hours" in data and data["window_hours"] is not None:
        window_hours = _positive_float(data["window_hours"], "window_hours")
    elif "window" in data and data["window"] is not None:
        try:
            window_hours = parse_window_hours(data["window"])
        except ValueError as exc:
            raise MonitorError(str(exc)) from exc
        if window_hours <= 0:
            raise MonitorError("config field 'window' must be > 0")

    baseline_window_hours = DEFAULT_BASELINE_WINDOW_HOURS
    if "baseline_window_hours" in data and data["baseline_window_hours"] is not None:
        baseline_window_hours = _non_negative_float(
            data["baseline_window_hours"], "baseline_window_hours"
        )
    elif "baseline_window" in data and data["baseline_window"] is not None:
        try:
            baseline_window_hours = parse_window_hours(data["baseline_window"])
        except ValueError as exc:
            raise MonitorError(str(exc)) from exc

    regression_factor = DEFAULT_REGRESSION_FACTOR
    if "regression_factor" in data and data["regression_factor"] is not None:
        regression_factor = _positive_float(data["regression_factor"], "regression_factor")

    regression_min_samples = DEFAULT_REGRESSION_MIN_SAMPLES
    if "regression_min_samples" in data and data["regression_min_samples"] is not None:
        val = data["regression_min_samples"]
        if isinstance(val, bool) or not isinstance(val, int) or val < 1:
            raise MonitorError("config field 'regression_min_samples' must be an integer >= 1")
        regression_min_samples = val

    regression_min_duration_s = DEFAULT_REGRESSION_MIN_DURATION_S
    if "regression_min_duration_s" in data and data["regression_min_duration_s"] is not None:
        regression_min_duration_s = _non_negative_float(
            data["regression_min_duration_s"], "regression_min_duration_s"
        )

    top_steps = DEFAULT_TOP_STEPS
    if "top_steps" in data and data["top_steps"] is not None:
        val = data["top_steps"]
        if isinstance(val, bool) or not isinstance(val, int) or val < 1:
            raise MonitorError("config field 'top_steps' must be an integer >= 1")
        top_steps = val

    budgets_raw = data.get("budgets", [])
    if budgets_raw is None:
        budgets_raw = []
    if not isinstance(budgets_raw, list):
        raise MonitorError("config field 'budgets' must be a list of budget rules")

    budgets: list[BudgetRule] = []
    for idx, entry in enumerate(budgets_raw):
        if not isinstance(entry, dict):
            raise MonitorError(f"budgets[{idx}] must be a mapping")
        unknown_rule = sorted(str(k) for k in entry if k not in ALLOWED_BUDGET_KEYS)
        if unknown_rule:
            raise MonitorError(f"unknown key(s) in budgets[{idx}]: {', '.join(unknown_rule)}")
        repo_pat = str(entry.get("repo", "*"))
        wf_pat = str(entry.get("workflow", "*"))
        job_pat = str(entry.get("job", "*"))
        max_exec = _optional_positive_float(
            entry.get("max_exec_seconds", entry.get("max_seconds")),
            f"budgets[{idx}].max_exec_seconds",
        )
        max_queue = _optional_positive_float(
            entry.get("max_queue_seconds"), f"budgets[{idx}].max_queue_seconds"
        )
        max_wall = _optional_positive_float(
            entry.get("max_wall_seconds"), f"budgets[{idx}].max_wall_seconds"
        )
        if max_exec is None and max_queue is None and max_wall is None:
            raise MonitorError(
                f"budgets[{idx}] must set at least one of "
                "max_exec_seconds (or max_seconds), max_queue_seconds, max_wall_seconds"
            )
        budgets.append(
            BudgetRule(
                repo=repo_pat,
                workflow=wf_pat,
                job=job_pat,
                max_exec_seconds=max_exec,
                max_queue_seconds=max_queue,
                max_wall_seconds=max_wall,
            )
        )

    return MonitorConfig(
        repos=tuple(r.strip() for r in repos_raw if r.strip()),
        window_hours=window_hours,
        baseline_window_hours=baseline_window_hours,
        regression_factor=regression_factor,
        regression_min_samples=regression_min_samples,
        regression_min_duration_s=regression_min_duration_s,
        top_steps=top_steps,
        budgets=tuple(budgets),
    )


def default_gh_api(endpoint: str) -> Any:
    """Call `gh api --paginate --slurp <endpoint>` and parse its JSON response."""
    try:
        proc = subprocess.run(
            ["gh", "api", "--paginate", "--slurp", endpoint],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError as exc:
        raise MonitorError(f"failed to invoke gh: {exc}") from exc
    if proc.returncode != 0:
        err = proc.stderr.strip() or proc.stdout.strip() or f"exit {proc.returncode}"
        raise MonitorError(f"gh api {endpoint} failed: {err}")
    output = proc.stdout.strip()
    if not output:
        return []
    try:
        return json.loads(output)
    except json.JSONDecodeError as exc:
        raise MonitorError(f"gh api {endpoint} returned invalid JSON: {exc}") from exc


def _flatten_pages(payload: Any, key: str) -> list[dict[str, Any]]:
    """Extract item dicts from either a single response dict or a slurped list of page dicts."""
    items: list[dict[str, Any]] = []
    if isinstance(payload, dict):
        raw = payload.get(key, [])
        if isinstance(raw, list):
            items.extend(x for x in raw if isinstance(x, dict))
    elif isinstance(payload, list):
        for page in payload:
            if isinstance(page, dict) and key in page and isinstance(page[key], list):
                items.extend(x for x in page[key] if isinstance(x, dict))
            elif isinstance(page, dict):
                items.append(page)
    return items


def _payload_total_count(payload: Any) -> int | None:
    """Return `total_count` from a GitHub Actions list response (single dict or slurped pages)."""
    if isinstance(payload, dict) and isinstance(payload.get("total_count"), int):
        return int(payload["total_count"])
    if isinstance(payload, list) and payload and isinstance(payload[0], dict):
        tc = payload[0].get("total_count")
        if isinstance(tc, int):
            return int(tc)
    return None


def build_job_record(repo: str, workflow: str, raw: dict[str, Any]) -> JobRecord | None:
    """Parse a GitHub Actions job payload into a JobRecord; return None if incomplete."""
    if raw.get("status") != "completed":
        return None
    started_at = parse_iso_utc(raw.get("started_at"))
    completed_at = parse_iso_utc(raw.get("completed_at"))
    if started_at is None or completed_at is None:
        return None
    created_at = parse_iso_utc(raw.get("created_at")) or started_at

    queue_wait_s = max(0.0, (started_at - created_at).total_seconds())
    exec_s = max(0.0, (completed_at - started_at).total_seconds())
    wall_s = queue_wait_s + exec_s

    labels_raw = raw.get("labels") or []
    labels = tuple(str(x) for x in labels_raw if x is not None)
    runner_type = classify_runner(labels)

    steps: list[StepTiming] = []
    for raw_step in raw.get("steps") or []:
        if not isinstance(raw_step, dict):
            continue
        s_start = parse_iso_utc(raw_step.get("started_at"))
        s_end = parse_iso_utc(raw_step.get("completed_at"))
        if s_start is None or s_end is None:
            continue
        steps.append(
            StepTiming(
                name=str(raw_step.get("name") or "(unnamed step)"),
                number=int(raw_step.get("number") or 0),
                duration_s=max(0.0, (s_end - s_start).total_seconds()),
                conclusion=str(raw_step.get("conclusion") or ""),
            )
        )

    return JobRecord(
        repo=repo,
        workflow=workflow,
        run_id=int(raw.get("run_id") or 0),
        job_id=int(raw.get("id") or 0),
        name=str(raw.get("name") or "(unnamed job)"),
        status=str(raw.get("status") or ""),
        conclusion=str(raw.get("conclusion") or ""),
        created_at=created_at,
        started_at=started_at,
        completed_at=completed_at,
        queue_wait_s=queue_wait_s,
        exec_s=exec_s,
        wall_s=wall_s,
        runner_type=runner_type,
        labels=labels,
        html_url=str(raw.get("html_url") or ""),
        steps=tuple(steps),
    )


def _fetch_runs_range(
    repo: str,
    start: datetime,
    end: datetime,
    api_runner: ApiRunner,
    warnings: list[str],
    window_label: str,
) -> tuple[list[dict[str, Any]], bool]:
    """Fetch workflow runs in `[start, end]`, bisecting the range if GitHub's 1000-run cap is hit."""
    start_iso = start.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    end_iso = end.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    endpoint = f"repos/{repo}/actions/runs?created={start_iso}..{end_iso}&per_page=100"
    payload = api_runner(endpoint)
    runs = _flatten_pages(payload, "workflow_runs")
    total_count = _payload_total_count(payload)

    hit_cap = (
        total_count is not None and total_count > len(runs) and len(runs) >= GITHUB_RUNS_SEARCH_CAP
    )
    if hit_cap:
        span_s = (end - start).total_seconds()
        if span_s > MIN_RANGE_SPLIT_SECONDS:
            mid = start + timedelta(seconds=span_s / 2.0)
            left, left_trunc = _fetch_runs_range(
                repo, start, mid, api_runner, warnings, window_label
            )
            right, right_trunc = _fetch_runs_range(
                repo, mid, end, api_runner, warnings, window_label
            )
            seen: set[int] = set()
            merged: list[dict[str, Any]] = []
            for run in right + left:
                rid = int(run.get("id") or 0)
                if rid and rid in seen:
                    continue
                if rid:
                    seen.add(rid)
                merged.append(run)
            return merged, (left_trunc or right_trunc)
        warnings.append(
            f"{repo} ({window_label}): GitHub Actions search cap ({GITHUB_RUNS_SEARCH_CAP} runs) "
            f"hit in [{start_iso}..{end_iso}] ({len(runs)}/{total_count} runs fetched)"
        )
        return runs, True
    return runs, False


def fetch_repo_jobs(
    repo: str,
    since: datetime,
    until: datetime,
    api_runner: ApiRunner = default_gh_api,
    max_runs: int = DEFAULT_MAX_RUNS_PER_REPO,
    *,
    end_inclusive: bool = True,
    window_label: str = "window",
) -> tuple[list[JobRecord], bool, list[str]]:
    """Query completed workflow runs and their jobs for `repo` in `[since, until]` (or `[since, until)`)."""
    warnings: list[str] = []
    runs, truncated = _fetch_runs_range(repo, since, until, api_runner, warnings, window_label)

    completed_runs: list[dict[str, Any]] = []
    seen_ids: set[int] = set()
    for run in runs:
        if run.get("status") != "completed":
            continue
        rid = int(run.get("id") or 0)
        if rid and rid in seen_ids:
            continue
        run_created = parse_iso_utc(run.get("created_at"))
        if run_created is not None:
            if run_created < since:
                continue
            if end_inclusive and run_created > until:
                continue
            if not end_inclusive and run_created >= until:
                continue
        if rid:
            seen_ids.add(rid)
        completed_runs.append(run)

    total_completed = len(completed_runs)
    if max_runs > 0 and total_completed > max_runs:
        completed_runs = completed_runs[:max_runs]
        truncated = True
        warnings.append(
            f"{repo} ({window_label}): truncated to {max_runs} of {total_completed} completed runs "
            "(--max-runs-per-repo)"
        )

    records: list[JobRecord] = []
    for run in completed_runs:
        run_id = run.get("id")
        if not run_id:
            continue
        workflow = str(
            run.get("name") or run.get("path") or f"workflow-{run.get('workflow_id', 0)}"
        )
        jobs_endpoint = f"repos/{repo}/actions/runs/{run_id}/jobs?per_page=100"
        jobs_payload = api_runner(jobs_endpoint)
        for raw_job in _flatten_pages(jobs_payload, "jobs"):
            raw_job_with_run = raw_job if raw_job.get("run_id") else {**raw_job, "run_id": run_id}
            rec = build_job_record(repo, workflow, raw_job_with_run)
            if rec is not None:
                records.append(rec)
    return records, truncated, warnings


def top_slowest_steps(job: JobRecord, limit: int = DEFAULT_TOP_STEPS) -> list[dict[str, Any]]:
    """Return up to `limit` slowest steps of `job`, sorted descending by duration."""
    ordered = sorted(job.steps, key=lambda s: (-s.duration_s, s.number, s.name))
    return [
        {
            "name": step.name,
            "number": step.number,
            "duration_s": round(step.duration_s, 2),
            "conclusion": step.conclusion,
        }
        for step in ordered[:limit]
    ]


def match_budget(job: JobRecord, rules: Sequence[BudgetRule]) -> BudgetRule | None:
    """Resolve the effective budget for `job`: first matching rule wins independently per dimension."""
    max_exec: float | None = None
    max_queue: float | None = None
    max_wall: float | None = None
    matched_any = False
    for rule in rules:
        if (
            fnmatch.fnmatchcase(job.repo, rule.repo)
            and fnmatch.fnmatchcase(job.workflow, rule.workflow)
            and fnmatch.fnmatchcase(job.name, rule.job)
        ):
            matched_any = True
            if max_exec is None and rule.max_exec_seconds is not None:
                max_exec = rule.max_exec_seconds
            if max_queue is None and rule.max_queue_seconds is not None:
                max_queue = rule.max_queue_seconds
            if max_wall is None and rule.max_wall_seconds is not None:
                max_wall = rule.max_wall_seconds
    if not matched_any:
        return None
    return BudgetRule(
        repo=job.repo,
        workflow=job.workflow,
        job=job.name,
        max_exec_seconds=max_exec,
        max_queue_seconds=max_queue,
        max_wall_seconds=max_wall,
    )


def summarize_jobs(jobs: Sequence[JobRecord]) -> dict[str, Any]:
    """Compute p50/p95/max over real duration samples and runner minutes over all completed jobs."""
    duration_jobs = [j for j in jobs if is_duration_sample(j)]
    excluded_count = len(jobs) - len(duration_jobs)
    exec_vals = [j.exec_s for j in duration_jobs]
    queue_vals = [j.queue_wait_s for j in duration_jobs]
    wall_vals = [j.wall_s for j in duration_jobs]
    gh_minutes = sum(j.exec_s for j in jobs if j.runner_type == "github_hosted") / 60.0
    sh_minutes = sum(j.exec_s for j in jobs if j.runner_type == "self_hosted") / 60.0
    return {
        "count": len(duration_jobs),
        "excluded_count": excluded_count,
        "exec_p50_s": round(percentile(exec_vals, 50), 2),
        "exec_p95_s": round(percentile(exec_vals, 95), 2),
        "exec_max_s": round(max(exec_vals) if exec_vals else 0.0, 2),
        "queue_p50_s": round(percentile(queue_vals, 50), 2),
        "queue_p95_s": round(percentile(queue_vals, 95), 2),
        "queue_max_s": round(max(queue_vals) if queue_vals else 0.0, 2),
        "wall_p50_s": round(percentile(wall_vals, 50), 2),
        "wall_p95_s": round(percentile(wall_vals, 95), 2),
        "wall_max_s": round(max(wall_vals) if wall_vals else 0.0, 2),
        "github_hosted_minutes": round(gh_minutes, 2),
        "self_hosted_minutes": round(sh_minutes, 2),
        "total_runner_minutes": round(gh_minutes + sh_minutes, 2),
    }


def analyze_jobs(
    all_jobs: Sequence[JobRecord],
    config: MonitorConfig,
    now: datetime,
    repos: Sequence[str],
    *,
    truncated: bool = False,
    warnings: Sequence[str] = (),
) -> dict[str, Any]:
    """Partition jobs into current vs baseline windows, aggregate stats, and detect alerts."""
    window_start = now - timedelta(hours=config.window_hours)
    baseline_start = window_start - timedelta(hours=config.baseline_window_hours)

    current_jobs: list[JobRecord] = []
    baseline_jobs: list[JobRecord] = []
    for job in all_jobs:
        ts = job.completed_at
        if ts >= window_start:
            current_jobs.append(job)
        elif config.baseline_window_hours > 0 and baseline_start <= ts < window_start:
            baseline_jobs.append(job)

    by_repo_map: dict[str, list[JobRecord]] = collections.defaultdict(list)
    by_wf_map: dict[tuple[str, str], list[JobRecord]] = collections.defaultdict(list)
    by_job_map: dict[tuple[str, str, str], list[JobRecord]] = collections.defaultdict(list)
    base_job_map: dict[tuple[str, str, str], list[JobRecord]] = collections.defaultdict(list)

    for job in current_jobs:
        by_repo_map[job.repo].append(job)
        by_wf_map[(job.repo, job.workflow)].append(job)
        by_job_map[(job.repo, job.workflow, job.name)].append(job)
    for job in baseline_jobs:
        if is_duration_sample(job):
            base_job_map[(job.repo, job.workflow, job.name)].append(job)

    alerts: list[Alert] = []
    over_budget_by_key: collections.Counter[tuple[str, str, str]] = collections.Counter()

    current_duration_jobs = [j for j in current_jobs if is_duration_sample(j)]
    for job in sorted(
        current_duration_jobs, key=lambda j: (j.repo, j.workflow, j.name, -j.exec_s, j.job_id)
    ):
        rule = match_budget(job, config.budgets)
        if rule is None:
            continue
        reasons: list[str] = []
        if rule.max_exec_seconds is not None and job.exec_s > rule.max_exec_seconds:
            reasons.append(f"exec {job.exec_s:.1f}s > budget {rule.max_exec_seconds:.1f}s")
        if rule.max_queue_seconds is not None and job.queue_wait_s > rule.max_queue_seconds:
            reasons.append(f"queue {job.queue_wait_s:.1f}s > budget {rule.max_queue_seconds:.1f}s")
        if rule.max_wall_seconds is not None and job.wall_s > rule.max_wall_seconds:
            reasons.append(f"wall {job.wall_s:.1f}s > budget {rule.max_wall_seconds:.1f}s")
        if reasons:
            over_budget_by_key[(job.repo, job.workflow, job.name)] += 1
            steps = tuple(top_slowest_steps(job, config.top_steps))
            alerts.append(
                Alert(
                    kind="budget_breach",
                    repo=job.repo,
                    workflow=job.workflow,
                    job=job.name,
                    message=f"{job.repo} / {job.workflow} / {job.name}: {'; '.join(reasons)}",
                    details={
                        "run_id": job.run_id,
                        "job_id": job.job_id,
                        "html_url": job.html_url,
                        "exec_s": round(job.exec_s, 2),
                        "queue_wait_s": round(job.queue_wait_s, 2),
                        "wall_s": round(job.wall_s, 2),
                        "max_exec_seconds": rule.max_exec_seconds,
                        "max_queue_seconds": rule.max_queue_seconds,
                        "max_wall_seconds": rule.max_wall_seconds,
                        "runner_type": job.runner_type,
                    },
                    slowest_steps=steps,
                )
            )

    by_job_rows: list[dict[str, Any]] = []
    for key in sorted(by_job_map):
        repo, workflow, job_name = key
        group = by_job_map[key]
        duration_group = [j for j in group if is_duration_sample(j)]
        stats = summarize_jobs(group)
        base_group = base_job_map.get(key, [])
        baseline_p50 = (
            round(percentile([j.exec_s for j in base_group], 50), 2) if base_group else None
        )
        regression_ratio: float | None = None
        if duration_group and baseline_p50 is not None and baseline_p50 > 0:
            regression_ratio = round(stats["exec_p50_s"] / baseline_p50, 2)

        rule = match_budget(group[0], config.budgets)
        budget_info = (
            {
                "max_exec_seconds": rule.max_exec_seconds,
                "max_queue_seconds": rule.max_queue_seconds,
                "max_wall_seconds": rule.max_wall_seconds,
            }
            if rule is not None
            else None
        )

        if (
            duration_group
            and baseline_p50 is not None
            and baseline_p50 > 0
            and len(base_group) >= config.regression_min_samples
            and stats["exec_p50_s"] >= config.regression_min_duration_s
            and stats["exec_p50_s"] > config.regression_factor * baseline_p50
        ):
            slowest_instance = max(duration_group, key=lambda j: (j.exec_s, j.job_id))
            ratio = stats["exec_p50_s"] / baseline_p50
            alerts.append(
                Alert(
                    kind="regression",
                    repo=repo,
                    workflow=workflow,
                    job=job_name,
                    message=(
                        f"{repo} / {workflow} / {job_name}: exec p50 {stats['exec_p50_s']:.1f}s "
                        f"is {ratio:.2f}x baseline {baseline_p50:.1f}s "
                        f"(>{config.regression_factor:g}x)"
                    ),
                    details={
                        "current_p50_s": stats["exec_p50_s"],
                        "baseline_p50_s": baseline_p50,
                        "ratio": round(ratio, 2),
                        "threshold_factor": config.regression_factor,
                        "current_samples": len(duration_group),
                        "baseline_samples": len(base_group),
                    },
                    slowest_steps=tuple(top_slowest_steps(slowest_instance, config.top_steps)),
                )
            )

        by_job_rows.append(
            {
                "repo": repo,
                "workflow": workflow,
                "job": job_name,
                **stats,
                "baseline_count": len(base_group),
                "baseline_p50_s": baseline_p50,
                "regression_ratio": regression_ratio,
                "budget": budget_info,
                "over_budget_count": over_budget_by_key[key],
            }
        )

    by_workflow_rows = [
        {"repo": repo, "workflow": workflow, **summarize_jobs(by_wf_map[(repo, workflow)])}
        for repo, workflow in sorted(by_wf_map)
    ]

    repo_names = sorted(set(repos) | set(by_repo_map))
    by_repo_rows = [
        {"repo": repo, **summarize_jobs(by_repo_map.get(repo, []))} for repo in repo_names
    ]

    overall = summarize_jobs(current_jobs)
    baseline_duration_count = sum(len(v) for v in base_job_map.values())
    budget_breaches = sum(1 for a in alerts if a.kind == "budget_breach")
    regressions = sum(1 for a in alerts if a.kind == "regression")

    return {
        "generated_at": now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "window_hours": config.window_hours,
        "baseline_window_hours": config.baseline_window_hours,
        "repos": list(repo_names),
        "warnings": list(warnings),
        "summary": {
            "total_jobs": overall["count"],
            "excluded_jobs": overall["excluded_count"],
            "baseline_jobs": baseline_duration_count,
            "truncated": bool(truncated),
            "alert_count": len(alerts),
            "budget_breaches": budget_breaches,
            "regressions": regressions,
            "github_hosted_minutes": overall["github_hosted_minutes"],
            "self_hosted_minutes": overall["self_hosted_minutes"],
            "total_runner_minutes": overall["total_runner_minutes"],
        },
        "by_repo": by_repo_rows,
        "by_workflow": by_workflow_rows,
        "by_job": by_job_rows,
        "alerts": [
            {
                "kind": a.kind,
                "repo": a.repo,
                "workflow": a.workflow,
                "job": a.job,
                "message": a.message,
                "details": a.details,
                "slowest_steps": list(a.slowest_steps),
            }
            for a in alerts
        ],
    }


def _fmt_sec(value: float | None) -> str:
    if value is None:
        return "-"
    return f"{value:.1f}s"


def format_markdown(report: dict[str, Any]) -> str:
    """Render the duration monitor report as human-readable Markdown."""
    s = report["summary"]
    lines = [
        "# CI Job Duration Report",
        "",
        f"- **Generated:** {report['generated_at']}",
        f"- **Window:** {report['window_hours']:g}h (baseline: {report['baseline_window_hours']:g}h)",
        (
            f"- **Repos:** {len(report['repos'])} | **Jobs:** {s['total_jobs']} "
            f"(excluded skipped/cancelled: {s['excluded_jobs']}) | "
            f"**Alerts:** {s['alert_count']} "
            f"({s['budget_breaches']} budget, {s['regressions']} regression)"
        ),
        (
            f"- **Runner minutes burned:** {s['total_runner_minutes']:.2f}m "
            f"(GitHub-hosted: {s['github_hosted_minutes']:.2f}m, "
            f"self-hosted: {s['self_hosted_minutes']:.2f}m)"
        ),
        "",
    ]

    if report.get("warnings"):
        lines.extend(["## Warnings", ""])
        for warning in report["warnings"]:
            lines.append(f"- {warning}")
        lines.append("")

    lines.extend(["## Alerts", ""])

    alerts = report["alerts"]
    if not alerts:
        lines.append("No budget breaches or regressions detected.")
    else:
        for alert in alerts:
            tag = "BUDGET BREACH" if alert["kind"] == "budget_breach" else "REGRESSION"
            lines.append(f"- **[{tag}]** {alert['message']}")
            details = alert["details"]
            if alert["kind"] == "budget_breach":
                link = f" ({details['html_url']})" if details.get("html_url") else ""
                lines.append(
                    f"  - Split: queue `{details['queue_wait_s']:.1f}s` + "
                    f"exec `{details['exec_s']:.1f}s` = wall `{details['wall_s']:.1f}s` "
                    f"[{details['runner_type']}]{link}"
                )
            steps = alert.get("slowest_steps") or []
            if steps:
                step_parts = [f"`{st['name']}` ({st['duration_s']:.1f}s)" for st in steps]
                lines.append(f"  - Top slowest steps: {', '.join(step_parts)}")

    lines.extend(["", "## Per-Repo Summary", ""])
    if not report["by_repo"]:
        lines.append("_No repositories queried._")
    else:
        lines.extend(
            [
                (
                    "| Repo | Jobs | Exec p50 | Exec p95 | Exec max | Queue p50 | Queue p95 | "
                    "GH-hosted (m) | Self-hosted (m) | Total (m) |"
                ),
                "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
            ]
        )
        for row in report["by_repo"]:
            lines.append(
                f"| {row['repo']} | {row['count']} | {_fmt_sec(row['exec_p50_s'])} | "
                f"{_fmt_sec(row['exec_p95_s'])} | {_fmt_sec(row['exec_max_s'])} | "
                f"{_fmt_sec(row['queue_p50_s'])} | {_fmt_sec(row['queue_p95_s'])} | "
                f"{row['github_hosted_minutes']:.2f} | {row['self_hosted_minutes']:.2f} | "
                f"{row['total_runner_minutes']:.2f} |"
            )

    lines.extend(["", "## Per-Workflow Summary", ""])
    if not report["by_workflow"]:
        lines.append("_No completed workflows in window._")
    else:
        lines.extend(
            [
                (
                    "| Repo | Workflow | Jobs | Exec p50 | Exec p95 | Exec max | Queue p95 | "
                    "GH-hosted (m) | Self-hosted (m) |"
                ),
                "|---|---|---:|---:|---:|---:|---:|---:|---:|",
            ]
        )
        for row in report["by_workflow"]:
            lines.append(
                f"| {row['repo']} | {row['workflow']} | {row['count']} | "
                f"{_fmt_sec(row['exec_p50_s'])} | {_fmt_sec(row['exec_p95_s'])} | "
                f"{_fmt_sec(row['exec_max_s'])} | {_fmt_sec(row['queue_p95_s'])} | "
                f"{row['github_hosted_minutes']:.2f} | {row['self_hosted_minutes']:.2f} |"
            )

    lines.extend(["", "## Per-Job Summary", ""])
    if not report["by_job"]:
        lines.append("_No completed jobs in window._")
    else:
        lines.extend(
            [
                (
                    "| Repo | Workflow | Job | Jobs | Exec p50 | Exec p95 | Exec max | "
                    "Queue p50 | Baseline p50 | Ratio | Over Budget | Minutes |"
                ),
                "|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
            ]
        )
        for row in report["by_job"]:
            ratio = (
                f"{row['regression_ratio']:.2f}x" if row["regression_ratio"] is not None else "-"
            )
            lines.append(
                f"| {row['repo']} | {row['workflow']} | {row['job']} | {row['count']} | "
                f"{_fmt_sec(row['exec_p50_s'])} | {_fmt_sec(row['exec_p95_s'])} | "
                f"{_fmt_sec(row['exec_max_s'])} | {_fmt_sec(row['queue_p50_s'])} | "
                f"{_fmt_sec(row['baseline_p50_s'])} | {ratio} | {row['over_budget_count']} | "
                f"{row['total_runner_minutes']:.2f} |"
            )

    return "\n".join(lines) + "\n"


def format_json(report: dict[str, Any]) -> str:
    """Render the duration monitor report as pretty-printed JSON."""
    return json.dumps(report, indent=2, sort_keys=False) + "\n"


def _prom_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


def _prom_labels(pairs: Sequence[tuple[str, str]]) -> str:
    inner = ",".join(f'{k}="{_prom_escape(v)}"' for k, v in pairs)
    return "{" + inner + "}"


def format_prom(report: dict[str, Any]) -> str:
    """Render the duration monitor report in Prometheus text exposition format."""
    lines: list[str] = []

    lines.append("# HELP ci_job_exec_duration_seconds Job execution duration in seconds.")
    lines.append("# TYPE ci_job_exec_duration_seconds gauge")
    for row in report["by_job"]:
        base = [("repo", row["repo"]), ("workflow", row["workflow"]), ("job", row["job"])]
        for stat_label, key in (
            ("0.5", "exec_p50_s"),
            ("0.95", "exec_p95_s"),
            ("max", "exec_max_s"),
        ):
            lbl = _prom_labels([*base, ("stat", stat_label)])
            lines.append(f"ci_job_exec_duration_seconds{lbl} {row[key]}")

    lines.append("# HELP ci_job_queue_wait_seconds Job queue wait time in seconds.")
    lines.append("# TYPE ci_job_queue_wait_seconds gauge")
    for row in report["by_job"]:
        base = [("repo", row["repo"]), ("workflow", row["workflow"]), ("job", row["job"])]
        for stat_label, key in (
            ("0.5", "queue_p50_s"),
            ("0.95", "queue_p95_s"),
            ("max", "queue_max_s"),
        ):
            lbl = _prom_labels([*base, ("stat", stat_label)])
            lines.append(f"ci_job_queue_wait_seconds{lbl} {row[key]}")

    lines.append("# HELP ci_job_count Completed jobs in the lookback window.")
    lines.append("# TYPE ci_job_count gauge")
    for row in report["by_job"]:
        lbl = _prom_labels(
            [("repo", row["repo"]), ("workflow", row["workflow"]), ("job", row["job"])]
        )
        lines.append(f"ci_job_count{lbl} {row['count']}")

    lines.append("# HELP ci_runner_minutes_burned Runner minutes burned in the lookback window.")
    lines.append("# TYPE ci_runner_minutes_burned gauge")
    for row in report["by_workflow"]:
        for rtype, key in (
            ("github_hosted", "github_hosted_minutes"),
            ("self_hosted", "self_hosted_minutes"),
        ):
            lbl = _prom_labels(
                [("repo", row["repo"]), ("workflow", row["workflow"]), ("runner_type", rtype)]
            )
            lines.append(f"ci_runner_minutes_burned{lbl} {row[key]}")

    lines.append("# HELP ci_job_budget_breaches_total Over-budget job instances in the window.")
    lines.append("# TYPE ci_job_budget_breaches_total gauge")
    for row in report["by_job"]:
        lbl = _prom_labels(
            [("repo", row["repo"]), ("workflow", row["workflow"]), ("job", row["job"])]
        )
        lines.append(f"ci_job_budget_breaches_total{lbl} {row['over_budget_count']}")

    lines.append(
        "# HELP ci_job_regression_ratio Ratio of current exec p50 to trailing baseline p50."
    )
    lines.append("# TYPE ci_job_regression_ratio gauge")
    for row in report["by_job"]:
        if row["regression_ratio"] is not None:
            lbl = _prom_labels(
                [("repo", row["repo"]), ("workflow", row["workflow"]), ("job", row["job"])]
            )
            lines.append(f"ci_job_regression_ratio{lbl} {row['regression_ratio']}")

    lines.append("# HELP ci_job_alert_active Active CI duration alerts (1 = firing).")
    lines.append("# TYPE ci_job_alert_active gauge")
    seen_alerts: set[tuple[str, str, str, str]] = set()
    for alert in report["alerts"]:
        akey = (alert["repo"], alert["workflow"], alert["job"], alert["kind"])
        if akey in seen_alerts:
            continue
        seen_alerts.add(akey)
        lbl = _prom_labels(
            [
                ("repo", alert["repo"]),
                ("workflow", alert["workflow"]),
                ("job", alert["job"]),
                ("kind", alert["kind"]),
            ]
        )
        lines.append(f"ci_job_alert_active{lbl} 1")

    return "\n".join(lines) + "\n"


def run_monitor(
    config: MonitorConfig,
    repos: Sequence[str],
    now: datetime | None = None,
    api_runner: ApiRunner = default_gh_api,
    max_runs_per_repo: int = DEFAULT_MAX_RUNS_PER_REPO,
) -> dict[str, Any]:
    """Fetch current and baseline windows separately for `repos` and produce the report dict."""
    ref_now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    try:
        window_start = ref_now - timedelta(hours=config.window_hours)
        baseline_start = window_start - timedelta(hours=config.baseline_window_hours)
    except OverflowError as exc:
        raise MonitorError(f"window duration out of range: {exc}") from exc

    all_jobs: list[JobRecord] = []
    truncated = False
    warnings: list[str] = []
    seen_job_ids: set[tuple[str, int]] = set()

    for repo in repos:
        cur_jobs, cur_trunc, cur_warn = fetch_repo_jobs(
            repo=repo,
            since=window_start,
            until=ref_now,
            api_runner=api_runner,
            max_runs=max_runs_per_repo,
            end_inclusive=True,
            window_label="current",
        )
        truncated = truncated or cur_trunc
        warnings.extend(cur_warn)
        for j in cur_jobs:
            key = (j.repo, j.job_id)
            if j.job_id and key in seen_job_ids:
                continue
            if j.job_id:
                seen_job_ids.add(key)
            all_jobs.append(j)

        if config.baseline_window_hours > 0:
            base_jobs, base_trunc, base_warn = fetch_repo_jobs(
                repo=repo,
                since=baseline_start,
                until=window_start,
                api_runner=api_runner,
                max_runs=max_runs_per_repo,
                end_inclusive=False,
                window_label="baseline",
            )
            truncated = truncated or base_trunc
            warnings.extend(base_warn)
            for j in base_jobs:
                key = (j.repo, j.job_id)
                if j.job_id and key in seen_job_ids:
                    continue
                if j.job_id:
                    seen_job_ids.add(key)
                all_jobs.append(j)

    return analyze_jobs(
        all_jobs=all_jobs,
        config=config,
        now=ref_now,
        repos=repos,
        truncated=truncated,
        warnings=warnings,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Monitor GitHub Actions CI job durations, queue wait, and slow-job alerts."
    )
    parser.add_argument(
        "--repo",
        action="append",
        dest="repos",
        default=[],
        metavar="OWNER/REPO",
        help="Repository to inspect (repeatable; overrides repos in --config when given).",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help="YAML config file with repos, budgets, and regression thresholds.",
    )
    parser.add_argument(
        "--window",
        default=None,
        help="Lookback window (e.g. 24, 24h, 7d; default: 24h or config value).",
    )
    parser.add_argument(
        "--baseline-window",
        default=None,
        help="Trailing baseline window prior to --window for regression detection (default: 7d).",
    )
    parser.add_argument(
        "--now",
        default=None,
        help="Override reference UTC timestamp (ISO-8601, e.g. 2026-06-15T12:00:00Z).",
    )
    parser.add_argument(
        "--format",
        choices=("markdown", "json", "prom"),
        default="markdown",
        help="Output format (default: markdown).",
    )
    parser.add_argument(
        "--top-steps",
        type=int,
        default=None,
        help=f"Number of slowest steps to list per offending job (default: {DEFAULT_TOP_STEPS}).",
    )
    parser.add_argument(
        "--max-runs-per-repo",
        type=int,
        default=DEFAULT_MAX_RUNS_PER_REPO,
        help=(
            "Max completed workflow runs fetched per repo per window "
            f"(0 = unlimited; default: {DEFAULT_MAX_RUNS_PER_REPO})."
        ),
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Optional file path to write the rendered output instead of stdout.",
    )
    parser.add_argument(
        "--no-fail-on-alert",
        action="store_true",
        help="Exit 0 even when budget breaches or regressions are detected.",
    )
    parser.add_argument(
        "--allow-truncated",
        action="store_true",
        help="Do not exit 2 when run fetching is truncated by --max-runs-per-repo or API caps.",
    )
    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    api_runner: ApiRunner = default_gh_api,
    now: datetime | None = None,
) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    try:
        config = load_config(args.config) if args.config else MonitorConfig()
        window_hours = config.window_hours
        if args.window is not None:
            window_hours = parse_window_hours(args.window)
            if window_hours <= 0:
                raise MonitorError("--window must be > 0")
        baseline_window_hours = config.baseline_window_hours
        if args.baseline_window is not None:
            baseline_window_hours = parse_window_hours(args.baseline_window)
        top_steps = config.top_steps
        if args.top_steps is not None:
            if args.top_steps < 1:
                raise MonitorError("--top-steps must be >= 1")
            top_steps = args.top_steps
        if args.max_runs_per_repo < 0:
            raise MonitorError("--max-runs-per-repo must be >= 0")

        ref_now = now
        if args.now is not None:
            parsed_now = parse_iso_utc(args.now)
            if parsed_now is None:
                raise MonitorError(f"invalid --now timestamp: {args.now!r}")
            ref_now = parsed_now

        effective_config = dataclasses.replace(
            config,
            window_hours=window_hours,
            baseline_window_hours=baseline_window_hours,
            top_steps=top_steps,
        )

        repos = [r.strip() for r in args.repos if r.strip()] or list(effective_config.repos)
        if not repos:
            raise MonitorError(
                "no repositories specified; pass --repo OWNER/REPO or set repos in --config"
            )

        report = run_monitor(
            config=effective_config,
            repos=repos,
            now=ref_now,
            api_runner=api_runner,
            max_runs_per_repo=args.max_runs_per_repo,
        )

        formatters = {
            "markdown": format_markdown,
            "json": format_json,
            "prom": format_prom,
        }
        rendered = formatters[args.format](report)

        if args.output is not None:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(rendered, encoding="utf-8")
        else:
            sys.stdout.write(rendered)
    except (MonitorError, ValueError, OverflowError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    for warning in report.get("warnings", []):
        print(f"warning: {warning}", file=sys.stderr)

    if report["alerts"] and not args.no_fail_on_alert:
        return 1
    if report["summary"]["truncated"] and not args.allow_truncated:
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
