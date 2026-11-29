/* The card table: papers and hypotheses as physical cards.
   Papers start face down in the deck and are dealt out while the night reads.
   Each hypothesis is dealt from the generator's seat into the spotlight, with
   the papers it cites pulled from the pile beside it. Critics stamp the cards,
   debates pull two cards into the arena, Elo changes reshuffle the table, and
   dead ideas go to the discard pile. Every position is a pure function of the
   trace up to the playhead, so scrubbing and replay agree with the live view. */
(() => {
  const $ = (s, el = document) => el.querySelector(s);
  const esc = (t) => String(t ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const W = 1280, H = 720, PW = 150, PH = 100, CW = 168, CH = 116;
  const SEATS = [["generate", "Generator", "G", "peel"], ["methodologist", "Methodologist", "M", "c0"], ["skeptic", "Skeptic", "S", "c1"],
    ["novelty", "Novelty", "N", "c2"], ["debate", "Judge", "J", "ink"], ["evolve", "Evolver", "E", "leaf"],
    ["metareview", "Meta-review", "R", "muted"], ["already_done", "Prior art", "P", "muted"], ["killtest", "Kill-tester", "K", "rust"]];
  const seatX = (id) => { const i = SEATS.findIndex((s) => s[0] === id); return 150 + Math.max(0, i) * 112; };
  const CRIT = { methodologist: "c0", skeptic: "c1", novelty: "c2" };
  const hash = (s) => { let h = 2166136261; for (const c of String(s)) h = Math.imul(h ^ c.charCodeAt(0), 16777619); return (h >>> 0) / 4294967295; };
  const jitter = (id, amp) => (hash(id) - 0.5) * 2 * amp;

  let stage, cards = new Map(), lastKey = "";

  function ensureStage() {
    if (stage) return;
    const wrap = $("#lv-table");
    wrap.innerHTML = `<div class="tb-stage" style="width:${W}px;height:${H}px">
      <div class="tb-seats">${SEATS.map(([id, name, g, tone]) => `<div class="tb-seat" data-a="${id}" style="left:${seatX(id) - 40}px"><span class="av t-${tone}">${g}</span><b>${name}</b><i></i></div>`).join("")}</div>
      <div class="tb-zone" style="left:22px;top:92px;width:${PW + 12}px;height:${PH + 40}px"><span>Deck</span></div>
      <div class="tb-zone" style="left:22px;top:252px;width:${PW + 12}px;height:${PH + 40}px"><span>Read</span></div>
      <div class="tb-zone" style="left:1094px;top:92px;width:178px;height:${CH + 90}px"><span>Discard</span></div>
      <div class="tb-zone felt" style="left:200px;top:368px;width:886px;height:336px"><span>Standings · by Elo</span></div>
      <div class="tb-vs" id="tb-vs">vs</div>
      <div class="tb-caption" id="tb-caption"></div>
    </div>`;
    stage = $(".tb-stage", wrap);
    const fit = () => { const s = Math.min(1.2, wrap.clientWidth / W); stage.style.transform = `scale(${s})`; wrap.style.height = H * s + "px"; };
    new ResizeObserver(fit).observe(wrap);
    fit();
  }

  function card(id, kind, html) {
    let el = cards.get(id);
    if (!el) {
      el = document.createElement("div");
      el.className = "tc " + kind;
      el.innerHTML = `<div class="tc-in"><div class="tc-face"></div><div class="tc-back"><svg viewBox="0 0 32 32" aria-hidden="true"><path d="M16 5.5a10.5 10.5 0 1 1-9.6 6.2" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round"/><path d="M16 10.5a5.5 5.5 0 1 1-5 3.2" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round"/><circle cx="16" cy="16" r="1.6" fill="currentColor"/></svg></div></div>`;
      stage.appendChild(el);
      cards.set(id, el);
    }
    const face = $(".tc-face", el);
    if (face.dataset.h !== html) { face.innerHTML = html; face.dataset.h = html; }
    return el;
  }

  function place(el, p, i = 0) {
    el.style.transform = `translate(${p.x}px, ${p.y}px) rotate(${p.r || 0}deg) scale(${p.s || 1})`;
    el.style.zIndex = p.z || 1;
    el.style.opacity = p.o == null ? 1 : p.o;
    el.style.transitionDelay = p.d ? p.d + "ms" : "0ms";
    el.classList.toggle("down", !!p.down);
    el.classList.toggle("lift", !!p.lift);
    el.classList.toggle("lost", !!p.lost);
    el.classList.toggle("hot", !!p.hot);
    el.classList.toggle("up", (p.s || 1) > 1.3);       // in the spotlight or the arena: deepest shadow
    el.classList.toggle("mid", (p.s || 1) > 1 && (p.s || 1) <= 1.3);
  }

  const paperFace = (p) => `<span class="src">${p.source === "reading-list" ? "your reading list" : esc(p.pid)}${p.year ? " · " + p.year : ""}</span>
    <b>${esc(p.title)}</b><span class="au">${esc((p.authors || []).slice(0, 2).join(", "))}${(p.n_authors || 0) > 2 ? " et al." : ""}</span>`;
  const verdictMark = { accept: "✓", revise: "~", reject: "✕" };
  const hypFace = (h, rank) => `<div class="tc-top"><span class="hid">${h.hid}</span>${rank ? `<span class="rk">#${rank}</span>` : ""}${h.origin.startsWith("evolve") ? `<span class="evo">${esc(h.origin.split(":")[1])}</span>` : ""}<span class="elo">${Math.round(h.elo)}</span></div>
    <b>${esc(h.title)}</b>
    <div class="tc-bot"><span class="stamps">${h.stamps.map((s) => `<i class="st ${CRIT[s.critic] || ""} ${s.verdict}" title="${esc(s.critic)}: ${s.verdict}">${verdictMark[s.verdict] || ""}</i>`).join("")}</span>
    ${h.kt ? `<span class="kt">≈$${esc(h.kt.cost_usd)}</span>` : ""}
    <span class="wl">${h.w}–${h.l}</span></div>${h.why ? `<div class="tc-why">${esc(h.why)}</div>` : ""}`;

  function paint(m, cur, animate, events) {
    ensureStage();
    stage.classList.toggle("jump", !animate);

    // everything that will ever be on the table (in a replay the whole night is known)
    const allPapers = [], allHyps = [];
    for (const e of events) {
      if (e.kind === "say.paper") allPapers.push(e);
      else if (e.kind === "say.hypothesis") allHyps.push(e);
    }
    const focus = m.lastSay && (!m.lastStep || m.lastSay.seq > m.lastStep.seq) ? m.lastSay : null;
    const reading = m.phase === "literature" || (!m.lastSay && Object.keys(m.papers).length && !Object.keys(m.hyps).length);
    const shuffling = cur && cur.kind === "step" && (cur.name === "tournament" || cur.name === "round" && cur.round > 1);

    // standings: active cards ranked by Elo
    const active = Object.values(m.hyps).filter((h) => h.status === "active").sort((a, b) => b.elo - a.elo || a.hid.localeCompare(b.hid));
    const rank = Object.fromEntries(active.map((h, i) => [h.hid, i + 1]));
    const cols = active.length > 10 ? Math.ceil(active.length / 2) : 5, sc = Math.min(1, 5 / cols);
    const slot = (i) => ({ x: 214 + (i % cols) * (876 / cols) + (876 / cols - CW * sc) / 2 - (CW - CW * sc) / 2, y: 392 + Math.floor(i / cols) * (CH * sc + 30) - (CH - CH * sc) / 2, s: sc });
    const dead = Object.values(m.hyps).filter((h) => h.status !== "active");

    // ---------------- papers
    const readOrder = Object.values(m.papers).sort((a, b) => (a.hot || 0) - (b.hot || 0) || a.seq - b.seq);
    const fan = focus && (focus.kind === "say.hypothesis" ? m.hyps[focus.hid]?.cites || [] : focus.kind === "say.already_done" ? [focus.pid] : []) || [];
    allPapers.forEach((p, i) => {
      const el = card("p:" + p.pid, "paper", paperFace(p)), seen = !!m.papers[p.pid];
      let pos;
      if (!seen) pos = { x: 28 + i * 1.1, y: 98 - i * 1.1, z: 10 + i, down: true };
      else if (reading) {
        const k = Object.keys(m.papers).indexOf(p.pid);
        pos = { x: 214 + (k % 5) * 176, y: 104 + Math.floor(k / 5) * 112, r: jitter(p.pid, 2.5), z: 40 + k };
      } else if (fan.includes(p.pid)) {
        const k = fan.indexOf(p.pid), n = fan.length;
        pos = focus.kind === "say.already_done" ? { x: 820, y: 130, r: 4, s: 1.25, z: 300, hot: true }
          : { x: 250 + k * 20, y: 104 + k * 58 - (n - 1) * 8, r: -10 + k * 7, s: 1.12, z: 200 + k, hot: true, d: k * 60 };
      } else {
        const k = readOrder.findIndex((x) => x.pid === p.pid);
        pos = { x: 28 + k * 0.7, y: 258 - k * 0.7, r: jitter(p.pid, 1.5), z: 20 + k };
      }
      place(el, pos);
    });

    // ---------------- hypotheses
    const arena = focus && focus.kind === "say.judge" ? focus : null;
    const spot = focus && ["say.hypothesis", "say.killtest", "say.already_done"].includes(focus.kind) ? focus.hid : null;
    const reviewed = focus && focus.kind === "say.review" ? new Set(focus.reviews.map((r) => r.hid)) : null;
    allHyps.forEach((e, i) => {
      const h = m.hyps[e.hid];
      const el = card("h:" + e.hid, "hyp", h ? hypFace(h, rank[e.hid]) : "");
      let pos;
      if (!h) pos = { x: seatX(e.origin.startsWith("evolve") ? "evolve" : "generate") - CW / 2, y: 20, s: 0.3, o: 0, z: 1 };
      else if (arena && (e.hid === arena.first || e.hid === arena.second)) {
        const left = e.hid === arena.first, won = e.hid === arena.winner;
        pos = { x: left ? 400 : 712, y: 150, r: left ? -4 : 4, s: 1.42, z: 400, lift: won, lost: !won, d: 0 };
      } else if (spot === e.hid) pos = { x: 556, y: 132, s: 1.5, z: 400 };
      else if (h.status !== "active") {
        const k = dead.indexOf(h);
        pos = { x: 1100 + jitter(e.hid, 4), y: 110 + k * 16, r: jitter(e.hid + "r", 9), z: 60 + k, o: 0.9 };
      } else if (shuffling) {
        const k = active.indexOf(h);
        pos = { x: 560 + jitter(e.hid, 70), y: 440 + jitter(e.hid + "y", 24) - k * 2, r: jitter(e.hid + "s", 18), z: 100 + k, d: k * 35 };
      } else {
        const k = active.indexOf(h);
        pos = { ...slot(k), z: 50 + k, d: animate ? k * 25 : 0, hot: reviewed && reviewed.has(e.hid) };
      }
      place(el, pos);
    });

    // ---------------- seats, arena label, caption
    stage.querySelectorAll(".tb-seat").forEach((s) => {
      const a = m.agents[s.dataset.a] || {};
      s.classList.toggle("working", a.state === "working");
      s.classList.toggle("speaking", !!focus && (focus.kind === "say.review" ? focus.critic : focus.kind === "say.judge" ? "debate"
        : focus.kind === "say.hypothesis" ? (focus.origin.startsWith("evolve") ? "evolve" : "generate") : { "say.metareview": "metareview", "say.already_done": "already_done", "say.killtest": "killtest" }[focus.kind]) === s.dataset.a);
      $("i", s).textContent = a.calls || "";
    });
    $("#tb-vs").classList.toggle("on", !!arena);
    const cap = arena ? `Match ${arena.mid}${arena.mode === "debate" ? " · debate" : ""}: <b>${arena.winner}</b> wins${arena.decisive ? " on " + esc(arena.decisive.toLowerCase()) : ""}`
      : focus && focus.kind === "say.hypothesis" ? `${focus.hid} dealt${(m.hyps[focus.hid]?.cites || []).length ? `, citing ${m.hyps[focus.hid].cites.length} paper${m.hyps[focus.hid].cites.length > 1 ? "s" : ""}` : ""}`
      : focus && focus.kind === "say.review" ? `${esc(focus.critic)} stamps ${focus.reviews.length} cards`
      : focus && focus.kind === "say.killtest" ? `${focus.hid}: cheapest way to kill it, ≈$${esc(focus.cost_usd)} and ${esc(focus.time_hours)} h`
      : focus && focus.kind === "say.already_done" ? `${focus.hid} against ${esc(focus.pid)}: ${esc(focus.verdict.replace("_", " "))}`
      : shuffling ? "Shuffling the standings" : reading ? `Reading ${Object.keys(m.papers).length} papers` : "";
    const capEl = $("#tb-caption");
    if (capEl.dataset.h !== cap) { capEl.dataset.h = cap; capEl.innerHTML = cap; capEl.classList.remove("in"); void capEl.offsetWidth; capEl.classList.add("in"); }
    if (!animate) { void stage.offsetWidth; stage.classList.remove("jump"); }
  }

  window.PeelTable = { paint, reset() { if (stage) { cards.forEach((c) => c.remove()); cards.clear(); } } };
})();
