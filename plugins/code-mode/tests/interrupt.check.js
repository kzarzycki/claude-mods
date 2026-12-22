// Cases for the repl hook that need what the kit's `claude plugin test` doesn't give a hook (an abort
// signal, a subagent's id), so this drives register() directly against a stub kernel:
// `bun plugins/code-mode/tests/interrupt.check.ts`.
// An abort at any point before the script's result is accepted must cancel the cell (once it has one)
// and report "interrupted", never the script's value.
import { register } from "../hooks/register";
const hooks = new Map();
register(((name, match, handler) => {
    if (typeof match !== "function" && handler && name === "tool.call")
        hooks.set("repl", handler);
    else if (typeof match === "function")
        hooks.set(name, match);
}), {});
// The session starts once, with a kernel that runs until the check ends, so each case's call finds it running.
const spawn = ({ argv }) => (async function* () {
    if (argv[1]?.endsWith("find-bun.sh"))
        yield { text: "/usr/bin/bun\n" };
    else
        await new Promise(() => { });
})();
await hooks.get("session.start")({
    session: { id: async () => "session-one" },
    process: { spawn },
    plugin: { root: "/plugin" },
    clock: { now: async () => 0, sleep: async () => { } },
    tool: { register: async () => ({}) },
    command: { register: async () => ({}) },
}, { cwd: "/repo" }, async (e) => e);
const done = { status: "done", cell: "g.k1", output: "", value: "finished" };
const toolCall = { status: "call", cell: "g.k1", callId: "c1", kind: "tool", payload: { tool: "Read", args: { file_path: "/repo/a" } } };
const agentCall = { status: "call", cell: "g.k1", callId: "c1", kind: "agent", payload: { prompt: "p" } };
const noReply = (r) => r.includes("/cancel") && !r.includes("/resume") && !r.includes("/next");
const cases = [
    ["abort during a host tool call that fails: no error reply reaches the cell", p => (p === "/run" ? toolCall : p === "/resume" ? done : { ok: true }), noReply, { tool: abort => { abort(); throw new Error("host failed"); } }],
    ["abort during an agent spawn that is denied: no error reply reaches the cell", p => (p === "/run" ? agentCall : p === "/resume" ? done : { ok: true }), noReply, { spawn: abort => (abort(), { deny: "denied" }) }],
    ["abort during an agent spawn that succeeds: the cell is not asked for its next event", p => (p === "/run" ? agentCall : p === "/next" ? done : { ok: true }), noReply, { spawn: abort => (abort(), { agentId: "a1" }) }],
    ["abort while the cwd is looked up: the script is never submitted", p => (p === "/health" ? { ok: true } : done), r => !r.includes("/run"), { cwd: abort => abort() }],
    ["abort during a host tool call: the cell is cancelled, not resumed", p => (p === "/run" ? toolCall : p === "/resume" ? done : { ok: true }), noReply, { tool: abort => abort() }],
    ["abort before /run: the script is never submitted", (p, abort) => (p === "/health" && abort(), p === "/health" ? { ok: true } : done), r => !r.includes("/run")],
    ["abort during /run, first answer wait: the cell is cancelled", (p, abort) => (p === "/run" ? (abort(), { status: "wait", cell: "g.k1" }) : p === "/next" ? done : { ok: true }), r => r.includes("/cancel")],
    ["abort during /run, the script already done: interrupted, not its value", (p, abort) => (p === "/run" ? (abort(), done) : { ok: true }), () => true],
    ["abort while waiting on /next, which answers done: interrupted, not its value", (p, abort) => (p === "/run" ? { status: "wait", cell: "g.k1" } : p === "/next" ? (abort(), done) : { ok: true }), () => true],
];
let failed = 0;
for (const [name, reply, sent, during = {}] of cases) {
    const controller = new AbortController();
    const requests = [];
    const engine = {
        clock: { now: async () => 0, sleep: async () => { } },
        session: { cwd: async () => (await Promise.resolve(), during.cwd?.(() => controller.abort()), "/repo") },
        tool: { check: async () => ({ decision: "allow" }), call: async () => (await Promise.resolve(), during.tool?.(() => controller.abort()), { result: "contents" }) },
        agent: { spawn: async () => (await Promise.resolve(), during.spawn?.(() => controller.abort()) ?? { agentId: "a0" }) },
        http: { fetch: async (url) => {
                const path = new URL(url).pathname;
                requests.push(path);
                return { ok: true, text: JSON.stringify(reply(path, () => controller.abort())) };
            } },
    };
    const result = await hooks.get("repl")(engine, { code: "'finished'" }, { signal: controller.signal });
    const ok = result.isError === true && /interrupted/.test(String(result.result)) && sent(requests);
    console.log(`${ok ? "ok  " : "FAIL"} ${name}`);
    if (!ok)
        (failed++, console.log("     ", JSON.stringify({ requests, result })));
}
// A script stopped while its call waits on the permission rules: the call never runs, even after an Allow.
for (const decision of ["allow", "ask"]) {
    const controller = new AbortController();
    const ran = [];
    const engine = {
        clock: { now: async () => 0, sleep: async () => { } },
        session: { cwd: async () => "/repo" },
        ui: { ask: async () => (controller.abort(), "Allow") },
        tool: {
            check: async () => (decision === "ask" || controller.abort(), { decision, rule: "Edit" }),
            call: async (p) => (ran.push(p.tool), { result: "ok" }),
        },
        http: { fetch: async (url) => ({ ok: true, text: JSON.stringify(url.endsWith("/run") ? toolCall : { ok: true }) }) },
    };
    await hooks.get("repl")(engine, { code: "x" }, { signal: controller.signal });
    const ok = ran.length === 0;
    console.log(`${ok ? "ok  " : "FAIL"} a script stopped while its call's verdict is "${decision}": the call never runs`);
    if (!ok)
        (failed++, console.log("     ", JSON.stringify(ran)));
}
// The same with the person still deciding as the background threshold passes: an interrupt before it and a
// cancel after it both stop the call; with neither, Allow runs it in the background.
for (const [stop, runs] of [["an interrupt before the threshold", 0], ["a cancel of the background script", 0], ["nothing", 1]]) {
    const controller = new AbortController();
    let now = 0, ran = 0;
    let allow;
    const question = new Promise(r => (allow = r));
    const engine = {
        clock: { now: async () => now, sleep: async () => { } },
        session: { cwd: async () => "/repo" },
        prompt: { submit: async () => ({}) },
        ui: { ask: () => question, log: () => { } },
        tool: { check: async () => ({ decision: "ask", rule: "Read" }), call: async () => (ran++, { result: "ok" }) },
        http: { fetch: async (url) => {
                if (url.endsWith("/sleep")) {
                    if (stop.startsWith("an interrupt"))
                        controller.abort();
                    now = 31000;
                }
                return { ok: true, text: JSON.stringify(url.endsWith("/run") ? toolCall : url.endsWith("/resume") ? done : { ok: true }) };
            } },
    };
    const repl = hooks.get("repl");
    const result = await repl(engine, { code: "x" }, { signal: controller.signal });
    const job = /#(\d+)/.exec(String(result.result))?.[1];
    if (stop.startsWith("a cancel"))
        await repl(engine, { cancel: Number(job) }, {});
    allow("Allow");
    await new Promise(r => setTimeout(r)); // every promise callback the answer sets off runs first
    const ok = ran === runs && (stop.startsWith("an interrupt") ? /interrupted/.test(String(result.result)) : job !== undefined);
    console.log(`${ok ? "ok  " : "FAIL"} Allow after the threshold and ${stop}: the call runs ${runs} time(s)`);
    if (!ok)
        (failed++, console.log("     ", JSON.stringify({ ran, result })));
}
// An interrupted script lists what its calls did: the Edit ran, the Bash was still running at the stop.
{
    const controller = new AbortController();
    const edit = { status: "call", cell: "g.k1", callId: "c1", kind: "tool", payload: { tool: "Edit", args: { file_path: "/repo/a.ts" } } };
    const push = { status: "call", cell: "g.k1", callId: "c2", kind: "tool", payload: { tool: "Bash", args: { command: "git push" } } };
    const engine = {
        clock: { now: async () => 0, sleep: async () => { } },
        session: { cwd: async () => "/repo" },
        tool: { check: async () => ({ decision: "allow" }), call: async (p) => (await Promise.resolve(), p.tool === "Bash" && controller.abort(), { result: "ok" }) },
        http: { fetch: async (url, init) => {
                const path = new URL(url).pathname;
                const callId = JSON.parse(init.body ?? "{}").callId;
                const reply = path === "/run" ? edit : path === "/resume" && callId === "c1" ? push : path === "/resume" ? done : { ok: true };
                return { ok: true, text: JSON.stringify(reply) };
            } },
    };
    const result = await hooks.get("repl")(engine, { code: "await edit('a.ts', 'a', 'b'); await $`git push`" }, { signal: controller.signal });
    const ok = result.isError === true && result.result === "Error: interrupted\nTool calls at the stop:\n- Edit /repo/a.ts: finished\n- Bash git push: still running";
    console.log(`${ok ? "ok  " : "FAIL"} an interrupted script lists what its calls did`);
    if (!ok)
        (failed++, console.log("     ", JSON.stringify({ result })));
}
// After the threshold the call has returned its receipt: an abort of its signal must not reach the
// script, which runs on and is answered as before.
{
    const controller = new AbortController();
    const requests = [];
    let now = 0, nexts = 0;
    const engine = {
        clock: { now: async () => now, sleep: async () => { } },
        session: { cwd: async () => "/repo" },
        prompt: { submit: async () => ({}) },
        ui: { log: () => { } },
        http: { fetch: async (url) => {
                const path = new URL(url).pathname;
                requests.push(path);
                if (path === "/run")
                    now = 30000; // the first wait ends at the threshold
                const reply = path === "/run" ? { status: "wait", cell: "g.k1" } : path === "/next" && ++nexts > 1 ? done : path === "/next" ? { status: "wait", cell: "g.k1" } : { ok: true };
                return { ok: true, text: JSON.stringify(reply) };
            } },
    };
    const result = await hooks.get("repl")(engine, { code: "'finished'" }, { signal: controller.signal });
    controller.abort();
    for (let i = 0; i < 20; i++)
        await Promise.resolve();
    const ok = /still running after 30 s/.test(String(result.result)) && !requests.includes("/cancel") && nexts >= 2;
    console.log(`${ok ? "ok  " : "FAIL"} abort after the call moved to the background: the script runs on, not cancelled`);
    if (!ok)
        (failed++, console.log("     ", JSON.stringify({ requests, result })));
}
// An interrupted repl({ wait }) returns at once, and the result it was waiting for still arrives as a
// message: the aborted call can't show it to the model.
{
    const controller = new AbortController();
    const submits = [];
    let now = 0;
    let finish;
    const finished = new Promise(r => (finish = r));
    const answer = (v) => ({ ok: true, text: JSON.stringify(v) });
    const engine = {
        clock: { now: async () => now, sleep: async () => { } },
        session: { cwd: async () => "/repo" },
        prompt: { submit: async (p) => (submits.push(p.text), {}) },
        ui: { log: () => { } },
        http: { fetch: async (url) => {
                const path = new URL(url).pathname;
                if (path === "/run")
                    return (now = 30000), answer({ status: "wait", cell: "g.k1" });
                if (path === "/next")
                    return await finished, answer(done);
                if (path === "/sleep")
                    return new Promise(() => { }); // a long wait that only the abort cuts
                return answer({ ok: true });
            } },
    };
    const pass = (e) => e;
    const ticks = async () => { for (let i = 0; i < 20; i++)
        await Promise.resolve(); };
    await hooks.get("turn.start")(engine, {}, pass);
    const receipt = await hooks.get("repl")(engine, { code: "'finished'" }, { signal: new AbortController().signal });
    const n = Number(/^#(\d+)/.exec(String(receipt.result))?.[1]);
    const waiting = hooks.get("repl")(engine, { wait: n }, { signal: controller.signal });
    await ticks();
    controller.abort();
    const result = await Promise.race([waiting, new Promise(r => setTimeout(() => r("still waiting"), 500))]);
    finish();
    await ticks();
    await hooks.get("turn.complete")(engine, {}, pass);
    await ticks();
    const ok = result?.isError === true && /interrupted/.test(String(result.result)) && submits.length === 1 && new RegExp(`^#${n} finished[\\s\\S]*=> finished`).test(submits[0] ?? "");
    console.log(`${ok ? "ok  " : "FAIL"} an interrupted wait returns at once and leaves the result to arrive as a message`);
    if (!ok)
        (failed++, console.log("     ", JSON.stringify({ n, result, submits })));
}
// A background script that calls agent() gets its subagent's answer: the hand-back answers the call
// after the repl call has returned its receipt, and the result message carries it.
{
    const submits = [];
    const posts = [];
    let now = 0;
    let answered;
    const answer = new Promise(r => (answered = r));
    const reply = (v) => ({ ok: true, text: JSON.stringify(v) });
    const engine = {
        clock: { now: async () => now, sleep: async () => { } },
        session: { cwd: async () => "/repo" },
        agent: { spawn: async () => ({ agentId: "sub-1" }) },
        prompt: { submit: async (p) => (submits.push(p.text), {}) },
        ui: { log: () => { } },
        http: { fetch: async (url, init) => {
                const path = new URL(url).pathname;
                const body = JSON.parse(init.body ?? "{}");
                posts.push({ path, body });
                if (path === "/run")
                    return reply(agentCall);
                // The first wait for the subagent runs to the threshold; the next one waits for its hand-back.
                if (path === "/next" && body.waitMs !== undefined)
                    return (now = 30000), reply({ status: "wait", cell: "g.k1" });
                if (path === "/next")
                    return reply({ status: "done", cell: "g.k1", output: "", value: JSON.stringify(await answer) });
                if (path === "/answer")
                    answered(body.value);
                return reply({ ok: true });
            } },
    };
    const pass = (e) => e;
    const receipt = await hooks.get("repl")(engine, { code: "await agent('p')" }, { signal: new AbortController().signal });
    const n = Number(/^#(\d+) is still running/.exec(String(receipt.result))?.[1]);
    const handback = await hooks.get("tool.call")(engine, { tool: "SubagentHandback", agentId: "sub-1", message: "AGENTOK" }, pass);
    for (let i = 0; i < 20; i++)
        await Promise.resolve();
    const ok = n > 0 && /Delivered to the repl script/.test(String(handback.result)) && posts.some(p => p.path === "/answer" && p.body.callId === "c1" && p.body.value === "AGENTOK")
        && submits.length === 1 && new RegExp(`^#${n} finished[\\s\\S]*=> "AGENTOK"`).test(submits[0] ?? "");
    console.log(`${ok ? "ok  " : "FAIL"} a background script's agent() gets its subagent's answer, and the result message carries it`);
    if (!ok)
        (failed++, console.log("     ", JSON.stringify({ receipt, handback, posts, submits })));
}
// A script that fails after its subagent ended lists the agent() call as finished when it handed back,
// failed when its hand-back isn't the JSON its schema asks for or its turn ended without an answer.
const handback = (message) => ($, pass) => hooks.get("tool.call")($, { tool: "SubagentHandback", agentId: "sub-2", message }, pass);
for (const [how, ends, state, schema] of [
    ["hands back", handback("x"), "finished", undefined],
    ["hands back no JSON for its schema", handback("not json"), "failed", { type: "object" }],
    ["ends with its final answer", ($, pass) => hooks.get("turn.complete")($, { agentId: "sub-2", reason: "answer", answer: "x" }, pass), "finished", undefined],
    ["ends without an answer", ($, pass) => hooks.get("turn.complete")($, { agentId: "sub-2", reason: "error" }, pass), "failed", undefined],
]) {
    let answered, waiting;
    const answer = new Promise(r => (answered = r));
    const next = new Promise(r => (waiting = r)); // the script waits for its subagent: the spawn is recorded
    const reply = (v) => ({ ok: true, text: JSON.stringify(v) });
    const engine = {
        clock: { now: async () => 0, sleep: async () => { } },
        session: { cwd: async () => "/repo" },
        agent: { spawn: async () => ({ agentId: "sub-2" }) },
        http: { fetch: async (url) => {
                const path = new URL(url).pathname;
                if (path === "/run")
                    return reply({ ...agentCall, payload: { prompt: "p", schema } });
                if (path === "/next")
                    return waiting(), await answer, reply({ status: "error", cell: "g.k1", output: "", error: "Error: later step failed" });
                if (path === "/answer")
                    answered();
                return reply({ ok: true });
            } },
    };
    const pass = (e) => e;
    const running = hooks.get("repl")(engine, { code: "await agent('p'); throw new Error('later step failed')" }, { signal: new AbortController().signal });
    await Promise.race([next, new Promise(r => setTimeout(r, 2000))]);
    await ends(engine, pass);
    const result = await Promise.race([running, new Promise(r => setTimeout(() => r({ result: "timed out" }), 2000))]);
    const ok = result.result === `Error: Error: later step failed\nTool calls at the stop:\n- agent p: ${state}`;
    console.log(`${ok ? "ok  " : "FAIL"} a failed script lists an agent() whose subagent ${how} as ${state}`);
    if (!ok)
        (failed++, console.log("     ", JSON.stringify({ result })));
}
// A background script that failed keeps the call states it stopped with: its subagent handing back
// afterwards, before the busy main turn ends and the result is sent, doesn't turn "still running" into "finished".
{
    const submits = [];
    let now = 0;
    let fail;
    const failed$ = new Promise(r => (fail = r));
    const reply = (v) => ({ ok: true, text: JSON.stringify(v) });
    const engine = {
        clock: { now: async () => now, sleep: async () => { } },
        session: { cwd: async () => "/repo" },
        agent: { spawn: async () => ({ agentId: "sub-bg-1" }) },
        prompt: { submit: async (p) => (submits.push(p.text), {}) },
        ui: { log: () => { } },
        http: { fetch: async (url, init) => {
                const path = new URL(url).pathname;
                const body = JSON.parse(init?.body ?? "{}");
                if (path === "/run")
                    return reply({ ...agentCall, payload: { prompt: "audit code", description: "audit" } });
                if (path === "/next" && body.waitMs !== undefined)
                    return (now = 30000), reply({ status: "wait", cell: "g.k1" });
                if (path === "/next")
                    return await failed$, reply({ status: "error", cell: "g.k1", output: "", error: "Error: boom" });
                return reply({ ok: true });
            } },
    };
    const pass = (e) => e;
    const ticks = async () => { for (let i = 0; i < 20; i++)
        await Promise.resolve(); };
    await hooks.get("turn.start")(engine, {}, pass);
    await hooks.get("repl")(engine, { code: "agent('audit code'); throw new Error('boom')" }, { signal: new AbortController().signal });
    fail();
    await ticks();
    await hooks.get("tool.call")(engine, { tool: "SubagentHandback", agentId: "sub-bg-1", message: "late" }, pass);
    await ticks();
    await hooks.get("turn.complete")(engine, {}, pass);
    await ticks();
    const ok = (submits[0] ?? "").endsWith("Tool calls at the stop:\n- agent audit: still running");
    console.log(`${ok ? "ok  " : "FAIL"} a background script's call states stay as they were when it stopped`);
    if (!ok)
        (failed++, console.log("     ", JSON.stringify({ submits })));
}
// The time a subagent runs isn't its script's own (issue 54): the agent() call takes 10 s, then the
// script waits on, and its 5 s timeout runs out 4 s after the hand-back, not before.
{
    let now = 0;
    let answered, waiting;
    const answer = new Promise(r => (answered = r));
    const second = new Promise(r => (waiting = r));
    const posts = [];
    const reply = (v) => ({ ok: true, text: JSON.stringify(v) });
    const engine = {
        clock: { now: async () => now, sleep: async () => { } },
        session: { cwd: async () => "/repo" },
        agent: { spawn: async () => ({ agentId: "sub-t" }) },
        http: { fetch: async (url, init) => {
                const path = new URL(url).pathname;
                const body = JSON.parse(init?.body ?? "{}");
                posts.push({ path, waitMs: body.waitMs });
                if (path === "/run")
                    return (now = 1000), reply(agentCall);
                // The kernel's first wait ends at 6 s with the subagent still running, past the limit had its
                // time counted; the second lasts until the hand-back, whose /answer wakes it as the real kernel's
                // does; each later one runs its full waitMs. Past the background threshold (no waitMs) the script
                // ends, so a check that never cancels returns a receipt.
                const nexts = posts.filter(p => p.path === "/next").length;
                if (path === "/next" && nexts === 1)
                    return (now = 6000), reply({ status: "wait", cell: "g.k1" });
                if (path === "/next" && nexts === 2)
                    return waiting(), await answer, reply({ status: "wait", cell: "g.k1" });
                if (path === "/next" && body.waitMs !== undefined)
                    return (now += body.waitMs), reply({ status: "wait", cell: "g.k1" });
                if (path === "/next")
                    return reply({ status: "done", cell: "g.k1", output: "", value: "never cancelled" });
                if (path === "/answer")
                    answered();
                return reply({ ok: true });
            } },
    };
    const pass = (e) => e;
    const running = hooks.get("repl")(engine, { code: "await agent('p'); await new Promise(() => {})", timeout: 5 }, { signal: new AbortController().signal });
    await Promise.race([second, new Promise(r => setTimeout(r, 2000))]);
    now = 11000;
    await hooks.get("tool.call")(engine, { tool: "SubagentHandback", agentId: "sub-t", message: "x" }, pass);
    const result = await Promise.race([running, new Promise(r => setTimeout(() => r({ result: "timed out" }), 2000))]);
    const ok = result.result === "Error: the script ran longer than 5 s (time in tool calls not counted)\nTool calls at the stop:\n- agent p: finished" && now === 15000 && posts.some(p => p.path === "/cancel");
    console.log(`${ok ? "ok  " : "FAIL"} a subagent's running time doesn't count towards its script's timeout`);
    if (!ok)
        (failed++, console.log("     ", JSON.stringify({ result, now, posts })));
}
// A subagent that hands back after its timed script ended answers as before: the ended script's clock,
// and the engine its call ran on, are not touched again.
{
    let ended = false;
    const reply = (v) => ({ ok: true, text: JSON.stringify(v) });
    const engine = {
        clock: { now: async () => { if (ended)
                throw new Error("the call's engine is gone"); return 0; }, sleep: async () => { } },
        session: { cwd: async () => "/repo" },
        agent: { spawn: async () => ({ agentId: "sub-late" }) },
        http: { fetch: async (url) => {
                const path = new URL(url).pathname;
                if (path === "/run")
                    return reply(agentCall);
                if (path === "/next")
                    return reply({ status: "error", cell: "g.k1", output: "", error: "Error: boom" });
                return reply({ ok: true });
            } },
    };
    const pass = (e) => e;
    const result = await hooks.get("repl")(engine, { code: "agent('p'); throw new Error('boom')", timeout: 5 }, { signal: new AbortController().signal });
    ended = true;
    const late = await Promise.resolve(hooks.get("tool.call")(engine, { tool: "SubagentHandback", agentId: "sub-late", message: "x" }, pass)).catch((err) => ({ result: String(err) }));
    const ok = /Error: boom/.test(String(result.result)) && /Delivered to the repl script/.test(String(late.result));
    console.log(`${ok ? "ok  " : "FAIL"} a subagent that hands back after its timed script ended is answered as before`);
    if (!ok)
        (failed++, console.log("     ", JSON.stringify({ result, late })));
}
console.log(failed ? `${failed} failed` : "all passed");
process.exit(failed ? 1 : 0);
