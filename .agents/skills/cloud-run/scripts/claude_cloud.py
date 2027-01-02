#!/usr/bin/env python3
"""Claude cloud for a colleague on plain Claude Code: no Omnigent, only this host's Claude Code login, git and gh.

    python3 scripts/claude_cloud.py setup [--secret-as-variable] [--no-proof]
    python3 scripts/claude_cloud.py start <task file> [--branch <b>]
    python3 scripts/claude_cloud.py run [--checkout DIR] [--timeout S] -- <command...>
    python3 scripts/claude_cloud.py check [--checkout DIR]

``setup`` makes, or brings up to date, the colleague's own claude.ai cloud environment from the committed
``.claude/claude-cloud-environment.json`` (``name``, ``setup_script``, ``network``, ``variables``, ``registries``,
``proof``) through ``claude_environments.apply``, the code ``omnigent_agent.py claude-cloud-env`` shares; adds each
private registry's token as a network secret, which the session proxy puts on requests outside the VM, so the token
never reaches it; pins the checkout (``remote.defaultEnvironmentId`` in the untracked ``.claude/settings.local.json``);
and proves the result with one cloud run of the ``proof`` commands.

A registry's token comes from ``fnox -P claude-cloud get <secret>`` (``FNOX_AGE_KEY_FILE`` defaulting to
``~/.ssh/id_ed25519``), else a hidden prompt. It is never written to disk and never printed: every line this script
prints, and every request body but the network secret's own, is free of it and of its base64. The network-secret
endpoint is undocumented and sits behind ``Secrets``; when it fails, ``setup`` stops with the HTTP status and names
``--secret-as-variable``, which puts the token into the environment's variables instead, inside the VM.

``start`` is the route with no terminal: it pushes the branch, runs ``claude --cloud <task>`` under ``script`` (a
pseudo-terminal, since ``claude --cloud`` exits 1 without one), prints the session id and URL from the recorded
output as soon as it appears and exits with claude's exit code. The session's results come back through the branch and
its PR. A ``claude --cloud`` still running after ``START_LIMIT`` is stopped with everything it started, its last lines
are printed and the exit is 125. In a repository Claude Code does not trust, ``claude`` asks "Trust this repository?",
which nobody can answer here: it is stopped as soon as the dialog shows, naming the repository, the exit is 125, and no
trust setting is written. ``run`` and ``setup``'s proof start the session the same way.

``run`` runs one command in a cloud session on the checkout's HEAD and exits with the command's own code (125 when the
cloud route itself fails or is refused, as ``docker run``'s 125 is its own): the session checks the head out, runs the
command and pushes one empty commit, whose subject is a Conventional Commit (``RUN_SUBJECT``) and whose body is
``exit <code>`` and the output's last lines, to a branch this script polls (for ``--timeout`` seconds, ``RUN_WAIT`` by
default), prints the lines and deletes the branch. It refuses tracked changes, a detached HEAD and a HEAD its branch's
remote does not hold, never pushing for the user. ``check`` reports whether ``run`` can run, and changes nothing.

Every session started here (``start``, ``run``, ``setup``'s proof) sends the checkout to Claude, so each is refused where
``harnesses:`` leaves ``claude`` out, ``setup`` before it changes anything, and ``check`` reports it (``refuse_unlisted``).

``start``, ``run`` and ``check`` find the environment with ``resolve``; ``start`` and ``run`` pin the checkout to it. With
none they refuse, since an unpinned ``claude --cloud`` would start in another project's.

Standard library only, plus ``git``, ``gh``, ``claude``, ``script`` and, optionally, ``fnox``.
"""

from __future__ import annotations

import argparse
import base64
import contextlib
import getpass
import importlib.util
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Mapping
from pathlib import Path


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(f"{__name__}_{name}", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ENVS = _load("claude_environments", Path(__file__).resolve().with_name("claude_environments.py"))
INSTALLED = _load("installed", Path(__file__).resolve().with_name("_installed.py"))
Refused = ENVS.Refused
SETTINGS = Path(".claude") / "settings.local.json"
PROFILE = "claude-cloud"  # the fnox profile holding a project's registry tokens
CREDENTIALS = "/v1/code/agent-proxy/environment-credentials"
PROOF_WAIT = 600  # seconds setup waits for the proof branch
PROOF_EVERY = 15
RUN_WAIT = 10800  # seconds `run` waits for its command's result branch, as claude-cloud-run does
BEAT_EVERY = 300  # seconds between the lines that say a wait is still on
START_LIMIT = 300  # seconds `claude --cloud` gets to start a session and exit
SESSION = re.compile(r"https://claude\.ai/code/(session_[A-Za-z0-9]+)")
ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07]*\x07|\r")
# claude's trust dialog, read with all whitespace removed (it places words with cursor moves): its question and its
# "yes" option, both, so a task's own words quoting one are not taken for the dialog
TRUST = tuple(
    re.compile(p) for p in (r"Trustthis(folder|repository)\?", r"Yes,Itrustthis(folder|repository)")
)
DEFAULT = "Default"  # the account's own environment, which holds none of a project's tools
MISSING = (
    "no cloud environment for this project: run `mise run claude-cloud:setup` (claude_cloud.py setup),"
    " or run the step locally"
)


def _run(*cmd: str, check: bool = True, **kw: object) -> subprocess.CompletedProcess:
    if "limit" in kw:
        return _bounded(cmd, **kw)  # type: ignore[arg-type]
    return ENVS._run(*cmd, check=check, **kw)


def _bounded(
    cmd: tuple[str, ...], limit: float, on_output: Callable[[str], object], **kw: object
) -> subprocess.CompletedProcess:
    """``cmd`` with its output (stderr included) handed to ``on_output`` as it grows. It is stopped with everything it
    started when ``on_output`` returns true, and after ``limit`` seconds, when ``TimeoutExpired`` carries the output so
    far."""
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **kw)  # type: ignore[call-overload]
    seen = bytearray()

    def read() -> None:
        while chunk := proc.stdout.read1():
            seen.extend(chunk)
            if on_output(seen.decode(errors="replace")):
                _stop_tree(proc.pid)

    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    late = False
    try:
        proc.wait(limit)
    except subprocess.TimeoutExpired:
        late = True
    finally:  # also an interrupt
        if proc.returncode is None:
            _stop_tree(proc.pid)
            proc.wait()
        reader.join(5)  # a survivor holding the pipe must not hang the caller
    text = seen.decode(errors="replace")
    if late:
        raise subprocess.TimeoutExpired(cmd, limit, output=text)
    return subprocess.CompletedProcess(cmd, proc.returncode, text, "")


def _stop_tree(root: int) -> None:
    """Kill ``root``, its descendants and their process groups: ``script`` starts ``claude`` in a session of its own,
    so killing ``script`` alone can leave it running."""
    listing = subprocess.run(
        ["ps", "-A", "-o", "pid=,ppid=,pgid="], capture_output=True, text=True, check=False
    ).stdout
    table = [tuple(map(int, line.split())) for line in listing.splitlines()]
    tree = {root}
    while more := {pid for pid, parent, _ in table if parent in tree} - tree:
        tree |= more
    # read the table first: once a parent dies its children are no longer found under it
    for group in {group for pid, _, group in table if pid in tree} - {os.getpgrp()}:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(group, signal.SIGKILL)
    with contextlib.suppress(ProcessLookupError):
        os.kill(root, signal.SIGKILL)  # ``script`` itself, in this process's own group


class Out:
    """What this script prints: each line has every secret it was told about cut out first."""

    def __init__(self, stream=None) -> None:
        self.secrets: list[str] = []
        self.stream = stream

    def hide(self, token: str) -> None:
        for value in (token, base64.b64encode(token.encode()).decode()):
            if value and value not in self.secrets:
                self.secrets.append(value)

    def clean(self, text: str) -> str:
        for value in self.secrets:
            text = text.replace(value, "[secret]")
        return text

    def __call__(self, line: str = "", err: bool = False) -> None:
        stream = sys.stderr if err else (self.stream or sys.stdout)
        print(self.clean(line), file=stream, flush=True)  # a log shows each line as it comes


def token_of(
    registry: dict,
    run: Callable[..., subprocess.CompletedProcess],
    ask: Callable[[str], str],
    say: Out,
) -> str:
    """The token of ``registry`` (``{host, secret}``): from fnox's ``claude-cloud`` profile, else a hidden prompt."""
    env = {**os.environ}
    env.setdefault("FNOX_AGE_KEY_FILE", str(Path.home() / ".ssh" / "id_ed25519"))
    try:
        done = run("fnox", "-P", PROFILE, "get", registry["secret"], check=False, env=env)
    except OSError:
        done = None  # no fnox on this host
    token = (done.stdout or "").strip() if done is not None and done.returncode == 0 else ""
    if not token:
        say(
            f"{registry['host']}: no token from fnox (profile {PROFILE}, secret {registry['secret']}):"
            " asking instead"
        )
        try:
            token = ask(f"token for {registry['host']} (input hidden): ").strip()
        except EOFError:
            token = ""
    if not token:
        raise Refused(f"no token for {registry['host']}: fnox had none and nothing was typed")
    say.hide(token)
    return token


class Secrets:
    """The network-secret endpoint, the only place that knows its shape: if it changes, this is what changes."""

    def __init__(self, auth: dict, env_id: str, call: Callable[..., dict]) -> None:
        self.auth, self.env_id, self.call = auth, env_id, call

    def listing(self) -> list[dict]:
        found = self.call(f"{CREDENTIALS}?environment_id={self.env_id}", None, self.auth)
        rows = (
            found
            if isinstance(found, list)
            else next((v for v in found.values() if isinstance(v, list)), [])
        )
        return [r for r in rows if isinstance(r, dict)]

    def replace(self, host: str, token: str) -> None:
        """Delete every secret on ``host``, then add ``token`` as its bearer: ``Authorization: Bearer <token>`` on
        requests to ``host``. The proxy sends the value as it is, so it is the raw token. A listing row is
        ``{credential: {id, host_constraint: [host], ...}, header_names}``."""
        masked = (token, base64.b64encode(token.encode()).decode())
        for row in self.listing():
            cred = row.get("credential") or {}
            if host in (cred.get("host_constraint") or []):
                ident = cred["id"]
                self.call(
                    f"{CREDENTIALS}/{ident}?environment_id={self.env_id}",
                    None,
                    self.auth,
                    masked,
                    "DELETE",
                )
        self.call(
            CREDENTIALS,
            {
                "environment_id": self.env_id,
                "host": host,
                "bearer": {
                    "header_name": "Authorization",
                    "prefix": "Bearer ",
                    "value": token,
                },
            },
            self.auth,
            masked,
        )


def checkout(path: str = ".") -> Path:
    done = _run("git", "-C", path, "rev-parse", "--show-toplevel", check=False)
    if done.returncode:
        raise Refused(f"{path} is not inside a git checkout")
    return Path(done.stdout.strip())


# an escape in a double-quoted scalar, a line continuation included, can spell a key the text doesn't show
ESCAPE = re.compile(r"\\(?:[xuU]|$)")
SETUP_WORD = re.compile(r"(?<![\w.-])setup(?![\w.-])")
# the one form of the `setup:` key followed here: at the start of its line, the path plain or quoted on the same line
PLAIN_SETUP = re.compile(
    r"""(["']?)setup\1[ \t]*:[ \t]+(?:"([^"\\]+)"|'([^']+)'|([^\s"'#\[\]{}&*!|>%@`][^#]*?))[ \t]*(?:(?<=[ \t])#.*)?"""
)


def uncommented(path: Path) -> list[str] | None:
    """``path``'s lines but whole-line comments, none where it isn't there; None where it can't be read as UTF-8."""
    try:
        text = path.read_bytes().decode("utf-8-sig")
    except FileNotFoundError:
        return []
    except (OSError, UnicodeDecodeError):
        return None
    return [line for line in text.splitlines() if not line.lstrip(" \t").startswith("#")]


def may_list(lines: list[str] | None) -> bool:
    """Whether a file holding ``lines`` could set ``harnesses:``."""
    return lines is None or any("harnesses" in line or ESCAPE.search(line) for line in lines)


def setup_names(lines: list[str]) -> list[str] | None:
    """The paths ``lines`` name as ``setup:``; None where ``setup`` stands in any other way."""
    names = []
    for i, line in enumerate(lines):
        if not SETUP_WORD.search(line):
            continue
        plain = PLAIN_SETUP.fullmatch(line)
        after = next((later for later in lines[i + 1 :] if later.strip()), "")
        if not plain or after.startswith((" ", "\t")):  # or its value goes on
            return None
        names.append(next(name for name in plain.groups()[1:] if name))
    return names


def list_file(root: Path) -> Path | None:
    """The first file ``loop_config.py`` would read for ``root`` that could set ``harnesses:``: a cautious look at the
    text, not a parse, so it errs towards naming a file."""
    home = Path.home()
    for base in filter(None, (root, main_checkout(root), home)):
        for name in ("loop.local.yml", "loop.yml"):
            path = base / ".agents" / name
            lines = uncommented(path)
            if may_list(lines):
                return path
            # the reader takes `setup:` from a checkout's local file only
            if base == home or name != "loop.local.yml":
                continue
            names = setup_names(lines or [])
            if names is None:
                return path
            for each in names:
                named = base / Path(each).expanduser()
                if not named.is_file() or may_list(uncommented(named)):
                    return named
    return None


def refuse_unlisted(root: Path) -> None:
    """Refuse where ``root``'s ``harnesses:`` leaves ``claude`` out, as the omnigent-agents skill's ``loop_config.py``,
    its one reader, decides. That skill may not be installed, since cloud-run depends on nothing: then a file that may
    set the list refuses, since nothing can read it."""
    scripts = INSTALLED.found("omnigent-agents")
    if scripts is None:
        if path := list_file(root):
            raise NotAllowed(
                f"{path} may set `harnesses:`, which can't be checked: install the omnigent-agents skill (the omnigent"
                " package), which reads it"
            )
        return
    reader = _load("loop_config", scripts / "loop_config.py")
    try:
        config = reader.load_config(root)
    except reader.ConfigError as e:
        raise NotAllowed(f"loop config: {e}") from None
    if why := reader.harness_refusal(config, "claude"):
        raise NotAllowed(why)


class NotAllowed(Refused):
    """``harnesses:`` leaves ``claude`` out, or the config that says so can't be read."""


def repo_name(root: Path) -> str:
    url = _run("git", "-C", str(root), "remote", "get-url", "origin", check=False).stdout.strip()
    name = url.rstrip("/").rsplit("/", 1)[-1].rsplit(":", 1)[-1]
    return name.removesuffix(".git")


def write_pin(root: Path, env_id: str) -> None:
    """``remote.defaultEnvironmentId`` in the untracked ``.claude/settings.local.json``, its other keys kept; a file
    that holds no JSON object is refused, never overwritten."""
    path = root / SETTINGS
    try:
        own = json.loads(path.read_text()) if path.exists() else {}
    except ValueError as e:
        raise Refused(
            f"{path} is not JSON, so the environment can't be pinned there: {e}"
        ) from None
    if not isinstance(own, dict):
        raise Refused(f"{path} holds no JSON object, so the environment can't be pinned there")
    remote = own.get("remote") if isinstance(own.get("remote"), dict) else {}
    own["remote"] = {**remote, "defaultEnvironmentId": env_id}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(own, indent=2) + "\n")


def pinned(root: Path) -> str:
    try:
        found = json.loads((root / SETTINGS).read_text())["remote"]["defaultEnvironmentId"]
    except (OSError, ValueError, KeyError, TypeError):
        return ""
    return found if isinstance(found, str) else ""


class NoEnvironment(Refused):
    """The account holds no environment for the project: ``setup`` makes it."""


def main_checkout(root: Path) -> Path | None:
    """The main checkout of the linked worktree at ``root``; None for a main checkout, a submodule and a worktree of a
    bare repository, which has none."""
    done = _run("git", "-C", str(root), "rev-parse", "--git-dir", "--git-common-dir")
    own, common = (Path(os.path.realpath(root / line)) for line in done.stdout.splitlines())
    return common.parent if own != common and common.name == ".git" else None


def resolve(
    root: Path, run: Callable[..., subprocess.CompletedProcess], say: Out
) -> tuple[str, str]:
    """The id of the cloud environment ``root``'s sessions run in, and where it was found: ``root``'s pin, its main
    checkout's (a new worktree has no copy of the untracked pin), then the account's environment with the committed
    definition's ``name``, else the repository's name. It writes nothing. ``NoEnvironment`` when the account has none of
    that name; any other ``Refused`` names its own cause. The account's ``Default`` is never looked up."""
    if env := pinned(root):
        return env, "pinned here"
    main = main_checkout(root)
    if main and (env := pinned(main)):
        return env, "pinned in the main checkout"
    text = ENVS.committed(root, ENVS.DEFINITION)
    definition = ENVS.definition_of(text) if text is not None else {}
    name, named_from = ENVS.environment_name(definition, ("", ""), repo_name(root))
    if not name:
        raise NoEnvironment(f"{MISSING} (no `name` in {ENVS.DEFINITION} and no origin remote)")
    if name == DEFAULT:
        raise Refused(
            f"{named_from} is {DEFAULT!r}, the account's own environment, which holds none of the project's"
            f" tools: set another `name` in {ENVS.DEFINITION}, then run claude_cloud.py setup"
        )
    try:
        hit = ENVS.named(ENVS.environments(ENVS.headers(run, say.hide)), name)
        env = str(hit["environment_id"]) if hit else ""
    except (
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
    ) as e:  # a login or an answer of another shape
        raise Refused(
            f"can't look up the cloud environment {name!r}: the Claude Code login or the API's answer could not"
            f" be read ({type(e).__name__}); run `claude auth login`"
        ) from None
    if not env:
        raise NoEnvironment(f"{MISSING} (none is named {name!r} on this host's claude login)")
    return env, f"named {name!r} on the account"


def ensure_pin(root: Path, run: Callable[..., subprocess.CompletedProcess], say: Out) -> None:
    """Pin ``root`` to the environment ``resolve`` finds: ``claude --cloud`` reads the pin of the checkout it starts in."""
    env, _ = resolve(root, run, say)
    if pinned(root) != env:
        write_pin(root, env)


def task_text(task: str, branch: str, push_to: str = "") -> str:
    """``task`` with what a session must do for its results to come back through the branch and its PR."""
    ask = (
        f"\n\nWork on branch {branch} (check it out first when you are not on it). When done, push your"
        f" commits to {push_to or branch} and post one comment on the branch's pull request (open a draft"
        " one when there is none) holding each command's exit code and every failure."
    )
    return task.rstrip() + ask


def commit_tree(parent: str, ref: str) -> str:
    """How a session makes its result commit: ``git commit`` would run the repository's ``commit-msg`` hook, which
    may reject the output's lines in the body (their length, say); ``commit-tree`` runs no commit hook, and ``pre-push``
    still runs. A refusal is reported in the session, never worked around."""
    return (
        "Write the message to a file outside the checkout and build the commit with plumbing, not `git commit`:"
        f" `c=$(git commit-tree '{parent}^{{tree}}' -p {parent} -F <file>) && git push origin \"$c:refs/heads/{ref}\"`."
        " If the commit or the push is refused, do not work around the refusal and do not ask: end with its output as"
        " your last message."
    )


PROOF_SUBJECT = "chore: cloud env check"  # a Conventional Commit, as a repository may require
PROOF_EXIT = re.compile(r"exit (\d+)\s*$")


def proof_task(commands: list[str], user: str) -> str:
    target = f"claude-cloud-proof/{user}"
    listing = "\n".join(f"- `{c}`" for c in commands) or "- (none)"
    return (
        f"Run each of these commands from the repository root, in order, and note each one's exit code:\n"
        f"{listing}\n\nThen make one empty commit whose message is this, with one"
        f" `<command>: exit <code>` line per command, in order:\n\n"
        f"```text\n{PROOF_SUBJECT}\n\n<command>: exit <code>\n```\n\n"
        f"Push it to origin as the branch {target}. {commit_tree('HEAD', target)}"
        " Change nothing else and open no pull request."
    )


def start_session(
    task: str,
    root: Path,
    branch: str,
    run: Callable[..., subprocess.CompletedProcess],
    say: Out,
    platform: str = sys.platform,
    push: bool = True,
) -> int:
    """Push ``branch`` (unless ``push`` is off: ``run`` never pushes), run ``claude --cloud <task>`` under a pseudo-terminal, print its session id and URL as
    soon as they appear, and return claude's exit code, or ``RUN_FAILED`` when it runs past ``START_LIMIT`` or shows its
    trust dialog, which nobody can answer here."""
    refuse_unlisted(root)
    try:
        ensure_pin(root, run, say)
    except NoEnvironment as e:
        say(str(e), err=True)
        return 2
    if push:
        run("git", "-C", str(root), "push", "-u", "origin", branch)
    cmd = ["claude", "--cloud", task]
    if platform == "darwin":
        wrapped = ["script", "-q", "/dev/null", *cmd]
    else:
        wrapped = ["script", "-qec", shlex.join(cmd), "/dev/null"]
    found: list[str] = []
    untrusted = False

    def show(output: str, ended: bool = False) -> bool:
        nonlocal untrusted
        seen = ANSI.sub("", output)
        hit = SESSION.search(seen)
        # an id at the very end of a running process's output may still be arriving
        if hit and not found and (ended or hit.end() < len(seen)):
            found.append(hit.group(0))
            say(f"session {hit.group(1)}")
            say(f"url {hit.group(0)}")
        squeezed = "".join(seen.split())
        untrusted = untrusted or not hit and all(p.search(squeezed) for p in TRUST)
        return untrusted

    late = False
    try:
        done = run(
            *wrapped,
            check=False,
            cwd=str(root),
            stdin=subprocess.DEVNULL,
            limit=START_LIMIT,
            on_output=show,
        )
        code, output = done.returncode, done.stdout or ""
    except subprocess.TimeoutExpired as e:
        late, code, output = True, RUN_FAILED, str(e.output or "")
    show(output, ended=True)
    if untrusted:
        repo = main_checkout(root) or root  # trust is kept for the repository, not the worktree
        say(
            f'claude stopped at its trust dialog ("Trust this repository?"): {repo} is not trusted in Claude Code,'
            f" and this script never accepts it for you. Run `claude` once in {repo}, answer the dialog, then run"
            " again",
            err=True,
        )
        return RUN_FAILED
    if late or not found:
        why = (
            f"claude was still running after {START_LIMIT / 60:g} minutes and was stopped"
            if late
            else "no session URL in claude's output"
        )
        say(f"{why}; its last lines:", err=True)
        say("\n".join(ANSI.sub("", output).strip().splitlines()[-5:]), err=True)
    return code


def prove(
    definition: dict,
    root: Path,
    run: Callable[..., subprocess.CompletedProcess],
    say: Out,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> int:
    """One cloud run of the definition's ``proof`` commands: the session pushes an empty commit to
    ``claude-cloud-proof/<github user>`` whose body lists each exit code; poll that branch, print the codes,
    delete it. 0 when it lists a code and every code is 0."""
    commands = definition.get("proof") or []
    if not commands:
        say("no proof commands in the definition: skipped")
        return 0
    user = run("gh", "api", "user", "--jq", ".login").stdout.strip()
    branch = _run("git", "-C", str(root), "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    ref = f"claude-cloud-proof/{user}"
    message = handoff(
        proof_task(commands, user), ref, root, branch, run, say, PROOF_WAIT, sleep, clock
    )
    codes = []
    for line in message.splitlines():
        if not line.strip() or line.strip() == PROOF_SUBJECT:
            continue
        say(f"proof: {line}")
        if found := PROOF_EXIT.search(line):
            codes.append(int(found.group(1)))
    if not codes:
        say("proof: the commit names no `<command>: exit <n>` line", err=True)
    return 1 if any(codes) or not codes else 0


def handoff(
    task: str,
    ref: str,
    root: Path,
    branch: str,
    run: Callable[..., subprocess.CompletedProcess],
    say: Out,
    wait: float,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    push: bool = True,
) -> str:
    """Start a session on ``task``, which ends by pushing one commit to ``ref``; poll ``ref`` with
    ``git ls-remote`` for up to ``wait`` seconds, return that commit's message and delete ``ref``."""
    origin = ["git", "-C", str(root)]

    def remote_head() -> str:
        out = run(*origin, "ls-remote", "origin", f"refs/heads/{ref}", check=False).stdout.split()
        return out[0] if out else ""

    if remote_head():  # an earlier run's
        run(*origin, "push", "origin", "--delete", ref)
    say(f"result branch {ref}")
    code = start_session(task, root, branch, run, say, push=push)
    if code:
        raise Refused(f"the cloud run did not start (exit {code})")
    began = beat = clock()
    end = began + wait
    while not remote_head():
        now = clock()
        if now >= end:
            # ponytail: a session that pushes after this leaves {ref} on origin; a sweep of stale refs is the fix
            raise Refused(
                f"the branch {ref} did not appear in {wait / 60:g} minutes: the session may"
                " still be running, or its result commit or push was refused (a repository hook, a"
                " branch rule): see its last message at claude.ai/code. Collect a late result with"
                f" `git fetch origin {ref} && git log -1 --format=%B FETCH_HEAD`"
            )
        if now - beat >= BEAT_EVERY:
            beat = now
            say(f"still waiting for {ref}, {(now - began) / 60:.0f} minutes so far")
        sleep(PROOF_EVERY)
    run(*origin, "fetch", "-q", "origin", ref)
    message = run(*origin, "log", "-1", "--format=%B", "FETCH_HEAD").stdout.strip()
    run(*origin, "push", "origin", "--delete", ref)
    return message


RUN_FAILED = 125  # run's own exit when the cloud route fails, as docker run's 125, so it never reads as the command's
RUN_TAIL = 30  # output lines the session copies into the handoff commit
RUN_SUBJECT = "chore: cloud run result"  # a Conventional Commit, as a repository may require
RUN_EXIT = re.compile(r"^exit (\d+)[ \t\r]*$", re.MULTILINE)


def run_task(command: str, branch: str, head: str, ref: str) -> str:
    fence = "`" * max(3, max((len(m) for m in re.findall(r"`+", command)), default=0) + 1)
    return (
        f"Check out commit {head} of branch {branch} (`git fetch origin {branch} && git checkout --detach {head}`)."
        f" From the repository root run this command exactly as written, and note its exit code and output:\n\n"
        f"{fence}sh\n{command}\n{fence}\n\n"
        f"Then make one empty commit on top of {head} whose message is this, `<code>` being the command's own exit"
        f" code and `<output>` the last {RUN_TAIL} lines of its output copied verbatim:\n\n"
        f"```text\n{RUN_SUBJECT}\n\nexit <code>\n\n<output>\n```\n\n"
        f"Push it to origin as the new branch {ref}. {commit_tree(head, ref)} Change nothing else, push nothing else"
        " and open no pull request."
    )


def pushed(root: Path, branch: str, head: str) -> None:
    """Refuse what a cloud session can't see: tracked changes, or a HEAD its branch's remote doesn't hold, since the
    session clones from the remote. ``run`` never pushes for the user, so it publishes no commit as a side effect."""
    changed = _run(
        "git", "-C", str(root), "status", "--porcelain", "--untracked-files=no"
    ).stdout.split("\n")
    changed = [line for line in changed if line.strip()]
    if changed:
        listed = ", ".join(line[3:] for line in changed[:5])
        raise Refused(
            f"{root} has tracked changes ({listed}), which a cloud session never sees: commit and `git push`, then run again"
        )
    _run("git", "-C", str(root), "fetch", "-q", "origin", branch, check=False)
    held = _run(
        "git", "-C", str(root), "merge-base", "--is-ancestor", head, f"origin/{branch}", check=False
    )
    if held.returncode:
        raise Refused(
            f"HEAD {head[:12]} is not on origin/{branch}, which the cloud session clones: `git push origin {branch}`, then run again"
        )


def run_command(
    command: str,
    wait: float = RUN_WAIT,
    path: str = ".",
    run: Callable[..., subprocess.CompletedProcess] = _run,
    say: Out | None = None,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> int:
    """Run ``command`` in a cloud session on the checkout's HEAD, which must be pushed and clean, in the project's
    environment (``resolve``); print its output tail and return its exit code, ``RUN_FAILED`` when the cloud route fails or
    is refused."""
    say = say or Out()
    try:
        root = checkout(path)
        # before the checks below, so the refusal and its host fallback come first
        refuse_unlisted(root)
        ensure_pin(root, run, say)
        branch = _run("git", "-C", str(root), "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
        if branch == "HEAD":
            raise Refused("a detached HEAD has no branch to push: check one out")
        head = _run("git", "-C", str(root), "rev-parse", "HEAD").stdout.strip()
        pushed(root, branch, head)
        user = run("gh", "api", "user", "--jq", ".login").stdout.strip()
        ref = f"claude-cloud-run/{user}/{head[:8]}-{int(time.time())}"
        message = handoff(
            run_task(command, branch, head, ref),
            ref,
            root,
            branch,
            run,
            say,
            wait,
            sleep,
            clock,
            push=False,
        )
    except (Refused, OSError, subprocess.CalledProcessError) as e:
        say(f"claude-cloud run: the cloud route failed: {e}", err=True)
        # cloud_run_guard sends a heavy run here, so without its prefix it would refuse the fallback again
        host = "LOOP_HOST_RUN=harness-not-allowed " if isinstance(e, NotAllowed) else ""
        say(f"claude-cloud run: run it on this host instead: {host}{command}", err=True)
        return RUN_FAILED
    found = RUN_EXIT.search(message)  # the first: a later one is the command's output
    if not found:
        say(f"claude-cloud run: the handoff commit names no `exit <n>` line:\n{message}", err=True)
        return RUN_FAILED
    if rest := message[found.end() :].strip("\r\n"):
        say(rest)
    say(f"claude-cloud run: exit {found.group(1)}", err=True)
    return int(found.group(1))


AGY_CLOUD_FALSY = frozenset({"", "0", "false", "no", "off"})
AGY_REQUIRED_TOOLS = ("git", "python3", "gh")
AGY_PRESET_SDK_VARS = (
    "ANDROID_HOME",
    "JAVA_HOME",
    "GOPATH",
    "CARGO_HOME",
    "RUSTUP_HOME",
    "FLUTTER_HOME",
    "DOTNET_ROOT",
)


def is_agy_cloud(env: Mapping[str, str] | None = None) -> bool:
    """Whether this process is running inside an Antigravity cloud VM (``agy-cloud``).

    Requires a positive cloud-VM signal: ``ANTIGRAVITY_CLOUD`` set to a truthy value
    (rejecting empty/whitespace and ``0``/``false``/``no``/``off``) or ``JULES_SESSION_ID``
    non-empty. Local desktop/CLI markers such as ``/opt/antigravity`` or
    ``ANTIGRAVITY_APP_DATA_DIR`` alone do not trigger ``agy-cloud`` mode.
    A Claude Code session (``CLAUDECODE`` or ``CLAUDE_CODE_REMOTE`` set) is never
    treated as ``agy-cloud``.
    """
    environ = os.environ if env is None else env
    if environ.get("CLAUDECODE") or environ.get("CLAUDE_CODE_REMOTE"):
        return False
    cloud_flag = environ.get("ANTIGRAVITY_CLOUD", "").strip().lower()
    if cloud_flag not in AGY_CLOUD_FALSY:
        return True
    return bool(environ.get("JULES_SESSION_ID", "").strip())


def check_agy_cloud(
    path: str = ".",
    say: Out | None = None,
    env: Mapping[str, str] | None = None,
    which: Callable[[str], str | None] = shutil.which,
) -> int:
    """Run local VM diagnostics on an ``agy-cloud`` VM: validate checkout and required baseline
    tools, and print advisory notes for any preset VM SDK env vars.

    Does not require a Claude Code login, ``claude`` CLI, or ``.claude/settings.local.json`` pin.
    """
    say = say or Out()
    environ = os.environ if env is None else env
    try:
        root = checkout(path)
        branch = _run("git", "-C", str(root), "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
        head = _run("git", "-C", str(root), "rev-parse", "HEAD").stdout.strip()
        missing = [tool for tool in AGY_REQUIRED_TOOLS if not which(tool)]
        if missing:
            raise Refused(
                f"missing required tools on agy-cloud VM: {', '.join(missing)};"
                " install required CLI tools explicitly in your setup or gate script"
            )
    except (Refused, OSError, subprocess.CalledProcessError) as e:
        say(f"claude-cloud check: {e}", err=True)
        return 1
    preset = []
    for var in AGY_PRESET_SDK_VARS:
        val = environ.get(var, "").strip()
        if val:
            try:
                Path(val).stat()
                suffix = ""
            except FileNotFoundError:
                suffix = " (missing)"
            except OSError:
                suffix = " (unavailable)"
            preset.append(f"{var}={val}{suffix}")
    if preset:
        say(
            f"claude-cloud check: note: preset VM env vars ({', '.join(preset)});"
            " setup and gate scripts should explicitly export project-owned SDK paths"
        )
    ref_label = "detached" if branch == "HEAD" else branch
    say(f"claude-cloud check: ok, agy-cloud VM, {ref_label} at {head[:12]}")
    return 0


def check(
    path: str = ".",
    say: Out | None = None,
    env: Mapping[str, str] | None = None,
    which: Callable[[str], str | None] = shutil.which,
    agy_cloud: bool = False,
) -> int:
    """In Claude mode, checks whether ``run`` can run here (a Claude cloud environment via
    ``resolve`` and a clean pushed HEAD). On an ``agy-cloud`` VM (or with ``agy_cloud=True``),
    runs a local VM diagnostic (checkout, baseline tools, and advisory preset SDK env var notes).
    One line per finding; 0 on pass. It pins nothing."""
    say = say or Out()
    if agy_cloud or is_agy_cloud(env=env):
        return check_agy_cloud(path=path, say=say, env=env, which=which)
    try:
        root = checkout(path)
        refuse_unlisted(root)
        env_id, found = resolve(root, _run, say)
        branch = _run("git", "-C", str(root), "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
        head = _run("git", "-C", str(root), "rev-parse", "HEAD").stdout.strip()
        if branch == "HEAD":
            raise Refused("a detached HEAD has no branch to push: check one out")
        pushed(root, branch, head)
    except (Refused, OSError, subprocess.CalledProcessError) as e:
        say(f"claude-cloud check: {e}", err=True)
        return 1
    say(f"claude-cloud check: ok, environment {env_id} ({found}), {branch} at {head[:12]}")
    return 0


def setup(
    flag: bool,
    proof: bool = True,
    path: str = ".",
    run: Callable[..., subprocess.CompletedProcess] = _run,
    ask: Callable[[str], str] = getpass.getpass,
    say: Out | None = None,
    call: Callable[..., dict] | None = None,
    **proving: object,
) -> int:
    say = say or Out()
    try:
        root = checkout(path)
        refuse_unlisted(root)  # before the environment, its secrets or the pin change
        text = ENVS.committed(root, ENVS.DEFINITION)
        if text is None:
            raise Refused(
                f"{root} has no {ENVS.DEFINITION} committed at HEAD: commit the definition"
            )
        definition = ENVS.definition_of(text)
        found = ENVS.committed_script(root, definition.get("setup_script") or "")
        if found is None:
            found = ENVS.committed_script(root)
        if found is None:
            raise Refused(
                f"{root} has no setup script committed ({ENVS.SETUP_SCRIPT}, or the definition's"
                " `setup_script`)"
            )
        script_path, script = found
        name = definition.get("name") or repo_name(root)
        if not name:
            raise Refused(f"{root} has no origin remote to name the environment after: set `name`")
        registries = definition.get("registries") or []
        tokens = {r["host"]: token_of(r, run, ask, say) for r in registries}
        variables = dict(definition.get("variables") or {})
        if flag:
            for r in registries:
                variables[r["secret"]] = tokens[r["host"]]
        secrets = tuple(t for t in tokens.values())
        auth = ENVS.headers(run, say.hide)
        action, env = ENVS.apply(
            auth,
            name,
            script,
            f"Cloud sessions of {name}, set up by {script_path}",
            {**definition, "variables": variables},
            masked=secrets,
        )
        say(f"{action} cloud environment {name} ({env}) from {script_path}")
        if registries and not flag:
            secret_api = Secrets(auth, env, call or ENVS.call)
            try:
                for r in registries:
                    secret_api.replace(r["host"], tokens[r["host"]])
                    say(f"network secret for {r['host']} set")
            except Refused as e:
                say(f"setup stopped: the network-secret endpoint failed: {e}", err=True)
                say(
                    "the endpoint is undocumented and may have changed; --secret-as-variable stores the token"
                    " as an environment variable instead, which puts it inside the VM",
                    err=True,
                )
                return 1
        elif registries:
            say(
                "the token is now inside the VM: each registry's secret is an environment variable of"
                f" {name}, readable by every session in it"
            )
        write_pin(root, env)
        say(f"pinned {root / SETTINGS} to environment {name} ({env})")
        if proof:
            return prove(definition, root, run, say, **proving)  # type: ignore[arg-type]
        return 0
    except Refused as e:
        say(f"claude-cloud setup: {e}", err=True)
        return 1


def start(
    task_file: str,
    branch: str = "",
    path: str = ".",
    run: Callable[..., subprocess.CompletedProcess] = _run,
    say: Out | None = None,
) -> int:
    say = say or Out()
    try:
        root = checkout(path)
        branch = (
            branch
            or _run("git", "-C", str(root), "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
        )
        if branch == "HEAD":
            raise Refused("a detached HEAD has no branch to push: check one out or pass --branch")
        task = Path(task_file).read_text()
        return start_session(task_text(task, branch), root, branch, run, say)
    except (Refused, OSError) as e:
        say(f"claude-cloud start: {e}", err=True)
        return 1


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser(
        "setup", help="make or update the cloud environment, its secrets and pin, and prove it"
    )
    s.add_argument(
        "--secret-as-variable",
        action="store_true",
        help="put a registry's token in the VM's variables",
    )
    s.add_argument("--no-proof", action="store_true", help="skip the proof run")
    st = sub.add_parser("start", help="start a cloud session from a task file, with no terminal")
    st.add_argument("task_file")
    st.add_argument("--branch", default="")
    r = sub.add_parser(
        "run",
        help="run one command in a cloud session and exit with its code (125: the route failed)",
    )
    r.add_argument("--timeout", type=float, default=RUN_WAIT, help="seconds to wait for the result")
    r.add_argument(
        "--checkout", default=".", help="the checkout to run on (default: the current one)"
    )
    check_help = (
        "in Claude mode, check whether `run` can run here; on an `agy-cloud` VM"
        " (or with `--agy-cloud`), run local VM diagnostics (SDK path notes are advisory)"
    )
    c = sub.add_parser("check", help=check_help, description=check_help)
    c.add_argument(
        "--checkout", default=".", help="the checkout to check (default: the current one)"
    )
    c.add_argument(
        "--agy-cloud",
        action="store_true",
        help="run local agy-cloud VM diagnostics instead of Claude cloud `run` readiness",
    )
    r.add_argument("command", nargs=argparse.REMAINDER)
    args = p.parse_args(argv)
    if args.cmd == "run":
        words = args.command[1:] if args.command[:1] == ["--"] else args.command
        if not words:
            p.error("run needs -- <command>")
        return run_command(
            words[0] if len(words) == 1 else shlex.join(words), args.timeout, args.checkout
        )
    if args.cmd == "check":
        return check(args.checkout, agy_cloud=args.agy_cloud)
    if args.cmd == "setup":
        return setup(args.secret_as_variable, proof=not args.no_proof)
    return start(args.task_file, args.branch)


if __name__ == "__main__":
    sys.exit(main())
