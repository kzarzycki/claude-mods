// Shake, after oh-my-pi's compaction/shake.ts: drop heavy, recoverable content out of the live
// context with no model call. Tool output and large fenced code blocks older than the protected
// tail are moved to files and replaced by one-line pointers the model can Read back.
//
// ponytail: sized by chars/4 rather than a tokenizer; XML <tag> blocks in prose are not elided yet.

import type { SessionMessage } from "claude-code";

export type Offload = { id: string; path: string; text: string };

const tokens = (s: string) => Math.ceil(s.length / 4);
const MIN_TOKENS = 400;

export function messageTokens(m: SessionMessage): number {
  let n = tokens(m.text);
  for (const u of m.toolUses) n += tokens(JSON.stringify(u.input ?? {})) + tokens(u.text ?? "");
  for (const r of m.toolResults ?? []) n += tokens(r.text);
  return n;
}

const FENCE_OPEN = /^([ \t]*)(`{3,}|~{3,})(.*)$/;

function shakeFencedBlocks(
  text: string,
  msgIndex: number,
  pointer: (id: string, text: string, kind: string) => string,
): { text: string; changed: boolean } {
  if (!text || tokens(text) < MIN_TOKENS) return { text, changed: false };
  const lines = text.split("\n");
  const out: string[] = [];
  let changed = false;
  let blockIdx = 0;
  let fence: { marker: string; len: number; lang: string; lines: string[] } | null = null;

  for (const line of lines) {
    if (!fence) {
      const m = FENCE_OPEN.exec(line);
      if (m) {
        const marker = m[2]![0]!;
        const info = m[3]!;
        // CommonMark: backtick fence info strings cannot contain backticks (skips inline ```x```).
        if (marker !== "`" || !info.includes("`")) {
          fence = { marker, len: m[2]!.length, lang: info.trim(), lines: [line] };
          continue;
        }
      }
      out.push(line);
      continue;
    }

    fence.lines.push(line);
    const trimmed = line.trim();
    if (trimmed.length >= fence.len && [...trimmed].every(ch => ch === fence!.marker)) {
      const block = fence.lines.join("\n");
      if (tokens(block) >= MIN_TOKENS) {
        const kind = fence.lang ? `fenced ${fence.lang} code block` : "fenced code block";
        out.push(pointer(`msg-${msgIndex}-code-${blockIdx++}`, block, kind));
        changed = true;
      } else {
        out.push(...fence.lines);
      }
      fence = null;
    }
  }

  // Leave unclosed fences intact so we never corrupt partial/malformed markdown.
  if (fence) out.push(...fence.lines);
  return changed ? { text: out.join("\n"), changed: true } : { text, changed: false };
}

/**
 * Shake `messages`, keeping the newest `protectTokens` intact. `dir` is where offloaded text will
 * be written (by the caller); the pointers name files under it.
 */
export function shake(messages: readonly SessionMessage[], protectTokens: number, dir: string): { messages: SessionMessage[]; offloads: Offload[]; saved: number } {
  let tail = 0;
  let cut = messages.length;
  while (cut > 0 && tail + messageTokens(messages[cut - 1]!) <= protectTokens) tail += messageTokens(messages[--cut]!);

  const offloads: Offload[] = [];
  let saved = 0;
  const pointer = (id: string, text: string, kind = "tool output") => {
    const path = `${dir}/${id}.txt`;
    if (!offloads.some(o => o.id === id)) offloads.push({ id, path, text });
    const note = `[shaken: ${text.length} characters of ${kind} moved to ${path}; Read it if you need it]`;
    saved += tokens(text) - tokens(note);
    return note;
  };

  const out = messages.map((m, i) => {
    if (i >= cut) return m;
    let changed = false;
    const textResult = shakeFencedBlocks(m.text, i, pointer);
    if (textResult.changed) changed = true;
    const toolUses = m.toolUses.map(u => {
      if (!u.text || tokens(u.text) < MIN_TOKENS) return u;
      changed = true;
      const { result: _drop, ...rest } = u;
      return { ...rest, text: pointer(u.tool_use_id, u.text) };
    });
    const toolResults = m.toolResults?.map(r => {
      if (tokens(r.text) < MIN_TOKENS) return r;
      changed = true;
      const { result: _drop, ...rest } = r;
      return { ...rest, text: pointer(r.tool_use_id, r.text) };
    });
    if (!changed) return m;
    // Without its handle the engine rebuilds the message from role, text and the tool blocks.
    const { handle: _handle, ...plain } = m;
    return { ...plain, text: textResult.text, toolUses, ...(toolResults ? { toolResults } : {}) };
  });
  return { messages: out, offloads, saved };
}
