/* Hosted Peel: there is no server. This file answers the UI's /api calls from
   recorded nights shipped with the site, and from nights the visitor runs in
   their own browser (worker.js) with their own key. Load it before app.js. */
(() => {
  const realFetch = window.fetch.bind(window);
  const RealES = window.EventSource;
  const $ = (s, el = document) => el.querySelector(s);
  const esc = (t) => String(t ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  // ------------------------------------------------------------------ worker
  let worker = null, rid = 0, liveId = null, workerRuns = [];
  const pending = new Map(), listeners = new Set();
  function w() {
    if (worker) return worker;
    worker = new Worker("web/worker.js");
    worker.onmessage = (ev) => {
      const m = ev.data;
      if (m.type === "reply") { const p = pending.get(m.rid); pending.delete(m.rid); if (p) p(m); return; }
      if (m.type === "progress") return setNote(m.text + "…");
      if (m.type === "ready") return setNote("");
      if (m.type === "started") { liveId = m.id; setNote("Night running. Watch it on the Live floor."); showWhenReady(m.id); }
      if (m.type === "done") {
        liveId = null;
        setNote(m.error ? `The night stopped: ${m.error}` : m.status === "done" ? "Night finished. The brief is ready." : `The night ended: ${m.status}.`, !!m.error);
        $("#byok-go").disabled = false;
      }
      listeners.forEach((fn) => fn(m));
    };
    return worker;
  }
  // The worker announces a night before its state.json exists; switch the UI to it once it does.
  async function showWhenReady(id, tries = 60) {
    const r = await ask({ type: "file", id, name: "state.json" });
    if (r.text != null || tries <= 0) return window.PeelApp?.reload();
    setTimeout(() => showWhenReady(id, tries - 1), 250);
  }
  const ask = (msg) => new Promise((ok) => { const id = ++rid; pending.set(id, ok); w().postMessage({ ...msg, rid: id }); });
  const hasLocal = () => { try { return localStorage.getItem("peel.ran") === "1"; } catch (e) { return false; } };

  // ------------------------------------------------------------------ recorded nights
  let demo = null;
  const demoList = () => (demo = demo || realFetch("data/runs.json").then((r) => r.json()));
  const isDemo = async (id) => (await demoList()).some((r) => r.id === id);
  const json = (obj, status = 200) => new Response(JSON.stringify(obj), { status, headers: { "Content-Type": "application/json" } });
  const text = (t, status = 200) => new Response(t ?? "", { status, headers: { "Content-Type": "text/plain; charset=utf-8" } });

  async function listAll() {
    const d = await demoList();
    if (worker || hasLocal() || liveId) { const r = await ask({ type: "list" }); workerRuns = r.runs || []; }
    return [...workerRuns, ...d];
  }

  async function route(url, opts) {
    const path = url.split("?")[0];
    if (path === "/api/runs") return json(await listAll());
    if (path === "/api/status") return json({ lease: { valid: false, reason: "no lease (hosted)", remaining_s: 0 }, kill: null });
    if (path === "/api/kill") { if (liveId) await ask({ type: "kill" }); return json({ ok: true }); }
    if (path === "/api/veto") return json({ ok: true });
    const m = path.match(/^\/api\/run\/([^/]+)(\/brief|\/events)?$/);
    if (!m) return json({ error: "not found" }, 404);
    let id = decodeURIComponent(m[1]);
    if (id === "latest") id = (await listAll())[0]?.id;
    const name = m[2] === "/brief" ? "brief.md" : m[2] === "/events" ? "trace.jsonl" : "state.json";
    if (id && (await isDemo(id))) {
      const r = await realFetch(`data/runs/${id}/${name}`);
      return name === "state.json" ? json(await r.json()) : text(await r.text());
    }
    const r = await ask({ type: "file", id, name });
    if (r.text == null) return name === "brief.md" ? text("") : json({ error: "no such run" }, 404);
    if (name !== "state.json") return text(r.text);
    const st = JSON.parse(r.text);
    if (st.status === "running" && liveId !== id) st.status = "interrupted";
    return json(st);
  }

  window.fetch = (input, opts) => {
    const url = typeof input === "string" ? input : input.url;
    if (url.startsWith("/api/")) return route(url, opts);
    return realFetch(input, opts);
  };

  // EventSource over the recorded trace, or over the running night's trace lines.
  class PeelEvents {
    constructor(url) {
      this.onmessage = null; this.closed = false; this.handlers = { end: [] };
      if (!String(url).startsWith("/api/")) return new RealES(url);
      const id = decodeURIComponent(String(url).match(/^\/api\/run\/([^/]+)\/events/)[1]);
      this.start(id);
    }
    addEventListener(type, fn) { (this.handlers[type] = this.handlers[type] || []).push(fn); }
    close() { this.closed = true; if (this.off) this.off(); }
    emit(line) { if (!this.closed && this.onmessage) this.onmessage({ data: line }); }
    end() { if (!this.closed) this.handlers.end.forEach((fn) => fn({ data: "{}" })); }
    async start(id) {
      const r = await route(`/api/run/${encodeURIComponent(id)}/events`);
      const lines = (await r.text()).split("\n").filter((l) => l.trim());
      lines.forEach((l) => this.emit(l));
      if (id !== liveId) { if (lines.some((l) => l.includes('"kind": "run.end"'))) this.end(); return; }
      let seen = lines.length;
      const fn = (m) => {
        if (m.id !== id) return;
        if (m.type === "trace" && m.idx >= seen) { seen = m.idx + 1; this.emit(m.line); }
        if (m.type === "done") { this.off(); this.end(); }
      };
      listeners.add(fn); this.off = () => listeners.delete(fn);
    }
  }
  window.EventSource = PeelEvents;

  // ------------------------------------------------------------------ run-your-own panel
  const PROVIDERS = {
    openrouter: { label: "OpenRouter", key: "OPENROUTER_API_KEY", modelVar: "ONION_OPENROUTER_MODEL", host: "openrouter.ai",
      model: "nvidia/nemotron-3-ultra-550b-a55b:free,nvidia/nemotron-3.5-super-vl:free,baidu/ernie-5.5-flash-preview:free",
      get: "https://openrouter.ai/settings/keys", hint: "Free models work without credit, but OpenRouter allows about 50 free requests a day, enough for one round." },
    gemini: { label: "Google Gemini", key: "GEMINI_API_KEY", modelVar: "ONION_GEMINI_MODEL", host: "generativelanguage.googleapis.com",
      model: "gemini-2.5-flash", get: "https://aistudio.google.com/apikey", hint: "A free key from Google AI Studio takes a minute. The free tier is rate-limited, so a night is slower." },
    openai: { label: "OpenAI", key: "OPENAI_API_KEY", modelVar: "ONION_OPENAI_MODEL", host: "api.openai.com",
      model: "gpt-5-mini", get: "https://platform.openai.com/api-keys", hint: "Needs an API key with credit. A ChatGPT plan can't be used from a website; run the CLI with codex-cli for that." },
    anthropic: { label: "Anthropic", key: "ANTHROPIC_API_KEY", modelVar: "ONION_ANTHROPIC_MODEL", host: "api.anthropic.com",
      model: "claude-haiku-5-5", get: "https://console.anthropic.com/settings/keys", hint: "Needs an API key with credit. A night with Haiku uses about 200k tokens." },
  };
  const store = {
    get(k) { try { return sessionStorage.getItem(k) || localStorage.getItem(k) || ""; } catch (e) { return ""; } },
    set(k, v, remember) { try { sessionStorage.setItem(k, v); if (remember) localStorage.setItem(k, v); else localStorage.removeItem(k); } catch (e) {} },
    forget(k) { try { sessionStorage.removeItem(k); localStorage.removeItem(k); } catch (e) {} },
  };

  const LEDE = "You're looking at recorded nights; nothing here needs a key.";
  function setNote(t, bad) {
    const n = $("#byok-note"); if (n) { n.textContent = t; n.classList.toggle("bad", !!bad); }
    const s = $("#byok-state"); if (s) { s.textContent = t || LEDE; s.classList.toggle("bad", !!bad); }
  }

  function panel() {
    const dlg = document.createElement("dialog");
    dlg.id = "byok";
    dlg.innerHTML = `<form method="dialog" class="byok">
      <h3>Run your own night</h3>
      <p class="byok-lede">Peel runs here in your browser with your own key. Your key goes only from this page to the provider you pick; this site has no server and never sees it.</p>
      <label>Provider<select id="byok-provider">${Object.entries(PROVIDERS).map(([k, p]) => `<option value="${k}">${p.label}</option>`).join("")}</select></label>
      <div class="byok-key">
        <button type="button" id="byok-oauth" class="primary">Connect OpenRouter</button>
        <label>API key<input id="byok-key" type="password" autocomplete="off" spellcheck="false" placeholder="paste your key"></label>
        <p class="byok-hint"><span id="byok-hint"></span> <a id="byok-get" target="_blank" rel="noopener">Get a key</a></p>
        <label class="byok-check"><input id="byok-remember" type="checkbox"> Remember the key on this device</label>
      </div>
      <label>Model<input id="byok-model" spellcheck="false"></label>
      <label>Research goal<textarea id="byok-goal" rows="3" placeholder="What should Peel think about tonight?"></textarea></label>
      <label>Search terms for papers (optional)<input id="byok-query" placeholder="defaults to the goal"></label>
      <label>Rounds<select id="byok-rounds"><option>1</option><option>2</option><option>3</option></select></label>
      <p id="byok-note" class="byok-note" role="status"></p>
      <div class="row"><button value="cancel" class="ghost" formnovalidate>Close</button><button id="byok-go" type="button" class="primary">Start the night</button></div>
    </form>`;
    document.body.appendChild(dlg);
    const sel = $("#byok-provider", dlg);
    const paint = () => {
      const p = PROVIDERS[sel.value];
      $("#byok-oauth", dlg).hidden = sel.value !== "openrouter";
      $("#byok-oauth", dlg).textContent = store.get("peel.key.openrouter") ? "Reconnect OpenRouter" : "Connect OpenRouter";
      $("#byok-key", dlg).value = store.get("peel.key." + sel.value);
      $("#byok-remember", dlg).checked = (() => { try { return !!localStorage.getItem("peel.key." + sel.value); } catch (e) { return false; } })();
      $("#byok-model", dlg).value = store.get("peel.model." + sel.value) || p.model;
      $("#byok-hint", dlg).textContent = p.hint;
      $("#byok-get", dlg).href = p.get;
      try { localStorage.setItem("peel.provider", sel.value); } catch (e) {}
    };
    try { const v = localStorage.getItem("peel.provider"); if (v && PROVIDERS[v]) sel.value = v; } catch (e) {}
    sel.onchange = paint; paint();
    $("#byok-oauth", dlg).onclick = startOAuth;
    $("#byok-go", dlg).onclick = () => start(dlg);
    return dlg;
  }

  async function start(dlg) {
    const prov = $("#byok-provider", dlg).value, p = PROVIDERS[prov];
    const key = $("#byok-key", dlg).value.trim(), model = $("#byok-model", dlg).value.trim() || p.model;
    const goal = $("#byok-goal", dlg).value.trim(), q = $("#byok-query", dlg).value.trim();
    if (!key) return setNote(prov === "openrouter" ? "Connect OpenRouter or paste a key first." : "Paste your API key first.", true);
    if (goal.length < 12) return setNote("Write a research goal of a sentence or so.", true);
    store.set("peel.key." + prov, key, $("#byok-remember", dlg).checked);
    store.set("peel.model." + prov, model, true);
    try { localStorage.setItem("peel.rounds", $("#byok-rounds", dlg).value); } catch (e) {}
    $("#byok-go", dlg).disabled = true;
    const r = await launch(prov, key, model, goal, q, +$("#byok-rounds", dlg).value);
    $("#byok-go", dlg).disabled = false;
    if (!r.error) dlg.close();
  }

  // Start a night in the worker and show it on the Live floor.
  async function launch(prov, key, model, goal, q, rounds) {
    const p = PROVIDERS[prov];
    setNote("Starting. The first night loads Python into the page, which takes 10 to 20 seconds.");
    try { localStorage.setItem("peel.ran", "1"); localStorage.setItem("peel.provider", prov); } catch (e) {}
    document.querySelector('.tabs button[data-tab="live"]')?.click();
    // until the night's first state exists, show its goal on an empty floor rather than the recorded night
    $("#goal").textContent = goal; $("#summary").textContent = "Starting your night. Agents appear on the floor as soon as Python has loaded.";
    window.PeelLive?.reset("running");
    const env = { ONION_PROVIDER: prov, ONION_LITERATURE: "openalex", ONION_BROWSER: "1", [p.key]: key, [p.modelVar]: model };
    const r = await ask({ type: "run", req: { env, goal, queries: q ? [q] : null, rounds } });
    if (r.error) setNote(r.error, true);
    return r;
  }

  // The provider to use without asking: the last one picked if it has a key, else OpenRouter, else any with a key.
  function readyProvider() {
    let last = ""; try { last = localStorage.getItem("peel.provider") || ""; } catch (e) {}
    return [last, "openrouter", ...Object.keys(PROVIDERS)].find((k) => PROVIDERS[k] && store.get("peel.key." + k)) || "";
  }

  // OpenRouter's PKCE flow: the visitor signs in on openrouter.ai and comes back with a key for this site.
  const b64url = (buf) => btoa(String.fromCharCode(...new Uint8Array(buf))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  async function startOAuth() {
    const verifier = b64url(crypto.getRandomValues(new Uint8Array(32)));
    const challenge = b64url(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(verifier)));
    try { sessionStorage.setItem("peel.pkce", verifier); } catch (e) {}
    const back = location.origin + location.pathname;
    location.href = `https://openrouter.ai/auth?callback_url=${encodeURIComponent(back)}&code_challenge=${challenge}&code_challenge_method=S256`;
  }
  // Back from openrouter.ai: swap the code for a key quietly; the home page says when it's done.
  async function finishOAuth(dlg) {
    const u = new URL(location.href), code = u.searchParams.get("code");
    let verifier = ""; try { verifier = sessionStorage.getItem("peel.pkce") || ""; } catch (e) {}
    if (!code) return null;
    u.searchParams.delete("code"); history.replaceState(null, "", u.pathname + u.search + u.hash);
    if (!verifier) return { ok: false, error: "the sign-in started in another tab or expired" };
    try { sessionStorage.removeItem("peel.pkce"); } catch (e) {}
    try {
      const r = await realFetch("https://openrouter.ai/api/v1/auth/keys", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ code, code_verifier: verifier, code_challenge_method: "S256" }) });
      const d = await r.json();
      if (!r.ok || !d.key) throw new Error(d.error?.message || `HTTP ${r.status}`);
      store.set("peel.key.openrouter", d.key, false);
      $("#byok-provider", dlg).value = "openrouter"; $("#byok-provider", dlg).onchange();
      return { ok: true };
    } catch (e) { return { ok: false, error: e.message }; }
  }

  // Used by web/landing.js and by WebMCP tools.
  window.PeelHosted = {
    openRun(goal, provider) {
      const dlg = $("#byok");
      if (provider && PROVIDERS[provider]) { $("#byok-provider", dlg).value = provider; $("#byok-provider", dlg).onchange(); }
      if (goal) $("#byok-goal", dlg).value = goal;
      if (!dlg.open) dlg.showModal();
      ($("#byok-key", dlg).value ? $("#byok-goal", dlg) : $("#byok-key", dlg)).focus();
    },
    // Run it on the home page: with a key already connected, start straight away with the saved or default settings.
    quickRun(goal) {
      const prov = readyProvider();
      if (!prov) { this.openRun(goal); return true; }
      if (String(goal || "").trim().length < 12) return false;
      let rounds = 1; try { rounds = +localStorage.getItem("peel.rounds") || 1; } catch (e) {}
      launch(prov, store.get("peel.key." + prov), store.get("peel.model." + prov) || PROVIDERS[prov].model, String(goal).trim(), "", rounds);
      return true;
    },
    providerLabel() { const k = readyProvider(); return k ? PROVIDERS[k].label : ""; },
    connectOpenRouter(goal) { try { if (goal) sessionStorage.setItem("peel.goal", goal); } catch (e) {} startOAuth(); },
    hasKey() { return Object.keys(PROVIDERS).some((k) => store.get("peel.key." + k)); },
    listAll, route,
  };

  document.addEventListener("DOMContentLoaded", () => {
    const dlg = panel();
    const btn = document.createElement("button");
    btn.type = "button"; btn.id = "byok-open"; btn.className = "byok-open"; btn.textContent = "Run your own";
    btn.onclick = () => dlg.showModal();
    $("#kill")?.before(btn);
    const note = document.createElement("div");
    note.className = "hosted-note";
    note.innerHTML = `<span id="byok-state">${LEDE}</span>
      <button type="button" class="linkish" id="byok-open2">Run a night with your own key</button>
      <a href="https://github.com/oniondas/Peel#install" target="_blank" rel="noopener">Install the CLI</a>`;
    $(".goal")?.before(note);
    $("#byok-open2").onclick = () => dlg.showModal();
    window.PeelHosted.oauth = new URL(location.href).searchParams.has("code") ? finishOAuth(dlg) : null;
  });
})();
