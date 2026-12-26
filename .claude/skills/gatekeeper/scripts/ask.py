#!/usr/bin/env -S uv run -q --script
# /// script
# requires-python = ">=3.9"
# dependencies = ["PyYAML==6.0.3"]
# ///
"""ask.py: the one record of live work blocked on the owner (`open`, `close`, `list`, `check`), in one store per
setup. references/ask.md has the schema, the stores, the self-closing rules and the adapter contract."""

from __future__ import annotations

import argparse
import contextlib
import datetime
import functools
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import uuid
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

import yaml

sys.dont_write_bytecode = True  # the installed skill folder stays untouched
HERE = Path(__file__).resolve().parent


def load(name: str) -> ModuleType:
    """`<name>.py` beside this file, loaded by path, so this copy's siblings are the ones used."""
    spec = importlib.util.spec_from_file_location(f"ask_{name}", HERE / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


gk = load("gatekeeper")
installed = load("_installed")

KINDS = ("decision", "approval", "owner_step")
URGENCIES = ("normal", "urgent")
ADAPTER = "ask_store_adapter.py"
NOT_SELECTED = 10
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
LABEL = gk.NEEDS_OWNER
MARKER = re.compile(r"<!-- ask:v1 (\[.*\]) -->")
# the local store's block in a ticket file: a fenced YAML mapping that opens with `asks:`
BLOCK = re.compile(r"^```yaml\nasks:\n.*?^```\n", re.MULTILINE | re.DOTALL)
SKIPPED_FOLDERS = {"node_modules", "apm_modules", "__pycache__"}
Ask = dict[str, Any]


def now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ── done checks ──────────────────────────────────────────────────────────────────────────────────────────────────

# every predicate a `done_check` may name, with the form of its argument: nothing else runs, since an ask is read
# from a comment or a file and must never carry a command. Each only reads.
DONE_CHECKS = {
    "github_approval": re.compile(r"(spec|plan|merge)?"),
    "github_pr_closed": re.compile(r""),
    "github_secret": re.compile(r"[A-Za-z_][A-Za-z0-9_]*"),
    "path_exists": re.compile(r"(?!/)(?!.*(^|/)\.\.(/|$)).+"),
}


def done_check_of(text: str) -> tuple[str, str]:
    """(name, argument) of a `done_check` written `name` or `name:argument`; refused off the allowlist."""
    name, _, argument = text.partition(":")
    form = DONE_CHECKS.get(name)
    if form is None or not form.fullmatch(argument):
        raise gk.Refused(
            f"ask.py: {text!r} is no done_check: github_approval[:spec|plan|merge], github_pr_closed,"
            " github_secret:<NAME> or path_exists:<repo-relative path>"
        )
    return name, argument


# ── the GitHub store ─────────────────────────────────────────────────────────────────────────────────────────────


class GitHubStore:
    """One `<!-- ask:v1 [...] -->` comment on the issue or PR, and `needs-owner` on it while any of its asks is open."""

    def ref(self, text: str) -> str:
        found = re.fullmatch(r"(?:([\w.-]+/[\w.-]+)?#)?(\d+)", text)
        if not found:
            raise gk.Refused(f"ask.py: {text!r} is no issue or PR: write 12, #12 or owner/repo#12")
        if found[1] and found[1].lower() != self.repo.lower():
            raise gk.Refused(f"ask.py: {text} is not in this checkout's repo, {self.repo}")
        return f"{self.repo}#{found[2]}"

    @functools.cached_property
    def repo(self) -> str:
        return str(gk.github.rest("repos/{owner}/{repo}")["full_name"])

    @staticmethod
    def number(ref: str) -> int:
        return int(ref.rsplit("#", 1)[1])

    @staticmethod
    def trusted(note: dict[str, Any]) -> bool:
        """Whether the comment is the running account's or a writer's: anyone can comment on a public repo."""
        author = note.get("author")
        if not author or gk.is_bot(author):
            return False
        return bool(author["login"] == gk.viewer() or gk.writer(author["login"]))

    def held(self, number: int) -> tuple[list[str], list[Ask]]:
        """The ids of the item's ask comments, and the asks they hold, a later comment's winning."""
        ids, asks = [], {}
        for note in gk.github.rest_notes(number)["nodes"]:
            found = MARKER.fullmatch(note["body"].split("\n", 1)[0].rstrip("\r"))
            if found and self.trusted(note):
                ids.append(note["id"])
                asks.update({ask["id"]: ask for ask in json.loads(found[1])})
        return ids, list(asks.values())

    def refs(self, sweep: bool) -> list[str]:
        """The items that carry `needs-owner`; `sweep`, closed ones too, whose asks `check` has yet to close."""
        state = "all" if sweep else "open"
        found = gk.github.rest_pages(f"issues?labels={LABEL}&state={state}&per_page=100")
        return [self.ref(str(item["number"])) for item in found if item.get("comments")]

    def read(self, ref: str) -> list[Ask]:
        return self.held(self.number(ref))[1]

    @contextlib.contextmanager
    def edit(self, ref: str) -> Iterator[list[Ask]]:
        # ponytail: no lock; two writers on one item at once can drop one's change, add a compare-and-retry then
        number = self.number(ref)
        ids, asks = self.held(number)
        before = json.dumps(asks)
        yield asks
        is_open = any("closed" not in ask for ask in asks)
        body = self.body(asks)
        gk.denied(body)  # refused before the label, so a refused text leaves nothing behind
        # the label goes on before the comment and comes off after it, so a failure between leaves the item held
        if is_open:
            gk.label(number, LABEL, add=True)
        if json.dumps(asks) != before:
            for comment_id in ids:
                gk.edit_comment(number, comment_id, body)
            if not ids:
                gk.comment(number, body)
            if not is_open:
                gk.label(number, LABEL, add=False)

    @staticmethod
    def body(asks: list[Ask]) -> str:
        data = json.dumps(asks, separators=(",", ":"))
        data = data.replace("<", "\\u003c").replace(
            ">", "\\u003e"
        )  # nothing closes the marker early
        lines = [
            f"- `{ask['id']}` ({ask['kind']}{', urgent' if ask['urgency'] == 'urgent' else ''}):"
            f" {' '.join(ask.get('question', '').split()) or 'see the thread'}"
            + (f" (closed: {ask.get('note') or 'done'})" if "closed" in ask else "")
            for ask in asks
        ]
        heading = (
            "**Waiting on the owner**"
            if any("closed" not in ask for ask in asks)
            else "**Nothing waits on the owner here**"
        )
        return f"<!-- ask:v1 {data} -->\n{heading}\n\n" + "\n".join(lines) + "\n"

    def item(self, ref: str) -> dict[str, Any]:
        return dict(gk.github.rest(f"repos/{{owner}}/{{repo}}/issues/{self.number(ref)}"))

    def approved(self, ref: str, point: str, since: str) -> bool:
        """Whether the item's `point` approval is recorded as the gate reads it, in trusted comments alone, since a
        record closes the ask; a plan's or merge's also has to be newer than the ask, since an older one approved an
        older plan or head."""
        number, item = self.number(ref), self.item(ref)
        notes = [note for note in gk.github.rest_notes(number)["nodes"] if self.trusted(note)]
        if point != "spec":
            notes = [note for note in notes if note["createdAt"] >= since]
        node = {
            "number": number,
            "body": item.get("body") or "",
            "labels": {"nodes": item.get("labels") or []},
            "comments": {"totalCount": len(notes), "nodes": notes},
        }
        if point == "spec":
            return not gk.approvals(f"#{number}", node, point, gk.spec_holder(node))
        # the newest of the owner's `Approved:` and `Withdrawn:` records decides
        status = gk._point_status(node, point, "by", {"owner"}, "owner")
        return status == "approved" and f"approved:{point}" in gk.names(node)

    def done(self, ask: Ask) -> str | None:
        """Why the ask is over by what GitHub shows now, else None."""
        ref = ask["blocked_ref"]
        name, argument = done_check_of(ask["done_check"]) if ask.get("done_check") else ("", "")
        if ask["kind"] == "approval" or name == "github_pr_closed":
            item = self.item(ref)
            if "pull_request" in item and item["state"] == "closed":
                return "the PR is merged or closed"
        if name == "github_approval" and self.approved(ref, argument or "spec", ask["opened"]):
            return f"the {argument or 'spec'} approval is recorded"
        if name == "github_secret":
            try:
                gk.github.gh("api", f"repos/{{owner}}/{{repo}}/actions/secrets/{argument}")
            except subprocess.CalledProcessError as exc:
                if "404" not in (exc.stderr or ""):
                    raise
                return None
            return f"the secret {argument} is set"
        return None


# ── the local-ticket store ───────────────────────────────────────────────────────────────────────────────────────


class LocalStore:
    """An `asks:` block in the blocked ticket's file; no forge call at all."""

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()

    def ref(self, text: str) -> str:
        path = (self.root / text).resolve()
        if not (path.is_relative_to(self.root) and path.is_file() and path.suffix == ".md"):
            raise gk.Refused(f"ask.py: {text!r} is no ticket file (.md) of this checkout")
        return path.relative_to(self.root).as_posix()

    def read(self, ref: str) -> list[Ask]:
        found = BLOCK.findall((self.root / ref).read_text(encoding="utf-8"))
        if not found:
            return []
        block = found[-1][len("```yaml\n") : -len("```\n")]
        return list(yaml.safe_load(block)["asks"] or [])

    def refs(self, sweep: bool) -> list[str]:
        found = []
        for folder, folders, files in os.walk(self.root):
            # hidden folders are tools' own, except .scratch, where local tickets go by default
            folders[:] = [
                name
                for name in folders
                if name not in SKIPPED_FOLDERS and (name == ".scratch" or not name.startswith("."))
            ]
            for name in files:
                path = Path(folder) / name
                if name.endswith(".md") and BLOCK.search(path.read_text("utf-8", errors="replace")):
                    found.append(path.relative_to(self.root).as_posix())
        return sorted(found)

    @contextlib.contextmanager
    def edit(self, ref: str) -> Iterator[list[Ask]]:
        path, asks = self.root / ref, self.read(ref)
        before = json.dumps(asks)
        yield asks
        if json.dumps(asks) == before:
            return
        text = path.read_text(encoding="utf-8")
        dumped = yaml.safe_dump({"asks": asks}, sort_keys=False, allow_unicode=True)
        block = f"```yaml\n{dumped}```\n"
        held = list(BLOCK.finditer(text))
        if held:
            text = text[: held[-1].start()] + block + text[held[-1].end() :]
        else:
            text = text.rstrip("\n") + "\n\n" + block
        handle, temporary = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            out.write(text)
        os.chmod(temporary, path.stat().st_mode)
        os.replace(temporary, path)

    def done(self, ask: Ask) -> str | None:
        return None


# ── store selection ──────────────────────────────────────────────────────────────────────────────────────────────


def installed_adapter() -> Path | None:
    """The adapter another package ships as `scripts/ask_store_adapter.py` in one of its skills: looked for by file
    name, in the places a sibling skill is installed (_installed.py), naming no package."""
    own = HERE.parent
    plugin = own.parent.parent
    root = plugin.parent
    folders = sorted(own.parent.glob("*"))
    folders += sorted(root.glob("[!.]*/skills/*")) + sorted(root.glob(".agents/plugins/*/skills/*"))
    if (plugin / installed.PLUGIN).is_file() and not (root / installed.MARKETPLACE).is_file():
        folders += installed.newest(root.parent.glob("[!.]*/[!.]*/skills/*"))
    cache = Path.home() / ".claude" / "plugins" / "cache"
    folders += installed.newest(cache.glob("[!.]*/[!.]*/[!.]*/skills/*"))
    for folder in folders:
        script = folder / "scripts" / ADAPTER
        if script.is_file() and installed.usable(folder):
            return script
    return None


def adapter_store() -> Path | None:
    """The installed adapter when it says it holds this checkout's asks (`selected` exits 0; NOT_SELECTED says it
    doesn't); any other exit is refused, since falling back would split the asks between two stores."""
    adapter = installed_adapter()
    if adapter is None:
        return None
    said = subprocess.run(
        [sys.executable, str(adapter), "selected"], capture_output=True, text=True, check=False
    )
    if said.returncode == 0:
        return adapter
    if said.returncode == NOT_SELECTED:
        return None
    raise gk.Refused(
        f"ask.py: {adapter} could not say whether it holds this checkout's asks"
        f" (exit {said.returncode}): {said.stderr.strip()}"
    )


def local_tracker() -> bool:
    """Whether .gatekeeper.yml, read as the gate reads it, says `tracker: local`."""
    _, policy = gk.project()
    return policy is not None and gk.block(policy).get("tracker") == "local"


# ── verbs ────────────────────────────────────────────────────────────────────────────────────────────────────────


def every(store: Any, ref: str | None, sweep: bool = False) -> list[tuple[str, Ask]]:
    """(ref, open ask) for `ref`, or for every item the store holds."""
    refs = [store.ref(ref)] if ref else store.refs(sweep)
    return [(found, ask) for found in refs for ask in store.read(found) if "closed" not in ask]


def shut(store: Any, ref: str, ask_id: str, note: str) -> Ask:
    with store.edit(ref) as asks:
        ask = next((ask for ask in asks if ask["id"] == ask_id), None)
        if ask is None:
            raise gk.Refused(f"ask.py: {ref} holds no ask {ask_id!r}")
        if "closed" not in ask:
            ask.update(closed=now(), note=note)
    return ask


def open_ask(store: Any, args: argparse.Namespace) -> Ask:
    ask_id = args.id or f"ask-{uuid.uuid4().hex[:8]}"
    if not ID.fullmatch(ask_id):
        raise gk.Refused(f"ask.py: {ask_id!r} is no id: up to 64 of letters, digits, `.`, `_`, `-`")
    if args.done_check:
        name, _ = done_check_of(args.done_check)
        if args.kind == "decision":
            raise gk.Refused("ask.py: a decision closes when answered, so it takes no done_check")
        if isinstance(store, LocalStore) and name.startswith("github_"):
            raise gk.Refused(f"ask.py: {name} reads GitHub, which a local tracker never does")
    ref = store.ref(args.ref)
    with store.edit(ref) as asks:
        held = next((ask for ask in asks if ask["id"] == ask_id), None)
        if held and "closed" in held:
            raise gk.Refused(
                f"ask.py: {ask_id} is closed: a later need is a new ask, with a new id"
            )
        ask = {"id": ask_id, "kind": args.kind, "blocked_ref": ref, "urgency": args.urgency}
        ask |= {"done_check": args.done_check} if args.done_check else {}
        ask |= {"question": args.question} if args.question else {}
        ask["opened"] = held["opened"] if held else now()
        if held:
            asks[asks.index(held)] = ask
        else:
            asks.append(ask)
    return ask


def close_approvals(store: Any, args: argparse.Namespace) -> dict[str, list[Ask]]:
    """Close the item's open approval asks that `args.approval`, a recorded approval, answers: one whose
    `github_approval` names another point stays open. Also the asks still open there, so a caller keeps its hold."""
    if args.id or not args.ref:
        raise gk.Refused("ask.py: close --approval takes --ref and no id")
    ref = store.ref(args.ref)
    closed, still = [], []
    for ask in [ask for ask in store.read(ref) if "closed" not in ask]:
        name, _, argument = ask.get("done_check", "").partition(":")
        other = name == "github_approval" and (argument or "spec") != args.approval
        if ask["kind"] == "approval" and not other:
            closed.append(shut(store, ref, ask["id"], f"the {args.approval} approval is recorded"))
        else:
            still.append(ask)
    return {"closed": closed, "open": still}


def close_ask(store: Any, args: argparse.Namespace) -> Any:
    if args.approval:
        return close_approvals(store, args)
    if not args.id:
        raise gk.Refused("ask.py: close takes an ask's id, or --approval with --ref")
    if args.ref:
        return shut(store, store.ref(args.ref), args.id, args.note)
    found = sorted({ref for ref, ask in every(store, None, sweep=True) if ask["id"] == args.id})
    if len(found) != 1:
        where = (
            f"on {', '.join(found)}: name one with --ref"
            if found
            else "nowhere: name it with --ref"
        )
        raise gk.Refused(f"ask.py: ask {args.id!r} is open {where}")
    return shut(store, found[0], args.id, args.note)


def check_asks(store: Any, args: argparse.Namespace) -> int:
    """Close every open ask that is over; exit 3 while any is still open."""
    closed, waiting = [], []
    for ref, ask in every(store, args.ref, sweep=True):
        # the ref the ask sits on, whatever its text says, so an ask never judges another item
        ask = {**ask, "blocked_ref": ref}
        try:
            name, argument = done_check_of(ask["done_check"]) if ask.get("done_check") else ("", "")
            why = store.done(ask)
            if not why and name == "path_exists" and (gk.toplevel() / argument).exists():
                why = f"{argument} exists"
        except (gk.Refused, subprocess.CalledProcessError) as exc:
            print(
                f"ask.py: {ref} {ask['id']}: not checked: {getattr(exc, 'stderr', '') or exc}",
                file=sys.stderr,
            )
            why = None
        if why:
            closed.append(shut(store, ref, ask["id"], why))
        else:
            waiting.append(ask)
    print(json.dumps({"closed": closed, "open": waiting}, indent=2))
    return 3 if waiting else 0


def parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(prog="ask.py", description=(__doc__ or "").split("\n\n")[0])
    verbs = top.add_subparsers(dest="verb", required=True)
    opening = verbs.add_parser("open", help="record that work is blocked on the owner")
    opening.add_argument("--kind", choices=KINDS, required=True)
    opening.add_argument("--ref", required=True, help="the blocked issue, PR or ticket file")
    opening.add_argument("--question", help="what the owner is asked")
    opening.add_argument("--urgency", choices=URGENCIES, default="normal")
    opening.add_argument("--done-check", help="a read-only predicate that closes the ask")
    opening.add_argument("--id")
    opening.add_argument("--repo", help="owner/name: its GitHub store, with no checkout of it")
    closing = verbs.add_parser("close", help="close an ask: answered, or done")
    closing.add_argument("id", nargs="?")
    closing.add_argument(
        "--approval",
        choices=("spec", "plan", "merge"),
        help="in place of an id: every approval ask on --ref that this recorded approval answers",
    )
    closing.add_argument("--ref")
    closing.add_argument("--note", default="done", help="the answer, or why it is over")
    for name, said in (("list", "the open asks"), ("check", "close every ask that is over")):
        verb = verbs.add_parser(name, help=said)
        verb.add_argument("--ref")
        verb.add_argument("--repo", help="owner/name: its GitHub store, with no checkout of it")
        if name == "list":
            verb.add_argument(
                "--adapter",
                action="store_true",
                help="only what an adapter holds: a built-in store's asks show on the item itself",
            )
    card = verbs.add_parser("card", help="the status of a question card an adapter holds")
    card.add_argument("id")
    verbs.add_parser("session", help="whether an installed adapter's runner runs this process")
    return top


def main(argv: list[str]) -> int:
    args = parser().parse_args(argv)
    try:
        if (
            args.verb == "session"
        ):  # whichever store holds the asks: the runner is the one that knows
            if runner := installed_adapter():
                return subprocess.run([sys.executable, str(runner), *argv], check=False).returncode
            print(json.dumps({"agent": False}))
            return 0
        repo = getattr(args, "repo", None)
        root = None if repo else gk.toplevel()
        adapter = adapter_store()
        if adapter and repo:
            raise gk.Refused(
                "ask.py: --repo reads the GitHub store, and this setup's asks are the adapter's"
            )
        if adapter:
            return subprocess.run([sys.executable, str(adapter), *argv], check=False).returncode
        if args.verb == "card":  # a built-in store holds no card to check
            print(json.dumps({"status": "unchecked"}))
            return 0
        if getattr(args, "adapter", False):
            print("[]")
            return 0
        store: Any
        if repo:
            os.environ["GH_REPO"] = repo  # this process reads and writes that one repo
            store = GitHubStore()
        else:
            assert root
            store = LocalStore(root) if local_tracker() else GitHubStore()
        if args.verb == "check":
            return check_asks(store, args)
        if args.verb == "list":
            found: Any = [{**ask, "blocked_ref": ref} for ref, ask in every(store, args.ref)]
        else:
            found = (open_ask if args.verb == "open" else close_ask)(store, args)
        print(json.dumps(found, indent=2))
        return 0
    except gk.Refused as exc:
        print(exc, file=sys.stderr)
        return 1
    except subprocess.CalledProcessError as exc:
        print(f"ask.py: {' '.join(map(str, exc.cmd))} failed: {exc.stderr}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
