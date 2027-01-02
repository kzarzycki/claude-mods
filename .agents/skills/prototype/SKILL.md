---
name: prototype
description: Build a throwaway prototype to answer a design question. Use when the user wants to sanity-check whether a state model or logic feels right, or explore what a UI should look like, on one screen or as a clickable board of a whole flow.
metadata:
  requires: "uv"
---

# Prototype

A prototype is throwaway code that answers one question, and the question decides its shape:

- **Does this logic or state model feel right?** → read [LOGIC.md](LOGIC.md).
- **What should this look like?** → read [UI.md](UI.md) for variants of one screen, or [BOARD.md](BOARD.md) for a whole flow on one page that people click through and comment on.

The logic and UI artifacts share nothing, so settle which question it is from the prompt, the surrounding code, or the user. If it stays ambiguous and the user is not around, pick by the code it serves (a backend module → logic, a page or component → UI) and state that assumption at the top of the prototype.

## Rules for both

- **Marked as throwaway.** Put it next to the module or page it serves, named so a casual reader sees it is a prototype, within the project's existing routing and layout conventions.
- **Trivial to run.** A UI prototype in the app starts with one command from the project's task runner; a logic prototype or a board is a file you double-click.
- **In-memory state.** Persistence is something a prototype may be checking, not something it depends on. When the question is about storage, use a scratch database or local file with an obvious "PROTOTYPE, wipe me" name.
- **No polish.** No tests (a published board still passes its gate, since others click through it unaided), no error handling beyond what keeps it runnable, no abstractions, nothing generalised past the one question.
- **Visible state.** Render the full relevant state after every action (logic) or on every variant switch (UI).
- **Capture it.** Once it has answered its question, fold the validated decision into the real code and record the verdict and the question it settled in the issue or a commit. Commit the prototype itself, as a primary source, to a throwaway `prototype/<name>` branch out of main, and link that branch from the implementation issue. Main keeps only the validated decision.
