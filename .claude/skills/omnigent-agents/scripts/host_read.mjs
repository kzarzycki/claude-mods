/**
 * Generalized multi-host read helpers for Omnigent MCP tools.
 *
 * Replaces `ssh <host> cat ...` in coordinators and code-mode REPLs with
 * `sys_host_list`, `sys_host_read_file` (with transparent >64 KB chunked
 * reassembly), and `sys_host_inspect_workspace`.
 *
 * Usage in Node ESM scripts:
 *   import { createHostReaders } from "./host_read.mjs";
 *   const { rd, rd1, has, hostLoad, hostId } = createHostReaders(tools);
 *
 * Usage in a code-mode REPL (where `exec` does not support ES `import`, Node's
 * `fs` global is unavailable, and tools are exposed on `tools` as
 * `tools.mcp__omnigent__sys_host_*`; use `tools.exec_command` or `read_file`):
 *   const res = await tools.exec_command({ cmd: "cat <skill-dir>/scripts/host_read.mjs" });
 *   if (res.exit_code !== 0) throw new Error(res.output || `cat failed (${res.exit_code})`);
 *   const src = res.output.replace(/^export\s+/gm, "");
 *   const { createHostReaders } = new Function(`${src}\nreturn { createHostReaders };`)();
 *   const { rd, rd1, has, hostLoad, hostId } = createHostReaders(tools);
 */

export const DEFAULT_CHUNK_LIMIT = 65536;

const MCP_PREFIX = "mcp__omnigent__";
const MISSING_ERROR_RE = /not found|enoent|no such file|does not exist/i;

function resolveTool(bindings, name) {
  const prefixed = `${MCP_PREFIX}${name}`;
  const candidates = [
    bindings?.[name],
    bindings?.[prefixed],
    globalThis.tools?.[name],
    globalThis.tools?.[prefixed],
    globalThis[name],
    globalThis[prefixed],
  ];
  for (const fn of candidates) {
    if (typeof fn === "function") {
      return fn;
    }
  }
  throw new Error(`Missing required Omnigent MCP tool: ${name}`);
}

function isContentBlockArray(value) {
  return (
    Array.isArray(value) &&
    value.length > 0 &&
    value.every((item) => item != null && typeof item === "object" && typeof item.type === "string")
  );
}

function extractTextFromBlocks(blocks) {
  const texts = [];
  for (const block of blocks) {
    if (block && typeof block === "object" && block.type === "text" && typeof block.text === "string") {
      texts.push(block.text);
    }
  }
  return texts.length > 0 ? texts.join("\n") : null;
}

function parseMcpTextBlocks(blocks, toolName) {
  const text = extractTextFromBlocks(blocks);
  if (text == null) {
    throw new Error(`${toolName} returned MCP content without a text payload`);
  }
  let parsed;
  try {
    parsed = JSON.parse(text);
  } catch (err) {
    const detail = err instanceof Error ? err.message : String(err);
    throw new Error(`${toolName} returned invalid JSON in MCP text payload: ${detail}`);
  }
  if (parsed == null || typeof parsed !== "object") {
    throw new Error(`${toolName} returned unrecognized response payload`);
  }
  return parsed;
}

function tryParseJsonObject(text) {
  if (typeof text !== "string") {
    return null;
  }
  const trimmed = text.trim();
  if (!trimmed.startsWith("{")) {
    return null;
  }
  try {
    const parsed = JSON.parse(trimmed);
    if (parsed != null && typeof parsed === "object" && !Array.isArray(parsed)) {
      return parsed;
    }
  } catch {
    // Plain-text error, not JSON.
  }
  return null;
}

function decodeMcpResult(raw, toolName) {
  if (raw == null || typeof raw !== "object") {
    throw new Error(`${toolName} returned unrecognized response`);
  }

  if (Array.isArray(raw)) {
    if (isContentBlockArray(raw)) {
      return parseMcpTextBlocks(raw, toolName);
    }
    return raw;
  }

  if (raw.isError) {
    const blockText = Array.isArray(raw.content) ? extractTextFromBlocks(raw.content) : null;
    const parsed = tryParseJsonObject(blockText);
    const structuredError =
      parsed && typeof parsed.error === "string" && parsed.error ? parsed.error : null;
    const structuredMessage =
      parsed && typeof parsed.message === "string" && parsed.message ? parsed.message : null;
    const structuredCode =
      parsed && typeof parsed.code === "string" && parsed.code ? parsed.code : null;

    const code = structuredCode || (typeof raw.code === "string" && raw.code ? raw.code : null);
    const remoteError = parsed
      ? structuredError ||
        structuredMessage ||
        (typeof raw.error === "string" && raw.error) ||
        (typeof raw.message === "string" && raw.message) ||
        null
      : blockText ||
        (typeof raw.error === "string" && raw.error) ||
        (typeof raw.message === "string" && raw.message) ||
        (typeof raw.content === "string" && raw.content) ||
        null;
    const remoteMessage =
      structuredMessage || (typeof raw.message === "string" && raw.message ? raw.message : null);

    const displayMessage = remoteError || code || "MCP tool error";
    const err = new Error(`${toolName} failed: ${displayMessage}`);
    err.remoteError = remoteError ?? displayMessage;
    if (code) {
      err.code = code;
    }
    if (remoteMessage) {
      err.remoteMessage = remoteMessage;
    }
    throw err;
  }

  if (Array.isArray(raw.content)) {
    return parseMcpTextBlocks(raw.content, toolName);
  }

  return raw;
}

function isMissingErrorDetail(detail) {
  if (typeof detail === "string") {
    return MISSING_ERROR_RE.test(detail);
  }
  if (!detail || typeof detail !== "object") {
    return false;
  }
  for (const field of [detail.code, detail.error, detail.remoteError, detail.message]) {
    if (typeof field === "string" && MISSING_ERROR_RE.test(field)) {
      return true;
    }
  }
  return false;
}

function hasRecognizedInspectMetadata(r) {
  if (
    typeof r.is_dir === "boolean" ||
    typeof r.is_file === "boolean" ||
    typeof r.is_git_repo === "boolean"
  ) {
    return true;
  }
  if (
    typeof r.path === "string" &&
    (typeof r.type === "string" || typeof r.size === "number")
  ) {
    return true;
  }
  return false;
}

function validateInspectObject(r, host, path) {
  if (!r || typeof r !== "object" || Array.isArray(r)) {
    throw new Error(`Failed to inspect ${host}:${path}: unrecognized response`);
  }
  if (r.error) {
    return r;
  }
  if ("exists" in r) {
    if (typeof r.exists !== "boolean") {
      throw new Error(`Failed to inspect ${host}:${path}: unrecognized response`);
    }
    return r;
  }
  if (hasRecognizedInspectMetadata(r)) {
    return r;
  }
  throw new Error(`Failed to inspect ${host}:${path}: unrecognized response`);
}

function normalizeHostRows(response) {
  if (Array.isArray(response)) {
    return response;
  }
  if (response && typeof response === "object") {
    if (response.error) {
      throw new Error(`sys_host_list failed: ${response.error}`);
    }
    if (Array.isArray(response.hosts)) {
      return response.hosts;
    }
    if (Array.isArray(response.items)) {
      return response.items;
    }
    if (Array.isArray(response.data)) {
      return response.data;
    }
  }
  throw new Error("sys_host_list returned unrecognized response shape");
}

function rowId(row) {
  if (!row || typeof row !== "object") {
    return null;
  }
  return row.host_id ?? row.id ?? null;
}

/**
 * Create a self-contained set of multi-host read helpers with an isolated
 * host-name-to-ID cache.
 *
 * @param {object} [bindings] Optional object providing `sys_host_*` or
 *   `mcp__omnigent__sys_host_*` functions. Falls back to `globalThis.tools`
 *   and `globalThis` (resolved lazily on each call).
 * @param {object} [options]
 * @param {number} [options.chunkLimit=65536] Max bytes per `sys_host_read_file` call.
 */
export function createHostReaders(bindings, options = {}) {
  const chunkLimit = options.chunkLimit ?? DEFAULT_CHUNK_LIMIT;
  if (!Number.isInteger(chunkLimit) || chunkLimit <= 0) {
    throw new RangeError(`chunkLimit must be a positive integer, got ${chunkLimit}`);
  }

  const hostIdCache = new Map();

  function clearHostCache() {
    hostIdCache.clear();
  }

  async function hostRows() {
    const sysHostList = resolveTool(bindings, "sys_host_list");
    const raw = await sysHostList({ compact: true });
    const response = decodeMcpResult(raw, "sys_host_list");
    return normalizeHostRows(response);
  }

  async function hostId(name) {
    if (typeof name !== "string" || name.trim() === "") {
      throw new Error("Host name must be a non-empty string");
    }
    if (hostIdCache.has(name)) {
      return hostIdCache.get(name);
    }

    const rows = await hostRows();
    const knownNames = [];
    for (const row of rows) {
      const id = rowId(row);
      if (row && typeof row.name === "string" && row.name !== "") {
        knownNames.push(row.name);
        if (id != null) {
          hostIdCache.set(row.name, id);
        }
      }
      if (id != null) {
        hostIdCache.set(String(id), id);
      }
    }

    if (hostIdCache.has(name)) {
      return hostIdCache.get(name);
    }

    const known = knownNames.length > 0 ? knownNames.join(", ") : "(none)";
    throw new Error(`Unknown host "${name}". Known hosts: ${known}`);
  }

  async function readHostFileWithId(host, host_id, path) {
    if (typeof path !== "string" || path.trim() === "") {
      throw new Error("File path must be a non-empty string");
    }
    const sysHostReadFile = resolveTool(bindings, "sys_host_read_file");
    const chunks = [];
    let offset = 0;

    while (true) {
      const raw = await sysHostReadFile({
        host_id,
        path,
        offset,
        limit: chunkLimit,
      });
      const r = decodeMcpResult(raw, "sys_host_read_file");
      if (!r || typeof r !== "object" || Array.isArray(r)) {
        const err = new Error(`Failed to read ${host}:${path}: unrecognized response`);
        err.host = host;
        err.path = path;
        throw err;
      }
      if (r.error) {
        const err = new Error(`Failed to read ${host}:${path}: ${r.error}`);
        err.host = host;
        err.path = path;
        err.remoteError = r.error;
        throw err;
      }
      if (typeof r.content !== "string") {
        const err = new Error(`Failed to read ${host}:${path}: unrecognized response`);
        err.host = host;
        err.path = path;
        throw err;
      }
      chunks.push(r.content);
      if (r.next_offset == null || r.next_offset <= offset) {
        break;
      }
      offset = r.next_offset;
    }

    return chunks.join("");
  }

  async function readHostFile(host, path) {
    const host_id = await hostId(host);
    return readHostFileWithId(host, host_id, path);
  }

  async function readHostFiles(host, ...paths) {
    const flatPaths = paths.flat();
    if (flatPaths.length === 0) {
      return {};
    }
    const host_id = await hostId(host);
    const entries = await Promise.all(
      flatPaths.map(async (path) => {
        try {
          const content = await readHostFileWithId(host, host_id, path);
          return [path, content];
        } catch (err) {
          const message = err instanceof Error ? err.message : String(err);
          return [path, { error: message }];
        }
      }),
    );
    return Object.fromEntries(entries);
  }

  async function inspectHostPath(host, path) {
    if (typeof path !== "string" || path.trim() === "") {
      throw new Error("Path must be a non-empty string");
    }
    const host_id = await hostId(host);
    const sysHostInspectWorkspace = resolveTool(bindings, "sys_host_inspect_workspace");
    const raw = await sysHostInspectWorkspace({ host_id, path });
    const r = decodeMcpResult(raw, "sys_host_inspect_workspace");
    return validateInspectObject(r, host, path);
  }

  async function has(host, path) {
    if (typeof path !== "string" || path.trim() === "") {
      throw new Error("Path must be a non-empty string");
    }
    const host_id = await hostId(host);
    const sysHostInspectWorkspace = resolveTool(bindings, "sys_host_inspect_workspace");

    let raw;
    try {
      raw = await sysHostInspectWorkspace({ host_id, path });
    } catch (err) {
      if (isMissingErrorDetail(err)) {
        return false;
      }
      throw err;
    }

    let r;
    try {
      r = decodeMcpResult(raw, "sys_host_inspect_workspace");
    } catch (err) {
      if (
        err &&
        typeof err === "object" &&
        "remoteError" in err &&
        isMissingErrorDetail({
          code: err.code,
          remoteError: err.remoteError,
          message: err.remoteMessage,
        })
      ) {
        return false;
      }
      throw err;
    }

    validateInspectObject(r, host, path);

    if (r.error) {
      const message = typeof r.error === "string" ? r.error : String(r.error);
      if (isMissingErrorDetail({ code: r.code, error: message, message: r.message })) {
        return false;
      }
      const err = new Error(`Failed to inspect ${host}:${path}: ${message}`);
      err.host = host;
      err.path = path;
      err.remoteError = r.error;
      throw err;
    }

    if ("exists" in r) {
      return r.exists;
    }

    return true;
  }

  async function hostLoad() {
    const rows = await hostRows();
    return rows
      .filter((h) => h && (h.status === "online" || (h.status == null && h.online === true)))
      .map((h) => ({
        name: h.name,
        status: h.status ?? "online",
        running:
          h.running_sessions_count ?? h.running_sessions ?? h.running ?? h.active_sessions ?? null,
        res: h.resources ?? h.res ?? null,
      }));
  }

  return {
    hostRows,
    hostId,
    rd1: readHostFile,
    readHostFile,
    rd: readHostFiles,
    readHostFiles,
    has,
    inspectHostPath,
    hostLoad,
    clearHostCache,
  };
}

const defaultReaders = createHostReaders();

export const {
  hostRows,
  hostId,
  rd1,
  readHostFile,
  rd,
  readHostFiles,
  has,
  inspectHostPath,
  hostLoad,
  clearHostCache,
} = defaultReaders;
