#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = ["PyYAML==6.0.3"]
# ///
"""Select the tests a change affects from a repo's declared targets; any language, any runner.

    uv run select_affected.py (--base <ref> | --files <path>... | paths on stdin)
        [--config <file>] [--format json|lines|args] [--template <t>] [--full-token <t>]
        [--platform <name>] [--max-suites <n>] [--skip-file <file>] [--known-suites <file>]
        [--extra-suite <name>]...

references/select-affected.md has the config, the output and how to wire it into `checks.changed`.
When it can't tell, the answer is `full`. Exit 0 for any selection, 2 for a usage or config error
(which still prints a `full` answer for a bad config).
"""

from __future__ import annotations

import argparse
import json
import re
import shlex
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, NamedTuple

import yaml

CONFIG = ".agents/affected-tests.yml"
FULL_TOKEN = "__FULL__"
COMMAND_TIMEOUT = 300  # seconds, for graph_command, known_suites_command and file_tests_command
MAX_AGE = "7d"  # file_tests_max_age when the config names none
CLOCK_SKEW = 300  # seconds a map's timestamp may lie in the future
AGE_UNITS = {"m": 60, "h": 3600, "d": 86400}
PLACEHOLDER = re.compile(r"\{(\*\*)?([A-Za-z_]\w*)\}")
TOKEN = re.compile(r"\{\*\*[A-Za-z_]\w*\}/?|\{[A-Za-z_]\w*\}|\*\*/|\*\*|\*|\?")


class ConfigError(Exception):
    pass


class GitError(Exception):
    pass


class CommandError(Exception):
    """A configured command (graph_command, known_suites_command, file_tests_command) gave no usable
    answer."""


class Rule(NamedTuple):
    source: re.Pattern[str]
    test: str
    suite: str


class Target(NamedTuple):
    name: str
    paths: list[re.Pattern[str]]
    tests: list[str]
    depends_on: list[str]
    rules: list[Rule]
    template: str | None


class Config(NamedTuple):
    full: list[re.Pattern[str]]
    ignore: list[re.Pattern[str]]
    targets: list[Target]
    max_suites: int | None
    platforms: dict[str, list[str]]
    skip_suites: list[str]
    known_suites: list[str] | None
    known_suites_command: str | None
    list_files: list[Path]  # files the config points at; a change to one is a config change
    file_tests_command: str | None
    file_tests_max_age: int  # seconds


def compile_glob(glob: str) -> re.Pattern[str]:
    """A path glob: `*` and `?` stay inside a segment, `**` crosses them, `{x}` captures part of a
    segment and `{**x}/` any number of directories; everything else, `[` included, is literal."""
    if glob.endswith("/"):
        glob += "**"
    if "{" in TOKEN.sub("", glob) or "}" in TOKEN.sub("", glob):
        # `{a,b}` would be literal and match nothing, so a full_suite_globs entry would never fire
        raise ConfigError(f"{glob}: braces only name a placeholder, list each alternative")
    out, seen, at = [], set(), 0
    for match in TOKEN.finditer(glob):
        out.append(re.escape(glob[at : match.start()]))
        at, token = match.end(), match.group()
        if token == "**/":
            out.append("(?:.*/)?")
        elif token == "**":
            out.append(".*")
        elif token == "*":
            out.append("[^/]*")
        elif token == "?":
            out.append("[^/]")
        else:
            deep, name = PLACEHOLDER.match(token).groups()
            body = f"(?P={name})" if name in seen else f"(?P<{name}>{'.+' if deep else '[^/]+'})"
            seen.add(name)
            if deep and token.endswith("/"):
                out.append(f"(?:{body}/)?")
            else:
                out.append(body + ("/" if token.endswith("/") else ""))
    out.append(re.escape(glob[at:]))
    return re.compile("".join(out), re.DOTALL)


def matches(path: str, globs: list[re.Pattern[str]]) -> bool:
    return any(glob.fullmatch(path) for glob in globs)


def fill(template: str, values: dict[str, str | None]) -> str:
    """`template` with each placeholder replaced; an empty `{**x}/` takes its slash with it."""

    def replace(match: re.Match[str]) -> str:
        value = values[match.group(1)]
        return value + match.group(2) if value else ""

    return re.sub(r"\{(?:\*\*)?([A-Za-z_]\w*)\}(/?)", replace, template)


class UniqueKeys(yaml.SafeLoader):
    """A repeated key would silently drop the first one's paths."""


def _mapping(loader: UniqueKeys, node: yaml.MappingNode) -> dict[Any, Any]:
    keys = [loader.construct_object(key, deep=True) for key, _ in node.value]
    repeated = sorted({str(key) for key in keys if keys.count(key) > 1})
    if repeated:
        raise ConfigError(f"repeated key: {', '.join(repeated)}")
    return loader.construct_mapping(node, deep=True)


UniqueKeys.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _mapping)


def table(value: Any, where: str, required: tuple[str, ...], optional: tuple[str, ...]) -> dict:
    if not isinstance(value, dict):
        raise ConfigError(f"{where} must be a mapping")
    unknown = sorted(str(key) for key in value if key not in required + optional)
    if unknown:
        raise ConfigError(f"{where} has an unknown key: {', '.join(unknown)}")
    missing = [key for key in required if key not in value]
    if missing:
        raise ConfigError(f"{where} lacks: {', '.join(missing)}")
    return value


def strings(value: Any, where: str) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(v, str) and v for v in value):
        raise ConfigError(f"{where} must be a list of non-empty strings")
    return value


def string(value: Any, where: str) -> str:
    return strings([value], where)[0]


def globs(value: Any, where: str) -> list[re.Pattern[str]]:
    try:
        return [compile_glob(glob) for glob in strings(value, where)]
    except re.error as error:
        raise ConfigError(f"{where}: {error}") from error


def rule(value: Any, where: str) -> Rule:
    keys = table(value, where, ("source", "test"), ("suite",))
    source = string(keys["source"], f"{where}.source")
    test = string(keys["test"], f"{where}.test")
    suite = string(keys.get("suite", test), f"{where}.suite")
    names = {name for _, name in PLACEHOLDER.findall(source)}
    unknown = sorted({name for _, name in PLACEHOLDER.findall(test + suite)} - names)
    if unknown:
        raise ConfigError(f"{where} uses a placeholder its source lacks: {', '.join(unknown)}")
    return Rule(globs([source], f"{where}.source")[0], test, suite)


def parse_yaml(text: str) -> Any:
    return yaml.load(text, Loader=UniqueKeys)


def read_yaml(path: Path) -> Any:
    try:
        return parse_yaml(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError, TypeError) as error:
        raise ConfigError(f"can't read {path}: {' '.join(str(error).split())}") from error


def read_names(path: Path) -> list[str]:
    """One suite name per line; blank lines and lines starting with `#` don't count."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as error:
        raise ConfigError(f"can't read {path}: {' '.join(str(error).split())}") from error
    return [line.strip() for line in lines if line.strip() and not line.lstrip().startswith("#")]


def output_of(root: Path, command: str, key: str) -> str:
    """The stdout of a configured command, run at the repo root without a shell."""
    try:
        run = subprocess.run(
            shlex.split(command),
            cwd=root,
            capture_output=True,
            check=False,
            encoding="utf-8",
            timeout=COMMAND_TIMEOUT,
        )
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        raise CommandError(f"{key} failed: {' '.join(str(error).split())}") from error
    if run.returncode:
        said = " ".join(run.stderr.split())[-300:]
        raise CommandError(f"{key} exited {run.returncode}: {said}".rstrip(": "))
    return run.stdout


def template_problem(template: str) -> str | None:
    if "{suite}" not in template:
        return "needs {suite}"
    try:
        shlex.split(template)
    except ValueError as error:
        return str(error)
    return None


def targets_of(value: Any) -> list[Target]:
    if not isinstance(value, list) or not value:
        raise ConfigError("targets must be a non-empty list")
    targets = []
    for index, entry in enumerate(value):
        where = f"targets[{index}]"
        keys = table(
            entry, where, ("name", "paths", "tests"), ("depends_on", "naming_rules", "template")
        )
        rules = keys.get("naming_rules", [])
        if not isinstance(rules, list):
            raise ConfigError(f"{where}.naming_rules must be a list")
        template = None
        if "template" in keys:
            template = string(keys["template"], f"{where}.template")
            problem = template_problem(template)
            if problem:
                raise ConfigError(f"{where}.template: {problem}")
        targets.append(
            Target(
                string(keys["name"], f"{where}.name"),
                globs(keys["paths"], f"{where}.paths"),
                strings(keys["tests"], f"{where}.tests"),
                strings(keys.get("depends_on", []), f"{where}.depends_on"),
                [rule(r, f"{where}.naming_rules[{i}]") for i, r in enumerate(rules)],
                template,
            )
        )
    names = [target.name for target in targets]
    repeated = sorted({name for name in names if names.count(name) > 1})
    if repeated:
        raise ConfigError(f"two targets are named: {', '.join(repeated)}")
    unknown = sorted({d for target in targets for d in target.depends_on} - set(names))
    if unknown:
        raise ConfigError(f"depends_on names no target: {', '.join(unknown)}")
    return targets


def generated_targets(root: Path, command: str) -> list[Target]:
    output = output_of(root, command, "graph_command")
    try:
        return targets_of(table(parse_yaml(output), "its output", ("targets",), ())["targets"])
    except (yaml.YAMLError, TypeError, ConfigError) as error:
        raise CommandError(f"graph_command output: {' '.join(str(error).split())}") from error


def seconds(value: Any, where: str) -> int:
    match = re.fullmatch(r"([1-9][0-9]*)([mhd])", value) if isinstance(value, str) else None
    if not match:
        raise ConfigError(f"{where} must be a whole number above 0 and m, h or d, like 7d")
    return int(match.group(1)) * AGE_UNITS[match.group(2)]


def load(path: Path, root: Path | None = None) -> Config:
    """The config; `root` is where its relative files are and its commands run."""
    root = path.parent if root is None else root
    top = table(
        read_yaml(path),
        "the config",
        (),
        (
            "targets",
            "graph_command",
            "full_suite_globs",
            "ignore_globs",
            "max_suites",
            "platforms",
            "skip_suites",
            "known_suites",
            "known_suites_command",
            "file_tests_command",
            "file_tests_max_age",
        ),
    )
    if ("targets" in top) == ("graph_command" in top):
        raise ConfigError("the config needs exactly one of targets and graph_command")
    if "known_suites" in top and "known_suites_command" in top:
        raise ConfigError("give known_suites or known_suites_command, not both")
    cap = top.get("max_suites")
    if "max_suites" in top and (type(cap) is not int or cap < 1):
        raise ConfigError("max_suites must be a whole number above 0")
    platforms, list_files = top.get("platforms", {}), []
    if isinstance(platforms, str):
        list_files.append(root / platforms)
        platforms = read_yaml(root / platforms)
    if not isinstance(platforms, dict) or not all(isinstance(k, str) for k in platforms):
        raise ConfigError("platforms must map suite or target names to platform lists")
    platforms = {key: strings(value, f"platforms.{key}") for key, value in platforms.items()}
    known = top.get("known_suites")
    command = top.get("known_suites_command")
    full = globs(top.get("full_suite_globs", []), "full_suite_globs")
    ignore = globs(top.get("ignore_globs", []), "ignore_globs")
    skip = strings(top.get("skip_suites", []), "skip_suites")
    if "known_suites" in top:
        known = strings(known, "known_suites")
    if "known_suites_command" in top:
        command = string(command, "known_suites_command")
    mapper = None
    if "file_tests_command" in top:
        mapper = string(top["file_tests_command"], "file_tests_command")
    elif "file_tests_max_age" in top:
        raise ConfigError("file_tests_max_age needs file_tests_command")
    age = seconds(top.get("file_tests_max_age", MAX_AGE), "file_tests_max_age")
    # last, so a config error is reported before a command runs
    targets = (
        generated_targets(root, string(top["graph_command"], "graph_command"))
        if "graph_command" in top
        else targets_of(top["targets"])
    )
    return Config(
        full, ignore, targets, cap, platforms, skip, known, command, list_files, mapper, age
    )


def git(root: Path, *args: str) -> str:
    try:
        run = subprocess.run(
            ["git", "-C", str(root), *args],
            capture_output=True,
            check=False,
            encoding="utf-8",
            errors="surrogateescape",
        )
    except OSError as error:
        raise GitError(str(error)) from error
    if run.returncode:
        raise GitError(run.stderr.strip() or f"git {args[0]} exited {run.returncode}")
    return run.stdout


def nul(output: str) -> list[str]:
    return [item for item in output.split("\0") if item]


def changed_since(root: Path, base: str) -> list[str]:
    """Commits since the merge base plus what is uncommitted or untracked; a move counts under
    both of its names."""
    merge_base = git(root, "merge-base", "--end-of-options", base, "HEAD").strip()
    diff = ("diff", "--name-only", "-z", "--no-renames", "--no-relative")
    tracked = git(root, *diff, "--ignore-submodules=none", merge_base, "--")
    untracked = git(root, "ls-files", "-z", "--others", "--exclude-standard")
    return sorted(set(nul(tracked) + nul(untracked)))


def repo_files(root: Path) -> list[str]:
    try:
        listed = nul(git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard"))
    except GitError:
        listed = [path.relative_to(root).as_posix() for path in root.rglob("*")]
    return sorted(path for path in set(listed) if (root / path).is_file())


def result(
    mode: str,
    reason: str,
    targets: list[str] | None = None,
    suites: list[str] | None = None,
    unmapped: list[str] | None = None,
    suite_reasons: dict[str, list[str]] | None = None,
    full_files: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "mode": mode,
        "reason": reason,
        "targets": targets or [],
        "suites": suites or [],
        "unmapped": unmapped or [],
        "suite_reasons": suite_reasons or {},
        "full_files": full_files or [],
    }


def narrowed(root: Path, target: Target, files: list[str]) -> list[tuple[str, str]] | None:
    """The (suite, changed file) pairs the naming rules give for a target's changed files; None when any file has no
    rule whose test exists, so the target runs whole (a suite that doesn't exist runs no test)."""
    suites: list[tuple[str, str]] = []
    for path in files:
        found = []
        for naming in target.rules:
            match = naming.source.fullmatch(path)
            if match and (root / fill(naming.test, match.groupdict())).is_file():
                found.append(fill(naming.suite, match.groupdict()))
        if not found or not (root / path).is_file():
            return None
        suites += [(suite, path) for suite in found]
    return suites


def unique_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """A repeated key would silently drop the first one's tests."""
    if len({key for key, _ in pairs}) != len(pairs):
        raise ValueError("a key is repeated")
    return dict(pairs)


def map_age(root: Path, generated_at: Any, commit: Any) -> float:
    """The age in seconds of the map's oldest provenance; the commit must be in HEAD's history, since a map of
    other code says nothing about this one."""
    now, times = datetime.now(timezone.utc).timestamp(), []
    if generated_at is not None:
        text = string(generated_at, "generated_at")
        moment = datetime.fromisoformat(text[:-1] + "+00:00" if text.endswith("Z") else text)
        if moment.tzinfo is None:
            raise ValueError("generated_at needs a time zone")
        times.append(moment.timestamp())
    if commit is not None:
        sha = string(commit, "commit")
        if not re.fullmatch(r"[0-9a-f]{7,64}", sha):
            raise ValueError("commit must be a hex commit id")
        try:
            git(root, "merge-base", "--is-ancestor", sha, "HEAD")
            times.append(float(git(root, "show", "-s", "--format=%ct", sha, "--")))
        except GitError as error:
            raise ValueError(f"commit {sha} is not in HEAD's history") from error
    if not times:
        raise ValueError("needs commit or generated_at")
    if max(times) > now + CLOCK_SKEW:
        raise ValueError("its time is in the future")
    return now - min(times)


def file_tests(root: Path, command: str, max_age: int) -> dict[str, list[str]]:
    """The fresh, valid map of `file_tests_command`: each source file to the test files that exercise it."""
    output = output_of(root, command, "file_tests_command")
    try:
        top = table(
            json.loads(output, object_pairs_hook=unique_pairs),
            "its output",
            ("files",),
            ("commit", "generated_at"),
        )
        if not isinstance(top["files"], dict):
            raise ConfigError("files must be a mapping")
        files = {path: strings(tests, f"files.{path}") for path, tests in top["files"].items()}
        age = map_age(root, top.get("generated_at"), top.get("commit"))
    except (ValueError, ConfigError, OverflowError, RecursionError) as error:
        raise CommandError(f"file_tests_command output: {' '.join(str(error).split())}") from error
    if age > max_age:
        raise CommandError(f"the map is {int(age // 3600)}h old, past file_tests_max_age")
    return files


def suites_of(config: Config, test: str) -> list[tuple[str, Target]]:
    """What the runner takes for a test file: the suite of a naming rule whose test is that file itself, else the
    path where a target's `tests` name it; none when neither does."""
    named = []
    for target in config.targets:
        for naming in target.rules:
            match = naming.source.fullmatch(test)
            if match and fill(naming.test, match.groupdict()) == test:
                named.append((fill(naming.suite, match.groupdict()), target))
    if named:
        return named
    return [
        (test, target)
        for target in config.targets
        if any(compile_glob(e).fullmatch(test) if "*" in e else e == test for e in target.tests)
    ]


def from_map(
    config: Config, root: Path, mapping: dict[str, list[str]], changed: list[str]
) -> dict[str, list[tuple[str, Target]]]:
    """The suites of each changed file the map can answer for. A file it can't is left out, to select as without
    a map: not listed or listed with no test, gone, or with a listed test that is gone or has no suite name."""
    existing = set(repo_files(root))
    hits = {}
    for path in changed:
        tests = mapping.get(path)
        if not tests or path not in existing:
            continue
        named = [suites_of(config, test) if test in existing else [] for test in tests]
        if all(named):
            # a changed test runs itself, whatever the map lists for it
            named.append(suites_of(config, path))
            hits[path] = [pair for pairs in named for pair in pairs]
    return hits


def select(
    config: Config, root: Path, changed: list[str], config_paths: set[str]
) -> dict[str, Any]:
    full, unmapped, causes = [], [], []
    direct: dict[str, list[str]] = {}
    for path in changed:
        owners = [target for target in config.targets if matches(path, target.paths)]
        if path in config_paths:
            full.append(f"the selector's config changed: {path}")
            causes.append(path)
        elif matches(path, config.full):
            full.append(f"full_suite_globs matches {path}")
            causes.append(path)
        elif matches(path, config.ignore):
            continue
        elif owners:
            for target in owners:
                direct.setdefault(target.name, []).append(path)
        else:
            unmapped.append(path)
    if unmapped:
        full.append(f"no target or ignore glob matches {', '.join(unmapped)}")
    if full:
        return result("full", "; ".join(full), unmapped=unmapped, full_files=causes + unmapped)
    if not direct:
        return result("none", "every changed file is ignored" if changed else "no file changed")

    changed_files = list(dict.fromkeys(path for files in direct.values() for path in files))
    hits: dict[str, list[tuple[str, Target]]] = {}
    note = ""
    if config.file_tests_command is not None:
        try:
            mapping = file_tests(root, config.file_tests_command, config.file_tests_max_age)
            hits = from_map(config, root, mapping, changed_files)
        except CommandError as error:
            note = f"; file-tests map not used: {error}"
    # what the map did not answer for selects by target, naming rule and dependency
    rest = {name: [p for p in files if p not in hits] for name, files in direct.items()}
    rest = {name: files for name, files in rest.items() if files}

    # each dependent, with the changed targets it depends on
    dependents: dict[str, list[str]] = {}
    for origin in (t.name for t in config.targets if t.name in rest):
        queue, seen = [origin], set()
        while queue:
            name = queue.pop()
            for target in config.targets:
                if name in target.depends_on and target.name not in seen:
                    seen.add(target.name)
                    queue.append(target.name)
                    dependents.setdefault(target.name, []).append(origin)

    reasons: dict[str, list[str]] = {}
    owners_of: dict[str, list[Target]] = {}

    def pick(target: Target, suite: str, why: str) -> None:
        if target not in owners_of.setdefault(suite, []):
            owners_of[suite].append(target)
        if why not in reasons.setdefault(suite, []):
            reasons[suite].append(why)

    listed: list[str] | None = None
    for target in config.targets:
        if target.name not in rest and target.name not in dependents:
            continue
        own = None
        if target.name not in dependents:
            own = narrowed(root, target, rest[target.name])
        if own is not None:
            for suite, path in own:
                pick(target, suite, f"naming rule of {target.name} for {path}")
            continue
        why = (
            [f"{target.name} changed: {', '.join(rest[target.name])}"]
            if target.name in rest
            else []
        )
        why += [
            f"{target.name} depends on {origin}, changed: {', '.join(rest[origin])}"
            for origin in dependents.get(target.name, [])
            if origin != target.name
        ]
        for entry in target.tests:
            found = [entry]
            if "*" in entry:
                listed = repo_files(root) if listed is None else listed
                pattern = compile_glob(entry)
                found = [path for path in listed if pattern.fullmatch(path)]
                if not found:
                    return result(
                        "full",
                        f"target {target.name}: tests glob {entry} matches no file",
                        full_files=changed_files,
                    )
            for suite in found:
                for reason in why:
                    pick(target, suite, reason)
    # asked before the map's suites join, so they can't hide a file that selects no test by itself
    if rest and not reasons:
        affected = [t.name for t in config.targets if t.name in rest or t.name in dependents]
        return result(
            "full",
            f"the affected targets declare no tests: {', '.join(affected)}",
            full_files=changed_files,
        )
    for path, pairs in hits.items():
        for suite, target in pairs:
            pick(target, suite, f"file-tests map for {path}")
    picked = {target.name for owners in owners_of.values() for target in owners}
    names = [
        t.name
        for t in config.targets
        if t.name in direct or t.name in dependents or t.name in picked
    ]
    changed_in = ", ".join(t.name for t in config.targets if t.name in direct)
    answer = result(
        "selected", f"changed: {changed_in}{note}", names, list(reasons), suite_reasons=reasons
    )
    return answer | {"owners": owners_of, "changed": changed_files}


def parents(suite: str) -> list[str]:
    """`a/b/c`, `a/b`, `a`: a name and the ones it is nested in."""
    parts = suite.split("/")
    return ["/".join(parts[:end]) for end in range(len(parts), 0, -1)]


def platforms_of(config: Config, suite: str, owners: list[Target]) -> set[str] | None:
    """The platforms a suite is assigned to; None means every platform."""
    for name in parents(suite):
        if name in config.platforms:
            return set(config.platforms[name])
    if not owners or any(target.name not in config.platforms for target in owners):
        return None
    return {tag for target in owners for tag in config.platforms[target.name]}


def finish(
    config: Config, root: Path, answer: dict[str, Any], args: argparse.Namespace
) -> dict[str, Any]:
    """What happens to a selection, in order: extras, platform, skips, existence, cap."""
    owners: dict[str, list[Target]] = answer.pop("owners", {})
    changed: list[str] = answer.pop("changed", [])
    if answer["mode"] == "full":
        return answer
    suites: list[str] = answer["suites"]
    reasons: dict[str, list[str]] = answer["suite_reasons"]
    for suite in args.extra_suite:
        if suite not in suites:
            suites.append(suite)
        if "extra-suite" not in reasons.setdefault(suite, []):
            reasons[suite].append("extra-suite")
    if not suites:
        return answer
    if answer["mode"] == "none":
        answer |= {"mode": "selected", "reason": f"extra-suite; {answer['reason']}"}

    def keep(kept: list[str]) -> None:
        answer["suites"] = kept
        answer["suite_reasons"] = {suite: reasons[suite] for suite in kept}

    if args.platform is not None:
        tagged = {tag for tags in config.platforms.values() for tag in tags}
        if config.platforms and args.platform not in tagged:
            return result(
                "full", f"no platform assignment names {args.platform}", full_files=changed
            )
        here = []
        for suite in suites:
            on = platforms_of(config, suite, owners.get(suite, []))
            if on is None or args.platform in on:
                here.append(suite)
        keep(suites := here)
        if not suites:
            return result("none", f"no selected suite runs on platform {args.platform}")

    quarantined = set(config.skip_suites)
    if args.skip_file is not None:
        quarantined |= set(read_names(Path(args.skip_file)))
    skipped = [suite for suite in suites if quarantined.intersection(parents(suite))]
    if skipped:
        keep(suites := [suite for suite in suites if suite not in skipped])
        if not suites:
            reason = f"every selected suite is skipped: {', '.join(skipped)}"
            return result("none", reason) | {"skipped": skipped}
        answer["skipped"] = skipped

    known = config.known_suites
    try:
        if args.known_suites is not None:
            known = read_names(Path(args.known_suites))
        elif config.known_suites_command is not None:
            output = output_of(root, config.known_suites_command, "known_suites_command")
            known = [line.strip() for line in output.splitlines() if line.strip()]
    except CommandError as error:
        return result("full", str(error), full_files=changed)
    if known is not None:
        # a suite that others are nested in runs their tests, so it exists too
        existing = {name for entry in known for name in parents(entry)}
        unmatched = [suite for suite in suites if suite not in existing]
        if unmatched:
            reason = f"selected suite(s) not among the known suites: {', '.join(unmatched)}"
            return result("full", reason, full_files=changed)

    cap = config.max_suites if args.max_suites is None else args.max_suites
    if cap is not None and len(suites) > cap:
        reason = f"{len(suites)} suites selected, more than max_suites {cap}"
        return result("full", reason, full_files=changed)

    templates: dict[str, list[str]] = {}
    for suite in suites:
        declared = [target.template for target in owners.get(suite, [])]
        if any(declared):
            templates[suite] = list(dict.fromkeys(t or args.template for t in declared))
    if templates:
        answer["suite_templates"] = templates
    return answer


def render(answer: dict[str, Any], form: str, template: str, full_token: str) -> str:
    """Empty output means `none` only: `full` prints `full_token`, which no runner accepts."""
    if form == "json":
        return json.dumps(answer, indent=2)
    if answer["mode"] == "full":
        return full_token
    per_suite = answer.get("suite_templates", {})
    picked = [(suite, t) for suite in answer["suites"] for t in per_suite.get(suite, [template])]
    if form == "lines":
        return "\n".join(t.replace("{suite}", suite) for suite, t in picked)
    return shlex.join(
        part.replace("{suite}", suite) for suite, t in picked for part in shlex.split(t)
    )


def arguments(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", help=f"default: {CONFIG} at the repo root")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--base", help="select for the changes since this ref's merge base")
    source.add_argument("--files", nargs="+", help="changed paths, relative to the repo root")
    parser.add_argument("--format", choices=("json", "lines", "args"), default="json")
    parser.add_argument("--template", default="{suite}", help="e.g. --only-testing:{suite}")
    parser.add_argument("--full-token", default=FULL_TOKEN, help="printed for `full`")
    parser.add_argument("--platform", help="keep the suites this platform runs")
    parser.add_argument("--max-suites", type=int, help="more selected suites than this is `full`")
    parser.add_argument("--skip-file", help="quarantined suites, one a line")
    parser.add_argument("--known-suites", help="every suite that exists, one a line")
    parser.add_argument(
        "--extra-suite", action="append", default=[], help="also run this suite; repeatable"
    )
    # argparse reads `--template --only-testing:{suite}` as two options, so join them
    words = list(sys.argv[1:] if argv is None else argv)
    if "--template" in words[:-1]:
        at = words.index("--template")
        words[at : at + 2] = [f"--template={words[at + 1]}"]
    args = parser.parse_args(words)
    problem = template_problem(args.template)
    if problem:
        parser.error(f"--template: {problem}")
    if args.max_suites is not None and args.max_suites < 1:
        parser.error("--max-suites must be above 0")
    if "" in args.extra_suite:
        parser.error("--extra-suite can't be empty")
    if args.platform == "":
        parser.error("--platform can't be empty")
    if not args.full_token:
        parser.error("--full-token can't be empty, which means no test")
    if args.base is None and args.files is None and sys.stdin.isatty():
        parser.error("give --base, --files or paths on stdin")
    return args


def main(argv: list[str] | None = None) -> int:
    args = arguments(argv)
    try:
        root = Path(git(Path.cwd(), "rev-parse", "--show-toplevel").rstrip("\n"))
    except GitError:
        root = Path.cwd()
    path = Path(args.config).resolve() if args.config else root / CONFIG
    code = 0
    try:
        config = load(path, root)
        lists = [root / name for name in (args.skip_file, args.known_suites) if name]
        config_paths = set()
        for file in [path, *config.list_files, *lists]:
            try:
                config_paths.add(file.resolve().relative_to(root.resolve()).as_posix())
            except ValueError:
                pass  # outside the repo, so never among the changed files
        if args.base is not None:
            answer = select(config, root, changed_since(root, args.base), config_paths)
        else:
            given = args.files if args.files is not None else sys.stdin.read().splitlines()
            changed = [p.removeprefix("./") for p in given if p]
            if args.files is None and not changed:
                # an empty pipe is as likely a failed producer as an empty change
                answer = result("full", "no path on stdin")
            else:
                answer = select(config, root, changed, config_paths)
        answer = finish(config, root, answer, args)
    except CommandError as error:
        answer = result("full", str(error))
    except ConfigError as error:
        answer, code = result("full", f"invalid config: {error}"), 2
    except GitError as error:
        answer = result("full", f"git failed: {' '.join(str(error).split())}")
    output = render(answer, args.format, args.template, args.full_token)
    if output:
        print(output)
    if args.format != "json" or code:
        print(f"select_affected: {answer['mode']}: {answer['reason']}", file=sys.stderr)
        for suite, why in answer["suite_reasons"].items():
            print(f"select_affected:   {suite}: {'; '.join(why)}", file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main())
