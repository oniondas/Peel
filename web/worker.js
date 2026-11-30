/* Runs Peel itself (the Python package) inside the visitor's browser with Pyodide.
   Keys arrive with each run request, live only in this worker's memory, and are
   sent only to the provider the visitor picked. Runs are kept in IndexedDB. */
/* global loadPyodide */
const PYODIDE = "https://cdn.jsdelivr.net/pyodide/v0.27.7/full/";
importScripts(PYODIDE + "pyodide.js");

const ROOT = "/peel";
let py = null, ready = null, running = null, tailTimer = 0, tailPos = 0, tailN = 0;

function post(msg) { self.postMessage(msg); }
function sync(populate) { return new Promise((ok) => py.FS.syncfs(populate, () => ok())); }

async function boot() {
  post({ type: "progress", text: "Loading Python" });
  py = await loadPyodide({ indexURL: PYODIDE });
  post({ type: "progress", text: "Loading Peel" });
  await py.loadPackage(["pydantic", "sqlite3"]);
  const [zip, shim] = await Promise.all([fetch("../py/peel.zip").then((r) => r.arrayBuffer()), fetch("../py/httpx_browser.py").then((r) => r.text())]);
  py.FS.mkdirTree("/app");
  py.unpackArchive(zip, "zip", { extractDir: "/app" });
  py.FS.writeFile("/app/httpx.py", shim);
  py.FS.mkdirTree(ROOT);
  py.FS.mount(py.FS.filesystems.IDBFS, {}, ROOT);
  await sync(true);
  py.runPython(`import sys; sys.path.insert(0, "/app")\nimport peel.pipeline, peel.cli`);
  post({ type: "ready" });
}

function readText(path) {
  try { return py.FS.readFile(path, { encoding: "utf8" }); } catch (e) { return null; }
}

function listRuns() {
  const dir = ROOT + "/runs";
  let names = [];
  try { names = py.FS.readdir(dir).filter((n) => n[0] !== "."); } catch (e) { return []; }
  const out = [];
  for (const n of names) {
    const st = readText(`${dir}/${n}/state.json`);
    if (!st) continue;
    try {
      const s = JSON.parse(st);
      let status = s.status;
      if (status === "running" && (!running || running.id !== n)) status = "interrupted";
      out.push({ id: n, status, goal: s.goal, mode: s.mode, n: s.hypotheses.length, inr: s.cost.metered_inr });
    } catch (e) {}
  }
  return out.sort((a, b) => (a.id < b.id ? 1 : -1));
}

function tail(id) {
  const path = `${ROOT}/runs/${id}/trace.jsonl`;
  const t = readText(path);
  if (t != null && t.length > tailPos) {
    const chunk = t.slice(tailPos);
    const cut = chunk.lastIndexOf("\n");
    if (cut >= 0) {
      for (const line of chunk.slice(0, cut).split("\n")) if (line.trim()) post({ type: "trace", id, line, idx: tailN++ });
      tailPos += cut + 1;
    }
  }
}

async function run(req) {
  if (running) throw new Error("a night is already running");
  const g = py.globals;
  g.set("req_json", JSON.stringify(req));
  const id = py.runPython(`
import json
from peel.config import Settings
from peel.cli import _run_dir
from peel.safety.killswitch import KillSwitch
_req = json.loads(req_json)
_s = Settings.load("${ROOT}", _req["env"])
KillSwitch.clear(_s.kill_file)  # the visitor just pressed Run
_rd = _run_dir(_s, "browser")
_rd.name`);
  g.delete("req_json");
  running = { id };
  tailPos = 0; tailN = 0;
  post({ type: "started", id });
  tailTimer = setInterval(() => tail(id), 250);
  let status = "failed", error = null;
  try {
    status = await py.runPythonAsync(`
from peel.cli import _night
from peel.pipeline import RunConfig
from peel.safety.taint import Trusted
_cfg = RunConfig(goal=Trusted(_req["goal"]), queries=[Trusted(q) for q in (_req.get("queries") or [_req["goal"]])],
                 rounds=int(_req.get("rounds", 1)))
try:
    _state = await _night(_s, _cfg, "live", _rd, None, False)
    _out = _state["status"]
finally:
    _req = None
    _s = None  # drop the settings that hold the keys
_out`);
  } catch (e) {
    error = String(e.message || e).split("\n").filter(Boolean).slice(-1)[0];
  } finally {
    clearInterval(tailTimer);
    tail(id);
    running = null;
    await sync(false);
  }
  post({ type: "done", id, status, error });
}

function kill() {
  if (!py) return;
  py.runPython(`
from peel.config import Settings
from peel.safety.killswitch import request_kill
request_kill(Settings.load("${ROOT}").kill_file, "UI kill button", by="ui")`);
}

self.onmessage = async (ev) => {
  const m = ev.data, reply = (body) => post({ type: "reply", rid: m.rid, ...body });
  try {
    if (m.type === "init") { ready = ready || boot(); await ready; return reply({ ok: true }); }
    await (ready = ready || boot());
    if (m.type === "list") return reply({ runs: listRuns(), running: running && running.id });
    if (m.type === "file") return reply({ text: readText(`${ROOT}/runs/${m.id}/${m.name}`) });
    if (m.type === "kill") { kill(); return reply({ ok: true }); }
    if (m.type === "run") { reply({ ok: true }); return run(m.req).catch((e) => post({ type: "done", id: null, status: "failed", error: String(e.message || e) })); }
    if (m.type === "delete") {
      py.runPython(`import shutil; shutil.rmtree("${ROOT}/runs/${m.id.replace(/[^A-Za-z0-9_-]/g, "")}", ignore_errors=True)`);
      await sync(false);
      return reply({ ok: true });
    }
  } catch (e) {
    reply({ error: String(e.message || e) });
  }
};
