# The ask store

With `backend: omnigent` in the loop config — or when `backend` is unset and Omnigent is active (inside an Omnigent
session, `OMNIGENT_SERVER` set, or `~/.omnigent/config.yaml` present) — the gatekeeper's `ask.py` hands its verbs to
`scripts/ask_store_adapter.py`, which it finds by name. An explicit non-Omnigent `backend:` still opts out. An ask is
then an open question card (`sys_ask_user_question`), and no `needs-owner` label is set or cleared.

| Ask field | Where it is |
|---|---|
| `id` | the card's `question_…` id |
| `kind`, `blocked_ref`, `urgency`, `done_check` | the card's `ask` metadata; a card with none is a `decision`, `normal`, on `session` |
| `opened` | the card's own time, where the server gives one |

- `open` posts a card on the running session (`OMNIGENT_SESSION_ID`, or the session link). A cloud VM can't reach the
  server, so there call `sys_ask_user_question` with `ask`. `--id` only replaces an open card.
- `close` and `check` withdraw the card. They never answer it, since an answer reads as the owner's.
- `check` judges `github_` done checks and merged or closed PRs on the ask's own repo; a plan's or merge's approval is
  left open on a card with no time, since an older approval would close it.
- `card <id>` reads the status of a card, checking `OMNIGENT_QUESTION_SESSION_ID` (when set) then the running session;
  on `unknown`, it walks `parent_session_id`, `labels["omnigent.created_by_session_id"]`, and
  `OMNIGENT_RUNNER_PRIMARY_SESSION_ID` (bounded, cycle-safe BFS, skipping failed ancestor lookups). One another session
  dismissed or answered is `resolved_by_session`, whatever status the server gives.
- `session` says whether an Omnigent session runs this process, by its variables, with its link, else its id.
- `ask_store_adapter.py selected` exits 0 when this setup's asks are cards, 10 when they are not.
