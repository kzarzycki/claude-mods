// Prints the Code Mode guide for a launcher's --append-system-prompt:
//   bun guide.ts [exclusive|preferred] [backgroundAfterSeconds] [scriptTimeoutSeconds] [showPictures] [directAccess] [headless]
// Pass the backgroundAfterSeconds (30 by default, 0 off), scriptTimeoutSeconds (0, none, by default),
// showPictures and directAccess (`true` for on) the mod is given, `true` for headless under `-p` (where a background result
// can only be waited for), so the guide says what a long call does, when
// a script stops, how to look at a picture and what a script may reach.
// The launcher also sets CODE_MODE_GUIDE=system, so repl's description points here instead of repeating it.
import { systemGuide } from "./hooks/register.ts";

process.stdout.write(systemGuide(process.argv.slice(2)));
