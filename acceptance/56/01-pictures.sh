#!/usr/bin/env bash
# Spec #56, Before merge: with showPictures on, a picture read in a script is part of the result (a ninth
# dropped with a note, none when the script throws), and the guide says how and gives the caps; off, as by
# default, repl is as before. The real session is e2e/repl.sh picture.
set -u
log=$(mktemp); trap 'rm -f "$log"' EXIT
claude plugin test plugins/code-mode > "$log" 2>&1
failed=$?
for name in \
  "a picture read in a script is part of the result" \
  "the note counts pictures past the cap in two and three digits" \
  "a picture keeps its own media type" \
  "only a Read's whole image record is shown: another tool's image, a failed Read and a partial record are not" \
  "a result whose text is over 50,000 characters says its pictures are not shown, at repl and at wait" \
  "/repl, typed by the person, says the pictures its script read are not shown there" \
  "a result with no picture carries no content blocks" \
  "a background script's pictures come with wait, and its message says they can't be shown there" \
  "repl runs once the call is allowed: a call the permission check denies runs no script" \
  "only the mode's own ask on repl is allowed: a rule's, a hook's, a plugin's, a setting's or the organization's ask stands, as does a deny and any other tool's ask" \
  "the guide says how to look at a picture from a script, and the caps" \
  "with showPictures off, as by default, repl is as before pictures: answered at tool.call, nothing at tool.run or tool.check, no picture or note, and the guide says nothing of pictures" \
  "with showPictures off, a script's pictures are neither shown nor noted, at repl or /repl"; do
  if grep -qF "(pass) $name [" "$log"; then echo "ok   $name"; else echo "FAIL $name"; failed=$((failed + 1)); fi
done
[ "$failed" = 0 ] || tail -40 "$log"
exit "$failed"
