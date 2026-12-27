import type { EngineInterface, Register, SessionMessage } from "claude-code";

// self-compact: compaction at the end of a finished task rather than when the context overflows.
// The model decides whether, how (shake / handoff / native), and what to keep; this mod decides
// when to ask it and estimates how many tokens deterministic `shake` can reclaim. With
// decision-model, a turn it judges a finished task (above the threshold) gets a short follow-up
// turn asking the model whether to compact. Without it, each prompt above the threshold carries a
// hidden line with the fill level and shakeableTokens instead, which costs no extra turns. A mod
// can't compact inside a tool call or a prompt.submit (the host refuses), so everything happens at
// turn.complete: the compact_after_turn tool only records the request, and the compaction runs as
// `/compact` once the turn ends (`$.command.run` works headless too, unlike `$.session.compact`).

const TOOL = "compact_after_turn";
const TOOL_ID = "mcp__self-compact__compact_after_turn";
const DEFAULT_SHAKE_THRESHOLD = 35000;
const DEFAULT_PROTECT_TOKENS = 20000;
const DEFAULT_MAX_FOCUS_CHARS = 1500;
const MIN_SHAKE_TOKENS = 400;
const POINTER_TOKENS = 25;

type CompactMethod = "shake" | "handoff" | "native";
const VALID_METHODS = new Set<string>(["shake", "handoff", "native"]);
const RESERVED_METHOD_PREFIX = /^(shake|handoff|native)\b/i;

const formatTokens = (n: number) => (n >= 1000 && n % 1000 === 0 ? `${n / 1000}k` : String(n));

function buildToolDescription(hasCompactMethods: boolean, shakeThreshold: number, maxFocusChars: number): string {
  if (!hasCompactMethods) {
    return `Compact the conversation once this turn ends using native compaction. Omit \`focus\` when possible so background precomputed compaction can be reused, or provide a concise \`focus\` (capped to ${maxFocusChars} chars). Install \`compact-methods\` to enable \`"shake"\` and \`"handoff"\`. Nothing changes until the turn ends, so finish your reply as usual.`;
  }
  const thr = formatTokens(shakeThreshold);
  return `Compact the conversation once this turn ends. Pick \`method\` using this 3-way rule: (1) \`"shake"\` first whenever old tool outputs dominate (\`shakeableTokens >= ${thr}\`: fast, zero LLM tokens, lossless prose); (2) \`"native"\` when \`shakeableTokens < ${thr}\` and mid-task (same debugging/design problem where disproved hypotheses and narrative trail matter — omit \`focus\` when possible so background precomputed compaction can be reused); (3) \`"handoff"\` (bounded <= 8k tokens) when \`shakeableTokens < ${thr}\` at a task boundary (task A -> task B) or for long-lived coordinators whose durable state lives in external trackers/GitHub/board files. \`focus\` is capped to ${maxFocusChars} chars. Nothing changes until the turn ends, so finish your reply as usual.`;
}

function buildMethodDescription(hasCompactMethods: boolean, shakeThreshold: number): string {
  if (!hasCompactMethods) {
    return "Compaction method: 'native' (install compact-methods to enable 'shake' and 'handoff')";
  }
  const thr = formatTokens(shakeThreshold);
  return `3-way choice: 'shake' first when shakeableTokens >= ${thr} (fast, zero LLM tokens, lossless prose); 'native' when shakeableTokens < ${thr} and mid-task (preserves disproved hypotheses/narrative trail; omit focus for background precompute); 'handoff' (bounded <= 8k tokens) when shakeableTokens < ${thr} at a task boundary or for long-lived coordinators with external tracker state`;
}

const FINISHED_TASK = {
  type: "noul",
  instructions:
    "Classify whether this assistant message ends a self-contained task: the work it was doing is done or reported, and it does not announce further steps it is about to take or ask the user to decide something.",
} as const;

type Ask = { decision: { decide: (r: object) => Promise<{ answers: Record<string, { type: string; noul?: number }> }> } };
type CompactMethodsApi = {
  compactMethods?: {
    capabilities?: () => Promise<{ methods?: string[]; protectTokens?: number }>;
  };
};

const tokens = (s: string) => Math.ceil(s.length / 4);
const FENCE_OPEN = /^([ \t]*)(`{3,}|~{3,})(.*)$/;

function messageTokens(m: SessionMessage): number {
  let n = tokens(m.text ?? "");
  for (const u of m.toolUses ?? []) n += tokens(JSON.stringify(u.input ?? {})) + tokens(u.text ?? "");
  for (const r of m.toolResults ?? []) n += tokens(r.text ?? "");
  return n;
}

function fencedBlockSavings(text: string): number {
  if (!text || tokens(text) < MIN_SHAKE_TOKENS) return 0;
  let saved = 0;
  let fence: { marker: string; len: number; lines: string[] } | null = null;
  for (const line of text.split("\n")) {
    if (!fence) {
      const m = FENCE_OPEN.exec(line);
      if (m) {
        const marker = m[2]![0]!;
        const info = m[3]!;
        if (marker !== "`" || !info.includes("`")) {
          fence = { marker, len: m[2]!.length, lines: [line] };
        }
      }
      continue;
    }
    fence.lines.push(line);
    const trimmed = line.trim();
    if (trimmed.length >= fence.len && [...trimmed].every(ch => ch === fence!.marker)) {
      const blockTokens = tokens(fence.lines.join("\n"));
      if (blockTokens >= MIN_SHAKE_TOKENS) saved += Math.max(0, blockTokens - POINTER_TOKENS);
      fence = null;
    }
  }
  return saved;
}

/** Approximate tokens recoverable by `shake` outside the protected tail (matches compact-methods). */
export function computeShakeableTokens(messages: readonly SessionMessage[], protectTokens = DEFAULT_PROTECT_TOKENS): number {
  if (messages.length === 0) return 0;
  let tail = 0;
  let cut = messages.length;
  while (cut > 0 && tail + messageTokens(messages[cut - 1]!) <= protectTokens) tail += messageTokens(messages[--cut]!);

  let saved = 0;
  for (let i = 0; i < cut; i++) {
    const m = messages[i]!;
    saved += fencedBlockSavings(m.text ?? "");
    for (const u of m.toolUses ?? []) {
      const n = tokens(u.text ?? "");
      if (n >= MIN_SHAKE_TOKENS) saved += Math.max(0, n - POINTER_TOKENS);
    }
    for (const r of m.toolResults ?? []) {
      const n = tokens(r.text ?? "");
      if (n >= MIN_SHAKE_TOKENS) saved += Math.max(0, n - POINTER_TOKENS);
    }
  }
  return saved;
}

async function estimateShakeableTokens($: EngineInterface, protectTokens: number): Promise<number> {
  try {
    const messages = await $.session.messages();
    if (!Array.isArray(messages)) return 0;
    return computeShakeableTokens(messages, protectTokens);
  } catch {
    return 0;
  }
}

async function detectCompactMethods($: EngineInterface): Promise<{ active: boolean; protectTokens?: number }> {
  try {
    const caps = await ($ as unknown as CompactMethodsApi).compactMethods?.capabilities?.();
    if (caps && Array.isArray(caps.methods) && caps.methods.includes("shake")) {
      return { active: true, protectTokens: typeof caps.protectTokens === "number" ? caps.protectTokens : undefined };
    }
  } catch {
    // compact-methods not loaded or plugin noun routing unavailable
  }
  try {
    const dirs = await $.env.get("CLAUDE_CODE_PLUGIN_DIRS");
    if (typeof dirs === "string" && dirs.split(/[:;]/).some(d => /(^|[/\\])compact-methods([/\\]?)$/.test(d.trim()))) {
      return { active: true };
    }
  } catch {
    // env.get unavailable in minimal test harness
  }
  try {
    const home = await $.env.get("HOME");
    if (home) {
      const raw = await $.fs.read(`${home}/.claude/settings.json`);
      const parsed = JSON.parse(raw) as { enabledPlugins?: Record<string, unknown> };
      const enabled = parsed?.enabledPlugins;
      if (enabled && typeof enabled === "object") {
        for (const [k, v] of Object.entries(enabled)) {
          if ((k === "compact-methods" || k.startsWith("compact-methods@")) && v === true) {
            return { active: true };
          }
        }
      }
    }
  } catch {
    // settings.json absent, unreadable, or fs.read unavailable
  }
  return { active: false };
}

function clampFocus(raw: string, maxChars: number): { focus: string; truncated: boolean; originalLength: number } {
  const trimmed = raw.trim();
  if (trimmed.length <= maxChars) return { focus: trimmed, truncated: false, originalLength: trimmed.length };
  return { focus: trimmed.slice(0, maxChars).trimEnd(), truncated: true, originalLength: trimmed.length };
}

function buildHint(
  percent: number,
  shakeable: number,
  shakeThreshold: number,
  maxFocusChars: number,
  forNudgeTurn: boolean,
  hasCompactMethods: boolean,
): string {
  const pct = Math.round(percent);
  if (!hasCompactMethods) {
    const nativeAdvice = `omit focus when possible so background precomputed compaction can be reused, or keep focus <= ${maxFocusChars} chars`;
    return forNudgeTurn
      ? `Context is ${pct}% full and this looks like the end of a task. If it is, call the ${TOOL} tool (${nativeAdvice}), then reply only "ok". If the work isn't finished, reply only "no".`
      : `Context is ${pct}% full. When you finish the task this prompt starts, call the ${TOOL} tool (${nativeAdvice}).`;
  }
  const preferShake = shakeable >= shakeThreshold;
  const twoWay = `use method: "handoff" (bounded <= 8k tokens) at a task boundary or for long-lived coordinators whose durable state lives in external trackers/GitHub, or method: "native" when mid-task (keeping disproved hypotheses and narrative trail; omit focus when possible so background precomputed compaction can be reused, or keep focus <= ${maxFocusChars} chars)`;
  if (forNudgeTurn) {
    return preferShake
      ? `Context is ${pct}% full (~${shakeable} shakeableTokens in old tool outputs/code blocks) and this looks like the end of a task. If it is, call the ${TOOL} tool with method: "shake" first (fast, zero LLM tokens, lossless prose) — otherwise ${twoWay} — then reply only "ok". If the work isn't finished, reply only "no".`
      : `Context is ${pct}% full (~${shakeable} shakeableTokens) and this looks like the end of a task. If it is, call the ${TOOL} tool: ${twoWay}, then reply only "ok". If the work isn't finished, reply only "no".`;
  }
  return preferShake
    ? `Context is ${pct}% full. When you finish the task this prompt starts, call the ${TOOL} tool (~${shakeable} shakeableTokens in old tool outputs/code blocks): use method: "shake" first (fast, zero LLM tokens, lossless prose); if prose still dominates afterward, ${twoWay}.`
    : `Context is ${pct}% full. When you finish the task this prompt starts, call the ${TOOL} tool (~${shakeable} shakeableTokens): ${twoWay}.`;
}

/** Whether this turn looks like a finished task, by the decision model. */
async function looksFinished($: EngineInterface, answer: string): Promise<boolean> {
  try {
    // Without decision-model `$.decision` is undefined and this throws a TypeError, caught below.
    const r = await ($ as unknown as Ask).decision.decide({ purpose: "self-compact", state: answer.slice(-2000), questions: { done: FINISHED_TASK } });
    const a = r.answers.done;
    return a?.type === "noul" && (a.noul ?? 0) >= 0.5;
  } catch {
    return false;
  }
}

/**
 * How full the context is, in percent of the window auto-compaction measures against. That window
 * can be much smaller than the model's (CLAUDE_CODE_AUTO_COMPACT_WINDOW), and `context.percent`
 * is of the model's, so a threshold on it could sit past the point where auto-compaction fires.
 */
async function fill($: EngineInterface): Promise<number> {
  const { context } = await $.session.usage({ breakdown: "summary" });
  const b = context.breakdown;
  return b && b.rawMaxTokens > 0 ? (100 * b.totalTokens) / b.rawMaxTokens : (context.percent ?? 0);
}

async function compact($: EngineInterface, method: string, focus: string, maxFocusChars: number, hasCompactMethods: boolean) {
  const safeFocus = clampFocus(focus, maxFocusChars).focus;
  // Shake ignores custom focus; native with empty focus passes "" so Claude Code can reuse its
  // background precomputed compaction instead of forcing a custom-focus synchronous compact.
  // When compact-methods is active, prefix native focuses that start with a reserved method keyword
  // ("shake", "handoff", "native") with "native " so compact-methods strips it cleanly.
  const args =
    method === "shake"
      ? "shake"
      : method === "native"
        ? hasCompactMethods && safeFocus && RESERVED_METHOD_PREFIX.test(safeFocus)
          ? `native ${safeFocus}`
          : safeFocus
        : [method, safeFocus].filter(Boolean).join(" ");
  const detail = method !== "shake" && safeFocus ? ` (keep: ${safeFocus.slice(0, 60)})` : "";
  $.ui.toast(`self-compact: ${method === "shake" ? "shaking" : "compacting"}${detail}`);
  await $.command.run({ command: "compact", args }).catch(() => {});
}

export const register: Register = (on, options) => {
  const threshold = Number(options.threshold ?? 60);
  const toolFloor = Number(options.toolFloor ?? 20);
  const nudge = options.nudge !== false;
  const rawDefaultMethod = String(options.method || "native");
  const defaultMethod: CompactMethod = VALID_METHODS.has(rawDefaultMethod) ? (rawDefaultMethod as CompactMethod) : "native";
  const shakeThreshold = Number(options.shakeThreshold ?? DEFAULT_SHAKE_THRESHOLD);
  const configuredProtectTokens = options.protectTokens !== undefined ? Number(options.protectTokens) : undefined;
  let protectTokens = configuredProtectTokens ?? DEFAULT_PROTECT_TOKENS;
  const maxFocusChars = Number(options.maxFocusChars ?? DEFAULT_MAX_FOCUS_CHARS);
  const idleSeconds = Number(options.idleSeconds ?? 1800);

  let requested: { method?: CompactMethod; focus: string } | undefined; // the model's request, once it called the tool this turn
  let nudgePending = false; // the next main turn answers our nudge
  let hasDecision = false; // whether decision-model is loaded, checked at session start
  let hasCompactMethods = false; // whether compact-methods is loaded/enabled, checked at session start
  let toolRegistered = false; // whether compact_after_turn exists, so a prompt may name it
  let turns = 0;
  let compactedAt = -2; // the turn the last compaction was queued at
  let generation = 0; // bumped by every prompt; an idle timer fires only if nothing came since

  on("session.start", async ($, e, next) => {
    // Probe decision-model without letting its absence (an undefined `$.decision`) skip the registration below.
    try {
      await ($ as unknown as Ask).decision.decide({ purpose: "self-compact", state: "", questions: {} });
      hasDecision = true;
    } catch {
      hasDecision = false;
    }
    const cm = await detectCompactMethods($);
    hasCompactMethods = cm.active;
    if (configuredProtectTokens === undefined && cm.protectTokens !== undefined) {
      protectTokens = cm.protectTokens;
    }
    try {
      await $.tool.register({
        name: TOOL,
        description: buildToolDescription(hasCompactMethods, shakeThreshold, maxFocusChars),
        inputSchema: {
          type: "object",
          properties: {
            method: {
              type: "string",
              enum: hasCompactMethods ? ["shake", "handoff", "native"] : ["native"],
              description: buildMethodDescription(hasCompactMethods, shakeThreshold),
            },
            focus: {
              type: "string",
              description: `What the summary must keep for the next task (max ${maxFocusChars} chars; omit for shake or native precomputed compaction)`,
            },
          },
        },
      });
      toolRegistered = true;
    } catch {
      toolRegistered = false; // no tool to call, so no prompt may tell the model to call it
    }
    return next(e);
  });

  // ponytail: matched by hand because the generated types list only MCP tools connected when the mod was saved.
  on("tool.call", async ($, e, next) => {
    if ((e.tool as string) !== TOOL_ID) return next(e);
    if (e.agentId) return { isError: true, result: "compact_after_turn is for the main conversation" };

    const rawMethod = (e as unknown as { method?: unknown }).method;
    let method: CompactMethod | undefined;
    if (rawMethod !== undefined) {
      if (typeof rawMethod !== "string" || !VALID_METHODS.has(rawMethod)) {
        return {
          isError: true,
          result: `compact_after_turn method must be one of: shake, handoff, native (got ${JSON.stringify(rawMethod)})`,
        };
      }
      method = rawMethod as CompactMethod;
    }
    if (!hasCompactMethods && method && method !== "native") {
      return {
        isError: true,
        result: `compact_after_turn method "${method}" requires the compact-methods plugin to be installed and enabled`,
      };
    }

    const { focus, truncated, originalLength } = clampFocus(String((e as unknown as { focus?: unknown }).focus ?? ""), maxFocusChars);
    if (truncated) {
      $.ui.toast(`self-compact: focus truncated from ${originalLength} to ${maxFocusChars} chars`);
    }
    requested = { method, focus };
    return {
      result: truncated
        ? `Compaction will run when this turn ends (focus truncated from ${originalLength} to ${maxFocusChars} chars).`
        : "Compaction will run when this turn ends.",
    };
  });

  // Without a decision model: a person's prompt above the threshold carries the fill level and
  // shakeableTokens, so the model can compact on its own after the task it starts. Attached to the
  // prompt rather than the system prompt, which would break the prompt cache each time it changed.
  on("prompt.submit", async ($, e, next) => {
    generation++;
    if (!nudge || !toolRegistered || hasDecision || e.origin.kind === "plugin") return next(e);
    const percent = await fill($);
    if (percent < threshold) return next(e);
    const shakeable = hasCompactMethods ? await estimateShakeableTokens($, protectTokens) : 0;
    const line = buildHint(percent, shakeable, shakeThreshold, maxFocusChars, false, hasCompactMethods);
    return next({ ...e, context: [...(e.context ?? []), line] });
  });

  on("turn.complete", async ($, e, next) => {
    const done = await next(e);
    if (e.agentId || e.isAborted || e.reason !== "answer") return done;
    turns++;
    const answered = nudgePending;
    nudgePending = false;
    const percent = await fill($);

    if (requested !== undefined) {
      const req = requested;
      requested = undefined;
      // A second request right after one (say from a resumed turn) would compact twice.
      if (percent >= toolFloor && turns - compactedAt >= 2) {
        compactedAt = turns;
        let chosen: CompactMethod;
        if (!hasCompactMethods) {
          chosen = "native";
        } else if (req.method) {
          chosen = req.method;
        } else {
          const shakeable = await estimateShakeableTokens($, protectTokens);
          chosen = shakeable >= shakeThreshold ? "shake" : defaultMethod;
        }
        void compact($, chosen, req.focus, maxFocusChars, hasCompactMethods);
      }
      return done;
    }
    if (percent < threshold) return done;

    // Armed after the nudge's answer too: the nudge prompt bumped `generation` and so dropped the
    // timer armed before it, and a declined nudge is the turn most likely to precede a long idle.
    const idle = generation;
    if (idleSeconds > 0) {
      void (async () => {
        await $.clock.sleep(idleSeconds * 1000);
        if (generation !== idle || (await $.prompt.read()).text.trim()) return;
        if ((await fill($)) >= threshold) await compact($, hasCompactMethods ? defaultMethod : "native", "", maxFocusChars, hasCompactMethods);
      })().catch(() => {});
    }

    if (answered || !nudge || !toolRegistered || !hasDecision) return done; // one nudge per finished task
    if (!(await looksFinished($, e.answer))) return done;
    const shakeable = hasCompactMethods ? await estimateShakeableTokens($, protectTokens) : 0;
    nudgePending = true;
    $.ui.toast("self-compact: asking the model whether to compact");
    void $.prompt
      .submit({
        text: buildHint(percent, shakeable, shakeThreshold, maxFocusChars, true, hasCompactMethods),
      })
      .catch(() => {
        nudgePending = false;
      });
    return done;
  });
};
