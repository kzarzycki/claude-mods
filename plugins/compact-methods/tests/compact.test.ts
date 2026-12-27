import type { On, SessionMessage } from "claude-code";
import { expect, test } from "claude-code/testing";

const big = "x".repeat(8000);
const history: SessionMessage[] = [
  { role: "user", text: "read the logs", toolUses: [], handle: "h0" },
  { role: "assistant", text: "", toolUses: [{ tool_use_id: "t1", tool: "Read", input: { file_path: "/a.log" }, text: big }], handle: "h1" },
  { role: "user", text: "", toolUses: [], toolResults: [{ tool_use_id: "t1", text: big, isError: false }], handle: "h2" },
  { role: "assistant", text: "the logs show a timeout", toolUses: [], handle: "h3" },
];

function host(on: On, written: Record<string, string>) {
  on("env.get", () => ({ value: "/home" }));
  on("session.id", () => ({ value: "s1" }));
  on("clock.now", () => ({ value: 7 }));
  on("fs.write", ($, e) => ((written[e.path] = e.text), { value: undefined }));
  on("ui.toast", () => ({ value: undefined }));
}

test("/compact shake moves old tool output to files and keeps the tail", { options: { protectTokens: 100 } }, async ($, on) => {
  const written: Record<string, string> = {};
  host(on, written);
  on("session.compact", () => ({ skip: "native compaction should not run" }));
  const r = await $.session.compact({ trigger: "manual", instructions: "shake", messages: history });
  expect(r.skip).toBeUndefined();
  const [m0, m1, m2, m3] = r.messages!;
  expect(m0).toEqual(history[0]);
  expect(m3).toEqual(history[3]);
  expect(m1!.handle).toBeUndefined();
  expect(m1!.toolUses[0]!.text).toContain("/home/.claude/compact-methods/s1/t1.txt");
  expect(m2!.toolResults![0]!.text).toContain("moved to");
  expect(written["/home/.claude/compact-methods/s1/t1.txt"]).toBe(big);
  if (r.skip === undefined) expect(r.tokensAfter!).toBeLessThan(r.tokensBefore!);
});

test("auto shake that can't save enough hands over to native", { options: { autoMethod: "shake", minSavings: 1_000_000 } }, async ($, on) => {
  host(on, {});
  let native = 0;
  on("session.compact", () => (native++, { skip: "native ran" }));
  const r = await $.session.compact({ trigger: "auto", messages: history });
  expect(native).toBe(1);
  expect(r.skip).toBe("native ran");
});

test("/compact handoff continues from the forked handoff document", async ($, on) => {
  const written: Record<string, string> = {};
  host(on, written);
  let prompt = "";
  on("model.fork", ($, e) => {
    prompt = e.prompt;
    return { value: { isAnswered: true, text: "## Goal\nShip it", usage: { input_tokens: 1, output_tokens: 1, cache_read_input_tokens: 0, cache_creation_input_tokens: 0 } } };
  });
  on("session.compact", () => ({ skip: "native compaction should not run" }));
  const r = await $.session.compact({ trigger: "manual", instructions: "handoff the flaky test", messages: history });
  expect(prompt).toContain("Additional focus: the flaky test");
  expect(r.messages).toHaveLength(1);
  expect(r.messages![0]!.text).toContain("<handoff>\n## Goal\nShip it\n</handoff>");
  expect(written["/home/.claude/compact-methods/s1/handoff-7.md"]).toBe("## Goal\nShip it");
});

test("default minSavings (35000) hands small auto-shake savings over to native, and runs shake above 35000", { options: { autoMethod: "shake", protectTokens: 100 } }, async ($, on) => {
  const written: Record<string, string> = {};
  host(on, written);
  let native = 0;
  on("session.compact", () => (native++, { skip: "native ran" }));

  // ~20k tokens (80k chars) in one toolResult: below the 35000 default minSavings -> falls back to native.
  const medium = "m".repeat(80_000);
  const belowThreshold: SessionMessage[] = [
    { role: "user", text: "", toolUses: [], toolResults: [{ tool_use_id: "m1", text: medium, isError: false }], handle: "h0" },
    { role: "assistant", text: "ok", toolUses: [], handle: "h1" },
  ];
  const r1 = await $.session.compact({ trigger: "auto", messages: belowThreshold });
  expect(native).toBe(1);
  expect(r1.skip).toBe("native ran");

  // ~40k tokens (160k chars) in one toolResult: above the 35000 default minSavings -> shakes.
  const huge = "h".repeat(160_000);
  const aboveThreshold: SessionMessage[] = [
    { role: "user", text: "", toolUses: [], toolResults: [{ tool_use_id: "h1", text: huge, isError: false }], handle: "h0" },
    { role: "assistant", text: "ok", toolUses: [], handle: "h1" },
  ];
  const r2 = await $.session.compact({ trigger: "auto", messages: aboveThreshold });
  expect(native).toBe(1);
  expect(r2.skip).toBeUndefined();
  expect(written["/home/.claude/compact-methods/s1/h1.txt"]).toBe(huge);
});

test("default protectTokens (20000) protects an 18000-token tail while shaking older output", { options: { autoMethod: "shake", minSavings: 1000 } }, async ($, on) => {
  const written: Record<string, string> = {};
  host(on, written);
  on("session.compact", () => ({ skip: "native compaction should not run" }));

  const oldOutput = "o".repeat(12_000); // ~3000 tokens, older than the 20000-token tail
  const recentOutput = "r".repeat(72_000); // ~18000 tokens, fits inside the 20000-token protected tail
  const msgs: SessionMessage[] = [
    { role: "user", text: "", toolUses: [], toolResults: [{ tool_use_id: "old1", text: oldOutput, isError: false }], handle: "h0" },
    { role: "user", text: "", toolUses: [], toolResults: [{ tool_use_id: "recent1", text: recentOutput, isError: false }], handle: "h1" },
  ];
  const r = await $.session.compact({ trigger: "auto", messages: msgs });
  expect(r.skip).toBeUndefined();
  expect(written["/home/.claude/compact-methods/s1/old1.txt"]).toBe(oldOutput);
  expect(written["/home/.claude/compact-methods/s1/recent1.txt"]).toBeUndefined();
  expect(r.messages![1]).toEqual(msgs[1]);
});

test("/compact shake offloads large fenced code blocks (>= 400 tokens) in old messages and keeps small or recent ones", { options: { protectTokens: 1000 } }, async ($, on) => {
  const written: Record<string, string> = {};
  host(on, written);
  on("session.compact", () => ({ skip: "native compaction should not run" }));

  const largeCode = `\`\`\`ts\n${"const x = 1;\n".repeat(200)}\`\`\``; // > 2600 chars (> 650 tokens)
  const smallCode = "```ts\nconst y = 2;\n```"; // < 400 tokens
  const recentLargeCode = `\`\`\`py\n${"x = 1\n".repeat(400)}\`\`\``; // ~600 tokens, inside 2000-token tail

  const msgs: SessionMessage[] = [
    { role: "assistant", text: `Before:\n${largeCode}\nMiddle:\n${smallCode}\nAfter.`, toolUses: [], handle: "h0" },
    { role: "assistant", text: `Recent:\n${recentLargeCode}`, toolUses: [], handle: "h1" },
  ];

  const r = await $.session.compact({ trigger: "manual", instructions: "shake", messages: msgs });
  expect(r.skip).toBeUndefined();
  expect(r.messages![0]!.handle).toBeUndefined();
  const pathMatch = /fenced ts code block moved to (\/home\/\.claude\/compact-methods\/s1\/msg-0-code-0-[0-9a-f]{12}\.txt)/.exec(r.messages![0]!.text);
  expect(pathMatch).not.toBeNull();
  const offloadPath = pathMatch![1]!;
  expect(r.messages![0]!.text).toContain(smallCode);
  expect(r.messages![0]!.text).toContain("Before:");
  expect(r.messages![0]!.text).toContain("After.");
  expect(written[offloadPath]).toBe(largeCode);
  // Tail message is untouched
  expect(r.messages![1]).toEqual(msgs[1]);
});

test("F1: named /compact shake uses configured protectTokens (default 20000), matching self-compact estimator", async ($, on) => {
  const written: Record<string, string> = {};
  host(on, written);
  on("session.compact", () => ({ skip: "native compaction should not run" }));

  // 18k-token message fits inside the 20000-token protected tail (would have been shaken under old 4000 cap).
  const tail18k = "t".repeat(72_000);
  const onlyTail: SessionMessage[] = [
    { role: "user", text: "", toolUses: [], toolResults: [{ tool_use_id: "tail1", text: tail18k, isError: false }], handle: "h0" },
  ];
  const rTailOnly = await $.session.compact({ trigger: "manual", instructions: "shake", messages: onlyTail });
  expect(rTailOnly.skip).toBe("nothing large enough to shake");
  expect(written["/home/.claude/compact-methods/s1/tail1.txt"]).toBeUndefined();

  // Adding an older 10k-token output before the 18k tail shakes only the older output.
  const old10k = "o".repeat(40_000);
  const withOld: SessionMessage[] = [
    { role: "user", text: "", toolUses: [], toolResults: [{ tool_use_id: "old1", text: old10k, isError: false }], handle: "h0" },
    { role: "user", text: "", toolUses: [], toolResults: [{ tool_use_id: "tail1", text: tail18k, isError: false }], handle: "h1" },
  ];
  const rBoth = await $.session.compact({ trigger: "manual", instructions: "shake", messages: withOld });
  expect(rBoth.skip).toBeUndefined();
  expect(written["/home/.claude/compact-methods/s1/old1.txt"]).toBe(old10k);
  expect(written["/home/.claude/compact-methods/s1/tail1.txt"]).toBeUndefined();
  expect(rBoth.messages![1]).toEqual(withOld[1]);
});

test("F2: /compact handoff enforces 8000-token bound on the primary fork path", async ($, on) => {
  const written: Record<string, string> = {};
  host(on, written);
  let forkMaxTokens: unknown;
  const oversized = "## Goal\n" + "H".repeat(36_004); // > 9,001 tokens
  on("model.fork", ($, e) => {
    forkMaxTokens = (e as unknown as { maxTokens?: number }).maxTokens;
    return {
      value: {
        isAnswered: true,
        text: oversized,
        usage: { input_tokens: 1, output_tokens: 9001, cache_read_input_tokens: 0, cache_creation_input_tokens: 0 },
      },
    };
  });
  on("session.compact", () => ({ skip: "native compaction should not run" }));

  const r = await $.session.compact({ trigger: "manual", instructions: "handoff", messages: history });
  expect(forkMaxTokens).toBe(8000);
  const savedDoc = written["/home/.claude/compact-methods/s1/handoff-7.md"]!;
  expect(savedDoc.length).toBeLessThanOrEqual(32_000);
  expect(Math.ceil(savedDoc.length / 4)).toBeLessThanOrEqual(8000);
  expect(savedDoc).toContain("[handoff truncated to 32000 chars (~8000 tokens)]");
  expect(r.messages![0]!.text).toContain(savedDoc);
});

test("F4: /compact native [focus] strips prefix and passes focus starting with shake/handoff to native", async ($, on) => {
  host(on, {});
  const nativeInstructions: Array<string | undefined> = [];
  on("session.compact", ($, e) => {
    nativeInstructions.push(e.instructions);
    return { skip: "native ran" };
  });

  const r1 = await $.session.compact({ trigger: "manual", instructions: "native shake out the flaky test", messages: history });
  expect(r1.skip).toBe("native ran");
  const r2 = await $.session.compact({ trigger: "manual", instructions: "native handoff notes", messages: history });
  expect(r2.skip).toBe("native ran");
  const r3 = await $.session.compact({ trigger: "manual", instructions: "native", messages: history });
  expect(r3.skip).toBe("native ran");

  expect(nativeInstructions).toEqual(["shake out the flaky test", "handoff notes", undefined]);
});

test("F5: distinct fenced blocks at the same message/block index across rewinds get distinct filenames", { options: { protectTokens: 100 } }, async ($, on) => {
  const written: Record<string, string> = {};
  host(on, written);
  on("session.compact", () => ({ skip: "native compaction should not run" }));

  const blockA = `\`\`\`ts\n${"const a = 1;\n".repeat(200)}\`\`\``;
  const blockB = `\`\`\`ts\n${"const b = 2;\n".repeat(200)}\`\`\``;
  const r1 = await $.session.compact({
    trigger: "manual",
    instructions: "shake",
    messages: [
      { role: "assistant", text: blockA, toolUses: [], handle: "h0" },
      { role: "assistant", text: "tail", toolUses: [], handle: "h1" },
    ],
  });
  const r2 = await $.session.compact({
    trigger: "manual",
    instructions: "shake",
    messages: [
      { role: "assistant", text: blockB, toolUses: [], handle: "h0" },
      { role: "assistant", text: "tail", toolUses: [], handle: "h1" },
    ],
  });

  const p1 = /moved to ([^;]+);/.exec(r1.messages![0]!.text)![1]!;
  const p2 = /moved to ([^;]+);/.exec(r2.messages![0]!.text)![1]!;
  expect(p1).not.toBe(p2);
  expect(written[p1]).toBe(blockA);
  expect(written[p2]).toBe(blockB);
});

test("F14: 399 vs 400 token minimum threshold outside protected tail", { options: { protectTokens: 100 } }, async ($, on) => {
  const written: Record<string, string> = {};
  host(on, written);
  on("session.compact", () => ({ skip: "native compaction should not run" }));

  const below = "a".repeat(399 * 4);
  const rBelow = await $.session.compact({
    trigger: "manual",
    instructions: "shake",
    messages: [
      { role: "user", text: "", toolUses: [], toolResults: [{ tool_use_id: "b399", text: below, isError: false }], handle: "h0" },
      { role: "assistant", text: "ok", toolUses: [], handle: "h1" },
    ],
  });
  expect(rBelow.skip).toBe("nothing large enough to shake");
  expect(written["/home/.claude/compact-methods/s1/b399.txt"]).toBeUndefined();

  const atMin = "b".repeat(400 * 4);
  const rAt = await $.session.compact({
    trigger: "manual",
    instructions: "shake",
    messages: [
      { role: "user", text: "", toolUses: [], toolResults: [{ tool_use_id: "b400", text: atMin, isError: false }], handle: "h0" },
      { role: "assistant", text: "ok", toolUses: [], handle: "h1" },
    ],
  });
  expect(rAt.skip).toBeUndefined();
  expect(written["/home/.claude/compact-methods/s1/b400.txt"]).toBe(atMin);
});

test("F19: tilde (~~~) fenced code block round-trips cleanly", { options: { protectTokens: 100 } }, async ($, on) => {
  const written: Record<string, string> = {};
  host(on, written);
  on("session.compact", () => ({ skip: "native compaction should not run" }));

  const tildeBlock = `~~~ts\n${"const tilde = true;\n".repeat(150)}~~~`;
  const r = await $.session.compact({
    trigger: "manual",
    instructions: "shake",
    messages: [
      { role: "assistant", text: `Intro\n${tildeBlock}\nOutro`, toolUses: [], handle: "h0" },
      { role: "assistant", text: "tail", toolUses: [], handle: "h1" },
    ],
  });
  expect(r.skip).toBeUndefined();
  const path = /fenced ts code block moved to ([^;]+);/.exec(r.messages![0]!.text)![1]!;
  expect(written[path]).toBe(tildeBlock);
  expect(r.messages![0]!.text).toContain("Intro");
  expect(r.messages![0]!.text).toContain("Outro");
});

test("F20: two distinct fenced blocks in the same message round-trip independently", { options: { protectTokens: 100 } }, async ($, on) => {
  const written: Record<string, string> = {};
  host(on, written);
  on("session.compact", () => ({ skip: "native compaction should not run" }));

  const first = `\`\`\`ts\n${"const one = 1;\n".repeat(160)}\`\`\``;
  const second = `\`\`\`py\n${"two = 2\n".repeat(260)}\`\`\``;
  const r = await $.session.compact({
    trigger: "manual",
    instructions: "shake",
    messages: [
      { role: "assistant", text: `Start\n${first}\nMiddle\n${second}\nEnd`, toolUses: [], handle: "h0" },
      { role: "assistant", text: "tail", toolUses: [], handle: "h1" },
    ],
  });
  expect(r.skip).toBeUndefined();
  const matches = [...r.messages![0]!.text.matchAll(/moved to ([^;]+);/g)].map(m => m[1]!);
  expect(matches).toHaveLength(2);
  expect(matches[0]).not.toBe(matches[1]);
  expect(written[matches[0]!]).toBe(first);
  expect(written[matches[1]!]).toBe(second);
  expect(r.messages![0]!.text).toContain("Start");
  expect(r.messages![0]!.text).toContain("Middle");
  expect(r.messages![0]!.text).toContain("End");
});
