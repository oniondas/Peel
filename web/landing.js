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

  function build() {
    el = document.createElement("div");
    el.className = "ld";
    el.innerHTML = `
      <header class="ld-top"><span class="ld-brand"><img src="ui/peel.svg" alt="" width="26" height="26"> peel</span>
        <button type="button" class="ld-dash" id="ld-dash">Recorded nights ${ARROW}</button></header>
      <div class="ld-card" aria-labelledby="ld-title">
        <div class="ld-home">
          <h1 id="ld-title">What should Peel think about tonight?</h1>
          <p class="ld-sub">Describe a research idea. Peel reads the papers, has agents propose and tear apart hypotheses, ranks them in a tournament of debates, and leaves you a morning brief that quotes its sources.</p>
          <p class="ld-ok" id="ld-ok" role="status" hidden></p>
          <textarea id="ld-goal" rows="3" placeholder="e.g. Find a cheap way to make speculative decoding accept more draft tokens on code"></textarea>
          <div class="ld-actions">
            <button type="button" class="ld-go" id="ld-go">Run it</button>
            <span class="ld-via" id="ld-via" hidden></span>
          </div>
          <ul class="ld-routes" id="ld-routes">
            <li><button type="button" data-r="openrouter">${ARROW}<b>Sign in with OpenRouter</b><span>free models, one click</span></button></li>
            <li><button type="button" data-r="key">${ARROW}<b>Use your own AI key</b><span>Gemini, OpenAI or Anthropic</span></button></li>
            <li><button type="button" data-r="mcp">${ARROW}<b>Use it from your AI assistant</b><span>WebMCP on this page, or MCP on your computer</span></button></li>
            <li><a href="${README}#install" target="_blank" rel="noopener">${ARROW}<b>Install it yourself</b><span>full power: arXiv, your PDFs, nights that run while you sleep</span></a></li>
          </ul>
          <div class="ld-mcp" id="ld-mcp" hidden>
            <p class="ld-mcp-state" id="ld-mcp-state"></p>
            <p class="ld-mcp-h">On your computer: one click adds Peel to your assistant (it runs with <a href="https://docs.astral.sh/uv/" target="_blank" rel="noopener">uv</a>).</p>
            <div class="ld-mcp-btns">
              <a class="ld-mcp-b" id="ld-mcp-cursor">Add to Cursor</a>
              <a class="ld-mcp-b" id="ld-mcp-vscode">Add to VS Code</a>
              <button type="button" class="ld-mcp-b" data-copy="claude">Copy for Claude Code</button>
              <button type="button" class="ld-mcp-b" data-copy="json">Copy for Claude Desktop</button>
            </div>
            <p class="ld-mcp-note" id="ld-mcp-note">The demo works straight away. For real nights, set ONION_PROVIDER and its key in the server's environment. <a href="${README}#use-it-from-claude-cursor-or-codex-mcp" target="_blank" rel="noopener">Details</a></p>
          </div>
          <section class="ld-samples" aria-labelledby="ld-samples-h">
            <div class="ld-samples-head"><h2 id="ld-samples-h">Try a sample, no key needed</h2><button type="button" class="ld-all" id="ld-skip">View all</button></div>
            <div class="ld-row" id="ld-cards"></div>
          </section>
        </div>
        <div class="ld-sample" hidden>
          <ol class="ld-steps" id="ld-steps"><li>Idea</li><li>Papers</li><li>Hypotheses</li><li>Overnight</li></ol>
          <div id="ld-stage" class="ld-stage" aria-live="polite"></div>
          <div class="ld-nav"><button type="button" class="ld-back" id="ld-back">Back</button><button type="button" class="ld-go" id="ld-next">Next</button></div>
        </div>
      </div>`;
    document.body.appendChild(el);
    $("#ld-skip", el).onclick = close;
    $("#ld-dash", el).onclick = close;
    $("#ld-go", el).onclick = () => run();
    $("#ld-goal", el).addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) run(); });
    $("#ld-goal", el).addEventListener("input", () => el.classList.toggle("typed", $("#ld-goal", el).value.trim().length > 0));
    cards();
    mcpLinks();
    el.querySelectorAll(".ld-routes button").forEach((b) => (b.onclick = () => route(b.dataset.r)));
  }

  async function cards() {
    const box = $("#ld-cards", el);
    let runs = [];
    try { runs = (await (await fetch("data/runs.json")).json()).filter((r) => r.topic); } catch (e) { return; }
    box.innerHTML = runs.map((r, i) => `
      <button type="button" class="ld-sc" data-id="${esc(r.id)}">
        <span class="ld-thumb t${i % 5}" aria-hidden="true">
          <span class="ld-thumb-doc">${(r.top || []).slice(0, 3).map((t, k) => `<span class="ld-thumb-row"><em>${k + 1}</em><span>${esc(t)}</span></span>`).join("")}</span>
        </span>
        <span class="ld-sc-title">${esc(r.topic)}</span>
        <span class="ld-sc-meta">${r.n} ideas · ${r.debates} debates</span>
      </button>`).join("");
    box.querySelectorAll(".ld-sc").forEach((b) => (b.onclick = () => { sampleRun = b.dataset.id; sample(0); }));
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

  function open(quiet) {
    endTour();
    if (!el) build();
    el.hidden = false; showHome(); document.body.classList.add("ld-on"); window.scrollTo(0, 0);
    setTimeout(() => $("#ld-goal", el).focus(), 60);
    let seen = quiet === true; try { seen = seen || sessionStorage.getItem("peel.signin.seen") === "1"; } catch (e) {}
    if (!seen) setTimeout(() => { if (!el.hidden && !$(".ld-home", el).hidden && !window.PeelHosted?.hasKey()) signin(); }, 1400);
  }
  // Back from the OpenRouter sign-in: stay on the home page, say so, and put the idea back.
  function connected(r) {
    const box = $("#ld-ok", el);
    if (!r.ok) { box.hidden = true; signin(`The OpenRouter sign-in didn't finish (${r.error}). Try again, or use a key instead.`); return; }
    hideSignin();
    let g = ""; try { g = sessionStorage.getItem("peel.goal") || ""; sessionStorage.removeItem("peel.goal"); } catch (e) {}
    if (g && !goal()) { $("#ld-goal", el).value = g; el.classList.add("typed"); }
    box.innerHTML = `<b>Connected to OpenRouter.</b> ${goal() ? "Your idea is below. Press Run it when you're ready." : "Describe an idea and press Run it."}`;
    box.hidden = false;
    $("#ld-goal", el).focus();
  }
  function close() { sampleToken++; if (el) el.hidden = true; document.body.classList.remove("ld-on"); }
  function via() {      // under Run it: which account it will use, and a way to change model or rounds
    const v = el && $("#ld-via", el), lab = window.PeelHosted?.providerLabel?.();
    if (!v) return;
    v.hidden = !lab;
    if (lab) { v.innerHTML = `Runs with your ${lab} account. <button type="button" class="linkish" id="ld-adv">Model and rounds</button>`; $("#ld-adv", v).onclick = () => { close(); window.PeelHosted.openRun(goal()); }; }
  }
  function showHome() {
    via(); sampleToken++; $(".ld-home", el).hidden = false; $(".ld-sample", el).hidden = true; }

  function goal() { return $("#ld-goal", el).value.trim(); }
  function nudge() {
    const r = $("#ld-routes", el); r.classList.remove("nudge"); void r.offsetWidth; r.classList.add("nudge");
  }
  function want() { $("#ld-goal", el).focus(); $("#ld-goal", el).classList.add("want"); setTimeout(() => $("#ld-goal", el).classList.remove("want"), 900); }
  function run() {
    if (!goal()) { want(); return; }
    if (window.PeelHosted?.hasKey()) {
      if (goal().length < 12) { want(); return; }
      close(); window.PeelHosted.quickRun(goal()); return;
    }
    el.classList.add("typed");                                // no key yet: point at the way in
    signin("Sign in with OpenRouter in one tap and Peel will run this idea tonight, right here in your browser, on your own free account.") || nudge();
  }
  function route(r) {
    if (r === "openrouter") { window.PeelHosted?.connectOpenRouter(goal()); return; }
    if (r === "key") { close(); window.PeelHosted?.openRun(goal(), "gemini"); return; }
    if (r === "mcp") { mcpState(); $("#ld-mcp", el).hidden = !$("#ld-mcp", el).hidden; }
  }

  // ------------------------------------------------------------ the guided sample
  let sampleData = null;
  async function loadSample() {
    if (sampleData && sampleData.run_id === sampleRun) return sampleData;
    const st = await (await fetch(`/api/run/${sampleRun}`)).json();
    st.run_id = sampleRun;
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

  function live(stage, text, done) {
    const l = $("#ld-live", stage); if (!l) return;
    $("span", l).textContent = text; l.classList.toggle("done", !!done);
  }
  async function count(node, to, ms, token, from = 0) {
    const t0 = performance.now();
    for (;;) {
      if (token !== sampleToken) return false;
      const k = Math.min(1, (performance.now() - t0) / ms);
      node.textContent = Math.round(from + (to - from) * (1 - Math.pow(1 - k, 2)));
      if (k >= 1) return true;
      await wait(30);
    }
  }

  async function sample(step) {
    const token = ++sampleToken;
    $(".ld-home", el).hidden = true;
    $(".ld-sample", el).hidden = false;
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
      const all = st.papers, show = all.slice(0, innerWidth < 720 ? 4 : 6);
      const srcs = [...new Set(all.map((x) => ({ arxiv: "arXiv", s2: "Semantic Scholar", openalex: "OpenAlex" }[x.source] || x.source)))].join(" and ");
      stage.innerHTML = `<h2>2. Peel reads the papers</h2>
        <p class="ld-live" id="ld-live"><i></i><span>Searching ${esc(srcs)}</span></p>
        <p class="ld-counts"><span><mark id="ld-n1">0</mark> papers found</span></p>
        <ul class="ld-list ld-feed" id="ld-feed"></ul>
        <p class="ld-sub ld-after" id="ld-after" hidden></p>`;
      if (!(await count($("#ld-n1", stage), all.length, 1100, token))) return;
      live(stage, "Reading every abstract, stripping hidden text and prompt injections");
      const feed = $("#ld-feed", stage);
      let prev = null;
      for (const x of show) {
        if (prev) prev.classList.add("ok");
        const li = document.createElement("li");
        li.innerHTML = `<b>${esc(x.title)}</b><span class="ld-st"><i class="r">reading</i><i class="d">read</i></span>`;
        feed.appendChild(li); prev = li; li.scrollIntoView({ block: "nearest", behavior: "smooth" });
        await wait(420); if (token !== sampleToken) return;
      }
      prev.classList.add("ok");
      const more = document.createElement("li"); more.className = "ld-more"; more.innerHTML = `<b>and ${all.length - show.length} more</b>`; feed.appendChild(more);
      live(stage, "Done reading", true);
      const stripped = (st.safety?.stripped || []).length;
      $(".ld-counts", stage).insertAdjacentHTML("beforeend", `<span class="ld-pop"><mark>${st.evidence.length}</mark> quotes kept as evidence</span><span class="ld-pop"><mark>${stripped}</mark> prompt injections found</span>`);
    } else if (step === 2) {
      const hs = st.hypotheses, show = hs.slice(0, 5), crit = hs.reduce((n, h) => n + (h.reviews || []).length, 0);
      stage.innerHTML = `<h2>3. Agents argue it out</h2>
        <p class="ld-live" id="ld-live"><i></i><span>The generator is drafting hypotheses from the evidence</span></p>
        <p class="ld-counts"><span><mark id="ld-n1">0</mark> hypotheses</span></p>
        <ol class="ld-list ld-feed ld-rank" id="ld-feed"></ol>`;
      const feed = $("#ld-feed", stage), n1 = $("#ld-n1", stage);
      for (const [i, h] of show.entries()) {
        const li = document.createElement("li"); li.dataset.elo = h.elo;
        li.innerHTML = `<b><em>${esc(h.hid)}</em> <span class="t"></span></b><span class="ld-st"><i class="r">drafting</i></span>`;
        feed.appendChild(li);
        await type($(".t", li), h.title, token, 110); if (token !== sampleToken) return;
        n1.textContent = i + 1;
        $(".ld-st", li).innerHTML = "";
      }
      if (!(await count(n1, hs.length, 500, token, show.length))) return;
      live(stage, "Three critics review each one");
      $(".ld-counts", stage).insertAdjacentHTML("beforeend", `<span class="ld-pop"><mark id="ld-n2">0</mark> reviews</span>`);
      const n2 = $("#ld-n2", stage); let r = 0;
      for (const [i, h] of show.entries()) {
        const chips = $(".ld-st", feed.children[i]);
        for (const rv of (h.reviews || []).slice(0, 3)) {
          chips.insertAdjacentHTML("beforeend", `<i class="v ${esc(rv.verdict)}" title="${esc(rv.critic)}">${esc(rv.verdict)}</i>`);
          n2.textContent = ++r;
          await wait(170); if (token !== sampleToken) return;
        }
      }
      if (!(await count(n2, crit, 500, token, r))) return;
      live(stage, "A judge runs head-to-head debates");
      $(".ld-counts", stage).insertAdjacentHTML("beforeend", `<span class="ld-pop"><mark id="ld-n3">0</mark> debates</span>`);
      const n3 = $("#ld-n3", stage), byId = new Map(show.map((h, i) => [h.hid, feed.children[i]]));
      for (const [i, m] of st.matches.entries()) {
        n3.textContent = i + 1;
        feed.querySelectorAll("li").forEach((li) => li.classList.remove("vs", "win"));
        byId.get(m.a)?.classList.add("vs"); byId.get(m.b)?.classList.add("vs"); byId.get(m.winner)?.classList.add("win");
        await wait(Math.max(60, 1800 / st.matches.length)); if (token !== sampleToken) return;
      }
      feed.querySelectorAll("li").forEach((li) => li.classList.remove("vs", "win"));
      live(stage, "Ranked by Elo after the debates", true);
      const lis = [...feed.children], first = new Map(lis.map((li) => [li, li.getBoundingClientRect().top]));
      lis.sort((x, y) => y.dataset.elo - x.dataset.elo).forEach((li, k) => {
        feed.appendChild(li);
        $("em", li).textContent = "#" + (k + 1);
        $(".ld-st", li).innerHTML = `<i class="elo">Elo ${Math.round(li.dataset.elo)}</i>`;
      });
      lis.forEach((li) => {
        const dy = first.get(li) - li.getBoundingClientRect().top;
        li.animate([{ transform: `translateY(${dy}px)` }, { transform: "none" }], { duration: 600, easing: "cubic-bezier(.2,.7,.2,1)" });
      });
    } else {
      stage.innerHTML = `<h2>4. Overnight, sped up</h2><p class="ld-sub">Watch the whole night replay <mark>up to 16× faster</mark> on the card table: papers dealt, hypotheses stamped by critics, debated and re-ranked. Sound on.</p><p class="ld-sub">When it ends, the Morning brief tab has the ranked ideas, every claim quoting a real sentence, and the cheapest experiment that could disprove each one.</p>`;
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
    theater(true);
    const speed = (s) => document.querySelector(`#lv-speed button[data-s="${s}"]`)?.click();
    speed(4);
    await wait(120);
    $("#lv-play")?.click();
    const token = sampleToken;
    for (const [ms, s] of [[5000, 8], [9000, 16]]) { await wait(ms); if (token !== sampleToken) return; speed(s); }
  }

  // The card table on its own, filling the screen (sideways on a phone held upright).
  let th = null, thHome = null, thTimer = 0;
  function theater(on) {
    const t = $("#lv-table");
    if (!t) return;
    if (on) {
      if (!th) {
        th = document.createElement("div");
        th.className = "th"; th.hidden = true;
        th.innerHTML = `<div class="th-frame" role="dialog" aria-label="The night, sped up">
            <div class="th-bar"><button type="button" class="th-play" id="th-play">Pause</button>
              <div class="th-speed" id="th-speed">${[4, 8, 16, 64].map((x) => `<button type="button" data-s="${x}">${x}×</button>`).join("")}</div>
              <span class="th-where" id="th-where"></span>
              <button type="button" class="th-next" id="th-next">See the results</button>
              <button type="button" class="th-x" id="th-x">Close</button></div>
            <div class="th-body" id="th-body"></div></div>`;
        document.body.appendChild(th);
        $("#th-play", th).onclick = () => $("#lv-play")?.click();
        th.querySelectorAll("#th-speed button").forEach((b) => (b.onclick = () => { sampleToken++; document.querySelector(`#lv-speed button[data-s="${b.dataset.s}"]`)?.click(); }));
        $("#th-x", th).onclick = () => theater(false);
        $("#th-next", th).onclick = () => tour(0);
        document.addEventListener("keydown", (e) => { if (e.key === "Escape" && th && !th.hidden) theater(false); });
      }
      if (th.hidden) { thHome = [t.parentNode, t.nextSibling]; $("#th-body", th).appendChild(t); }
      th.hidden = false; document.body.classList.add("th-on");
      clearInterval(thTimer); thTimer = setInterval(syncBar, 200); syncBar();
    } else {
      if (!th || th.hidden) return;
      sampleToken++;
      thHome[0].insertBefore(t, thHome[1]);
      th.hidden = true; document.body.classList.remove("th-on"); clearInterval(thTimer); clearTimeout(thEnded); thEnded = 0;
      if (!tourOn) document.querySelector(".lv-transport")?.scrollIntoView({ block: "start" });
    }
    requestAnimationFrame(() => t.dispatchEvent(new Event("peel:fit")));
  }
  let thEnded = 0;
  function syncBar() {
    const label = $("#lv-play")?.textContent || "Play";
    $("#th-play", th).textContent = label;
    if (label === "Replay") { if (!thEnded) thEnded = setTimeout(() => { if (!th.hidden) tour(0); }, 2200); }   // the night ended: on to the results
    else if (thEnded) { clearTimeout(thEnded); thEnded = 0; }
    $("#th-where", th).textContent = $("#lv-where")?.textContent || "";
    th.querySelectorAll("#th-speed button").forEach((b) => b.setAttribute("aria-pressed", document.querySelector(`#lv-speed button[data-s="${b.dataset.s}"]`)?.getAttribute("aria-pressed") === "true"));
  }

  // After the replay: the results, one page at a time.
  const TOUR = [
    ["board", "Tournament", (st) => `The final ranking: every hypothesis with its Elo score and its wins and losses over <mark>${st.matches.length} debates</mark>. Click a row to open its premises, the critics' notes and its kill-test.`],
    ["split", "Disagreement", () => "Where the three critics disagreed most. A split verdict is often the idea most worth a human look."],
    ["brief", "Morning brief", (st) => `What you'd read with your coffee: <mark>${st.leaderboard.length} ranked ideas</mark>, every claim quoting a real sentence from a paper, and the cheapest experiment that could prove each one wrong.`],
    ["safety", "Safety", () => "What Peel caught along the way: hidden text and prompt injections stripped from papers, and any quote that didn't match its source."],
    ["trace", "Trace", () => "Every agent call of the night, in order, with its tokens. Nothing is hidden."],
  ];
  let tourEl = null, tourOn = false;
  async function tour(i) {
    tourOn = true;
    theater(false);
    if (!tourEl) {
      tourEl = document.createElement("div");
      tourEl.className = "tour"; tourEl.setAttribute("role", "dialog"); tourEl.setAttribute("aria-live", "polite");
      tourEl.innerHTML = `<div class="tour-top"><span class="tour-n" id="tour-n"></span><button type="button" class="tour-x" id="tour-x" aria-label="Close">Close</button></div>
        <h3 id="tour-h"></h3><p id="tour-p"></p>
        <div class="tour-nav"><button type="button" class="ld-back" id="tour-back">Back</button><button type="button" class="ld-go" id="tour-next">Next</button></div>`;
      document.body.appendChild(tourEl);
      $("#tour-x", tourEl).onclick = endTour;
      document.addEventListener("keydown", (e) => { if (e.key === "Escape" && tourOn) endTour(); });
    }
    if (i < 0) { endTour(); theater(true); return; }
    const [tab, name, text] = TOUR[i];
    let st = {}; try { st = await loadSample(); } catch (e) {}
    document.querySelector(`.tabs button[data-tab="${tab}"]`)?.click();
    document.querySelectorAll(".tabs button").forEach((b) => b.classList.toggle("tour-on", b.dataset.tab === tab));
    const tb = document.querySelector(".tabs"), on = document.querySelector(`.tabs button[data-tab="${tab}"]`);
    if (tb && on) tb.scrollTo({ left: on.offsetLeft - (tb.clientWidth - on.offsetWidth) / 2, behavior: "smooth" });   // phones: the tab row scrolls sideways
    $("#tour-n", tourEl).textContent = `${i + 1} of ${TOUR.length}`;
    $("#tour-h", tourEl).textContent = name;
    $("#tour-p", tourEl).innerHTML = text(st);
    $("#tour-back", tourEl).textContent = i ? "Back" : "Replay";
    $("#tour-back", tourEl).onclick = () => tour(i - 1);
    const last = i === TOUR.length - 1;
    $("#tour-next", tourEl).textContent = last ? "Run your own idea" : "Next";
    $("#tour-next", tourEl).onclick = () => (last ? (endTour(), open()) : tour(i + 1));
    tourEl.hidden = false; document.body.classList.add("tour-active");
    tourEl.classList.remove("tour-in"); void tourEl.offsetWidth; tourEl.classList.add("tour-in");
    const tabs = document.querySelector(".tabs"), top = document.querySelector(".top");
    if (tabs) setTimeout(() => window.scrollTo({ top: tabs.getBoundingClientRect().top + scrollY - (top && getComputedStyle(top).position === "sticky" ? top.offsetHeight : 0) - 8, behavior: i ? "smooth" : "auto" }), 60);
  }
  function endTour() {
    tourOn = false;
    if (tourEl) tourEl.hidden = true;
    document.body.classList.remove("tour-active");
    document.querySelectorAll(".tabs button.tour-on").forEach((b) => b.classList.remove("tour-on"));
  }

  // ------------------------------------------------------------ MCP on the visitor's computer: one-click setup
  const MCP_ARGS = ["--from", "git+https://github.com/oniondas/Peel", "onion", "mcp"];
  const MCP_COPY = {
    claude: `claude mcp add peel -- uvx ${MCP_ARGS.join(" ")}`,
    json: JSON.stringify({ mcpServers: { peel: { command: "uvx", args: MCP_ARGS } } }, null, 2),
  };
  function mcpLinks() {
    const cfg = { command: "uvx", args: MCP_ARGS };
    $("#ld-mcp-cursor", el).href = "cursor://anysphere.cursor-deeplink/mcp/install?name=peel&config=" + encodeURIComponent(btoa(JSON.stringify(cfg)));
    $("#ld-mcp-vscode", el).href = "vscode:mcp/install?" + encodeURIComponent(JSON.stringify({ name: "peel", ...cfg }));
    el.querySelectorAll("[data-copy]").forEach((b) => (b.onclick = async () => {
      const t = MCP_COPY[b.dataset.copy], was = b.textContent;
      try { await navigator.clipboard.writeText(t); b.textContent = "Copied"; }
      catch (e) { window.prompt("Copy this:", t); }
      setTimeout(() => (b.textContent = was), 1600);
    }));
  }
  let webmcpTools = 0;
  function mcpState() {
    const p = el && $("#ld-mcp-state", el);
    if (!p) return;
    p.classList.toggle("on", webmcpTools > 0);
    p.innerHTML = webmcpTools
      ? `<b>WebMCP is on.</b> Your browser's assistant can use ${webmcpTools} Peel tools on this page: list nights, read a brief, start a night.`
      : `<b>In this browser:</b> this browser doesn't offer <a href="https://github.com/webmachinelearning/webmcp" target="_blank" rel="noopener">WebMCP</a> yet. In a browser or extension that does, Peel's tools appear here by themselves; reload after turning it on.`;
  }

  // ------------------------------------------------------------ WebMCP: tools for an assistant in the browser
  function webmcp() {
    const mc = navigator.modelContext;
    if (!mc) return false;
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
      else return false;
      webmcpTools = tools.length;
    } catch (e) { return false; }
    mcpState();
    return true;
  }

  document.addEventListener("DOMContentLoaded", () => {
    // an extension may add navigator.modelContext a moment after the page loads
    if (!webmcp()) { let n = 0; const t = setInterval(() => { if (webmcp() || ++n > 20) clearInterval(t); }, 500); }
    const brand = document.querySelector(".brand");
    if (brand) { brand.classList.add("ld-home-link"); brand.title = "Start page"; brand.onclick = () => open(); }
    const oauth = window.PeelHosted?.oauth;
    if (oauth) { open(true); oauth.then((r) => r && connected(r)); return; }   // back from the OpenRouter sign-in
    if (location.hash) return;  // a deep link into the dashboard
    open();
  });
  window.PeelLanding = { open, close, signin, theater, tour };
})();
