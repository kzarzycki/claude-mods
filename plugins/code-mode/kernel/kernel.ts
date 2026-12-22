// code-mode kernel: a long-lived Bun process that keeps a repl's JavaScript state between calls.
//
// It serves HTTP on a Unix socket because a mod can't hold a child's stdin open across calls.
// A script that needs the host (a Claude Code tool, a model, a subagent) does not reach Claude Code
// itself: it parks the call and hands it back to the mod as a `call` event; the mod runs it and
// answers with /resume. Every host call therefore goes through Claude Code's permissions and hooks.
//
//   POST /run     { code, cwd?, waitMs? }         -> Event & { cell }  (start a script; cell names it)
//   POST /resume  { callId, ok, value?, error?, cell?, waitMs? } -> Event (answer a call, then that script's next event)
//   POST /answer  { callId, ok, value?, error? }  -> { ok }  (answer a call without waiting)
//   POST /next    { cell, waitMs? }               -> Event   (that script's next event)
//   POST /sleep   { ms }                          -> { ok }  (answers after ms: a timer the mod's hook budget doesn't count)
//   POST /cancel  { cell }                        -> { ok }  (stop a script: its host calls reject from now on)
//   POST /reset                                   -> exits; the mod starts a fresh kernel
//   POST /stop                                    -> unlinks the socket and exits; the mod doesn't start another
//   GET  /health, GET /vars
//
// Several scripts may run at once, in one shared global scope: a subagent's script sees the
// variables its parent's script made, and the other way round. Each script is a cell with its own
// event queue; AsyncLocalStorage tells which cell a host call or a log line belongs to.
//
// /answer + /next let a call be answered out of band: the mod answers a subagent's call from the
// subagent's own turn.complete hook while the repl hook waits on /next, so every wait the repl
// hook does is inside $.http.fetch, which its hook budget doesn't count. An /answer wakes that /next with "wait".
//
// Event = { status: "call", callId, kind, payload }
//       | { status: "wait" }                     (nothing new for waitMs, at most WAIT_MS, or an /answer came in: ask /next again)
//       | { status: "done", output, value? }
//       | { status: "error", output, error }
//
// "wait" keeps each HTTP request short: a request open longer than about 30 s is cut by the host,
// so a script may run as long as it likes as long as the mod keeps asking.

import { AsyncLocalStorage } from "node:async_hooks";
import { existsSync, unlinkSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { constants, runInThisContext } from "node:vm";
import { join, resolve } from "node:path";

type Event =
  | { status: "call"; callId: string; kind: string; payload: unknown }
  | { status: "wait" }
  | { status: "done"; output: string; value?: string }
  | { status: "error"; output: string; error: string };

/** Each part of a result (a returned key, the log) is cut to PART characters, head and tail kept. */
const PART = 20_000;
const MAX_OUTPUT = 50_000;
const socket = process.argv[2];
const WAIT_MS = Number(process.argv[3] ?? 20_000);
/** A file whose existence means an earlier kernel of this session already ran a script. */
const marker = process.argv[4];
/** "direct" (the directAccess option): scripts may use files, processes and the network without Claude Code's tools. */
const direct = process.argv[5] === "direct";
if (!socket) throw new Error("usage: bun kernel.ts <socket path> [wait ms] [marker file] [direct]");

// ---- cells: one per running script, each an event queue the HTTP handlers pull from ----

class Cell {
  events: Event[] = [];
  waiter: ((e: Event) => void) | undefined;
  output: string[] = [];
  /** Set once the script ended or was cancelled: its host calls reject, later events are dropped. */
  ended = false;
  /** The script's last event (done or error) is queued; nothing after it is. */
  final = false;
  constructor(public id: string, public cwd: string) {}
  push(e: Event) {
    if (this.final) return;
    if (e.status === "done" || e.status === "error") this.final = true;
    if (this.waiter) this.waiter(e);
    else this.events.push(e);
  }
  /** The next event, or "wait" after ms. A wait unhooks its waiter in the same tick, so an event
   *  pushed after it stays queued for the following caller instead of resolving a promise nobody reads. */
  next(ms: number): Promise<Event> {
    const e = this.events.shift();
    if (e) return Promise.resolve(e);
    return new Promise(r => {
      const timer = setTimeout(() => {
        this.waiter = undefined;
        r({ status: "wait" });
      }, ms);
      this.waiter = ev => {
        clearTimeout(timer);
        this.waiter = undefined;
        r(ev);
      };
    });
  }
}

const cells = new Map<string, Cell>();
const current = new AsyncLocalStorage<Cell>();
const pending = new Map<string, { cell: Cell; resolve: (v: unknown) => void; reject: (e: Error) => void }>();
/** Calls a cell left unanswered when it ended: a late answer to one is dropped, not refused. */
const cancelled = new Set<string>();
let callSeq = 0, cellSeq = 0;
/** This kernel's generation, in every call and cell id: the supervisor restarts the kernel on the same
 *  socket, and a late answer meant for a script of the earlier kernel must not reach a new one. */
const GEN = `${process.pid.toString(36)}${Date.now().toString(36)}`;
const mine = (id: string) => id.startsWith(`${GEN}.`);

function host(kind: string, payload: unknown): Promise<any> {
  const c = current.getStore();
  if (!c) return Promise.reject(new Error("host calls are only available while a script runs"));
  if (c.ended) return Promise.reject(new Error("the script was stopped or has ended"));
  const callId = `${GEN}.c${++callSeq}`;
  return new Promise((res, rej) => {
    pending.set(callId, { cell: c, resolve: res, reject: rej });
    c.push({ status: "call", callId, kind, payload });
  });
}

/** End a cell: queued calls are dropped and pending ones rejected, so its last event comes next. */
function end(c: Cell, why: string) {
  c.ended = true;
  c.events = c.events.filter(e => e.status !== "call");
  for (const [id, p] of pending) {
    if (p.cell !== c) continue;
    pending.delete(id);
    cancelled.add(id);
    p.reject(new Error(why));
  }
}

function show(v: unknown): string {
  if (typeof v === "string") return v;
  if (v instanceof ShellOutput) return [v.output, v.note && `[note] ${v.note}`].filter(Boolean).join("\n");
  if (v instanceof Error) return v.stack ?? String(v);
  if (v === undefined) return "undefined";
  try {
    return JSON.stringify(v, null, 2) ?? String(v);
  } catch {
    return String(v);
  }
}

function write(line: string) {
  current.getStore()?.output.push(line);
}

// ---- the prelude: Code Mode's globals ($, file, edit, write, preview, tools, ...) plus agent(),
// completion() and judge(). Shell and file work goes through Claude Code's own tools (Bash, Read,
// Edit, Write) as host calls, so hooks see it and the person sees each call.

const g = globalThis as any;
const nativeConsole = { log: console.log, error: console.error, warn: console.warn, info: console.info };
/** Paths resolve from the cwd of the script's own /run (its session's or subagent's). */
const abs = (p: string) => resolve(current.getStore()?.cwd ?? process.cwd(), p);

/** self.log / log: a line delivered with the result. */
g.log = (...a: unknown[]) => write(a.map(show).join(" "));

/** console.*: a bounded ring kept out of the result; console.tail(n) reads it back. */
const RING = 1000;
const ring: string[] = [];
let ringDropped = 0;
const toRing = (...a: unknown[]) => {
  ring.push(a.map(show).join(" "));
  if (ring.length > RING) (ring.shift(), ringDropped++);
};
Object.assign(console, {
  log: toRing, info: toRing, debug: toRing, warn: toRing, error: toRing,
  tail: (n = 20) => ring.slice(-n).join("\n"),
  buffer: () => ring.join("\n"),
  dropped: () => ringDropped,
});

// A promise a script let go of (a call it never awaited) must not end the kernel and every
// variable in it, which is what Bun does with an unhandled rejection by default.
process.on("unhandledRejection", e => toRing(`unhandled rejection: ${show(e)}`));
process.on("uncaughtException", e => toRing(`uncaught exception: ${show(e)}`));

g.sleep = (ms: number) => new Promise(r => setTimeout(r, ms));

// ---- tools ----

/** A built-in resolves {error} on failure; an MCP tool throws. */
async function callTool(name: string, input: object = {}) {
  const r = await host("tool", { tool: name, args: input });
  if (!r?.isError) return r?.result ?? r?.text;
  if (name.startsWith("mcp__")) {
    const err: any = new Error(r.text ?? "MCP tool failed");
    err.name = "McpToolError";
    try { err.detail = JSON.parse(r.text); } catch {}
    throw err;
  }
  return { error: r.text ?? "tool failed" };
}
g.tools = new Proxy({}, {
  get: (_t, name: string) => {
    if (name === "then") return undefined; // so `await tools` doesn't hang
    if (name === "list") return async () => ((await host("tools", {})) as { name: string }[]).map(t => t.name);
    return (input: object) => callTool(name, input);
  },
});

/** First sentence, as Code Mode's `about`. */
const about = (d: string) => (d.match(/^[\s\S]*?[.!?](\s|$)/)?.[0] ?? d).trim().slice(0, 300);

g.searchTools = async (query: string, max = 10) => {
  const words = String(query ?? "").toLowerCase().split(/\W+/).filter(Boolean);
  if (!words.length) return { error: "searchTools needs a query" };
  const list = (await host("tools", {})) as { name: string; description: string }[];
  return list
    .map(t => {
      const name = t.name.toLowerCase(), desc = (t.description ?? "").toLowerCase();
      return { t, score: words.reduce((s, w) => s + (name.includes(w) ? 3 : 0) + (desc.includes(w) ? 1 : 0), 0) };
    })
    .filter(x => x.score > 0)
    .sort((a, b) => b.score - a.score)
    .slice(0, max)
    // ponytail: no input types, since Claude Code gives mods no tool schemas. Upgrade path: read
    // them from the types the engine lays in .claude-plugin/types when it loads the mod.
    .map(({ t }) => ({ name: t.name, about: about(t.description ?? ""), input: "unknown: see describeTool(name)" }));
};
g.describeTool = async (name: string) => {
  const t = ((await host("tools", {})) as { name: string; description: string }[]).find(x => x.name === name);
  return t ? { name: t.name, description: t.description } : { error: `describeTool: no tool named ${name}` };
};

// ---- the shell: $ runs each command as one Bash tool call ----

const quote = (s: string) => `'${s.replace(/'/g, `'\\''`)}'`;
function word(v: unknown): string {
  if (Array.isArray(v)) return v.map(word).join(" ");
  if (v && typeof v === "object" && "raw" in v) return String((v as { raw: unknown }).raw);
  return quote(String(v));
}
/** An exit 1 from these commands is their answer (no match, files differ), not a failure. */
const ANSWERS_WITH_1 = /(?:^|[|;&]\s*)(?:grep|egrep|fgrep|rg|find|diff|test|\[|git\s+diff|git\s+grep)\b[^|;&]*$/;

class ShellOutput {
  stderr = "";
  truncated = false;
  whole = true;
  /** set when Claude Code moved the command to a background task at its timeout: it runs on, its output streaming to outputPath */
  running?: { taskId: string; outputPath: string };
  constructor(public stdout: string, public exitCode: number | null, public error?: string, public note?: string) {}
  text() { return this.stdout; }
  lines() { const s = this.stdout.replace(/\n$/, ""); return s ? s.split("\n") : []; }
  json() { return JSON.parse(this.stdout); }
  get output() {
    const running = this.running && `[running in the background as ${this.running.taskId}; its output streams to ${this.running.outputPath}]`;
    return [this.stdout, this.error && `[error] ${this.error}`, this.exitCode ? `[exit ${this.exitCode}]` : "", running].filter(Boolean).join("\n");
  }
  toJSON() { return { exitCode: this.exitCode, output: this.output, ...(this.note ? { note: this.note } : {}), ...(this.running ? { running: this.running } : {}) }; }
}
class ShellError extends Error {
  stdout: string; stderr = ""; exitCode: number | null; truncated = false;
  constructor(out: ShellOutput) {
    super(`ShellError: exit ${out.exitCode}:\n${out.output.slice(-4000)}`);
    this.name = "ShellError";
    this.stdout = out.stdout;
    this.exitCode = out.exitCode;
  }
}

async function runShell(cmd: string, o: { throws: boolean; timeout?: number; cwd?: string; env?: Record<string, string> }) {
  const env = Object.entries(o.env ?? {}).map(([k, v]) => `export ${k}=${quote(v)}; `).join("");
  const dir = `cd ${quote(abs(o.cwd ?? "."))} && `;
  const command = `(${env}${dir}${cmd}\n)`;
  const r = await host("tool", { tool: "Bash", args: { command, description: cmd.trim().split("\n")[0]!.slice(0, 80), ...(o.timeout ? { timeout: o.timeout } : {}) } });
  let out: ShellOutput;
  const taskId = r?.result?.backgroundTaskId, outputPath = r?.result?.backgroundOutputPath;
  if (!r?.isError && typeof taskId === "string" && taskId && typeof outputPath === "string" && outputPath) {
    // At its timeout Claude Code moved the command to a background task, which runs on: no exit code yet.
    // An answer without both a task id and a path reads as before, so a partial one never claims a task.
    out = new ShellOutput(String(r.result.stdout ?? ""), null);
    out.running = { taskId, outputPath };
    return out;
  }
  if (!r?.isError) {
    // Claude Code saves a large Bash output to a file and may leave stdout empty: read the saved
    // file's first page, and say the output was cut. An empty stdout falls back to the result text.
    const saved = r?.result?.persistedOutputPath;
    // Bash's own status for a silent success is not output.
    let text = String(r?.result?.stdout || r?.text || "");
    if (text === "(Bash completed with no output)") text = "";
    let note: string | undefined;
    let whole = true;
    if (typeof saved === "string" && saved) {
      whole = false;
      note = `output was too large and Claude Code saved it to ${saved}`;
      try {
        let f, limit = READ_PAGE;
        for (;;) { // a page Read refuses as too large is asked for again with half the lines
          try { f = await readLines(saved, 1, limit); break; } catch (err) { if (limit === 1 || !/exceeds|too large|maximum/i.test(String(err))) throw err; limit = Math.ceil(limit / 2); }
        }
        text = f.content;
        whole = f.numLines >= f.totalLines;
        note += whole ? "; it was read whole" : `; this is its first ${f.numLines} of ${f.totalLines} lines (read the rest with file(path).slice(offset, limit))`;
      } catch { note += "; it could not be read back, so this is only the preview Claude Code gave"; }
    }
    out = new ShellOutput(text, 0, undefined, note);
    out.truncated = !!note;
    out.whole = whole;
  }
  else {
    const m = /^Exit code (\d+)\n?([\s\S]*)$/.exec(String(r.text ?? ""));
    out = m ? new ShellOutput(m[2]!, Number(m[1])) : new ShellOutput("", null, String(r.text ?? "Bash failed"));
  }
  if (out.exitCode === 1 && ANSWERS_WITH_1.test(cmd.trim())) out.note = "exit 1 is this command's answer (no match, files differ, a false test), not a failure";
  else if (o.throws && out.exitCode !== 0) throw new ShellError(out);
  return out;
}

function $(strings: TemplateStringsArray | string, ...values: unknown[]) {
  const cmd = typeof strings === "string"
    ? strings
    : strings.raw.map(s => s.replace(/\\(`|\$\{)/g, "$1")).reduce((acc, s, i) => acc + word(values[i - 1]) + s);
  const o: { throws: boolean; timeout?: number; cwd?: string; env?: Record<string, string> } = { throws: true };
  if (typeof strings === "string" && typeof values[0] === "number") o.timeout = values[0];
  let run: Promise<ShellOutput> | undefined;
  const exec = () => (run ??= runShell(cmd, o));
  // Like Bun.$, it starts on the next tick, so modifiers chained right after $ still apply.
  queueMicrotask(() => void exec().catch(() => {}));
  const p: any = {
    nothrow: () => ((o.throws = false), p),
    throws: (on: boolean) => ((o.throws = on), p),
    quiet: () => p,
    timeout: (ms: number) => ((o.timeout = ms), p),
    cwd: (d: string) => ((o.cwd = d), p),
    env: (v: Record<string, string>) => ((o.env = v), p),
    text: () => exec().then(r => r.stdout),
    lines: () => exec().then(r => r.lines()),
    json: () => exec().then(r => r.json()),
    then: (a?: any, b?: any) => exec().then(a, b),
    catch: (b?: any) => exec().catch(b),
    finally: (f?: any) => exec().finally(f),
  };
  return p;
}
$.escape = quote;
$.ShellError = ShellError;
g.$ = $;

// ---- files: Read, Edit and Write tool calls ----

const READ_PAGE = 2000;
async function readLines(path: string, offset: number, limit: number) {
  const r = await host("tool", { tool: "Read", args: { file_path: abs(path), offset, limit } });
  if (r?.isError) throw new Error(`file(${path}): ${r.text}`);
  const f = r?.result?.file;
  if (typeof f?.content !== "string") throw new Error(`file(${path}): not a text file`);
  return f as { content: string; numLines: number; startLine: number; totalLines: number };
}
/** The whole file, page by page through Read, so Read's hooks see every read. A page Read refuses as
 *  too large is asked for again with half the lines; a single line too large is an error. */
async function readAll(path: string) {
  const parts: string[] = [];
  let next = 1, total = Infinity, limit = READ_PAGE;
  while (next <= total) {
    let f;
    try {
      f = await readLines(path, next, limit);
    } catch (err) {
      if (limit === 1 || !/exceeds|too large|maximum/i.test(String(err))) throw err;
      limit = Math.ceil(limit / 2);
      continue;
    }
    parts.push(f.content);
    total = f.totalLines;
    if (!f.numLines) break;
    next = f.startLine + f.numLines;
  }
  return parts.join("\n");
}
g.file = (path: string) => ({
  name: abs(path),
  text: () => readAll(path),
  json: async () => JSON.parse(await readAll(path)),
  lines: async () => (await readAll(path)).split("\n"),
  exists: async () => {
    const out = await runShell(`test -e ${quote(abs(path))}`, { throws: false });
    if (out.exitCode === 0 || out.exitCode === 1) return out.exitCode === 0;
    throw new Error(`file(${path}).exists(): ${out.output}`);
  },
  slice: async (offset = 1, limit = READ_PAGE) => (await readLines(path, offset, limit)).content,
});
g.write = async (path: string, content: string) => {
  const r = await host("tool", { tool: "Write", args: { file_path: abs(path), content } });
  if (r?.isError) throw new Error(`write(${path}): ${r.text}`);
  return Buffer.byteLength(content);
};
const count = (s: string, sub: string) => (sub ? s.split(sub).length - 1 : 0);
g.edit = async (path: string, a: string | [string, string][], b?: string | { all?: boolean; soft?: boolean }, c?: { all?: boolean; soft?: boolean }) => {
  const edits: [string, string][] = Array.isArray(a) ? a : [[a, String(b)]];
  const opts = (Array.isArray(a) ? b : c) as { all?: boolean; soft?: boolean } | undefined ?? {};
  const fail = (error: string) => {
    if (opts.soft) return { ok: false, replacements: 0, error };
    throw new Error(error);
  };
  // Check every anchor, in order, against the text as the edits before it leave it.
  let text = await readAll(path), replacements = 0;
  for (const [old, next] of edits) {
    const n = count(text, old);
    if (n === 0) return fail(`edit(${path}): not found: ${old.slice(0, 200)}`);
    if (n > 1 && !opts.all) return fail(`edit(${path}): ${n} matches and an edit must match exactly once. Pass {all: true} to replace every match, or give more surrounding text so the match is unique: ${old.slice(0, 200)}`);
    text = opts.all ? text.split(old).join(next) : text.replace(old, () => next);
    replacements += opts.all ? n : 1;
  }
  for (const [old, next] of edits) {
    const r = await host("tool", { tool: "Edit", args: { file_path: abs(path), old_string: old, new_string: next, replace_all: opts.all === true } });
    if (r?.isError) return fail(`edit(${path}): ${r.text}`);
  }
  return { ok: true, replacements };
};

g.preview = (v: unknown, n = 200) => {
  const s = show(v);
  const size = v instanceof ShellOutput ? `[${s.length} chars of output] ` : "";
  return size + (s.length > n ? `${s.slice(0, n)}… [${s.length - n} more chars]` : s);
};

// ---- models, subagents, decisions (beyond Code Mode) ----

g.completion = (prompt: string, opts: object = {}) => host("complete", { prompt, ...opts });
g.agent = (prompt: string, opts: object = {}) => host("agent", { prompt, ...opts });
g.judge = (question: object, state: unknown) => host("judge", { question, state });

// ---- direct access, refused ----
// What a script does through the globals above, Claude Code checks and shows; what it does with Bun's or
// Node's own file, process and network calls, it can't. So those fail, naming the global to use, unless
// the directAccess option is on.
// ponytail: stops the habit, not code written to get around it (globalThis.Bun, process.getBuiltinModule),
// nor a library or local file that loads node:fs itself: Bun has no working hook for a built-in module.
// Upgrade path: an operating system sandbox around the kernel.

const FILES = "file(path) to read, write and edit to change", PROCESSES = "$`…`", NETWORK = "tools.WebFetch, or curl in $`…`";
const byName = (groups: [use: string, names: string][]) => new Map(groups.flatMap(([use, names]) => names.split(" ").map(n => [n, use] as const)));
const MODULES = byName([
  [FILES, "fs fs/promises sqlite bun:sqlite"],
  [PROCESSES, "child_process cluster worker_threads inspector inspector/promises bun:ffi"],
  [NETWORK, "net tls dgram dns dns/promises http https http2 undici ws"],
  ["require, which every script has", "module"],
  [`${PROCESSES} for commands, file(path) and write for files, ${NETWORK} for the network, and the global Bun for the rest`, "bun"],
]);
const BUN = byName([
  [FILES, "file write mmap build Archive Image FileSystemRouter openInEditor"],
  [PROCESSES, "$ spawn spawnSync Terminal WebView cron FFI secrets"],
  [NETWORK, "fetch connect listen serve udpSocket dns sql SQL postgres redis RedisClient s3 S3Client"],
]);
function refusal(what: string, use: string): Error {
  const e = new Error(`${what} is off in scripts, since Claude Code can't check or show what it does. Use ${use}.`);
  e.stack = e.message; // the stack would only name this kernel's own code
  return e;
}

function refuseModule(id: unknown): void {
  const use = direct ? undefined : MODULES.get(String(id).replace(/^node:/, ""));
  if (use) throw refusal(String(id), use);
}

/** Scripts are not modules, so require() is given them, resolving from the working directory. */
function requireFrom(cwd: string) {
  const load = createRequire(join(cwd, "noop.js"));
  return new Proxy(load, { apply: (_, __, [id]) => (refuseModule(id), load(id)) });
}
g.require = requireFrom(process.cwd()); // re-rooted at each script's cwd

if (!direct) {
  // Bun's own object can't be changed or replaced, so the compiler points a script's `Bun` here.
  g.__Bun = new Proxy(Bun, {
    get(bun, name) {
      const use = BUN.get(String(name));
      if (use) throw refusal(`Bun.${String(name)}`, use);
      return Reflect.get(bun, name);
    },
  });
  for (const [name, use] of [["fetch", NETWORK], ["WebSocket", NETWORK], ["Worker", PROCESSES]] as const)
    g[name] = function () { throw refusal(name, use); };
}

const builtins = new Set(Object.keys(g));

// ---- compiling a script ----
// Bun's REPL transform parses the script: its last expression's value comes back as { value }, and
// its top-level declarations and static imports become globals, so the next script has them.

const parser = { loader: "js", ...(!direct && { define: { Bun: "__Bun" } }) } as const;
const replMode = new Bun.Transpiler({ ...parser, replMode: true } as any), printer = new Bun.Transpiler({ ...parser, deadCodeElimination: false });
// A Bun before 1.3.7 ignores replMode, and every script would answer nothing; one before 1.3.10 breaks static imports.
const canCompile = /await import\("x"\)[\s\S]*value: 1\b/.test(replMode.transformSync('import "x";1'));

/** In the names that stand in for a script's text while Bun works on it. Random, so no script contains
 *  it, and putting the text back changes nothing else, strings included. */
const MARK = `__repl_${crypto.randomUUID().replaceAll("-", "")}`;
const BARE = `throw ${MARK}_bare`, WITH = `throw ${MARK}_with =`, OUT = `${MARK}_out`;
/** The transform refuses a top-level `return` beside a top-level `await`, and leaves one without `await`
 *  looking like its own answer, so each `return` goes through it as a `throw` and comes back after. The
 *  parser says how many it refuses but not where, so a `return` is one of them when the parser refuses one
 *  fewer without it; one in a string, a comment or a function changes nothing and stays. */
function hideReturns(code: string): string {
  let left = refusals(`await 0;${code}`).length;
  for (const { index } of [...code.matchAll(/\breturn\b/g)].reverse()) {
    const put = (word: string) => code.slice(0, index) + word + code.slice(index + 6);
    const parses = (word: string) => {
      const refused = refusals(`await 0;${put(word)}`);
      return refused.length === left - 1 && refused.every(topReturn);
    };
    // A bare `throw` needs its value on its own line, as a `return` that has one does. One without a value
    // gets a `;`, so the next line doesn't join it, except before an `else`, where its own is enough.
    const word = parses("throw") ? WITH : [`${BARE};`, BARE].find(parses);
    if (word) [code, left] = [put(word), left - 1];
  }
  return code;
}
const REAL = `${MARK}_require`;
const requires = new Bun.Transpiler({ loader: "js", deadCodeElimination: false, define: { require: REAL } });
/** The modules a script names. The scan also reports calls of a script's own `require` (a parameter, a function),
 *  so for those it reads the script printed with them under another name: only the real one is renamed by `define`.
 *  Imports are read as written, since printing joins `'node:' + 'fs'`, which is refused when it runs. */
const modulesIn = (source: string) => {
  const printed = requires.transformSync(source).replace(/\brequire\b/g, `${MARK}_own`).replaceAll(REAL, "require");
  return [
    ...printer.scanImports(source).filter(i => i.kind !== "require-call"),
    ...printer.scanImports(printed).filter(i => i.kind === "require-call"),
  ].map(i => i.path);
};
const showReturns = (js: string) => js.replaceAll(BARE, "return").replaceAll(WITH, "return");

const parseErrors = (err: any): any[] => err?.errors ?? [err];
const topReturn = (e: any) => /^Top-level return/.test(e?.message);
/** What the parser refuses in this code; a top-level `return` shows only beside an `await`. */
function refusals(code: string): any[] {
  try {
    printer.transformSync(code);
    return [];
  } catch (err) {
    return parseErrors(err);
  }
}

const AsyncFunction = Object.getPrototypeOf(async () => {}).constructor;

/** Without semicolons, a last expression that starts a line with [ or ( reads as an index into, or a call
 *  of, the line above (`const r = await f()⏎[r.a, r.b]`). No script means that, so it gets its `;`, unless
 *  the lines above don't stand on their own (`const xs =⏎[1, 2]`). */
function splitTail(code: string): string {
  for (const { index } of [...code.matchAll(/^[ \t]*[[(]/gm)].reverse()) {
    try {
      new AsyncFunction(`return (${printer.transformSync(code.slice(index)).trimEnd().replace(/;$/, "")}\n)`);
    } catch {
      continue; // not an expression from this line on
    }
    if (refusals(code.slice(0, index)).every(topReturn)) return `${code.slice(0, index)};${code.slice(index)}`;
  }
  return code;
}

function transform(code: string): { js: string; source: string } {
  if (!canCompile) throw new Error(`code-mode needs Bun 1.3.10 or newer to run scripts; this is ${Bun.version}`);
  if (/\breturn\b/.test(code) && refusals(`await 0;${code}`).some(topReturn)) {
    try {
      const source = hideReturns(code);
      return { js: replMode.transformSync(source), source };
    } catch {
      // the script's own errors, below
    }
  }
  try {
    return { js: replMode.transformSync(code), source: code };
  } catch (err) {
    const e = parseErrors(err).find(e => !topReturn(e)) ?? parseErrors(err)[0];
    throw new SyntaxError(e?.position ? `${e.message} (line ${e.position.line}: ${cut(e.position.lineText.trim(), 200)})` : String(e?.message ?? e));
  }
}

/** What the transform ends a script that has a value with, around the value. */
const ANSWER = "\n  return {\n    __proto__: null,\n    value: ", END = "\n  };\n})();";
const squash = (s: string) => s.replace(/\s/g, "");

/** Whether a script's value is only what its last declaration or import bound: `const big = await …`
 *  keeps a result out of the conversation, so it answers nothing. `printed` is the script without the
 *  REPL transform, where a declaration still has its keyword. */
function declares(value: string, printed: string): boolean {
  const v = squash(value), all = squash(printed);
  return all.endsWith(`${v};`) ? /(?:const|let|var|,)$/.test(all.slice(0, -v.length - 1)) : /^(?:[\w$]+=|\(?awaitimport\()/.test(v);
}

/** Compile a cell; a trailing expression becomes its value, like a notebook. */
function compile(code: string, cwd: string): () => Promise<unknown> {
  const { js, source } = transform(splitTail(code));
  const printed = printer.transformSync(source);
  const at = js.trimEnd().endsWith(END) ? js.lastIndexOf(ANSWER) : -1;
  const value = at < 0 ? undefined : js.slice(at + ANSWER.length, js.lastIndexOf(END));
  const silent = value !== undefined && declares(value, printed);
  // The transform turns `let x;` into a bare `var x;`, which would keep an earlier script's x.
  // ponytail: reads single-line `let` statements only; `let a = {⏎…⏎}, x;` keeps the old x.
  const hoisted = [...js.matchAll(/^var ([\p{ID_Continue}$, ]+);$/gmu)].flatMap(m => m[1]!.split(", "));
  const lets = [...printed.matchAll(/^let .*;$/gm)].map(m => m[0]).join("\n");
  const fresh = hoisted.filter(n => new RegExp(`(?:^let |, )${n.replaceAll("$", "\\$")}[,;]`, "m").test(lets) && refusals(`${source}\nvar ${n};`).length > 0);
  // The value comes back under a name no script has, so it can't be mistaken for an object a `return` gave.
  // `require` is a parameter of the script's function, so its callbacks and late calls keep it when another script starts.
  const body = showReturns(value === undefined ? js : js.slice(0, at) + ANSWER.replace("value", OUT) + value + END)
    .replace(/^(\((?:async )?\()\) => \{$/m, "$1require) => {");
  // Before the script starts, so nothing is left half done.
  modulesIn(source).forEach(refuseModule);
  return async () => {
    for (const n of fresh) g[n] = undefined;
    // Run as a file in the script's folder, which is where its relative imports resolve from. The code is a
    // function that it calls on its last line; called from here, an error's stack starts with the error.
    const file = { filename: join(cwd, "repl.js"), importModuleDynamically: constants.USE_MAIN_CONTEXT_DEFAULT_LOADER as any };
    if (!direct) {
      // A name the script computed is known only now.
      const load = runInThisContext("(id, how) => import(id, how)", { ...file });
      file.importModuleDynamically = async (id: string, _script: unknown, how = {}) => (refuseModule(id), load(id, { with: how }));
    }
    const run = runInThisContext(body.replace(/\(\);\s*$/, ""), file);
    const out = await (typeof run === "function" ? run(g.require) : run);
    return value !== undefined && out !== null && typeof out === "object" && Object.hasOwn(out, OUT) ? (silent ? undefined : out[OUT]) : out;
  };
}

/** Keep the head and the tail, mark where the middle went. */
function cut(s: string, n = MAX_OUTPUT): string {
  if (s.length <= n) return s;
  return `${s.slice(0, n / 2)}\n… [${s.length - n} characters cut from the middle] …\n${s.slice(-n / 2)}`;
}

const thenable = (v: unknown): v is PromiseLike<unknown> => !!v && typeof (v as any).then === "function";
const plain = (v: unknown): v is Record<string, unknown> => !!v && Object.getPrototypeOf(v) === Object.prototype;

/** A returned object's promise values are awaited for it; a rejected one shows as its error. */
async function settle(v: unknown): Promise<unknown> {
  if (!plain(v)) return v;
  const entries = await Promise.all(Object.entries(v).map(async ([k, x]) =>
    [k, thenable(x) ? await Promise.resolve(x).catch((e: Error) => `Error: ${e?.message ?? e}`) : x] as const));
  return Object.fromEntries(entries);
}

/** Each key on its own, cut to PART: one long output doesn't push the others out. */
function render(v: unknown): string {
  if (!plain(v)) return cut(show(v), PART);
  return Object.entries(v).map(([k, x]) => {
    const s = cut(show(x), PART);
    return s.includes("\n") ? `${k}:\n${s}` : `${k}: ${s}`;
  }).join("\n");
}

/** Said once, in the first script a kernel runs, when an earlier kernel of the session ran scripts. */
const RESTARTED = "[repl] This kernel started fresh since your last script (the mod reloaded, the kernel was reset, or it crashed): variables from earlier scripts are gone.";
let ranHere = false;

function start(code: string, cwd: string): Cell {
  const c = new Cell(`${GEN}.k${++cellSeq}`, cwd);
  cells.set(c.id, c);
  if (marker && !ranHere) {
    if (existsSync(marker)) c.output.push(RESTARTED);
    try { writeFileSync(marker, ""); } catch {}
  }
  ranHere = true;
  // ponytail: the process cwd is shared, so a script's own fs calls with relative paths follow the
  // latest /run's cwd; the globals (file, $, edit, write) use the script's own. The guide tells the
  // model to pass absolute paths to raw Bun/Node calls. Upgrade path: warn on overlap, or route
  // scripts to one kernel per cwd (not built; "own" subagents isolates per subagent, not per folder).
  process.chdir(cwd);
  g.require = requireFrom(cwd);
  current.run(c, async () => {
    try {
      const value = await settle(await compile(code, cwd)());
      const ev: Event = { status: "done", output: cut(c.output.join("\n"), PART) };
      if (value !== undefined) ev.value = cut(render(value));
      c.push(ev);
    } catch (err) {
      c.push({ status: "error", output: cut(c.output.join("\n"), PART), error: show(err) });
    } finally {
      // Calls still queued can't be answered and must not run now: drop them, so the cell's end is
      // the next event the mod sees. One already handed out is answered later; see /resume.
      end(c, "the script ended");
    }
  });
  return c;
}

// ---- HTTP over the Unix socket ----

const json = (v: unknown, status = 200) => Response.json(v, { status });
const missing = (what: string) => json({ status: "error", output: "", error: `no running script ${what}` }, 404);

/** How long a request waits for an event: the waitMs asked for (the mod's background threshold may be
 *  nearer than WAIT_MS), never longer than WAIT_MS. */
const waitFor = (ms: unknown) => (typeof ms === "number" && ms >= 0 ? Math.min(ms, WAIT_MS) : WAIT_MS);

async function nextOf(c: Cell, waitMs?: unknown): Promise<Response> {
  const ev = await c.next(waitFor(waitMs));
  if (ev.status === "done" || ev.status === "error") cells.delete(c.id);
  return json({ ...ev, cell: c.id });
}

if (existsSync(socket)) unlinkSync(socket);
Bun.serve({
  unix: socket,
  idleTimeout: 0, // a script may wait minutes on a subagent
  async fetch(req) {
    const url = new URL(req.url);
    if (req.method === "GET" && url.pathname === "/health") return json({ ok: true, pid: process.pid, running: cells.size });
    if (req.method === "GET" && url.pathname === "/vars") {
      const vars = Object.keys(g).filter(k => !builtins.has(k) && !k.startsWith("__")).map(k => ({ name: k, type: typeof g[k] }));
      return json({ vars });
    }
    // Unlike /reset, the mod doesn't start a kernel again after this: it unlinks the socket and exits.
    if (req.method === "POST" && url.pathname === "/stop") {
      setTimeout(() => cleanup(), 10);
      return json({ ok: true });
    }
    if (req.method === "POST" && url.pathname === "/reset") {
      setTimeout(() => process.exit(0), 10);
      return json({ ok: true });
    }
    if (req.method === "POST" && url.pathname === "/run") {
      const { code, cwd, waitMs } = (await req.json()) as { code: string; cwd?: string; waitMs?: number };
      return nextOf(start(code, cwd ?? process.cwd()), waitMs);
    }
    if (req.method === "POST" && (url.pathname === "/resume" || url.pathname === "/answer")) {
      const { callId, ok, value, error, cell, waitMs } = (await req.json()) as { callId: string; ok: boolean; value?: unknown; error?: string; cell?: string; waitMs?: number };
      // An answer to a call of an earlier kernel: /answer drops it, /resume says its script is gone.
      if (!mine(String(callId))) {
        if (url.pathname === "/answer") return json({ ok: true, dropped: "from an earlier kernel" });
        return missing(String(cell));
      }
      const p = pending.get(callId);
      if (!p && cancelled.delete(callId)) {
        if (url.pathname === "/answer") return json({ ok: true });
        const c = cells.get(cell ?? "");
        return c ? nextOf(c, waitMs) : missing(String(cell));
      }
      if (!p) return json({ status: "error", output: "", error: `no pending call ${callId}` }, 404);
      pending.delete(callId);
      ok ? p.resolve(value) : p.reject(new Error(error ?? "host call failed"));
      // The mod's /next for this script was sized while the call ran (a timed script's clock stops
      // then), so it is woken to be asked again with a wait sized now; queued if none is waiting yet.
      if (url.pathname === "/answer") return p.cell.push({ status: "wait" }), json({ ok: true });
      // Let the script run on the answer until it blocks again (a rejection may end it), so a call it
      // queued before that is not handed out to run after the script is gone.
      await new Promise(r => setImmediate(r));
      return nextOf(p.cell, waitMs);
    }
    if (req.method === "POST" && url.pathname === "/next") {
      const { cell, waitMs } = (await req.json().catch(() => ({}))) as { cell?: string; waitMs?: number };
      const c = cells.get(cell ?? "") ?? (cell === undefined && cells.size === 1 ? [...cells.values()][0] : undefined);
      return c ? nextOf(c, waitMs) : missing(String(cell));
    }
    if (req.method === "POST" && url.pathname === "/sleep") {
      const { ms } = (await req.json().catch(() => ({}))) as { ms?: number };
      await Bun.sleep(Math.max(0, Number(ms) || 0));
      return json({ ok: true });
    }
    if (req.method === "POST" && url.pathname === "/cancel") {
      // ponytail: JavaScript can't be stopped from outside, so a cancelled script runs on until its
      // next host call, which rejects; a synchronous endless loop still needs /reset.
      const { cell, why } = (await req.json()) as { cell: string; why?: string };
      const c = cells.get(cell);
      if (c) {
        end(c, why ?? "interrupted");
        c.push({ status: "error", output: cut(c.output.join("\n"), PART), error: why ?? "interrupted" });
        cells.delete(c.id);
      }
      return json({ ok: true });
    }
    return json({ error: "not found" }, 404);
  },
});

const cleanup = () => {
  try {
    unlinkSync(socket);
  } catch {}
  process.exit(0);
};
process.on("SIGTERM", cleanup);
process.on("SIGINT", cleanup);
// The mod kills us when its module unloads. If Claude Code itself dies we get re-parented; leave too.
const parent = process.ppid;
setInterval(() => process.ppid !== parent && cleanup(), 5_000).unref();
nativeConsole.log(JSON.stringify({ ready: true, socket, pid: process.pid }));
