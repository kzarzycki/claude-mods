import { expect, test } from "claude-code/testing";

// A stand-in for decision-model that says every turn ends a task. The kit runs a test plugin's
// register on its own, without its closure, so the answer is written into the noun's method, which a call on
// $.decision runs.
const finishedTasks = {
  name: "decision-model",
  register: (on: any) => {
    on("command.run", { command: "decision-probe" }, async ($: any) => {
      try { await $.decision.decide({ state: "", questions: {} }); return { text: "routed" }; } catch (err) { return { text: String(err) }; }
    });
    on("engine.create", async ($: unknown, e: unknown, next: (e: unknown) => Promise<object>) => ({ ...(await next(e)), decision: { decide: async (e: any) => ({ backend: "claude", model: "fake", answers: Object.keys(e.questions).length ? { done: { type: "noul", noul: 0.9 } } : {} }) } }));
  },
};

// `claude plugin test` on CLI 2.1.321 to 2.1.326 can't route a call on a plugin's noun (the host op
// interface.call), and a test can't answer that op either. There a test that needs $.decision ends
// early; e2e/run.sh decision covers it in real sessions. The stand-in's `/decision-probe` makes the
// call, since a test's own `$` carries no plugin nouns.
declare const console: { log: (line: string) => void };
const routesNouns = async ($: any) => {
  const { text } = await $.command.run({ command: "decision-probe", args: "", origin: { kind: "composer" }, presentation: { isFullscreen: false, columns: 80 } });
  if (text === "routed") return true;
  if (!/no implementation for interface\.call/.test(text)) throw new Error(`decision-probe: ${text}`);
  console.log("skipped: this CLI's plugin test kit can't route $.decision (interface.call)");
  return false;
};

declare const setTimeout: (f: () => void, ms: number) => unknown;
const settle = () => new Promise<void>(r => setTimeout(r, 20));

function session(on: any, percent: number, registered?: string[], refuse = false, messages?: unknown[]) {
  const compacts: unknown[] = [];
  const prompts: string[] = [];
  const contexts: unknown[] = [];
  const toasts: string[] = [];
  const schemas: Record<string, any> = {};
  const descriptions: Record<string, string> = {};
  on("tool.register", ($: unknown, e: any) => {
    if (refuse) throw new Error("refused");
    registered?.push(e.name);
    schemas[e.name] = e.inputSchema;
    descriptions[e.name] = String(e.description ?? "");
    return { value: { tool: `mcp__self-compact__${e.name}` } };
  });
  on("session.start", ($: unknown, e: any) => ({ cwd: e.cwd }));
  on("session.usage", () => ({ value: { startedAt: 0, context: { percent }, rateLimits: {}, cost: {} } }));
  if (messages !== undefined) on("session.messages", () => ({ value: messages }));
  on("ui.toast", ($: unknown, e: any) => (toasts.push(String(e.message ?? e.text ?? e ?? "")), { value: undefined }));
  on("command.run", ($: unknown, e: any) => (compacts.push(e.args), { text: "" }));
  on("prompt.submit", ($: unknown, e: any) => (prompts.push(e.text), contexts.push(e.context), { text: e.text, context: e.context }));
  on("turn.complete", ($: unknown, e: any) => ({ text: e.answer }));
  return { compacts, prompts, contexts, toasts, schemas, descriptions };
}
const complete = ($: any, answer: string) => $.turn.complete({ turnId: "t", answer, durationMs: 1, isAborted: false, reason: "answer" });

test("the model's request compacts once the turn ends, with its focus", async ($, on) => {
  const s = session(on, 30);
  await $.session.start({ cwd: "/repo", surface: null, isInteractive: false });
  await $.tool.call({ tool: "mcp__self-compact__compact_after_turn", focus: "the API plan" } as never);
  expect(s.compacts).toEqual([]);
  await complete($, "Done: the endpoint is in.");
  await settle();
  expect(s.compacts).toEqual(["the API plan"]);
});

test("a finished task in a full context gets one nudge; declining it compacts nothing by itself", { plugins: [finishedTasks], options: { idleSeconds: 0 } }, async ($, on) => {
  const s = session(on, 80);
  if (!(await routesNouns($))) return;
  await $.session.start({ cwd: "/repo", surface: null, isInteractive: false });
  await complete($, "All tests pass; the fix is merged.");
  await settle();
  expect(s.prompts).toHaveLength(1);
  expect(s.prompts[0]).toContain("80% full");
  await complete($, "continue");
  await settle();
  expect(s.prompts).toHaveLength(1);
  expect(s.compacts).toEqual([]);
});

test("below the threshold nothing happens", { plugins: [finishedTasks] }, async ($, on) => {
  const s = session(on, 40);
  await $.session.start({ cwd: "/repo", surface: null, isInteractive: false });
  await complete($, "Done.");
  await settle();
  expect(s.prompts).toEqual([]);
  expect(s.compacts).toEqual([]);
});

test("without a decision model there is no nudge turn; prompts above the threshold carry the fill level", async ($, on) => {
  const s = session(on, 70);
  await $.session.start({ cwd: "/repo", surface: null, isInteractive: false });
  await complete($, "Done.");
  await settle();
  expect(s.prompts).toEqual([]);
  await $.prompt.submit({ text: "next task", wait: false, origin: { kind: "composer" } } as never);
  expect(String(s.contexts.at(-1))).toContain("70% full");
});

test("without decision-model ($.decision undefined) the tool is still registered, hinted and compacts", async ($, on) => {
  const registered: string[] = [];
  const s = session(on, 70, registered);
  expect((($ as any).decision)).toBeUndefined();
  await $.session.start({ cwd: "/repo", surface: null, isInteractive: false });
  expect(registered).toEqual(["compact_after_turn"]);
  await $.prompt.submit({ text: "next task", wait: false, origin: { kind: "composer" } } as never);
  expect(String(s.contexts.at(-1))).toContain("compact_after_turn");
  await $.tool.call({ tool: "mcp__self-compact__compact_after_turn", focus: "keep X" } as never);
  await complete($, "Done.");
  await settle();
  expect(s.compacts).toEqual(["keep X"]);
});

test("when the tool fails to register, prompts carry no hint naming it", async ($, on) => {
  const s = session(on, 70, undefined, true);
  await $.session.start({ cwd: "/repo", surface: null, isInteractive: false });
  await $.prompt.submit({ text: "next task", wait: false, origin: { kind: "composer" } } as never);
  expect(s.contexts.at(-1)).toBeUndefined();
});

test("when the tool fails to register, a finished task gets no nudge turn", { plugins: [finishedTasks], options: { idleSeconds: 0 } }, async ($, on) => {
  const s = session(on, 80, undefined, true);
  if (!(await routesNouns($))) return;
  await $.session.start({ cwd: "/repo", surface: null, isInteractive: false });
  await complete($, "All tests pass; the fix is merged.");
  await settle();
  expect(s.prompts).toEqual([]);
});

test("with a decision model the prompt carries no hint", { plugins: [finishedTasks] }, async ($, on) => {
  const s = session(on, 70);
  if (!(await routesNouns($))) return;
  await $.session.start({ cwd: "/repo", surface: null, isInteractive: false });
  await complete($, "All done.");
  await complete($, "no");
  await settle();
  await $.prompt.submit({ text: "next task", wait: false, origin: { kind: "composer" } } as never);
  expect(s.contexts.at(-1)).toBeUndefined();
  expect(s.prompts.filter(p => p.includes("end of a task"))).toHaveLength(1);
});

// Idle compaction. Each $.clock.sleep waits until the test lets the idle time pass, so a timer
// fires only when the test says the session sat idle, never in a race with the turns before it.
function idleClock(on: any) {
  const waits: number[] = [];
  const waiting: (() => void)[] = [];
  on("clock.sleep", ($: unknown, e: any) => (waits.push(e.ms), new Promise(r => waiting.push(() => r({ value: undefined })))));
  on("prompt.read", () => ({ value: { text: "" } }));
  const passIdle = async () => {
    waiting.splice(0).forEach(r => r());
    await settle();
  };
  return { waits, passIdle };
}

test("a full session compacts once after 30 idle minutes, by default", async ($, on) => {
  const s = session(on, 80);
  const clock = idleClock(on);
  await $.session.start({ cwd: "/repo", surface: null, isInteractive: false });
  await complete($, "Done. Want me to open the PR?");
  await clock.passIdle();
  expect(clock.waits).toEqual([1_800_000]);
  expect(s.compacts).toEqual([""]);
});

test("a person's prompt during the idle wait cancels idle compaction", async ($, on) => {
  const s = session(on, 80);
  const clock = idleClock(on);
  await $.session.start({ cwd: "/repo", surface: null, isInteractive: false });
  await complete($, "Done. Want me to open the PR?");
  await $.prompt.submit({ text: "yes, open it", wait: false, origin: { kind: "composer" } } as never);
  await clock.passIdle();
  expect(s.compacts).toEqual([]);
});

test("a declined nudge still compacts once the session sits idle", { plugins: [finishedTasks] }, async ($, on) => {
  const s = session(on, 80);
  const clock = idleClock(on);
  if (!(await routesNouns($))) return;
  await $.session.start({ cwd: "/repo", surface: null, isInteractive: false });
  await complete($, "Done. Want me to open the PR?");
  await settle();
  expect(s.prompts).toHaveLength(1); // the nudge
  await complete($, "no");
  await clock.passIdle();
  expect(s.compacts).toEqual([""]);
});

test("compact_after_turn registers method enum (shake, handoff, native), focus, and 3-way guidance", async ($, on) => {
  const s = session(on, 50);
  await $.session.start({ cwd: "/repo", surface: null, isInteractive: false });
  expect(s.schemas.compact_after_turn.properties.method.enum).toEqual(["shake", "handoff", "native"]);
  expect(s.schemas.compact_after_turn.properties.focus.type).toBe("string");
  expect(s.descriptions.compact_after_turn).toContain("shakeableTokens >= 35k");
  expect(s.descriptions.compact_after_turn).toContain("mid-task");
  expect(s.descriptions.compact_after_turn).toContain("task boundary");
  expect(s.descriptions.compact_after_turn).toContain("coordinators");
});

test("method: shake, handoff, and native (empty focus) pass the right /compact args", async ($, on) => {
  const s = session(on, 50);
  await $.session.start({ cwd: "/repo", surface: null, isInteractive: false });

  // method: "shake" ignores focus and sends "shake"
  await $.tool.call({ tool: "mcp__self-compact__compact_after_turn", method: "shake", focus: "ignored" } as never);
  await complete($, "Done 1.");
  await settle();
  expect(s.compacts).toEqual(["shake"]);

  // One turn between compactions (turns - compactedAt >= 2)
  await complete($, "Intermediate turn.");

  // method: "handoff" sends "handoff <focus>"
  await $.tool.call({ tool: "mcp__self-compact__compact_after_turn", method: "handoff", focus: "keep PR #120 state" } as never);
  await complete($, "Done 2.");
  await settle();
  expect(s.compacts).toEqual(["shake", "handoff keep PR #120 state"]);

  await complete($, "Intermediate turn.");

  // method: "native" with empty focus sends "" so Claude Code can reuse native precomputed compaction
  await $.tool.call({ tool: "mcp__self-compact__compact_after_turn", method: "native" } as never);
  await complete($, "Done 3.");
  await settle();
  expect(s.compacts).toEqual(["shake", "handoff keep PR #120 state", ""]);
});

test("invalid method on compact_after_turn returns an error and does not compact", async ($, on) => {
  const s = session(on, 50);
  await $.session.start({ cwd: "/repo", surface: null, isInteractive: false });
  const r = await $.tool.call({ tool: "mcp__self-compact__compact_after_turn", method: "bogus" } as never);
  expect(r.isError).toBe(true);
  await complete($, "Done.");
  await settle();
  expect(s.compacts).toEqual([]);
});

test("prompt hint proposes shake first when shakeableTokens >= 35000 and defaults to shake when omitted", async ($, on) => {
  // ~40k tokens (160k chars) of old tool output outside the 20k protected tail
  const heavyMessages = [
    { role: "user", text: "", toolUses: [], toolResults: [{ tool_use_id: "t1", text: "x".repeat(160_000), isError: false }] },
    { role: "assistant", text: "done", toolUses: [] },
  ];
  const s = session(on, 75, undefined, false, heavyMessages);
  await $.session.start({ cwd: "/repo", surface: null, isInteractive: false });
  await $.prompt.submit({ text: "next", wait: false, origin: { kind: "composer" } } as never);
  const hint = String(s.contexts.at(-1));
  expect(hint).toContain("75% full");
  expect(hint).toContain("shakeableTokens");
  expect(hint).toContain('method: "shake" first');
  expect(hint).toContain("0 LLM tokens");

  // Omitting method when shakeableTokens >= 35000 defaults to "shake"
  await $.tool.call({ tool: "mcp__self-compact__compact_after_turn" } as never);
  await complete($, "Done.");
  await settle();
  expect(s.compacts).toEqual(["shake"]);
});

test("prompt hint guides handoff (task boundary / coordinator) vs native (mid-task) when shakeableTokens < 35000", async ($, on) => {
  const proseMessages = [
    { role: "user", text: "lots of prose ".repeat(200), toolUses: [] },
    { role: "assistant", text: "more prose ".repeat(200), toolUses: [] },
  ];
  const s = session(on, 75, undefined, false, proseMessages);
  await $.session.start({ cwd: "/repo", surface: null, isInteractive: false });
  await $.prompt.submit({ text: "next", wait: false, origin: { kind: "composer" } } as never);
  const hint = String(s.contexts.at(-1));
  expect(hint).toContain("shakeableTokens");
  expect(hint).toContain('method: "handoff"');
  expect(hint).toContain("task boundary");
  expect(hint).toContain("coordinators");
  expect(hint).toContain('method: "native" when mid-task');
  expect(hint).toContain("background precomputed compaction");
  expect(hint).not.toContain('method: "shake" first');
});

test("oversized focus is capped to 1500 chars with a warning toast (anti-snowball guard)", async ($, on) => {
  const s = session(on, 50);
  await $.session.start({ cwd: "/repo", surface: null, isInteractive: false });
  const bloated = "A".repeat(4000);
  const r = await $.tool.call({ tool: "mcp__self-compact__compact_after_turn", method: "native", focus: bloated } as never);
  expect(r.isError).toBeFalsy();
  expect(String(r.result)).toContain("truncated from 4000 to 1500 chars");
  expect(s.toasts.some(t => t.includes("truncated from 4000 to 1500 chars"))).toBe(true);
  await complete($, "Done.");
  await settle();
  expect(s.compacts).toHaveLength(1);
  expect(String(s.compacts[0]).length).toBe(1500);
});
