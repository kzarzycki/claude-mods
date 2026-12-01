// A timed script's subagents, run by register() against the real kernel (kernel/kernel.ts), with the
// real clock: `bun plugins/code-mode/tests/timeout.check.ts`. A subagent's running time is the host's,
// not the script's, so its script's clock stops while one runs and starts again once the last hands
// back; the kernel's wait after a hand-back must end when the limit is due, not after its full 20 s.
import { register } from "../hooks/register";

// Bun runs this; the mod's tsconfig carries only Claude Code's types, so name the globals used here.
declare const console: { log(...args: unknown[]): void }, process: { exit(code: number): never; cwd(): string; pid: number };
declare function setTimeout(fn: (value?: unknown) => void, ms?: number): unknown;
declare function fetch(url: string, init?: object): Promise<{ ok: boolean; status: number; text(): Promise<string> }>;
declare const Bun: any;

const hooks = new Map<string, Function>();
register(((name: string, match: object | Function, handler?: Function) => {
  if (typeof match !== "function" && handler && name === "tool.call") hooks.set("repl", handler);
  else if (typeof match === "function") hooks.set(name, match);
}) as never, { backgroundAfterSeconds: 0 } as never);

const sleep = (ms: number) => new Promise(r => setTimeout(r, ms));
const pass = (e: unknown) => e;
/** How each next agent() call ends: after `ms`, by SubagentHandback or by its turn's end. */
let backs: { ms: number; by?: "turn" }[] = [];
/** How long each clock read takes: a late one shows whether a hand-back's clock change lands before its answer. */
let lag = 0;
/** How long a Bash call runs. */
let bashMs = 0;
const root = `${import.meta.dir}/..`;
const engine = {
  plugin: { root },
  session: { id: async () => `timeout-check-${process.pid}`, cwd: async () => process.cwd() },
  clock: { now: async () => (lag && (await sleep(lag)), Date.now()), sleep },
  ui: { log: () => {} },
  tool: { register: async () => ({}), list: async () => [], call: async () => (await sleep(bashMs), { result: { stdout: "" }, text: "" }) },
  command: { register: async () => ({}) },
  process: {
    spawn: ({ argv, cwd }: { argv: string[]; cwd?: string }) => {
      const p = Bun.spawn(argv, { cwd: cwd ?? process.cwd(), stdout: "pipe", stderr: "inherit" });
      const out = (async function* () {
        const reader = p.stdout.getReader();
        for (const dec = new TextDecoder(); ;) {
          const { done, value } = await reader.read();
          if (done) break;
          yield { text: dec.decode(value) };
        }
      })() as any;
      out.result = p.exited.then((code: number) => ({ code, signal: null }));
      return out;
    },
  },
  http: {
    fetch: async (url: string, init: { method?: string; socketPath?: string; body?: string; headers?: object } = {}) => {
      const res = await fetch(url, { method: init.method ?? "GET", body: init.body, headers: init.headers, unix: init.socketPath });
      return { ok: res.ok, status: res.status, text: await res.text() };
    },
  },
  agent: {
    spawn: async () => {
      const agentId = `sub-${Math.random().toString(36).slice(2, 8)}`;
      const back = backs.shift() ?? { ms: 0 };
      setTimeout(() => void (back.by === "turn"
        ? hooks.get("turn.complete")!(engine, { agentId, reason: "answer", answer: "ok" }, pass)
        : hooks.get("tool.call")!(engine, { tool: "SubagentHandback", agentId, message: "ok" }, pass)), back.ms);
      return { agentId };
    },
  },
};

const overTime = (s: number) => `Error: the script ran longer than ${s} s (time in tool calls not counted)`;
let failed = 0;
/** Run `code` with `timeout`; the case fails past `capMs`, since a missed wake waits out the kernel's 20 s. */
async function check(name: string, code: string, timeout: number, want: (r: string, ms: number) => boolean, capMs = 3000) {
  const t = Date.now();
  const r = await Promise.race([
    hooks.get("repl")!(engine, { code, timeout }, { signal: new AbortController().signal }),
    sleep(capMs).then(() => ({ result: `still running after ${capMs} ms` })),
  ]) as { result: string };
  const ms = Date.now() - t, ok = want(String(r.result), ms);
  if (!ok) failed++;
  console.log(`${ok ? "ok  " : "FAIL"} ${name}${ok ? "" : ` (${JSON.stringify({ ms, result: r.result })})`}`);
  backs = [], lag = 0, bashMs = 0;
}

try {
  await hooks.get("session.start")!(engine, { cwd: process.cwd() }, pass);

  backs = [{ ms: 100 }];
  await check("a script that hangs after its subagent hands back stops once its own time runs out", "await agent('a'); await new Promise(() => {})", 0.4,
    r => r.startsWith(overTime(0.4)));
  backs = [{ ms: 100 }];
  await check("a script that runs past its timeout after its subagent hands back stops, not returns", "await agent('a'); await sleep(1500); 'survived'", 0.4,
    (r, ms) => r.startsWith(overTime(0.4)) && ms < 1500);
  // The hand-back starts the script's clock before it answers the call, whatever the clock read takes.
  backs = [{ ms: 100 }], lag = 100;
  await check("a hand-back whose clock read is late still stops the script on time", "await agent('a'); await new Promise(() => {})", 0.4,
    r => r.startsWith(overTime(0.4)));
  backs = [{ ms: 100, by: "turn" }], lag = 100;
  await check("so does a subagent's turn end whose clock read is late", "await agent('a'); await new Promise(() => {})", 0.4,
    r => r.startsWith(overTime(0.4)));
  // Overlapping host calls: the clock stays stopped until the last of them ends.
  backs = [{ ms: 200 }, { ms: 900 }];
  await check("two subagents side by side: the clock runs again only once both hand back", "const [x, y] = await Promise.all([agent('a'), agent('b')])\nx + y", 0.4,
    r => r === "=> okok");
  backs = [{ ms: 900 }], bashMs = 150;
  await check("a subagent and a $ call side by side: the $ call's end doesn't start the clock", "const p = agent('a')\nawait $`true`\nawait p", 0.4,
    r => r === "=> ok");
} finally {
  await hooks.get("session.end")!(engine, {}, pass).catch(() => {});
}
console.log(failed ? `${failed} failed` : "all passed");
process.exit(failed ? 1 : 0);
