#!/usr/bin/env python3
"""The Omnigent store of the gatekeeper's `ask.py`, which finds this file by name (its references/ask.md, A store
adapter). `selected` exits 0 where the loop config says `backend: omnigent`, or where `backend` is unset and Omnigent
is active (inside an Omnigent session, `OMNIGENT_SERVER` set, or `~/.omnigent/config.yaml` present), else 10. There an
ask is an open question card (`sys_ask_user_question`) with its `ask` metadata; no GitHub label is set or cleared.
references/ask-store.md has the mapping.

`open`, `close`, `list`, `check` and `card` take `ask.py`'s own arguments. `ask.py`'s code is reused for the parser, the
verbs and the done checks, so both read an ask the same way."""

from __future__ import annotations

import contextlib
import copy
import importlib.util
import json
import os
import re
import subprocess
import sys
from collections import deque
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

sys.dont_write_bytecode = True  # the installed skill folder stays untouched
HERE = Path(__file__).resolve().parent
SELECTED, NOT_SELECTED = 0, 10
CARD_PREFIX, CARD_POLICY = "question_", "sys_ask_user_question"
SESSION_LINK = re.compile(r"/c/([0-9a-f]{32})\b")
SESSIONS = "/v1/sessions?kind=any&include_archived=false&limit=1000"
# the options of a card `open` posts; the owner may also type their own answer
OPTIONS = {
    "decision": ("Go with your recommendation", "Let's discuss"),
    "approval": ("Approve", "Do not approve"),
    "owner_step": ("Done", "Not yet"),
}
Ask = dict[str, Any]


def load(name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(f"ask_adapter_{name}", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def backend(repo: Path | None) -> str | None:
    """The `backend:` the loop config resolves to for the checkout at `repo`."""
    config = load("loop_config", HERE / "loop_config.py")
    return config.load_config(repo).value("backend")[0]


def checkout(cwd: Path | None = None) -> Path:
    found = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )
    return Path(found.stdout.strip() if found.returncode == 0 else (cwd or Path.cwd()))


def ask_py() -> ModuleType:
    """The gatekeeper's ask.py, where the host installed it."""
    folder = load("installed", HERE / "_installed.py").installed("gatekeeper")
    return load("ask", folder / "ask.py")


def client() -> Any:
    return load("omnigent_agent", HERE / "omnigent_agent.py").Omnigent()


# ── cards ────────────────────────────────────────────────────────────────────────────────────────────────────────


def card_ask(sid: str, elicitation: dict[str, Any]) -> Ask | None:
    """The ask an open question card is, else None (a tool approval or a harness's parked question is no card).
    A card posted with no `ask` metadata is still a question the owner has not answered: a normal decision."""
    params = elicitation.get("params") or {}
    card = params.get("ask_user_question")
    eid = str(elicitation.get("elicitation_id") or "")
    if not isinstance(card, dict) or not (
        eid.startswith(CARD_PREFIX) or params.get("policy_name") == CARD_POLICY
    ):
        return None
    meta = card.get("ask") or {}
    questions = card.get("questions") or [{}]
    first = questions[0] if isinstance(questions[0], dict) else {}
    ask = {
        "id": eid,
        "kind": meta.get("kind") or "decision",
        "blocked_ref": meta.get("blocked_ref") or "session",
        "urgency": meta.get("urgency") or "normal",
        "question": first.get("question") or "",
        "header": first.get("header") or "",
        "session": params.get("target_session_id") or sid,
    }
    if meta.get("done_check"):
        ask["done_check"] = meta["done_check"]
    if elicitation.get("created_at"):
        ask["opened"] = elicitation["created_at"]
    return ask


def open_asks(og: Any) -> list[Ask]:
    """Every open card of the owner's live sessions, once: an ancestor's copy of a child's card is the same ask."""
    found: dict[str, Ask] = {}
    for session in og.call("GET", SESSIONS)["data"]:
        if not session.get("pending_elicitations_count"):
            continue
        for elicitation in og.info(session["id"]).get("pending_elicitations") or []:
            ask = card_ask(session["id"], elicitation)
            if ask and (ask["id"] not in found or ask["session"] == session["id"]):
                found[ask["id"]] = ask
    return list(found.values())


def why_over(ask: Ask) -> str | None:
    """Why GitHub shows the ask over, else None. Each ask is judged in a process of its own with `GH_REPO` set to its
    repo, since the gatekeeper keeps what it read without naming the repo. A `path_exists` needs a checkout, so it is
    judged by `check` alone."""
    repo, _, number = ask.get("blocked_ref", "").partition("#")
    if not (number.isdigit() and repo.count("/") == 1):
        return None
    if ask["kind"] != "approval" and not str(ask.get("done_check", "")).startswith("github_"):
        return None
    said = subprocess.run(
        [sys.executable, str(Path(__file__).resolve()), "why", json.dumps(ask)],
        env={**os.environ, "GH_REPO": repo},
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    if said.returncode:
        print(
            f"ask: {ask['blocked_ref']} {ask['id']}: not checked: {said.stderr.strip()[-300:]}",
            file=sys.stderr,
        )
        return None
    return json.loads(said.stdout)


def judge(ask: Ask) -> str | None:
    """`why_over`'s own process: ask.py's GitHub done checks."""
    module = ask_py()
    name, argument = module.done_check_of(ask["done_check"]) if ask.get("done_check") else ("", "")
    # a plan's or merge's approval must be newer than the ask, which a card with no time can't say
    if name == "github_approval" and argument in ("plan", "merge") and not ask.get("opened"):
        ask = {key: value for key, value in ask.items() if key != "done_check"}
    return module.GitHubStore().done({**ask, "opened": str(ask.get("opened") or "")})


def dismiss(og: Any, ask: Ask) -> None:
    """Withdraw the card. Never `accept`: that would read to the asking session as its user's answer."""
    og.resolve(ask["session"], ask["id"], "cancel")


# ── the store, in ask.py's shape ─────────────────────────────────────────────────────────────────────────────────


class OmnigentStore:
    def __init__(self, og: Any, module: ModuleType) -> None:
        self.og, self.ask = og, module
        self._asks: list[Ask] | None = None

    def every(self) -> list[Ask]:
        if self._asks is None:
            self._asks = open_asks(self.og)
        return self._asks

    def ref(self, text: str) -> str:
        """`owner/repo#12` (written `12` or `#12` too), else the text as the card holds it: `session`, or a ticket."""
        if found := re.fullmatch(r"([\w.-]+/[\w.-]+)?#?(\d+)", text):
            repo = found[1] or self.ask.GitHubStore().repo
            return f"{repo}#{found[2]}"
        return text

    def refs(self, sweep: bool) -> list[str]:
        return sorted({ask["blocked_ref"] for ask in self.every()})

    def read(self, ref: str) -> list[Ask]:
        return [ask for ask in self.every() if ask["blocked_ref"] == ref]

    @contextlib.contextmanager
    def edit(self, ref: str) -> Iterator[list[Ask]]:
        """What ask.py's verbs close is withdrawn."""
        asks = copy.deepcopy(self.read(ref))
        yield asks
        for ask in asks:
            if "closed" in ask:
                dismiss(self.og, ask)
                self._asks = [held for held in self.every() if held["id"] != ask["id"]]

    def done(self, ask: Ask) -> str | None:
        return why_over(ask)


def own_session() -> str:
    if sid := os.environ.get("OMNIGENT_SESSION_ID"):
        return sid
    for name in ("LOOP_SESSION_URL", "OMNIGENT_SESSION_URL"):
        if found := SESSION_LINK.search(os.environ.get(name, "")):
            return found[1]
    return ""


def open_ask(store: OmnigentStore, args: Any) -> Ask:
    """Post a card with the `ask` metadata on the running session, which the owner's answer then reaches."""
    module = store.ask
    if args.done_check:
        module.done_check_of(args.done_check)
        if args.kind == "decision":
            raise module.gk.Refused(
                "ask.py: a decision closes when answered, so it takes no done_check"
            )
    sid = own_session()
    if not sid:
        raise module.gk.Refused(
            "ask.py: the Omnigent store posts a card on the running session, and none is named: run it inside a"
            " session, or call sys_ask_user_question with `ask`"
        )
    ref = store.ref(args.ref)
    replaced = None
    if args.id:
        replaced = next((ask for ask in store.every() if ask["id"] == args.id), None)
        if replaced is None:
            raise module.gk.Refused(
                f"ask.py: the Omnigent store names an ask by its card, and {args.id!r} is no open card: open without --id"
            )
    question = (
        args.question
        or f"Work on {ref} waits on you ({args.kind.replace('_', ' ')}): see the thread?"
    )
    meta = {"kind": args.kind, "blocked_ref": ref, "urgency": args.urgency}
    meta |= {"done_check": args.done_check} if args.done_check else {}
    body = {
        "questions": [
            {
                "question": question,
                "header": args.kind.replace("_", " "),
                "options": [{"label": label} for label in OPTIONS[args.kind]],
            }
        ],
        "ask": meta,
    }
    card = store.og.call("POST", f"/v1/sessions/{sid}/questions", body)
    if replaced:
        dismiss(store.og, replaced)
    return {
        "id": card["question_id"],
        **meta,
        "question": question,
        "session": sid,
        "opened": module.now(),
    }


MAX_LINEAGE_SESSIONS = 16


def _card_status_for(og: Any, sid: str, card: str) -> str:
    found = og.call("GET", f"/v1/sessions/{sid}/questions/{card}")
    status = "resolved_by_session" if found.get("resolved_by") else found.get("status")
    return str(status or "unknown")


def card_status(og: Any, card: str) -> dict[str, str]:
    """The status of a card this session or an ancestor posted: `answered` only when the owner answered it themselves."""
    override = os.environ.get("OMNIGENT_QUESTION_SESSION_ID", "").strip()
    own = own_session()
    primary = os.environ.get("OMNIGENT_RUNNER_PRIMARY_SESSION_ID", "").strip()
    if not override and not own:
        raise LookupError(
            "no running session is named, and a card is read from the one that posted it"
        )

    queue: deque[str] = deque()
    seen: set[str] = set()

    def enqueue(candidate: Any) -> None:
        cid = str(candidate).strip() if candidate else ""
        if cid and cid not in seen:
            seen.add(cid)
            queue.append(cid)

    enqueue(override)
    enqueue(own)

    first_sid = queue[0]
    first_error: Exception | None = None
    visited = 0

    while queue and visited < MAX_LINEAGE_SESSIONS:
        sid = queue.popleft()
        visited += 1
        try:
            status = _card_status_for(og, sid, card)
        except Exception as exc:  # noqa: BLE001 - ancestor lookup errors should not abort the walk
            if sid == first_sid and first_error is None:
                first_error = exc
        else:
            if status != "unknown":
                return {"status": status}

        try:
            info = og.info(sid)
        except Exception:  # noqa: BLE001 - ancestor info errors (e.g. 403/404) should not abort the walk
            info = None
        if isinstance(info, dict):
            enqueue(info.get("parent_session_id"))
            labels = info.get("labels")
            if isinstance(labels, dict):
                enqueue(labels.get("omnigent.created_by_session_id"))
        enqueue(primary)

    if first_error is not None and visited == 1:
        raise first_error
    return {"status": "unknown"}


def running() -> dict[str, Any]:
    """Whether an Omnigent session runs this process, and its link, else its id. The primary session's id marks one but
    never names it: it is the root of the session tree, which may be another session."""
    names = ("OMNIGENT_SESSION_URL", "OMNIGENT_SESSION_LINK", "OMNIGENT_SESSION_ID")
    name = next((os.environ[name] for name in names if os.environ.get(name)), "")
    marks = ("OMNIGENT_SESSION_ID", "OMNIGENT_RUNNER_PRIMARY_SESSION_ID")
    return {"agent": any(os.environ.get(mark) for mark in marks), "name": name}


def serve(argv: list[str]) -> int:
    module = ask_py()
    args = module.parser().parse_args(argv)
    try:
        og = client()
    except Exception as exc:  # noqa: BLE001 - no login or no server, as in a cloud VM
        print(
            f"ask.py: the Omnigent store is out of reach here ({exc}): call sys_ask_user_question with `ask`",
            file=sys.stderr,
        )
        return 1
    try:
        if args.verb == "card":
            print(json.dumps(card_status(og, args.id)))
            return 0
        store = OmnigentStore(og, module)
        if args.verb == "check":
            return module.check_asks(store, args)
        if args.verb == "list":
            found: Any = [ask for _, ask in module.every(store, args.ref)]
        elif args.verb == "open":
            found = open_ask(store, args)
        else:
            found = module.close_ask(store, args)
        print(json.dumps(found, indent=2))
        return 0
    except module.gk.Refused as exc:
        print(exc, file=sys.stderr)
        return 1
    except Exception as exc:  # noqa: BLE001 - the server or a file refused: say so, never a partial list as the truth
        print(f"ask.py: the Omnigent store failed: {exc}", file=sys.stderr)
        return 1


def is_selected(repo: Path | None) -> bool:
    """Whether Omnigent holds this checkout's asks: explicit `backend:` always wins; when unset, active Omnigent
    usage (inside an Omnigent session, `OMNIGENT_SERVER` set, or `~/.omnigent/config.yaml` present) selects it (#5420)."""
    configured = backend(repo)
    if configured is not None:
        return configured == "omnigent"
    return bool(
        running()["agent"]
        or os.environ.get("OMNIGENT_SERVER", "").strip()
        or (Path.home() / ".omnigent" / "config.yaml").is_file()
    )


def main(argv: list[str]) -> int:
    if argv[:1] == ["selected"]:
        return SELECTED if is_selected(checkout()) else NOT_SELECTED
    if argv[:1] == ["session"]:
        print(json.dumps(running()))
        return 0
    if argv[:1] == ["why"]:
        print(json.dumps(judge(json.loads(argv[1]))))
        return 0
    return serve(argv)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
