// Prints the Code Mode guide for a launcher's --append-system-prompt:
//   bun guide.ts [exclusive|preferred] [backgroundAfterSeconds] [scriptTimeoutSeconds]
// Pass the backgroundAfterSeconds (30 by default, 0 off) and scriptTimeoutSeconds (0, none, by default) the mod
// is given, so the guide says what a long call does and when a script stops.
// The launcher also sets CODE_MODE_GUIDE=system, so repl's description points here instead of repeating it.
import { systemGuide } from "./hooks/register.ts";

process.stdout.write(systemGuide(process.argv.slice(2)));
