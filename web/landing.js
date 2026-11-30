/* The hosted site's home page: describe an idea, pick how to run it, or take
   the guided sample, which ends in a sped-up replay of a recorded night.
   Visitors without a key get one dimmed pop-up pointing at "Sign in with
   OpenRouter"; clicking outside it dismisses it. */
(() => {
  const $ = (s, el = document) => el.querySelector(s);
  const esc = (t) => String(t ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  let sampleRun = "recorded-sae-absorption";
  const README = "https://github.com/oniondas/Peel";
  const ARROW = '<svg class="ld-arrow" viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12h13M13 6l6 6-6 6" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>';

  let el = null, sampleToken = 0;

  const NUM = (n) => String(n).padStart(2, "0");

  function build() {
    el = document.createElement("div");
    el.className = "ld";
    el.innerHTML = `
      <header class="ld-top">
        <span class="ld-brand"><img src="ui/peel.svg" alt="" width="30" height="30">peel</span>
        <span class="ld-tag">an overnight research co-scientist</span>
        <button type="button" class="ld-dash" id="ld-dash">Recorded nights ${ARROW}</button>
      </header>
      <main class="ld-main">
        <div class="ld-home">
          <section class="ld-hero">
            <div class="ld-ask">
              <p class="ld-kicker">01 / Your idea</p>
              <h1 id="ld-title">What should Peel think about tonight?</h1>
              <textarea id="ld-goal" rows="3" placeholder="e.g. Find a cheap way to make speculative decoding accept more draft tokens on code"></textarea>
              <div class="ld-actions"><button type="button" class="ld-go" id="ld-go">Run it ${ARROW}</button>
                <span class="ld-note">Peel reads the papers, has agents propose and tear apart hypotheses, ranks them in a tournament of debates, and leaves you a morning brief that quotes its sources.</span></div>
            </div>
            <aside class="ld-peel" aria-hidden="true">
              <svg class="ld-mark" viewBox="0 0 32 32" aria-hidden="true"><circle cx="16" cy="16" r="15" fill="none" stroke="currentColor" stroke-width="1.4"/><path d="M16 5.5a10.5 10.5 0 1 1-9.6 6.2" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round"/><path d="M16 10.5a5.5 5.5 0 1 1-5 3.2" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round"/><circle cx="16" cy="16" r="1.6" fill="currentColor"/></svg>
              <dl>
                <div><dt>81%</dt><dd>of blind head-to-heads won against a single model call</dd></div>
                <div><dt>63</dt><dd>agent calls in a night, 2 to 4 minutes</dd></div>
                <div><dt>100%</dt><dd>of fabricated quotes caught</dd></div>
              </dl>
            </aside>
          </section>
          <section class="ld-samples">
            <p class="ld-kicker">02 / Try a sample, no key needed</p>
            <div class="ld-cards" id="ld-cards"></div>
          </section>
          <section class="ld-ways">
            <p class="ld-kicker">03 / Ways to run it</p>
            <ul class="ld-routes" id="ld-routes">
              <li><button type="button" data-r="openrouter"><em>A</em><b>Sign in with OpenRouter</b><span>Free models, one tap, no key to paste.</span>${ARROW}</button></li>
              <li><button type="button" data-r="key"><em>B</em><b>Use your own AI key</b><span>Gemini, OpenAI or Anthropic. It stays in your browser.</span>${ARROW}</button></li>
              <li><button type="button" data-r="mcp"><em>C</em><b>From your AI assistant</b><span>WebMCP on this page, or MCP on your computer.</span>${ARROW}</button></li>
              <li><a href="${README}#install" target="_blank" rel="noopener"><em>D</em><b>Install it yourself</b><span>Full power: arXiv, your PDFs, nights that run while you sleep.</span>${ARROW}</a></li>
            </ul>
            <p class="ld-mcp" id="ld-mcp" hidden>In a browser with WebMCP, your assistant can call Peel's tools on this page (start a night, read a brief). For Claude Desktop, Claude Code, Cursor or Codex, install Peel and add <code>onion mcp</code> as a server. <a href="${README}#use-it-from-claude-cursor-or-codex-mcp" target="_blank" rel="noopener">How to set it up</a></p>
          </section>
        </div>
        <div class="ld-sample" hidden>
          <ol class="ld-steps" id="ld-steps"><li>Idea</li><li>Papers</li><li>Hypotheses</li><li>Overnight</li></ol>
          <div id="ld-stage" class="ld-stage" aria-live="polite"></div>
          <div class="ld-nav"><button type="button" class="ld-back" id="ld-back">Back</button><button type="button" class="ld-go" id="ld-next">Next</button></div>
        </div>
      </main>
      <footer class="ld-foot"><span>Peel</span><a href="${README}" target="_blank" rel="noopener">Source on GitHub</a><span>Apache-2.0</span></footer>`;
    document.body.appendChild(el);
    $("#ld-dash", el).onclick = close;
    $("#ld-go", el).onclick = () => run();
    $("#ld-goal", el).addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) run(); });
    $("#ld-goal", el).addEventListener("input", () => el.classList.toggle("typed", $("#ld-goal", el).value.trim().length > 0));
    el.querySelectorAll(".ld-routes button").forEach((b) => (b.onclick = () => route(b.dataset.r)));
    cards();
  }

  async function cards() {
    let runs = [];
    try { runs = await (await fetch("data/runs.json")).json(); } catch (e) { return; }
    const box = $("#ld-cards", el);
    box.innerHTML = runs.map((r, i) => `<button type="button" class="ld-card-s" data-id="${esc(r.id)}">
        <span class="ld-num">${NUM(i + 1)}</span><b>${esc(r.topic || r.id)}</b><span class="ld-goal-s">${esc(r.goal)}</span>
        <span class="ld-stats">${r.papers ?? "?"} papers · ${r.n} ideas · ${r.debates ?? "?"} debates</span>${ARROW}</button>`).join("");
    box.querySelectorAll("button").forEach((b) => (b.onclick = () => { sampleRun = b.dataset.id; sampleData = null; sample(0); }));
  }

  // ------------------------------------------------------------ the sign-in pop-up
  let sp = null;
  const CURVE = '<svg class="sp-curve" viewBox="0 0 90 70" aria-hidden="true"><path d="M78 66 C 74 34, 52 14, 10 16" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round"/><path d="M20 7 L 9 16 L 21 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/></svg>';
  function signin(why) {
    if (window.PeelHosted?.hasKey()) return false;
    if (!sp) {
      sp = document.createElement("div");
      sp.className = "sp";
      sp.innerHTML = `<div class="sp-card" role="dialog" aria-modal="true" aria-labelledby="sp-title">
          <img src="ui/peel.svg" alt="" width="44" height="44">
          <div class="sp-body">
            <h2 id="sp-title">Get the full experience, free</h2>
            <p id="sp-why"></p>
            <div class="sp-row"><button type="button" class="sp-go" id="sp-go">Sign in with OpenRouter</button>${CURVE}</div>
            <button type="button" class="sp-alt" id="sp-alt">or use a Gemini, OpenAI or Anthropic key</button>
          </div>
        </div>`;
      document.body.appendChild(sp);
      sp.addEventListener("click", (e) => { if (e.target === sp) hideSignin(); });
      document.addEventListener("keydown", (e) => { if (e.key === "Escape" && sp && !sp.hidden) hideSignin(); });
      $("#sp-go", sp).onclick = () => window.PeelHosted?.connectOpenRouter(el ? goal() : "");
      $("#sp-alt", sp).onclick = () => { hideSignin(); close(); window.PeelHosted?.openRun(el ? goal() : "", "gemini"); };
    }
    $("#sp-why", sp).textContent = why || "Sign in with OpenRouter in one tap: Peel runs right here in your browser on your own free account, with no key to paste.";
    sp.hidden = false;
    setTimeout(() => $("#sp-go", sp).focus(), 50);
    return true;
  }
  function hideSignin() { if (sp) sp.hidden = true; try { sessionStorage.setItem("peel.signin.seen", "1"); } catch (e) {} }

  function open() {
    if (!el) build();
    el.hidden = false; showHome(); document.body.classList.add("ld-on"); window.scrollTo(0, 0);
    setTimeout(() => $("#ld-goal", el).focus(), 60);
    let seen = false; try { seen = sessionStorage.getItem("peel.signin.seen") === "1"; } catch (e) {}
    if (!seen) setTimeout(() => { if (!el.hidden && !$(".ld-home", el).hidden) signin(); }, 1400);
  }
  function close() { sampleToken++; if (el) el.hidden = true; document.body.classList.remove("ld-on"); }
  function showHome() { sampleToken++; $(".ld-home", el).hidden = false; $(".ld-sample", el).hidden = true; }

  function goal() { return $("#ld-goal", el).value.trim(); }
  function nudge() {
    const r = $("#ld-routes", el); r.classList.remove("nudge"); void r.offsetWidth; r.classList.add("nudge");
  }
  function run() {
    if (!goal()) { $("#ld-goal", el).focus(); $("#ld-goal", el).classList.add("want"); setTimeout(() => $("#ld-goal", el).classList.remove("want"), 900); return; }
    if (window.PeelHosted?.hasKey()) { close(); window.PeelHosted.openRun(goal()); return; }
    el.classList.add("typed");                                // no key yet: point at the way in
    signin("Sign in with OpenRouter in one tap and Peel will run this idea tonight, right here in your browser, on your own free account.") || nudge();
  }
  function route(r) {
    if (r === "openrouter") { window.PeelHosted?.connectOpenRouter(goal()); return; }
    if (r === "key") { close(); window.PeelHosted?.openRun(goal(), "gemini"); return; }
    if (r === "mcp") { $("#ld-mcp", el).hidden = !$("#ld-mcp", el).hidden; }
  }

  // ------------------------------------------------------------ the guided sample
  let sampleData = null;
  async function loadSample() {
    if (sampleData) return sampleData;
    const st = await (await fetch(`/api/run/${encodeURIComponent(sampleRun)}`)).json();
    return (sampleData = st);
  }

  async function type(node, text, token, cps = 38) {
    node.textContent = "";
    node.classList.add("caret");
    for (let i = 1; i <= text.length; i++) {
      if (token !== sampleToken) return;
      node.textContent = text.slice(0, i);
      await wait(1000 / cps * (text[i - 1] === " " ? 0.6 : 1) * (0.7 + Math.random() * 0.6));
    }
    node.classList.remove("caret");
  }

  async function sample(step) {
    const token = ++sampleToken;
    $(".ld-home", el).hidden = true;
    $(".ld-sample", el).hidden = false; window.scrollTo(0, 0); el.scrollTo?.(0, 0);
    el.querySelectorAll("#ld-steps li").forEach((li, i) => { li.classList.toggle("on", i === step); li.classList.toggle("done", i < step); });
    $("#ld-back", el).onclick = () => (step ? sample(step - 1) : showHome());
    $("#ld-next", el).textContent = step === 3 ? "Watch the night" : "Next";
    $("#ld-next", el).onclick = () => (step === 3 ? watch() : sample(step + 1));
    const stage = $("#ld-stage", el);
    let st;
    try { st = await loadSample(); } catch (e) { stage.innerHTML = "<p>Couldn't load the sample night.</p>"; return; }
    if (token !== sampleToken) return;

    if (step === 0) {
      stage.innerHTML = `<h2>1. You describe an idea</h2><p class="ld-sub">One or two sentences, the way you'd say it to a colleague.</p><div class="ld-typed" id="ld-typed"></div>`;
      await type($("#ld-typed", stage), st.goal, token);
    } else if (step === 1) {
      const papers = st.papers.slice(0, 6);
      stage.innerHTML = `<h2>2. Peel reads the papers</h2><p class="ld-sub">${st.papers.length} papers found. Hidden text and prompt injections are stripped before any model sees them.</p><ul class="ld-list">${papers.map((p) => `<li><b>${esc(p.title)}</b><span>${esc((p.authors || []).slice(0, 2).join(", "))}${p.year ? " · " + p.year : ""}</span></li>`).join("")}</ul>`;
      stage.querySelectorAll(".ld-list li").forEach((li, i) => (li.style.animationDelay = i * 140 + "ms"));
    } else if (step === 2) {
      const H = Object.fromEntries(st.hypotheses.map((h) => [h.hid, h]));
      const top = st.leaderboard.slice(0, 4).map((id) => H[id]);
      stage.innerHTML = `<h2>3. Agents argue it out</h2><p class="ld-sub">A generator drafts ${st.hypotheses.length} hypotheses. Three critics score each one, and a judge runs ${st.matches.length} head-to-head debates to rank them.</p><ol class="ld-list ld-rank">${top.map((h, i) => `<li><b><em>#${i + 1}</em> ${esc(h.title)}</b><span>Elo ${Math.round(h.elo)}</span></li>`).join("")}</ol>`;
      stage.querySelectorAll(".ld-list li").forEach((li, i) => (li.style.animationDelay = i * 160 + "ms"));
    } else {
      stage.innerHTML = `<h2>4. Overnight, sped up</h2><p class="ld-sub">Watch the whole night replay on the card table: papers dealt, hypotheses stamped by critics, debated and re-ranked. Sound on.</p><p class="ld-sub">When it ends, the Morning brief tab has the ranked ideas, every claim quoting a real sentence, and the cheapest experiment that could disprove each one.</p>`;
    }
  }

  async function watch() {
    close();
    const sel = $("#run");
    if (sel && sel.value !== sampleRun && [...sel.options].some((o) => o.value === sampleRun)) {
      sel.value = sampleRun; sel.onchange?.();
      await wait(900);
    }
    document.querySelector('.tabs button[data-tab="live"]')?.click();
    document.querySelector('.lv-views button[data-v="table"]')?.click();
    $("#lv-start")?.click();
    document.querySelector(".lv-transport")?.scrollIntoView({ behavior: "smooth", block: "start" });
    const speed = (s) => document.querySelector(`#lv-speed button[data-s="${s}"]`)?.click();
    speed(4);
    await wait(120);
    $("#lv-play")?.click();
    const token = ++sampleToken;
    for (const [ms, s] of [[5000, 8], [9000, 16]]) { await wait(ms); if (token !== sampleToken) return; speed(s); }
  }

  // ------------------------------------------------------------ WebMCP: tools for an assistant in the browser
  function webmcp() {
    const mc = navigator.modelContext;
    if (!mc) return;
    const text = (t) => ({ content: [{ type: "text", text: t }] });
    const tools = [
      { name: "peel_list_nights", description: "List the research nights on this page (recorded ones and the visitor's own).",
        inputSchema: { type: "object", properties: {} },
        async execute() { const r = await window.PeelHosted.listAll(); return text(r.map((x) => `${x.id} [${x.status}] ${x.goal}`).join("\n")); } },
      { name: "peel_get_brief", description: "Read a night's morning brief (markdown): ranked hypotheses with quoted evidence and kill-tests.",
        inputSchema: { type: "object", properties: { run: { type: "string", description: "Night id; defaults to the latest." } } },
        async execute({ run } = {}) { const r = await window.PeelHosted.route(`/api/run/${encodeURIComponent(run || "latest")}/brief`); return text((await r.text()) || "No brief yet."); } },
      { name: "peel_start_night", description: "Open Peel's run panel with a research goal filled in. The visitor picks a provider, connects or pastes their key, and presses Start.",
        inputSchema: { type: "object", required: ["goal"], properties: { goal: { type: "string" } } },
        async execute({ goal }) { close(); window.PeelHosted.openRun(String(goal || "")); return text("The run panel is open with the goal filled in; the visitor starts the night."); } },
    ];
    try {
      if (typeof mc.provideContext === "function") mc.provideContext({ tools });
      else if (typeof mc.registerTool === "function") tools.forEach((t) => mc.registerTool(t));
    } catch (e) {}
  }

  document.addEventListener("DOMContentLoaded", () => {
    webmcp();
    const brand = document.querySelector(".brand");
    if (brand) { brand.classList.add("ld-home-link"); brand.title = "Start page"; brand.onclick = open; }
    const u = new URL(location.href);
    if (u.searchParams.has("code") || location.hash) return;  // back from the OpenRouter sign-in, or a deep link
    open();
  });
  window.PeelLanding = { open, close, signin };
})();
