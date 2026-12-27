import { expect, test } from "claude-code/testing";
import { computeShakeableTokens } from "../hooks/register";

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

const compactMethodsPeer = {
  name: "compact-methods",
  register: (on: any) => {
    on("command.run", { command: "compact-methods-probe" }, async ($: any) => {
      try { await $.compactMethods.capabilities(); return { text: "routed" }; } catch (err) { return { text: String(err) }; }
    });
    on("engine.create", async ($: unknown, e: unknown, next: (e: unknown) => Promise<object>) => ({
      ...(await next(e)),
      compactMethods: {
        capabilities: async () => ({ methods: ["shake", "handoff", "native"], protectTokens: 20000 }),
      },
    }));
  },
};

const compactMethodsPeer50k = {
  name: "compact-methods",
  register: (on: any) => {
    on("command.run", { command: "compact-methods-probe" }, async ($: any) => {
      try { await $.compactMethods.capabilities(); return { text: "routed" }; } catch (err) { return { text: String(err) }; }
    });
    on("engine.create", async ($: unknown, e: unknown, next: (e: unknown) => Promise<object>) => ({
      ...(await next(e)),
      compactMethods: {
        capabilities: async () => ({ methods: ["shake", "handoff", "native"], protectTokens: 50000 }),
      },
    }));
  },
};

// `claude plugin test` on CLI 2.1.321 to 2.1.326 can't route a call on a plugin's noun (the host op
// interface.call), and a test can't answer that op either. There a test that needs $.decision or
// $.compactMethods ends early; e2e/run.sh covers it in real sessions. The stand-in's probe command
// makes the call, since a test's own `$` carries no plugin nouns.
declare const console: { log: (line: string) => void };
const routesNouns = async ($: any, probe = "decision-probe") => {
  const { text } = await $.command.run({ command: probe, args: "", origin: { kind: "composer" }, presentation: { isFullscreen: false, columns: 80 } });
  if (text === "routed") return true;
  if (!/no implementation for interface\.call/.test(text)) throw new Error(`${probe}: ${text}`);
  console.log(`skipped: this CLI's plugin test kit can't route ${probe} (interface.call)`);
  return false;
};
const routesCompactMethods = ($: any) => routesNouns($, "compact-methods-probe");

declare const setTimeout: (f: () => void, ms: number) => unknown;
const settle = () => new Promise<void>(r => setTimeout(r, 20));

function session(
  on: any,
  percent: number,
  registered?: string[],
  refuse = false,
  messages?: unknown[],
  orphanedFallbackHints = false,
) {
  const compacts: unknown[] = [];
  const prompts: string[] = [];
  const contexts: unknown[] = [];
  const toasts: string[] = [];
  const schemas: Record<string, any> = {};
  const descriptions: Record<string, string> = {};
  if (orphanedFallbackHints) {
    on("env.get", ($: unknown, e: any) => {
      const key = e.name ?? e.key ?? e;
      if (key === "CLAUDE_CODE_PLUGIN_DIRS") return { value: "/plugins/self-compact:/plugins/compact-methods" };
      if (key === "HOME") return { value: "/home/test" };
      return { value: undefined };
    });
    on("fs.read", ($: unknown, e: any) => {
      if (String(e.path ?? e).endsWith("/.claude/settings.json")) {
        return { value: JSON.stringify({ enabledPlugins: { "compact-methods@claude-mods": true } }) };
      }
      throw new Error("ENOENT");
    });
  }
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

test("compact_after_turn registers method enum (shake, handoff, native), focus, and 3-way guidance when compact-methods is active", { plugins: [compactMethodsPeer] }, async ($, on) => {
  const s = session(on, 50);
  if (!(await routesCompactMethods($))) return;
  await $.session.start({ cwd: "/repo", surface: null, isInteractive: false });
  expect(s.schemas.compact_after_turn.properties.method.enum).toEqual(["shake", "handoff", "native"]);
  expect(s.schemas.compact_after_turn.properties.focus.type).toBe("string");
  expect(s.descriptions.compact_after_turn).toContain("shakeableTokens >= 35k");
  expect(s.descriptions.compact_after_turn).toContain("fast, zero LLM tokens");
  expect(s.descriptions.compact_after_turn).not.toContain("<10ms");
  expect(s.descriptions.compact_after_turn).toContain("mid-task");
  expect(s.descriptions.compact_after_turn).toContain("task boundary");
  expect(s.descriptions.compact_after_turn).toContain("coordinators");
});

test("F3: standalone self-compact without compact-methods does not advertise or dispatch shake/handoff", async ($, on) => {
  const heavyMessages = [
    { role: "user", text: "", toolUses: [], toolResults: [{ tool_use_id: "t1", text: "x".repeat(160_000), isError: false }] },
    { role: "assistant", text: "done", toolUses: [] },
  ];
  const s = session(on, 75, undefined, false, heavyMessages, false);
  await $.session.start({ cwd: "/repo", surface: null, isInteractive: false });

  expect(s.schemas.compact_after_turn.properties.method.enum).toEqual(["native"]);
  expect(s.descriptions.compact_after_turn).not.toContain('Pick `method` using this 3-way rule');

  // Prompt hint does not recommend shake/handoff when compact-methods is absent.
  await $.prompt.submit({ text: "next", wait: false, origin: { kind: "composer" } } as never);
  const hint = String(s.contexts.at(-1));
  expect(hint).toMatch(/Context is 75% full\. When you finish/);
  expect(hint).not.toContain('method: "shake"');
  expect(hint).not.toContain('method: "handoff"');

  // Explicit shake or handoff returns isError: true and queues nothing.
  const rShake = await $.tool.call({ tool: "mcp__self-compact__compact_after_turn", method: "shake" } as never);
  expect(rShake.isError).toBe(true);
  expect(String(rShake.result)).toContain("compact-methods");
  const rHandoff = await $.tool.call({ tool: "mcp__self-compact__compact_after_turn", method: "handoff" } as never);
  expect(rHandoff.isError).toBe(true);
  expect(String(rHandoff.result)).toContain("compact-methods");
  await complete($, "Done 1.");
  await settle();
  expect(s.compacts).toEqual([]);

  // Omitting method even with 40k shakeable tokens dispatches native (""), never "shake".
  await $.tool.call({ tool: "mcp__self-compact__compact_after_turn" } as never);
  await complete($, "Done 2.");
  await settle();
  expect(s.compacts).toEqual([""]);
});

test("F23: orphaned settings.json enabledPlugins and CLAUDE_CODE_PLUGIN_DIRS without a working capability response stay in native-only mode", async ($, on) => {
  const heavyMessages = [
    { role: "user", text: "", toolUses: [], toolResults: [{ tool_use_id: "t1", text: "x".repeat(160_000), isError: false }] },
    { role: "assistant", text: "done", toolUses: [] },
  ];
  const s = session(on, 75, undefined, false, heavyMessages, true);
  await $.session.start({ cwd: "/repo", surface: null, isInteractive: false });
  expect(s.schemas.compact_after_turn.properties.method.enum).toEqual(["native"]);
  expect(s.descriptions.compact_after_turn).not.toContain('Pick `method` using this 3-way rule');

  const rShake = await $.tool.call({ tool: "mcp__self-compact__compact_after_turn", method: "shake" } as never);
  expect(rShake.isError).toBe(true);
  expect(String(rShake.result)).toContain("compact-methods");

  const rHandoff = await $.tool.call({ tool: "mcp__self-compact__compact_after_turn", method: "handoff" } as never);
  expect(rHandoff.isError).toBe(true);
  expect(String(rHandoff.result)).toContain("compact-methods");

  await complete($, "Done 1.");
  await settle();
  expect(s.compacts).toEqual([]);

  // Omitting method dispatches native (""), never queuing "/compact shake" as a literal native focus string.
  await $.tool.call({ tool: "mcp__self-compact__compact_after_turn" } as never);
  await complete($, "Done 2.");
  await settle();
  expect(s.compacts).toEqual([""]);
});

test("F22: peer compact-methods custom protectTokens (50000) overrides self-compact manifest default so a 40k tool result is protected", { plugins: [compactMethodsPeer50k], options: { protectTokens: 20000 } }, async ($, on) => {
  // 40k-token tool result (~160k chars) + tiny tail: would be ~39,975 shakeableTokens under
  // self-compact's 20k manifest default, but fits inside peer compact-methods' 50k protected tail.
  const msgs40k = [
    { role: "user", text: "", toolUses: [], toolResults: [{ tool_use_id: "t40k", text: "x".repeat(160_000), isError: false }] },
    { role: "assistant", text: "done", toolUses: [] },
  ];
  const s = session(on, 75, undefined, false, msgs40k);
  if (!(await routesCompactMethods($))) return;
  await $.session.start({ cwd: "/repo", surface: null, isInteractive: false });

  await $.prompt.submit({ text: "next", wait: false, origin: { kind: "composer" } } as never);
  const hint = String(s.contexts.at(-1));
  expect(hint).toContain("~0 shakeableTokens");
  expect(hint).not.toContain('method: "shake" first');

  await $.tool.call({ tool: "mcp__self-compact__compact_after_turn" } as never);
  await complete($, "Done.");
  await settle();
  expect(s.compacts).toEqual([""]);
});

test("method: shake, handoff, and native (empty focus) pass the right /compact args", { plugins: [compactMethodsPeer] }, async ($, on) => {
  const s = session(on, 50);
  if (!(await routesCompactMethods($))) return;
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

test("F4: method: native with focus starting with shake/handoff/native is disambiguated when compact-methods is active", { plugins: [compactMethodsPeer] }, async ($, on) => {
  const s = session(on, 50);
  if (!(await routesCompactMethods($))) return;
  await $.session.start({ cwd: "/repo", surface: null, isInteractive: false });

  await $.tool.call({ tool: "mcp__self-compact__compact_after_turn", method: "native", focus: "shake out the flaky test" } as never);
  await complete($, "Done 1.");
  await settle();
  expect(s.compacts).toEqual(["native shake out the flaky test"]);

  await complete($, "Intermediate turn.");
  await $.tool.call({ tool: "mcp__self-compact__compact_after_turn", method: "native", focus: "handoff notes" } as never);
  await complete($, "Done 2.");
  await settle();
  expect(s.compacts).toEqual(["native shake out the flaky test", "native handoff notes"]);

  await complete($, "Intermediate turn.");
  await $.tool.call({ tool: "mcp__self-compact__compact_after_turn", method: "native", focus: "native behavior" } as never);
  await complete($, "Done 3.");
  await settle();
  expect(s.compacts).toEqual(["native shake out the flaky test", "native handoff notes", "native native behavior"]);
});

test("F4: standalone self-compact passes native focus starting with shake directly without prefix", async ($, on) => {
  const s = session(on, 50);
  await $.session.start({ cwd: "/repo", surface: null, isInteractive: false });
  await $.tool.call({ tool: "mcp__self-compact__compact_after_turn", method: "native", focus: "shake out the flaky test" } as never);
  await complete($, "Done.");
  await settle();
  expect(s.compacts).toEqual(["shake out the flaky test"]);
});

test("F7: invalid method values (empty string, padded string, array, null, number, unknown) return error and do not queue", { plugins: [compactMethodsPeer] }, async ($, on) => {
  const s = session(on, 50);
  if (!(await routesCompactMethods($))) return;
  await $.session.start({ cwd: "/repo", surface: null, isInteractive: false });
  for (const bad of ["", " shake ", ["shake"], null, 123, "unknown"]) {
    const r = await $.tool.call({ tool: "mcp__self-compact__compact_after_turn", method: bad } as never);
    expect(r.isError).toBe(true);
  }
  await complete($, "Done.");
  await settle();
  expect(s.compacts).toEqual([]);
});

test("F6: high-shakeable prompt hint matches e2e/self-compact.sh transcript regex", { plugins: [compactMethodsPeer] }, async ($, on) => {
  const heavy = [
    { role: "user", text: "", toolUses: [], toolResults: [{ tool_use_id: "t1", text: "x".repeat(160_000), isError: false }] },
    { role: "assistant", text: "done", toolUses: [] },
  ];
  const s = session(on, 75, undefined, false, heavy);
  if (!(await routesCompactMethods($))) return;
  await $.session.start({ cwd: "/repo", surface: null, isInteractive: false });
  await $.prompt.submit({ text: "next", wait: false, origin: { kind: "composer" } } as never);
  expect(String(s.contexts.at(-1))).toMatch(/Context is [0-9]+% full\. When you finish/);
});

test("F6: low-shakeable prompt hint matches e2e/self-compact.sh transcript regex", { plugins: [compactMethodsPeer] }, async ($, on) => {
  const light = [{ role: "user", text: "short prose", toolUses: [] }];
  const s = session(on, 75, undefined, false, light);
  if (!(await routesCompactMethods($))) return;
  await $.session.start({ cwd: "/repo", surface: null, isInteractive: false });
  await $.prompt.submit({ text: "next", wait: false, origin: { kind: "composer" } } as never);
  expect(String(s.contexts.at(-1))).toMatch(/Context is [0-9]+% full\. When you finish/);
});

test("F6: below-threshold prompt carries no hint", { plugins: [compactMethodsPeer] }, async ($, on) => {
  const heavy = [
    { role: "user", text: "", toolUses: [], toolResults: [{ tool_use_id: "t1", text: "x".repeat(160_000), isError: false }] },
    { role: "assistant", text: "done", toolUses: [] },
  ];
  const s = session(on, 40, undefined, false, heavy);
  if (!(await routesCompactMethods($))) return;
  await $.session.start({ cwd: "/repo", surface: null, isInteractive: false });
  await $.prompt.submit({ text: "next", wait: false, origin: { kind: "composer" } } as never);
  expect(s.contexts.at(-1)).toBeUndefined();
});

test("prompt hint proposes shake first when shakeableTokens >= 35000 and defaults to shake when omitted", { plugins: [compactMethodsPeer] }, async ($, on) => {
  // ~40k tokens (160k chars) of old tool output outside the 20k protected tail
  const heavyMessages = [
    { role: "user", text: "", toolUses: [], toolResults: [{ tool_use_id: "t1", text: "x".repeat(160_000), isError: false }] },
    { role: "assistant", text: "done", toolUses: [] },
  ];
  const s = session(on, 75, undefined, false, heavyMessages);
  if (!(await routesCompactMethods($))) return;
  await $.session.start({ cwd: "/repo", surface: null, isInteractive: false });
  await $.prompt.submit({ text: "next", wait: false, origin: { kind: "composer" } } as never);
  const hint = String(s.contexts.at(-1));
  expect(hint).toContain("75% full");
  expect(hint).toContain("shakeableTokens");
  expect(hint).toContain('method: "shake" first');
  expect(hint).toContain("zero LLM tokens");

  // Omitting method when shakeableTokens >= 35000 defaults to "shake"
  await $.tool.call({ tool: "mcp__self-compact__compact_after_turn" } as never);
  await complete($, "Done.");
  await settle();
  expect(s.compacts).toEqual(["shake"]);
});

test("prompt hint guides handoff (task boundary / coordinator) vs native (mid-task) when shakeableTokens < 35000", { plugins: [compactMethodsPeer] }, async ($, on) => {
  const proseMessages = [
    { role: "user", text: "lots of prose ".repeat(200), toolUses: [] },
    { role: "assistant", text: "more prose ".repeat(200), toolUses: [] },
  ];
  const s = session(on, 75, undefined, false, proseMessages);
  if (!(await routesCompactMethods($))) return;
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

test("F8: tool and method descriptions reflect custom shakeThreshold and maxFocusChars without <10ms claim", { plugins: [compactMethodsPeer], options: { shakeThreshold: 50000, maxFocusChars: 500 } }, async ($, on) => {
  const s = session(on, 50);
  if (!(await routesCompactMethods($))) return;
  await $.session.start({ cwd: "/repo", surface: null, isInteractive: false });
  expect(s.descriptions.compact_after_turn).toContain("shakeableTokens >= 50k");
  expect(s.descriptions.compact_after_turn).toContain("500 chars");
  expect(s.descriptions.compact_after_turn).not.toContain("35k");
  expect(s.descriptions.compact_after_turn).not.toContain("1500 chars");
  expect(s.descriptions.compact_after_turn).not.toContain("<10ms");
  expect(s.schemas.compact_after_turn.properties.method.description).toContain("50k");
  expect(s.schemas.compact_after_turn.properties.method.description).toContain("fast, zero LLM tokens");
  expect(s.schemas.compact_after_turn.properties.method.description).not.toContain("<10ms");
});

test("F9: decision-model nudge includes shakeableTokens and shake recommendation when high-shakeable", { plugins: [finishedTasks, compactMethodsPeer], options: { idleSeconds: 0 } }, async ($, on) => {
  const heavy = [
    { role: "user", text: "", toolUses: [], toolResults: [{ tool_use_id: "t1", text: "x".repeat(160_000), isError: false }] },
    { role: "assistant", text: "done", toolUses: [] },
  ];
  const s = session(on, 80, undefined, false, heavy);
  if (!(await routesNouns($)) || !(await routesCompactMethods($))) return;
  await $.session.start({ cwd: "/repo", surface: null, isInteractive: false });
  await complete($, "All tests pass; the fix is merged.");
  await settle();
  expect(s.prompts).toHaveLength(1);
  expect(s.prompts[0]).toContain("shakeableTokens");
  expect(s.prompts[0]).toContain('method: "shake" first');
  expect(s.prompts[0]).toContain("fast, zero LLM tokens");
});

test("F9: decision-model nudge includes shakeableTokens and handoff/native recommendation when low-shakeable", { plugins: [finishedTasks, compactMethodsPeer], options: { idleSeconds: 0 } }, async ($, on) => {
  const light = [{ role: "user", text: "short prose", toolUses: [] }];
  const s = session(on, 80, undefined, false, light);
  if (!(await routesNouns($)) || !(await routesCompactMethods($))) return;
  await $.session.start({ cwd: "/repo", surface: null, isInteractive: false });
  await complete($, "All tests pass; the fix is merged.");
  await settle();
  expect(s.prompts).toHaveLength(1);
  expect(s.prompts[0]).toContain("shakeableTokens");
  expect(s.prompts[0]).toContain('method: "handoff"');
  expect(s.prompts[0]).toContain('method: "native"');
  expect(s.prompts[0]).not.toContain('method: "shake" first');
});

test("F10: configured non-native fallback method runs when shakeableTokens is low", { plugins: [compactMethodsPeer], options: { method: "handoff" } }, async ($, on) => {
  const light = [{ role: "user", text: "short prose", toolUses: [] }];
  const s = session(on, 75, undefined, false, light);
  if (!(await routesCompactMethods($))) return;
  await $.session.start({ cwd: "/repo", surface: null, isInteractive: false });
  await $.tool.call({ tool: "mcp__self-compact__compact_after_turn", focus: "carry over task B" } as never);
  await complete($, "Done.");
  await settle();
  expect(s.compacts).toEqual(["handoff carry over task B"]);
});

test("F11: custom maxFocusChars (500) caps focus with matching toast and tool notice", { options: { maxFocusChars: 500 } }, async ($, on) => {
  const s = session(on, 50);
  await $.session.start({ cwd: "/repo", surface: null, isInteractive: false });
  const bloated = "B".repeat(650);
  const r = await $.tool.call({ tool: "mcp__self-compact__compact_after_turn", method: "native", focus: bloated } as never);
  expect(r.isError).toBeFalsy();
  expect(String(r.result)).toContain("truncated from 650 to 500 chars");
  expect(s.toasts.some(t => t.includes("truncated from 650 to 500 chars"))).toBe(true);
  await complete($, "Done.");
  await settle();
  expect(s.compacts).toHaveLength(1);
  expect(String(s.compacts[0]).length).toBe(500);
});

test("F12: large fenced code block alone crosses shakeThreshold", { plugins: [compactMethodsPeer] }, async ($, on) => {
  const bigFence = `\`\`\`ts\n${"const line = 123456789;\n".repeat(6000)}\`\`\``; // > 144k chars (> 36k tokens)
  const msgs = [
    { role: "assistant", text: `Here is the dump:\n${bigFence}`, toolUses: [] },
    { role: "assistant", text: "done", toolUses: [] },
  ];
  const s = session(on, 75, undefined, false, msgs);
  if (!(await routesCompactMethods($))) return;
  await $.session.start({ cwd: "/repo", surface: null, isInteractive: false });
  await $.prompt.submit({ text: "next", wait: false, origin: { kind: "composer" } } as never);
  expect(String(s.contexts.at(-1))).toContain('method: "shake" first');
  await $.tool.call({ tool: "mcp__self-compact__compact_after_turn" } as never);
  await complete($, "Done.");
  await settle();
  expect(s.compacts).toEqual(["shake"]);
});

test("F13: tool_use output estimation (without toolResults) crosses shakeThreshold", { plugins: [compactMethodsPeer] }, async ($, on) => {
  const msgs = [
    { role: "assistant", text: "", toolUses: [{ tool_use_id: "u1", tool: "Read", input: { file_path: "/a" }, text: "z".repeat(160_000) }] },
    { role: "assistant", text: "done", toolUses: [] },
  ];
  const s = session(on, 75, undefined, false, msgs);
  if (!(await routesCompactMethods($))) return;
  await $.session.start({ cwd: "/repo", surface: null, isInteractive: false });
  await $.prompt.submit({ text: "next", wait: false, origin: { kind: "composer" } } as never);
  expect(String(s.contexts.at(-1))).toContain('method: "shake" first');
  await $.tool.call({ tool: "mcp__self-compact__compact_after_turn" } as never);
  await complete($, "Done.");
  await settle();
  expect(s.compacts).toEqual(["shake"]);
});

test("F14 & F19: computeShakeableTokens enforces 399 vs 400 token minimum and counts tilde fenced blocks", async () => {
  const tail = { role: "assistant" as const, text: "ok", toolUses: [] };
  const below = [{ role: "user" as const, text: "", toolUses: [], toolResults: [{ tool_use_id: "a", text: "x".repeat(399 * 4), isError: false }] }, tail];
  const atMin = [{ role: "user" as const, text: "", toolUses: [], toolResults: [{ tool_use_id: "b", text: "x".repeat(400 * 4), isError: false }] }, tail];
  expect(computeShakeableTokens(below, 100)).toBe(0);
  expect(computeShakeableTokens(atMin, 100)).toBe(375);

  const tilde = `~~~ts\n${"const tilde = 1;\n".repeat(120)}~~~`; // > 2000 chars (> 500 tokens)
  const tildeMsgs = [{ role: "assistant" as const, text: tilde, toolUses: [] }, tail];
  expect(computeShakeableTokens(tildeMsgs, 100)).toBeGreaterThan(400);
});

test("F15 & F16: 34,999 shakeableTokens (just below 35,000) does not recommend or dispatch shake", { plugins: [compactMethodsPeer] }, async ($, on) => {
  // saved = tokens - 25. For 34,999: (34999 + 25) * 4 = 140,096 chars.
  const msgs34999 = [
    { role: "user", text: "", toolUses: [], toolResults: [{ tool_use_id: "t1", text: "a".repeat((34_999 + 25) * 4), isError: false }] },
    { role: "assistant", text: "ok", toolUses: [] },
  ];
  expect(computeShakeableTokens(msgs34999 as any)).toBe(34_999);
  const s = session(on, 75, undefined, false, msgs34999);
  if (!(await routesCompactMethods($))) return;
  await $.session.start({ cwd: "/repo", surface: null, isInteractive: false });
  await $.prompt.submit({ text: "next", wait: false, origin: { kind: "composer" } } as never);
  expect(String(s.contexts.at(-1))).not.toContain('method: "shake" first');
  await $.tool.call({ tool: "mcp__self-compact__compact_after_turn" } as never);
  await complete($, "Done.");
  await settle();
  expect(s.compacts).toEqual([""]);
});

test("F15 & F16: exact 35,000 shakeableTokens recommends and dispatches shake", { plugins: [compactMethodsPeer] }, async ($, on) => {
  // saved = tokens - 25. For 35,000: (35000 + 25) * 4 = 140,100 chars.
  const msgs35000 = [
    { role: "user", text: "", toolUses: [], toolResults: [{ tool_use_id: "t1", text: "a".repeat((35_000 + 25) * 4), isError: false }] },
    { role: "assistant", text: "ok", toolUses: [] },
  ];
  expect(computeShakeableTokens(msgs35000 as any)).toBe(35_000);
  const s = session(on, 75, undefined, false, msgs35000);
  if (!(await routesCompactMethods($))) return;
  await $.session.start({ cwd: "/repo", surface: null, isInteractive: false });
  await $.prompt.submit({ text: "next", wait: false, origin: { kind: "composer" } } as never);
  expect(String(s.contexts.at(-1))).toContain('method: "shake" first');
  await $.tool.call({ tool: "mcp__self-compact__compact_after_turn" } as never);
  await complete($, "Done.");
  await settle();
  expect(s.compacts).toEqual(["shake"]);
});

test("F17 & F18: manifest defaults (protectTokens=20000, shakeThreshold=35000) protect 18k tail and hold 20k old output below threshold", { plugins: [compactMethodsPeer] }, async ($, on) => {
  // 18k-token tail alone is protected by default protectTokens=20000 -> 0 shakeable tokens.
  const tail18k = [
    { role: "user", text: "", toolUses: [], toolResults: [{ tool_use_id: "tail", text: "r".repeat(72_000), isError: false }] },
  ];
  expect(computeShakeableTokens(tail18k as any)).toBe(0);

  // 20k-token old output before 18k tail is outside tail (~19,975 shakeable), which is below default shakeThreshold=35000.
  const old20kWithTail18k = [
    { role: "user", text: "", toolUses: [], toolResults: [{ tool_use_id: "old", text: "o".repeat(80_000), isError: false }] },
    ...tail18k,
  ];
  expect(computeShakeableTokens(old20kWithTail18k as any)).toBe(19_975);
  const s = session(on, 75, undefined, false, old20kWithTail18k);
  if (!(await routesCompactMethods($))) return;
  await $.session.start({ cwd: "/repo", surface: null, isInteractive: false });
  await $.prompt.submit({ text: "next", wait: false, origin: { kind: "composer" } } as never);
  expect(String(s.contexts.at(-1))).not.toContain('method: "shake" first');
  await $.tool.call({ tool: "mcp__self-compact__compact_after_turn" } as never);
  await complete($, "Done.");
  await settle();
  expect(s.compacts).toEqual([""]);
});
