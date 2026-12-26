"""Timing spans for the gatekeeper's commands and the checks it runs, sent to an OTLP/HTTP collector when one is set.

`span` times its block and posts one span as OTLP/HTTP JSON when `$OTEL_EXPORTER_OTLP_ENDPOINT` is set, to
`<endpoint>/v1/traces` (`$OTEL_EXPORTER_OTLP_TRACES_ENDPOINT`, then used as written), with
`$OTEL_EXPORTER_OTLP_HEADERS`. Unset, it does nothing. A span joins the trace `$TRACEPARENT` names, and names itself
there while its block runs, so a command's steps and the processes they start nest under it.

Telemetry never changes a gate: a post gets TIMEOUT seconds, every failure is silent, and after one no more are tried
against that collector by this process, so a dead one costs a run that wait once. Attributes are names and exit codes,
never a command line or its output, which can carry a token. Stdlib only, and no other skill is imported."""

from __future__ import annotations

import contextlib
import json
import os
import re
import secrets
import threading
import time
import urllib.parse
import urllib.request
from collections.abc import Iterator
from contextvars import ContextVar
from typing import Any

COMMAND_SPAN = "gatekeeper.command"
STEP_SPAN = "gatekeeper.step"
TIMEOUT = 1.0  # seconds a collector gets, a whole post
WAITING = 3  # a command's exit code when it only waits
PARENT = "TRACEPARENT"  # W3C trace context: 00-<trace id>-<span id>-<flags>

COMMAND: ContextVar[str | None] = ContextVar("COMMAND", default=None)  # the command running now
DEAD: set[str] = set()  # collectors a post to which failed


class Span:
    """What the timed block reports: its exit code, and an outcome when the code doesn't say it."""

    exit_code: int | None = None
    outcome: str | None = None


def endpoint() -> str | None:
    base = os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT", "").strip()
    if not base:
        return None
    traces = os.environ.get("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT", "").strip()
    return traces or base.rstrip("/") + "/v1/traces"


def headers() -> dict[str, str]:
    """`$OTEL_EXPORTER_OTLP_HEADERS` (`key=value,key=value`, values percent-encoded) and the content type."""
    found = {}
    for pair in os.environ.get("OTEL_EXPORTER_OTLP_HEADERS", "").split(","):
        key, equals, value = pair.partition("=")
        if equals and key.strip():
            found[key.strip()] = urllib.parse.unquote(value.strip())
    return found | {"Content-Type": "application/json"}


def _attributes(values: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        {
            "key": key,
            "value": {"intValue": str(v)} if isinstance(v, int) else {"stringValue": str(v)},
        }
        for key, v in values.items()
        if v is not None
    ]


def _post(url: str, body: dict[str, Any]) -> None:
    sent = threading.Event()

    def send() -> None:
        # silent on purpose: a collector outage, a bad URL or header, a refusal: none reaches the gate
        with contextlib.suppress(Exception):
            request = urllib.request.Request(
                url, data=json.dumps(body).encode(), headers=headers(), method="POST"
            )
            with urllib.request.urlopen(request, timeout=TIMEOUT):
                sent.set()

    # a thread of its own bounds the whole post: urlopen's timeout is per socket operation and no limit on DNS
    with contextlib.suppress(Exception):
        sender = threading.Thread(target=send, daemon=True)
        sender.start()
        sender.join(TIMEOUT)
    if not sent.is_set():
        DEAD.add(url)


@contextlib.contextmanager
def span(name: str, command: str | None = None, step: str | None = None) -> Iterator[Span]:
    """Time the block as the span `name` (COMMAND_SPAN or STEP_SPAN). The block sets the yielded Span's `exit_code`;
    one that raises is an `error`. A step's `gatekeeper.command` is the command span's around it."""
    found = Span()
    url = endpoint()
    if not url:
        yield found
        return
    before = os.environ.get(PARENT)
    joined = re.fullmatch(r"00-([0-9a-f]{32})-([0-9a-f]{16})-[0-9a-f]{2}", before or "")
    trace_id = joined[1] if joined else secrets.token_hex(16)
    span_id = secrets.token_hex(8)
    os.environ[PARENT] = f"00-{trace_id}-{span_id}-01"
    held = COMMAND.set(command or COMMAND.get())
    started = time.time_ns()
    try:
        yield found
    except BaseException:
        found.outcome = "error"
        raise
    finally:
        ended = time.time_ns()
        command = COMMAND.get()
        COMMAND.reset(held)
        if before is None:
            os.environ.pop(PARENT, None)
        else:
            os.environ[PARENT] = before
        outcome = found.outcome
        if outcome is None:
            outcome = "ok" if found.exit_code == 0 else "failed"
            if name == COMMAND_SPAN and found.exit_code == WAITING:
                outcome = "waiting"
        record = {
            "traceId": trace_id,
            "spanId": span_id,
            **({"parentSpanId": joined[2]} if joined else {}),
            "name": name,
            "kind": 1,
            "startTimeUnixNano": str(started),
            "endTimeUnixNano": str(ended),
            "attributes": _attributes(
                {
                    "gatekeeper.command": command,
                    "gatekeeper.step": step,
                    "gatekeeper.exit_code": found.exit_code,
                    "gatekeeper.outcome": outcome,
                }
            ),
            "status": {"code": 2} if outcome in ("failed", "error", "timeout") else {},
        }
        if url not in DEAD:
            service = _attributes({"service.name": "gatekeeper"})
            scope = {"scope": {"name": "gatekeeper"}, "spans": [record]}
            _post(
                url,
                {"resourceSpans": [{"resource": {"attributes": service}, "scopeSpans": [scope]}]},
            )
