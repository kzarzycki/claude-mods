// Self-check for the kernel, outside Claude Code: `bun plugins/code-mode/kernel/kernel.check.ts`.
// Plays the mod's part: runs scripts over the socket and answers host calls with a fake host whose
// Bash, Read, Edit and Write answer in the shapes Claude Code's tools give $.tool.call.
import { existsSync, mkdirSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";

const WAIT_MS = 300;
const sock = join(tmpdir(), `code-mode-check-${process.pid}.sock`);
const child = Bun.spawn([process.execPath, join(import.meta.dir, "kernel.ts"), sock, String(WAIT_MS)], { stdout: "pipe", stderr: "inherit" });
await child.stdout.getReader().read(); // ready line
const dir = mkdtempSync(join(tmpdir(), "code-mode-check-"));

const post = (path: string, body: unknown, at = sock) =>
  fetch(`http://localhost${path}`, { method: "POST", body: JSON.stringify(body), unix: at } as any).then(r => r.json() as Promise<any>);
/** A kernel of its own, for checks that restart one. */
async function kernel(path: string, marker: string, ...more: string[]) {
  const k = Bun.spawn([process.execPath, join(import.meta.dir, "kernel.ts"), path, String(WAIT_MS), marker, ...more], { stdout: "pipe", stderr: "inherit" });
  await k.stdout.getReader().read();
  return k;
}
const get = (path: string) => fetch(`http://localhost${path}`, { unix: sock } as any).then(r => r.json() as Promise<any>);

/** Claude Code's tools, as $.tool.call answers them (probed shapes). */
const bashDescriptions: string[] = [];
function fakeTool(tool: string, a: any): unknown {
  if (tool === "Bash" && /bg-(error|only-path|only-task|empty-task|empty-path|number-task|object-path)/.test(a.command)) {
    // Partial or failed answers that carry background fields: none of them is a moved command.
    const kind = /bg-(\S+)/.exec(a.command)![1];
    const path = join(dir, "tasks", "bk2.output");
    if (kind === "error") return { text: "Exit code 143\nCommand timed out after 3s", result: { stdout: "", stderr: "", backgroundTaskId: "bk2", backgroundOutputPath: path }, isError: true };
    const bg = {
      "only-path": { backgroundOutputPath: path },
      "only-task": { backgroundTaskId: "bk2" },
      "empty-task": { backgroundTaskId: "", backgroundOutputPath: path },
      "empty-path": { backgroundTaskId: "bk2", backgroundOutputPath: "" },
      "number-task": { backgroundTaskId: 7, backgroundOutputPath: path },
      "object-path": { backgroundTaskId: "bk2", backgroundOutputPath: { path } },
    }[kind];
    return { text: "hi", result: { stdout: "hi", stderr: "", ...bg }, isError: false };
  }
  if (tool === "Bash") {
    bashDescriptions.push(a.description);
    // A command past its timeout, as Claude Code answers when it moves one to the background (probed, #58).
    if (a.timeout && a.command.includes("serve-forever")) {
      const path = join(dir, "tasks", "bk1.output");
      return { text: `started\nCommand did not complete within its ${a.timeout / 1000}s timeout and was moved to the background (ID: bk1). Output is being written to: ${path}.`, result: { stdout: "started", stderr: "", interrupted: false, isImage: false, noOutputExpected: false, backgroundTaskId: "bk1", backgroundOutputPath: path, timedOutAfterMs: a.timeout }, isError: false };
    }
    const r = Bun.spawnSync(["bash", "-c", `${a.command} 2>&1`]);
    const out = r.stdout.toString();
    // Claude Code saves a large output to a file and leaves stdout empty.
    if (a.command.includes("BIGOUT")) {
      const p = join(tmpdir(), "kernel-check-big.txt");
      writeFileSync(p, "line\n".repeat(3000));
      return { text: "<persisted-output>saved</persisted-output>", result: { stdout: "", stderr: "", persistedOutputPath: p }, isError: false };
    }
    if (a.command.includes("QUIETOK")) return { text: "(Bash completed with no output)", result: { stdout: "", stderr: "" }, isError: false };
    if (a.command.includes("UNREADABLE")) return { text: "preview of it", result: { stdout: "", stderr: "", persistedOutputPath: join(tmpdir(), "kernel-check-missing.txt") }, isError: false };
    if (a.command.includes("EMPTYSTDOUT")) return { text: "from text", result: { stdout: "", stderr: "" }, isError: false };
    return r.exitCode === 0
      ? { text: out, result: { stdout: out, stderr: "" }, isError: false }
      : { text: `Exit code ${r.exitCode}\n${out}`, isError: true };
  }
  if (tool === "Read") {
    let text: string;
    try { text = readFileSync(a.file_path, "utf8"); } catch { return { text: "<tool_use_error>File does not exist.</tool_use_error>", isError: true }; }
    const all = text.split("\n");
    const lines = all.slice(a.offset - 1, a.offset - 1 + a.limit);
    // Read refuses a page over its token budget; here, over 8000 characters.
    if (lines.join("\n").length > 8000) return { text: "File content (9999 tokens) exceeds maximum allowed tokens (2000). Use offset and limit.", isError: true };
    return { text: "numbered", result: { type: "text", file: { filePath: a.file_path, content: lines.join("\n"), numLines: lines.length, startLine: a.offset, totalLines: all.length } }, isError: false };
  }
  if (tool === "Edit") {
    const text = readFileSync(a.file_path, "utf8");
    if (!text.includes(a.old_string)) return { text: "String to replace not found in file.", isError: true };
    writeFileSync(a.file_path, a.replace_all ? text.split(a.old_string).join(a.new_string) : text.replace(a.old_string, () => a.new_string));
    return { text: "ok", isError: false };
  }
  if (tool === "Write") return (mkdirSync(dirname(a.file_path), { recursive: true }), writeFileSync(a.file_path, a.content), { text: "ok", isError: false });
  if (tool === "mcp__x__boom") return { text: "server said no", isError: true };
  return { text: `content of ${a.file_path}`, isError: false };
}
const TOOLS = [
  { name: "Bash", description: "Executes a bash command. More text." },
  { name: "mcp__linear__create_issue", description: "Create a Linear issue. Needs a team." },
];

/** Run a script to completion, answering host calls the way the mod would. */
async function run(code: string, answer: (kind: string, payload: any) => unknown = () => null, at = sock) {
  let ev = await post("/run", { code, cwd: dir }, at);
  const cell = ev.cell;
  const calls: string[] = [];
  let waits = 0;
  while (ev.status === "call" || ev.status === "wait") {
    if (ev.status === "wait") { waits++; ev = await post("/next", { cell }, at); continue; }
    calls.push(`${ev.kind}:${ev.payload?.tool ?? ""}`);
    try {
      const value = ev.kind === "tool" ? fakeTool(ev.payload.tool, ev.payload.args) : ev.kind === "tools" ? TOOLS : await answer(ev.kind, ev.payload);
      ev = await post("/resume", { callId: ev.callId, ok: true, value, cell }, at);
    } catch (e) {
      ev = await post("/resume", { callId: ev.callId, ok: false, error: String(e), cell }, at);
    }
  }
  return { ...ev, calls, waits };
}

let failed = 0;
function check(name: string, cond: boolean, detail?: unknown) {
  console.log(`${cond ? "ok  " : "FAIL"} ${name}`);
  if (!cond) {
    failed++;
    console.log("     ", JSON.stringify(detail));
  }
}

try {
  const a = await run("const x = 40\nfunction add(a, b) { return a + b }");
  check("declarations run", a.status === "done", a);

  const b = await run("add(x, 2)");
  check("state survives across calls, trailing expression is the value", b.value === "42", b);

  const m = await run("const out = 3;\n({\n  total: out,\n})");
  check("a multi-line trailing object is the value", m.value === "total: 3", m);

  const mc = await run("[1, 2, 3]\n  .map(n => n * 2)\n  .join(',') // doubled");
  check("a multi-line method chain with a trailing comment is the value", mc.value === "2,4,6", mc);

  const blk = await run("if (true) {\n  1\n}");
  check("a script ending in a block has no value", blk.status === "done" && blk.value === undefined, blk);

  const c = await run("self.log('hi', { n: 1 })\nconsole.log('quiet')\nconsole.tail(1)");
  check("self.log reaches the output, console goes to the ring", c.output.includes("hi") && !c.output.includes("quiet") && c.value === "quiet", c);

  // $ through the Bash tool
  const s1 = await run("const name = \"it's here\"\nawait $`echo ${name} ${['a b', 'c']}`.text()");
  check("$ quotes each value as one argument, arrays one per item", s1.value === "it's here a b c\n" && s1.calls[0] === "tool:Bash", s1);

  const bigShell = await run("const r = await $`echo BIGOUT`\nJSON.stringify({ n: r.stdout.split('\\n').length, t: r.truncated, w: r.whole, note: r.note })");
  const bs = bigShell.status === "done" ? JSON.parse(bigShell.value) : {};
  check("a large $ output saved to a file is read back, one page of it", bs.n === 1000, bigShell);
  check("a large saved $ output is marked truncated and not whole, the note names the file", bs.t === true && bs.w === false && String(bs.note).includes("kernel-check-big.txt"), bigShell);

  const unread = await run("const r = await $`echo UNREADABLE`\nJSON.stringify({ out: r.stdout, t: r.truncated, w: r.whole, note: r.note })");
  const ur = unread.status === "done" ? JSON.parse(unread.value) : {};
  check("a saved $ output that can't be read back keeps the preview, truncated, not whole, with a note", ur.out === "preview of it" && ur.t === true && ur.w === false && String(ur.note).includes("could not be read back"), unread);

  const silentOk = await run("JSON.stringify(await $`echo QUIETOK`.text())");
  check("a silent success stays an empty stdout, not Bash's status message", silentOk.value === '""', silentOk);

  const em = await run("await $`echo EMPTYSTDOUT`.text()");
  check("an empty stdout falls back to the result text", em.value === "from text", em);

  // The call's description is the command's first line, for the mod's call list; a leading newline must not empty it.
  bashDescriptions.length = 0;
  await run("await $`\n  echo first\n  echo second`.text()");
  check("a $ call's description is its command's first line, trimmed", bashDescriptions[0] === "echo first", bashDescriptions);

  const s2 = await run("await $`exit 3`");
  check("a non-zero exit throws ShellError", s2.status === "error" && s2.error.includes("ShellError: exit 3"), s2);

  const s3 = await run("const r = await $`echo out; exit 3`.nothrow()\n[r.exitCode, r.stdout]");
  check("nothrow() gives the exit code and output", s3.value?.includes("3") && s3.value.includes("out"), s3);

  const s4 = await run("(await $`grep nope /dev/null`).note");
  check("exit 1 from grep is an answer with a note", s4.status === "done" && s4.value?.includes("answer"), s4);

  const s5 = await run("await $`pwd`.cwd('/tmp').env({ GREETING: 'hey there' }).text() + await $`echo $GREETING`.env({ GREETING: 'yo' }).text()");
  check("cwd() and env() apply to the command", /tmp\n/.test(s5.value) && s5.value.endsWith("yo\n"), s5);

  const s6 = await run("await $('echo \"a  b\" | tr a A', 5000).text()");
  check("$(cmd) runs a string as written", s6.value === "A  b\n", s6);

  const s7 = await run("({status: $`echo one`, other: $`echo two`.text()})");
  check("promises in a returned object are awaited, keys rendered one by one", s7.value === "status: one\nother:\ntwo\n" || s7.value === "status:\none\n\nother:\ntwo\n", s7);

  const s8 = await run("const srv = await $`serve-forever`.timeout(3000)\nJSON.stringify({ exitCode: srv.exitCode, running: srv.running, stdout: srv.stdout, output: srv.output, json: JSON.parse(JSON.stringify(srv)) })");
  const bg = s8.status === "done" ? JSON.parse(s8.value) : {}, bgPath = join(dir, "tasks", "bk1.output");
  check("a command moved to the background resolves with running", bg.exitCode === null && bg.running?.taskId === "bk1" && bg.running.outputPath === bgPath && bg.stdout === "started"
    && bg.output === `started\n[running in the background as bk1; its output streams to ${bgPath}]` && bg.json.exitCode === null && bg.json.running?.outputPath === bgPath, s8);

  const s10 = await run("await $`bg-error`.timeout(3000)");
  const s11 = await run("const er = await $`bg-error`.timeout(3000).nothrow()\nJSON.stringify({ exitCode: er.exitCode, running: er.running ?? null })");
  check("a Bash error that carries background fields throws ShellError, and nothrow() gives its exit code and no running", s10.status === "error" && s10.error.includes("ShellError: exit 143") && s11.value === '{"exitCode":143,"running":null}', { s10, s11 });

  for (const kind of ["only-path", "only-task", "empty-task", "empty-path", "number-task", "object-path"]) {
    const p = await run(`const pa = await $\`bg-${kind}\`.timeout(3000)\nJSON.stringify({ exitCode: pa.exitCode, running: pa.running ?? null, output: pa.output })`);
    check(`an answer with ${kind.replace("-", " ")} reads as a command that ended`, p.value === '{"exitCode":0,"running":null,"output":"hi"}', p);
  }

  const s9 = await run("(await $`echo done`.timeout(3000)).running ?? 'none'");
  check("a command that ends in time has no running", s9.value === "none", s9);

  // files through Read, Edit and Write
  const f1 = await run("await write('sub/a.txt', 'alpha\\nbeta\\nalpha\\n')\nawait file('sub/a.txt').text()", () => null);
  check("write() then file().text() round-trips", f1.value === "alpha\nbeta\nalpha\n" && f1.calls.includes("tool:Write") && f1.calls.includes("tool:Read"), f1);

  const f2 = await run("await edit('sub/a.txt', 'alpha', 'x')");
  check("edit() refuses an ambiguous anchor", f2.status === "error" && f2.error.includes("2 matches"), f2);

  const f3 = await run("const e = await edit('sub/a.txt', [['beta', 'B'], ['B\\nalpha', 'C']])\n[e.replacements, await file('sub/a.txt').text()]");
  check("batch edit checks anchors in order and applies them", f3.value?.includes("2") && f3.value.includes("alpha\\nC\\n"), f3);

  const f4 = await run("await edit('sub/a.txt', 'zzz', 'y', { soft: true })");
  check("edit(..., {soft}) resolves ok: false", f4.value?.startsWith('ok: false'), f4);

  const f5 = await run("[await file('sub/a.txt').exists(), await file('nope.txt').exists()]");
  check("file().exists()", f5.value === "[\n  true,\n  false\n]", f5);

  // tools
  const t1 = await run("await tools.Read({ file_path: 'a.ts' })", () => null);
  check("tools.X calls a tool by name", t1.status === "done" && t1.calls[0] === "tool:Read", t1);

  const t2 = await run("await tools.mcp__x__boom({})");
  check("an MCP tool error throws", t2.status === "error" && t2.error.includes("server said no"), t2);

  const t3 = await run("({ found: await searchTools('linear issue'), d: await describeTool('Bash') })");
  check("searchTools and describeTool read the tool list", t3.value?.includes("mcp__linear__create_issue") && t3.value.includes("Executes a bash command"), t3);

  // long scripts: the kernel answers "wait" and the mod asks again
  const w = await run("await sleep(1000)\n'slept'");
  check("a long script sends wait events and still finishes", w.value === "slept" && w.waits >= 2, w);

  // The mod times its background threshold inside requests to the kernel: /run and /next answer "wait"
  // after the waitMs they are given (never later than WAIT_MS), and /sleep answers after its ms.
  const timed = async (path: string, body: object) => {
    const t0 = Date.now();
    const r = await post(path, body);
    return { r, ms: Date.now() - t0 };
  };
  const nw1 = await timed("/run", { code: "await sleep(5000)\n'late'", cwd: dir, waitMs: 50 });
  const nw2 = await timed("/next", { cell: nw1.r.cell, waitMs: 80 });
  const nw3 = await timed("/next", { cell: nw1.r.cell, waitMs: 60_000 });
  const sl = await timed("/sleep", { ms: 120 });
  await post("/cancel", { cell: nw1.r.cell });
  // /resume too: a script that waits in the kernel after a host call answers "wait" at the waitMs.
  const rw0 = await post("/run", { code: "await tools.Read({})\nawait sleep(5000)\n'late'", cwd: dir });
  const rw = await timed("/resume", { callId: rw0.callId, ok: true, value: {}, cell: rw0.cell, waitMs: 50 });
  await post("/cancel", { cell: rw0.cell });
  check("next and resume wait waitMs; sleep waits ms",
    nw1.r.status === "wait" && nw1.ms >= 45 && nw1.ms < WAIT_MS && nw2.r.status === "wait" && nw2.ms >= 75 && nw2.ms < WAIT_MS
      && nw3.r.status === "wait" && nw3.ms < WAIT_MS * 2 && sl.r.ok === true && sl.ms >= 115 && sl.ms < WAIT_MS
      && rw0.status === "call" && rw.r.status === "wait" && rw.ms >= 45 && rw.ms < WAIT_MS,
    { nw1, nw2, nw3, sl, rw0, rw });

  const big = await run("'x'.repeat(30000) + 'END'");
  check("a long value keeps head and tail", big.value.length < 21000 && big.value.endsWith("END") && big.value.includes("cut from the middle"), big.value.length);

  const f = await run("const r = await completion('2+2?', { model: 'haiku' })\nr", (kind, p) => (kind === "complete" ? `4 (${p.model})` : null));
  check("completion() reaches the host", f.value === "4 (haiku)", f);

  const g = await run("throw new Error('boom')");
  check("a thrown error is reported", g.status === "error" && g.error.includes("boom"), g);

  const h = await run("import { join } from 'node:path'\njoin('a', 'b')");
  check("static imports work and persist", h.value === "a/b", h);

  const i = await run("join('c', 'd')");
  check("an imported name survives to the next call", i.value === "c/d", i);

  // Out-of-band answers: two parallel agent calls, answered later via /answer while /next waits.
  let ev = await post("/run", { code: "const [p, q] = await Promise.all([agent('a'), agent('b')])\np + q", cwd: dir });
  const first = ev;
  ev = await post("/next", {});
  const second = ev;
  const waiting = post("/next", {});
  await post("/answer", { callId: second.callId, ok: true, value: "B" });
  await post("/answer", { callId: first.callId, ok: true, value: "A" });
  ev = await waiting;
  while (ev.status === "wait") ev = await post("/next", {});
  check("calls answered out of band via /answer + /next", first.kind === "agent" && second.kind === "agent" && ev.value === "AB", { first, second, ev });

  // An answer that lands after a "wait" and before the next /next: the event it causes must stay queued.
  ev = await post("/run", { code: "const late = await agent('x')\n'got ' + late", cwd: dir });
  const lateCall = ev;
  const parked = await post("/next", {});
  await post("/answer", { callId: lateCall.callId, ok: true, value: "it" });
  ev = await post("/next", {});
  for (let n = 0; ev.status === "wait" && n < 3; n++) ev = await post("/next", {});
  check("an event after a wait reaches the next /next", parked.status === "wait" && ev.value === "got it", { parked, ev });

  // An out-of-band answer wakes its script's waiting /next with "wait", so the mod sets the next wait
  // afresh (a timed script's own clock runs again once its subagent hands back); with no /next
  // waiting, the wake stays queued for the next one. Both scripts then wait forever, so only the wake ends the /next.
  const woken = await post("/run", { code: "await agent('y'); await new Promise(() => {})", cwd: dir });
  const wokenAt = Date.now(), asleep = post("/next", { cell: woken.cell, waitMs: 60_000 });
  await Bun.sleep(20);
  await post("/answer", { callId: woken.callId, ok: true, value: "y" });
  const wake = await asleep, wakeMs = Date.now() - wokenAt;
  const unwatched = await post("/run", { code: "await agent('z'); await new Promise(() => {})", cwd: dir });
  await post("/answer", { callId: unwatched.callId, ok: true, value: "z" });
  const askedAt = Date.now(), queued = await post("/next", { cell: unwatched.cell, waitMs: 60_000 }), queuedMs = Date.now() - askedAt;
  for (const c of [woken, unwatched]) await post("/cancel", { cell: c.cell });
  check("an answer wakes its script's waiting /next, or leaves the wake for the next one", woken.kind === "agent" && wake.status === "wait" && wakeMs < WAIT_MS / 2 && queued.status === "wait" && queuedMs < WAIT_MS / 2, { wake, wakeMs, queued, queuedMs });

  // what a model writes first: Node idioms (the trial session's failures)
  const r1 = await run("const { basename } = require('path')\nbasename('/a/hi')");
  check("require() works in a script", r1.value === "hi", r1);

  const r2 = await run("basename('/a/again')");
  check("a destructured declaration survives to the next script", r2.value === "again", r2);

  const r3 = await run("const [one, { two: deux = 2 }] = [1, {}]\nconst xs = [1, 2].map(n => {\n  return n * 10;\n});\n({ one, deux, xs })");
  check("a trailing value after a function body with return", r3.value === "one: 1\ndeux: 2\nxs:\n[\n  10,\n  20\n]", r3);

  const r4 = await run("[one, deux]");
  check("array and nested destructuring persist too", r4.value === "[\n  1,\n  2\n]", r4);

  const tpl = await run("const tplText = `\nclass Nope {}\nconst nope = 1\nasync function nah() {}\nimport x from 'y'\nreturn 5\n`\nconst afterTpl = 'kept'\n// const notMe = 1\n/*\nconst notMeEither = 2\n*/\ntplText.split('\\n').length");
  const tpl2 = await run("[afterTpl, typeof Nope, typeof nope, typeof nah, typeof notMe, typeof notMeEither, tplText.includes('globalThis')]");
  check("declarations inside a template or comment stay text", tpl.value === "7" && tpl2.value === JSON.stringify(["kept", "undefined", "undefined", "undefined", "undefined", "undefined", false], null, 2), { tpl, tpl2 });

  // A script that throws while calls are still queued: its error is the next event, the queued calls never run.
  const q = await run("await Promise.all([tools.mcp__x__boom({}), tools.Bash({ command: 'echo a' }), tools.Bash({ command: 'echo b' })])");
  check("a script's error overtakes the calls it left queued", q.status === "error" && q.error.includes("server said no") && q.calls.length === 1, q);
  // An answer to a call the ended script handed out earlier is dropped, not refused.
  ev = await post("/run", { code: "await Promise.all([agent('a'), Promise.reject(new Error('early'))])", cwd: dir });
  const orphan = ev.status === "call" ? ev : null;
  while (ev.status === "call" || ev.status === "wait") ev = await post("/next", {});
  const late2 = orphan ? await post("/answer", { callId: orphan.callId, ok: true, value: "x" }) : null;
  check("a late answer to an ended script's call is dropped", ev.status === "error" && ev.error.includes("early") && late2?.ok === true, { orphan, ev, late2 });

  // A value after the last top-level ; of the last line is the script's value.
  const semi = await run("const semiR = 1 + 1; 'got ' + semiR");
  const semi2 = await run("const semiS = 'a;b'; [semiS, (1, 2)]; semiS.length");
  const semi3 = await run("for (let i = 0; i < 2; i++) {}");
  check("a value after ; on the last line is the value", semi.value === "got 2" && semi2.value === "3" && semi3.status === "done" && semi3.value === undefined, { semi, semi2, semi3 });

  // Bun's REPL transform finds the value and the declarations wherever they stand on a line.
  const one = await run("const loopXs = []; for (const i of [1, 2]) { loopXs.push(i); } loopXs.join('-')");
  const two = await run("const sameA = 1; const sameB = 2; sameA + sameB");
  const three = await run("  const indented = 3\n  indented + sameB");
  const four = await run("[sameB, indented, loopXs.length].join()");
  check("a value after } and declarations anywhere on a line are kept", one.value === "1-2" && two.value === "3" && three.value === "5" && four.value === "2,3,2", { one, two, three, four });

  const quiet = [];
  for (const code of ["const big = await 'big'", "let q1 = 1, q2 = 2", "const { length: qLen } = 'abc'", "class QuietK {}", "import quietOs from 'node:os'", "import 'node:os'", "const big2 = `a\n  b`"]) quiet.push(await run(code));
  const loud = [];
  for (const code of ["q1 = 5", "let q3; q3 = 6", "({ a: 1 })", "q1 === 5 ? (await 'yes').length : 'no'", "big2.length", "'text'", "[qLen, typeof QuietK, typeof quietOs.tmpdir].join()"]) loud.push((await run(code)).value);
  check("a script that ends in a declaration or import answers nothing, one that ends in an expression its value", quiet.every(r => r.status === "done" && r.value === undefined) && loud.join("|") === "5|6|a: 1|3|5|text|3,function,function", { quiet, loud });

  // The compiler edits code only: a value's line above, a return's comment and the text in a string stay as written.
  mkdirSync(join(dir, "near"));
  writeFileSync(join(dir, "near", "n.mjs"), "export default 73");
  const exact: [code: string, value: string | undefined][] = [
    ["const init =\n[1, 2, 3]\nconst arrow = x =>\n(x + 1)\ninit.length + arrow(1)", "5"],
    ["const late =\n[4, 5]", undefined],
    ["late.length", "2"],
    ["var kept = 7", undefined],
    ["const page = `\nlet kept;\n`; var kept; kept", "7"],
    ["const flat = [1, 2]\n  [flat.length, flat[0]].join()", "2,1"],
    ["const nums = [1, 2]\n[nums.length, nums[0]].join(); // both", "2,1"],
    ["await 0; if (true) return /*skip*/\nglobalThis.effect = 123", undefined],
    ["typeof effect", "undefined"],
    ["const past = 1; if (false) return; past", "1"],
    ["await 0; return /*done*/;", undefined],
    ["await 0; return { return() { return 1 } }.return()", "1"],
    ["import { sep } from 'node:path'\nawait 0\nreturn `a\nimport x from 'y'\nreturn 5` + sep", "a\nimport x from 'y'\nreturn 5/"],
    ["import { sep as s1 } from 'node:path'; import { basename } from 'node:path'; await 0; return basename('/abc') + s1", "abc/"],
    ["const word = 'import'; import { sep as s2 } from 'node:path'; await 0; return word + s2", "import/"],
    ["const é = 'żółć'; import { extname } from 'node:path'; await 0; return é + extname('a.b')", "żółć.b"],
    ["// 从项目目录读取配置文件，检查路径和文件名，然后返回导入结果。\nimport { sep as s3 } from 'node:path'; await 0; return 'imported ' + s3", "imported /"],
    ["import { 'sep' as s4 /* don't */ } from 'node:path'; await 0; return s4", "/"],
    ["await 0; if (false) return\nelse return 'a' + 2 // return\n", "a2"],
    ["await 0; if (false) return 1; return { return: 'r' }.return", "r"],
    ["await 0; return\n(5); 6", undefined],
    ["if (false) return 1; return {\n__proto__: null,\nvalue: 42 }", "value: 42"],
    ["await 0; { return // nothing\n5 }", undefined],
    ["const open = `\nvar open = '(';\nimport x from 'y'; return\n`; await 0; return open.length", "43"],
    [`const codeText = "throw __ret = value; return;"; await 0; return codeText`, "throw __ret = value; return;"],
    [`const spec = 'import("./near/n.mjs")'; [(await import("./near/n.mjs")).default, spec].join()`, `73,import("./near/n.mjs")`],
    ["const which = 'n'; (await import(`./near/${which}.mjs`)).default", "73"],
    ["const only = Object.assign(Object.create(null), { value: 5 }); return only", "value: 5"],
    ["return { __proto__: null, value: 42 }", "value: 42"],
  ];
  const wrong = [];
  for (const [code, value] of exact) {
    const r = await run(code);
    // A null-prototype object is shown whole, however it is laid out.
    if (r.status !== "done" || (value?.startsWith("value: ") ? !/value"?: (5|42)\b/.test(r.value) : r.value !== value)) wrong.push({ code, r });
  }
  // Every layout of a `return` ends a script as it ends a function: same value, same side effects.
  const layouts = [], differ = [];
  let compared = 0;
  for (const start of ["", "await 0; ", "/* 中 don't */ await 0; "])
    for (const guard of ["", "if (true) ", "if (false) ", "if (false) 0; else "])
      for (const gap of [" ", "\n", " /* a */ ", "/* a\nb */", " // a\n", " /* a */ /* b\n */ "])
        for (const value of ["", "ran.push(1)", "(ran.push(1), 'v')", "[ran.push(1)].length", "`${ran.push(1)}`", "/a/.test('a')", "-1"])
          for (const end of ["; ran.push(2); return ran.length", "\nran.push(2); return 'end' + ran.length", "\nelse ran.push(3); return ran.length", "; else ran.push(3); return ran.length"])
            layouts.push(`${start}${guard}return${gap}${value}${end}`, `${start}{ ${guard}return${gap}${value} } return 'after' + ran.length`);
  for (const code of new Set(layouts)) {
    const ran: number[] = [];
    let plain;
    try {
      plain = new (async () => {}).constructor("ran", code);
    } catch {
      continue; // an `else` with no `if`
    }
    compared++;
    const want = await plain(ran);
    const r = await run(`var ran = []; ${code}`), after = (await run("ran.join()")).value;
    if (r.status !== "done" || r.value !== (want === undefined ? undefined : String(want)) || after !== ran.join()) differ.push({ code, want, ran, r });
  }
  check(`${compared} layouts of a return end a script as they end a function`, differ.length === 0, differ.slice(0, 3));
  // Another script moves the process's folder before the import runs.
  await run("var moved = Promise.withResolvers(), imported = Promise.withResolvers(); 0");
  const [mine] = await Promise.all([
    run("await moved.promise; try { return (await import('./near/n.mjs')).default } finally { imported.resolve() }"),
    post("/run", { code: "moved.resolve(); await imported.promise", cwd: tmpdir() }),
  ]);
  check("a relative import resolves from its script's folder while another script runs elsewhere", mine.value === "73", mine);
  const thrown = await run("const before = 1\nnotThere.x");
  check("a script's error starts with the error", thrown.status === "error" && thrown.error.startsWith("ReferenceError: notThere"), thrown);
  check("the compiler changes nothing in a script but what it has to", wrong.length === 0, wrong);

  await run("let again = 'old', kept$ = 1; again");
  const bare = await run("let again, kept$; if (false) again = 'new'; String(again) + String(kept$)");
  const own = await run("var tally = 1; tally"), more = await run("var tally = tally + 1; tally");
  check("`let x;` starts empty, `var x = x + 1` reads the earlier x", bare.value === "undefinedundefined" && own.value === "1" && more.value === "2", { bare, own, more });

  const early = [];
  for (const code of ["await 0; if (sameA) return 'r' + sameA; 5", "await 0\nif (!sameA) return;\nconst afterRet = [1].map(n => { return n + 1 })\nafterRet[0]", "await 0; if (sameA) return\n5", "await 0; const say = `return 1; return`; return say", "if (sameA) return { value: 3 }; 5"]) early.push((await run(code)).value);
  check("a top-level return ends a script, beside a top-level await too", early.map(String).join("|") === "r1|2|undefined|return 1; return|value: 3" && (await run("afterRet.length")).value === "1", early);

  const typo = await run("const okLine = 1\nawait okLine; const = 3");
  check("a syntax error names its line", typo.status === "error" && /SyntaxError: .*\(line 2: await okLine; const = 3\)/.test(typo.error), typo);

  mkdirSync(join(dir, "mods"), { recursive: true });
  writeFileSync(join(dir, "mods/near.mjs"), "export default 'near'; export const far = 'far'");
  const near = await run("import near, { far as away } from './mods/near.mjs'\nconst { far } = await import('./mods/near.mjs')\n[near, away, far].join()");
  check("relative imports resolve from the script's folder", near.value === "near,far,far", near);

  for (const at of ["", "mods/"]) writeFileSync(join(dir, `${at}local.cjs`), `module.exports = '${at}local'`);
  const message = (then: string) => `await new Promise(done => { const { port1, port2 } = new MessageChannel(); port1.onmessage = () => { port1.close(); ${then}; done() }; port2.postMessage(1) });`;
  await run("function fromHere() { return require('./local.cjs') }"); // no await, so its function isn't async
  // Another script starts in another folder while the first one waits.
  const holds = await post("/run", { code: `const seen = [require('./local.cjs')]; await agent('wait'); seen.push(require('./local.cjs')); ${message("seen.push(require('./local.cjs')); require = () => 'mine'")} seen.push(require()); seen.join()`, cwd: dir });
  const other = await post("/run", { code: "const theirs = fromHere(); await agent('wait'); [theirs, require('./local.cjs')].join()", cwd: join(dir, "mods") });
  const fromOwn = await post("/resume", { callId: holds.callId, ok: true, value: "", cell: holds.cell });
  const beside = await post("/resume", { callId: other.callId, ok: true, value: "", cell: other.cell });
  const next = await run("require('./local.cjs')");
  check("require loads from the script's own folder, late and in a message callback", fromOwn.value === "local,local,local,mine", { holds, fromOwn });
  check("a script's own require is not another script's", beside.value === "local,mods/local" && next.value === "local", { other, beside, next });

  // Two scripts at once share one scope, and each one's events reach only its own caller.
  const a1 = await post("/run", { code: "const sharedA = 'from-a'\nconst gotA = await agent('wait')\ngotA + ' ' + fromB", cwd: dir });
  const b1 = await run("const fromB = sharedA + '-seen-by-b'\nawait $`echo b-ran`.text() + fromB");
  const a2 = await post("/resume", { callId: a1.callId, ok: true, value: "a-done", cell: a1.cell });
  check("scripts run side by side in one shared scope", a1.kind === "agent" && b1.value === "b-ran\nfrom-a-seen-by-b" && b1.calls.join() === "tool:Bash" && a2.value === "a-done from-a-seen-by-b" && a1.cell !== b1.cell, { a1, b1, a2 });

  // /cancel stops one script and keeps the kernel and its variables.
  const c1 = await post("/run", { code: "const beforeCancel = 'kept'\nawait agent('never answered')\n'not reached'", cwd: dir });
  const c2 = await post("/cancel", { cell: c1.cell, why: "interrupted" });
  const c3 = await post("/answer", { callId: c1.callId, ok: true, value: "late" });
  const c4 = await run("beforeCancel");
  check("/cancel stops one script, the kernel and its variables stay", c2.ok && c3.ok && c4.value === "kept" && (await get("/health")).running === 0, { c1, c2, c3, c4 });

  // A call a script never awaited is rejected when the script ends; that must not end the kernel.
  const u1 = await run("tools.Bash({ command: 'echo never' })\n'left'");
  await Bun.sleep(50);
  const u2 = await run("beforeCancel + '-still'");
  check("an unawaited call doesn't crash the kernel", u1.value === "left" && u2.value === "kept-still", { u1, u2 });

  // A page Read refuses as too large is read again in smaller pages, still through Read.
  const bigFile = Array.from({ length: 3000 }, (_, i) => `line ${i}`).join("\n");
  writeFileSync(join(dir, "big.txt"), bigFile);
  writeFileSync(join(dir, "wide.txt"), "x".repeat(9000));
  const bigR = await run("(await file('big.txt').text()).length");
  const wideR = await run("await file('wide.txt').text()");
  // 3000 lines in one or two pages of 2000 would be 2 Reads; refused pages make it more
  check("a file too large for one Read is read in smaller pages through Read", bigR.value === String(bigFile.length) && bigR.calls.length > 2 && bigR.calls.every(c => c === "tool:Read"), bigR);
  check("a single line too large for Read is an error, not a direct read", wideR.status === "error" && /exceeds/.test(wideR.error), wideR);

  // A kernel that replaces an earlier one of the same session says so in its first script.
  const mk = join(dir, "ran.marker"), sock2 = sock + ".2";
  let k2 = await kernel(sock2, mk);
  const fresh1 = await run("1", () => null, sock2), fresh2 = await run("2", () => null, sock2);
  k2.kill();
  await k2.exited;
  k2 = await kernel(sock2, mk);
  const again = await run("3", () => null, sock2);
  k2.kill();
  // An answer to a call of the earlier kernel must not reach a script of the new one.
  await k2.exited;
  k2 = await kernel(sock2, mk);
  const oldRun = await post("/run", { code: "await tools.Bash({ command: 'old' })", cwd: dir }, sock2);
  const oldCall = oldRun.status === "call" ? oldRun : await post("/next", { cell: oldRun.cell }, sock2);
  k2.kill();
  await k2.exited;
  k2 = await kernel(sock2, mk);
  const newRun = await post("/run", { code: "await tools.Bash({ command: 'new' })", cwd: dir }, sock2);
  const newCall = newRun.status === "call" ? newRun : await post("/next", { cell: newRun.cell }, sock2);
  const stale = await post("/answer", { callId: oldCall.callId, ok: true, value: { text: "stale" } }, sock2);
  const fresh = await post("/resume", { callId: newCall.callId, ok: true, value: { text: "fresh" }, cell: newCall.cell }, sock2);
  k2.kill();
  check("an answer from before a restart is dropped, not given to a new script", oldCall.callId !== newCall.callId && !!stale.dropped && String(fresh.value).includes("fresh"), { oldCall, newCall, stale, fresh });
  check("a restarted kernel says its variables are gone, once", !fresh1.output.includes("[repl]") && !fresh2.output.includes("[repl]") && again.output.includes("started fresh"), { fresh1, again });

  // /stop ends a kernel for good: the process exits and its socket is gone.
  const sock3 = join(tmpdir(), `code-mode-check-${process.pid}-stop.sock`);
  const k3 = await kernel(sock3, join(dir, "stop.ran"));
  const stop = await post("/stop", {}, sock3);
  const code3 = await Promise.race([k3.exited, Bun.sleep(3000).then(() => "still running")]);
  check("/stop exits the kernel and unlinks its socket", stop.ok === true && code3 === 0 && !existsSync(sock3), { stop, code3 });
  k3.kill();

  // Files, processes and the network are the globals' work: Claude Code can't check a direct call.
  const out = join(dir, "direct.txt");
  const refused: [code: string, names: string, use: string][] = [
    [`import { writeFileSync } from 'node:fs'\nwriteFileSync('${out}', 'x')`, "node:fs", "file(path)"],
    [`import 'fs/promises'`, "fs/promises", "file(path)"],
    [`await write('${out}', 'x'); const f = await import('node:fs'); 1`, "node:fs", "file(path)"],
    [`const load = 'node:' + 'fs'; require(load).writeFileSync('${out}', 'x')`, "node:fs", "file(path)"],
    ["const which = 'fs'; await import(`node:${which}`)", "node:fs", "file(path)"],
    [`require('child_process').execSync('touch ${out}')`, "child_process", "$`"],
    [`import { spawnSync } from 'bun'\nspawnSync(['touch', '${out}'])`, "bun", "$`…` for commands, file(path)"],
    [`const { write: put } = require('bun'); await put('${out}', 'x')`, "bun", "$`…` for commands, file(path)"],
    [`globalThis.started = 1; require('node:fs').writeFileSync('${out}', 'x')`, "node:fs", "file(path)"],
    [`import { execSync } from 'node:child_process'\nexecSync('touch ${out}')`, "node:child_process", "$`"],
    [`(await import('child_process')).execSync('touch ${out}')`, "child_process", "$`"],
    [`((require) => require('path'))(x => x); require('fs').writeFileSync('${out}', 'x')`, "fs", "file(path)"],
    ["await import('node:http')", "node:http", "tools.WebFetch"],
    [`await Bun.spawn(['touch', '${out}']).exited`, "Bun.spawn", "$`"],
    [`await new Bun.Image(Buffer.from('')).png().write('${out}')`, "Bun.Image", "file(path)"],
    ["await Bun.connect({ hostname: 'localhost', port: 1, socket: {} })", "Bun.connect", "tools.WebFetch"],
    [`await Bun.write('${out}', 'x')`, "Bun.write", "file(path)"],
    [`const { spawnSync: sp } = Bun; sp(['touch', '${out}'])`, "Bun.spawnSync", "$`"],
    [`await Bun.$\`touch ${out}\``, "Bun.$", "$`"],
    ["await fetch('http://localhost:1/')", "fetch", "tools.WebFetch"],
    ["new WebSocket('ws://localhost:1/')", "WebSocket", "tools.WebFetch"],
    ["new Worker('data:text/javascript,1')", "Worker", "$`"],
  ];
  const kept = [];
  for (const [code, names, use] of refused) {
    const r = await run(code);
    if (r.status !== "error" || !r.error.startsWith(`${names} is off in scripts`) || !r.error.includes(`Use ${use}`) || r.error.includes("kernel.ts") || existsSync(out)) kept.push({ code, r });
  }
  check("a script's direct file, process and network calls fail, naming the global to use", kept.length === 0, kept);
  // Whatever else in the script is called `require`.
  for (const code of ["/* require a file */ require('fs')", "const says = 'to require'; require(`fs`)", "typeof require; require?.('fs')", "[1].map(require => require); require('fs')", "require(`./${require('fs').x}`)", "f(require('path'), require('fs'))", "import('fs')", "import 'fs'"]) await run(`globalThis.started = 1; ${code}`);
  const url = await run("require('fs' in {} ? 'path' : 'url').URL === URL");
  check("a computed name isn't refused for a part of it", url.value === "true", url);
  const late = await run("const unused = () => import(`node:${'fs'}`); let got = 'loaded'; try { await import('node:' + 'fs') } catch { got = 'fallback' } got");
  check("a computed import is refused only when it runs, so a script can catch it", late.value === "fallback", late);
  const started = await run("typeof started");
  check("a script that names a refused module never starts", started.value === "undefined", started);

  mkdirSync(join(dir, "own")); // a new folder: Bun remembers the files of one it has already looked in
  writeFileSync(join(dir, "own", "local.mjs"), "export const seven = 7");
  writeFileSync(join(dir, "own", "note.json"), "{}"); // JSON, unless the import says text
  const still = await run([
    "import { createHash } from 'node:crypto'", "import { seven } from './own/local.mjs'", "const note = (await import('./own/' + 'note.json', { with: { type: 'text' } })).default", "const said = `import('fs'); require('net'); Bun.write`",
    "const own = { Bun: { write: () => 'mine' }, fetch: () => 'mine' }",
    "[createHash('md5').update('a').digest('hex').slice(0, 4), seven, note, said, own.Bun.write(), own.fetch(), new Bun.Glob('*.ts').match('a.ts'), Bun.YAML.parse('a: 1').a, typeof Bun.hash('a')].join(' ')",
  ].join("\n"));
  check("modules that only compute, a local module and the names in a string still work", still.value === "0cc1 7 {} import('fs'); require('net'); Bun.write mine mine true 1 bigint", still);

  const nearby = await post("/run", { code: "require('./local.mjs').seven", cwd: join(dir, "own") });
  check("require finds a file in its script's folder", nearby.value === "7", nearby);
  const whole = await run("const stub = (require) => require('fs')\n[stub(x => x + '!'), (() => { function require(x) { return x + '?' } return require('fs') })(), require.resolve('./own/local.mjs').endsWith('/own/local.mjs'), '.js' in require.extensions].join()");
  check("require keeps its properties, and a script's own `require` isn't refused", whole.value === "fs!,fs?,true,true", whole);

  const sock4 = join(tmpdir(), `code-mode-check-${process.pid}-direct.sock`);
  const k4 = await kernel(sock4, join(dir, "direct.ran"), "direct");
  const allowed = await post("/run", { code: `import { readFileSync } from 'node:fs'\nawait Bun.write('${out}', 'yes'); require('child_process').execSync('cat ${out}').toString() + readFileSync('${out}', 'utf8') + typeof fetch`, cwd: dir }, sock4);
  k4.kill();
  check("with directAccess on they work", allowed.value === "yesyesfunction", allowed);

  // A Bun whose transpiler ignores replMode, as before 1.3.7, is refused by name.
  const old = join(dir, "old-bun.ts"), sock5 = join(tmpdir(), `code-mode-check-${process.pid}-old.sock`);
  writeFileSync(old, "Bun.Transpiler.prototype.transformSync = c => c");
  const k5 = Bun.spawn([process.execPath, "--preload", old, join(import.meta.dir, "kernel.ts"), sock5, String(WAIT_MS)], { stdout: "pipe", stderr: "inherit" });
  await k5.stdout.getReader().read();
  const tooOld = await post("/run", { code: "1", cwd: dir }, sock5);
  k5.kill();
  check("a Bun without the REPL transform is refused, naming the version needed", tooOld.status === "error" && tooOld.error.includes("needs Bun 1.3.10 or newer"), tooOld);

  const vars = await get("/vars");
  check("/vars lists user globals", vars.vars.some((v: any) => v.name === "add") && !vars.vars.some((v: any) => v.name === "file"), vars);
} finally {
  child.kill();
}
console.log(failed ? `${failed} failed` : "all passed");
process.exit(failed ? 1 : 0);
