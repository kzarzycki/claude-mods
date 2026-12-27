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

const SHA256_K = [
  0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
  0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
  0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
  0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
  0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
  0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
  0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
  0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
];

function utf8Bytes(input: string): number[] {
  const bytes: number[] = [];
  for (let i = 0; i < input.length; i++) {
    let cp = input.charCodeAt(i);
    if (cp >= 0xd800 && cp <= 0xdbff && i + 1 < input.length) {
      const lo = input.charCodeAt(i + 1);
      if (lo >= 0xdc00 && lo <= 0xdfff) {
        cp = 0x10000 + ((cp - 0xd800) << 10) + (lo - 0xdc00);
        i++;
      }
    }
    if (cp < 0x80) bytes.push(cp);
    else if (cp < 0x800) bytes.push(0xc0 | (cp >> 6), 0x80 | (cp & 0x3f));
    else if (cp < 0x10000) bytes.push(0xe0 | (cp >> 12), 0x80 | ((cp >> 6) & 0x3f), 0x80 | (cp & 0x3f));
    else bytes.push(0xf0 | (cp >> 18), 0x80 | ((cp >> 12) & 0x3f), 0x80 | ((cp >> 6) & 0x3f), 0x80 | (cp & 0x3f));
  }
  return bytes;
}

/** 12-hex-char SHA-256 prefix (pure TS, no runtime imports) to prevent offload filename collisions across rewinds. */
export function shortHash(input: string): string {
  const bytes = utf8Bytes(input);
  const bitLen = bytes.length * 8;
  bytes.push(0x80);
  while (bytes.length % 64 !== 56) bytes.push(0);
  const hi = Math.floor(bitLen / 0x100000000);
  const lo = bitLen >>> 0;
  bytes.push((hi >>> 24) & 0xff, (hi >>> 16) & 0xff, (hi >>> 8) & 0xff, hi & 0xff);
  bytes.push((lo >>> 24) & 0xff, (lo >>> 16) & 0xff, (lo >>> 8) & 0xff, lo & 0xff);

  let h0 = 0x6a09e667, h1 = 0xbb67ae85, h2 = 0x3c6ef372, h3 = 0xa54ff53a;
  let h4 = 0x510e527f, h5 = 0x9b05688c, h6 = 0x1f83d9ab, h7 = 0x5be0cd19;
  const w = new Array<number>(64);

  for (let off = 0; off < bytes.length; off += 64) {
    for (let i = 0; i < 16; i++) {
      const j = off + i * 4;
      w[i] = ((bytes[j]! << 24) | (bytes[j + 1]! << 16) | (bytes[j + 2]! << 8) | bytes[j + 3]!) >>> 0;
    }
    for (let i = 16; i < 64; i++) {
      const s0 = ((w[i - 15]! >>> 7) | (w[i - 15]! << 25)) ^ ((w[i - 15]! >>> 18) | (w[i - 15]! << 14)) ^ (w[i - 15]! >>> 3);
      const s1 = ((w[i - 2]! >>> 17) | (w[i - 2]! << 15)) ^ ((w[i - 2]! >>> 19) | (w[i - 2]! << 13)) ^ (w[i - 2]! >>> 10);
      w[i] = (w[i - 16]! + s0 + w[i - 7]! + s1) >>> 0;
    }
    let a = h0, b = h1, c = h2, d = h3, e = h4, f = h5, g = h6, h = h7;
    for (let i = 0; i < 64; i++) {
      const S1 = ((e >>> 6) | (e << 26)) ^ ((e >>> 11) | (e << 21)) ^ ((e >>> 25) | (e << 7));
      const ch = (e & f) ^ (~e & g);
      const t1 = (h + S1 + ch + SHA256_K[i]! + w[i]!) >>> 0;
      const S0 = ((a >>> 2) | (a << 30)) ^ ((a >>> 13) | (a << 19)) ^ ((a >>> 22) | (a << 10));
      const maj = (a & b) ^ (a & c) ^ (b & c);
      const t2 = (S0 + maj) >>> 0;
      h = g; g = f; f = e; e = (d + t1) >>> 0;
      d = c; c = b; b = a; a = (t1 + t2) >>> 0;
    }
    h0 = (h0 + a) >>> 0; h1 = (h1 + b) >>> 0; h2 = (h2 + c) >>> 0; h3 = (h3 + d) >>> 0;
    h4 = (h4 + e) >>> 0; h5 = (h5 + f) >>> 0; h6 = (h6 + g) >>> 0; h7 = (h7 + h) >>> 0;
  }

  return `${h0.toString(16).padStart(8, "0")}${h1.toString(16).padStart(8, "0")}`.slice(0, 12);
}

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
        out.push(pointer(`msg-${msgIndex}-code-${blockIdx++}-${shortHash(block)}`, block, kind));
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
