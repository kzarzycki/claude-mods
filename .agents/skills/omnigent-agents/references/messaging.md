# Relaying, broadcasting and approving

Read before a `relay`, `withdraw`, `owner-said` or `broadcast`. A section or name cited here without a file is listed in the
index, [SKILL.md](../SKILL.md). A `scripts/` path is relative to this skill's folder.

**Relaying to a lead.** `python3 scripts/omnigent_agent.py relay <session|role:name> <message-file>`
posts a message that owes no report, such as the owner's words for a top-level lead, and
returns at once. It reads no file but the message, so the lead may run on another host.
A `role:<name>` target (also accepted by `send`, `status`, `report`, `broadcast --include/--exclude`,
and `resolve-role [--standalone]`) resolves through Omnigent's native role alias (`GET /v1/session-aliases/role:<name>`)
first and falls back to the file-based role directory (`--roles-file`, `$ROLE_DIRECTORY_FILE`, or
`roles.json`/`roles.yml` in the working directory).
Exit 0: the message is in the lead's history, or a copy it has not replied to already is, so a
rerun sends no second one. A message held only by the lead's current step (a long
foreground command) is exit 0 too: the line says `queued until the session's current step
ends` and it lands then, with no further call, and a rerun sends no second copy. Exit 5: queued
behind an approval prompt it prints, until a person answers it; it lands then. Exit 4: not deliverable, and why (archived, a revive that failed, or
neither pending nor in the history within `--confirm-seconds`, default 60). Exit 7: `SENT_UNCONFIRMED`, the message was posted and a later read (the poll that confirms it) failed, so it is out and unconfirmed; run the command again, it finds the copy and posts no second one (a failure before the post stays exit 1). Exit 8: `HOST_OFFLINE`, the lead's host is offline and cannot be woken, so nothing was sent and Omnigent keeps nothing for it; relay again once the host is back (`host_online` in its info). A reaped runner is
revived in place first, as `send` does. `--unarchive` unarchives an archived lead first, so it resumes with its history (Claude's same transcript, Codex's same thread, a cloud session's same claude.ai session); without it an archived lead is exit 4. `send --unarchive` does the same, then delivers (with `--wait`, waits for the report). A question card (`sys_ask_user_question`)
leaves the lead free: a plain `relay` is delivered beside it (exit 0), its line names the card
still open (`send` prints the same line before it waits), and the message never answers it. A message with a line that is a question for the owner (opening `USER NEEDED:`, `needs owner:` or `question for the owner:`; quoted and bullet lines, a bare mention, `--answer` and `--from` never count) is refused with exit 1: the owner's question is a card, never a relayed line, so post it with `sys_ask_user_question` and relay only the fact and the action wanted.
**Settle it, withdraw the card.** Whoever settles a question a lead put on a card (a manager answering it, a decision made elsewhere) withdraws the card, so the owner never answers a moot one later: `python3 scripts/omnigent_agent.py withdraw <session> [<question id>]` cancels the session's open cards (or that one). `reap --force` finishes a worker a newer worker of its PR replaced while the PR is open.
A question the harness blocks on (Claude's
AskUserQuestion, Codex's requestUserInput, both marked `ask_user_question` in its pending
prompts) holds every message until it is answered, so a plain `relay` waits behind it
(exit 5) and lands once it is answered: a relay that arrives while it is open must not
become its answer. `relay --answer` answers each question with the message
instead (exit 0), through Omnigent's resolve route: the turn carries on with it as the
answer. An interrupt would drop the inputs pending and, on a Claude lead, hold the message up
to 7 minutes more (kzarzycki/omnigent#14). It never answers an approval prompt.
`relay --from <name>` is a notice from a task or an agent rather than the owner's words
(a scheduled job's status line to a chief of staff): its first line says so, and it never
answers a question, even with `--answer`. A plain
`relay` sent as a message, every `broadcast` message and every `send` follow-up open with `[relayed by <the relaying session>]`.

To a lead (`omni.role=lead`), `relay` and `send` print a warning on stderr, and still deliver, when the
message names an issue (`#N`, `owner/name#N` or its URL, in the lead's own repository) outside the
lead's request: the issues its brief names, their epic, their sub-issues and the epic's other
sub-issues. A lead takes one request or epic, so an unrelated item belongs to a fresh lead. A PR
number, another repository's issue and a GitHub read that fails say nothing, since a false warning
costs more than a missed one; it costs one GraphQL call, made only when the message names a number
the brief does not.

**Checking an owner's words.** `python3 scripts/omnigent_agent.py owner-said <session>
<quote or quote-file>` pages through the session's whole history for the newest message holding the
quote (whitespace collapsed) that the owner typed: `role: user` with a `created_by`, not
`is_meta`, and opening with none of the markers an agent or Omnigent posts with (a brief's exact
first line, an older pack's `Supervisor: ` and `Supervisor [`, the two relay headers, `[System:`, the revive and
nudge lines). Exit 0 prints `owner said it: <server>/c/<session> item <id> at <UTC time> by
<author>` and, on a `> ` line, the whole message, so a fragment of "no, don't …" reads as what it
is; exit 1 says the quote
is only in a posted message, or nowhere. The server stamps an API post with the same
`created_by` as a typed message, so this catches a quote taken from a relay or a post, not an
agent that posts an unmarked message into the session on purpose; that needs the server to stamp
each item's origin.

**Broadcasting.** Only a stop order is posted live: a rule change is added with `broadcast <message-file> --decisions FILE` as a bullet under `## Chief of staff decisions` in that file (the project file `.agents/loop.md`'s `Standing decisions:` line names, which leads read each turn) and posted to no session, since each live post is a wake turn re-reading about 150k tokens of context per lead; `--stop` and `--decisions` exclude each other. `python3 scripts/omnigent_agent.py broadcast <message-file> --stop [--leads]
[--active-hours N] [--project NAME ...] [--host NAME ...] [--include ID ...] [--exclude ID ...]
[--dry-run]` relays one message, with `--leads`, to every live top-level session of yours labelled `omni.role=lead`
(`start --role lead` sets it), to each `--include` session and, with `--active-hours`, every
top-level session of yours (not one shared with you) updated within N hours, all at once rather than one `relay` after another,
each waiting on its own delivery. It never sends to its own session, an archived one or one in a
project whose name contains "automations", nor to one with a question or approval prompt
pending (`skipped: waiting on a question`): the message would wait unread behind it. Answer
that question with `relay --answer`, or send the message with a plain `relay`, which waits behind
it (exit 5) and lands once it is answered. `--project` (matched as `start` matches a
project: exact, else ignoring case and punctuation, two loose matches an error), `--host` and `--exclude` narrow the set. One
line per target: `delivered`, `queued …`, `skipped: <why>` or `failed: <why>` (also a session it could
not read); exit 1 when one failed, `--dry-run` included, which lists the targets and sends
nothing.
