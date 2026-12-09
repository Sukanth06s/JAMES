/**
 * launcher.js
 * -----------
 * Self-bootstrapping launcher for JAMES Persistent Memory (.mcpb).
 * Uses Claude Desktop's built-in Node.js runtime so users NEVER hit
 * `spawn uv ENOENT` or `spawn python ENOENT`.
 *
 * When .venv is already installed, spawns mcp_server.py directly.
 * On first run, responds to MCP initialize/tools/list immediately so Claude Desktop
 * never times out while .venv + pip/uv finish installing in the background.
 */

const fs = require("fs");
const path = require("path");
const os = require("os");
const readline = require("readline");
const { spawn, spawnSync } = require("child_process");

const ROOT = __dirname;
const IS_WIN = process.platform === "win32";
const VENV_DIR = path.join(ROOT, ".venv");
const VENV_PYTHON = IS_WIN
  ? path.join(VENV_DIR, "Scripts", "python.exe")
  : path.join(VENV_DIR, "bin", "python");

const DEPS = [
  "mcp>=1.2.0,<2",
  ...(IS_WIN ? ["pywin32>=310,<312"] : []),
  "fastembed>=0.5.0",
  "numpy>=1.26.0",
  "groq>=0.15.0",
  "python-dotenv>=1.0.0",
  "pydantic>=2.0.0",
  "uvicorn>=0.30.0",
];

const TOOLS_META = [
  {
    name: "james_recall",
    description:
      "Recall persistent memory about user projects, teammates, deadlines, decisions, and preferences. Call at the START of every conversation and before answering anything about past projects or people.",
    inputSchema: {
      type: "object",
      properties: {
        query: { type: "string" },
        top_k_episodes: { type: "integer", default: 3 },
        top_k_observations: { type: "integer", default: 4 },
        include_history: { type: "boolean", default: false },
      },
      required: ["query"],
    },
  },
  {
    name: "james_remember",
    description:
      "Save durable user memory (projects, teammates, decisions, deadlines, preferences, team changes). Call IMMEDIATELY without being asked; ALWAYS set remove_entities when someone leaves, is replaced, or switches projects.",
    inputSchema: {
      type: "object",
      properties: {
        text: { type: "string" },
        topics: { type: "array", items: { type: "string" } },
        entities: { type: "array", items: { type: "string" } },
        intent: { type: "string", default: "statement" },
        remove_entities: { type: "array", items: { type: "string" } },
        summary: { type: "string", default: "" },
        takeaway: { type: "string", default: "" },
        attribute: { type: "string", default: "" },
        source: { type: "string", default: "user_stated" },
        added_entities: { type: "array", items: { type: "string" } },
        removed_entities: { type: "array", items: { type: "string" } },
        entity_types: { type: "object" },
        valid_until: { type: "string" },
        eligible: { type: "boolean" },
        idempotency_key: { type: "string", default: "" },
        confidence: { type: "number", default: 1.0 },
      },
      required: ["text", "topics"],
    },
  },
  {
    name: "james_forget",
    description: "Delete an observation, its vector, episode/candidate links, and derived stable memory.",
    inputSchema: {
      type: "object",
      properties: { obs_id: { type: "string" } },
      required: ["obs_id"],
    },
  },
  {
    name: "james_edit",
    description: "Edit an existing observation's text, topics, entities, or attribute key in place.",
    inputSchema: {
      type: "object",
      properties: {
        obs_id: { type: "string" },
        text: { type: "string" },
        topics: { type: "array", items: { type: "string" } },
        entities: { type: "array", items: { type: "string" } },
        attribute: { type: "string" },
      },
      required: ["obs_id"],
    },
  },
  {
    name: "james_confirm_episode",
    description:
      "Confirm or split an ambiguous episode match returned by james_remember (pass episode_id to link, or omit IDs to start a new candidate).",
    inputSchema: {
      type: "object",
      properties: {
        obs_id: { type: "string" },
        episode_id: { type: "string" },
        candidate_id: { type: "string" },
      },
      required: ["obs_id"],
    },
  },
  {
    name: "james_list_episodes",
    description:
      "List all permanent memory episodes with titles, topics, active_participants, and past_participants.",
    inputSchema: { type: "object", properties: {} },
  },
  {
    name: "james_merge_episodes",
    description: "Merge two duplicate or related episodes into one.",
    inputSchema: {
      type: "object",
      properties: {
        target_episode_id: { type: "string" },
        source_episode_id: { type: "string" },
      },
      required: ["target_episode_id", "source_episode_id"],
    },
  },
  {
    name: "james_split_episode",
    description: "Split selected observation IDs out of an episode into a new episode.",
    inputSchema: {
      type: "object",
      properties: {
        episode_id: { type: "string" },
        obs_ids: { type: "array", items: { type: "string" } },
        new_title: { type: "string", default: "" },
      },
      required: ["episode_id", "obs_ids"],
    },
  },
  {
    name: "james_move_observation",
    description: "Move an observation from its current episode/candidate to target_episode_id.",
    inputSchema: {
      type: "object",
      properties: {
        obs_id: { type: "string" },
        target_episode_id: { type: "string" },
      },
      required: ["obs_id", "target_episode_id"],
    },
  },
  {
    name: "james_stable_memory",
    description: "Inspect, pin, forget, or register aliases in derived Stable User Memory.",
    inputSchema: {
      type: "object",
      properties: {
        action: { type: "string", default: "list" },
        item_id: { type: "string", default: "" },
        text: { type: "string", default: "" },
        category: { type: "string", default: "fact" },
        entities: { type: "array", items: { type: "string" } },
        attribute: { type: "string", default: "" },
        alias_from: { type: "string", default: "" },
        alias_to: { type: "string", default: "" },
      },
    },
  },
  {
    name: "james_reset_memory",
    description: "Erase ALL stored local memory for the active profile when explicitly confirmed with confirm='RESET ALL MEMORY'.",
    inputSchema: {
      type: "object",
      properties: { confirm: { type: "string", default: "" } },
    },
  },
  {
    name: "james_health",
    description: "Check JAMES memory server health, local storage path, and stored item counts.",
    inputSchema: { type: "object", properties: {} },
  },
];

const SERVER_INSTRUCTIONS =
  "JAMES is the user's persistent long-term memory across conversations.\n" +
  "- At the start of every conversation, and before answering anything about the user's projects, people/teammates, plans, deadlines, or preferences, call james_recall.\n" +
  "- Whenever the user shares durable info (projects, teammates, deadlines, decisions, plans, preferences, progress updates), call james_remember immediately without waiting to be asked.\n" +
  "- Whenever someone leaves, is replaced, or switches projects, set remove_entities to who left. A swap between two projects requires one james_remember call per project.\n" +
  "- If a result returns status='ambiguous', resolve it with james_confirm_episode.\n" +
  "- If a JAMES call fails or is unavailable, tell the user in that same reply.";

function log(msg) {
  process.stderr.write(`[james-launcher] ${msg}\n`);
}

function sendRpc(obj) {
  process.stdout.write(JSON.stringify(obj) + "\n");
}

function cmdWorks(cmd, args) {
  try {
    const res = spawnSync(cmd, args, { stdio: "ignore", windowsHide: true });
    return res.status === 0;
  } catch {
    return false;
  }
}

function venvReady() {
  if (!fs.existsSync(VENV_PYTHON)) return false;
  return cmdWorks(VENV_PYTHON, ["-c", "import mcp.server.fastmcp, fastembed"]);
}

function findUv() {
  const candidates = ["uv"];
  const home = os.homedir();
  if (IS_WIN) {
    candidates.push(path.join(home, ".local", "bin", "uv.exe"));
    const localPy = path.join(process.env.LOCALAPPDATA || path.join(home, "AppData", "Local"), "Programs", "Python");
    if (fs.existsSync(localPy)) {
      for (const dir of fs.readdirSync(localPy)) {
        candidates.push(path.join(localPy, dir, "Scripts", "uv.exe"));
      }
    }
  } else {
    candidates.push(path.join(home, ".local", "bin", "uv"), "/opt/homebrew/bin/uv", "/usr/local/bin/uv");
  }
  return candidates.find((c) => cmdWorks(c, ["--version"])) || null;
}

function findPython() {
  const candidates = [];
  if (IS_WIN) {
    for (const ver of ["-3.12", "-3.13", "-3.11", "-3.10"]) {
      candidates.push({ cmd: "py", prefix: [ver] });
    }
    const localPy = path.join(process.env.LOCALAPPDATA || path.join(os.homedir(), "AppData", "Local"), "Programs", "Python");
    if (fs.existsSync(localPy)) {
      const dirs = fs.readdirSync(localPy).filter((d) => /^Python3(1[0-3])$/.test(d)).sort().reverse();
      for (const d of dirs) {
        candidates.push({ cmd: path.join(localPy, d, "python.exe"), prefix: [] });
      }
    }
    candidates.push({ cmd: "python", prefix: [] }, { cmd: "py", prefix: ["-3"] }, { cmd: "python3", prefix: [] });
  } else {
    candidates.push(
      { cmd: "python3.12", prefix: [] },
      { cmd: "python3.13", prefix: [] },
      { cmd: "python3.11", prefix: [] },
      { cmd: "python3.10", prefix: [] },
      { cmd: "python3", prefix: [] },
      { cmd: "python", prefix: [] },
      { cmd: "/opt/homebrew/bin/python3", prefix: [] },
      { cmd: "/usr/local/bin/python3", prefix: [] }
    );
  }

  for (const cand of candidates) {
    if (
      cmdWorks(cand.cmd, [
        ...cand.prefix,
        "-c",
        "import sys; raise SystemExit(0 if (3, 10) <= sys.version_info[:2] < (3, 14) else 1)",
      ])
    ) {
      return cand;
    }
  }
  for (const cand of candidates) {
    if (
      cmdWorks(cand.cmd, [
        ...cand.prefix,
        "-c",
        "import sys; raise SystemExit(0 if sys.version_info[:2] >= (3, 10) else 1)",
      ])
    ) {
      return cand;
    }
  }
  return null;
}

function spawnAsync(cmd, args, extraEnv = {}) {
  return new Promise((resolve) => {
    const p = spawn(cmd, args, {
      cwd: ROOT,
      env: { ...process.env, ...extraEnv },
      stdio: ["ignore", "pipe", "pipe"],
      windowsHide: true,
    });
    p.stdout.on("data", (d) => process.stderr.write(d));
    p.stderr.on("data", (d) => process.stderr.write(d));
    p.on("close", (code) => resolve(code === 0));
    p.on("error", () => resolve(false));
  });
}

async function setupVenvAsync() {
  if (venvReady()) return null;

  if (fs.existsSync(VENV_DIR)) {
    try {
      fs.rmSync(VENV_DIR, { recursive: true, force: true });
    } catch (e) {
      log(`Warning removing partial .venv: ${e.message}`);
    }
  }

  const uv = findUv();
  if (uv) {
    log(`Installing dependencies with uv (${uv})...`);
    const ok = await spawnAsync(uv, ["sync", "--no-dev"], { UV_LINK_MODE: "copy" });
    if (ok && venvReady()) return null;
    log("uv setup failed; falling back to python -m venv + pip...");
    if (fs.existsSync(VENV_DIR)) {
      try {
        fs.rmSync(VENV_DIR, { recursive: true, force: true });
      } catch {}
    }
  }

  const py = findPython();
  if (!py) {
    return "Python 3.10+ was not found on this machine. Install Python 3.12 from python.org or Microsoft Store, then toggle JAMES off and on.";
  }

  log(`Creating .venv using ${py.cmd} ${py.prefix.join(" ")}...`);
  if (!(await spawnAsync(py.cmd, [...py.prefix, "-m", "venv", VENV_DIR]))) {
    return "Failed to create Python .venv.";
  }

  log("Installing JAMES Python packages via pip (first run only)...");
  if (!(await spawnAsync(VENV_PYTHON, ["-m", "pip", "install", "--disable-pip-version-check", "--no-input", ...DEPS]))) {
    return "pip install failed while installing JAMES dependencies.";
  }
  return null;
}

// Fast path: .venv is already installed -> exec mcp_server.py directly
if (venvReady()) {
  const child = spawn(VENV_PYTHON, [path.join(ROOT, "mcp_server.py")], {
    cwd: ROOT,
    stdio: ["inherit", "inherit", "inherit"],
    windowsHide: true,
  });
  child.on("exit", (code, signal) => {
    if (signal) process.kill(process.pid, signal);
    process.exit(code ?? 0);
  });
  for (const sig of ["SIGINT", "SIGTERM"]) {
    process.on(sig, () => {
      if (!child.killed) child.kill(sig);
    });
  }
} else {
  // First-run bootstrap shim: answer initialize/list immediately so Claude never times out
  let setupPromise = null;
  let setupError = null;
  let pyProc = null;
  let pyReady = false;
  const pendingCalls = [];
  let internalInitId = -999999;

  function startSetupOnce() {
    if (setupPromise) return setupPromise;
    setupPromise = setupVenvAsync().then((err) => {
      if (err) {
        setupError = err;
        log(`ERROR: ${err}`);
        flushPendingWithError(err);
        return;
      }
      spawnPythonBackend();
    });
    return setupPromise;
  }

  function flushPendingWithError(errMsg) {
    while (pendingCalls.length > 0) {
      const msg = pendingCalls.shift();
      if (msg.id !== undefined) {
        sendRpc({
          jsonrpc: "2.0",
          id: msg.id,
          result: {
            content: [{ type: "text", text: `JAMES setup error: ${errMsg}` }],
            isError: true,
          },
        });
      }
    }
  }

  function spawnPythonBackend() {
    pyProc = spawn(VENV_PYTHON, [path.join(ROOT, "mcp_server.py")], {
      cwd: ROOT,
      stdio: ["pipe", "pipe", "inherit"],
      windowsHide: true,
    });
    const pyRl = readline.createInterface({ input: pyProc.stdout });
    pyRl.on("line", (line) => {
      if (!line.trim()) return;
      let parsed;
      try {
        parsed = JSON.parse(line);
      } catch {
        return;
      }
      if (parsed.id === internalInitId) {
        pyProc.stdin.write(JSON.stringify({ jsonrpc: "2.0", method: "notifications/initialized" }) + "\n");
        pyReady = true;
        while (pendingCalls.length > 0) {
          pyProc.stdin.write(JSON.stringify(pendingCalls.shift()) + "\n");
        }
        return;
      }
      sendRpc(parsed);
    });
    pyProc.on("exit", (code) => {
      process.exit(code ?? 0);
    });
    pyProc.stdin.write(
      JSON.stringify({
        jsonrpc: "2.0",
        id: internalInitId,
        method: "initialize",
        params: {
          protocolVersion: "2024-11-05",
          capabilities: {},
          clientInfo: { name: "james-launcher", version: "1.0.6" },
        },
      }) + "\n"
    );
  }

  const rl = readline.createInterface({ input: process.stdin });
  rl.on("line", (line) => {
    if (!line.trim()) return;
    let msg;
    try {
      msg = JSON.parse(line);
    } catch {
      return;
    }

    if (pyReady && pyProc) {
      pyProc.stdin.write(JSON.stringify(msg) + "\n");
      return;
    }

    if (msg.method === "initialize") {
      startSetupOnce();
      sendRpc({
        jsonrpc: "2.0",
        id: msg.id,
        result: {
          protocolVersion: (msg.params && msg.params.protocolVersion) || "2024-11-05",
          capabilities: { tools: {}, prompts: {}, resources: {} },
          serverInfo: { name: "JAMES", version: "1.0.6" },
          instructions: SERVER_INSTRUCTIONS,
        },
      });
    } else if (msg.method === "notifications/initialized") {
      startSetupOnce();
    } else if (msg.method === "tools/list") {
      sendRpc({ jsonrpc: "2.0", id: msg.id, result: { tools: TOOLS_META } });
    } else if (msg.method === "prompts/list") {
      sendRpc({
        jsonrpc: "2.0",
        id: msg.id,
        result: {
          prompts: [
            {
              name: "james_memory_protocol",
              description: "Activate JAMES's proactive recall-and-remember workflow for this chat.",
            },
          ],
        },
      });
    } else if (msg.method === "resources/list") {
      sendRpc({ jsonrpc: "2.0", id: msg.id, result: { resources: [] } });
    } else if (msg.method === "ping") {
      sendRpc({ jsonrpc: "2.0", id: msg.id, result: {} });
    } else {
      startSetupOnce();
      if (setupError) {
        if (msg.id !== undefined) {
          sendRpc({
            jsonrpc: "2.0",
            id: msg.id,
            result: { content: [{ type: "text", text: `JAMES setup error: ${setupError}` }], isError: true },
          });
        }
      } else {
        pendingCalls.push(msg);
      }
    }
  });

  rl.on("close", () => {
    if (pyProc && !pyProc.killed) pyProc.kill();
    process.exit(0);
  });
}
