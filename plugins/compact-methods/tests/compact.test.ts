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
  expect(r.messages![0]!.text).toContain("fenced ts code block moved to /home/.claude/compact-methods/s1/msg-0-code-0.txt");
  expect(r.messages![0]!.text).toContain(smallCode);
  expect(r.messages![0]!.text).toContain("Before:");
  expect(r.messages![0]!.text).toContain("After.");
  expect(written["/home/.claude/compact-methods/s1/msg-0-code-0.txt"]).toBe(largeCode);
  // Tail message is untouched
  expect(r.messages![1]).toEqual(msgs[1]);
});
