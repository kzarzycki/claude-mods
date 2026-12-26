# Spec challenge

Read before asking the owner to approve the spec of a `kind:enhancement` of size M or up.

One critique, by an agent that did not write the spec, reaches the owner beside it. It is advice: no gate reads it and
`.gatekeeper.yml` has no key for it.

1. **Is it due?** Once the spec lints clean, run `uv run <this skill's folder>/scripts/loop.py spec-challenge <issue>`. It
   prints the skill to use, or `none (<why>)`: the config turns it off, the issue is a bug or smaller than M, or the
   issue already has its challenge. On `none`, ask for the approval.
2. **Start one agent**, as orchestrating-agents starts a verifier: the harness, model and effort of the loop config's
   `agents.verifier` (`loop_config.py show --role verifier`), never a cheaper or older model, since a weaker critic only
   adds noise. Take a family other than the spec author's where the developer's `harnesses:` allows one
   (references/placement.md, Verifier harnesses), else a fresh session of the same family; a cloud lead creates it as
   cloud-lead.md, The verifier says. It needs no PR and no worktree of its own.
   Its brief: the skill's name or path, the issue's number and text, the checkout to read, "read-only, web search on, one
   pass", and to reply with the bullets alone. Never say who wrote the spec, since that biases the critique.
3. **Post its bullets** on the issue as one comment whose first line is `## Spec challenge` and whose second names the
   critic's signature (`Challenger: <harness>/<model>/<effort>`, with `same family` when it was). That heading is what keeps it to one pass.
4. **Settle each bullet yourself** before you ask: change the spec, or answer it in one line under the bullets with why not.
   Check a claim before you act on it. Lint the spec again if it changed, link the comment in the approval ask, and start no second challenge,
   an edited spec included.

A challenger that fails to start, or ends with no bullets, is not retried on a weaker model: ask for the approval and say
the challenge didn't run and why.

## UX friction and regressions

`spec-challenger` looks for user and operator friction in the same single pass, so an M or larger enhancement costs no
extra call.

- **A smaller spec.** `loop.py spec-challenge` prints `none` below size M. Where an S spec changes a flow a person or an
  unattended run goes through, you may run steps 2 to 4 on it once anyway. An internal fix needs none.
- **A regression the critique shows.** Change the spec, or put the concrete flow and what gets worse in the approval ask
  to the owner. Do this even where the policy lets you approve the spec under delegation, since the owner is the one
  who can accept a worse flow. This is your instruction as lead: no gate checks it.

`.agents/loop.yml` picks the skill (a skill name, or a path to a `SKILL.md`), and `none` turns it off:

```yaml
workflow:
  stage_skills:
    spec_challenge: spec-challenger   # the default when unset
```
