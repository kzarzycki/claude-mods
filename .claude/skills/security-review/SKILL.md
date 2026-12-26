---
name: security-review
description: Review a diff for exploitable security holes it adds (authentication, authorization, injection, crypto, secrets, data exposure), reporting only findings with a concrete attack path. Use when asked for a security review of a branch, a PR or pending changes, or when a verifier's brief names this skill.
metadata:
  credits:
    skill: security-review
    author: Anthropic
    license: MIT, Copyright (c) 2025 Anthropic
    url: "https://github.com/anthropics/claude-code-security-review/blob/main/.claude/commands/security-review.md"
---

# Security review

Anthropic's open-source `/security-review` method in a form any coding agent can follow: it runs on the agent's own login, with no script, no API key and nothing to install. [LICENSE](LICENSE) is that work's; nothing in it is needed for a review.

Review what the diff adds or changes, not what was there before. Report a hole only when you are over 80% sure it can be exploited, since one false alarm costs more trust than a missed hardening tip. When the brief names a base and a head, use them; otherwise diff against the merge-base with the default branch.

## Method

1. **Context.** Find how the repo already does authentication, authorization, input validation, escaping and secrets, and who it trusts.
2. **Compare.** Where does the change leave those patterns, skip a check its siblings make, or open a new way in? Look at removed lines too: a deleted check is a new hole.
3. **Trace.** For each changed file, follow data from where an attacker controls it to where it does harm, and every place a privilege boundary is crossed.
4. **Refute.** Take each candidate and try to prove it wrong: read the callers, the framework's defaults and the lists below. Score it 1 to 10 and drop anything under 8. A fresh subagent per candidate helps when there are several.

## Look for

- **Input:** SQL, NoSQL, command, template and XXE injection; path traversal.
- **Authentication and authorization:** bypasses, privilege escalation, a missing ownership or role check, session, token and passkey flaws, redirect or origin checks in sign-in flows.
- **Crypto and secrets:** hardcoded credentials, weak algorithms or randomness, bad key handling, certificate checks turned off.
- **Code execution:** unsafe deserialization, `eval`, XSS (reflected, stored, DOM).
- **Exposure:** secrets or personal data in logs, responses or debug output; CORS, CSP or proxy rules that let another origin or client in.

## Leave out

- Denial of service, rate limits, resource use, regex DoS and regex injection.
- Missing hardening, audit logs or validation with no proven impact; theoretical races and timing attacks.
- Outdated dependencies, which a scanner reports; memory safety in memory-safe languages; anything in tests alone or in documentation.
- Log spoofing; SSRF that controls only the path; user text inside an AI prompt.
- Secrets on disk that are otherwise protected.
- Tabnabbing, XS-leaks, prototype pollution and open redirects, unless you are near certain.

## Settled calls

- Environment variables and command-line flags are trusted; random UUIDs can't be guessed.
- Logging a secret in plain text is a hole; logging a URL or other non-personal data is not.
- React and Angular escape by default: XSS there needs `dangerouslySetInnerHTML`, `bypassSecurityTrustHtml` or the like.
- A missing check in client code is no hole: the server must make it.
- Shell scripts, CI workflows and notebooks need a specific path from untrusted input.

A repo's own threat model wins over both lists: where its instructions put something in scope, report it.

## Report

Per finding: file and line, severity, category (`sql_injection`, `auth_bypass`), what is wrong, the exploit (the input, the steps, the impact) and the fix.

- **HIGH:** directly exploitable for code execution, a data breach or an authentication bypass.
- **MEDIUM:** serious, but needs specific conditions. Only when it is obvious and concrete.
- Lower than that is not reported.

When the caller gives a report format, use it whole: HIGH is its blocker, MEDIUM its major, and the exploit is its concrete path. A report with no finding still says which entry points and data flows you checked. Change no code unless asked. Describe a leaked secret by its place and kind, never its value, since the report may be public.
