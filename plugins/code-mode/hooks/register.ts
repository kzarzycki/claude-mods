import type { EngineInterface, Register } from "claude-code";

// code-mode: Claude Code's Code Mode as a mod. One `repl` tool runs JavaScript in a long-lived Bun
// kernel (../kernel/kernel.ts) that keeps state between calls, with Code Mode's globals ($, file,
// edit, write, preview, tools, searchTools, ...). A script's host calls come back here as `call`
// events; this module runs them through $ (Bash, Read, Edit and Write for the shell and file
// globals), so each one runs Claude Code's tool with its hooks (PreToolUse, every other plugin's
// tool.call hooks). Deny rules don't apply: they bind only the model's own calls.
//
// The guide below is Code Mode's own prompt text where it fits, delivered as the tool's description
// by a tool.describe hook, or as the system prompt by a launcher that passes guide.ts's output to
// --append-system-prompt, a CLI flag no mod can skip. The mod can't put it there itself: an
// organization's sec-default mod skips a person's prompt.compose, prompt.section and
// prompt.context hooks, but not tool.describe, and a description set there reaches the model whole
// (the 4,096-character cap is on $.tool.register's description). Two modes:
// - preferred: the other tools stay; the section says repl is the better way for most work.
// - exclusive: repl is the one way, and scripts still reach the built-ins the model doesn't have. Either
//   the `mode` option asks for it and the mod hides them (tool.offer, below), or the session denies them
//   (`--disallowedTools Bash Read ...`; ruling, below, lets that denial through).

const TOOL = "repl";
const TOOL_ID = "mcp__code-mode__repl";
const DESCRIPTION = "Run JavaScript in a persistent REPL: shell commands, file reads, writes and edits, code search and tool calls, as one script. Persistent state, Code Mode's globals ($, file, edit, write, tools).";

/** The built-ins whose absence means the session runs repl as its one way to work. */
const EXCLUSIVE_WHEN_MISSING = ["Bash", "Read", "Edit"];
/** The built-ins exclusive mode hides from the model; its scripts still call them. */
const HIDDEN_WHEN_EXCLUSIVE = new Set([...EXCLUSIVE_WHEN_MISSING, "Write", "Glob", "Grep", "NotebookEdit", "WebFetch", "WebSearch"]);
/** The `mode` option, set at register. */
let mode = "auto";
/** The directAccess option: a script may use files, processes and the network without Claude Code's tools. */
let directAccess = false;

/** What the guide says about subagents' REPL, by the subagents option. */
const SUBAGENTS = {
  shared: "Subagents share this context: a subagent you start (with `agent()` or the Agent tool) runs its scripts here beside yours, so it sees your variables and you see the ones it makes. Hand data over through a variable instead of pasting it into a prompt, and give what you make names that won't clash (`const auditFindings`, not `const out`).",
  own: "Each subagent has a REPL context of its own: it doesn't see your variables, so put what it needs in its prompt.",
};

const OPENER = {
  exclusive: "Work through `repl`: this session has no shell, file or search tools of its own. Everything you do — shell commands, file reads and edits, code search, web fetches, MCP calls — happens as JavaScript inside a `repl` call, through the globals below.",
  preferred: "Prefer `repl` for the work you do in this session: shell commands, file reads and edits, code search, and chains of tool calls happen as JavaScript inside a `repl` call, through the globals below. The other tools in your list stay available and are also callable from a script, by name. Call one directly when it is a single call whose whole output you need, or when a script would only wrap it.",
};

const EXAMPLE = `One script can look in several places at once and then act on what it found, for example:
\`\`\`js
const [defs, uses] = await Promise.all([
  $\`rg -l "function retryPolicy" src\`.text(),
  $\`rg -lF "retryPolicy(" src test\`.text(),
]);
const target = defs.trim().split('\\n')[0];                 // the file that defines it
if (!target) throw new Error('nothing defines retryPolicy: not editing');
await edit(target, 'maxAttempts: 3', 'maxAttempts: 5');
({edited: target, callers: uses.trim().split('\\n').filter(f => f !== target), test: $\`npm test -- retryPolicy\`.nothrow()})
\`\`\``;

const DECLARATIONS = `\`\`\`ts
// The globals of a repl script, as TypeScript declarations.
/** Runs a command as one call of Claude Code's Bash tool, so it shows in the transcript and the Bash tool's hooks and the person's deny and ask rules apply to it. The template text goes to the shell as written, except that \\\` and \\\${ lose their backslash, so a backtick or \${ the shell should see literally goes in as a \${} value. $ single-quotes each string \${} value itself as one argument (an array: one per item; \${{raw: s}} splices s unquoted), so write \${x} bare: inside quote marks of your own, the quotes $ added no longer protect the value. $(cmd, ms) runs a command given as a plain string, with an optional timeout in ms. A non-zero exit throws a ShellError; .nothrow() hands back the ShellOutput whatever the exit code. An exit 1 from a line whose last command is grep (also rg, egrep, fgrep), find, diff, test or \`[\`, git diff or git grep is read as that command's outcome (no match, files differ, a false test) and does not throw: exitCode is 1 and note gives the reading. Output the Bash tool cuts or saves to a file is cut the same way here. A command that reaches its timeout and moves to a background task resolves with exitCode null and running set, without throwing. */
declare function $(strings: TemplateStringsArray, ...values: unknown[]): ShellPromise;
declare function $(cmd: string, timeoutMs?: number): ShellPromise;
declare namespace $ {
  function escape(s: string): string;
  const ShellError: new (out: ShellOutput) => ShellError;
}
interface ShellPromise extends Promise<ShellOutput> {
  nothrow(): ShellPromise;
  throws(on: boolean): ShellPromise;
  quiet(): ShellPromise;
  timeout(ms: number): ShellPromise;
  cwd(dir: string): ShellPromise;
  env(vars: Record<string, string>): ShellPromise;
  text(): Promise<string>;
  lines(): Promise<string[]>;
  json(): Promise<unknown>;
}
interface ShellOutput {
  /** the command's stderr is merged into stdout, so 2>&1 adds nothing */
  stdout: string;
  stderr: string;
  /** null when the call failed outside the command (a denial: error says why), or while the command runs in the background (running) */
  exitCode: number | null;
  /** set when the command reached its timeout and moved to a Claude Code background task: it runs on, and its output streams to outputPath */
  running?: { taskId: string; outputPath: string };
  text(): string;
  lines(): string[];
  json(): unknown;
  /** the text the result shows: stdout, then [error], [exit N] and the background task when there are any */
  output: string;
  error?: string;
  note?: string;
}
interface ShellError extends Error { stdout: string; stderr: string; exitCode: number | null }
/** An exact-string edit through the Edit tool (next inserted literally); throws on zero or several matches, {all} replaces every match, {soft} resolves {ok: false, error} instead. The batch form checks every anchor, in order, before it writes, so an anchor not found, or found more than once without {all}, leaves the file untouched; a failure after that (a permission denial, say) leaves the edits before it applied. */
declare function edit(path: string, old: string, next: string, opts?: { all?: boolean; soft?: boolean }): Promise<{ ok: boolean; replacements: number; error?: string }>;
declare function edit(path: string, edits: [old: string, next: string][], opts?: { all?: boolean; soft?: boolean }): Promise<{ ok: boolean; replacements: number; error?: string }>;
/** Writes a whole file through the Write tool (directories created); resolves the byte count. */
declare function write(path: string, content: string): Promise<number>;
/** One file, read through the Read tool when a method is called; a relative path is from the working directory. */
declare function file(path: string): {
  name: string;
  text(): Promise<string>;
  json(): Promise<unknown>;
  lines(): Promise<string[]>;
  /** whether the path exists, asked as a \`test -e\` Bash tool call */
  exists(): Promise<boolean>;
  /** lines from the 1-based line offset, at most limit (2000 by default) */
  slice(offset?: number, limit?: number): Promise<string>;
};
/** Resolves after ms. */
declare function sleep(ms: number): Promise<void>;
/** The first n chars (200 by default) of the value, with a marker when it cuts; for a $ result, its size first. */
declare function preview(value: unknown, n?: number): string;
/** The output channel: each call is a line delivered with the result. */
declare function log(...args: unknown[]): void;
/** globalThis, so self.log is log. */
declare const self: typeof globalThis;
/** Not delivered with the result; tail(n) reads the last n lines back. */
declare var console: { log(...a: unknown[]): void; info(...a: unknown[]): void; debug(...a: unknown[]): void; warn(...a: unknown[]): void; error(...a: unknown[]): void; tail(n?: number): string; buffer(): string; dropped(): number };
/** Every tool in this session, by name: tools.mcp__linear__list_issues({...}), tools.Skill({skill}). tools.list() gives the names; a tool the session doesn't have (some builds have no Grep or Glob: search with $\`rg\`) throws. Built-in tools resolve {error: string} on failure; MCP tool calls THROW on failure: catch only where you can genuinely proceed without the result, and never treat a caught failure as success. */
declare const tools: Record<string, (input?: object) => Promise<any>> & { list(): Promise<string[]> };
/** The tools a script can call, by words from their name or description. input is not known here: read the tool's description, or call it and read the error. Resolves {error} for an empty query. */
declare function searchTools(query: string, max?: number): Promise<{ name: string; about: string; input: string }[] | { error: string }>;
/** One tool's description; {error} for a name no tool has. */
declare function describeTool(name: string): Promise<{ name: string; description: string } | { error: string }>;
/** A subagent: resolves its hand-back report (with a JSON Schema schema, the parsed JSON). Several run in parallel under Promise.all. */
declare function agent(prompt: string, opts?: { description?: string; subagentType?: string; model?: string; schema?: object }): Promise<unknown>;
/** One model completion; resolves its text. */
declare function completion(prompt: string, opts?: { model?: string; system?: string; maxTokens?: number }): Promise<string>;
/** Asks the decision model one typed question (needs the decision-model mod): {type: "noul" | "choice" | "score", instructions, criteria?}. */
declare function judge(question: object, state: unknown): Promise<unknown>;
\`\`\``;

/** The backgroundAfterSeconds option as seconds: 30 when unset, 0 (off) for anything not a positive number. */
const afterSeconds = (v: unknown) => Math.max(0, Number(v ?? 30) || 0);

/** What a model that got a receipt should do, where ending its turn brings the result (an interactive main session). */
const endTurn = (n: number | string) => `end your turn (do not call \`wait\` in a loop): the result arrives as a message headed \`#${n}\` when the script finishes. Use \`repl({ wait: ${n} })\` only briefly, if you expect it to finish within seconds, or \`repl({ cancel: ${n} })\` to stop it.`;

/** What the guide says about a long call, by the backgroundAfterSeconds option (0: off). `headless` (`-p`): the
 *  session ends with the turn, so no message reaches the model and `wait` is how it gets a result. */
function longCalls(after: number, headless: boolean): string {
  if (after <= 0) return "A call waits for its script to end, however long it runs.";
  const moves = `A call still running after ${after} s moves to the background: it returns a receipt that names it \`#n\`, and the script runs on in the same REPL, so a later script sees the variables it sets only as it sets them (don't read one before it ends). Its result, in the same shape, arrives as a message headed \`#n\` when it ends, at the end of your turn at the earliest.`;
  const rest = `Each result is delivered once: one you read through \`wait\` doesn't arrive again as a message. At most ${MAX_JOBS} scripts run at once, waited for or in the background; a call past that is refused. A subagent's calls always wait for their script.`;
  if (headless) return `${moves} To block on it, call \`repl({ wait: n })\`: it returns when the script ends, or after \`seconds\` (300 by default) saying it is still running. To stop it, call \`repl({ cancel: n })\`. ${rest}`;
  return `${moves} So ${endTurn("n")} A \`wait\` lasts at most ${after} s (\`seconds\` above that is capped). ${rest}`;
}

/** A number of seconds from a setting or argument: 0 (none) for anything not a positive number. */
const seconds = (v: unknown) => Math.max(0, Number(v ?? 0) || 0);

/** What the guide says about a script's timeout, by the scriptTimeoutSeconds option (0: none). */
function timeouts(limit: number): string {
  return `A call's \`timeout\` (seconds) stops its script once the script has used that much of its own running time, and the call returns an error; time inside its tool calls (a long test run, a subagent) doesn't count. Give one to a script that waits on something that may never come: a promise nothing may settle, a poll of a service that may be down. It can't stop a loop that never awaits.${limit > 0 ? ` Without \`timeout\`, a script stops after ${limit} s; \`timeout: 0\` sets no limit.` : ""}`;
}

/** The guide ../guide.ts prints for a launcher's system prompt, from its arguments: [exclusive|preferred] [backgroundAfterSeconds] [scriptTimeoutSeconds] [showPictures] [directAccess] [headless]. */
export const systemGuide = ([mode, after, limit, pictures, direct, headless]: string[]) => section(mode === "preferred" ? "preferred" : "exclusive", "shared", afterSeconds(after), seconds(limit), pictures === "true", direct === "true", headless === "true");

/** What the guide says about Bun and Node modules, by the directAccess option. */
const ACCESS = {
  direct: `\`import\`, \`require\`, Bun and \`node:*\` modules work, but they go around Claude Code: the person can't see that work and no permission check covers it, so reach the machine through the globals below.`,
  checked: `\`import\` and \`require\` load modules that only compute (\`node:path\`, \`node:crypto\`, the project's own files), and so does Bun (\`Bun.Glob\`, \`Bun.YAML\`). Files, processes and the network go through the globals below, where the person's rules cover them: \`node:fs\`, \`node:child_process\`, \`Bun.file\`, \`Bun.write\`, \`Bun.spawn\`, \`fetch\` and the like fail. If a task can't be done without them, tell the person about code-mode's \`directAccess\` option.`,
};

/** The Code Mode guide: Code Mode's own prompt text, adapted to this kernel. */
export function section(mode: "exclusive" | "preferred", subagents: "shared" | "own" = "shared", backgroundAfter = 30, scriptTimeout = 0, showPictures = false, direct = false, headless = false): string {
  return `# Code Mode
${OPENER[mode]}
The REPL is one persistent JavaScript context: variables and functions you define in one call are there in the next, so keep results in variables (\`const out = await $\`…\`.text()\`) instead of re-reading a file or re-running a command whose output you already hold. Top-level \`const\`, \`let\`, \`var\` (destructuring too), \`function\` and \`class\` declarations persist, wherever they stand on a line; but one inside a function, or a \`const\`, \`let\` or \`class\` inside a block, stays there. Those variables last between calls, through compaction and /clear, but not across a restart or a resume of Claude Code, or \`reset: true\`; a result that starts with a \`[repl]\` line says the kernel started fresh and earlier variables are gone. ${SUBAGENTS[subagents]} Top-level \`await\` works. ${ACCESS[direct ? "direct" : "checked"]} The REPL language is always JavaScript, whatever the codebase is written in — run the codebase's own tools (pytest, cargo, go test, …) with \`$\`.
${direct ? `Scripts can run side by side (a subagent in another folder, say) and the process has one working directory, so a relative path in a raw Bun or Node call (\`fs\`, \`Bun.write\`, \`Bun.file\`) may land in another script's folder: pass absolute paths to those, or use \`file\`, \`write\`, \`edit\` and \`$\`, which resolve against your script's own folder.
` : ""}What a \`repl\` call costs: each call is a full model round-trip — the whole conversation is re-read before your script runs, and you wait for the reply — while the work inside a script (shell commands, file reads, searches, tool calls) is comparatively free, and runs concurrently when you fan it out with \`Promise.all\`. So the expensive thing is coming back to decide, not doing more in one go: gather what a decision could plausibly need in the script you are already writing, and come back for another call when the next step depends on what this one shows you. On the happy path keep going in the same script: write the next steps with in-script checks (if the tests pass, commit, push and open the PR), and stop and return on the first failure with what failed.
What a script prints costs too: what it returns or logs joins the conversation every later call re-reads. About 150 lines of output cost as much as one more call, so search first and print ranges of long files (\`file(p).slice(offset, limit)\`), summarise data files and logs inside the script (counts, shapes, the odd rows), and after an edit return the failing tests and \`git diff --stat\` unless you mean to review the diff. This is about how much you print, not how much you check: run every check you would, and return what it found. Don't write a temp file just to feed a shell command: pipe the text through a heredoc in the \`$\` template (\`\` $\`git commit -F - <<'EOF' \`\`, the message on the lines after it, then \`\` EOF\` \`\` on a line of its own; splice a message held in a variable as \`\${{raw: msg}}\`, since a bare \`\${msg}\` arrives single-quoted), because generic temp paths get clobbered by parallel agents.
Merge into one script: independent steps (fan them out with \`Promise.all\`); steps whose outcome you would only check, not reason about (commit, push, open the PR, clone); a poll or wait loop (write the loop inside the script, with a timeout, instead of one call per check, e.g. \`const end = Date.now() + 600_000; while (!(await ready())) { if (Date.now() > end) throw new Error('timed out'); await sleep(10_000); }\`); and the steps of one phase (set up, edit and test, publish). Split only where the next step needs a judgment over this step's output: a failing test to read, a search result to choose from, a diff to review.
Merging the tests into a script makes it cheap to pick a narrow test command once and never revisit it, so the proof runs the command the repo documents for its tests (its task runner or \`docs/agents/*\`), not a list of changed test files: narrow runs are for iterating, and the last run before you report is the repo's own. When a fake replaces something with structure (a tree, parent/child, cascades), it keeps that structure, so the test goes through it.
A script's output is its last expression's value plus anything it \`self.log(...)\`s along the way. What it returns is added to your context and stays there; the value itself stays in the REPL whether you return it or not. So return what you want to read now, and keep the rest in variables to slice or search later. Each part of what a script returns (each key of a returned object, what it logged) is shown cut to about 20,000 characters, head and tail kept, with a marker where the middle went. Promise values inside a returned object are awaited for you (\`({status: $\`git status\`, branches: $\`git branch\`})\` needs no awaits); a promise used inline — concatenated, interpolated, passed to another call — needs \`await\`. \`console.*\` goes to a bounded in-memory ring rather than into your context; \`console.tail(n)\` reads it back.
A \`$\` command that reaches its timeout (\`.timeout(ms)\`, else the Bash tool's own, 2 minutes by default) moves to a Claude Code background task and keeps running, a command that starts with \`sleep\` too, since \`$\` sends each command wrapped in \`(cd … && …)\`: the await resolves without throwing, with \`exitCode\` null, and \`running\` names the task (\`taskId\`) and the file its output streams to (\`outputPath\`), so read that file instead of running the command again. To start a server or a watcher, await it with a short \`.timeout(3000)\`, then read \`running.outputPath\` for its port or its errors (\`const srv = await $\`npm run dev\`.timeout(3000)\`, then \`await file(srv.running.outputPath).text()\`) and test against it in the same script. Don't use \`nohup\`, \`setsid\` or \`&\` for this: Claude Code can't show or stop what they start. Give a long run you want to wait for (a test suite, a build) a \`.timeout(ms)\` above its length, up to 600000, since its exit code arrives only if it ends in time. When background tasks are disabled (\`CLAUDE_CODE_DISABLE_BACKGROUND_TASKS\`), a command is stopped at its timeout instead and throws a ShellError with exit 143.
To keep a long output out of your context, return \`preview(out)\` or \`preview(out, 2000)\` instead of the output itself: it gives the first characters, and when \`out\` is an awaited \`$\` result (not its \`.text()\` string), it starts with the output's size.
A call's result is the log lines, then \`=> \` and the returned value (or \`Error: \` and the error). ${showPictures ? `To look at a picture or a screenshot, read it in a script with \`await tools.Read({ file_path })\`: it is shown to you after the call's result (up to ${PICTURES} pictures a script, and none if the script throws; a result that arrives as a message shows none). ` : ""}${longCalls(backgroundAfter, headless)} ${timeouts(scriptTimeout)}
${EXAMPLE}
## Declarations
${DECLARATIONS}`;
}

type Event = (
  | { status: "call"; callId: string; kind: string; payload: any }
  | { status: "wait" }
  | { status: "done"; output: string; value?: string }
  | { status: "error"; output: string; error: string }
) & { cell?: string };

/** The main session's kernel socket; set once the session starts. */
let sock = "";
/** With the "own" subagents option: each subagent's kernel socket, started at its first repl call. */
// A subagent's kernel stops when its agent's turn completes; a resumed agent starts a fresh one (the [repl] notice says so).
const agentKernels = new Map<string, string>();
/** Kernels stopped on purpose, by socket: supervise doesn't start those again. */
const stopped = new Set<string>();
/** Scripts running in each kernel, by socket, one token each. A kernel with one isn't stopped until it ends; a cancelled background script gives its token back at once. */
const running = new Map<string, Set<object>>();
/** Kernels whose stop waits for their last running script. */
const stopWhenIdle = new Set<string>();
/** Session id and options, kept from session.start for kernels started later; bun is the configured command until then. */
let session = { id: "", bun: "bun", cwd: "", bunMissing: false };
/** Each kernel's command line, by socket, so a supervisor that ended can start it again on the same socket. */
const kernels = new Map<string, string[]>();
/** Sockets a supervisor keeps a kernel running on. */
const supervised = new Set<string>();
/** Why each kernel last stopped, by socket: a call that finds no kernel answering says it. */
const lastStop = new Map<string, string>();
/** Subagents a running script waits on: agentId → the kernel's callId, the schema its answer must match and the kernel it waits in. */
const agentCalls = new Map<string, { callId: string; schema?: unknown; at: string; settle: (ok: boolean) => Promise<void> }>();

/** Every subagent a script started; their completion notices belong to the script, not the parent. */
// ponytail: grows for the session's life (a few ids per agent() call).
const scriptAgents = new Set<string>();

/** The most scripts unsettled at once, waited for or in the background: Claude Code's own cap. */
const MAX_JOBS = 8;
/** The kernel's longest wait per request, under the host's ~30 s fetch limit. */
const KERNEL_WAIT_MS = 20_000;
/** How long a call waits for a kernel to answer: a start on a loaded host, under the hook's ~10 s budget for $.clock.sleep. */
const READY_MS = 7_000;
/** A kernel that ran less than this before it exited waits before its next start, twice as long each time, up to RESTART_MAX_MS. */
const QUICK_EXIT_MS = 5_000;
const RESTART_MAX_MS = 5_000;

/** One script that ran on past the threshold: its call has returned, its result is delivered once. */
type Job = {
  n: number;
  at: string;
  run: Run;
  /** The script's last event; set once, when its drive ends (a cancel's too). */
  final?: Event;
  /** Cancelled: it no longer counts as running, and its result says why once its drive unwinds. */
  cancelled: boolean;
  /** Its result reached the model: through a wait, or as a message. */
  delivered: boolean;
  /** repl({ wait }) calls on it now: one of them takes the result, so no message is sent. */
  waiting: number;
  ended: Promise<void>;
  end: (ev: Event) => void;
  /** Submits the result as a prompt; false when the engine refused it. */
  submit: (text: string) => Promise<boolean>;
};
/** Background scripts by number; the number counts per session. */
const jobs = new Map<number, Job>();
let jobSeq = 0;
/** Timed scripts (a call with a deadline) not yet settled: running in the foreground, or as a job. The cap counts these. */
let unsettled = 0;
/** The session takes prompts, so a background result can start a turn after this one ends; false under \`-p\`. */
// ponytail: known only from session.start; a reload without one keeps the long waits, which drop no result.
let interactive = false;
/** A main-session turn is running: a result that ends now waits for its end, so a wait in the turn can still take it. */
let busy = false;

/** The agent ids a delivered notice is about: task-notification tags or a hand-back's sender. */
function noticeAgents(text: string): string[] {
  return [...text.matchAll(/<task-id>([\w-]+)<\/task-id>|from="([\w-]+)"/g)].map(m => (m[1] ?? m[2])!);
}

/** The subagent's hand-back is a report to a program, so ask for the answer alone. */
function agentPrompt(prompt: string, schema: unknown): string {
  return schema === undefined
    ? `${prompt}\n\nYour hand-back report is returned verbatim to a program as your answer: make it only the answer, with no preamble, summary or sign-off.`
    : `${prompt}\n\nYour hand-back report is parsed by a program: make it only a JSON value matching this JSON Schema, with no prose and no code fences.\n${JSON.stringify(schema)}`;
}

/** The answer a script's agent() resolves to; with a schema, the parsed JSON. */
function agentAnswer(text: string, schema: unknown): { ok: true; value: unknown } | { ok: false; error: string } {
  if (schema === undefined) return { ok: true, value: text.trim() };
  // ponytail: parses only, no schema validation. Upgrade path: validate and send the subagent the errors to fix.
  try {
    return { ok: true, value: JSON.parse(text.trim().replace(/^```(?:json)?\s*|\s*```$/g, "")) };
  } catch {
    return { ok: false, error: `agent: the answer is not JSON: ${text.slice(0, 200)}` };
  }
}

/** The kernel refused a /resume or /next: it and this mod disagree about the running script. */
class KernelLost extends Error {}

async function post($: EngineInterface, path: string, body: unknown = {}, at = sock): Promise<any> {
  const res = await $.http.fetch(`http://localhost${path}`, { method: "POST", socketPath: at, body: JSON.stringify(body), headers: { "Content-Type": "application/json" } });
  const ev = JSON.parse(res.text);
  // A refusal means the kernel no longer knows the script (it restarted, say): it can't be driven.
  if (!res.ok) throw new KernelLost(`${path}: ${ev.error ?? res.status}`);
  return ev;
}

/** Start a kernel on a fresh socket and keep it running; key names its marker file (main or an agent id). */
function startKernel($: EngineInterface, key: string): string {
  if (session.bunMissing) return "";
  // Unix socket paths are capped near 104 bytes, so /tmp rather than the plugin's folder.
  const at = `/tmp/code-mode-${session.id.slice(0, 8)}-${Math.random().toString(36).slice(2, 8)}.sock`;
  // The marker outlives a mod reload, so a kernel that replaces an earlier one can say variables are gone.
  const marker = `/tmp/code-mode-${session.id}-${key}.ran`;
  kernels.set(at, [session.bun, `${$.plugin.root}/kernel/kernel.ts`, at, String(KERNEL_WAIT_MS), marker, ...(directAccess ? ["direct"] : [])]);
  return keepRunning($, at);
}

/** Make sure a supervisor keeps the kernel at `at` running (supervise starts none that was stopped on purpose); returns `at`. */
function keepRunning($: EngineInterface, at: string): string {
  if (!at || supervised.has(at)) return at;
  supervised.add(at);
  void supervise($, kernels.get(at)!, session.cwd, at)
    .catch(err => $.ui.log(`code-mode kernel: its supervisor ended: ${String(err)}`, { to: "debug" }))
    .finally(() => supervised.delete(at));
  return at;
}

/** Why the kernel at `at` doesn't answer: the bun in use and how the kernel last stopped. */
const notAnswering = (at: string) => `the kernel did not answer within ${READY_MS / 1000} s (bun: ${session.bun}): ${lastStop.get(at) ?? "it hasn't exited, so it may still be starting; try again"}`;

/** The one line a repl call fails with when no bun was found. */
export const BUN_MISSING = "bun was not found (looked in $BUN_INSTALL/bin, PATH, ~/.bun/bin, /opt/homebrew/bin). Install it: curl -fsSL https://bun.sh/install | bash";

/** The bun to run: the configured command when it isn't the default, else hooks/find-bun.sh's answer ("" when none). */
async function resolveBun($: EngineInterface, configured: string): Promise<string> {
  if (configured !== "bun") return configured;
  let found = "";
  try {
    for await (const chunk of $.process.spawn({ argv: ["sh", `${$.plugin.root}/hooks/find-bun.sh`] })) found += chunk.text;
  } catch {}
  return found.trim();
}

/** Read the session's id and bun, as session.start does. */
async function loadSession($: EngineInterface, cwd: string): Promise<void> {
  const resolved = await resolveBun($, session.bun);
  session = { id: await $.session.id(), bun: resolved, cwd, bunMissing: resolved === "" };
}

/** The kernel a repl call runs in, kept running: the session's, or with "own" subagents, the calling subagent's.
 *  Module state that lost the session (a reload after session.start) starts a kernel, and one whose supervisor ended starts again. */
async function kernelFor($: EngineInterface, agentId: string | undefined, subagents: string): Promise<string> {
  if (!session.id) await loadSession($, await $.session.cwd());
  if (subagents !== "own" || !agentId) return keepRunning($, (sock ||= startKernel($, "main")));
  if (!agentKernels.has(agentId)) agentKernels.set(agentId, startKernel($, agentId));
  return keepRunning($, agentKernels.get(agentId)!);
}

/** Wait (up to READY_MS) for the kernel to answer /health. */
async function ready($: EngineInterface, at = sock): Promise<boolean> {
  for (let i = 0; i < READY_MS / 100; i++) {
    try {
      const res = await $.http.fetch("http://localhost/health", { socketPath: at });
      if (res.ok) return true;
    } catch {}
    await $.clock.sleep(100);
  }
  return false;
}

/** Stop the kernel at `at` for good: supervise doesn't restart it, and the kernel unlinks its socket. Waits for a running script first. */
async function stopKernel($: EngineInterface, at: string): Promise<void> {
  if (!at) return;
  if (running.get(at)?.size) {
    stopWhenIdle.add(at);
    return;
  }
  stopWhenIdle.delete(at);
  stopped.add(at);
  // A kernel that is still starting doesn't answer yet; ask again until it does, so it can't come up after the stop.
  for (let tries = 0; tries < 50; tries++) {
    try {
      await post($, "/stop", {}, at);
      return;
    } catch {
      await $.clock.sleep(100);
    }
  }
}

/** Keep one kernel alive until it is stopped on purpose: a child that exits (reset, crash) is started again, after a
 *  wait that doubles while it keeps exiting quickly, and lastStop says why it last stopped. */
async function supervise($: EngineInterface, argv: string[], cwd: string, at: string) {
  for (let delay = 0; !stopped.has(at); ) {
    // Not awaited before the spawn, so a kernel starts in the tick its supervisor does.
    const started = $.clock.now();
    let out = "";
    try {
      const kernel = $.process.spawn({ argv, cwd });
      for await (const chunk of kernel) {
        out = (out + chunk.text).slice(-500);
        $.ui.log(`code-mode kernel: ${chunk.text.trimEnd()}`, { to: "debug" });
      }
      const { code, signal } = await kernel.result;
      lastStop.set(at, `it ${signal ? `was killed by ${signal}` : `exited with code ${code}`}${out.trim() ? `, its last output: ${out.trim()}` : ""}`);
    } catch (err) {
      lastStop.set(at, `it failed to start: ${String(err)}`);
    }
    $.ui.log(`code-mode kernel: ${lastStop.get(at)}`, { to: "debug" });
    if (stopped.has(at)) break;
    delay = (await $.clock.now()) - (await started) < QUICK_EXIT_MS ? Math.min(RESTART_MAX_MS, delay * 2 || 250) : 0;
    if (delay) await $.clock.sleep(delay);
  }
}

/** One host call a script made, as its result lists it: what it was and what it did. */
type Call = { about: string; state: "running" | "finished" | "failed" | "denied"; denied?: string };
/** A stopped script's result lists this many of its calls, then counts the rest. */
const LISTED = 20;

/** The call's line in a result: the tool (or kind) and the first line of its command, path or prompt, cut to 80 characters. */
function about(kind: string, p: any): string {
  const a = p?.args ?? {};
  // A `$` command arrives wrapped in `(cd … && …)` and `.env` exports; its description is the command alone.
  const what = kind === "tool" ? (a.description || a.command || a.file_path || a.path || a.pattern || a.url || a.query || JSON.stringify(a)) : kind === "agent" ? (p.description ?? p.prompt) : kind === "complete" ? p.prompt : kind === "judge" ? p.question?.instructions : "";
  const line = String(what ?? "").trim().split("\n")[0]!;
  return [kind === "tool" ? String(p.tool) : kind, line.length > 80 ? `${line.slice(0, 79)}…` : line].filter(Boolean).join(" ");
}

/** Record a call the script made, running; its state is then set by settle. */
function track(run: Run, kind: string, p: any): Call {
  const call: Call = { about: about(kind, p), state: "running" };
  (run.calls ??= []).push(call);
  return call;
}

/** A call's outcome, unless the script was stopped or had ended first: the result says what each call did at the stop. */
function settle(run: Run, call: Call, state: Call["state"]) {
  if (!run.signal?.aborted && run.cancelled === undefined && !run.ended) call.state = state;
}

/** True when repl is the model's one way to work: it can call none of Bash, Read and Edit (the session denied them). */
async function isExclusive($: EngineInterface): Promise<boolean> {
  if (mode !== "auto") return mode === "exclusive";
  const offered = new Set((await $.tool.list()).map(t => t.name));
  return EXCLUSIVE_WHEN_MISSING.every(t => !offered.has(t));
}

/** Why the person's deny and ask rules refuse a script's call, or undefined when it may run. $.tool.call
 *  skips those rules (they bind the model's calls), so the verdict is asked for here. Only a verdict a rule
 *  decided counts: the permission mode's own asks don't stop a script. */
async function ruling($: EngineInterface, tool: string, input: object): Promise<string | undefined> {
  const { decision, rule } = await $.tool.check({ tool, input });
  if (rule === undefined || decision === "allow") return;
  if (decision === "deny") {
    // ponytail: the first matching rule is all the verdict names, so a session that hides the built-ins with
    // a denial of the whole tool hides a narrower deny or ask rule on it. The `mode` option hides them without one.
    if (HIDDEN_WHEN_EXCLUSIVE.has(rule) && (await isExclusive($))) return;
    return `the permission rule ${rule} denies it`;
  }
  // The whole input, since Allow covers all of it. A command stands on its own lines; its other fields follow.
  const { command, ...rest } = input as { command?: unknown };
  const shown = tool === "Bash" ? `${command}\n${JSON.stringify(rest)}` : JSON.stringify(input, null, 1);
  // An input too long for one question comes in parts, and only the last one offers Allow.
  const head = `A repl script wants to call ${tool} (your rule ${rule} asks first)`;
  const room = Math.max(2, MAX_QUESTION - head.length - 60);
  const parts: string[] = [];
  for (let at = 0; at < shown.length; at += parts.at(-1)!.length) {
    // A character of two code units (an emoji) goes whole into the next part: cut in half, neither part shows it.
    const part = shown.slice(at, at + room);
    parts.push(at + room < shown.length && /[\uD800-\uDBFF]$/.test(part) ? part.slice(0, -1) : part);
  }
  for (const [i, part] of parts.entries()) {
    const [go, ask] = i === parts.length - 1 ? ["Allow", "Allow it?"] : ["Show more", "Show the next part?"];
    let answer: string;
    try {
      answer = await $.ui.ask(`${head}${parts.length > 1 ? `, part ${i + 1} of ${parts.length}` : ""}:\n${part}\n${ask}`, { options: [go, "Deny"], header: "Permission" });
    } catch {
      return `the permission rule ${rule} asks the person first, and nobody answered`;
    }
    if (answer !== go) return `the person declined it (permission rule ${rule})${answer === "Deny" ? "" : `: ${answer}`}`;
  }
}
/** The longest question $.ui.ask takes, in characters; it rejects a longer one as if nobody had answered. */
const MAX_QUESTION = 2000;

/** Run one host call a script made. Throws to make the script's await reject. A refusal is answered as
 *  an error the script may catch, and recorded on `call`, so the result shows it either way. */
async function hostCall($: EngineInterface, kind: string, p: any, run: Run, call: Call): Promise<unknown> {
  if (kind === "tool") {
    if (p.tool === TOOL_ID) throw new Error("a script can't call repl itself");
    const tool = String(p.tool), args = { ...(p.args ?? {}) };
    // $.tool.call takes the tool's name beside its input, so an input field of that name would run another tool
    // than the one the rules were checked for.
    if ("tool" in args) throw new Error(`${tool} can't be called with an input field named "tool"`);
    let refused = await ruling($, tool, args);
    if (run.signal?.aborted || run.cancelled) refused = "the script was stopped before the call ran";
    const r = refused === undefined ? await $.tool.call({ tool, ...args }) : { deny: refused };
    if (r.deny !== undefined) {
      call.denied = r.deny;
      return { isError: true, text: `denied: ${r.deny}` };
    }
    return { text: r.text ?? (typeof r.result === "string" ? r.result : JSON.stringify(r.result)), result: r.result, isError: r.isError === true };
  }
  if (kind === "tools") return await $.tool.list();
  if (kind === "complete") {
    const r = await $.model.complete({ model: String(p.model ?? "haiku"), prompt: String(p.prompt), system: p.system, maxTokens: p.maxTokens, effort: p.effort });
    if (!r.isAnswered) throw new Error(`completion failed: ${r.reason}`);
    return r.text;
  }
  if (kind === "judge") {
    // Optional: decision-model adds $.decision when it is loaded; code-mode works without it.
    type Ask = { decision: { decide: (r: object) => Promise<{ answers: Record<string, unknown> }> } };
    let r: { answers: Record<string, unknown> };
    try {
      r = await ($ as unknown as Ask).decision.decide({ purpose: "repl", state: p.state, questions: { q: p.question } });
    } catch (err) {
      if (err instanceof TypeError && /decision/.test(err.message)) throw new Error("judge() needs the decision-model mod");
      throw err;
    }
    return r.answers.q;
  }
  throw new Error(`unknown host call ${kind}`);
}

/** One script's run. With a deadline it is timed for the background threshold: past it, onDetach runs
 *  (the call returns its receipt) and the drive goes on with no signal, since its call has returned. */
// ponytail: every call is kept (maxCalls bounds them); the result lists the first LISTED.
// timeout: the limit on the script's own running time, in seconds; 0 or unset for none.
// pictures: the first PICTURES images its Reads returned, set (to []) only with showPictures on; unshown counts the rest.
type Run = { cell: string; signal?: AbortSignal; deadline?: number; onDetach?: () => void; detached?: boolean; cancelled?: string; release?: () => Promise<void>; calls?: Call[]; ended?: boolean; timeout?: number; pictures?: Picture[]; unshown?: number };

/** An image block of a tool result, as the model reads it. */
type Picture = { type: "image"; source: { type: "base64"; media_type: string; data: string } };
/** The most pictures one script's result shows: Claude Code's own cap. */
const PICTURES = 8;

/** Keep a picture a script's Read returned for the script's result, on a run that keeps pictures. Only a
 *  whole image record counts: one malformed block in `content` makes the engine drop every block. */
function keepPicture(run: Run, tool: unknown, value: unknown) {
  const v = value as { isError?: unknown; result?: { type?: unknown; file?: { base64?: unknown; type?: unknown } } } | undefined;
  const file = v?.result?.file;
  if (!run.pictures || tool !== "Read" || v?.isError === true || v?.result?.type !== "image" || typeof file?.base64 !== "string" || typeof file.type !== "string") return;
  if (run.pictures.length < PICTURES) run.pictures.push({ type: "image", source: { type: "base64", media_type: file.type, data: file.base64 } });
  else run.unshown = (run.unshown ?? 0) + 1;
}

/** Run a script to its end in the kernel at `at`, answering its host calls. */
async function runScript($: EngineInterface, code: string, maxCalls: number, run: Run, at = sock): Promise<Event> {
  if (session.bunMissing) return { status: "error", output: "", error: BUN_MISSING };
  if (!(await ready($, at))) return { status: "error", output: "", error: notAnswering(at) };
  // An interrupt cancels this script alone: other scripts in the kernel, and its variables, stay.
  const token = {};
  running.set(at, (running.get(at) ?? new Set()).add(token));
  run.release = async () => {
    const left = running.get(at);
    if (!left?.delete(token) || left.size) return;
    running.delete(at);
    if (stopWhenIdle.has(at)) await stopKernel($, at);
  };
  const signal = run.signal;
  // Once detached, the call has returned: an abort of its signal no longer reaches the script.
  const interrupted = () => void (run.cell && !run.detached && post($, "/cancel", { cell: run.cell, why: "interrupted" }, at).catch(() => {}));
  signal?.addEventListener("abort", interrupted, { once: true });
  try {
    return await drive($, code, maxCalls, run, at);
  } catch (err) {
    if (run.cancelled) return { status: "error", output: "", error: run.cancelled };
    if (run.signal?.aborted) return { status: "error", output: "", error: "interrupted" };
    if (err instanceof KernelLost) return { status: "error", output: "", error: `the kernel lost track of the script (${err.message}); it most likely restarted, so earlier variables are gone` };
    throw err;
  } finally {
    signal?.removeEventListener("abort", interrupted);
    run.ended = true;
    await run.release();
  }
}

async function drive($: EngineInterface, code: string, maxCalls: number, run: Run, at: string): Promise<Event> {
  const interrupted: Event = { status: "error", output: "", error: "interrupted" };
  // The threshold is timed inside requests to the kernel (/run and /next with a waitMs, /sleep), since
  // the hook budget doesn't count a wait inside $.http.fetch and would cut an ordinary one.
  const left = async () => (run.deadline === undefined || run.detached ? undefined : run.deadline - (await $.clock.now()));
  // The script's own clock, for its timeout: time while a host call runs (any of several, an agent()'s
  // too) is the host's, not the script's. Each change reads the clock first, then updates in one tick.
  const own = run.timeout ? { limit: run.timeout * 1000, start: await $.clock.now(), host: 0, inFlight: 0, since: 0 } : undefined;
  const enter = async () => {
    if (!own) return;
    const now = await $.clock.now();
    if (!own.inFlight++) own.since = now;
  };
  // A subagent can hand back after its script ended: nothing to count then.
  const leave = async () => {
    if (!own || run.ended) return;
    const now = await $.clock.now();
    if (!--own.inFlight) own.host += now - own.since;
  };
  /** The script's own time left before its timeout; undefined with no timeout, or while a host call runs. */
  const ownLeft = async () => (!own || own.inFlight ? undefined : own.limit - ((await $.clock.now()) - own.start - own.host));
  const waitMs = async () => {
    const ls = [await left(), await ownLeft()].filter((l): l is number => l !== undefined);
    return ls.length ? Math.max(0, Math.min(KERNEL_WAIT_MS, ...ls)) : undefined;
  };
  /** End the script: the kernel cancels its cell, and the call returns the error. */
  const stop = async (error: string): Promise<Event> => {
    await post($, "/cancel", { cell, why: error }, at).catch(() => {});
    return { status: "error", output: "", error };
  };
  const due = async () => {
    const l = await left();
    // An interrupt that already came stands: detaching would drop the signal and let the script run on.
    if (l === undefined || l > 0 || run.signal?.aborted) return;
    // The call returns its receipt; from here on nothing interrupts the script but a cancel.
    run.detached = true;
    run.signal = undefined;
    run.onDetach?.();
  };
  // Checked after every await before /run: an interrupt before the cell exists has nothing to cancel,
  // so the script must not start.
  const cwd = await $.session.cwd();
  if (run.signal?.aborted) return interrupted;
  let ev: Event = await post($, "/run", { code, cwd, waitMs: await waitMs() }, at);
  const cell = (run.cell = ev.cell ?? "");
  // Every reply to the cell goes through here. Once interrupted, none reaches it on any path: the abort
  // listener's /cancel is a separate request the kernel may take second, and a reply taken first
  // (a failed call's error, say) would let the script run on. The throw lands in runScript's catch,
  // which reports the interrupt. A cancelled background script is not answered either.
  const reply = (path: "/next" | "/resume", body: object) => {
    if (run.signal?.aborted) throw new Error("interrupted");
    if (run.cancelled) throw new Error(run.cancelled);
    return post($, path, { ...body, cell }, at);
  };
  while (ev.status === "call" || ev.status === "wait") {
    // An interrupt that came before the cell id was known (during /run) had nothing to cancel then.
    if (run.signal?.aborted) {
      await post($, "/cancel", { cell, why: "interrupted" }, at).catch(() => {});
      return interrupted;
    }
    // Checked each time the loop regains control; the kernel's waits end by the time the limit is due.
    const ownTime = await ownLeft();
    if (ownTime !== undefined && ownTime <= 0) return await stop(`the script ran longer than ${run.timeout} s (time in tool calls not counted)`);
    if (ev.status === "wait") {
      // The kernel answers "wait" every ~20 s (or at the threshold) so no request outlives the host's fetch limit.
      await due();
      ev = await reply("/next", { waitMs: await waitMs() });
      continue;
    }
    if ((run.calls?.length ?? 0) >= maxCalls) return await stop(`the script made more than ${maxCalls} host calls and was stopped`);
    const { callId, kind, payload } = ev;
    const call = track(run, kind, payload);
    await enter();
    if (kind === "agent") {
      // Answered later by the subagent's own hand-back (below); meanwhile take the next event. Only a
      // failed spawn answers the call here: once the agent runs, its answer may already be in.
      let agentId: string;
      try {
        const spawned = await $.agent.spawn({ prompt: agentPrompt(String(payload.prompt), payload.schema), description: String(payload.description ?? "repl script subagent"), subagentType: payload.subagentType, model: payload.model });
        if (spawned.deny !== undefined) call.denied = spawned.deny;
        if (spawned.deny !== undefined || !spawned.agentId) throw new Error(spawned.deny ?? "no agent id");
        agentId = spawned.agentId;
      } catch (err) {
        settle(run, call, call.denied !== undefined ? "denied" : "failed");
        await leave();
        ev = await reply("/resume", { callId, ok: false, error: `agent: ${String(err)}`, waitMs: await waitMs() });
        continue;
      }
      agentCalls.set(agentId, { callId, schema: payload.schema, at, settle: async ok => {
        settle(run, call, ok ? "finished" : "failed");
        await leave();
      } });
      scriptAgents.add(agentId);
      ev = await reply("/next", { waitMs: await waitMs() });
      continue;
    }
    const answer = hostCall($, kind, payload, run, call).then(
      async value => {
        keepPicture(run, payload.tool, value);
        settle(run, call, call.denied !== undefined ? "denied" : (value as { isError?: unknown })?.isError === true ? "failed" : "finished");
        await leave();
        return { ok: true, value };
      },
      async err => {
        settle(run, call, "failed");
        await leave();
        if (err instanceof KernelLost) throw err;
        return { ok: false, error: err instanceof Error ? err.message : String(err) };
      },
    );
    // One long host call (a Bash build, say) mustn't hold the receipt back: race it against the kernel's timer.
    let settled = false;
    answer.then(() => (settled = true), () => (settled = true));
    for (let l = await left(); l !== undefined && l > 0 && !settled; l = await left()) {
      await Promise.race([answer.catch(() => {}), post($, "/sleep", { ms: Math.min(KERNEL_WAIT_MS, l) }, at).catch(() => $.clock.sleep(Math.min(1000, l)))]);
    }
    // Past the threshold, even when the answer landed in the same tick: the receipt doesn't wait for the next event.
    await due();
    // Interrupted by then: the call returns now, whatever its host call still waits on (a question, say).
    if (run.deadline !== undefined && run.signal?.aborted) throw new Error("interrupted");
    ev = await reply("/resume", { callId, ...(await answer), waitMs: await waitMs() });
  }
  // A script that ended while the interrupt was on its way still reports the interrupt, not its value.
  return run.signal?.aborted ? interrupted : ev;
}

const word = (job: Job) => (job.cancelled ? "cancelled" : !job.final ? "running" : job.final.status === "error" ? "failed" : "finished");

/** The line a background script's result opens with: its number and how it ended. */
const head = (job: Job) => `#${job.n} ${word(job)} (a repl script in the background):\n`;
/** A background script's result as a message: its head, then what the call would have returned; a message carries no picture. */
const result = (job: Job) => head(job) + render(job.final!, job.run, "here");

/** Send a finished job's result as a message, unless a wait takes it or a main turn is running (its end sends it). */
function deliver(job: Job) {
  if (!job.final || job.delivered || job.waiting || busy) return;
  job.delivered = true;
  // Not awaited: a submit waits for the session to be idle. A refused one is tried again at the next turn's end.
  void job.submit(result(job)).then(ok => void (ok || (job.delivered = false)));
}

/** Keep a script that went past the threshold as a job: its end (or its cancel) settles it once. */
function addJob($: EngineInterface, at: string, run: Run, script: Promise<Event>): Job {
  let settle!: () => void;
  const job: Job = { n: ++jobSeq, at, run, cancelled: false, delivered: false, waiting: 0, ended: new Promise<void>(r => (settle = r)), end: () => {},
    // Through the $ of the call that started the job: that call has returned, so its submit holds no
    // turn. The engine refuses one from a hook that holds the turn (a later repl call, a command).
    submit: text => $.prompt.submit({ text }).then(() => true, err => {
      $.ui.log(`code-mode: #${job.n}'s result was not delivered yet: ${String(err)}`, { to: "debug" });
      return false;
    }) };
  job.end = ev => {
    if (job.final) return;
    job.final = ev;
    settle();
    deliver(job);
  };
  jobs.set(job.n, job);
  void script.then(job.end, err => job.end({ status: "error", output: "", error: `the kernel was lost (${String(err)})` }));
  return job;
}

/** Stop a background script: the kernel ends its cell, which rejects its pending host calls, and its result says why.
 *  The result is settled by the script's own drive as it unwinds, not here: the engine refuses a submit
 *  from the hook that cancels (a repl call, a command), since that hook holds the turn. */
async function cancelJob($: EngineInterface, job: Job, why: string): Promise<boolean> {
  if (job.final || job.cancelled) return false;
  job.cancelled = true;
  job.run.cancelled = why;
  await post($, "/cancel", { cell: job.run.cell, why }, job.at).catch(() => {});
  // ponytail: a host call already running (a Bash command) runs to its end; its answer is dropped, and the
  // result message follows once it ends. Upgrade path: a cancellable $.tool.call, which the mod API doesn't have.
  await job.run.release?.();
  return true;
}

/** Cancel every background script still running in the kernel at `at` (any kernel when undefined); their numbers. */
async function cancelJobs($: EngineInterface, why: string, at?: string, quiet = false): Promise<number[]> {
  const live = [...jobs.values()].filter(j => !j.final && !j.cancelled && (at === undefined || j.at === at));
  for (const job of live) {
    if (quiet) job.delivered = true;
    await cancelJob($, job, why);
  }
  return live.map(j => j.n);
}

/** repl({ wait }): the job's result when it ends, with its pictures, or a still-running line after `seconds`; undefined when interrupted.
 *  `ends`: set where ending the turn brings the result, so the line says to do that. */
async function waitJob($: EngineInterface, job: Job, seconds: number, ends: { clamped: boolean } | undefined, signal?: AbortSignal): Promise<Answer | undefined> {
  // An interrupted call can't show the model anything, so it returns at once and takes no result.
  let stop!: () => void;
  const aborted = new Promise<void>(r => (stop = r));
  signal?.addEventListener("abort", stop, { once: true });
  job.waiting++;
  try {
    const end = (await $.clock.now()) + seconds * 1000;
    // Each wait is a /sleep inside $.http.fetch, which the hook budget doesn't count.
    for (let l = end - (await $.clock.now()); !job.final && l > 0 && !signal?.aborted; l = end - (await $.clock.now())) {
      await Promise.race([job.ended, aborted, post($, "/sleep", { ms: Math.min(KERNEL_WAIT_MS, l) }, job.at).catch(() => $.clock.sleep(Math.min(1000, l)))]);
    }
  } finally {
    job.waiting--;
    signal?.removeEventListener("abort", stop);
  }
  // Not delivered: the turn's end sends the result as a message.
  if (signal?.aborted) return undefined;
  if (!job.final) {
    const still = `#${job.n} is still running after ${seconds} s of waiting`;
    if (!ends) return { result: `${still}: wait again with repl({ wait: ${job.n} }), stop it with repl({ cancel: ${job.n} }), or leave it, and its result arrives as a message when it ends.` };
    return { result: `${still}${ends.clamped ? ` (\`seconds\` was capped: a wait here takes at most ${seconds} s)` : ""}. Now ${endTurn(job.n)}` };
  }
  job.delivered = true;
  return answer(job.final, job.run, head(job));
}

const receipt = (n: number, after: number, endsTurn: boolean) =>
  `#${n} is still running after ${after} s, so it moved to the background. ${endsTurn
    ? `Now ${endTurn(n)}`
    : `Its result arrives as a message headed #${n} when it ends, at the end of your turn at the earliest. To wait for it, call repl({ wait: ${n} }); to stop it, repl({ cancel: ${n} }).`} Later scripts share its variables only as it sets them: don't read one it sets before it ends.`;

/** A call's line in the list a stopped script's result carries. */
const line = (c: Call) => `- ${c.about}: ${c.state === "running" ? "still running" : c.state === "denied" ? `denied: ${c.denied}` : c.state}`;

/** After a stopped or failed script's output, what each of its calls did; after a normal one's, the calls
 *  that were refused, since a script that caught a refusal would hide it. A normal result with none is unchanged. */
function callNote(ev: Event, calls: Call[] = []): string {
  const stopped = ev.status === "error";
  const shown = stopped ? calls : calls.filter(c => c.state === "denied");
  if (!shown.length) return "";
  const rest = shown.slice(LISTED);
  const denied = stopped ? rest.filter(c => c.state === "denied").length : 0;
  const more = rest.length ? [`and ${rest.length} more${denied ? `, ${denied} of them denied` : ""}`] : [];
  return [stopped ? "Tool calls at the stop:" : "Tool calls that were refused while this script ran:", ...shown.slice(0, LISTED).map(c => (stopped ? line(c) : `- ${c.about}: ${c.denied}`)), ...more].join("\n");
}

const pictures = (n: number, more = "") => (n === 1 ? `1 ${more}picture read in this script is` : `${n} ${more}pictures read in this script are`);

/** The most text a result carries beside a picture: past it the engine drops every content block, pictures too. */
const BESIDE = 50_000;

/** Where a script's result goes: a repl call's result, which carries its pictures (`call`), unless its text is
 *  over BESIDE (`long`); a message or /repl, which carries none (`here`). */
type Shows = "call" | "long" | "here";

/** After a finished script's output, the pictures it read that its result doesn't show. A script that threw shows none, and says nothing of them. */
function pictureNote(ev: Event, run: Run, shows: Shows): string {
  if (ev.status !== "done") return "";
  if (shows === "call") return run.unshown ? `${pictures(run.unshown, "more ")} not shown: at most ${PICTURES} a script.` : "";
  const read = (run.unshown ?? 0) + (run.pictures?.length ?? 0);
  if (!read) return "";
  return shows === "long"
    ? `${pictures(read)} not shown: the result text is over 50,000 characters.`
    : `${pictures(read)} not shown here: only a repl call's result carries pictures, so read it in a script again to see it.`;
}

/** A script's result as text, its picture note by where it goes. */
function render(ev: Event, run: Run, shows: Shows = "call"): string {
  let out = "(script still running)";
  if (ev.status === "error") out = [ev.output, `Error: ${ev.error}`].filter(Boolean).join("\n");
  if (ev.status === "done") out = [ev.output, ev.value !== undefined ? `=> ${ev.value}` : ""].filter(Boolean).join("\n") || "(no output)";
  return [out, callNote(ev, run.calls), pictureNote(ev, run, shows)].filter(Boolean).join("\n");
}

/** What a repl call answers, after `before` (a background script's head): the text, and when the script finished
 *  and read pictures, the text then the pictures as content blocks; a text too long to go beside them says so instead. */
type Answer = { result: string; content?: ({ type: "text"; text: string } | Picture)[] };
function answer(ev: Event, run: Run, before = ""): Answer {
  const shown = ev.status === "done" ? run.pictures ?? [] : [];
  const text = before + render(ev, run);
  if (!shown.length) return { result: text };
  if (text.length > BESIDE) return { result: before + render(ev, run, "long") };
  return { result: text, content: [{ type: "text", text }, ...shown] };
}

/** What a repl call reads of the mod's options. */
type ReplOptions = { maxCalls: number; subagents: "shared" | "own"; backgroundAfter: number; scriptTimeout: number; showPictures: boolean };

/** A repl call, at tool.call or tool.run: it reads only what both share (the input, its agentId and the call's
 *  abort signal), and answers `content` only from a run that keeps pictures (showPictures on, at tool.run). */
async function repl($: EngineInterface, e: { readonly agentId?: string }, signal: AbortSignal | undefined, o: ReplOptions): Promise<Answer | { isError: true; result: string }> {
  // A model filling the schema may send null for a field it doesn't mean, or reset: false, on every call: those count as absent.
  const raw = e as unknown as { code?: unknown; reset?: unknown; wait?: unknown; seconds?: unknown; cancel?: unknown; timeout?: unknown };
  const input = { code: raw.code ?? undefined, reset: raw.reset === true, wait: raw.wait ?? undefined, seconds: raw.seconds ?? undefined, cancel: raw.cancel ?? undefined, timeout: raw.timeout ?? undefined };
  if ([input.code, input.wait, input.cancel].filter(v => v !== undefined).length > 1) return { isError: true, result: "give one of code, wait or cancel per call" };
  // A field the call's kind would ignore is refused, so the model doesn't take it as done.
  if (input.reset && (input.wait !== undefined || input.cancel !== undefined)) return { isError: true, result: "reset goes with code or alone, not with wait or cancel" };
  if (input.seconds !== undefined && input.wait === undefined) return { isError: true, result: "seconds goes with wait" };
  if (input.timeout !== undefined && input.code === undefined) return { isError: true, result: "timeout goes with code" };
  if (input.timeout !== undefined && !(typeof input.timeout === "number" && input.timeout >= 0)) return { isError: true, result: "timeout is a number of seconds, 0 for no limit" };
  if (input.wait !== undefined || input.cancel !== undefined) {
    const n = Number(input.wait ?? input.cancel);
    const job = jobs.get(n);
    if (!job) return { isError: true, result: `no background script #${n}` };
    if (input.wait !== undefined) {
      // Where the turn's end brings the result, a wait holds the person's terminal no longer than the threshold did.
      const cap = interactive && o.backgroundAfter > 0 && !e.agentId ? o.backgroundAfter : undefined;
      const asked = typeof input.seconds === "number" && input.seconds >= 0 ? input.seconds : undefined;
      const seconds = cap === undefined ? asked ?? 300 : Math.min(asked ?? cap, cap);
      const waited = await waitJob($, job, seconds, cap === undefined ? undefined : { clamped: asked !== undefined && asked > cap }, signal);
      return waited ?? { isError: true, result: "interrupted" };
    }
    if (!(await cancelJob($, job, "cancelled"))) return { isError: true, result: `#${n} already ${word(job)}` };
    return { result: `#${n} cancelled; its result arrives as a message.` };
  }
  const at = await kernelFor($, e.agentId, o.subagents);
  let reset = "";
  if (input.reset) {
    // A reset restarts the kernel, so the scripts running in it go first, and say so.
    const gone = await cancelJobs($, "cancelled: the kernel was reset", at);
    reset = gone.length ? `kernel reset; cancelled ${gone.map(n => `#${n}`).join(", ")}` : "kernel reset";
    await post($, "/reset", {}, at).catch(() => {});
    await $.clock.sleep(200);
  }
  if (typeof input.code !== "string" || !input.code.trim()) return reset ? { result: reset } : { isError: true, result: "code, wait or cancel is required" };
  const run: Run = { cell: "", signal, timeout: (input.timeout as number | undefined) ?? o.scriptTimeout, pictures: o.showPictures ? [] : undefined };
  // A subagent's call never detaches: its turn can end before the script, and the result would reach the wrong session.
  if (o.backgroundAfter > 0 && !e.agentId) run.deadline = (await $.clock.now()) + o.backgroundAfter * 1000;
  // Counted from the call, not from its detach, since calls made side by side detach together. No await
  // between the check and the count. A cancelled script whose host call still runs counts until it unwinds.
  if (run.deadline !== undefined && unsettled >= MAX_JOBS) return { isError: true, result: `${MAX_JOBS} repl scripts are already running, the most at once: wait for one (repl({ wait: n })) or cancel one (repl({ cancel: n })) first` };
  const detached = new Promise<undefined>(r => (run.onDetach = () => r(undefined)));
  const script = runScript($, input.code, o.maxCalls, run, at);
  if (run.deadline !== undefined) {
    unsettled++;
    void script.then(() => unsettled--, () => unsettled--);
  }
  const ev = run.deadline === undefined ? await script : await Promise.race([script, detached]);
  if (!ev) return { result: receipt(addJob($, at, run, script).n, o.backgroundAfter, interactive) };
  return ev.status === "error" ? { isError: true, result: render(ev, run) } : answer(ev, run);
}

export const register: Register = (on, options) => {
  const bun = String(options.bun || "bun");
  const maxCalls = Number(options.maxCalls ?? 200);
  mode = String(options.mode || "auto");
  const subagents = options.subagents === "own" ? "own" : "shared";
  const backgroundAfter = afterSeconds(options.backgroundAfterSeconds);
  const scriptTimeout = seconds(options.scriptTimeoutSeconds);
  const showPictures = options.showPictures === true;
  directAccess = options.directAccess === true;

  session.bun = bun;

  on("session.start", async ($, e, next) => {
    await loadSession($, e.cwd);
    jobs.clear();
    jobSeq = 0;
    busy = false;
    interactive = e.isInteractive;
    if (!session.bunMissing) sock = startKernel($, "main");
    await $.tool.register({
      name: TOOL,
      description: DESCRIPTION,
      isDeferred: false, // behind ToolSearch the model reaches for Bash before it finds repl
      // No free-text field beside code (a title, a description): Claude Code reads every string the model
      // sends in a call, so a multi-word label like "check build" blocks every later Bash call that contains it.
      // One of code, wait and cancel per call.
      inputSchema: {
        type: "object",
        properties: {
          code: { type: "string", description: "JavaScript to run as one script" },
          reset: { type: "boolean", description: "Restart the kernel with empty state before running; cancels background scripts" },
          wait: { type: "number", description: "A background script's number: return its result when it ends, or after `seconds`" },
          seconds: { type: "number", description: interactive && backgroundAfter > 0 ? `How long \`wait\` waits, in seconds (default and most: ${backgroundAfter}). Keep it short: end your turn instead, and the result arrives as a message` : "How long `wait` waits, in seconds (default 300)" },
          cancel: { type: "number", description: "A background script's number: stop it" },
          timeout: { type: "number", description: `Stop the script once it has run this many seconds of its own time (time inside its tool calls not counted); 0 for no limit. Default: ${scriptTimeout ? `${scriptTimeout}` : "no limit"}` },
        },
      },
    });
    await $.command.register({ name: "repl", description: "code-mode REPL: `/repl vars`, `/repl reset`, `/repl jobs`, `/repl stop N`, or `/repl <code>` to run a script yourself", argumentHint: "vars | reset | jobs | stop N | <code>" });
    return next(e);
  });

  // With the option set, the model is offered none of the built-ins; $.tool.call still runs them for a script.
  if (mode === "exclusive") on("tool.offer", async ($, e, next) => (HIDDEN_WHEN_EXCLUSIVE.has(e.tool) ? { isOffered: false } : next(e)));

  // The Code Mode guide as the tool's description.
  on("tool.describe", { tool: TOOL_ID }, async ($, e, next) => {
    const r = await next(e);
    // A launcher that put the guide in the system prompt (bun guide.ts) sets this, so it isn't sent twice.
    if ((await $.env.get("CODE_MODE_GUIDE")) === "system") return { ...r, description: `${DESCRIPTION} How to use it: the Code Mode section of your system prompt.` };
    return { ...r, description: section((await isExclusive($)) ? "exclusive" : "preferred", subagents, backgroundAfter, scriptTimeout, showPictures, directAccess, !interactive) };
  });

  // repl answers at tool.call, ahead of the permission check, so it never asks; the engine reads only `result`
  // there. With showPictures on it answers at tool.run instead, once the call is allowed, since only an answer
  // there carries pictures to the model (`content`). The mode then decides on repl as on any tool, so the
  // mode's own ask (no rule, hook, plugin, setting or ceiling behind it) is answered with allow; any other
  // ask, and any deny, stands. The script's own tool calls are checked one by one either way.
  if (showPictures)
    on("tool.check", { tool: TOOL_ID }, async ($, e, next) => {
      const v = await next(e);
      const modes = v.decision === "ask" && [v.rule, v.hook, v.plugin, v.setting, v.ceiling].every(x => x === undefined);
      return modes ? { decision: "allow", reason: "code-mode: repl runs its tool calls through their own checks" } : v;
    });

  const o: ReplOptions = { maxCalls, subagents, backgroundAfter, scriptTimeout, showPictures };
  if (showPictures) on("tool.run", { tool: TOOL_ID }, ($, e, next) => repl($, e, next.signal, o));
  else on("tool.call", { tool: TOOL_ID }, ($, e, next) => repl($, e, next.signal, o));

  // A subagent hands its report back with the SubagentHandback tool; that report answers the
  // script's agent() call.
  // ponytail: matched by hand because SubagentHandback is missing from this build's typed tool list.
  on("tool.call", async ($, e, next) => {
    const call = (e.tool as string) === "SubagentHandback" && e.agentId ? agentCalls.get(e.agentId) : undefined;
    if (e.agentId && call) {
      agentCalls.delete(e.agentId);
      const message = (e as unknown as { message?: unknown }).message;
      const answer = agentAnswer(typeof message === "string" ? message : JSON.stringify(message), call.schema);
      await call.settle(answer.ok);
      await post($, "/answer", { callId: call.callId, ...answer }, call.at).catch(() => {});
      // The script is the recipient: answering the hand-back here keeps it out of the parent's
      // conversation, where each report would otherwise start a turn of its own.
      return { result: "Delivered to the repl script that started you." };
    }
    return next(e);
  });

  // A script's subagent runs in the background, so its end is also announced to the parent session,
  // which would spend a turn on each one. The script already has the answer: drop those notices.
  on("prompt.submit", async ($, e, next) => {
    const ids = e.origin.kind === "task-notification" || e.origin.kind === "peer" || e.origin.kind === "peer-send-message" ? noticeAgents(e.text) : [];
    if (ids.length && ids.every(id => scriptAgents.has(id))) return { drop: "code-mode: a script's subagent finished; the script has its answer" };
    return next(e);
  });

  on("turn.start", async ($, e, next) => {
    if (!e.agentId) busy = true;
    return next(e);
  });

  // A subagent that ended without handing back: its final text (if any) answers the call.
  on("turn.complete", async ($, e, next) => {
    // The main turn's end sends the background results that ended during it and no wait took.
    if (!e.agentId) {
      busy = false;
      for (const job of jobs.values()) deliver(job);
    }
    // With "own" subagents, the agent's kernel goes with its turn. The shared kernel has other users: it stops at session end.
    const own = subagents === "own" && e.agentId ? agentKernels.get(e.agentId) : undefined;
    if (e.agentId && own) {
      agentKernels.delete(e.agentId);
      await stopKernel($, own);
    }
    const call = e.agentId ? agentCalls.get(e.agentId) : undefined;
    if (e.agentId && call) {
      agentCalls.delete(e.agentId);
      const answer = e.reason === "answer" ? agentAnswer(e.answer, call.schema) : { ok: false, error: `subagent ended: ${e.reason}` };
      await call.settle(answer.ok);
      await post($, "/answer", { callId: call.callId, ...answer }, call.at).catch(() => {});
    }
    return next(e);
  });

  // The last user of the session's kernel is the main session, so its end stops every kernel left.
  on("session.end", async ($, e, next) => {
    // Background scripts go first, so none holds a kernel's stop open. Nothing is sent: the session is ending.
    const gone = await cancelJobs($, "cancelled: the session ended", undefined, true);
    if (gone.length) $.ui.log(`code-mode: the session ended, so background scripts ${gone.map(n => `#${n}`).join(", ")} were cancelled`, { to: "debug" });
    const left = [sock, ...agentKernels.values()];
    agentKernels.clear();
    for (const at of left) await stopKernel($, at);
    return next(e);
  });

  on("command.run", { command: "repl" }, async ($, e, next) => {
    const arg = e.args.trim();
    if (arg === "jobs") return { text: jobs.size ? [...jobs.values()].map(j => `#${j.n} ${word(j)}`).join("\n") : "no background scripts" };
    const stop = /^stop\s+#?(\d+)$/.exec(arg);
    if (stop) {
      const job = jobs.get(Number(stop[1]));
      if (!job) return { text: `no background script #${stop[1]}`, exitCode: 1 };
      if (!(await cancelJob($, job, "cancelled by /repl stop"))) return { text: `#${job.n} already ${word(job)}`, exitCode: 1 };
      return { text: `#${job.n} cancelled` };
    }
    const at = await kernelFor($, undefined, subagents);
    // A reset needs no answering kernel (a call's `reset: true` doesn't either): the supervisor starts the next one.
    if (arg === "reset") {
      const gone = await cancelJobs($, "cancelled: the kernel was reset", at);
      await post($, "/reset", {}, at).catch(() => {});
      return { text: gone.length ? `kernel reset; cancelled ${gone.map(n => `#${n}`).join(", ")}` : "kernel reset" };
    }
    if (!(await ready($, at))) return { text: notAnswering(at), exitCode: 1 };
    if (arg === "" || arg === "vars") {
      const res = await $.http.fetch("http://localhost/vars", { socketPath: at });
      const vars = (JSON.parse(res.text).vars as { name: string; type: string }[]).map(v => `${v.name}: ${v.type}`);
      return { text: vars.length ? vars.join("\n") : "no variables yet" };
    }
    const run: Run = { cell: "", signal: next.signal, timeout: scriptTimeout, pictures: showPictures ? [] : undefined };
    const ev = await runScript($, arg, maxCalls, run, at);
    return { text: render(ev, run, "here"), exitCode: ev.status === "error" ? 1 : 0 };
  });
};
