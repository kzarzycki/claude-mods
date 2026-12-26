"""What `loop_config.py` learns from the process it runs in: the invoking harness, and in a cloud VM which logins were
seeded. It is apart from that resolver, which reads no environment variable: every setting there comes from a file."""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from pathlib import Path


def invoking_harness(env: Mapping[str, str] | None = None) -> str:
    """`codex` under `$CODEX_THREAD_ID`, `claude` under `$CLAUDECODE`, `agy` under `$ANTIGRAVITY_AGENT` (agy sets it
    in the shells it runs), else ''."""
    env = os.environ if env is None else env
    markers = (("CODEX_THREAD_ID", "codex"), ("CLAUDECODE", "claude"), ("ANTIGRAVITY_AGENT", "agy"))
    return next((name for var, name in markers if env.get(var)), "")


def cloud_vm(env: Mapping[str, str] | None = None) -> bool:
    """Whether this process runs in a Claude cloud session's VM, whose own harness is `claude`."""
    env = os.environ if env is None else env
    return env.get("CLAUDE_CODE_REMOTE") == "true"


# why a cloud VM refuses a harness whose login was not seeded, and how to seed it
MISSING_LOGIN = {
    "codex": "no Codex login was seeded into this cloud environment ($CODEX_AUTH_JSON is not set): run"
    " `cloud_verifier.py seed` on the host",
    "agy": "no agy login was seeded into this cloud environment (.claude/claude-cloud-environment.json has no"
    ' `"agy_proxy_auth": true` and there is no agy login file): opt the environment in',
}


def seeded_logins(env: Mapping[str, str] | None = None, root: Path | None = None) -> list[str]:
    """The harnesses besides `claude` whose login was seeded into this cloud VM: `codex` with `$CODEX_AUTH_JSON`;
    `agy` where the checkout `root`'s environment definition opts in to proxy auth or a login file is already here
    (the rule of cloud_verifier.py's `agy_route`)."""
    env = os.environ if env is None else env
    found = ["codex"] if env.get("CODEX_AUTH_JSON") else []
    try:
        definition = (
            json.loads((root / ".claude" / "claude-cloud-environment.json").read_text())
            if root
            else {}
        )
    except (OSError, ValueError):
        definition = {}
    login = Path(env.get("HOME") or Path.home()) / ".gemini/antigravity-cli/antigravity-oauth-token"
    if (
        isinstance(definition, dict) and definition.get("agy_proxy_auth") is True
    ) or login.is_file():
        found.append("agy")
    return found
