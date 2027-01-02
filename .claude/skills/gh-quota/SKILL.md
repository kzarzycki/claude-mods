---
name: gh-quota
description: Name who spends a GitHub account's API quota (logging gh shim, per-caller report, measured calls/min) and monitor GitHub Actions CI job durations, queue wait vs execution time, runner minutes, budget breaches, and >2x duration regressions. Use when the account's rate limit empties early, to name the next burn, or to track and alert on slow CI jobs.
metadata:
  requires: "gh>=2.48 python3 uv"
---

# gh-quota

One GitHub account has one REST bucket (and one GraphQL bucket) shared by every machine and
session logged in as it, so a burn shows only as an empty bucket: nothing says who spent it.
The shim makes each machine keep its own count, and the report names the caller.

## Files

- [scripts/gh](scripts/gh), the logging shim. Installed ahead of the real gh on `PATH`, it
  appends one tab-separated line per call to its log and then `exec`s the real gh with the
  same arguments and streams, so gh's stdout, stderr and exit code never change (except on
  macOS when the login keychain is locked and no token env var or plain-text `hosts.yml`
  token is set for `github.com`, where the guard refuses with exit 1 instead of hanging in
  `securityd`). It makes no
  GitHub call, so a call's `X-RateLimit-*` headers are not logged: read the bucket with `rate`
  below. Its own cost is a few forks (`date`, `hostname`, `ps`, `sed`), about 30-50 ms a call.
  - Line: UTC time, host, session (the `OMNIGENT_SESSION_ID` and
    `OMNIGENT_RUNNER_PRIMARY_SESSION_ID` ids, no other env value), cwd, parent command (and,
    when the parent is a shell, the command that ran it), gh arguments cut to 400 characters,
    with GitHub tokens, `Authorization:` headers, `secret`/`variable set` values and fields
    named for a token, secret, password, key or auth masked.
  - A PR created inside an Omnigent session (`gh pr create`, or `gh api` with a POST to
    `repos/<owner>/<repo>/pulls`) is added to that session's `omni.pr` label through the
    `omnigent-agents` skill's `omnigent_agent.py own-pr`, so a helper that opens its PR after it
    started is still tied to it. gh's stdout and exit code stay as they are; a PR that could not
    be recorded gets one line on stderr naming the command to run. Nothing is recorded outside a
    session, on a terminal, or for a `curl`. The driver is `$GH_QUOTA_OMNIGENT`, else the copy
    `install` found in its own tree, else one under `~/.agents/skills`, `~/.claude/skills` or `~/pack`.
  - Log: `$GH_QUOTA_LOG`, else `${XDG_STATE_HOME:-~/.local/state}/gh-quota/calls.log`.
  - Real gh: `$GH_QUOTA_REAL`, else the first gh on `PATH` that is not a copy of the shim. A
    failure to write the log never stops the call.
  - macOS keychain guard: skips non-Darwin hosts, `GH_TOKEN`/`GITHUB_TOKEN`, commands that do
    not need a keychain read (`--version`, `version`, `--help`, trailing `-h`, `help`, `config`,
    `completion`, `auth login`), and plain-text `oauth_token` entries under `github.com:` in
    `hosts.yml`. Otherwise it probes `security find-generic-password -s gh:github.com -w` (output
    discarded) under an exclusive sibling flock (`<lock_file>.probe.lock`) so concurrent calls
    do not stampede. On timeout or exit 36 it records a backoff timestamp in
    `$GH_QUOTA_KEYCHAIN_LOCK_FILE` (default `${XDG_STATE_HOME:-~/.local/state}/gh-quota/keychain-locked`,
    shared with `cloud-run`'s `claude_environments.py`) and refuses with exit 1; timeout and
    backoff durations are `$GH_QUOTA_KEYCHAIN_TIMEOUT` (default `5`s) and
    `$GH_QUOTA_KEYCHAIN_BACKOFF` (default `60`s). Unexpected errors inside the guard fail open
    to the real `gh`.
  - A real gh that is a script may be a launcher that looks `gh` up on `PATH` again. It runs with
    every shim folder off its `PATH` (so with whatever else is in that folder); if it calls back into
    the shim anyway, the call is counted once and goes to the next gh, and a chain more than 8 deep
    exits 127. A `gh` that a script wrapper's gh runs itself (an alias or extension) is therefore not
    logged; under a binary gh it is. `rate` runs the first gh that is not the shim, a launcher included.
- [scripts/gh_quota.py](scripts/gh_quota.py), the installer and reports:
  - `install [--dir DIR]` copies the shim to `DIR/gh` (default `~/.local/bin`), refuses to
    overwrite a real gh, and exits 1 naming the fix when `DIR` is not ahead of the real gh on
    `PATH`, since the shim then never runs. Run it again after an upgrade of this skill.
  - `report [--minutes N] [LOG ...] [--counts FILE ...]` prints calls per caller (host,
    session, parent command, each script path cut to its file name) over the last N minutes
    (default 60), with calls/min and each caller's top gh commands, PR numbers and SHAs
    folded and the method kept (`api POST repos/o/r/pulls/N/reviews`).
  - `counts [--minutes N] [LOG ...]` prints the same tally as tab-separated lines, small
    enough to post in a report or comment from a machine whose log no one else reads (a cloud
    VM); `report --counts FILE` adds such files into one ranking.
  - `rate [--minutes N] [--every S] [--bucket core|graphql]` reads the `X-RateLimit-*` headers of
    a real call (`gh api user`, or a one-field GraphQL query), a refused one included, every S seconds
    (default 60) for N minutes (default 10), and prints the account's spend in calls/min, across a
    reset too. Each sample costs up to one call, left out of the total. A step between two windows
    whose count grew counts nothing (a reply from another bucket looks the same), so the rate errs
    low. Being the account's spend, it counts every machine, logged or not.
  - `gh api rate_limit` costs no quota but can disagree with the counter GitHub enforces: it can show
    most of the bucket left while every call is refused. Read headers (`gh api -i user`) to know what
    is left.
- [scripts/ci_duration.py](scripts/ci_duration.py), the GitHub Actions CI job duration monitor and
  slow-job alert script (run via `uv run` when using `--config`):
  - Queries completed workflow runs, jobs, and steps via `gh api --paginate --slurp` across
    `--repo OWNER/REPO` (repeatable) or `repos:` in `--config <yaml>`. Current (`--window`,
    default `24h`) and trailing baseline (`--baseline-window`, default `7d`) windows are queried
    separately and bisected automatically if a range hits GitHub's 1000-run search cap, so a busy
    window never starves the baseline.
  - Splits each job into **queue wait time** (`started_at - created_at`) and **execution time**
    (`completed_at - started_at`), separates GitHub-hosted vs self-hosted runner minutes from job
    labels, computes per-repo / per-workflow / per-job p50, p95, and max, and lists the top slowest
    steps for over-budget or regressed jobs. Jobs with conclusion `skipped`, `cancelled`, or
    `neutral` are excluded from duration percentiles, budgets, and baselines so they cannot mask
    regressions, while their execution time is still counted in runner minutes burned.
  - Budget rules in `budgets:` match globs on `repo`, `workflow`, and `job`; the first matching
    rule wins **independently per dimension** (`max_exec_seconds`/`max_seconds`,
    `max_queue_seconds`, `max_wall_seconds`), so a wildcard queue rule never shadows a specific
    exec rule. Unknown config keys and non-finite numbers are rejected.
  - Emits `--format markdown|json|prom` (Prometheus textfile metrics) and exits `0` when clean,
    `1` when any budget rule or `> 2x` trailing-baseline p50 regression is breached
    (`--no-fail-on-alert` keeps exit `0`), or `2` on config/API/I/O errors or truncated run
    fetches (`--allow-truncated` suppresses exit `2` on truncation while keeping the warning).

## CI duration config (`--config`)

```yaml
repos:
  - example/app
window_hours: 24
baseline_window_hours: 168
regression_factor: 2.0
regression_min_samples: 2
regression_min_duration_s: 10.0
top_steps: 5
budgets:
  - repo: "*"
    job: "*metadata*"
    max_exec_seconds: 45
  - repo: "example/app"
    workflow: "CI"
    job: "lint*"
    max_exec_seconds: 60
    max_queue_seconds: 30
```

## Naming a burn

1. Install the shim on every machine that runs gh as the account, and in each cloud session
   (`gh_quota.py install`, with its folder ahead of the real gh). A cloud environment can do it
   in its setup script, so its sessions need no step: fetch the two files at a pinned commit,
   check their sums, keep them in `~/.local/share/gh-quota` and run `install` there, as this
   repo's `.agents/scripts/cloud-setup.sh` does.
2. Let it log while the burn runs, at least 10 minutes.
3. Run `gh_quota.py report --minutes 10` on each machine; from a cloud session, post
   `gh_quota.py counts --minutes 10` where the machine that ranks them can read it, and rank
   all of them with `report --counts`.
4. Compare the logged total with `gh_quota.py rate --minutes 10`: a rate well above the
   logged calls means a caller the shim does not see, such as a `curl` to `api.github.com`,
   a library's own HTTP client, or a machine without the shim.
