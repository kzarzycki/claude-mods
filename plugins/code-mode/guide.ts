// Prints the Code Mode guide for a launcher's --append-system-prompt:
//   bun guide.ts [exclusive|preferred] [backgroundAfterSeconds]
// Pass the backgroundAfterSeconds the mod is given (30 by default, 0 off), so the guide says what a long call does.
// The launcher also sets CODE_MODE_GUIDE=system, so repl's description points here instead of repeating it.
import { systemGuide } from "./hooks/register.ts";

process.stdout.write(systemGuide(process.argv.slice(2)));
