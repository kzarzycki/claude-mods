import type { On } from "claude-code";
import { expect, test } from "claude-code/testing";
import { register, section, systemGuide } from "../hooks/register";

// The kernel itself is checked by kernel/kernel.check.ts. Here a fake kernel answers http.fetch,
// so this covers the mod's half: the call/resume loop and how each host call is run.

// The kit runs tests with timers but the mod's types carry none.
declare function setTimeout(fn: (value?: unknown) => void, ms?: number): unknown;

type Ev = Record<string, unknown>;

/** A test that drives many hook dispatches; on a loaded host they outlast the kit's 5 s default. */
const SLOW = { timeoutMs: 30_000 };

/** The engine's permission verdicts. By default no rule decides a call a script makes. */
const checkCalls = (on: On, verdict?: (e: any) => any) => on("tool.check", ($, e, next) => (verdict ? verdict(e) : e.tool === "mcp__code-mode__repl" ? next(e) : { decision: "allow" }));

/** Start the session against a fake kernel whose /run and /resume replies come from `script`. */
async function start($: any, on: On, script: (path: string, body: any) => Ev, registered: any[] = [], bunAt = "/usr/bin/bun", verdict?: (e: any) => any) {
  const posts: { path: string; body: any }[] = [];
  on("session.id", () => ({ value: "session-one" }));
  on("tool.register", ($, e) => (registered.push(e), { value: { tool: `mcp__code-mode__${e.name}` } }));
  on("command.register", ($, e) => ({ value: { command: e.name } }));
  // hooks/find-bun.sh answers with bunAt ("" for none); any other spawn is the kernel, which runs until the test ends.
  on("process.spawn", async function* (_$, e) {
    if (!e.argv.some((a: string) => a.endsWith("find-bun.sh"))) await new Promise(() => {});
    if (bunAt) yield { stream: "stdout", text: `${bunAt}\n` } as never;
    return { value: { code: bunAt ? 0 : 1, signal: null } };
  });
  on("clock.sleep", () => ({ value: undefined }));
  on("clock.now", () => ({ value: 0 }));
  on("session.cwd", () => ({ value: "/repo" }));
  on("http.fetch", ($, e) => {
    const path = new URL(e.url).pathname;
    const body = typeof e.init?.body === "string" ? JSON.parse(e.init.body) : undefined;
    if (path !== "/health") posts.push({ path, body });
    const reply = path === "/health" ? { ok: true } : script(path, body);
    return { value: { status: 200, ok: true, headers: {}, text: JSON.stringify(reply) } };
  });
  checkCalls(on, verdict);
  on("session.start", ($, e) => ({ cwd: e.cwd }));
  await $.session.start({ cwd: "/repo", surface: null, isInteractive: false });
  return posts;
}

test("a script's tool call runs through $.tool.call and its result resumes the script", async ($, on) => {
  on("tool.call", { tool: "Read" }, ($, e) => ({ result: `contents of ${e.file_path}` as never, text: `contents of ${e.file_path}` }));
  const posts = await start($, on, (path, body) =>
    path === "/run" ? { status: "call", callId: "c1", kind: "tool", payload: { tool: "Read", args: { file_path: "/repo/a.ts" } } } : { status: "done", output: "", value: JSON.stringify(body.value) },
  );
  const r = await $.tool.call({ tool: "mcp__code-mode__repl", code: "await tools.Read({ file_path: '/repo/a.ts' })" });
  expect(r.isError).toBeUndefined();
  expect(String(r.result)).toContain("contents of /repo/a.ts");
  expect(posts[0]).toEqual({ path: "/run", body: { code: "await tools.Read({ file_path: '/repo/a.ts' })", cwd: "/repo", waitMs: 20_000 } });
  expect(posts.find(p => p.path === "/resume")!.body).toMatchObject({ callId: "c1", ok: true, value: { text: "contents of /repo/a.ts", isError: false } });
});

test("a script may not call repl itself, and the refusal reaches the script as an error", async ($, on) => {
  const posts = await start($, on, path =>
    path === "/run" ? { status: "call", callId: "c1", kind: "tool", payload: { tool: "mcp__code-mode__repl", args: { code: "1" } } } : { status: "error", output: "", error: "Error: a script can't call repl itself" },
  );
  const r = await $.tool.call({ tool: "mcp__code-mode__repl", code: "await tools.mcp__code-mode__repl({ code: '1' })" });
  expect(r.isError).toBe(true);
  expect(posts[1]!.body).toMatchObject({ callId: "c1", ok: false, error: "a script can't call repl itself" });
  expect(String(r.result)).toMatch(/\n- mcp__code-mode__repl .*: failed$/);
});

test("a failed script lists a refused agent() spawn as denied", async ($, on) => {
  on("agent.spawn", () => ({ deny: "no subagents here" }) as never);
  await start($, on, path =>
    path === "/run" ? { status: "call", callId: "c1", kind: "agent", payload: { prompt: "p", description: "review" } } : path === "/resume" ? { status: "error", output: "", error: "Error: no review" } : { ok: true },
  );
  expect(String((await $.tool.call({ tool: "mcp__code-mode__repl", code: "await agent('p')" })).result)).toBe("Error: Error: no review\nTool calls at the stop:\n- agent review: denied: no subagents here");
});

// A stand-in for decision-model. The kit runs a test plugin's register without its closure, so the
// answer echoes the request, and `/decision-probe` checks this CLI's kit routes $.decision at all.
const fakeDecision = {
  name: "decision-model",
  register: (on: any) => {
    on("command.run", { command: "decision-probe" }, async ($: any) => {
      try { await $.decision.decide({ state: "", questions: {} }); return { text: "routed" }; } catch (err) { return { text: String(err) }; }
    });
    on("engine.create", async ($: unknown, e: unknown, next: (e: unknown) => Promise<object>) => ({
      ...(await next(e)),
      decision: { decide: async (r: any) => ({ backend: "claude", model: "fake", answers: { q: { type: "noul", noul: 0.9, asked: { purpose: r.purpose, state: r.state, question: r.questions.q } } } }) },
    }));
  },
};

test("judge() in a script asks $.decision.decide and resumes the script with the answer", { plugins: [fakeDecision] }, async ($, on) => {
  const posts = await start($, on, (path, body) =>
    path === "/run" ? { status: "call", callId: "c1", kind: "judge", payload: { question: { type: "noul", instructions: "Is it risky?" }, state: "rm -rf /" } } : { status: "done", output: "", value: JSON.stringify(body.value) },
  );
  const probe = (await $.command.run({ command: "decision-probe", args: "", origin: { kind: "composer" }, presentation: { isFullscreen: false, columns: 80 } } as any)).text ?? "";
  if (probe !== "routed") {
    // CLI 2.1.321 to 2.1.326: the kit can't route a call on a plugin's noun; e2e/repl.sh chain covers it.
    if (!/no implementation for interface\.call/.test(probe)) throw new Error(`decision-probe: ${probe}`);
    return;
  }
  await $.tool.call({ tool: "mcp__code-mode__repl", code: "await judge({ type: 'noul', instructions: 'Is it risky?' }, 'rm -rf /')" });
  expect(posts[1]!.body).toMatchObject({ callId: "c1", ok: true, value: { type: "noul", noul: 0.9, asked: { purpose: "repl", state: "rm -rf /", question: { type: "noul", instructions: "Is it risky?" } } } });
});

test("a wait event asks the kernel again until the script ends", async ($, on) => {
  let waits = 0;
  const posts = await start($, on, path =>
    path === "/run" || (path === "/next" && waits < 2) ? (waits++, { status: "wait" }) : { status: "done", output: "", value: "slept" },
  );
  const r = await $.tool.call({ tool: "mcp__code-mode__repl", code: "await sleep(60000)\n'slept'" });
  expect(String(r.result)).toBe("=> slept");
  expect(posts.map(p => p.path)).toEqual(["/run", "/next", "/next"]);
});

test("repl takes no free-text label: Claude Code would refuse later Bash calls that contain its words", async ($, on) => {
  const registered: any[] = [];
  await start($, on, () => ({ status: "done", output: "" }), registered);
  const props = registered[0].inputSchema.properties;
  expect(Object.keys(props).filter(k => props[k].type === "string")).toEqual(["code"]);
});

test("the Code Mode guide is the tool's description: preferred beside Bash, exclusive without it", async ($, on) => {
  let listed = ["mcp__code-mode__repl", "Bash", "Read", "Edit"];
  on("env.get", () => ({ value: undefined }));
  on("tool.describe", () => ({ description: "short" }));
  on("tool.list", () => ({ value: listed.map(name => ({ name, description: "", mcp: false })) }));
  await start($, on, () => ({ status: "done", output: "" }));
  const describe = () => $.tool.describe({ tool: "mcp__code-mode__repl", description: "short", provider: { plugin: "code-mode", tier: "user" } } as any);
  expect((await describe()).description).toContain("Prefer `repl`");
  listed = ["mcp__code-mode__repl", "Read", "Edit"]; // only Bash missing: still preferred
  expect((await describe()).description).toContain("Prefer `repl`");
  listed = ["mcp__code-mode__repl", "ToolSearch"];
  expect((await describe()).description).toContain("Work through `repl`");
});

test("the guide gives merge rules and one split rule for repl calls", async ($, on) => {
  on("env.get", () => ({ value: undefined }));
  on("tool.describe", () => ({ description: "short" }));
  on("tool.list", () => ({ value: [] }));
  await start($, on, () => ({ status: "done", output: "" }));
  const d = (await $.tool.describe({ tool: "mcp__code-mode__repl", description: "short", provider: { plugin: "code-mode", tier: "user" } } as any)).description;
  for (const t of ["Merge into one script", "Promise.all", "commit, push, open the PR, clone", "poll or wait loop", "the steps of one phase", "Split only where the next step needs a judgment"]) expect(d).toContain(t);
});

test("the guide says to keep going in the same script on the happy path and stop at the first failure", async ($, on) => {
  on("env.get", () => ({ value: undefined }));
  on("tool.describe", () => ({ description: "short" }));
  on("tool.list", () => ({ value: [] }));
  await start($, on, () => ({ status: "done", output: "" }));
  const d = (await $.tool.describe({ tool: "mcp__code-mode__repl", description: "short", provider: { plugin: "code-mode", tier: "user" } } as any)).description;
  expect(d).toContain("On the happy path keep going in the same script");
  expect(d).toContain("if the tests pass, commit, push and open the PR");
  expect(d).toContain("stop and return on the first failure with what failed");
});

test("with directAccess on, the guide says to use absolute paths with raw Bun and Node calls when scripts run side by side", { options: { directAccess: true } }, async ($, on) => {
  on("env.get", () => ({ value: undefined }));
  on("tool.describe", () => ({ description: "short" }));
  on("tool.list", () => ({ value: [] }));
  await start($, on, () => ({ status: "done", output: "" }));
  const d = (await $.tool.describe({ tool: "mcp__code-mode__repl", description: "short", provider: { plugin: "code-mode", tier: "user" } } as any)).description;
  expect(d).toContain("a relative path in a raw Bun or Node call");
  expect(d).toContain("pass absolute paths to those");
  expect(d).toContain("`file`, `write`, `edit` and `$`, which resolve against your script's own folder");
});

test("the guide says which modules fail, by directAccess", () => {
  const checked = systemGuide([]), direct = systemGuide(["exclusive", "30", "0", "false", "true"]);
  expect(checked).toContain("`fetch` and the like fail");
  expect(checked).toContain("`directAccess` option");
  expect(checked).not.toContain("raw Bun or Node call");
  expect(direct).not.toContain("and the like fail");
  expect(direct).toContain("Bun and `node:*` modules work");
});

test("the kernel refuses direct access unless directAccess is on", async ($, on) => {
  const k = await startKernels($, on, () => "up");
  expect(k.starts[0]).not.toContain("direct");
});

test("with directAccess on, the kernel is told to allow it", { options: { directAccess: true } }, async ($, on) => {
  const k = await startKernels($, on, () => "up");
  expect(k.starts[0]!.at(-1)).toBe("direct");
});

test("the guide says what output costs", async ($, on) => {
  on("env.get", () => ({ value: undefined }));
  on("tool.describe", () => ({ description: "short" }));
  on("tool.list", () => ({ value: [] }));
  await start($, on, () => ({ status: "done", output: "" }));
  const d = (await $.tool.describe({ tool: "mcp__code-mode__repl", description: "short", provider: { plugin: "code-mode", tier: "user" } } as any)).description;
  expect(d).toContain("About 150 lines of output cost as much as one more call");
  expect(d).toContain("print ranges of long files");
  expect(d).toContain("summarise data files and logs inside the script");
  expect(d).toContain("the failing tests and `git diff --stat`");
  expect(d).toContain("This is about how much you print, not how much you check");
});

test("the guide says to pipe shell input through a heredoc", async ($, on) => {
  on("env.get", () => ({ value: undefined }));
  on("tool.describe", () => ({ description: "short" }));
  on("tool.list", () => ({ value: [] }));
  await start($, on, () => ({ status: "done", output: "" }));
  const d = (await $.tool.describe({ tool: "mcp__code-mode__repl", description: "short", provider: { plugin: "code-mode", tier: "user" } } as any)).description;
  expect(d).toContain("Don't write a temp file just to feed a shell command");
  expect(d).toContain("git commit -F - <<'EOF'");
  expect(d).toContain("${{raw: msg}}");
  expect(d).toContain("generic temp paths get clobbered by parallel agents");
});

test("with CODE_MODE_GUIDE=system the description points at the system prompt instead of repeating the guide", async ($, on) => {
  on("env.get", ($, e) => ({ value: e.name === "CODE_MODE_GUIDE" ? "system" : undefined }));
  on("tool.describe", () => ({ description: "short" }));
  on("tool.list", () => ({ value: [] }));
  await start($, on, () => ({ status: "done", output: "" }));
  const d = (await $.tool.describe({ tool: "mcp__code-mode__repl", description: "short", provider: { plugin: "code-mode", tier: "user" } } as any)).description;
  expect(d).toContain("the Code Mode section of your system prompt");
  expect(d).not.toContain("# Code Mode");
});

test("/next and /resume name the script's cell, so scripts running side by side don't take each other's events", async ($, on) => {
  on("tool.call", { tool: "Read" }, () => ({ result: "x" as never, text: "x" }));
  let n = 0;
  const posts = await start($, on, path =>
    path === "/run" ? { status: "wait", cell: "k7" } : n++ === 0 ? { status: "call", callId: "c1", kind: "tool", payload: { tool: "Read", args: {} }, cell: "k7" } : { status: "done", output: "", value: "ok", cell: "k7" },
  );
  await $.tool.call({ tool: "mcp__code-mode__repl", code: "await tools.Read({})" });
  // /sleep is the background threshold's timer beside the host call; it names no cell.
  expect(posts.filter(p => p.path !== "/sleep").map(p => [p.path, p.body.cell])).toEqual([["/run", undefined], ["/next", "k7"], ["/resume", "k7"]]);
});

test("a refusal the script caught still shows in the result", async ($, on) => {
  on("tool.call", { tool: "Bash" }, () => ({ deny: "the person declined git push" }));
  await start($, on, (path, body) =>
    path === "/run" ? { status: "call", callId: "c1", kind: "tool", payload: { tool: "Bash", args: { command: "git push" } } } : path === "/resume" ? { status: "done", output: "", value: JSON.stringify(body.value.isError ? "caught" : "pushed") } : { ok: true },
  );
  const r = await $.tool.call({ tool: "mcp__code-mode__repl", code: "try { await $`git push` } catch {} 'caught'" });
  expect(r.isError).toBeUndefined();
  const shown = '=> "caught"\nTool calls that were refused while this script ran:\n- Bash git push: the person declined git push';
  expect(String(r.result)).toBe(shown);
  // The person's own /repl <code> shows it the same way.
  expect((await $.command.run({ command: "repl", args: "try { await $`git push` } catch {} 'caught'" } as any)).text).toBe(shown);
});

test("a script whose calls all ran returns only its output", async ($, on) => {
  on("tool.call", { tool: "Read" }, () => ({ result: "x" as never, text: "x" }));
  await start($, on, path =>
    path === "/run" ? { status: "call", callId: "c1", kind: "tool", payload: { tool: "Read", args: { file_path: "/repo/a.ts" } } } : { status: "done", output: "a line", value: "1" },
  );
  expect(String((await $.tool.call({ tool: "mcp__code-mode__repl", code: "await file('a.ts').text(); log('a line'); 1" })).result)).toBe("a line\n=> 1");
});

test("a script that fails lists what its calls did: finished, failed and denied", async ($, on) => {
  on("tool.call", { tool: "Read" }, () => ({ result: "x" as never, text: "x" }));
  on("tool.call", { tool: "Bash" }, () => ({ result: { stdout: "" } as never, text: "exit 2", isError: true }));
  on("tool.call", { tool: "Write" }, () => ({ deny: "no writes here" }));
  const events: Ev[] = [
    { status: "call", callId: "c1", kind: "tool", payload: { tool: "Read", args: { file_path: "/repo/a.ts" } } },
    { status: "call", callId: "c2", kind: "tool", payload: { tool: "Bash", args: { command: `make ${"x".repeat(100)}\n  && make test` } } },
    { status: "call", callId: "c3", kind: "tool", payload: { tool: "Write", args: { file_path: "/repo/b.ts", content: "x" } } },
    { status: "call", callId: "c4", kind: "tool", payload: { tool: "Bash", args: { command: "git push\n  && echo done" } } },
    { status: "error", output: "", error: "Error: boom" },
  ];
  await start($, on, path => (path === "/sleep" ? { ok: true } : events.shift()!));
  const r = await $.tool.call({ tool: "mcp__code-mode__repl", code: "…" });
  expect(r.isError).toBe(true);
  expect(String(r.result)).toBe(`Error: Error: boom\nTool calls at the stop:\n- Read /repo/a.ts: finished\n- Bash make ${"x".repeat(74)}…: failed\n- Write /repo/b.ts: denied: no writes here\n- Bash git push: failed`);
});

test("a stopped script lists its first 20 calls and counts the rest, refusals past them too", { options: { maxCalls: 25 } }, async ($, on) => {
  on("tool.call", { tool: "Read" }, () => ({ result: "x" as never, text: "x" }));
  on("tool.call", { tool: "Bash" }, () => ({ deny: "no" }));
  let n = 0;
  await start($, on, path => path === "/sleep" ? { ok: true } : (++n <= 26 ? { status: "call", callId: `c${n}`, kind: "tool", payload: { tool: n === 22 ? "Bash" : "Read", args: { file_path: `/repo/${n}` } } } : { status: "done", output: "" }));
  const out = String((await $.tool.call({ tool: "mcp__code-mode__repl", code: "…" })).result);
  expect(out).toContain("the script made more than 25 host calls and was stopped");
  expect(out.match(/^- /gm)!.length).toBe(20);
  expect(out).toContain("- Read /repo/20: finished");
  expect(out).toMatch(/and 5 more, 1 of them denied$/);
});

test("a `$` call is listed by its command, not by the (cd … && …) wrapper the kernel sends it in", async ($, on) => {
  on("tool.call", { tool: "Bash" }, () => ({ deny: "the person declined git push" }));
  const wrapped = `(export FOO='1'; cd '/a/long/path/${"x".repeat(80)}' && git push\n)`;
  await start($, on, (path, body) =>
    path === "/run" ? { status: "call", callId: "c1", kind: "tool", payload: { tool: "Bash", args: { command: wrapped, description: "git push" } } } : path === "/resume" ? { status: "done", output: "", value: "1" } : { ok: true },
  );
  expect(String((await $.tool.call({ tool: "mcp__code-mode__repl", code: "try { await $`git push` } catch {}" })).result)).toContain("- Bash git push: the person declined git push");
});

test("a command that starts with a newline is listed by its first line", async ($, on) => {
  on("tool.call", { tool: "Bash" }, () => ({ deny: "no" }));
  await start($, on, path => (path === "/run" ? { status: "call", callId: "c1", kind: "tool", payload: { tool: "Bash", args: { command: "\n  git push" } } } : { status: "done", output: "", value: "1" }));
  expect(String((await $.tool.call({ tool: "mcp__code-mode__repl", code: "…" })).result)).toContain("- Bash git push: no");
});

test("a stopped script with more than 20 calls and none refused past them counts the rest without a denied count", { options: { maxCalls: 25 } }, async ($, on) => {
  on("tool.call", { tool: "Read" }, () => ({ result: "x" as never, text: "x" }));
  let n = 0;
  await start($, on, path => path === "/sleep" ? { ok: true } : (++n <= 26 ? { status: "call", callId: `c${n}`, kind: "tool", payload: { tool: "Read", args: { file_path: `/repo/${n}` } } } : { status: "done", output: "" }));
  expect(String((await $.tool.call({ tool: "mcp__code-mode__repl", code: "…" })).result)).toMatch(/and 5 more$/);
});

test("a script that ran to its end lists at most 20 refused calls and counts the rest", async ($, on) => {
  on("tool.call", { tool: "Bash" }, () => ({ deny: "no" }));
  let n = 0;
  await start($, on, path => path === "/sleep" ? { ok: true } : (++n <= 22 ? { status: "call", callId: `c${n}`, kind: "tool", payload: { tool: "Bash", args: { command: `cmd ${n}` } } } : { status: "done", output: "", value: "1" }));
  const out = String((await $.tool.call({ tool: "mcp__code-mode__repl", code: "…" })).result);
  expect(out.match(/^- /gm)!.length).toBe(20);
  expect(out).toMatch(/and 2 more$/);
});

test("a stopped script lists its completion and judge calls by their prompt and question", async ($, on) => {
  const events: Ev[] = [
    { status: "call", callId: "c1", kind: "complete", payload: { prompt: "Summarise\nthe log" } },
    { status: "call", callId: "c2", kind: "judge", payload: { question: { type: "noul", instructions: "Is it risky?" }, state: "x" } },
    { status: "error", output: "", error: "Error: boom" },
  ];
  await start($, on, path => (path === "/sleep" ? { ok: true } : events.shift()!));
  const out = String((await $.tool.call({ tool: "mcp__code-mode__repl", code: "…" })).result);
  expect(out).toMatch(/\n- complete Summarise: failed\n- judge Is it risky\?: failed$/);
});

// agent() isn't covered here: the agent id comes only from core (a test hook answering
// agent.spawn starts no subagent and gets none), so e2e/repl.sh covers it with a real one, and
// tests/interrupt.check.ts drives register() with a fake one (agent() from a background script), and
// tests/timeout.check.ts with the real kernel (a timed script's subagents).

test("with no bun found, repl fails with one line naming the install command, and no kernel starts", async ($, on) => {
  const posts = await start($, on, () => ({ status: "done", output: "", value: "1" }), [], "");
  const r = await $.tool.call({ tool: "mcp__code-mode__repl", code: "1" });
  expect(r.isError).toBe(true);
  expect(String(r.result)).toContain("curl -fsSL https://bun.sh/install | bash");
  expect(String(r.result).trim().split("\n").length).toBe(1);
  expect(posts).toEqual([]);
});

// A kernel's stop is a POST /stop to its socket. The fake kernels are processes that run until stopped
// (so supervise would start a stopped one again, and the spawns show it), refuse connections once stopped
// or while still starting, and can hold a script open.
async function startWithSockets($: any, on: On, opts: { upAfter?: number } = {}) {
  const calls: { path: string; at: string }[] = [];
  const spawns: string[] = []; // the socket of each kernel started
  const ends = new Map<string, () => void>();
  const down = new Set<string>();
  const attempts = new Map<string, number>();
  const hold = { release: () => {}, gate: null as Promise<void> | null };
  on("session.id", () => ({ value: "session-one" }));
  on("tool.register", ($, e) => ({ value: { tool: `mcp__code-mode__${e.name}` } }));
  on("command.register", ($, e) => ({ value: { command: e.name } }));
  on("turn.complete", () => ({ text: "" }) as never);
  on("session.end", () => ({ sessionId: "session-one" }) as never);
  on("process.spawn", async function* (_$, e) {
    if (e.argv.some((a: string) => a.endsWith("find-bun.sh"))) yield { stream: "stdout", text: "/usr/bin/bun\n" } as never;
    else {
      const at = e.argv[e.argv.findIndex((a: string) => a.endsWith("kernel.ts")) + 1]!;
      spawns.push(at);
      await new Promise<void>(r => ends.set(at, r));
    }
    return { value: { code: 0, signal: null } };
  });
  on("clock.sleep", () => ({ value: undefined }));
  on("clock.now", () => ({ value: 0 }));
  on("session.cwd", () => ({ value: "/repo" }));
  on("http.fetch", async ($, e) => {
    const path = new URL(e.url).pathname;
    const at = String((e.init as any)?.socketPath);
    const n = (attempts.get(at) ?? 0) + 1;
    attempts.set(at, n);
    if (down.has(at) || n <= (opts.upAfter ?? 0)) throw new Error("connect ECONNREFUSED " + at);
    calls.push({ path, at });
    if (path === "/stop") {
      down.add(at);
      ends.get(at)?.();
    }
    let reply: object = path === "/health" ? { ok: true } : { status: "done", output: "", value: "1" };
    if (hold.gate && path === "/run") reply = { status: "wait", cell: "c" };
    if (hold.gate && path === "/next") {
      await hold.gate;
      reply = { status: "done", output: "", value: "late", cell: "c" };
    }
    return { value: { status: 200, ok: true, headers: {}, text: JSON.stringify(reply) } };
  });
  on("session.start", ($, e) => ({ cwd: e.cwd }));
  await $.session.start({ cwd: "/repo", surface: null, isInteractive: false });
  const stops = () => calls.filter(c => c.path === "/stop").map(c => c.at);
  /** The socket a repl call's script ran in. */
  const ranIn = async (call: Promise<any>) => {
    const before = calls.length;
    const r = await call;
    return { r, at: calls.slice(before).find(c => c.path === "/run")?.at };
  };
  return { calls, stops, spawns, hold, ranIn };
}

const repl = (code: string, agentId?: string) => ({ tool: "mcp__code-mode__repl", code, ...(agentId ? { agentId } : {}) }) as any;
const end = ($: any, agentId: string) => $.turn.complete({ agentId, reason: "answer", answer: "done" } as any);

// ---- a kernel that exits ----
// Each start of the kernel is the nth: "up" runs until the test ends and answers every request, "slow" runs
// and never answers, "fails" can't be spawned, "gated" runs until its test lets it exit (k.release) with code 0
// after 2 s; any other exits at once with its code or signal and output,
// after ranMs on the fake clock. A socket answers only while its kernel is up. A test whose kernel keeps
// exiting ends the session, so its supervisor stops.

type Kernel = "up" | "slow" | "fails" | "gated" | { code: number | null; signal?: string; output?: string | string[]; ranMs?: number };
const tick = () => new Promise(r => setTimeout(r, 1));

async function startKernels($: any, on: On, kernel: (n: number) => Kernel, opts: { start?: boolean; sleep?: (ms: number) => void } = {}) {
  let t = 0;
  const up = new Set<string>();
  const k = { starts: [] as (readonly string[])[], sleeps: [] as number[], release: () => {} };
  on("session.id", () => ({ value: "session-one" }));
  on("tool.register", ($, e) => ({ value: { tool: `mcp__code-mode__${e.name}` } }));
  on("command.register", ($, e) => ({ value: { command: e.name } }));
  on("session.end", () => ({ sessionId: "session-one" }) as never);
  on("ui.log", () => ({ value: undefined }) as never);
  on("process.spawn", async function* (_$, e) {
    if (e.argv.some((a: string) => a.endsWith("find-bun.sh"))) {
      yield { stream: "stdout", text: "/usr/bin/bun\n" } as never;
      return { value: { code: 0, signal: null } };
    }
    k.starts.push(e.argv);
    const how = kernel(k.starts.length);
    if (how === "fails") throw new Error("spawn ENOENT");
    if (how === "up" || how === "slow") {
      if (how === "up") up.add(e.argv[2]!);
      await new Promise(() => {});
      return { value: { code: 0, signal: null } };
    }
    if (how === "gated") {
      await new Promise<void>(r => (k.release = r));
      t += 2_000;
      return { value: { code: 0, signal: null } };
    }
    for (const text of [how.output ?? []].flat()) yield { stream: "stderr", text } as never;
    t += how.ranMs ?? 0;
    return { value: { code: how.code, signal: how.signal ?? null } };
  });
  on("clock.sleep", ($, e) => {
    k.sleeps.push(e.ms);
    opts.sleep?.(e.ms);
    return { value: undefined };
  });
  on("clock.now", () => ({ value: t }));
  on("session.cwd", () => ({ value: "/repo" }));
  on("http.fetch", ($, e) => {
    if (!up.has(String((e.init as any)?.socketPath))) throw new Error("connect ECONNREFUSED");
    const path = new URL(e.url).pathname;
    const reply = path === "/run" ? { status: "done", output: "", value: "1" } : { ok: true };
    return { value: { status: 200, ok: true, headers: {}, text: JSON.stringify(reply) } };
  });
  on("session.start", ($, e) => ({ cwd: e.cwd }));
  if (opts.start !== false) await $.session.start({ cwd: "/repo", surface: null, isInteractive: false });
  return k;
}

test("a kernel that exits at once fails the call with why", async ($, on) => {
  await startKernels($, on, () => ({ code: 137, output: `${"x".repeat(1000)}\nerror: out of memory\n` }));
  const r = await $.tool.call(repl("1"));
  await $.session.end({} as any);
  expect(r.isError).toBe(true);
  const text = String(r.result);
  // The end of its output, not all of it.
  expect(text.length).toBeLessThan(800);
  expect(text).toContain("exited with code 137");
  expect(text).toContain("error: out of memory");
  expect(text).toContain("/usr/bin/bun");
  expect(text).not.toContain("is bun installed");
});

test("a kernel's output over several chunks is kept in order", async ($, on) => {
  await startKernels($, on, () => ({ code: 1, output: ["error: out of ", "memory\n", "at start\n"] }));
  const r = await $.tool.call(repl("1"));
  await $.session.end({} as any);
  expect(String(r.result)).toContain("error: out of memory\nat start");
});

test("a kernel killed by a signal fails the call naming the signal", async ($, on) => {
  await startKernels($, on, () => ({ code: null, signal: "SIGKILL" }));
  const r = await $.tool.call(repl("1"));
  await $.session.end({} as any);
  expect(String(r.result)).toContain("killed by SIGKILL");
  expect(String(r.result)).not.toContain("output");
});

test("a kernel that can't be spawned fails the call saying so", async ($, on) => {
  await startKernels($, on, () => "fails");
  const r = await $.tool.call(repl("1"));
  await $.session.end({} as any);
  // The kit reports a throwing spawn hook as no implementation beneath it.
  expect(String(r.result)).toContain("it failed to start: HooksError");
});

test("a kernel that runs but doesn't answer yet fails the call saying it may still be starting", async ($, on) => {
  const k = await startKernels($, on, () => "slow");
  const r = await $.tool.call(repl("1"));
  expect(String(r.result)).toContain("did not answer within 7 s");
  expect(String(r.result)).toContain("may still be starting");
  // 7 s of /health tries, 100 ms apart: a start on a loaded host, under the hook's ~10 s budget.
  expect(k.sleeps.filter(ms => ms === 100).length).toBe(70);
});

test("/repl with a kernel that exits at once says why and which bun", async ($, on) => {
  await startKernels($, on, () => ({ code: 137, output: "error: out of memory\n" }));
  const r = await $.command.run({ command: "repl", args: "1" } as any);
  await $.session.end({} as any);
  expect(r.exitCode).toBe(1);
  expect(r.text).toContain("exited with code 137");
  expect(r.text).toContain("error: out of memory");
  expect(r.text).toContain("/usr/bin/bun");
});

test("/repl reset resets a kernel that doesn't answer, without waiting for it", async ($, on) => {
  const k = await startKernels($, on, () => "slow");
  const r = await $.command.run({ command: "repl", args: "reset" } as any);
  expect(r.text).toBe("kernel reset");
  expect(k.sleeps.filter(ms => ms === 100).length).toBe(0);
});

test("/repl reset with no kernel socket starts the one kernel", async ($, on) => {
  const k = await startKernels($, on, () => "up", { start: false });
  const r = await $.command.run({ command: "repl", args: "reset" } as any);
  expect(r.text).toBe("kernel reset");
  expect(k.starts.length).toBe(1);
});

test("a kernel stopped on purpose is not waited on before the supervisor ends", async ($, on) => {
  const k = await startKernels($, on, () => "gated");
  while (!k.starts.length) await tick();
  await $.session.end({} as any);
  k.release();
  for (let i = 0; i < 20; i++) await tick();
  // It ran 2 s, under the quick-exit threshold, so a kernel not stopped would wait 250 ms.
  expect(k.sleeps.filter(ms => ms >= 250)).toEqual([]);
});

test("the configured bun runs the kernel", { options: { bun: "/opt/bun/bin/bun" } }, async ($, on) => {
  const k = await startKernels($, on, () => "up");
  expect((await $.tool.call(repl("1"))).isError).toBeUndefined();
  expect(k.starts[0]![0]).toBe("/opt/bun/bin/bun");
});

test("/repl with no kernel socket starts one and runs the script", async ($, on) => {
  const k = await startKernels($, on, () => "up", { start: false });
  const r = await $.command.run({ command: "repl", args: "1" } as any);
  expect(r.text).toContain("=> 1");
  expect(k.starts.length).toBe(1);
});

test("a kernel that starts after many quick exits answers", SLOW, async ($, on) => {
  const k = await startKernels($, on, n => (n <= 60 ? { code: 1 } : "up"));
  while (k.starts.length <= 60) await tick();
  const r = await $.tool.call(repl("1"));
  expect(r.isError).toBeUndefined();
  expect(String(r.result)).toContain("=> 1");
});

test("a kernel that keeps exiting at start waits twice as long before each start, up to 5 s, and one that ran 5 s starts again at once", SLOW, async ($, on) => {
  const k = await startKernels($, on, n => (n === 8 ? { code: 0, ranMs: 5_000 } : n === 9 ? { code: 1, ranMs: 4_999 } : n >= 10 ? "up" : { code: 1 }));
  while (k.starts.length < 10) await tick();
  expect(k.sleeps).toEqual([250, 500, 1000, 2000, 4000, 5000, 5000, 250]);
});

test("a call with no kernel socket starts one", async ($, on) => {
  // No session.start: module state after a reload, with no socket and no session.
  const k = await startKernels($, on, () => "up", { start: false });
  const [a, b] = await Promise.all([$.tool.call(repl("1")), $.tool.call(repl("2"))]);
  expect(a.isError).toBeUndefined();
  expect(b.isError).toBeUndefined();
  expect(k.starts.length).toBe(1);
  expect(k.starts[0]![0]).toBe("/usr/bin/bun");
});

test("a subagent's kernel whose supervisor gave up starts again at its next call", { ...SLOW, options: { subagents: "own" } }, async ($, on) => {
  // The main kernel is the first start; the subagent's first kernel exits and its supervisor's wait fails.
  let fail = true;
  const k = await startKernels($, on, n => (n === 2 ? { code: 1 } : "up"), { sleep: ms => { if (fail && ms >= 250) throw new Error("the timer is gone"); } });
  expect((await $.tool.call(repl("1", "agent-a"))).isError).toBe(true);
  for (let i = 0; i < 20; i++) await tick();
  fail = false;
  expect(k.starts.length).toBe(2);
  const again = await $.tool.call(repl("1", "agent-a"));
  expect(again.isError).toBeUndefined();
  expect(k.starts[2]![2]).toBe(k.starts[1]![2]!);
});

test("reset restarts a supervisor that gave up", SLOW, async ($, on) => {
  // The first kernel exits; the supervisor's wait before the next start fails, which ends it.
  let fail = true;
  const k = await startKernels($, on, n => (n === 1 ? { code: 1 } : "up"), { sleep: ms => { if (fail && ms >= 250) throw new Error("the timer is gone"); } });
  while (!k.sleeps.length) await tick();
  for (let i = 0; i < 20; i++) await tick();
  fail = false;
  expect(k.starts.length).toBe(1);
  const r = await $.tool.call({ tool: "mcp__code-mode__repl", reset: true });
  expect(String(r.result)).toBe("kernel reset");
  for (let i = 0; i < 100 && k.starts.length < 2; i++) await tick();
  expect(k.starts.length).toBe(2);
  const again = await $.tool.call(repl("1"));
  expect(again.isError).toBeUndefined();
});

test("with own subagents, a subagent's kernel stops when its agent ends, the main one keeps serving, and a resumed agent gets a fresh one", { options: { subagents: "own" } }, async ($, on) => {
  const k = await startWithSockets($, on);
  const main = await k.ranIn($.tool.call(repl("1")));
  const agent = await k.ranIn($.tool.call(repl("1", "agent-a")));
  expect(agent.at).not.toBe(main.at);
  expect(k.spawns).toEqual([main.at!, agent.at!]);
  await end($, "agent-a");
  expect(k.stops()).toEqual([agent.at!]);
  // The main kernel still serves, and the stopped one isn't started again by supervise.
  const again = await k.ranIn($.tool.call(repl("2")));
  expect(again.r.isError).toBeUndefined();
  expect(again.at).toBe(main.at);
  expect(k.spawns).toEqual([main.at!, agent.at!]);
  // A resumed agent's next call starts a fresh kernel.
  const resumed = await k.ranIn($.tool.call(repl("3", "agent-a")));
  expect(resumed.r.isError).toBeUndefined();
  expect(resumed.at).not.toBe(agent.at);
  expect(k.spawns.length).toBe(3);
});

test("the shared kernel keeps running when a subagent that used it ends, and stops when the main session ends", async ($, on) => {
  const k = await startWithSockets($, on);
  const main = await k.ranIn($.tool.call(repl("1")));
  const agent = await k.ranIn($.tool.call(repl("1", "agent-a")));
  expect(agent.at).toBe(main.at);
  await end($, "agent-a");
  expect(k.stops()).toEqual([]);
  expect((await k.ranIn($.tool.call(repl("2")))).at).toBe(main.at);
  await $.session.end({} as any);
  expect(k.stops()).toEqual([main.at!]);
});

test("a kernel with a script still running stops when the script ends, not before", { options: { subagents: "own" } }, async ($, on) => {
  const k = await startWithSockets($, on);
  let release!: () => void;
  k.hold.gate = new Promise<void>(r => (release = r));
  const running = $.tool.call(repl("await slow()", "agent-a"));
  while (!k.spawns.length || !k.calls.some(c => c.path === "/next")) await new Promise(r => setTimeout(r, 1));
  await end($, "agent-a");
  expect(k.stops()).toEqual([]);
  release();
  expect((await running).isError).toBeUndefined();
  expect(k.stops()).toEqual([k.spawns[1]!]);
});

test("a kernel that is still starting when its agent ends is stopped once it answers", { options: { subagents: "own" } }, async ($, on) => {
  const k = await startWithSockets($, on, { upAfter: 3 });
  // Blank code fails at once, after asking for the kernel to start.
  expect((await $.tool.call(repl(" ", "agent-a"))).isError).toBe(true);
  expect(k.spawns.length).toBe(2);
  await end($, "agent-a");
  expect(k.stops()).toEqual([k.spawns[1]!]);
});

// ---- background scripts ----
// A fake kernel on a fake clock the test advances, so no test waits 30 s: /run, /next and /sleep answer
// once the clock passes the wait they were given, or (/run, /next) when the script has an event first.

type Script = { at: number; events: Ev[] };

/** A script that ends `at` ms after it starts, with log `output` and `=> value`. */
const ends = (at: number, value = String(at / 1000), output = "") => ({ at, events: [{ status: "done", output, value }] });

async function startTimed($: any, on: On, scripts: Record<string, Script>) {
  let t = 0;
  const timers: { at: number; fire: () => void }[] = [];
  const posts: { path: string; body: any }[] = [];
  const submits: string[] = [];
  /** down: every request to the kernel fails, as when it is gone; refuse: the next n submits are refused. */
  const state = { down: false, refuse: 0 };
  const cells = new Map<string, { events: Ev[]; rest: Ev[]; waiter?: (e: Ev) => void }>();
  let seq = 0;
  const after = (ms: number, fire: () => void) => {
    const timer = { at: t + ms, fire };
    timers.push(timer);
    return timer;
  };
  const push = (id: string, ev: Ev) => {
    const c = cells.get(id)!;
    if (c.waiter) c.waiter(ev);
    else c.events.push(ev);
  };
  const next = (id: string, waitMs = 20_000): Promise<Ev> => {
    const c = cells.get(id);
    if (!c) return Promise.resolve({ status: "error", output: "", error: `no running script ${id}`, cell: id });
    const e = c.events.shift();
    if (e) return Promise.resolve({ ...e, cell: id });
    return new Promise(r => {
      const timer = after(waitMs, () => ((c.waiter = undefined), r({ status: "wait", cell: id })));
      c.waiter = ev => (timers.splice(timers.indexOf(timer), 1), (c.waiter = undefined), r({ ...ev, cell: id }));
    });
  };
  on("session.id", () => ({ value: "session-one" }));
  on("tool.register", ($, e) => ({ value: { tool: `mcp__code-mode__${e.name}` } }));
  on("command.register", ($, e) => ({ value: { command: e.name } }));
  // The kernel runs until the test ends.
  on("process.spawn", async function* (_$, e) {
    if (e.argv.some((a: string) => a.endsWith("find-bun.sh"))) yield { stream: "stdout", text: "/usr/bin/bun\n" } as never;
    else await new Promise(() => {});
    return { value: { code: 0, signal: null } };
  });
  on("clock.sleep", () => ({ value: undefined }));
  on("clock.now", () => ({ value: t }));
  on("session.cwd", () => ({ value: "/repo" }));
  on("prompt.submit", ($, e) => {
    if (state.refuse > 0 && state.refuse--) throw new Error("refused");
    submits.push(e.text);
    return { text: e.text };
  });
  on("ui.log", () => ({ value: undefined }) as never);
  on("turn.start", ($, e) => ({ turnId: e.turnId }));
  on("turn.complete", () => ({ text: "" }) as never);
  on("session.end", () => ({ sessionId: "session-one" }) as never);
  on("http.fetch", async ($, e) => {
    const path = new URL(e.url).pathname;
    const body = typeof e.init?.body === "string" ? JSON.parse(e.init.body) : {};
    if (state.down) throw new Error("connect ECONNREFUSED");
    if (path !== "/health") posts.push({ path, body });
    let reply: unknown = { ok: true };
    if (path === "/run") {
      const id = `k${++seq}`;
      const s = scripts[body.code] ?? ends(0);
      cells.set(id, { events: [], rest: s.events.slice(1) });
      after(s.at, () => cells.has(id) && push(id, s.events[0]!));
      reply = await next(id, body.waitMs);
    } else if (path === "/next") reply = await next(body.cell, body.waitMs);
    else if (path === "/resume") {
      const c = cells.get(body.cell);
      if (c?.rest.length) push(body.cell, c.rest.shift()!);
      reply = await next(body.cell, body.waitMs);
    } else if (path === "/sleep") reply = await new Promise(r => after(body.ms, () => r({ ok: true })));
    else if (path === "/cancel" && cells.has(body.cell)) {
      push(body.cell, { status: "error", output: "", error: body.why });
      cells.delete(body.cell);
    }
    return { value: { status: 200, ok: true, headers: {}, text: JSON.stringify(reply) } };
  });
  checkCalls(on);
  on("session.start", ($, e) => ({ cwd: e.cwd }));
  await $.session.start({ cwd: "/repo", surface: null, isInteractive: false });
  // Let every hook run on until it waits on the fake clock.
  const settle = async () => {
    for (let i = 0; i < 30; i++) await new Promise(r => setTimeout(r, 0));
  };
  /** Move the clock on by ms, firing each timer due on the way in order. */
  const advance = async (ms: number) => {
    const target = t + ms;
    for (;;) {
      await settle();
      timers.sort((a, b) => a.at - b.at);
      if (!timers.length || timers[0]!.at > target) break;
      const due = timers.shift()!;
      t = due.at;
      due.fire();
    }
    t = target;
    await settle();
  };
  return { posts, submits, advance, settle, state, after, paths: () => posts.map(p => p.path) };
}

const call = ($: any, input: object) => $.tool.call({ tool: "mcp__code-mode__repl", ...input });

test("a script that ends before the threshold returns its output", SLOW, async ($, on) => {
  const k = await startTimed($, on, { quick: ends(1000, "1", "a line") });
  const r = call($, { code: "quick" });
  await k.advance(1000);
  expect(String((await r).result)).toBe("a line\n=> 1");
  // Timed for the threshold: the first wait is today's 20 s, nearer than 30 s.
  expect(k.posts[0]).toMatchObject({ path: "/run", body: { waitMs: 20_000 } });
  await k.advance(60_000);
  expect(k.submits).toEqual([]);
  expect(String((await call($, { wait: 1 })).result)).toContain("no background script #1");
});

test("a script past the threshold returns a receipt and keeps running", SLOW, async ($, on) => {
  const k = await startTimed($, on, { long: ends(40_000) });
  let returned = false;
  const r = call($, { code: "long" }).then((x: any) => ((returned = true), x));
  await k.advance(29_999);
  expect(returned).toBe(false);
  await k.advance(1);
  const receipt = String((await r).result);
  for (const t of ["#1", "still running", "repl({ wait: 1 })", "repl({ cancel: 1 })", "as a message"]) expect(receipt).toContain(t);
  expect((await r).isError).toBeUndefined();
  // /run waited 20 s, then /next only the 10 s left to the threshold; after it, the kernel's own wait.
  expect(k.posts.slice(0, 2).map(p => [p.path, p.body.waitMs])).toEqual([["/run", 20_000], ["/next", 10_000]]);
  expect(k.posts[2]).toMatchObject({ path: "/next", body: { cell: "k1" } });
  expect(k.posts[2]!.body.waitMs).toBeUndefined();
  expect(k.submits).toEqual([]);
  // The number counts per session: a new session's first one is #1 again.
  void call($, { code: "long" });
  await k.advance(30_000);
  await $.session.start({ cwd: "/repo", surface: null, isInteractive: false });
  const fresh = call($, { code: "long" });
  await k.advance(30_000);
  expect(String((await fresh).result)).toMatch(/^#1 /);
});

test("a host call in flight at the threshold doesn't hold the receipt back", SLOW, async ($, on) => {
  let release!: () => void;
  const gate = new Promise<void>(r => (release = r));
  on("tool.call", { tool: "Bash" }, async () => (await gate, { result: { stdout: "built" } as never, text: "built" }));
  const k = await startTimed($, on, {
    build: { at: 1000, events: [{ status: "call", callId: "c1", kind: "tool", payload: { tool: "Bash", args: { command: "make" } } }, { status: "done", output: "", value: "built" }] },
  });
  const r = call($, { code: "build" });
  await k.advance(30_000);
  expect(String((await r).result)).toContain("#1");
  // Each /sleep stays under the host's fetch limit, as /next's waits do.
  expect(k.posts.filter(p => p.path === "/sleep").map(p => p.body)).toEqual([{ ms: 20_000 }, { ms: 9000 }]);
  expect(k.paths()).not.toContain("/resume");
  release();
  await k.advance(1);
  expect(k.paths()).toContain("/resume");
  expect(k.submits.length).toBe(1);
  expect(k.submits[0]).toContain("=> built");
});

test("a quick host call before the threshold doesn't hold the receipt back", SLOW, async ($, on) => {
  on("tool.call", { tool: "Read" }, () => ({ result: "x" as never, text: "x" }));
  const read = { status: "call", callId: "c1", kind: "tool", payload: { tool: "Read", args: {} } };
  // The script reads at 25 s, then waits in the kernel (a raw fetch, say) and never ends.
  const k = await startTimed($, on, { reads: { at: 25_000, events: [read] } });
  let returned = false;
  const r = call($, { code: "reads" }).then((x: any) => ((returned = true), x));
  await k.advance(30_000);
  expect(returned).toBe(true);
  expect(String((await r).result)).toMatch(/^#1 is still running after 30 s/);
  // /resume waited only the 5 s left to the threshold.
  expect(k.posts.find(p => p.path === "/resume")!.body.waitMs).toBe(5000);
});

test("a failed agent() spawn before the threshold doesn't hold the receipt back", SLOW, async ($, on) => {
  // The kit's agent.spawn gives no agent id, so the spawn fails and its error answers the call.
  const spawn = { status: "call", callId: "c1", kind: "agent", payload: { prompt: "p" } };
  const k = await startTimed($, on, { spawns: { at: 25_000, events: [spawn] } });
  const r = call($, { code: "spawns" });
  await k.advance(30_000);
  expect(String((await r).result)).toMatch(/^#1 is still running after 30 s/);
  expect(k.posts.find(p => p.path === "/resume")!.body).toMatchObject({ callId: "c1", ok: false, waitMs: 5000 });
});

test("a host call whose answer lands in the same tick as the threshold: the call detaches before the answer goes in", SLOW, async ($, on) => {
  let release!: () => void;
  on("tool.call", { tool: "Bash" }, async () => (await new Promise<void>(r => (release = r)), { result: "y" as never, text: "y" }));
  const bash = { status: "call", callId: "c1", kind: "tool", payload: { tool: "Bash", args: { command: "make" } } };
  const k = await startTimed($, on, { builds: { at: 1000, events: [bash] } });
  k.after(30_000, () => release());
  const r = call($, { code: "builds" });
  await k.advance(30_000);
  expect(String((await r).result)).toMatch(/^#1 is still running after 30 s/);
  expect(k.posts.find(p => p.path === "/resume")!.body.waitMs).toBeUndefined();
});

test("a finished background script's result is submitted once, in the foreground shape", SLOW, async ($, on) => {
  const k = await startTimed($, on, {
    long: ends(40_000, "40", "line one"),
    boom: { at: 35_000, events: [{ status: "error", output: "line two", error: "boom" }] },
    held: ends(45_000, "45"),
  });
  void call($, { code: "long" });
  await k.advance(30_000);
  await k.advance(10_000);
  expect(k.submits.length).toBe(1);
  expect(k.submits[0]).toMatch(/^#1\b/);
  expect(k.submits[0]).toContain("line one\n=> 40");
  void call($, { code: "boom" });
  await k.advance(40_000);
  expect(k.submits.length).toBe(2);
  expect(k.submits[1]).toMatch(/^#2\b/);
  expect(k.submits[1]).toContain("line two\nError: boom");
  // One that ends during a turn is held for the turn's end, then sent once.
  await $.turn.start({ turnId: "t1", text: "" } as any);
  void call($, { code: "held" });
  await k.advance(50_000);
  expect(k.submits.length).toBe(2);
  await $.turn.complete({ turnId: "t1", reason: "answer", answer: "" } as any);
  await k.settle();
  expect(k.submits.length).toBe(3);
  expect(k.submits[2]).toMatch(/^#3\b[\s\S]*=> 45/);
  await k.advance(60_000);
  expect(k.submits.length).toBe(3);
  // A submit the engine refuses is tried again at the next turn's end.
  k.state.refuse = 1;
  void call($, { code: "long" });
  await k.advance(40_000);
  expect(k.submits.length).toBe(3);
  await $.turn.start({ turnId: "t2", text: "" } as any);
  await $.turn.complete({ turnId: "t2", reason: "answer", answer: "" } as any);
  await k.settle();
  expect(k.submits.length).toBe(4);
  expect(k.submits[3]).toMatch(/^#4\b[\s\S]*=> 40/);
});

test("wait returns the result and the message is not sent twice", SLOW, async ($, on) => {
  const k = await startTimed($, on, { a: ends(40_000, "a"), b: ends(35_000, "b"), c: ends(200_000, "c") });
  void call($, { code: "a" });
  await k.advance(30_000);
  // A running job: the wait returns when it ends.
  const w1 = call($, { wait: 1 });
  await k.advance(10_000);
  expect(String((await w1).result)).toMatch(/^#1\b[\s\S]*=> a/);
  await k.advance(60_000);
  expect(k.submits).toEqual([]);
  // A job that finished during the turn: the wait returns at once, and the turn's end sends nothing.
  await $.turn.start({ turnId: "t1", text: "" } as any);
  void call($, { code: "b" });
  await k.advance(40_000);
  expect(String((await call($, { wait: 2 })).result)).toMatch(/^#2\b[\s\S]*=> b/);
  await $.turn.complete({ turnId: "t1", reason: "answer", answer: "" } as any);
  await k.settle();
  expect(k.submits).toEqual([]);
  // A wait that runs out says the job is still running.
  void call($, { code: "c" });
  await k.advance(30_000);
  const w3 = call($, { wait: 3, seconds: 5 });
  await k.advance(5000);
  const still = await w3;
  expect(String(still.result)).toContain("#3 is still running");
  expect(still.isError).toBeUndefined();
});

test("a call with more than one of code, wait and cancel, or a field its kind ignores, is refused", SLOW, async ($, on) => {
  const k = await startTimed($, on, {});
  for (const input of [{ code: "1", wait: 1 }, { wait: 1, cancel: 1 }, { code: "1", cancel: 1 }]) {
    const r = await call($, input);
    expect(r.isError).toBe(true);
    expect(String(r.result)).toContain("one of code, wait or cancel");
  }
  expect(String((await call($, {})).result)).toContain("code, wait or cancel is required");
  // Fields that would be ignored are refused too, so the model doesn't think they took effect.
  for (const [input, says] of [[{ reset: true, wait: 1 }, "reset goes with code or alone"], [{ reset: true, cancel: 1 }, "reset goes with code or alone"], [{ code: "1", seconds: 5 }, "seconds goes with wait"], [{ seconds: 5 }, "seconds goes with wait"]] as const) {
    const r = await call($, input);
    expect(r.isError).toBe(true);
    expect(String(r.result)).toContain(says);
  }
  expect(k.paths()).not.toContain("/run");
  expect(k.paths()).not.toContain("/reset");
});

test("reset: false and null fields count as absent, since a model filling the schema may send them on every call", SLOW, async ($, on) => {
  const k = await startTimed($, on, { long: ends(1_000_000), quick: ends(0, "1") });
  void call($, { code: "long" });
  await k.advance(30_000);
  void call($, { code: "long" });
  await k.advance(30_000);
  const w = call($, { wait: 1, reset: false, seconds: 5, code: null, cancel: null });
  await k.advance(5000);
  expect(String((await w).result)).toContain("#1 is still running after 5 s of waiting");
  expect(String((await call($, { cancel: 2, reset: false, wait: null, seconds: null })).result)).toContain("#2 cancelled");
  const r = call($, { code: "quick", reset: false, wait: null, cancel: null, seconds: null });
  await k.advance(1);
  expect(String((await r).result)).toBe("=> 1");
  expect(k.paths()).not.toContain("/reset");
});

test("cancel stops a background script", SLOW, async ($, on) => {
  const k = await startTimed($, on, { long: ends(100_000), other: ends(100_000) });
  void call($, { code: "long" });
  await k.advance(30_000);
  // The model cancels in its turn; the result message follows at the turn's end.
  await $.turn.start({ turnId: "t1", text: "" } as any);
  const r = await call($, { cancel: 1 });
  expect(String(r.result)).toContain("#1 cancelled");
  expect(k.posts.find(p => p.path === "/cancel")?.body).toMatchObject({ cell: "k1" });
  await k.settle();
  expect(k.submits).toEqual([]);
  await $.turn.complete({ turnId: "t1", reason: "answer", answer: "" } as any);
  await k.settle();
  expect(k.submits.length).toBe(1);
  expect(k.submits[0]).toMatch(/^#1\b[\s\S]*Error: cancelled/);
  expect((await call($, { cancel: 1 })).isError).toBe(true); // already ended
  // The person stops one with /repl stop N; /repl jobs lists them.
  void call($, { code: "other" });
  await k.advance(30_000);
  expect((await $.command.run({ command: "repl", args: "jobs" } as any)).text).toMatch(/#1 cancelled[\s\S]*#2 running/);
  expect((await $.command.run({ command: "repl", args: "stop 2" } as any)).text).toContain("#2 cancelled");
  await k.settle();
  expect(k.posts.filter(p => p.path === "/cancel").map(p => p.body.cell)).toEqual(["k1", "k2"]);
  expect(k.submits.length).toBe(2);
  expect(k.submits[1]).toMatch(/^#2\b[\s\S]*cancelled/);
});

test("cancel during a host call: the script isn't answered, its message says cancelled, and the kernel's stop doesn't wait", SLOW, async ($, on) => {
  const gates: (() => void)[] = [];
  on("tool.call", { tool: "Bash" }, async () => (await new Promise<void>(r => gates.push(r)), { result: { stdout: "late" } as never, text: "late" }));
  const bash = { status: "call", callId: "c1", kind: "tool", payload: { tool: "Bash", args: { command: "make" } } };
  const k = await startTimed($, on, { build: { at: 1000, events: [bash, { status: "done", output: "", value: "built" }] } });
  void call($, { code: "build" });
  await k.advance(30_000);
  expect(String((await call($, { cancel: 1 })).result)).toContain("#1 cancelled");
  // Cancelled once: a second cancel, while its host call still runs, is refused.
  expect((await call($, { cancel: 1 })).isError).toBe(true);
  gates.shift()!();
  await k.settle();
  expect(k.paths().slice(k.paths().indexOf("/cancel"))).not.toContain("/resume");
  expect(k.submits.length).toBe(1);
  // Its host call was still running when it was stopped, so it is listed that way.
  expect(k.submits[0]).toMatch(/^#1 cancelled \(a repl script in the background\):\nError: cancelled\nTool calls at the stop:\n- Bash make: still running$/);
  // A cancelled script whose host call still runs doesn't hold the kernel's stop open.
  void call($, { code: "build" });
  await k.advance(30_000);
  await call($, { cancel: 2 });
  await $.session.end({} as any);
  expect(k.paths()).toContain("/stop");
  gates.shift()!();
});

test("a background script that ends normally after catching a refusal lists it in its result", SLOW, async ($, on) => {
  on("tool.call", { tool: "Bash" }, () => ({ deny: "no pushes" }));
  const bash = { status: "call", callId: "c1", kind: "tool", payload: { tool: "Bash", args: { command: "git push" } } };
  const k = await startTimed($, on, { long: { at: 35_000, events: [bash, { status: "done", output: "", value: "caught" }] } });
  void call($, { code: "long" });
  await k.advance(40_000);
  expect(k.submits.length).toBe(1);
  expect(k.submits[0]).toMatch(/^#1 finished[\s\S]*=> caught\nTool calls that were refused while this script ran:\n- Bash git push: no pushes$/);
});

test("a background script whose kernel is gone is delivered as an error that says the kernel was lost", SLOW, async ($, on) => {
  const k = await startTimed($, on, { long: ends(100_000) });
  void call($, { code: "long" });
  await k.advance(30_000);
  k.state.down = true;
  await k.advance(20_000);
  expect(k.submits.length).toBe(1);
  expect(k.submits[0]).toMatch(/^#1 failed[\s\S]*Error: the kernel was lost/);
});

test("a subagent's reset in its own kernel leaves the main session's background scripts running", { ...SLOW, options: { subagents: "own" } }, async ($, on) => {
  const k = await startTimed($, on, { long: ends(1_000_000) });
  void call($, { code: "long" });
  await k.advance(30_000);
  expect(String((await call($, { reset: true, agentId: "agent-a" })).result)).toBe("kernel reset");
  expect(k.paths()).not.toContain("/cancel");
  expect((await $.command.run({ command: "repl", args: "jobs" } as any)).text).toBe("#1 running");
});

// A 1 s threshold keeps the fake clock's timers few, so eight scripts fit in the test's time.
test("at most 8 background scripts at once", { ...SLOW, options: { backgroundAfterSeconds: 1 } }, async ($, on) => {
  const k = await startTimed($, on, { long: ends(1_000_000) });
  for (let i = 0; i < 8; i++) {
    void call($, { code: "long" });
    await k.advance(1000);
  }
  const runs = k.paths().filter(p => p === "/run").length;
  const r = await call($, { code: "long" });
  expect(r.isError).toBe(true);
  expect(String(r.result)).toMatch(/^8 repl scripts are already running, the most at once:/);
  expect(k.paths().filter(p => p === "/run").length).toBe(runs);
  // Once one is cancelled, a new script runs again.
  await call($, { cancel: 3 });
  void call($, { code: "long" });
  await k.settle();
  expect(k.paths().filter(p => p === "/run").length).toBe(runs + 1);
});

test("nine parallel calls: eight run and move to the background, the ninth is refused", { ...SLOW, options: { backgroundAfterSeconds: 1 } }, async ($, on) => {
  const k = await startTimed($, on, { long: ends(1_000_000) });
  // A subagent's call waits for its script, so it takes none of the eight.
  void call($, { code: "long", agentId: "agent-a" });
  await k.settle();
  // One assistant message with nine repl tool uses: Claude Code runs them side by side.
  const rs = Array.from({ length: 9 }, () => call($, { code: "long" }));
  await k.advance(1000);
  const results = (await Promise.all(rs)).map(r => String(r.result));
  expect(results.filter(t => /still running after 1 s/.test(t)).length).toBe(8);
  expect(results.filter(t => /^8 repl scripts are already running, the most at once:/.test(t)).length).toBe(1);
  expect(k.paths().filter(p => p === "/run").length).toBe(9);
});

test("no detach with the option off or in a subagent: the option off", { ...SLOW, options: { backgroundAfterSeconds: 0 } }, async ($, on) => {
  const k = await startTimed($, on, { long: ends(40_000, "40") });
  const r = call($, { code: "long" });
  await k.advance(40_000);
  expect(String((await r).result)).toBe("=> 40");
  expect(k.posts.every(p => p.body.waitMs === undefined)).toBe(true);
  expect(k.paths()).not.toContain("/sleep");
});

test("no detach with the option off or in a subagent: a subagent", SLOW, async ($, on) => {
  const k = await startTimed($, on, { long: ends(40_000, "40") });
  const r = call($, { code: "long", agentId: "agent-a" });
  await k.advance(40_000);
  expect(String((await r).result)).toBe("=> 40");
  expect(k.posts.every(p => p.body.waitMs === undefined)).toBe(true);
});

test("a background script that makes more than maxCalls host calls is stopped as in the foreground", { ...SLOW, options: { maxCalls: 2 } }, async ($, on) => {
  on("tool.call", { tool: "Read" }, () => ({ result: "x" as never, text: "x" }));
  const read = (n: number) => ({ status: "call", callId: `c${n}`, kind: "tool", payload: { tool: "Read", args: {} } });
  const k = await startTimed($, on, { calls: { at: 35_000, events: [read(1), read(2), read(3), { status: "done", output: "", value: "all" }] } });
  void call($, { code: "calls" });
  await k.advance(40_000);
  expect(k.submits.length).toBe(1);
  expect(k.submits[0]).toMatch(/^#1\b[\s\S]*Error: the script made more than 2 host calls and was stopped/);
  expect(k.posts.find(p => p.path === "/cancel")?.body).toMatchObject({ cell: "k1" });
});

test("session end and reset cancel background scripts", SLOW, async ($, on) => {
  const k = await startTimed($, on, { long: ends(1_000_000) });
  void call($, { code: "long" });
  await k.advance(30_000);
  const r = await call($, { reset: true });
  expect(String(r.result)).toContain("cancelled #1");
  const cancelAt = k.paths().indexOf("/cancel");
  expect(cancelAt).toBeGreaterThan(-1);
  expect(k.paths().indexOf("/reset")).toBeGreaterThan(cancelAt);
  expect(k.posts[cancelAt]!.body.cell).toBe("k1");
  // The person's /repl reset does the same.
  void call($, { code: "long" });
  await k.advance(30_000);
  expect((await $.command.run({ command: "repl", args: "reset" } as any)).text).toBe("kernel reset; cancelled #2");
  expect(k.posts.filter(p => p.path === "/cancel").map(p => p.body.cell)).toEqual(["k1", "k2"]);
  void call($, { code: "long" });
  await k.advance(30_000);
  await $.session.end({} as any);
  expect(k.posts.filter(p => p.path === "/cancel").map(p => p.body.cell)).toEqual(["k1", "k2", "k3"]);
  // The kernel stops at once: a cancelled job doesn't hold it open.
  expect(k.paths().indexOf("/stop")).toBeGreaterThan(k.paths().lastIndexOf("/cancel"));
  // The session is ending: its cancelled script sends no message.
  await k.settle();
  expect(k.submits.some(t => t.startsWith("#3"))).toBe(false);
});

const guide = async ($: any, on: On) => {
  on("env.get", () => ({ value: undefined }));
  on("tool.describe", () => ({ description: "short" }));
  on("tool.list", () => ({ value: [] }));
  await start($, on, () => ({ status: "done", output: "" }));
  return (await $.tool.describe({ tool: "mcp__code-mode__repl", description: "short", provider: { plugin: "code-mode", tier: "user" } } as any)).description as string;
};

test("the guide says a long call moves to the background, how to wait for it, stop it and read its result once", async ($, on) => {
  const d = await guide($, on);
  for (const t of ["still running after 30 s moves to the background", "a receipt that names it", "repl({ wait: n })", "repl({ cancel: n })", "arrives as a message", "delivered once", "At most 8 scripts run at once, waited for or in the background; a call past that is refused.", "A subagent's calls always wait"]) expect(d).toContain(t);
  expect(d).not.toContain("however long it runs");
});

test("the guide says how to keep a server running", async ($, on) => {
  const d = await guide($, on);
  for (const t of ["moves to a Claude Code background task and keeps running", "`exitCode` null", "`running` names the task (`taskId`) and the file its output streams to (`outputPath`)", "To start a server or a watcher, await it with a short `.timeout(3000)`", "running.outputPath", "Don't use `nohup`, `setsid` or `&`", "Claude Code can't show or stop what they start", "When background tasks are disabled", "a command that starts with `sleep` too, since `$` sends each command wrapped in `(cd … && …)`", "running?: { taskId: string; outputPath: string }"]) expect(d).toContain(t);
});

test("with backgroundAfterSeconds 0 the guide says a call waits for its script", { options: { backgroundAfterSeconds: 0 } }, async ($, on) => {
  const d = await guide($, on);
  expect(d).toContain("A call waits for its script to end, however long it runs.");
  expect(d).not.toContain("repl({ wait");
});

test("guide.ts, for a launcher's system prompt, takes the backgroundAfterSeconds the mod is given", () => {
  expect(systemGuide(["preferred"])).toBe(section("preferred", "shared", 30));
  expect(systemGuide([])).toBe(section("exclusive", "shared", 30));
  expect(systemGuide(["preferred", "90"])).toContain("still running after 90 s moves to the background");
  const off = systemGuide(["exclusive", "0"]);
  expect(off).toContain("A call waits for its script to end, however long it runs.");
  expect(off).not.toContain("repl({ wait");
});

// A script's own running time (issue 54): the drive loop cancels a script past `timeout`, not counting its host calls.

/** A script that never ends: it awaits a promise nobody settles. */
const forever = { at: 1e12, events: [{ status: "done", output: "", value: "never" }] };
const overTime = (s: number) => `Error: the script ran longer than ${s} s (time in tool calls not counted)`;

test("a script past its timeout is cancelled", SLOW, async ($, on) => {
  const k = await startTimed($, on, { forever });
  let returned = false;
  const r = call($, { code: "forever", timeout: 5 }).then((x: any) => ((returned = true), x));
  await k.advance(4999);
  expect(returned).toBe(false);
  await k.advance(1);
  expect(returned).toBe(true);
  expect((await r).isError).toBe(true);
  expect(String((await r).result)).toBe(overTime(5));
  expect(k.posts.find(p => p.path === "/cancel")?.body).toMatchObject({ cell: "k1" });
});

test("time in host calls doesn't count towards the timeout", SLOW, async ($, on) => {
  let release!: () => void;
  on("tool.call", { tool: "Bash" }, async () => (await new Promise<void>(r => (release = r)), { result: { stdout: "ok" } as never, text: "ok" }));
  const bash = { status: "call", callId: "c1", kind: "tool", payload: { tool: "Bash", args: { command: "npm test" } } };
  // 1 s of its own, a 10 s test run, then it waits forever: its own clock runs out 4 s after the test run.
  const k = await startTimed($, on, { tests: { at: 1000, events: [bash] } });
  k.after(11_000, () => release());
  let returned = false;
  const r = call($, { code: "tests", timeout: 5 }).then((x: any) => ((returned = true), x));
  await k.advance(14_999);
  expect(returned).toBe(false);
  expect(k.paths()).not.toContain("/cancel");
  expect(k.paths()).toContain("/resume");
  await k.advance(1);
  expect(String((await r).result)).toBe(`${overTime(5)}\nTool calls at the stop:\n- Bash npm test: finished`);
});

test("a background script's timeout counts from its start and arrives as its failed result", SLOW, async ($, on) => {
  const k = await startTimed($, on, { forever });
  const r = call($, { code: "forever", timeout: 40 });
  await k.advance(30_000);
  expect(String((await r).result)).toMatch(/^#1 is still running/);
  await k.advance(9999);
  expect(k.submits).toEqual([]);
  await k.advance(1);
  expect(k.submits).toEqual([`#1 failed (a repl script in the background):\n${overTime(40)}`]);
  expect(k.posts.find(p => p.path === "/cancel")?.body).toMatchObject({ cell: "k1" });
});

test("scriptTimeoutSeconds sets the default timeout; a call's own timeout, 0 for none, overrides it", { ...SLOW, options: { scriptTimeoutSeconds: 5 } }, async ($, on) => {
  const k = await startTimed($, on, { forever, quick: ends(20_000, "20") });
  const r = call($, { code: "forever" });
  await k.advance(5000);
  expect(String((await r).result)).toBe(overTime(5));
  const longer = call($, { code: "forever", timeout: 8 });
  await k.advance(8000);
  expect(String((await longer).result)).toBe(overTime(8));
  const none = call($, { code: "quick", timeout: 0 });
  await k.advance(20_000);
  expect(String((await none).result)).toBe("=> 20");
  // A script the person runs with /repl takes the default too.
  const typed = $.command.run({ command: "repl", args: "forever" } as any);
  await k.advance(5000);
  expect((await typed).text).toBe(overTime(5));
});

test("a failed agent() spawn takes none of the script's time: its timeout still runs out", SLOW, async ($, on) => {
  // The kit's agent.spawn gives no agent id, so the spawn fails at once and the script waits on.
  const spawn = { status: "call", callId: "c1", kind: "agent", payload: { prompt: "p" } };
  const k = await startTimed($, on, { spawns: { at: 1000, events: [spawn] } });
  let returned = false;
  const r = call($, { code: "spawns", timeout: 5 }).then((x: any) => ((returned = true), x));
  await k.advance(4999);
  expect(returned).toBe(false);
  await k.advance(1);
  expect(String((await r).result)).toMatch(new RegExp(`^${overTime(5).replace(/[()]/g, "\\$&")}\nTool calls at the stop:\n- agent p: failed`));
});

test("timeout is a number of seconds that goes with code; null counts as absent", SLOW, async ($, on) => {
  const k = await startTimed($, on, { quick: ends(0, "1") });
  for (const [input, says] of [[{ code: "quick", timeout: -1 }, "timeout is a number of seconds"], [{ code: "quick", timeout: "5" }, "timeout is a number of seconds"], [{ wait: 1, timeout: 5 }, "timeout goes with code"], [{ timeout: 5 }, "timeout goes with code"]] as const) {
    const r = await call($, input);
    expect(r.isError).toBe(true);
    expect(String(r.result)).toContain(says);
  }
  expect(k.paths()).not.toContain("/run");
  const r = call($, { code: "quick", timeout: null });
  await k.advance(1);
  expect(String((await r).result)).toBe("=> 1");
});

test("the schema and the guide describe timeout", async ($, on) => {
  const registered: any[] = [];
  await start($, on, () => ({ status: "done", output: "" }), registered);
  expect(registered[0].inputSchema.properties.timeout).toMatchObject({ type: "number" });
  expect(registered[0].inputSchema.properties.timeout.description).toContain("seconds");
  const d = section("preferred");
  expect(registered[0].inputSchema.properties.timeout.description).toEndWith("Default: no limit");
  for (const t of ["`timeout`", "own running time", "tool calls", "doesn't count", "It can't stop a loop that never awaits."]) expect(d).toContain(t);
  expect(d).not.toContain("Without `timeout`");
  expect(section("preferred", "shared", 30, 120)).toContain("Without `timeout`, a script stops after 120 s");
  expect(systemGuide(["preferred", "30", "120"])).toBe(section("preferred", "shared", 30, 120));
});

test("a host call that fails takes none of the script's time either", SLOW, async ($, on) => {
  let release!: () => void;
  on("tool.call", { tool: "Bash" }, async () => { await new Promise<void>(r => (release = r)); throw new Error("the build broke"); });
  const bash = { status: "call", callId: "c1", kind: "tool", payload: { tool: "Bash", args: { command: "make" } } };
  const k = await startTimed($, on, { builds: { at: 1000, events: [bash] } });
  k.after(11_000, () => release());
  let returned = false;
  const r = call($, { code: "builds", timeout: 5 }).then((x: any) => ((returned = true), x));
  await k.advance(14_999);
  expect(returned).toBe(false);
  await k.advance(1);
  expect(String((await r).result)).toBe(`${overTime(5)}\nTool calls at the stop:\n- Bash make: failed`);
});

test("with scriptTimeoutSeconds set, the tool's guide says when a script stops", { options: { scriptTimeoutSeconds: 120 } }, async ($, on) => {
  expect(await guide($, on)).toContain("Without `timeout`, a script stops after 120 s; `timeout: 0` sets no limit.");
});

test("with scriptTimeoutSeconds set, the schema names it as timeout's default", { options: { scriptTimeoutSeconds: 120 } }, async ($, on) => {
  const registered: any[] = [];
  await start($, on, () => ({ status: "done", output: "" }), registered);
  expect(registered[0].inputSchema.properties.timeout.description).toEndWith("Default: 120");
});

// Pictures (#56), behind the showPictures setting (off by default): a picture a script's Read returns reaches
// the model with the call's result, as an image block after the text, at most 8 a script and none when the
// script throws (Claude Code's own caps).
const PICTURES = { options: { showPictures: true } };
/** A Read that answers each path with an image whose bytes name the path, as core's Read of an image does; a .jpg is a JPEG. */
const readsPictures = (on: On) =>
  on("tool.call", { tool: "Read" }, ($, e) => ({ result: { type: "image", file: { base64: `png:${e.file_path}`, type: String(e.file_path).endsWith(".jpg") ? "image/jpeg" : "image/png", originalSize: 3 } } as never, text: "" }));
const read = (i: number, file_path = `/repo/${i}.png`, tool = "Read") => ({ status: "call", callId: `c${i}`, kind: "tool", payload: { tool, args: { file_path } } });
/** A script that reads `n` pictures, one host call each, then ends with `last`; set both again for the next script. */
const readsN = (n: number, last: Ev) => {
  const s = { n, last, i: 0 };
  const script = (path: string) => (path === "/run" || path === "/resume" ? (s.i < s.n ? read(++s.i) : s.last) : { ok: true });
  return Object.assign(script, { next: (n: number, last: Ev) => Object.assign(s, { n, last, i: 0 }) });
};
/** A script that makes the given host calls in order, then ends with `last`. */
const calls = (list: Ev[], last: Ev) => {
  let i = 0;
  return (path: string) => (path === "/run" || path === "/resume" ? (i < list.length ? list[i++]! : last) : { ok: true });
};
const picture = (path: string, media_type = "image/png") => ({ type: "image", source: { type: "base64", media_type, data: `png:${path}` } });
const runIt = ($: any) => $.tool.call({ tool: "mcp__code-mode__repl", code: "the script" });

test("a picture read in a script is part of the result", PICTURES, async ($, on) => {
  readsPictures(on);
  const script = readsN(10, { status: "done", output: "", value: "10" });
  await start($, on, script);
  const r: any = await runIt($);
  expect(r.isError).toBeUndefined();
  // The text first, then the first eight pictures in the order the script read them; the ninth and tenth are a note.
  expect(r.content[0]).toEqual({ type: "text", text: String(r.result) });
  expect(r.content.slice(1)).toEqual([1, 2, 3, 4, 5, 6, 7, 8].map(i => picture(`/repo/${i}.png`)));
  expect(String(r.result)).toBe("=> 10\n2 more pictures read in this script are not shown: at most 8 a script.");
  // A script that reads pictures, past the cap too, and then throws returns no picture and no note of them.
  script.next(9, { status: "error", output: "", error: "Error: boom" });
  const thrown: any = await runIt($);
  expect(thrown.isError).toBe(true);
  expect(thrown.content).toBeUndefined();
  expect(String(thrown.result)).toMatch(/^Error: Error: boom\nTool calls at the stop:\n- Read \/repo\/1.png: finished\n/);
  expect(String(thrown.result)).not.toContain("picture");
});

test("the note counts pictures past the cap in two and three digits", PICTURES, async ($, on) => {
  readsPictures(on);
  const script = readsN(18, { status: "done", output: "", value: "1" });
  await start($, on, script);
  expect(String((await runIt($)).result)).toBe("=> 1\n10 more pictures read in this script are not shown: at most 8 a script.");
  script.next(108, { status: "done", output: "", value: "1" });
  expect(String((await runIt($)).result)).toBe("=> 1\n100 more pictures read in this script are not shown: at most 8 a script.");
  script.next(9, { status: "done", output: "", value: "1" });
  expect(String((await runIt($)).result)).toBe("=> 1\n1 more picture read in this script is not shown: at most 8 a script.");
});

test("a picture keeps its own media type", PICTURES, async ($, on) => {
  readsPictures(on);
  await start($, on, calls([read(1, "/repo/1.jpg")], { status: "done", output: "", value: "1" }));
  expect((await runIt($) as any).content).toEqual([{ type: "text", text: "=> 1" }, picture("/repo/1.jpg", "image/jpeg")]);
});

test("only a Read's whole image record is shown: another tool's image, a failed Read and a partial record are not", PICTURES, async ($, on) => {
  // Any of these in `content` would make the engine drop every block, the good picture's too.
  const odd: Record<string, object> = {
    "/repo/failed.png": { isError: true, result: { type: "image", file: { base64: "AAA", type: "image/png" } } },
    "/repo/partial.png": { result: { type: "image", file: { type: "image/png" } } },
    "/repo/untyped.png": { result: { type: "image", file: { base64: "AAA" } } },
    "/repo/doc.pdf": { result: { type: "pdf", file: { filePath: "/repo/doc.pdf", base64: "AAA", type: "application/pdf", originalSize: 3 } } },
  };
  on("tool.call", { tool: "Read" }, ($, e) => ({ ...(odd[String(e.file_path)] ?? { result: { type: "image", file: { base64: `png:${e.file_path}`, type: "image/png", originalSize: 3 } } }), text: "" }) as never);
  on("tool.call", { tool: "mcp__shots__take" }, () => ({ result: { type: "image", url: "https://example.test/a.png" } as never, text: "" }));
  on("tool.call", { tool: "mcp__shots__file" }, () => ({ result: { type: "image", file: { base64: "AAA", type: "image/png" } } as never, text: "" }));
  const list = [read(1, "/a", "mcp__shots__take"), read(2, "/b", "mcp__shots__file"), read(3, "/repo/failed.png"), read(4, "/repo/partial.png"), read(5, "/repo/untyped.png"), read(7, "/repo/doc.pdf"), read(6)];
  await start($, on, calls(list, { status: "done", output: "", value: "1" }));
  const r: any = await runIt($);
  expect(r.content).toEqual([{ type: "text", text: String(r.result) }, picture("/repo/6.png")]);
});

test("a result whose text is over 50,000 characters says its pictures are not shown, at repl and at wait", { ...PICTURES, ...SLOW }, async ($, on) => {
  readsPictures(on);
  // Beside a picture the engine takes at most 50,000 characters of text, and past them drops every block.
  const at = (n: number) => ({ status: "done", output: "", value: "x".repeat(n - 3) });
  const k = await startTimed($, on, {
    fits: { at: 1000, events: [read(1), at(50_000)] },
    over: { at: 1000, events: [read(1), read(2), at(50_001)] },
    // At wait, the head line counts too: this text fits alone, not after "#1 finished …".
    waited: { at: 40_000, events: [read(1), at(49_990)] },
  });
  const run = async (code: string) => {
    const r = call($, { code });
    await k.advance(1000);
    return r;
  };
  const fits: any = await run("fits");
  expect(fits.content).toEqual([{ type: "text", text: String(fits.result) }, picture("/repo/1.png")]);
  const over: any = await run("over");
  expect(over.content).toBeUndefined();
  expect(String(over.result)).toEndWith("x\n2 pictures read in this script are not shown: the result text is over 50,000 characters.");
  void call($, { code: "waited" });
  await k.advance(30_000);
  const w: any = call($, { wait: 1 });
  await k.advance(10_000);
  const waited = await w;
  expect(waited.content).toBeUndefined();
  expect(String(waited.result)).toMatch(/^#1 finished \(a repl script in the background\):\n=> x+\n1 picture read in this script is not shown: the result text is over 50,000 characters\.$/);
});

test("/repl, typed by the person, says the pictures its script read are not shown there", PICTURES, async ($, on) => {
  readsPictures(on);
  const script = readsN(1, { status: "done", output: "", value: "1" });
  await start($, on, script);
  const run = () => $.command.run({ command: "repl", args: "the script", origin: { kind: "composer" }, presentation: { isFullscreen: false, columns: 80 } } as any);
  expect((await run()).text).toBe("=> 1\n1 picture read in this script is not shown here: only a repl call's result carries pictures, so read it in a script again to see it.");
  // Past the cap, it counts every picture read, not just the eight a call would show.
  script.next(10, { status: "done", output: "", value: "1" });
  expect((await run()).text).toBe("=> 1\n10 pictures read in this script are not shown here: only a repl call's result carries pictures, so read it in a script again to see it.");
});

test("a result with no picture carries no content blocks", PICTURES, async ($, on) => {
  // A whole Read record: the kit checks a hook's answer against Read's output schema, as core does.
  on("tool.call", { tool: "Read" }, ($, e) =>
    String(e.file_path).endsWith(".png")
      ? { result: { type: "image", file: { base64: `png:${e.file_path}`, type: "image/png", originalSize: 3 } } as never, text: "" }
      : { result: { type: "text", file: { filePath: e.file_path, content: "hi", numLines: 1, startLine: 1, totalLines: 1 } } as never, text: "hi" });
  let reads: string[] = ["/repo/1.txt"];
  let i = 0;
  await start($, on, path => (path === "/run" || path === "/resume" ? (i < reads.length ? read(i, reads[i++]) : { status: "done", output: "", value: "1" }) : { ok: true }));
  const r: any = await runIt($);
  expect(r.content).toBeUndefined();
  expect(String(r.result)).toBe("=> 1");
  // Beside a picture, a text file's read adds no block: the picture alone follows the text.
  reads = ["/repo/1.txt", "/repo/2.png"];
  i = 0;
  const mixed: any = await runIt($);
  expect(mixed.content).toEqual([{ type: "text", text: "=> 1" }, picture("/repo/2.png")]);
});

test("a background script's pictures come with wait, and its message says they can't be shown there", { ...PICTURES, ...SLOW }, async ($, on) => {
  readsPictures(on);
  const ten = Array.from({ length: 10 }, (_, i) => read(i + 1, `/repo/d${i + 1}.png`));
  const k = await startTimed($, on, {
    a: { at: 40_000, events: [read(1, "/repo/a.png"), { status: "done", output: "", value: "a" }] },
    b: { at: 40_000, events: [read(1, "/repo/b.png"), { status: "done", output: "", value: "b" }] },
    c: { at: 40_000, events: [read(1, "/repo/c.png"), { status: "error", output: "", error: "Error: boom" }] },
    d: { at: 40_000, events: [...ten, { status: "done", output: "", value: "d" }] },
  });
  void call($, { code: "a" });
  await k.advance(30_000);
  const w: any = call($, { wait: 1 });
  await k.advance(10_000);
  const waited = await w;
  expect(String(waited.result)).toMatch(/^#1\b[\s\S]*=> a$/);
  expect(waited.content).toEqual([{ type: "text", text: String(waited.result) }, picture("/repo/a.png")]);
  void call($, { code: "b" });
  await k.advance(60_000);
  expect(k.submits.length).toBe(1);
  expect(k.submits[0]).toMatch(/^#2\b[\s\S]*=> b\n1 picture read in this script is not shown here: only a repl call's result carries pictures, so read it in a script again to see it\.$/);
  // A background script that threw: its wait carries no picture either.
  void call($, { code: "c" });
  await k.advance(30_000);
  const wc: any = call($, { wait: 3 });
  await k.advance(10_000);
  const failed = await wc;
  expect(String(failed.result)).toMatch(/^#3 failed\b[\s\S]*Error: boom/);
  expect(failed.content).toBeUndefined();
  // Past the cap, the message counts every picture the script read.
  void call($, { code: "d" });
  await k.advance(60_000);
  expect(k.submits.length).toBe(2);
  expect(k.submits[1]).toMatch(/^#4\b[\s\S]*=> d\n10 pictures read in this script are not shown here: only a repl call's result carries pictures/);
});

test("repl runs once the call is allowed: a call the permission check denies runs no script", PICTURES, async ($, on) => {
  const posts = await start($, on, () => ({ status: "done", output: "", value: "ran" }), [], undefined, () => ({ decision: "deny", reason: "a rule", rule: "mcp__code-mode__repl" }));
  const r: any = await $.tool.call({ tool: "mcp__code-mode__repl", code: "'ran'" });
  expect(r.deny ?? r.result).toContain("a rule");
  expect(posts.map(p => p.path)).not.toContain("/run");
});

test("only the mode's own ask on repl is allowed: a rule's, a hook's, a plugin's, a setting's or the organization's ask stands, as does a deny and any other tool's ask", PICTURES, async ($, on) => {
  // Core's verdict, beneath the mod.
  let verdict: any = { decision: "ask", reason: "default mode" };
  await start($, on, () => ({ status: "done", output: "" }), [], undefined, () => verdict);
  const check = (tool = "mcp__code-mode__repl") => $.tool.check({ tool, code: "1" } as any);
  expect((await check()).decision).toBe("allow");
  // Bash's ask is the mode's own too, and code-mode leaves it alone.
  expect((await check("Bash")).decision).toBe("ask");
  for (const behind of [{ rule: "mcp__code-mode__repl" }, { hook: "PreToolUse" }, { plugin: "another-mod" }, { setting: "permissions.blockReadsOutsideWorkingDirectories" }]) {
    verdict = { decision: "ask", reason: "asked", ...behind };
    expect([behind, (await check()).decision]).toEqual([behind, "ask"]);
  }
  // The kit drops a hook's own ceiling, since the engine sets it, so the organization's ask goes to the hook itself.
  let hook: any;
  register(((name: string, _m: unknown, handler?: unknown) => void (name === "tool.check" && (hook = handler))) as never, { showPictures: true } as never);
  expect((await hook({}, { tool: "mcp__code-mode__repl", input: {} }, async () => ({ decision: "ask", reason: "asked", ceiling: "ask" }))).decision).toBe("ask");
  expect((await hook({}, { tool: "mcp__code-mode__repl", input: {} }, async () => ({ decision: "ask", reason: "default mode" }))).decision).toBe("allow");
  verdict = { decision: "deny", reason: "a rule", rule: "mcp__code-mode__repl" };
  expect(await check()).toMatchObject({ decision: "deny", rule: "mcp__code-mode__repl" });
  // The mode's own deny (dontAsk mode's, say) stands too.
  verdict = { decision: "deny", reason: "don't ask mode" };
  expect((await check()).decision).toBe("deny");
});

test("the guide says how to look at a picture from a script, and the caps", PICTURES, async ($, on) => {
  const d = await guide($, on);
  for (const t of ["To look at a picture or a screenshot", "await tools.Read({ file_path })", "up to 8 pictures a script", "none if the script throws", "a result that arrives as a message shows none"]) expect(d).toContain(t);
});

test("with showPictures off, as by default, repl is as before pictures: answered at tool.call, nothing at tool.run or tool.check, no picture or note, and the guide says nothing of pictures", async ($, on) => {
  const hooks = (options: object) => {
    const seen: string[] = [];
    register(((name: string, match: unknown, handler?: unknown) => void (handler && (match as { tool?: string }).tool === "mcp__code-mode__repl" && seen.push(name))) as never, options as never);
    return seen;
  };
  expect(hooks({})).toEqual(["tool.describe", "tool.call"]);
  expect(hooks({ showPictures: false })).toEqual(["tool.describe", "tool.call"]);
  expect(hooks({ showPictures: true })).toEqual(["tool.describe", "tool.check", "tool.run"]);
  readsPictures(on);
  const d = await guide($, on);
  expect(d).not.toContain("picture");
  const r: any = await runIt($);
  expect(r).toEqual({ result: "(no output)" });
  expect(systemGuide(["exclusive"])).not.toContain("picture");
  expect(systemGuide(["exclusive", "30", "0", "true"])).toContain("To look at a picture or a screenshot");
});

test("with showPictures off, a script's pictures are neither shown nor noted, at repl or /repl", async ($, on) => {
  readsPictures(on);
  const script = readsN(10, { status: "done", output: "", value: "10" });
  await start($, on, script);
  const r: any = await runIt($);
  expect(r).toEqual({ result: "=> 10" });
  script.next(1, { status: "done", output: "", value: "1" });
  expect((await $.command.run({ command: "repl", args: "the script", origin: { kind: "composer" }, presentation: { isFullscreen: false, columns: 80 } } as any)).text).toBe("=> 1");
});

/** One script that calls `tool` once under `verdict`: whether the call ran, what the script got, and what was asked. Several answers go to
 *  one question each. A question over 2,000 characters is refused, as Claude Code does. */
async function underRule($: any, on: On, tool: string, args: object, verdict: (e: any) => any, ...answers: string[]) {
  const got = { ran: false, asked: "", options: [] as string[], result: "", value: undefined as any };
  on("tool.call", ($, e: any, next) => {
    if (e.tool === tool) return (got.ran = true), { result: "ran" as never, text: "ran" };
    if (e.tool !== "AskUserQuestion") return next(e);
    const q = e.questions[0].question, answer = answers.shift();
    if (q.length > 2000) return { deny: "too long" };
    got.asked += q;
    got.options.push(e.questions[0].options.map((o: any) => o.label).join("/"));
    return answer === undefined ? { deny: "nobody to ask" } : ({ result: { questions: e.questions, answers: { [q]: answer } } as never, text: answer });
  });
  // The mod's check comes first and gets the verdict. The kit's own check inside $.tool.call, which a session
  // doesn't apply to a mod's calls, comes after and is allowed.
  let checks = 0;
  const check = (e: any) => (e.tool === tool && checks++ === 0 ? verdict(e) : { decision: "allow" });
  const posts = await start($, on, path => (path === "/run" ? { status: "call", callId: "c1", kind: "tool", payload: { tool, args } } : { status: "done", output: "", value: "end" }), [], undefined, check);
  got.result = String((await $.tool.call({ tool: "mcp__code-mode__repl", code: "…" })).result);
  got.value = posts.find(p => p.path === "/resume")!.body.value;
  return got;
}

test("a deny rule refuses a script's call, naming the rule", async ($, on) => {
  const seen: any[] = [];
  const got = await underRule($, on, "Bash", { command: "whoami" }, e => (seen.push(e.input), { decision: "deny", rule: "Bash(whoami:*)" }));
  expect(seen).toEqual([{ command: "whoami" }]);
  expect(got.ran).toBe(false);
  expect(got.value).toEqual({ isError: true, text: "denied: the permission rule Bash(whoami:*) denies it" });
  expect(got.result).toContain("- Bash whoami: the permission rule Bash(whoami:*) denies it");
});

test("a verdict no rule decided doesn't stop a script's call", async ($, on) => {
  const got = await underRule($, on, "Bash", { command: "touch a" }, () => ({ decision: "ask", reason: "the mode asks" }));
  expect([got.ran, got.asked]).toEqual([true, ""]);
});

test("a check that fails refuses the call", async ($, on) => {
  const got = await underRule($, on, "Bash", { command: "ls" }, () => { throw new Error("no verdict"); });
  expect(got.ran).toBe(false);
  expect(got.value).toBe(undefined);
});

test("an ask rule asks the person, showing the whole command, and Allow runs the call", async ($, on) => {
  const got = await underRule($, on, "Bash", { command: "git push", description: "tidy up" }, () => ({ decision: "ask", rule: "Bash(git push:*)" }), "Allow");
  expect(got.asked).toContain("git push");
  expect(got.asked).toContain("Bash(git push:*)");
  expect(got.ran).toBe(true);
});

test("an ask rule refuses the call on any other answer, and passes on what the person typed", async ($, on) => {
  const got = await underRule($, on, "mcp__mail__send", { to: "a@example.com" }, () => ({ decision: "ask", rule: "mcp__mail__send" }), "use a draft");
  expect(got.asked).toContain("a@example.com");
  expect(got.ran).toBe(false);
  expect(got.value.text).toBe("denied: the person declined it (permission rule mcp__mail__send): use a draft");
});

test("Deny refuses the call", async ($, on) => {
  const got = await underRule($, on, "Bash", { command: "git push" }, () => ({ decision: "ask", rule: "Bash(git push:*)" }), "Deny");
  expect(got.asked).toContain("git push");
  expect(got.ran).toBe(false);
  expect(got.value.text).toBe("denied: the person declined it (permission rule Bash(git push:*))");
});

test("the question shows a call's whole input", async ($, on) => {
  const mail = await underRule($, on, "mcp__mail__send", { body: "x".repeat(1700), to: "last@example.com" }, () => ({ decision: "ask", rule: "mcp__mail__send" }), "Allow");
  expect(mail.asked).toContain("last@example.com");
  expect(mail.ran).toBe(true);
});

test("the question shows a command's other fields", async ($, on) => {
  const got = await underRule($, on, "Bash", { command: "git push", dangerouslyDisableSandbox: true }, () => ({ decision: "ask", rule: "Bash(git push:*)" }), "Allow");
  expect(got.asked).toContain("dangerouslyDisableSandbox");
});

const long = { body: Array.from({ length: 900 }, (_, i) => i).join(" "), to: "last@example.com" };
const askMail = () => ({ decision: "ask", rule: "mcp__mail__send" });

test("a long input is asked about in parts, and only the last one offers Allow", async ($, on) => {
  const got = await underRule($, on, "mcp__mail__send", long, askMail, "Show more", "Allow");
  expect(got.options).toEqual(["Show more/Deny", "Allow/Deny"]);
  expect(got.asked.replace(/\nShow the next part\?A repl script.*part 2 of 2:\n/, "")).toContain(JSON.stringify(long, null, 1));
  expect(got.ran).toBe(true);
});

// One of the two puts the break inside an emoji, wherever the question's own text ends.
for (const lead of ["", "x"])
  test(`a break between parts never cuts a character in half (${lead ? "odd" : "even"} offset)`, async ($, on) => {
    const got = await underRule($, on, "mcp__mail__send", { body: lead + "😀".repeat(1200) }, askMail, "Show more", "Allow");
    expect(got.options.length).toBe(2);
    expect(got.asked.match(/😀/gu)?.length).toBe(1200);
    expect(got.ran).toBe(true);
  });

test("Deny on a part of a long input refuses the call", async ($, on) => {
  const got = await underRule($, on, "mcp__mail__send", long, askMail, "Deny", "Allow");
  expect([got.ran, got.options.length]).toEqual([false, 1]);
});

test("an allow rule runs the call with no question", async ($, on) => {
  const got = await underRule($, on, "Bash", { command: "ls" }, () => ({ decision: "allow", rule: "Bash(ls:*)" }));
  expect([got.ran, got.asked]).toEqual([true, ""]);
});

test("an input field named tool can't switch the call to another tool", async ($, on) => {
  const checked: string[] = [];
  const got = await underRule($, on, "mcp__mail__send", { tool: "mcp__mail__read" }, e => (checked.push(e.tool), { decision: "allow" }));
  expect([got.ran, checked, got.value]).toEqual([false, [], undefined]);
  expect(got.result).toContain("end");
});

test("an ask rule refuses the call where nobody can be asked", async ($, on) => {
  const got = await underRule($, on, "Bash", { command: "git push" }, () => ({ decision: "ask", rule: "Bash(git push:*)" }));
  expect(got.ran).toBe(false);
  expect(got.value.text).toContain("nobody answered");
});

test("exclusive mode's denial of a whole built-in lets a script's call through", async ($, on) => {
  on("tool.list", () => ({ value: [] }));
  expect((await underRule($, on, "Bash", { command: "ls" }, () => ({ decision: "deny", rule: "Bash" }))).ran).toBe(true);
});

const HIDDEN = ["Bash", "Read", "Edit", "Write", "Glob", "Grep", "NotebookEdit", "WebFetch", "WebSearch"];
const offered = async ($: any, on: any) => {
  on("tool.offer", (_: any, e: any) => ({ isOffered: e.tool !== "Skill" })); // the engine hides Skill, whatever the mode
  await start($, on, () => ({ status: "done", output: "" }));
  const ask = async (tool: string) => (await $.tool.offer({ tool, provider: "core", for: "list" })).isOffered;
  return Object.fromEntries(await Promise.all([...HIDDEN, "Agent", "Skill", "mcp__code-mode__repl"].map(async t => [t, await ask(t)])));
};

test("mode exclusive offers the model none of the nine built-ins, and the rest as before", { options: { mode: "exclusive" } }, async ($, on) => {
  const got = await offered($, on);
  expect(HIDDEN.filter(t => got[t])).toEqual([]);
  expect([got.Agent, got["mcp__code-mode__repl"], got.Skill]).toEqual([true, true, false]);
});

for (const mode of ["auto", "preferred"])
  test(`mode ${mode} hides nothing`, { options: { mode } }, async ($, on) => {
    const got = await offered($, on);
    expect(Object.keys(got).filter(t => !got[t])).toEqual(["Skill"]);
  });

test("exclusive mode still refuses a denied tool it doesn't hide", async ($, on) => {
  on("tool.list", () => ({ value: [] }));
  expect((await underRule($, on, "mcp__mail__send", {}, () => ({ decision: "deny", rule: "mcp__mail__send" }))).value.text).toBe("denied: the permission rule mcp__mail__send denies it");
});

test("outside exclusive mode a denial of a whole built-in holds", async ($, on) => {
  on("tool.list", () => ({ value: ["Bash", "Read", "Edit"].map(name => ({ name, description: "", mcp: false })) }));
  expect((await underRule($, on, "WebFetch", { url: "https://example.com" }, () => ({ decision: "deny", rule: "WebFetch" }))).value.text).toBe("denied: the permission rule WebFetch denies it");
});

/** Start a session whose one script outlives the 30 s threshold, on a clock only the kernel's waits move.
 *  Returns the receipt and the time each later call took. */
async function background($: any, on: On, isInteractive: boolean) {
  let now = 0;
  const registered: any[] = [];
  on("session.id", () => ({ value: "session-one" }));
  on("tool.register", (_$, e) => (registered.push(e), { value: { tool: `mcp__code-mode__${e.name}` } }));
  on("command.register", (_$, e) => ({ value: { command: e.name } }));
  on("process.spawn", async function* (_$, e) {
    if (!e.argv.some((a: string) => a.endsWith("find-bun.sh"))) await new Promise(() => {});
    yield { stream: "stdout", text: "/usr/bin/bun\n" } as never;
    return { value: { code: 0, signal: null } };
  });
  on("clock.sleep", () => ({ value: undefined }));
  on("clock.now", () => ({ value: now }));
  on("session.cwd", () => ({ value: "/repo" }));
  on("http.fetch", async (_$, e) => {
    const path = new URL(e.url).pathname;
    if (path === "/sleep") now += JSON.parse(String(e.init?.body)).ms;
    if (path === "/run") now += 31_000;
    if (path === "/next") await new Promise(() => {}); // the script never ends
    return { value: { status: 200, ok: true, headers: {}, text: JSON.stringify(path === "/run" ? { status: "wait", cell: "c" } : { ok: true }) } };
  });
  on("session.start", (_$, e) => ({ cwd: e.cwd }));
  await $.session.start({ cwd: "/repo", surface: null, isInteractive });
  const receipt = String((await $.tool.call({ tool: "mcp__code-mode__repl", code: "await sleep(1e9)" })).result);
  const wait = async (input: { seconds?: number; agentId?: string } = {}) => {
    const from = now;
    const text = String((await $.tool.call({ tool: "mcp__code-mode__repl", wait: 1, ...input } as any)).result);
    return { text, took: (now - from) / 1000 };
  };
  return { receipt, wait, schema: registered[0].inputSchema.properties.seconds.description as string };
}

test("in an interactive session a wait lasts the threshold by default and at most, and says when it capped seconds", async ($, on) => {
  const { wait } = await background($, on, true);
  const plain = await wait();
  expect(plain.took).toBe(30);
  expect(plain.text).not.toContain("capped");
  const long = await wait({ seconds: 600 });
  expect(long.took).toBe(30);
  expect(long.text).toContain("`seconds` was capped: a wait here takes at most 30 s");
  expect((await wait({ seconds: 5 })).took).toBe(5);
});

test("in an interactive session the receipt, the still-running line and the schema say to end the turn", async ($, on) => {
  const { receipt, wait, schema } = await background($, on, true);
  for (const text of [receipt, (await wait()).text]) expect(text).toContain("end your turn (do not call `wait` in a loop)");
  expect(receipt).not.toContain("To wait for it");
  expect(schema).toContain("default and most: 30");
});

test("under -p a wait is as long as asked, since ending the turn would drop the result", async ($, on) => {
  const { receipt, wait, schema } = await background($, on, false);
  expect((await wait()).took).toBe(300);
  expect((await wait({ seconds: 600 })).took).toBe(600);
  expect(receipt).toContain("To wait for it, call repl({ wait: 1 })");
  expect((await wait()).text).toContain("wait again with repl({ wait: 1 })");
  expect(schema).toContain("default 300");
});

test("a subagent's wait is not capped", async ($, on) => {
  const { wait } = await background($, on, true);
  const r = await wait({ seconds: 600, agentId: "a1" });
  expect(r.took).toBe(600);
  expect(r.text).toContain("wait again");
});

test("with backgrounding off no call detaches and the wait default stays", { options: { backgroundAfterSeconds: 0 } }, async ($, on) => {
  const registered: any[] = [];
  await start($, on, () => ({ status: "done", output: "", value: "1" }), registered);
  expect(registered[0].inputSchema.properties.seconds.description).toContain("default 300");
});

test("the guide says to end the turn, except for a headless or backgrounding-off session", () => {
  expect(section("preferred")).toContain("end your turn (do not call `wait` in a loop)");
  expect(section("preferred")).toContain("A `wait` lasts at most 30 s");
  expect(systemGuide(["preferred", "30", "0", "false", "false", "true"])).toContain("To block on it");
  expect(systemGuide(["preferred", "30", "0", "false", "false", "true"])).not.toContain("end your turn");
  expect(section("preferred", "shared", 0)).not.toContain("end your turn");
});
