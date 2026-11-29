// Records docs/walkthrough.mp4 (+ .gif): a user's-eye tour of one Peel night.
// Real pipeline, real UI: a paced replay of cassettes/demo.jsonl runs in a scratch
// directory while a headless browser drives `onion serve`.
//   node scripts/walkthrough/record.mjs        (needs: pip install -e ., playwright, ffmpeg)
import { createRequire } from "node:module";
import { spawn, execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const { chromium } = createRequire(import.meta.url)("playwright");
const HERE = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.resolve(HERE, "../..");
const OUT = path.join(REPO, "docs");
const W = fs.mkdtempSync(path.join(os.tmpdir(), "peel-walk-"));
fs.cpSync(path.join(REPO, "cassettes"), path.join(W, "cassettes"), { recursive: true });
const PORT = 8391, URL = `http://127.0.0.1:${PORT}/`;
const VW = 1440, VH = 900;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const PY = process.env.PYTHON || "python";

const procs = [];
function run(args, opts = {}) {
  const p = spawn(PY, args, { cwd: W, stdio: ["ignore", "pipe", "pipe"], ...opts });
  let out = ""; p.stdout.on("data", (d) => (out += d)); p.stderr.on("data", (d) => (out += d));
  p.done = new Promise((r) => p.on("exit", (code) => r({ code, out })));
  p.on("exit", (code) => { if (code) console.error("exit", code, args.join(" "), out.slice(-800)); });
  procs.push(p); return p;
}
const night = (pace) => run([path.join(HERE, "paced_replay.py"), "--root", W, "--pace", String(pace)]);
const runsDir = () => fs.readdirSync(path.join(W, "runs")).sort();

// ------------------------------------------------------------------ overlay (caption + cursor)
const OVERLAY = `
(() => {
  const css = \`
  #wt-cap { position: fixed; left: 50%; bottom: 34px; transform: translateX(-50%); z-index: 2147483647;
    max-width: 1040px; padding: 14px 24px; border-radius: 12px; background: rgba(29,27,23,.92); color: #f5f1e8;
    font: 500 21px/1.4 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; text-align: center;
    box-shadow: 0 6px 24px rgba(0,0,0,.18); transition: opacity .35s; pointer-events: none; }
  #wt-cap b { color: #f0915f; font-weight: 650; }
  #wt-cap small { display: block; font-size: 15px; color: #cfc6b4; margin-top: 3px; font-weight: 400; }
  #wt-cap.off { opacity: 0; }
  #wt-cur { position: fixed; left: 0; top: 0; width: 22px; height: 22px; z-index: 2147483647; pointer-events: none;
    transition: transform .65s cubic-bezier(.3,.7,.3,1); transform: translate(${VW / 2}px, ${VH / 2}px); }
  #wt-cur i { position: absolute; left: -9px; top: -9px; width: 40px; height: 40px; border-radius: 50%;
    background: rgba(217,83,30,.35); transform: scale(0); opacity: 0; }
  #wt-cur.click i { animation: wtc .45s ease-out; }
  @keyframes wtc { from { transform: scale(.2); opacity: 1; } to { transform: scale(1.3); opacity: 0; } }\`;
  function mount() {
    if (document.getElementById("wt-cap")) return;
    const s = document.createElement("style"); s.textContent = css; document.head.appendChild(s);
    const c = document.createElement("div"); c.id = "wt-cap"; c.className = "off"; document.body.appendChild(c);
    const k = document.createElement("div"); k.id = "wt-cur";
    k.innerHTML = '<i></i><svg width="22" height="22" viewBox="0 0 22 22"><path d="M3 2 L3 18 L7.5 13.8 L10.6 20.5 L13.3 19.3 L10.3 12.8 L16.5 12.6 Z" fill="#1d1b17" stroke="#fff" stroke-width="1.4" stroke-linejoin="round"/></svg>';
    document.body.appendChild(k);
    let p = null; try { p = sessionStorage.getItem("wt-pos"); } catch (e) {} if (p) k.style.transition = "none", k.style.transform = p;
    requestAnimationFrame(() => (k.style.transition = ""));
  }
  window.__cap = (html) => { mount(); const c = document.getElementById("wt-cap");
    if (!html) { c.className = "off"; return; } c.innerHTML = html; c.className = ""; };
  window.__cur = (x, y) => { mount(); const k = document.getElementById("wt-cur"); const t = \`translate(\${x}px, \${y}px)\`;
    k.style.transform = t; try { sessionStorage.setItem("wt-pos", t); } catch (e) {} };
  window.__click = () => { const k = document.getElementById("wt-cur"); k.classList.remove("click"); void k.offsetWidth; k.classList.add("click"); };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", mount); else mount();
})();`;

let page, browser;
const cap = async (html, hold = 0) => { await page.evaluate((h) => window.__cap(h), html); if (hold) await sleep(hold); };
async function point(sel, { click = true, wait = 750 } = {}) {
  const loc = typeof sel === "string" ? page.locator(sel).first() : sel;
  await loc.scrollIntoViewIfNeeded();
  const b = await loc.boundingBox();
  const x = b.x + Math.min(b.width / 2, 60), y = b.y + b.height / 2;
  await page.evaluate(([x, y]) => window.__cur(x, y), [x, y]);
  await page.mouse.move(x, y, { steps: 8 });
  await sleep(wait);
  if (click) { await page.evaluate(() => window.__click()); await page.mouse.click(x, y); await sleep(350); }
}
async function smoothScroll(dy, ms) {
  const steps = Math.max(1, Math.round(ms / 40));
  for (let i = 0; i < steps; i++) { await page.mouse.wheel(0, dy / steps); await sleep(40); }
}
const tab = (name) => point(`.tabs button[data-tab="${name}"]`);

// ------------------------------------------------------------------ scenes that aren't the UI
const card = (title, sub) => `<!doctype html><html><body style="margin:0;height:100vh;display:grid;place-items:center;background:#f5f1e8;color:#1d1b17;font-family:'Iowan Old Style',Palatino,Georgia,serif">
<div style="text-align:center"><div style="display:flex;gap:14px;align-items:center;justify-content:center">
<img src="${URL}ui/peel.svg" width="56" height="56"><span style="font-size:72px;font-weight:700;letter-spacing:-.03em">peel</span></div>
<p style="font-size:30px;margin:18px 0 6px">${title}</p><p style="font:20px system-ui,sans-serif;color:#6b655a;margin:0">${sub}</p></div></body></html>`;

const term = (lines) => `<!doctype html><html><head><style>
body{margin:0;height:100vh;background:#f5f1e8;display:grid;place-items:center;font-family:ui-monospace,"DejaVu Sans Mono",Menlo,monospace}
.win{width:1180px;height:600px;background:#1d1b17;border-radius:12px;box-shadow:0 18px 50px rgba(29,27,23,.25);overflow:hidden}
.bar{height:34px;background:#2a2722;display:flex;gap:8px;align-items:center;padding:0 14px}.bar i{width:12px;height:12px;border-radius:50%;background:#4a453d}
.bar span{color:#a39b8b;font:13px system-ui,sans-serif;margin-left:10px}
pre{margin:0;padding:22px 26px;color:#ece6da;font-size:19px;line-height:1.55;white-space:pre-wrap}
.p{color:#e2693a}.o{color:#a59d8e}.g{color:#8aa36f}.c{color:#6d665b}</style></head><body>
<div class="win"><div class="bar"><i></i><i></i><i></i><span>~/peel</span></div><pre id="t"></pre></div>
<script>
const L=${JSON.stringify(lines)};const t=document.getElementById('t');
window.play=async()=>{for(const l of L){if(l.type==='cmd'){const s=document.createElement('span');s.innerHTML='<span class="p">$ </span>';t.appendChild(s);
for(const ch of l.text){s.append(ch);await new Promise(r=>setTimeout(r,l.speed||28));}t.append('\\n');await new Promise(r=>setTimeout(r,450));}
else{const s=document.createElement('span');s.className=l.cls||'o';s.textContent=l.text+'\\n';t.appendChild(s);await new Promise(r=>setTimeout(r,l.wait||120));}}};
</script></body></html>`;

// ------------------------------------------------------------------ main
async function main() {
  const server = run(["-m", "peel", "--root", W, "serve", "--port", String(PORT)]);
  for (let i = 0; i < 50; i++) { try { await fetch(URL + "api/status"); break; } catch { await sleep(200); } }
  // the lease is for unattended live nights; renew it so the header shows one
  execFileSync(PY, ["-m", "peel", "--root", W, "renew", "--hours", "12"], { cwd: W });
  const goal = JSON.parse(fs.readFileSync(path.join(W, "cassettes/demo.jsonl"), "utf8").split("\n").find((l) => l.includes('"kind": "meta"'))).data.inputs;

  browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: VW, height: VH }, colorScheme: "light",
    recordVideo: { dir: W, size: { width: VW, height: VH } } });
  await ctx.addInitScript(OVERLAY);
  page = await ctx.newPage();
  const t0 = Date.now(), mark = (s) => console.log(((Date.now() - t0) / 1000).toFixed(1).padStart(6), s);

  // 0. title
  await page.setContent(card("An overnight research co-scientist", "Give it a goal before bed. Read the brief in the morning."));
  await sleep(3200);

  // 1. giving a goal
  mark("goal");
  const q = goal.queries.map((x) => `--query '${x}'`);
  await page.setContent(term([
    { type: "cmd", text: "onion renew --hours 12" },
    { text: "lease renewed for 12 h  (nothing runs unattended without it)", wait: 700 },
    { type: "cmd", text: `onion run --goal "${goal.goal}" \\\n    ${q.join(" \\\n    ")} \\\n    --reading-list ${goal.reading_list[0]}`, speed: 16 },
    { text: "night started · lease ok · cap ₹5 · arXiv + your reading list", cls: "g", wait: 900 },
    { type: "cmd", text: "onion serve" },
    { text: `Peel UI on http://127.0.0.1:8377`, wait: 300 },
  ]));
  await cap("<b>Before bed:</b> give Peel a research goal, a few arXiv queries and your own reading list.<small>This walkthrough replays a real recorded night of that exact command, so it runs with no keys and costs ₹0.</small>");
  await page.evaluate(() => window.play());
  await sleep(1800);

  // 2. the night running
  const n1 = night(1.9);
  await sleep(1200);
  mark("night");
  await page.goto(URL);
  await page.waitForSelector("#lb tbody tr", { timeout: 20000 }).catch(() => {});
  await cap("<b>The night runs.</b> It reads the papers, strips hidden prompt injections, and starts proposing hypotheses.", 5200);
  await tab("trace");
  await cap("Every model call, paper fetch and safety event lands in a live trace.", 5200);
  await tab("board");
  await cap("Three critics review each idea, then pairs of hypotheses <b>debate</b> and an Elo tournament ranks them.", 0);
  for (let i = 0; i < 60; i++) { if ((await page.locator("#status").textContent()).includes("done")) break; await sleep(500); }
  mark("night done " + JSON.stringify((await n1.done).out.split("\n").filter((l) => l.startsWith("replay check"))));
  await sleep(1500);

  // 3. the tournament
  mark("tournament");
  await cap("<b>Morning-ready leaderboard.</b> Elo, trajectory across debates, and win–loss for every hypothesis.", 3800);
  await point('#lb tbody tr[data-hid="h03"]');
  await cap("Every premise quotes a real sentence from a real paper. Quotes that don't check out are <b>struck</b>.", 0);
  await smoothScroll(330, 1600); await sleep(3000);
  await cap("Each critic's verdict and concern, plus the cheapest <b>kill-test</b> that could disprove it.", 0);
  await smoothScroll(420, 1800); await sleep(3600);
  await smoothScroll(-900, 900);
  await point('#lb tbody tr[data-hid="h01"]');
  await cap("Ideas that turn out to be <b>already published</b> are killed, with the paper that did it.", 3800);
  await smoothScroll(560, 1600);
  await cap("Every pairwise debate is kept, with the decisive reason the winner won.", 3800);
  await smoothScroll(-900, 800);

  // disagreement
  await tab("split");
  await cap("<b>Disagreement map:</b> where the methodologist, skeptic and novelty critic split by 2+ points.", 5000);

  // 4. striking a hypothesis
  mark("strike");
  await tab("board");
  await point('#lb tbody tr[data-hid="h04"]');
  await cap("Don't like an idea? <b>Strike it.</b>", 1200);
  await point(".veto-btn");
  await point("#veto-reason", { wait: 400 });
  await page.keyboard.type("Adversarial invariance is a training-stability rabbit hole for a 1-GPU budget. Skip.", { delay: 26 });
  await cap("Your reason is shown to tomorrow's generator, and anything too close to this idea is auto-struck.", 0);
  await sleep(1200);
  await point("#veto-go");
  await sleep(2600);

  // 5. kill switch
  mark("kill");
  await cap("A second night starts. Something looks wrong? One button stops it.", 0);
  const n2 = night(1.9);
  await sleep(900);
  await page.goto(URL);
  await page.waitForSelector("#status.running", { timeout: 15000 }).catch(() => {});
  await cap("A second night starts. Something looks wrong? One button stops it.", 0);
  for (let i = 0; i < 60; i++) {  // let it read the papers and propose a few ideas first
    const st = await (await fetch(URL + "api/run/latest")).json().catch(() => ({ hypotheses: [] }));
    if ((st.hypotheses || []).length >= 4) break; await sleep(500);
  }
  await sleep(2500);
  await point("#kill");
  await cap("<b>Kill.</b> Every in-flight call is cancelled and the state is flushed to disk.", 0);
  const r2 = await n2.done;
  mark("night2 " + JSON.stringify(r2.out.split("\n").filter((l) => l.startsWith("halt"))));
  await page.reload();
  await tab("safety");
  await cap("<b>Safety panel:</b> who pulled the switch and how fast, plus the hidden instructions stripped from the PDF.", 6500);
  await smoothScroll(300, 1200); await sleep(1500);

  // 6. morning brief (clear the kill file first, as you would before the next night)
  mark("brief");
  execFileSync(PY, ["-m", "peel", "--root", W, "clear-kill"], { cwd: W });
  await page.reload(); await sleep(800);
  const done = runsDir()[0];
  await point("#run");
  await page.selectOption("#run", done);
  await sleep(1200);
  await tab("brief");
  await cap("<b>The morning brief.</b> Top 3, why each survived, what killed the others, and what Peel didn't do.", 0);
  await smoothScroll(700, 4200); await sleep(1200);
  await smoothScroll(900, 5000); await sleep(1200);
  await smoothScroll(900, 5000); await sleep(1600);
  await cap("", 400);

  // end card with the real one-command demo
  const demo = execFileSync(PY, ["-m", "peel", "--root", W, "demo"], { cwd: W }).toString();
  const keep = demo.split("\n").filter((l) => /^(leader|cost|replay check)/.test(l)).map((l) => ({ text: l, cls: l.startsWith("replay") ? "g" : "o", wait: 350 }));
  await page.setContent(term([{ type: "cmd", text: "pip install -e . && onion demo" }, ...keep, { type: "cmd", text: "onion serve" }]));
  await cap("Try it yourself: <b>pip install -e . && onion demo</b><small>No keys, no network, ₹0. The replay checks its ranking matches the recorded night.</small>");
  await page.evaluate(() => window.play());
  await sleep(4200);
  mark("end");

  const vid = await page.video().path();
  await ctx.close(); await browser.close();
  server.kill();

  fs.mkdirSync(OUT, { recursive: true });
  const mp4 = path.join(OUT, "walkthrough.mp4"), gif = path.join(OUT, "walkthrough.gif");
  execFileSync("ffmpeg", ["-y", "-loglevel", "error", "-i", vid, "-c:v", "libx264", "-preset", "slow", "-crf", "27", "-pix_fmt", "yuv420p", "-movflags", "+faststart", mp4]);
  // README gif: the whole tour at 4x, small and light
  const pal = path.join(W, "pal.png"), f = "setpts=PTS/4,fps=6,scale=720:-1:flags=lanczos";
  execFileSync("ffmpeg", ["-y", "-loglevel", "error", "-i", mp4, "-vf", `${f},palettegen=max_colors=64:stats_mode=diff`, pal]);
  execFileSync("ffmpeg", ["-y", "-loglevel", "error", "-i", mp4, "-i", pal, "-lavfi", `${f}[x];[x][1:v]paletteuse=dither=none:diff_mode=rectangle`, gif]);
  console.log("wrote", mp4, (fs.statSync(mp4).size / 1e6).toFixed(1) + " MB;", gif, (fs.statSync(gif).size / 1e6).toFixed(1) + " MB");
}

main().catch((e) => { console.error(e); process.exitCode = 1; }).finally(() => { procs.forEach((p) => p.kill()); browser?.close().catch(() => {}); });
