"""The verifier-verdict span: `record verdict` reports a pass to an OTLP/HTTP collector, when one is configured.

`emit` posts one `verifier.verdict` span (named by `$GATEKEEPER_VERDICT_SPAN_NAME` when set, its attributes by `$GATEKEEPER_VERDICT_ATTRIBUTES`, since the name a collector keys on is
its deployment's, and this skill names no agent runner) as OTLP/HTTP JSON to `$OTEL_EXPORTER_OTLP_ENDPOINT/v1/traces`
(`$OTEL_EXPORTER_OTLP_TRACES_ENDPOINT` wins, used as written). With neither set it does nothing. It is best effort: a
short timeout, and every failure is one stderr warning, never an exception, since a collector outage must not stop a
verdict from being recorded. Stdlib only, and no other skill is imported, so the gatekeeper stays below the planes that
read the span."""

from __future__ import annotations

import json
import os
import secrets
import sys
import time
import urllib.request
from typing import Any

SPAN = "verifier.verdict"  # the default; a deployment whose collector keys on another name sets SPAN_ENV
SPAN_ENV = "GATEKEEPER_VERDICT_SPAN_NAME"
ATTRS_ENV = "GATEKEEPER_VERDICT_ATTRIBUTES"  # a JSON object: each attribute key above -> the name to send it under
SERVICE = "gatekeeper"
TIMEOUT = 3.0  # seconds a collector gets, a whole post


def endpoint(env: dict[str, str] | None = None) -> str | None:
    env = os.environ if env is None else env
    if traces := env.get("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT", "").strip():
        return traces
    if base := env.get("OTEL_EXPORTER_OTLP_ENDPOINT", "").strip():
        return base.rstrip("/") + "/v1/traces"
    return None


def _value(value: Any) -> dict[str, Any]:
    if isinstance(value, bool):
        return {"boolValue": value}
    if isinstance(value, int):
        return {"intValue": str(value)}
    return {"stringValue": str(value)}


def payload(attributes: dict[str, Any], now: float | None = None) -> dict[str, Any]:
    """The OTLP/HTTP JSON body of one verdict span: `service.name` as the resource attribute, `attributes` on the span."""
    nano = str(int((time.time() if now is None else now) * 1e9))
    return {
        "resourceSpans": [
            {
                "resource": {
                    "attributes": [{"key": "service.name", "value": {"stringValue": SERVICE}}]
                },
                "scopeSpans": [
                    {
                        "scope": {"name": SERVICE},
                        "spans": [
                            {
                                "traceId": secrets.token_hex(16),
                                "spanId": secrets.token_hex(8),
                                "name": os.environ.get(SPAN_ENV, "").strip() or SPAN,
                                "kind": 1,
                                "startTimeUnixNano": nano,
                                "endTimeUnixNano": nano,
                                "attributes": [
                                    {"key": key, "value": _value(value)}
                                    for key, value in attributes.items()
                                ],
                            }
                        ],
                    }
                ],
            }
        ]
    }


def renamed(attributes: dict[str, Any]) -> dict[str, Any]:
    """`attributes` under the names `$GATEKEEPER_VERDICT_ATTRIBUTES` gives (a JSON object, key -> name); a key it omits keeps
    its own name. A value that is no such object is one stderr warning and changes nothing."""
    raw = os.environ.get(ATTRS_ENV, "").strip()
    if not raw:
        return attributes
    try:
        names = json.loads(raw)
        if not isinstance(names, dict) or not all(isinstance(v, str) and v for v in names.values()):
            raise ValueError("want a JSON object of non-empty names")
    except ValueError as exc:
        print(f"warning: {ATTRS_ENV} ignored: {exc}", file=sys.stderr)
        return attributes
    return {names.get(key, key): value for key, value in attributes.items()}


def emit(attributes: dict[str, Any]) -> bool:
    """Post the span; True when a collector took it, False when none is configured or it failed (warned on stderr)."""
    url = endpoint()
    if not url:
        return False
    try:
        request = urllib.request.Request(
            url,
            data=json.dumps(payload(renamed(attributes))).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=TIMEOUT):
            return True
    except Exception as exc:  # noqa: BLE001 - a collector outage, a bad URL, a refusal: none stops a verdict
        print(f"warning: verdict span not sent to {url}: {exc}", file=sys.stderr)
        return False
