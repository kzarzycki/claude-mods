---
name: ux-review
description: Review a diff for user and operator experience regressions (friction, unclear feedback, unsafe or irreversible steps, lost consistency, new manual steps) across web, mobile, CLI, ops scripts, notifications and approvals, reporting only findings with a concrete flow, what gets worse and a cleaner alternative. Use when asked for a UX review of a branch, a PR or pending changes, or when a verifier's brief names this skill.
---

# UX review

Review what the diff changes for the person using or operating the result: an interactive or mobile user, a terminal operator, an approver, or an unattended run that nobody watches. When the brief names a base and a head, use them; otherwise diff against the merge-base with the default branch. Change no code unless asked.

## Method

1. **Find the flows.** From the changed files, name each flow they are part of: a screen, a command, a script, a notification, an approval. A diff that reaches none has no findings.
2. **Walk each flow end to end**, before and after the change, including the failure and retry paths. Run it where you can do so safely; otherwise read the code that builds what the person sees. Read removed lines too, since a deleted hint, default or confirmation is a regression with no added line.
3. **Compare.** Report what is worse after than before, or what is new and already gets in the person's way. A problem the diff neither adds nor worsens is not this review's.

## What can get worse

Examples from Nielsen's usability heuristics, not a checklist: report a concrete degradation even when none of them fits.

- **Friction and interrupts:** an avoidable step, prompt, approval, password or re-login, wait, restart or noisy warning.
- **Clarity and feedback:** a confusing default, unclear copy, state the person can't see, an error that doesn't say what to do next.
- **Safety and reversibility:** a destructive or hard-to-undo action, or a confirmed step that can still fail and force a retry.
- **Discoverability and consistency:** a hidden option, a broken convention, a surprising mode shift.
- **Autonomy:** an unattended or automated run that now needs a person.

A new prompt or warning is often deliberate, say before a destructive step: it is a finding only when it costs the person more than it protects.

## Waiting time and human-response windows

Waiting is UX for end users and for developers or operators alike: a slower page or command, longer CI, gates, merges or builds, or a timeout that expires before a person can respond. It is not a ban on slower flows:

1. **Reconsider the design first:** look for a better or faster one and report it as the cleaner alternative.
2. **Check measured numbers** where available: CI, gate, merge or build duration before and after, and each timeout window. Compare them with the estimate in the accepted spec, when it has one. Say so when a number is an estimate or could not be had.
3. **As a last resort**, when no better design holds, report the practical cost in place of the cleaner alternative and ask the developer or owner to acknowledge it explicitly, especially when the PR's actuals are clearly worse than the accepted spec estimate. A cost the spec already accepted and the PR stays within is not a finding.

## Report

Every finding names all three, since one that can't is taste and stays out:

1. **the concrete flow**: who does what, and where in the diff (file and line);
2. **what degrades** for that person;
3. **a cleaner alternative**.

Wording and style preferences with no effect on what the person can do or understand are never findings.

- **HIGH:** the person can lose data or work, or a flow that ran unattended or worked before now stops.
- **MEDIUM:** they can finish, but with a new avoidable step, a likely mistake or no way to tell what happened.
- Lower than that is not reported.

When the caller gives a report format, use it whole: HIGH is its blocker, MEDIUM its major, and the flow is its concrete path. A report with no finding still says which flows you walked.
