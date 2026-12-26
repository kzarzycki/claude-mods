# Per-target-branch policy

Read before writing a `branches:` entry. A section or name cited here without a file is listed in the
index, [policy.md](../policy.md).

## Per-target-branch policy: `branches:`

One `.gatekeeper.yml` holds the rules of every base a PR may merge into (#4240), so a long-lived branch merged back
never brings a policy of its own nor conflicts on the file. `branches:` maps a base branch name or an `fnmatch` glob
(case-sensitive; `*` also matches `/`) to the sections that apply to a PR into it over the top-level ones:

```yaml
verifier:
  cross_family: required
branches:
  "project/*":        # a team's long-lived branch: people merge their own PRs
    land: {require_trail: false}
    spec: {required: false}
  dev:                # integration: the full merge bar, no up-front spec
    spec: {required: false}
  main:               # release promotion: an approver's go on every change
    risk:
      levels:
        - name: low
          merge: go
```

- The base is the PR's own (`baseRefName`), or `--base`, or the default branch for a command with no PR; no branch
  name is special to the gatekeeper.
- The entry named exactly as the base wins over every glob; among globs, the first declared that matches wins. No
  entry matching: the top-level sections apply unchanged, as they do in a file without `branches:`.
- An entry's maps merge into the top-level ones key by key (`spec: {required: false}` keeps the other `spec`
  keys); a list or a scalar replaces the top-level value. The top-level sections are never changed.
- An entry may set `spec`, `loop`, `checks`, `risk`, `verifier`, `plan`, `signoff` and `land`, each
  checked as its top-level section is, a removed key refused by `check setup` as it is there; any other section, a
  nested `branches:` among them, is refused, never dropped. An unknown key under an entry's `risk`, `land` or `checks` is refused for every
  base, since the whole file is checked before any of it is used.
- The file is read from `origin/<base>` as always, so the entry that judges a PR is its base's, never the PR's own
  edit. The entry that applied is said once per run on stderr.
