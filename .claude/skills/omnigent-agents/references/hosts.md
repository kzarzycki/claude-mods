# Hosts, capacity and usage

Read for gate placement and host commands, usage totals, queue failures or a full host. A section or name cited here without a file is listed in the
index, [SKILL.md](../SKILL.md). A `scripts/` path is relative to this skill's folder.

`gate-host [--needs CAPABILITY...] [--exclude HOST]...` prints where a gate goes when the loop config's `placement` is `auto` (any other placement prints `STAY the loop config's placement is ..., not auto`): among the hosts automatic placement may pick (online, not `placement: manual`, without the `orchestration` capability, offering every capability `--needs` names, else the policy's `land.needs`), `PICK <host> here|far` for the one with a free gate slot (its `gate.<k>.lock` files, a far host's read by the holder pid each names) and the lowest load per core, judged by the same `host_capacity` a `start` uses, else `STAY <why>`, naming why each host was passed over (the gate stays where it started). A host on `--exclude` (name or id) is never chosen. `hosts [--json]` prints Omnigent's hosts with their generic metadata: with `--json`, `{"hosts": [{"name", "host_id", "status", "capabilities", "placement", "max_load"}, ...]}` (a missing `capabilities` reads `[]`, `placement` `auto`, `max_load` null), else one line a host; it exits 1 with one line on stderr when the server can't be read. `gate-run --host H [--checkout DIR] [--timeout S] -- <command...>` runs one command in that checkout's path on host H as a top-level session and exits with the command's `EXIT:` code (125 when it gave none); `approvals.py local-ci --record --place` calls both (#1139). `place-gate -- <command...>` (the gatekeeper's `local-ci --place` until #4680) runs a gate command where `gate-host` picks: on a far pick through `gate-run --host <pick> --checkout <this checkout>`, and its exit is returned; on this host, on `STAY`, a failed chooser or a far run that gave no result (exit 125), here, saying why in one `local-ci:` line. A lead passes the gatekeeper's `uv run <gatekeeper>/scripts/approvals.py local-ci --record`, which takes this host's gate slot when it stays here. `host-rows` prints Omnigent's host rows, checked as `match-hosts` and the heavy runs read them (`{"hosts": [...]}`, null when standalone): the file `LOOP_HOSTS_JSON` names, else `GET /v1/hosts` where `OMNIGENT_SERVER` is set or `~/.omnigent/config.yaml` exists; a row off its form (placement not `auto`/`manual`, capabilities no list, `max_load` not positive) exits 1 naming it, never read as a default. The gatekeeper reads no host rows: its `land.needs` checks only the environment it runs in (#4683). `match-hosts [--repo <owner/repo>] [--needs <tag>...] [--json]` (the gatekeeper's until #4680) is read-only: the environments whose capabilities hold every need (`--needs`, else the policy's `land.needs`), one name a line (`--json`: `{"repo", "needs", "matches": [{"name", "kind", "offers"}]}`): with Omnigent every host row in its order, else this host as `~/.agents/loop.local.yml`'s `host:` says, then `claude-cloud` (and `LOOP_CLOUD_KIND`'s route); a host offline, `placement: manual` or with the `orchestration` capability is never matched. Exit 0 when one matches; 1 naming the unmet needs, or the refusal when a capability, the policy, the host file or the host rows are invalid.

**Usage.** `python3 scripts/omnigent_agent.py usage [<session>...]` prints the tokens and cost of the session it
runs in and of each session named, one line each, read from each session's record (`usage_by_model`,
`total_cost_usd`), which totals its whole spawn tree, archived children included; then a `Tokens spent:
<tokens>, $<cost> (<n> session trees)` line for a PR body. Name only top-level sessions (a verifier on another
host, a cloud worker): a named session inside another named one's tree is skipped, not counted twice. A
session with no usage recorded, or one not read, is named `uncounted` and adds nothing. `GET /v1/usage`
gives the same tree cost per top-level session, but no tokens.
Below it, a child on this host that is not a top-level lead gets `LOOP_HEAVY_LOCK=<path>`, one
lock per lead (the runner's primary session, which a lead's workers and their children share;
`$LOOP_HEAVY_LOCK` when the caller has it), so a lead's parallel workers
take one heavy slot between them (the brief's host-run note says how a worker uses it); a session gets no environment from
its starter, so the path rides in the brief.

**A queue failure on the PR.** `scripts/queue_failure.py` reads a Mergify status comment and the failing jobs' logs: the `Queue failure` record on the PR comes from it (#2497), which a lead woken by its `sys_pr_watch` on `loop:dequeued` reads. A project that wants the record copies the pack's `.github/workflows/queue-failure.yml` with its setup step and sets, in that file, `SCRIPT` to where `queue_failure.py` sits on its default branch; the job needs `actions: read` (the job logs) and `pull-requests: write` (the record). It runs only for a comment of `mergify[bot]` on a PR, writes one record per comment for a dequeue over failing checks (`CHECKS_*`; a merge, a requeue and a dequeue for another reason write nothing), and runs the default branch's copy with no PR code. The record's first line is `Queue failure`; it holds the code, each failing check with its job link, the failing tests, and the comment it reports. A project with no Mergify queue never triggers it, and the job changes nothing there. Mergify's queue only: GitHub's own merge queue is not read.

**Host capacity.** `python3 scripts/omnigent_agent.py capacity` prints this host's idle CPU
share over about a second and its available memory, and exits 0 when it has room for another
session, 1 when not. It reads idle CPU, not the load average, which on macOS also counts threads
waiting on I/O and memory and reads several times too high; load per core decides only when idle
cannot be measured. `start` and `run` wait while the host the new session's load lands on has
none: the host `--host` names, else this one. A `claude-cloud` start is judged there on memory
alone (no `max_sessions` cap, and it isn't counted toward one), since its bridge is all that runs on the host and its work runs
in the VM: its line reads `cloud start, cpu not judged, …`, and on another host only
`/proc/meminfo` is read. A start is admitted when the memory it needs is free on that host: 250 MB for a cloud start (the bridge adds about
150 MB; 100 MB when joining an already-running shared runner reported by `GET /v1/hosts`, `OMNIGENT_SHARED_CLOUD_MIN_AVAILABLE_MB`), 1536 MB for a local agent, and the line reads `needs 250 MB, 7900 MB available`. `--needs-mb N` on `start`, `run` and
`claude-cloud-run` replaces the need for a task that knows better. `OMNIGENT_CLOUD_MIN_AVAILABLE_MB`, `OMNIGENT_CLOUD_MIN_AVAILABLE_MB_<HOST>`, a `GET /v1/hosts` record's `cloud_min_mb`, or a host row's `cloud_min_mb`
overrides a cloud start's need (in that order), `OMNIGENT_MIN_AVAILABLE_MB[_<HOST>]` or `min_mb` a local one's. On macOS, memory pressure warn refuses
a start that needs more than 512 MB, critical refuses every start. `capacity --cloud` judges a cloud start. They print `<host> over capacity, waiting: …` and fail after
`OMNIGENT_CAPACITY_WAIT_SECONDS` (default 600), since sessions on an overloaded host time out and
fail; a queue that would rather wait sets it longer. A host that had to wait has room only on two readings in a row,
printed as `<host> has room again: …`, and `start`'s retry after a brief that missed its confirm window waits the same
way first, so a saturated host is refused rather than given a second session that misses its brief too; a reading
that can't be read once the host was over is no room (#4778). Another host's `/proc/meminfo`
(`MemAvailable`) and `/proc/loadavg` are read through a live session on it (not archived, not
failed), newest first, up to 3; a host that can't be read (no live session, failed reads, or no
`/proc`, as on a Mac) starts unchecked with the line `<host>: load and memory not readable
(<why>); starting unchecked`. `capacity --host NAME|ID` judges another host the same way.
The limits are knobs set for the hardware: `OMNIGENT_MIN_CPU_IDLE` (percent, default 10),
`OMNIGENT_MAX_LOAD_PER_CORE` (default 4, the fallback) and `OMNIGENT_MIN_AVAILABLE_MB` (default
1536, a local start's need). On a Mac, swap in use is only printed, marked `(not counted)`, and memory
pressure and available memory decide; swap counts (max 4096 MB) when the pressure level can't be read, or when
`OMNIGENT_MAX_SWAP_MB` is set, which also sets the maximum. Per-host limits are in the script's `HOST_LIMITS` table, keyed by Omnigent host name, whose row
gives `min_mb` and `max_load` (the 1-minute load average, absolute, not per core; a missing
field takes the default): `cc-experiments` 2500 MB and load 40, `oz` load 10. Any host named `epic-*` (a burst box, 4 vCPU and 8 GB) has the `HOST_PREFIX_LIMITS` row
1500 MB, load 6 and `max_sessions` 12: a start is refused once the box has that many live sessions with a turn running or queued (idle and archived ones hold no slot),
counted from the session list (bridged `claude-cloud` sessions excluded), so it holds where load and memory can't be read. A row's
`max_load` decides another host's load in place of load per core, and on this host refuses on
top of the idle-CPU judgement. `OMNIGENT_MIN_AVAILABLE_MB_<HOST>` and `OMNIGENT_MAX_LOAD_<HOST>`
(the name upper-cased, `-` as `_`) override one row for a host start. A host's Omnigent record (`GET /v1/hosts`) that sets `max_load` beats both the variable and the row. On an orchestration host (one whose Omnigent `capabilities` include `orchestration`), `start` refuses any verifier and refuses an `antigravity-native` (`agy`) session unless it is a manager (a manager role file as its `--role`); on any other host that offers it, `agy` starts under the host's usual capacity guards. A
message `start`, `send` or `relay` posts is not failed when its POST times out on a slow
server: the history decides whether it landed, within `--confirm-seconds`.
`relay`, `send`, `status` and `report` take a session id or a unique prefix of one (the six
characters other tools print), looked up among every session you can see, archived ones
included; a prefix several sessions share fails, listing them.
