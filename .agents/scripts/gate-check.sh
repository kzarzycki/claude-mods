#!/bin/sh
# Tries the merge gate where a change to its setup first shows: in a fresh checkout of the default branch.
#
#   gate-check.sh rehearse <pr>     before the merge: the checkout's HEAD is the PR's merge result (GitHub's pull_request
#                                   checkout). A throwaway clone gets it as its default branch and judges the PR there.
#   gate-check.sh canary <before>   after it: the checkout is the pushed default branch; judges one open PR in place.
#
# Both skip a change that leaves the gate's setup alone; the canary judges every push that rewrote the branch. A decision passes (allowed, waiting, a proof missing, outside
# the loop); no decision (drift, unreadable policy, no gatekeeper, a crash) fails with the gate's own words.
# It posts nothing. This runs the PR's code, so the caller gives it a read-only GH_TOKEN.
set -eu
default='main'
cd "$(dirname "$0")/../.."

# The gate's setup: the changes that can break the gate for every later PR. .agents/skills is where the gate's skills run
# from, all of it since the gatekeeper imports from its sibling skills; git sees it only where skills are committed.
on_setup() {
  "$@" -- .github/workflows .gatekeeper.yml ':(glob).agents/loop.*' .gitignore \
    apm.yml apm.lock.yaml mise.toml .mise/conf.d .agents/scripts .agents/skills .claude/settings.json .claude/apm-hooks.json .codex/hooks.json
}
untouched() { on_setup git diff --quiet "$1" HEAD; }

# A gh in front of the real one that changes nothing and notes a write the token refused, which the gate's error
# alone can't tell from a refused read.
note_refused_writes() {
  GATE_GH="$(command -v gh)"
  export GATE_GH GATE_REFUSED="$work/refused-write"
  mkdir -p "$work/bin"
  cat > "$work/bin/gh" <<'SH'
#!/bin/sh
said="$(mktemp)"
code=0
"$GATE_GH" "$@" 2> "$said" || code=$?
cat "$said" >&2
if grep -q 'Resource not accessible by integration' "$said"; then
  case " $* " in
    *" graphql "*) case "$*" in *mutation*) : > "$GATE_REFUSED" ;; esac ;;
    *" -X GET "*) ;;
    *" -X "* | *" --method "* | *" -f "* | *" -F "* | *" --field "* | *" --raw-field "* | *" --input "*) : > "$GATE_REFUSED" ;;
  esac
fi
rm -f "$said"
exit "$code"
SH
  chmod +x "$work/bin/gh"
}

# Judges PR $1 in the current checkout; 0 only when the gate reached a decision.
judge() {
  note_refused_writes
  code=0
  PATH="$work/bin:$PATH" sh .agents/scripts/gate-judge.sh "$1" --json > "$work/out" 2> "$work/err" || code=$?
  cat "$work/err" >&2
  python3 - "$code" "$work/out" "$work/refused-write" "$work/approval-record" <<'PY'
import json, os, sys

code, printed = int(sys.argv[1]), open(sys.argv[2], errors="replace").read()
document = None
for line in printed.splitlines():
    if line.startswith('{"point":'):
        document = json.loads(line)
# 0, 1, 3 and 4 are `check merge`'s answers; any other code is a failed install or a crash.
if document and not document["errors"] and code in (0, 1, 3, 4):
    print("\n".join(document["lines"]))
    print(f"the gate reached a decision on PR #{document['pr']}: {document['state']}")
    sys.exit(0)
print("\n".join(document["errors"] if document else printed.splitlines()))
# Both halves: a read is refused in the same words, and a refused write the gate caught is not why it failed.
refusal = "Resource not accessible by integration"
if document and os.path.exists(sys.argv[3]) and any(refusal in error for error in document["errors"]):
    print("::error::the reason: this job's read-only token refused a write, the record the gate posts for a hand-added "
          "approved:spec or approved:plan label (kzarzycki/agent-skills#5114). Wait for the Approvals run, then re-run "
          "this job.")
    open(sys.argv[4], "w").close()  # the canary's advice differs for this one
print(f"::error::the gate could not judge (exit {code}): its refusal is above")
sys.exit(1)
PY
}

# A shallow checkout can't be diffed or pushed to the mirror.
[ "$(git rev-parse --is-shallow-repository)" = false ] || { echo "gate-check: needs the full history (fetch-depth: 0)" >&2; exit 2; }
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

case "${1:-}" in
  rehearse)
    pr="$2"
    if untouched 'HEAD^1'; then echo "gate rehearsal: skipped, PR #$pr leaves the gate's setup alone"; exit 0; fi
    merge="$(git rev-parse HEAD)"
    repo="${GITHUB_REPOSITORY:?set it to owner/name, as GitHub Actions does}"
    # The clone's origin is a local mirror, read with no global or system git config and no injected one, so a
    # url.*.insteadOf rewrite can't send its fetch elsewhere.
    plain() { env -u GIT_CONFIG_COUNT -u GIT_CONFIG_PARAMETERS GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1 git "$@"; }
    plain init -q --bare "$work/origin.git"
    plain push -q --no-verify "$work/origin.git" "HEAD:refs/heads/$default"
    plain -C "$work/origin.git" symbolic-ref HEAD "refs/heads/$default"
    plain clone -q "$work/origin.git" "$work/clone"
    # The gate fetches origin again, with the caller's git config, which apm's installs need. git takes the longest
    # matching url.*.insteadOf, so a rule for the whole URL keeps every other one off the mirror.
    plain -C "$work/clone" config "url.$work/origin.git.insteadOf" "$work/origin.git"
    plain -C "$work/clone" fetch -q origin
    # judged on any other commit, a pass proves nothing
    merged() {
      seen="$(git -C "$work/clone" rev-parse "origin/$default")"
      [ "$seen" = "$merge" ] || { echo "::error::gate rehearsal: the clone's origin/$default is $seen, not the PR's merge result $merge"; exit 1; }
    }
    merged
    cd "$work/clone"
    # the mirror is no GitHub URL, so gh is told the repository; an empty cache, as a new runner has
    export GH_REPO="$repo" MISE_TRUSTED_CONFIG_PATHS="$work/clone" XDG_CACHE_HOME="$work/cache" APM_CACHE_DIR="$work/cache/apm"
    echo "gate rehearsal: judging PR #$pr with $merge as $default"
    judge "$pr"
    merged
    ;;
  canary)
    before="$2"
    # A push's range says what it changed only when the previous tip is still behind HEAD. Where history was rewritten
    # (that tip gone, or off the branch), what the push dropped is unknown: judge, and name no commit to revert.
    rewritten=
    case "$before" in
      *[!0]*) git merge-base --is-ancestor "$before" HEAD 2>/dev/null || rewritten=1 ;;
      *) before='HEAD^' ;; # all zeros: a new branch
    esac
    if [ -n "$rewritten" ]; then
      about="$default was rewritten, from $before to $(git rev-parse HEAD)"
      advice="$about: restore what the push dropped" # only once the gate is shown broken
    else
      if untouched "$before"; then echo "gate canary: skipped, the push leaves the gate's setup alone"; exit 0; fi
      # The commits to name when red: those of the push that changed the setup, as they landed on the branch.
      changed="$(on_setup git log --first-parent --format=%H "$before..HEAD" | tr '\n' ' ')"
      changed="${changed% }"
      [ -n "$changed" ] || changed="$(git rev-parse HEAD)" # a new branch of one commit: there is no HEAD^
      case "$changed" in
        *" "*) advice="revert the one that broke it, each of which changed the gate's setup in this push: $changed" ;;
        *) advice="revert $changed" ;;
      esac
      about="Changed the gate's setup: $changed"
    fi
    # the latest PR the Approvals path judges: not a draft, not dependabot's; page by page until there is one
    page=1
    while :; do
      found="$(gh api "repos/{owner}/{repo}/pulls?state=open&base=$default&sort=updated&direction=desc&per_page=100&page=$page" \
        --jq '"\(length) \([.[] | select(.draft == false and .user.login != "dependabot[bot]")][0].number // "")"')" || {
        echo "::error::gate canary: the lookup of an open PR failed, so the gate is untried, not shown broken: re-run this job. $about"
        exit 1
      }
      pr="${found#* }"
      if [ -n "$pr" ] || [ "${found%% *}" -lt 100 ]; then break; fi
      page=$((page + 1))
    done
    [ -n "$pr" ] || { echo "::warning::gate canary: no open PR into $default to judge, so the gate stays untried"; exit 0; }
    judge "$pr" || {
      if [ -f "$work/approval-record" ]; then
        echo "::error::gate canary: don't revert yet: wait for the Approvals run on PR #$pr and re-run this job; only if it stays red, $advice"
      else
        echo "::error::gate canary: the gate is broken on $default: $advice"
      fi
      exit 1
    }
    ;;
  *) echo "usage: gate-check.sh rehearse <pr> | canary <before>" >&2; exit 2 ;;
esac
