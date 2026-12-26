# Reverts, approvals and the spec's identity

Read before recording an approval, or for a revert PR. A section or name cited here without a file is listed in the
index, [verbs.md](../verbs.md).

## Reverts, approvals and the spec's identity

An exact revert skips the spec and the verdict: a PR whose body has a line `Reverts #<n>` (GitHub's Revert button writes
`Reverts <owner>/<repo>#<n>`), where #n is a merged PR and, file for file as GitHub's diff of each shows them, the PR
removes what #n added and adds what #n removed (files, and each run of lines in order; line numbers and context may
differ), and every path either touches has at the PR's merge base the mode it had after #n and at its head the mode
it had before #n, absence included. A file GitHub shows no diff of (binary, too large, only renamed or moded) is never
exact. Its code returns to a state already specced and reviewed, so `check build` passes it and `check merge` asks
only for Evidence (what went wrong), no unresolved thread or review requesting changes, the base's required checks
green and the label where the change is high risk, which for a revert also means `risk:high` on an issue it names or on #n, or #n's
last verdict judging it high, since undoing a high-risk change changes as much as making it.
A `Reverts #<n>` PR that is not exact gets a line saying why, then every proof of any PR.

A spec or plan approval is a person's: a comment `approve` writes on the owner's word, which the gate
reads, plus the `approved:<point>` label for the board. No agent writes one, since an agent approving its own work
is no approval. A person's own `approved:<point>` label, added after the spec's or plan's last edit, is recorded as their approval too (`check build` adopts it); a bot's label is not, since an automation token never approves its own work. The gatekeeper reads no session role: the pack's `guards-hooks` package refuses an agent session's `approve` (its README, Scope). `approve spec` first lints the spec under `issue_lint.mode` (`issue_lint` at the gate, under `lint-issue`), and under `enforce` refuses a spec with an error, posting nothing. The owner's record:

```
Approved: spec
    By: owner
    Spec: sha256 9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08      (plan: Plan:)
    Given: terminal (octocat)
```

`Given:`, and the sentence under the heading, say how the approval was given (#5304). They inform a reader and decide
nothing: what counts is `By: owner` and who wrote the comment.

| Recorded | Sentence | `Given:` |
|---|---|---|
| with `--question-id <id>` | `Approved by the owner on a card.` | `card <id> (verified)` when the ask store's adapter reads the card `answered`; `card <id> (unverified)` when nothing here can read it. Any other status is refused and nothing is posted |
| by an agent session, no card named | `Recorded by an agent session, with no card.` | `agent, no card (<session link or id>)` |
| from a person's terminal | `Approved by <login>.` | `terminal (<login>)` |
| from a person's own label | `Approved by <login>.` | `label (<login>)`, whoever labelled |

`verified` says the owner answered that card, not what they chose: whoever records it reads the answer. An agent
session is told by its environment (the harness's variables, and the runner's through `ask.py session`), so one that hides it reads as a terminal. A `merge` or `breakglass`
record carries `Given:` too, still under `Approved by the owner.`, since an older gatekeeper finds the record only
under that line. Readers take such a record under any one plain sentence.

A spec or plan is named by its text, the sha256 of the issue's or comment's body as GitHub stores it (line ends read
as `
`), so any change to the text voids the approval, read through GraphQL or REST alike, and restoring
exactly the approved text restores it, since the text is then the one approved. A record written before
texts were named carries the last edit as GitHub's edit history shows it (`as edited <time>`, `as written <time>`
before any): GraphQL still dates it, so it holds on a host until the next edit; REST has no edit time, so there it is
refused with the command that renews it. Every approval is a new comment: a re-approval says the spec or plan
changed, and `approve` minimizes as outdated each earlier record, which it supersedes, where GraphQL says this
account may. `check build`, `check merge` and `land` record an `approved:spec` (or `approved:plan`) label a person added after the spec's (plan's)
last edit as `approve` would, closing its asks and removing `needs-owner`, and say so: no setting names who, and a bot's label counts for nothing. One added before the
last edit is named and changes nothing. Over REST the last edit is the spec's `updated_at`, which every
edit moves (and any other change), so a label is recorded only when nothing changed the spec after it.

GitHub is read through GraphQL, the fast path, and through REST where GraphQL answers 403, as a cloud session's proxy
does, or marks fields FORBIDDEN, as a job token in a private organization repository gets: after one refused call a
run reads REST alone, the same fields call by call. REST has no closing links, so a PR's issues are its body's
`Closes`, `Part of` and `Implements` lines; its review threads come from the proxy's `pulls/<n>/ccr/review_threads`
route, or, where GitHub itself answers 404 there, from GraphQL asked for the threads alone, and where neither answers
the read fails rather than count none; a commit
co-author, which only GraphQL resolves to an account, exempts no PR from review; and whether a PR is in a merge queue
can't be read, so `land` refuses it there. The proxy refuses the collaborator lookup too, so there only the account
running this counts as a writer, by its own permissions on the repo.
