# select_affected.py: the tests a change affects

A selector for a repo's `checks.changed` (`checks.affected` before #4755), in any language, from targets the repo
declares. The nightly still runs the full suite, so a selection only narrows what a PR runs.

## Config

`.agents/affected-tests.yml` (or `--config <file>`; JSON works too):

```yaml
full_suite_globs: ["Package.resolved", "**/*.xcconfig", "scripts/test/**"]
ignore_globs: ["**/*.md", "docs/**"]
targets:
  - name: Core
    paths: ["Sources/Core/**", "Tests/CoreTests/**"]
    tests: [CoreTests]
    depends_on: [TestSupport]
    naming_rules:
      - source: "Sources/Core/{name}.swift"
        test: "Tests/CoreTests/{name}Tests.swift"
        suite: "CoreTests/{name}Tests"
      - source: "Tests/CoreTests/{name}Tests.swift"
        test: "Tests/CoreTests/{name}Tests.swift"
        suite: "CoreTests/{name}Tests"
  - name: TestSupport
    paths: ["Tests/Support/**"]
    tests: []
  - name: App
    paths: ["App/**"]
    tests: [AppTests]
    depends_on: [Core]
```

A TypeScript or Python target usually needs no `suite`, since the test's path is what the runner takes:

```yaml
targets:
  - name: web
    paths: ["src/**", "tests/**"]
    tests: ["tests/**/*.test.ts"]
    naming_rules:
      - {source: "src/{**dir}/{name}.ts", test: "tests/{**dir}/{name}.test.ts"}
      - {source: "tests/{**dir}/{name}.test.ts", test: "tests/{**dir}/{name}.test.ts"}
```

A changed test file selects its own suite through a rule whose `source` is the test itself, as each example
has. Match only the test naming there (`{name}Tests.swift`), so a helper beside the tests runs its whole target.
A helper that several targets' tests use belongs in its own target they `depends_on` (`TestSupport` above), or in
`full_suite_globs`: one left inside a single target's `paths` reaches only that target and its dependents.

| Key | Meaning |
|---|---|
| `full_suite_globs` | build, lock, config and shared-harness files: a change to one selects `full` |
| `ignore_globs` | files no test reads; a file here and in a target's `paths` is ignored |
| `targets[].name` | unique |
| `targets[].paths` | globs of the files the target owns; a file may belong to several |
| `targets[].tests` | the identifiers the runner takes; an entry with `*` is a glob, replaced by the files it matches |
| `targets[].depends_on` | targets whose changes also select this one, transitively; cycles are fine |
| `targets[].naming_rules` | narrows a target to single suites: `source` (a changed file), `test` (the file that must exist) and `suite` (what to select; default `test`) |
| `targets[].template` | wraps this target's suites in `lines` and `args`, instead of `--template` |
| `graph_command` | a command that prints the `targets`, in place of `targets` |
| `max_suites` | more selected suites than this selects `full`; `--max-suites` overrides it |
| `platforms` | a suite or target name to its platforms, inline or the path of a YAML or JSON file holding that mapping |
| `skip_suites` | quarantined suites, removed from a selection |
| `known_suites` | every suite that exists |
| `known_suites_command` | a command that prints every suite that exists, one a line (not with `known_suites`) |
| `file_tests_command` | a command that prints which test files exercise each source file ([File-to-tests map](#file-to-tests-map)) |
| `file_tests_max_age` | how old that map may be: a number and `m`, `h` or `d` (default `7d`) |

Globs are relative to the repo root. `*` and `?` stay inside one path segment, `**` crosses them, `[` is
literal, and there is no `{a,b}`: list each alternative. `*.md` is therefore the root's markdown only; write `**/*.md` for all of it. In a `naming_rules` entry
`{x}` captures part of one segment and `{**x}/` any number of directories, none included.

## Suite names and runners

A suite is whatever string the runner takes: `tests` and `suite` may name a bundle (`CoreTests`), a nested suite
(`CoreTests/MoneyTests`, `"{bundle}/{**dir}/{name}"`) or a free function (`"AppTests/launches()"`; an entry
with `*` is read as a glob). Where runners take different arguments, give each target its `template`:

```yaml
max_suites: 40
platforms: {app: [ios], core: [ios, linux], "AppTests/launches()": [ios]}
skip_suites: [AppTests/FlakyTests]
targets:
  - {name: core, paths: ["core/**"], tests: [CoreTests], template: "--filter {suite}"}
  - {name: app, paths: ["app/**"], tests: [AppTests], template: "-only-testing:{suite}"}
```

A suite declared by two targets is printed once in each of their templates. The JSON answer then also has
`suite_templates`, for the suites of targets that declare one.

`graph_command` runs at the repo root without a shell, is split like a shell line and prints JSON or YAML of the
shape `{"targets": [...]}`, each entry as above. `known_suites_command` runs the same way. Each has 300 seconds.
Both run code from the checkout under test, as the repo's other checks do.

## File-to-tests map

Where many test files exercise one shared file and no name links them, the repo can supply the link, from its own
coverage tool. The selector collects no coverage itself.

```yaml
file_tests_command: cat build/file-tests.json
file_tests_max_age: 2d
```

The command runs like `graph_command` and prints JSON with these keys and no others:

```json
{
  "commit": "4f2c9e1a7b0d",
  "generated_at": "2026-01-31T03:00:00Z",
  "files": {"lib/money.x": ["tests/cart_test.x", "tests/invoice_test.x"]}
}
```

`files` maps a source path to the test files that exercise it, both relative to the repo root. Give `commit` (the
commit the coverage ran on, which must be in `HEAD`'s history, so a shallow clone has to reach it), `generated_at`
(ISO 8601 with a time zone) or both; the older one is the map's age.

A changed file the map answers for selects only its listed tests: its target and that target's dependents don't run
whole on its account. A listed test is named to the runner by a naming rule whose `source` and `test` are that file,
else by its path where a target's `tests` name it. A changed test also runs itself.

A file is selected as if there were no map when the map doesn't list it or lists no test for it, when it is gone, or
when a listed test is gone or has no such name. The whole map is left unused, with the cause in `reason`, when the
command fails, or its output is not JSON of this shape, repeats a key, or is stale or dated in the future.

The map is the repo's claim that these are all the tests that reach a file. A test that began to reach it after the
map was made is missed until the next one, so generate it often and keep a full run elsewhere, such as a nightly.
The rules that make a run `full` still come first. Where the map or its generator is committed, list it in
`full_suite_globs`, or a PR could edit it to narrow its own run.

## What happens to a selection

In this order, and none of it to a `full` answer:

1. `--extra-suite <name>` (repeatable) appends an acceptance or smoke suite with the reason `extra-suite`; it
   turns `none` into `selected`. Skips and platforms apply to it too.
2. `--platform <name>` keeps the suites of that platform. A suite takes the entry of its own name or of the
   nearest name it is nested in, else its targets' entries. With no entry it runs on every platform. Nothing
   left is `none`; a name no entry lists is `full`, since it is more likely a typo than an empty platform.
3. `skip_suites` and `--skip-file <file>` (one name a line, `#` comments) remove a suite and what is nested in
   it, and list them in `skipped`. Nothing left is `none`, naming them. A skip can't cut a test out of a whole
   suite that was selected, and a `full` run skips nothing: the runner's own quarantine has to cover both.
4. `known_suites`, `known_suites_command` or `--known-suites <file>` (which wins): a selected name that is neither
   known nor holds a known one is `full`, since many runners pass after running no test for an unknown name.
5. `max_suites`: a longer list than this is `full`, since a long filter can be slower than the whole suite.

## What it selects

- `full`: `graph_command` or `known_suites_command` is missing, fails or prints something else; a changed file matches `full_suite_globs`, or neither `ignore_globs` nor any target's `paths`
  (listed in `unmapped`); the config file or a list file it or a flag names changed, so a PR can't narrow its own run; git failed; no
  path arrived on stdin; a `tests` glob matches no file; or the affected targets declare no test. An invalid
  config is `full` too, and exits 2.
- `none`: nothing changed, or every changed file is ignored.
- `selected`: a changed file the [file-to-tests map](#file-to-tests-map) answers for selects its listed tests. For the
  rest: each target with a changed file, plus every target that depends on one. A dependent runs all its
  `tests`. A changed target that depends on no changed target, even indirectly, runs only its naming rules' suites
  when every one of its changed files exists and has a rule whose `test` file exists, else all its `tests`.

A naming rule is the repo's claim that a source file is tested only by that test file (and by dependent targets).
Where other tests of the target reach the file, leave the rule out.

## Inputs and output

`--base <ref>` takes the commits since the merge base plus uncommitted and untracked files; a renamed file counts
under both names and a deleted one still counts. A caller that pipes its own list does the same with
`git diff --name-only --no-renames`, since rename detection drops the old path. `--files <path>...`,
or one path per line on stdin, takes the paths as given, relative to the repo root.

`--format json` (default) prints `{"mode", "reason", "targets", "suites", "unmapped",
"suite_reasons", "full_files"}`: `suite_reasons` maps each selected suite to the changed files that picked it,
and `full_files` lists the files that made the run `full` (empty when no file did, as for a git failure). `lines` prints one suite
per line and `args` one shell-quoted line; `--template "--only-testing:{suite}"` wraps each (in `args`,
`"--filter {suite}"` is two arguments per suite). Both print nothing for `none` and `__FULL__`
(`--full-token` changes it) for `full`, and the reason, with one line per selected suite, on stderr.

Many runners read an empty filter as "run everything", so branch on the answer before calling one: empty output
is `none` (run nothing), `__FULL__` is `full` (run with no filter).

## Wiring it into `checks.changed`

The repo keeps a small script and names it in `.gatekeeper.yml` (`checks: {changed: sh scripts/test-changed.sh}`).
Set `SELECT_AFFECTED` to this skill's `scripts/select_affected.py` where the repo's CI and agents install it.

```sh
#!/bin/sh
set -eu
out=$(uv run "$SELECT_AFFECTED" --base "${GATE_BASE:-origin/main}" \
  --format args --template '--only-testing:{suite}')
case $out in
  '') echo 'no test affected' ;;
  __FULL__) xcodebuild test -scheme App ;;
  *) printf '%s\n' "$out" | xargs xcodebuild test -scheme App ;;
esac
```

`set -e` stops the check on a usage or config error. Pass `args` through `xargs`, which reads the quoting; an
unquoted `$out` would keep the quotes.
