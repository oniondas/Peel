/* Peel UI: reads state.json and the JSONL trace (live over SSE). No framework. */
(() => {
  const $ = (s, el = document) => el.querySelector(s);
  const esc = (t) => String(t ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const CRITICS = ["methodologist", "skeptic", "novelty"];
  const DIMS = ["plausibility", "novelty", "testability", "grounding"];
  let state = null, runId = "latest", selected = null, es = null, refreshT = null;
  const events = [];

  // ------------------------------------------------------------ tabs
  document.querySelectorAll(".tabs button").forEach((b) =>
    b.addEventListener("click", () => {
      document.querySelectorAll(".tabs button").forEach((x) => x.setAttribute("aria-selected", x === b));
      document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("on", t.id === "tab-" + b.dataset.tab));
      try { localStorage.setItem("peel.tab", b.dataset.tab); } catch (e) {}
      if (b.dataset.tab === "live") window.PeelLive?.meter(); else if (state) renderMeter();
    })
  );
  try { const t = localStorage.getItem("peel.tab"); if (t) document.querySelector(`.tabs button[data-tab="${t}"]`)?.click(); } catch (e) {}
  const hashTab = location.hash.slice(1);
  if (hashTab) document.querySelector(`.tabs button[data-tab="${hashTab}"]`)?.click();

  // ------------------------------------------------------------ data
  async function j(url, opts) { const r = await fetch(url, opts); if (!r.ok) throw new Error(r.status); return r.json(); }

  async function loadRuns() {
    const runs = await j("/api/runs");
    const sel = $("#run");
    sel.innerHTML = runs.map((r) => `<option value="${esc(r.id)}">${esc(r.id)} · ${esc(r.status)}</option>`).join("") || "<option>no runs yet</option>";
    if (runs.length) { runId = runs[0].id; sel.value = runId; }
    sel.onchange = () => { runId = sel.value; selected = null; events.length = 0; load(); };
  }

  let loadSeq = 0;
  async function load() {
    const my = ++loadSeq;   // a slower, older load must not connect after a newer one
    let st;
    try { st = await j(`/api/run/${encodeURIComponent(runId)}`); } catch (e) { return; }
    if (my !== loadSeq) return;
    state = st;
    render();
    loadBrief();
    connect();
  }

  function connect() {
    if (es) es.close();
    events.length = 0;
    window.PeelLive?.reset(state && state.status);
    es = new EventSource(`/api/run/${encodeURIComponent(runId)}/events`);
    es.onmessage = (m) => {
      const ev = JSON.parse(m.data); events.push(ev); renderTrace(); window.PeelLive?.push(ev);
      if (state && state.status === "running") { clearTimeout(refreshT); refreshT = setTimeout(async () => { state = await j(`/api/run/${encodeURIComponent(runId)}`); render(); }, 400); }
    };
    es.addEventListener("end", async () => { es.close(); state = await j(`/api/run/${encodeURIComponent(runId)}`); render(); loadBrief(); });
  }

  async function status() {
    try {
      const s = await j("/api/status"), L = s.lease, el = $("#lease");
      const h = Math.floor(L.remaining_s / 3600), m = Math.floor((L.remaining_s % 3600) / 60);
      el.className = "lease" + (L.valid ? "" : " bad"); el.hidden = !L.valid && L.reason.startsWith("no lease");
      el.innerHTML = L.valid ? `lease<b>${h}h ${String(m).padStart(2, "0")}m</b>` : `lease<b>${L.reason.startsWith("no lease") ? "none" : "expired"}</b>`;
      el.title = L.valid ? "Dead-man lease: unattended runs continue until this runs out" : L.reason;
      $("#kill").disabled = !!s.kill;
      $("#kill").textContent = s.kill ? "Killed" : "Kill";
    } catch (e) {}
  }

  // ------------------------------------------------------------ render
  const byId = () => Object.fromEntries(state.hypotheses.map((h) => [h.hid, h]));

  function render() {
    const H = byId();
    window.PeelLive?.status(state.status);
    $("#goal").textContent = state.goal;
    const st = $("#status"); st.textContent = state.status.replace("_", " "); st.className = "chip " + state.status;
    const papers = state.papers.length, n = state.hypotheses.length, m = state.matches.length;
    $("#summary").textContent = `${n} hypotheses from ${papers} papers, ranked over ${m} debates.`;
    renderMeter();
    renderBoard(H);
    renderMatches(H);
    renderSplit(H);
    renderSafety();
    if (selected && H[selected]) renderDetail(H[selected]);
    else if (state.leaderboard.length) renderDetail(H[state.leaderboard[0]]);
  }

  // The meter counts tokens. `live` is the Live floor's playhead ({tokens, calls, roll}); without it, the night's total.
  // The bar stays the share of the nightly cap that is used.
  let meterRaf = 0;
  function renderMeter(live) {
    if (!state) return;
    const c = state.cost, pct = Math.min(100, (c.metered_inr / c.cap_inr) * 100);
    const tok = live ? live.tokens : c.input_tokens + c.output_tokens, calls = live ? live.calls : c.calls;
    const el = $("#meter-val"), from = +el.dataset.v || 0;
    cancelAnimationFrame(meterRaf);
    if (live && live.roll && tok > from) {                       // roll the digits up while agents work
      const t0 = performance.now(), ms = live.roll;
      const step = (now) => { const k = Math.min(1, Math.max(0, (now - t0) / ms)), v = Math.round(from + (tok - from) * (1 - (1 - k) ** 3));
        el.textContent = v.toLocaleString(); el.dataset.v = v; if (k < 1) meterRaf = requestAnimationFrame(step); };
      meterRaf = requestAnimationFrame(step);
      el.classList.remove("tick"); void el.offsetWidth; el.classList.add("tick");
    } else { el.textContent = tok.toLocaleString(); el.dataset.v = tok; }
    $("#meter-cap").textContent = `tokens · ${calls} call${calls === 1 ? "" : "s"}`;
    const f = $("#meter-fill"); f.style.width = Math.max(pct, 0.8) + "%"; f.classList.toggle("warn", pct > 70);
    $("#meter").title = `${c.input_tokens.toLocaleString()} tokens in, ${c.output_tokens.toLocaleString()} out over ${c.calls} calls. The bar is the share of tonight's cap used: ${pct.toFixed(0)}%.`;
  }
  window.PeelMeter = renderMeter;

  function spark(h, lo, hi) {
    const pts = [[0, 1200], ...h.elo_history.map((p) => [p[0], p[1]])];
    const W = 96, Hh = 26, maxX = Math.max(1, state.matches.length);
    const x = (v) => 2 + (v / maxX) * (W - 4), y = (v) => Hh - 3 - ((v - lo) / Math.max(1, hi - lo)) * (Hh - 6);
    const d = pts.map((p, i) => (i ? "L" : "M") + x(p[0]).toFixed(1) + " " + y(p[1]).toFixed(1)).join(" ");
    const up = h.elo >= 1200, last = pts[pts.length - 1];
    return `<svg class="spark" width="${W}" height="${Hh}" viewBox="0 0 ${W} ${Hh}" aria-hidden="true">
      <line x1="2" x2="${W - 2}" y1="${y(1200)}" y2="${y(1200)}" stroke="var(--line)" stroke-dasharray="2 3"/>
      <path d="${d}" fill="none" stroke="${h.status === "active" ? (up ? "var(--peel)" : "var(--muted)") : "var(--faint)"}" stroke-width="1.8" stroke-linejoin="round"/>
      <circle cx="${x(last[0])}" cy="${y(last[1])}" r="2.6" fill="${h.status === "active" ? (up ? "var(--peel)" : "var(--muted)") : "var(--faint)"}"/></svg>`;
  }

  function renderBoard(H) {
    const lb = state.leaderboard.map((id) => H[id]);
    const dead = state.hypotheses.filter((h) => h.status !== "active").sort((a, b) => b.elo - a.elo);
    const all = [...lb, ...dead];
    const elos = state.hypotheses.flatMap((h) => [1200, ...h.elo_history.map((p) => p[1])]);
    const lo = Math.min(...elos), hi = Math.max(...elos);
    const deadWhy = { duplicate: "duplicate", vetoed: "vetoed", ungrounded: "ungrounded", already_done: "already published", retired: "retired" };
    $("#lb tbody").innerHTML = all.map((h, i) => {
      const active = h.status === "active", rank = active ? i + 1 : "–";
      const evo = h.origin.startsWith("evolve") ? `<span class="tag evo">${esc(h.origin.split(":")[1])}</span>` : "";
      const why = active ? "" : `<span class="why">${esc(h.killed_by || deadWhy[h.status] || h.status)}</span>`;
      return `<tr data-hid="${h.hid}" class="${active ? "" : "dead"} ${active && i < 3 ? "top3" : ""} ${selected === h.hid ? "sel" : ""}">
        <td class="rank">${rank}</td>
        <td><span class="t"><span class="hid">${h.hid}</span>${esc(h.title)}</span>${evo}${why}</td>
        <td class="num elo">${Math.round(h.elo)}</td><td class="spk">${spark(h, lo, hi)}</td>
        <td class="num">${h.wins}–${h.losses}</td></tr>`;
    }).join("");
    document.querySelectorAll("#lb tbody tr").forEach((tr) => tr.addEventListener("click", () => { selected = tr.dataset.hid; render(); }));
  }

  function renderDetail(h) {
    if (!h) return;
    const P = Object.fromEntries(state.papers.map((p) => [p.pid, p]));
    const prem = h.claims.map((c) => {
      if (c.status === "grounded") {
        const p = P[c.pid] || {};
        return `<div class="prem"><span>${esc(c.text)}</span><q>${esc(c.quote)}</q><a href="${/^https:\/\//i.test(String(p.url || "")) ? esc(p.url) : "#"}" target="_blank" rel="noopener" title="${esc(c.sid)}">${esc(p.title || "source")}</a></div>`;
      }
      return `<div class="prem struck"><span>${esc(c.text)}</span><em>struck: ${esc(c.reason)}</em></div>`;
    }).join("") || "<p class='empty'>No premises.</p>";
    const revs = h.reviews.map((r) => `<div class="rev"><b>${esc(r.critic)}</b><span><span class="verdict ${r.verdict}">${r.verdict}</span> ${esc(r.concern)}</span></div>`).join("") || "<p class='empty'>Not reviewed.</p>";
    const kt = h.killtest ? `<h4>Kill-test</h4><div class="kt"><span class="cost">≈${h.killtest.time_hours} h to run</span><br>${esc(h.killtest.experiment)}<br><b>Dies if:</b> ${esc(h.killtest.falsified_if)}</div>` : "";
    const ad = h.already_done ? `<h4>Already done?</h4><p>${esc(h.already_done.verdict.replace("_", " "))} · closest ${esc(h.already_done.pid)} (sim ${h.already_done.similarity.toFixed(2)})${h.already_done.quote_verified ? `<br><q>${esc(h.already_done.quote)}</q>` : ""}</p>` : "";
    $("#detail").innerHTML = `<p class="sub">${h.hid}${h.parents.length ? ", refined from " + h.parents.join(" and ") : ""}</p>
      <h3>${esc(h.title)}</h3><p class="stmt">${esc(h.statement)}</p>
      ${h.prediction ? `<p><b>Prediction.</b> ${esc(h.prediction)}</p>` : ""}
      <h4>Premises</h4>${prem}<h4>Critics</h4>${revs}${kt}${ad}
      ${h.status === "active" ? `<button class="veto-btn" data-hid="${h.hid}">Strike this hypothesis</button>` : `<p class="why" style="color:var(--rust)">${esc(h.killed_by)}</p>`}`;
    $(".veto-btn", $("#detail"))?.addEventListener("click", () => openVeto(h));
  }

  function renderMatches(H) {
    $("#matches").innerHTML = state.matches.map((m) => {
      const loser = m.winner === m.a ? m.b : m.a;
      return `<li><span><span class="w">${m.winner}</span> beat <span class="l">${loser}</span>
        <span class="dec">${esc(m.decisive || "")}</span></span></li>`;
    }).join("");
  }

  function renderSplit(H) {
    const rows = state.disagreement;
    if (!rows.length) { $("#split").innerHTML = "<p class='empty'>No reviews yet.</p>"; return; }
    let html = `<div class="split-grid"><div class="hd">Hypothesis</div>${DIMS.map((d) => `<div class="hd">${d[0].toUpperCase() + d.slice(1)}</div>`).join("")}<div class="hd vcol">Verdicts</div>`;
    for (const r of rows) {
      html += `<div class="ttl"><span>${esc(r.title)}</span></div>`;
      for (const d of DIMS) {
        const v = r.dims[d];
        const dots = CRITICS.map((c, i) => v.scores[c] == null ? "" : `<i class="c${i}" style="left:calc(8px + ${(v.scores[c] - 1) / 4} * (100% - 16px));top:calc(50% + ${(i - 1) * 7}px)" title="${c}: ${v.scores[c]}"></i>`).join("");
        html += `<div><div class="scale ${v.split ? "split" : ""}" title="spread ${v.spread}">${dots}</div></div>`;
      }
      html += `<div class="vs vcol">${CRITICS.map((c) => r.verdicts[c] ? `<span class="verdict ${r.verdicts[c]}" title="${c}">${r.verdicts[c]}</span>` : "").join(" ")}</div>`;
    }
    $("#split").innerHTML = html + "</div>";
  }

  function renderSafety() {
    const s = state.safety;
    $("#stripped").innerHTML = s.stripped.length ? s.stripped.map((x) => `<div class="strip"><span class="r">${esc(x.reason.replace(/^pdf-/, "").replace(/-/g, " "))}</span><span class="o">${esc(x.origin.replace(/^file:/, ""))}</span><pre>${esc(x.payload)}</pre></div>`).join("") : "<p class='okline'>Nothing hidden found in this night's sources.</p>";
    $("#taint").innerHTML = s.taint_blocked.length ? s.taint_blocked.map((x) => `<div class="strip"><span class="r">${esc(x.sink)}</span><span class="o">${esc(x.reason)}</span><pre>${esc(x.preview)}</pre></div>`).join("") : "<p class='okline'>No fetched text tried to become a URL, path, command or message.</p>";
    $("#halt").innerHTML = s.halt ? `<p>Stopped by <b>${esc(s.halt.by)}</b>: ${esc(s.halt.reason)}</p><p class="bigms">${s.halt.stop_latency_ms} ms</p><p class="hint">from pressing Kill to every call stopped</p>` : "<p class='okline'>Not pulled this run.</p>";
  }

  function renderTrace() {
    const fmt = (e) => { const { seq, t, run, kind, ...rest } = e; return Object.entries(rest).map(([k, v]) => `${k}=${typeof v === "object" ? JSON.stringify(v) : v}`).join("  ").slice(0, 260); };
    $("#trace").innerHTML = events.slice(-400).map((e) => `<li><span class="s">${e.seq}</span><span class="k ${e.kind.startsWith("safety") || e.kind.startsWith("kill") ? "safety" : ""}">${esc(e.kind)}</span><span class="d">${esc(fmt(e))}</span></li>`).join("");
  }

  // tiny markdown: headings, lists, bold, italic, strike
  function md(src) {
    const inline = (t) => esc(t).replace(/~~(.+?)~~/g, "<del>$1</del>").replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/\*(.+?)\*/g, "<i>$1</i>").replace(/`(.+?)`/g, "<code>$1</code>");
    let out = "", inList = false;
    for (const line of src.split("\n")) {
      const m = line.match(/^(#{1,3}) (.*)/);
      if (/^- /.test(line)) { if (!inList) { out += "<ul>"; inList = true; } out += `<li>${inline(line.slice(2))}</li>`; continue; }
      if (inList) { out += "</ul>"; inList = false; }
      if (m) out += `<h${m[1].length}>${inline(m[2])}</h${m[1].length}>`;
      else if (line.trim()) out += `<p>${inline(line)}</p>`;
    }
    return out + (inList ? "</ul>" : "");
  }
  async function loadBrief() {
    const r = await fetch(`/api/run/${encodeURIComponent(runId)}/brief`);
    const t = await r.text();
    $("#brief").innerHTML = t ? md(t) : "<p class='empty'>The brief is written when the night ends.</p>";
  }

  // ------------------------------------------------------------ actions
  $("#kill").addEventListener("click", async () => {
    $("#kill").disabled = true;
    await j("/api/kill", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
    status();
  });
  function openVeto(h) {
    const dlg = $("#veto-dlg");
    $("#veto-hid").textContent = `${h.hid}: ${h.title}`;
    $("#veto-reason").value = "";
    dlg.showModal();
    dlg.onclose = async () => {
      if (dlg.returnValue !== "ok" || !$("#veto-reason").value.trim()) return;
      await j("/api/veto", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ run: runId, hid: h.hid, reason: $("#veto-reason").value }) });
      const b = $(".veto-btn"); if (b) { b.textContent = "Struck. The next night will learn from it."; b.disabled = true; }
    };
  }

  // ------------------------------------------------------------ theme: follows the system until you pick one
  const SUN = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></svg>';
  const MOON = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5z"/></svg>';
  const isDark = () => document.documentElement.dataset.theme === "dark" || (!document.documentElement.dataset.theme && matchMedia("(prefers-color-scheme: dark)").matches);
  const paintTheme = () => { const d = isDark(); $("#theme").innerHTML = d ? SUN : MOON; $("#theme").setAttribute("aria-label", d ? "Switch to light mode" : "Switch to dark mode"); };
  $("#theme").addEventListener("click", () => {
    const next = isDark() ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    try { localStorage.setItem("peel.theme", next); } catch (e) {}
    paintTheme(); if (state) render();
  });
  matchMedia("(prefers-color-scheme: dark)").addEventListener?.("change", paintTheme);
  paintTheme();

  // The hosted site starts nights in the browser and asks for the new run to be shown.
  window.PeelApp = { reload: () => { selected = null; events.length = 0; return loadRuns().then(load); } };
  loadRuns().then(load);
  status();
  setInterval(status, 5000);
})();
