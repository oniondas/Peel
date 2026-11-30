/* Live floor: the night's agents at work, built from the JSONL trace.
   Follows a running night as events arrive over SSE, and replays a finished
   one step by step or fast-forwarded. Everything shown comes from say.* events
   the pipeline writes the moment each agent answers. */
(() => {
  const $ = (s, el = document) => el.querySelector(s);
  const esc = (t) => String(t ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const href = (u) => (/^https:\/\//i.test(String(u || "")) ? esc(u) : "#"); // fetched URLs never become javascript: links
  const DIMS = ["plausibility", "novelty", "testability", "grounding"];

  const AGENTS = [
    { id: "generate", name: "Generator", does: "proposes hypotheses", glyph: "G", tone: "peel" },
    { id: "methodologist", name: "Methodologist", does: "critic: can it be tested?", glyph: "M", tone: "c0" },
    { id: "skeptic", name: "Skeptic", does: "critic: is it wrong?", glyph: "S", tone: "c1" },
    { id: "novelty", name: "Novelty critic", does: "critic: is it new?", glyph: "N", tone: "c2" },
    { id: "debate", name: "Judge", does: "runs pairwise debates", glyph: "J", tone: "ink" },
    { id: "evolve", name: "Evolver", does: "refines the winners", glyph: "E", tone: "leaf" },
    { id: "metareview", name: "Meta-reviewer", does: "finds what wins", glyph: "R", tone: "muted" },
    { id: "already_done", name: "Prior-art check", does: "is it published?", glyph: "P", tone: "muted" },
    { id: "killtest", name: "Kill-tester", does: "cheapest way to disprove", glyph: "K", tone: "rust" },
  ];
  const A = Object.fromEntries(AGENTS.map((a) => [a.id, a]));
  const PHASE = { literature: "Reading the literature", generate: "Generating", evolve: "Evolving the leaders", reflect: "Critics reviewing",
    tournament: "Tournament", metareview: "Meta-review", dedupe: "Checking for repeats", already_done: "Checking prior art", killtest: "Designing kill-tests", brief: "Writing the brief" };
  const VISIBLE = new Set(["step", "agent.start", "llm.call", "match", "proximity.duplicate", "veto.match", "kill.halt", "run.end",
    "say.paper", "say.hypothesis", "say.review", "say.judge", "say.metareview", "say.already_done", "say.killtest"]);

  // how long a step stays on screen at 1x before the next one (ms)
  const DWELL = { "say.hypothesis": 1700, "say.review": 2100, "say.judge": 2600, "say.metareview": 1800, "say.killtest": 1500,
    "say.already_done": 1300, "say.paper": 160, step: 450, "proximity.duplicate": 700, "veto.match": 900 };
  const PRE = { "llm.call": 1000, "agent.start": 160, step: 300, match: 220 };

  const agentOf = (e) => {
    if (e.kind === "agent.start" || e.kind === "llm.call") return e.role === "reflect" ? String(e.step || "").split(":")[1] : String(e.step || "").startsWith("dedupe") ? "debate" : e.role;
    if (e.kind === "say.review") return e.critic;
    if (e.kind === "say.hypothesis") return e.origin.startsWith("evolve") ? "evolve" : "generate";
    if (e.kind === "say.judge") return "debate";
    return { "say.metareview": "metareview", "say.already_done": "already_done", "say.killtest": "killtest" }[e.kind];
  };

  let events = [], vis = [], pos = 0, playing = false, following = false, speed = 1, timer = null, runStatus = "", built = new Map();
  let lastSay = -1;

  // ------------------------------------------------------------ model
  function model(upto) {
    const m = { items: [], agents: {}, papers: {}, order: [], phase: "", round: 0, working: {}, matchElo: {}, seq: 0,
      hyps: {}, hstat: {}, judged: {}, lastSay: null, lastStep: null, tokens: 0, calls: 0 };
    AGENTS.forEach((a) => (m.agents[a.id] = { state: "idle", calls: 0, tokens: 0, last: "" }));
    for (let i = 0; i < upto; i++) {
      const e = events[i], who = agentOf(e);
      m.seq = e.seq;
      const H = m.hyps;
      switch (e.kind) {
        case "hypothesis": m.hstat[e.hid] = e.status; break;
        case "step":
          m.lastStep = e;
          if (e.name === "round") { m.round = e.round; m.items.push({ key: "r" + e.round, type: "round", round: e.round }); }
          else if (PHASE[e.name] && e.name !== "round") {
            m.phase = e.name;
            m.items.push({ key: "p" + e.seq, type: "phase", name: e.name, ev: e });
          }
          break;
        case "agent.start":
          if (m.agents[who]) { m.agents[who].state = "working"; const w = m.working[e.step]; m.working[e.step] = { who, step: e.step, n: (w ? w.n : 0) + 1 }; }
          break;
        case "llm.call":
          if (m.working[e.step] && --m.working[e.step].n <= 0) delete m.working[e.step];
          m.calls++; m.tokens += (e.in_tokens || 0) + (e.out_tokens || 0);
          if (m.agents[who]) { m.agents[who].calls++; m.agents[who].tokens += (e.in_tokens || 0) + (e.out_tokens || 0); if (!Object.values(m.working).some((w) => w.who === who)) m.agents[who].state = "idle"; }
          break;
        case "say.paper": {
          m.papers[e.pid] = { ...e, cites: 0, hot: 0 };
          let rd = m.items.find((x) => x.key === "reading");
          if (!rd) { rd = { key: "reading", type: "reading", pids: [] }; m.items.push(rd); }
          rd.pids.push(e.pid);
          break;
        }
        case "say.hypothesis":
          for (const c of e.claims) if (c.paper && m.papers[c.paper.pid]) { m.papers[c.paper.pid].cites++; m.papers[c.paper.pid].hot = e.seq; }
          m.items.push({ key: "h" + e.hid, type: "hyp", ev: e });
          H[e.hid] = { hid: e.hid, title: e.title, origin: e.origin, elo: 1200, w: 0, l: 0, stamps: [], kt: null,
            status: m.hstat[e.hid] || "active", why: m.hstat[e.hid] === "ungrounded" ? "no premise survived" : "",
            cites: [...new Set(e.claims.filter((c) => c.paper).map((c) => c.paper.pid))] };
          break;
        case "say.review":
          m.items.push({ key: "v" + e.seq, type: "review", ev: e });
          for (const r of e.reviews) if (H[r.hid]) H[r.hid].stamps.push({ critic: e.critic, verdict: r.verdict });
          break;
        case "say.judge": {
          m.items.push({ key: "m" + e.mid, type: "judge", ev: e });
          const w = H[e.winner], l = H[e.winner === e.first ? e.second : e.first];
          if (w && l && !m.judged[e.mid]) { // same Elo update the pipeline applies; the match event below confirms it
            const d = 32 * (1 - 1 / (1 + 10 ** ((l.elo - w.elo) / 400)));
            w.elo += d; l.elo -= d; w.w++; l.l++; m.judged[e.mid] = true;
          }
          break;
        }
        case "match":
          m.matchElo[e.mid] = e;
          for (const [hid, v] of Object.entries(e.elo || {})) if (H[hid]) H[hid].elo = v;
          break;
        case "say.metareview": m.items.push({ key: "mr" + e.round, type: "meta", ev: e }); break;
        case "say.already_done":
          if (m.papers[e.pid]) { m.papers[e.pid].hot = e.seq; }
          if (H[e.hid] && e.verdict === "already_published" && e.quote_verified) { H[e.hid].status = "already_done"; H[e.hid].why = "already published"; }
          m.items.push({ key: "ad" + e.hid, type: "prior", ev: e }); break;
        case "say.killtest": m.items.push({ key: "kt" + e.hid, type: "kill", ev: e }); if (H[e.hid]) H[e.hid].kt = e; break;
        case "proximity.duplicate":
          if (H[e.hid]) { H[e.hid].status = "duplicate"; H[e.hid].why = "duplicate of " + e.of; }
          m.items.push({ key: "x" + e.seq, type: "sys", text: e.judged ? `${e.hid} set aside: the same idea as ${e.of}, reworded`
            : `${e.hid} set aside: near-duplicate of ${e.of} (similarity ${(+e.sim).toFixed(2)})` }); break;
        case "veto.match":
          if (H[e.hid]) { H[e.hid].status = "vetoed"; H[e.hid].why = "matches your veto"; }
          m.items.push({ key: "x" + e.seq, type: "sys", text: `${e.hid} struck: too close to your earlier veto "${e.veto}"` }); break;
        case "kill.halt": m.items.push({ key: "kh", type: "sys", bad: true, text: `Kill switch pulled by ${e.by}. Stopped in ${e.stop_latency_ms} ms.` }); break;
        case "run.end": m.items.push({ key: "end", type: "end", ev: e }); m.working = {}; AGENTS.forEach((a) => (m.agents[a.id].state = "idle")); break;
      }
      if (e.kind.startsWith("say.") && e.kind !== "say.paper") { m.lastSay = e; if (m.agents[who]) m.agents[who].lastSeq = e.seq; }
    }
    return m;
  }

  // ------------------------------------------------------------ pieces
  const clip = (t) => (String(t).length >= 400 ? String(t).replace(/\s+\S*$/, "") + "…" : t); // stored reviews are capped at 400 chars
  const authors = (p) => (p.authors || []).slice(0, 3).join(", ") + ((p.n_authors || 0) > 3 ? " et al." : "");
  const byline = (p) => (p.source === "reading-list" ? "Your reading list" : authors(p) + (p.year ? ", " + p.year : ""));
  const avatar = (id, cls = "") => { const a = A[id] || { glyph: "?", tone: "muted" }, pic = window.PeelAvatars && PeelAvatars.svg(id);
    return pic ? `<span class="av pic ${cls}" aria-hidden="true">${pic}</span>` : `<span class="av t-${a.tone} ${cls}" aria-hidden="true">${a.glyph}</span>`; };
  const who = (id, sub) => `<div class="who">${avatar(id)}<span><b>${esc((A[id] || {}).name || id)}</b>${sub ? `<small>${sub}</small>` : ""}</span></div>`;

  function paperCard(p, quote) {
    if (!p) return "";
    return `<a class="pcard" href="${href(p.url)}" target="_blank" rel="noopener" title="${esc(p.abstract || "")}">
      <b>${esc(p.title)}</b><span class="au">${esc(byline(p))}</span>${quote ? `<q>${esc(quote)}</q>` : ""}</a>`;
  }

  // debate transcripts come as "Advocate 1: ... Rebuttal of 1 by 2: ..." or "H1 advocate: ... H2 rebuts H1: ..."
  const TURN = /\b(H[12]\s+(?:advocate|rebuttal(?:\s+(?:of|to)\s+H[12])?|rebuts\s+H[12]|concession)|Advocate\s+(?:for\s+)?(?:H(?:ypothesis)?\s*)?[12]|(?:Rebuttal|Concession|Closing)(?:\s+(?:of|to)\s+(?:H(?:ypothesis)?\s*)?[12])?(?:\s+by\s+(?:H(?:ypothesis)?\s*)?[12])?)\s*:/gi;
  function turns(text) {
    const out = [], marks = [...String(text || "").matchAll(TURN)];
    if (!marks.length) return text ? [{ side: 0, label: "", text }] : [];
    marks.forEach((mk, i) => {
      const label = mk[1], body = text.slice(mk.index + mk[0].length, i + 1 < marks.length ? marks[i + 1].index : undefined).trim();
      const by = label.match(/by\s+(?:H(?:ypothesis)?\s*)?([12])/i), lead = label.match(/^H([12])|Advocate\s+(?:for\s+)?(?:H(?:ypothesis)?\s*)?([12])/i);
      let side = by ? +by[1] : lead ? +(lead[1] || lead[2]) : 0;
      if (!side) { const of = label.match(/(?:of|to)\s+(?:H(?:ypothesis)?\s*)?([12])/i); if (of) side = of[1] === "1" ? 2 : 1; }
      if (body) out.push({ side, label, text: body });
    });
    return out;
  }

  function render(item, m) {
    const e = item.ev;
    switch (item.type) {
      case "round": return `<div class="lv-round"><span>Round ${item.round}</span></div>`;
      case "phase": return `<div class="lv-phase">${esc(PHASE[item.name])}</div>`;
      case "reading": return `<div class="lv-card reading">${who("generate", `read ${item.pids.length} papers before proposing anything`)}
        <div class="shelf">${item.pids.map((pid) => paperCard(m.papers[pid])).join("")}</div></div>`;
      case "hyp": {
        const op = e.origin.split(":")[1] || "";
        const sub = e.origin.startsWith("evolve") ? `refined from ${e.parents.join(" and ")}` : "";
        const prem = e.claims.map((c) => c.status === "grounded"
          ? `<div class="lv-prem">${esc(c.text)}${paperCard(c.paper, c.quote)}</div>`
          : `<div class="lv-prem struck"><span>${esc(c.text)}</span><em>struck: ${esc(c.reason)}</em></div>`).join("");
        return `<div class="lv-card hyp">${who(agentOf(e), sub)}<p class="lv-hid">${e.hid}</p><h3>${esc(e.title)}</h3>
          <p class="lv-stmt">${esc(e.statement)}</p>${e.prediction ? `<p class="lv-pred"><b>Predicts</b> ${esc(e.prediction)}</p>` : ""}
          ${prem ? `<div class="lv-prems">${prem}</div>` : ""}</div>`;
      }
      case "review": {
        const rows = e.reviews.map((r) => `<div class="lv-rev"><div class="lv-rh"><span class="lv-hid">${r.hid}</span><span class="verdict ${r.verdict}">${r.verdict}</span>
          <span class="bars">${DIMS.map((d) => `<i title="${d}: ${r.scores[d]}/5"><s style="width:${r.scores[d] * 20}%"></s></i>`).join("")}</span></div>
          <p class="lv-t">${esc(r.title)}</p><p><b>Concern.</b> ${esc(clip(r.concern))}</p>${r.strength ? `<p class="dim"><b>Strength.</b> ${esc(clip(r.strength))}</p>` : ""}</div>`).join("");
        return `<div class="lv-card review c-${e.critic}">${who(e.critic)}<div class="lv-revs">${rows}</div></div>`;
      }
      case "judge": {
        const el = m.matchElo[e.mid], loser = e.winner === e.first ? e.second : e.first;
        const d = el && el.elo_before ? Math.round(el.elo[e.winner] - el.elo_before[e.winner]) : null;
        const tt = turns(e.debate);
        const side = (n) => (n === 1 ? e.first : n === 2 ? e.second : "");
        const named = (t) => esc(t).replace(/\b(?:H|Hypothesis\s?)([12])\b/g, (_, n) => `<b>${side(+n)}</b>`);
        const act = (l) => (/rebut/i.test(l) ? "rebuts" : /concession/i.test(l) ? "concedes" : /closing/i.test(l) ? "closes" : "opens");
        const conv = tt.map((t, i) => `<div class="turn s${t.side}" style="--i:${i}"><span class="tl">${esc(side(t.side) || "")}${t.label ? " " + act(t.label) : ""}</span>${named(t.text)}</div>`).join("");
        return `<div class="lv-card judge">${who("debate")}
          <div class="lv-vs"><div class="${e.winner === e.first ? "won" : ""}"><span class="lv-hid">${e.first}</span>${esc(e.titles[e.first])}</div><span class="vsx">vs</span>
          <div class="${e.winner === e.second ? "won" : ""}"><span class="lv-hid">${e.second}</span>${esc(e.titles[e.second])}</div></div>
          ${conv ? `<div class="conv">${conv}</div>` : ""}
          <div class="ruling" style="--i:${tt.length}"><b>${e.winner} wins</b>${e.decisive ? ` on ${esc(e.decisive.toLowerCase())}` : ""}${d != null ? `<span class="delta">+${d} Elo</span>` : ""}
          <p>${named(e.rationale)}</p></div></div>`;
      }
      case "meta": return `<div class="lv-card meta">${who("metareview", "advice for the next round")}
        <div class="cols"><div><h4>Winning patterns</h4><ul>${e.winning_patterns.map((x) => `<li>${esc(x)}</li>`).join("")}</ul></div>
        <div><h4>Recurring flaws</h4><ul>${e.recurring_flaws.map((x) => `<li>${esc(x)}</li>`).join("")}</ul></div></div></div>`;
      case "prior": return `<div class="lv-card prior">${who("already_done")}
        <p><span class="lv-hid">${e.hid}</span> ${esc(e.title)}: <b class="pv ${e.verdict}">${esc(e.verdict.replace("_", " "))}</b></p>
        ${paperCard(m.papers[e.pid] || { pid: e.pid, title: e.paper }, e.quote_verified ? e.quote : "")}<p class="dim">${esc(e.explanation)}</p></div>`;
      case "kill": return `<div class="lv-card ktest">${who("killtest", "the cheapest way to disprove it")}
        <p><span class="lv-hid">${e.hid}</span> ${esc(e.title)}</p><p class="cost">About ${e.time_hours} hours to run</p>
        <p>${esc(e.experiment)}</p><p><b>Dies if</b> ${esc(e.falsified_if)}</p></div>`;
      case "sys": return `<div class="lv-sys ${item.bad ? "bad" : ""}">${esc(item.text)}</div>`;
      case "end": return `<div class="lv-round end"><span>Night ${esc(e.status)}${e.cost ? `, ${(e.cost.input_tokens + e.cost.output_tokens).toLocaleString()} tokens` : ""}</span></div>`;
    }
    return "";
  }
  const version = (item, m) => item.type === "judge" ? (m.matchElo[item.ev.mid] ? 2 : 1) : item.type === "reading" ? item.pids.length : 1;

  // ------------------------------------------------------------ paint
  function paint(animate) {
    const upto = pos ? vis[pos - 1] + 1 : 0, m = model(upto), feed = $("#lv-feed");
    const nearBottom = feed.scrollHeight - feed.scrollTop - feed.clientHeight < 140;
    const keep = new Set();
    let prev = null, newest = null;
    for (const it of m.items) {
      const k = it.key, v = version(it, m);
      keep.add(k);
      let node = built.get(k);
      if (!node || node.dataset.v != v) {
        const fresh = document.createElement("div");
        fresh.className = "lv-item" + (animate && (!node || it.type === "judge") ? " enter" : "");
        fresh.dataset.k = k; fresh.dataset.v = v; fresh.innerHTML = render(it, m);
        if (node && it.type === "judge") fresh.classList.remove("enter");
        if (node) node.replaceWith(fresh); else feed.insertBefore(fresh, prev ? prev.nextSibling : $("#lv-now"));
        node = fresh; built.set(k, node);
        if (animate) newest = fresh;
      }
      prev = node;
    }
    for (const [k, n] of built) if (!keep.has(k)) { n.remove(); built.delete(k); }

    // agents still thinking: show them at the foot of the feed
    const byWho = {};
    for (const x of Object.values(m.working)) for (let i = 0; i < x.n; i++) (byWho[x.who] = byWho[x.who] || []).push(x);
    const w = Object.values(byWho).map((xs) => xs.length === 1 ? xs[0] : { who: xs[0].who, step: xs[0].step, many: xs.length });
    const nowHtml = w.map((x) => `<div class="lv-typing">${avatar(x.who)}<span><b>${esc((A[x.who] || {}).name || x.who)}</b> ${esc(thinking(x))}</span><i></i><i></i><i></i></div>`).join("");
    if ($("#lv-now").dataset.h !== nowHtml) { $("#lv-now").innerHTML = nowHtml; $("#lv-now").dataset.h = nowHtml; } // don't restart the animation every frame

    // the bench
    const speaking = pos ? agentOf(events[vis[pos - 1]]) : null;
    $("#lv-bench").innerHTML = AGENTS.map((a) => {
      const s = m.agents[a.id];
      return `<li class="${s.state} ${speaking === a.id && events[vis[pos - 1]].kind.startsWith("say.") ? "speaking" : ""}">${avatar(a.id)}
        <span><b>${a.name}</b>${s.state === "working" ? "<small>working</small>" : ""}</span></li>`;
    }).join("");

    // the desk: most recently cited papers float to the top
    const desk = $("#lv-desk"), before = new Map([...desk.children].map((c) => [c.dataset.pid, c.getBoundingClientRect().top]));
    const papers = Object.values(m.papers).sort((a, b) => b.hot - a.hot || b.cites - a.cites || a.pid.localeCompare(b.pid)).slice(0, 7);
    desk.innerHTML = papers.map((p) => `<div class="dk ${p.hot && p.hot === lastHot(m) ? "hot" : ""}" data-pid="${esc(p.pid)}">${paperCard(p)}${p.cites ? `<span class="cites">cited ${p.cites === 1 ? "once" : p.cites + " times"}</span>` : ""}</div>`).join("")
      || `<p class="empty">No papers yet.</p>`;
    if (animate) [...desk.children].forEach((c) => {
      const t0 = before.get(c.dataset.pid); if (t0 == null) return;
      const dy = t0 - c.getBoundingClientRect().top; if (!dy) return;
      c.animate([{ transform: `translateY(${dy}px)` }, { transform: "none" }], { duration: 420 / Math.sqrt(speed), easing: "cubic-bezier(.2,.7,.2,1)" });
    });

    // the card table, and what the agent on focus is saying
    const cur = upto ? events[upto - 1] : null;
    window.PeelTable?.paint(m, cur, animate, events);
    const focus = m.lastSay && (!m.lastStep || m.lastSay.seq > m.lastStep.seq) ? m.lastSay : null;
    const fItem = focus ? m.items.find((it) => it.ev === focus) : null;
    const sp = $("#lv-speech"), sk = fItem ? fItem.key + ":" + version(fItem, m) : cur && cur.kind === "step" ? "step:" + cur.seq : "";
    if (sp.dataset.k !== sk) {
      sp.dataset.k = sk;
      const busy = Object.values(m.working)[0];
      sp.innerHTML = fItem ? `<div class="lv-item ${animate ? "enter" : ""}">${render(fItem, m)}</div>`
        : `<p class="lv-quiet">${esc(PHASE[m.phase] || "Waiting for the night to start")}${busy ? ` · ${esc((A[busy.who] || {}).name)} ${esc(thinking(busy))}` : ""}</p>`;
      sp.scrollTop = 0;
    }

    // table sounds play while a finished night replays, never while following a live one
    window.PeelSound?.replaying(playing && runStatus !== "running");

    // the meter follows the playhead
    if ($("#tab-live").classList.contains("on") && events.length) window.PeelMeter?.({ tokens: m.tokens, calls: m.calls, roll: animate ? 420 / Math.sqrt(speed) : 0 });

    // transport
    const n = vis.length;
    $("#lv-scrub").max = n; $("#lv-scrub").value = pos;
    $("#lv-where").textContent = (m.round ? `Round ${m.round}, ` : "") + (PHASE[m.phase] || "Waiting to start");
    $("#lv-play").textContent = playing ? "Pause" : pos >= n && n ? "Replay" : "Play";
    $("#lv-play").setAttribute("aria-pressed", playing);
    const chip = $("#lv-mode");
    chip.textContent = "live"; chip.hidden = !(runStatus === "running" && following);
    chip.className = "chip " + (runStatus === "running" && following ? "running" : playing ? "playing" : "");
    if (newest) {
      // bring the newest card into view; a tall card is shown from its top so you can read it
      const top = newest.offsetTop - 12;
      feed.scrollTo({ top: newest.offsetHeight > feed.clientHeight * 0.8 ? top : feed.scrollHeight, behavior: speed > 8 ? "auto" : "smooth" });
    } else if ((playing || following) && nearBottom) feed.scrollTop = feed.scrollHeight;
  }
  const lastHot = (m) => Math.max(0, ...Object.values(m.papers).map((p) => p.hot));
  function thinking(x) {
    const s = String(x.step);
    if (x.many) return s.startsWith("match") ? `is judging ${x.many} matches in parallel` : s.startsWith("generate") ? `is drafting ${x.many} batches in parallel` : `has ${x.many} calls in flight`;
    if (s.startsWith("reflect")) return "is reviewing the new hypotheses";
    if (s.startsWith("match")) return `is judging match ${s.split(":")[1]}`;
    if (s.startsWith("evolve")) return `is trying to ${s.split(":")[1]} a leader`;
    if (s.startsWith("killtest")) return `is designing a kill-test for ${s.split(":")[1]}`;
    if (s.startsWith("dedupe")) return `is checking whether ${s.split(":")[1]} repeats an earlier idea`;
    if (s.startsWith("already_done")) return `is checking ${s.split(":")[1]} against the literature`;
    if (s.startsWith("metareview")) return "is reading every review and debate";
    if (s.startsWith("generate")) return "is drafting hypotheses";
    return "is working";
  }

  // ------------------------------------------------------------ playback
  function delay() {
    const next = events[vis[pos]], prev = pos ? events[vis[pos - 1]] : null;
    let ms = (PRE[next.kind] || 90) + (prev ? DWELL[prev.kind] || 0 : 0);
    if (prev && prev.kind === "say.judge") ms += turns(prev.debate).length * 450;
    // following a running night: if the agents are ahead of the screen, catch up instead of falling further behind
    const lag = vis.length - pos;
    if (following && runStatus === "running" && lag > 6) ms /= lag / 3;
    return ms / speed;
  }
  function tick() {
    clearTimeout(timer); timer = null;
    if (!playing) return;
    if (pos >= vis.length) { playing = runStatus === "running"; following = runStatus === "running"; paint(false); return; }
    timer = setTimeout(() => { pos++; paint(true); tick(); }, delay());
  }
  function play() { if (pos >= vis.length && runStatus !== "running") { pos = 0; built.forEach((n) => n.remove()); built.clear(); } playing = true; paint(false); tick(); }
  function pause() { playing = false; following = false; clearTimeout(timer); paint(false); }
  function seek(p, animate = false) { pos = Math.max(0, Math.min(vis.length, p)); following = runStatus === "running" && pos === vis.length; paint(animate); }
  const isSay = (i) => events[vis[i]].kind.startsWith("say.") && events[vis[i]].kind !== "say.paper";
  function stepBy(dir) {
    pause();
    let p = pos + dir;
    while (p > 0 && p < vis.length && !isSay(p - 1)) p += dir; // land on something an agent said
    seek(p, dir > 0);
  }
  function setSpeed(s) {
    speed = s;
    document.documentElement.style.setProperty("--lv-spd", String(1 / Math.sqrt(s)));
    document.querySelectorAll("#lv-speed button").forEach((b) => b.setAttribute("aria-pressed", +b.dataset.s === s));
    if (playing) tick();
    paint(false);
  }

  $("#lv-play").addEventListener("click", () => (playing ? pause() : play()));
  $("#lv-back").addEventListener("click", () => stepBy(-1));
  $("#lv-fwd").addEventListener("click", () => stepBy(1));
  $("#lv-start").addEventListener("click", () => { pause(); seek(0); });
  $("#lv-end").addEventListener("click", () => { pause(); seek(vis.length); following = runStatus === "running"; paint(false); });
  $("#lv-scrub").addEventListener("input", (e) => { const v = +e.target.value; pause(); seek(v); }); // read before pause() repaints the slider
  document.querySelectorAll("#lv-speed button").forEach((b) => b.addEventListener("click", () => setSpeed(+b.dataset.s)));
  document.addEventListener("keydown", (e) => {
    if (!$("#tab-live").classList.contains("on") || /input|textarea|select/i.test(e.target.tagName) || $("#veto-dlg").open) return;
    if (e.key === " ") { e.preventDefault(); playing ? pause() : play(); }
    else if (e.key === "ArrowRight") { e.preventDefault(); stepBy(1); }
    else if (e.key === "ArrowLeft") { e.preventDefault(); stepBy(-1); }
  });

  // ------------------------------------------------------------ feed from app.js
  let pending = false;
  window.PeelLive = {
    meter() { paint(false); },
    reset(status) {
      events = []; vis = []; pos = 0;   // clear first: pause() repaints, and must not redraw the old night's cards
      pause(); window.PeelTable?.reset();
      runStatus = status || ""; following = runStatus === "running";
      built.forEach((n) => n.remove()); built.clear(); paint(false);
    },
    status(s) { const was = runStatus; runStatus = s; if (was === "running" && s !== "running") following = false; },
    push(ev) {
      events.push(ev);
      if (VISIBLE.has(ev.kind)) vis.push(events.length - 1);
      if (pending) return;
      pending = true;
      requestAnimationFrame(() => {
        pending = false;
        if (runStatus === "running") { if (following) { playing = true; if (!timer) tick(); } else paint(false); }
        else if (!playing) { pos = vis.length; paint(false); } // a finished night loads fully; press Replay to watch it
      });
    },
  };
  document.querySelectorAll(".lv-views button").forEach((b) => b.addEventListener("click", () => {
    document.querySelectorAll(".lv-views button").forEach((x) => x.setAttribute("aria-selected", x === b));
    $("#lv-tableview").hidden = b.dataset.v !== "table";
    $("#lv-transcript").hidden = b.dataset.v !== "transcript";
    try { localStorage.setItem("peel.lvview", b.dataset.v); } catch (e) {}
    paint(false);
  }));
  try { const v = localStorage.getItem("peel.lvview"); if (v) document.querySelector(`.lv-views button[data-v="${v}"]`)?.click(); } catch (e) {}
  setSpeed(1);
})();
