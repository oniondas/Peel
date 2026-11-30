// Records the Live floor replaying the bundled night (docs/live-floor-dark.mp4 is the published take).
// Usage: onion replay && onion serve &   then   node scripts/record_live.mjs [out.mp4]   (PEEL_THEME=dark for dark mode)
// Needs Playwright (Chromium) and ffmpeg. With PEEL_SOUND=1 it also logs what happens on the table
// (deals, stamps, face-offs, shuffles, discards) and scores the video with scripts/live_sfx.py.
import { createRequire } from "node:module";
import { execFileSync } from "node:child_process";
import { mkdtempSync, readdirSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const { chromium } = createRequire(import.meta.url)("playwright"); // works with a global install too
const URL = process.env.PEEL_URL || "http://127.0.0.1:8377/#live";
const OUT = process.argv[2] || "docs/live-floor.mp4";
const W = 1440, H = 960;
const dir = mkdtempSync(join(tmpdir(), "peel-video-"));

const b = await chromium.launch();
const ctx = await b.newContext({ viewport: { width: W, height: H }, recordVideo: { dir, size: { width: W, height: H } },
  colorScheme: process.env.PEEL_THEME === "dark" ? "dark" : "light" }); // PEEL_THEME=dark records the dark theme
const p = await ctx.newPage();
// Sound cues: wrap the table painter and note every change worth hearing, stamped with wall-clock time.
await p.addInitScript(() => {
  const cues = (window.__cues = []), cue = (k, x = {}) => cues.push({ t: Date.now(), k, ...x });
  let prev = null, real;
  Object.defineProperty(window, "PeelTable", { configurable: true, get: () => real, set(v) {
    const paint = v.paint;
    real = { ...v, paint(m, cur, animate, events) {
      const hyps = Object.values(m.hyps), focus = m.lastSay && (!m.lastStep || m.lastSay.seq > m.lastStep.seq) ? m.lastSay : null;
      const snap = { papers: Object.keys(m.papers).length, hyps: Object.fromEntries(hyps.map((h) => [h.hid, { n: h.stamps.length, st: h.status }])),
        focus: focus ? focus.seq : -1, shuffle: !!(cur && cur.kind === "step" && (cur.name === "tournament" || cur.name === "round" && cur.round > 1)), end: !!(cur && cur.kind === "run.end") };
      if (prev && animate) {
        for (let i = prev.papers; i < Math.min(snap.papers, prev.papers + 3); i++) cue("paper", { i });
        hyps.forEach((h, i) => {
          const was = prev.hyps[h.hid];
          if (!was) cue("deal", { i, evolved: String(h.origin || "").startsWith("evolve") });
          else {
            h.stamps.slice(was.n).forEach((s, j) => cue("stamp", { v: s.verdict, j }));
            if (was.st === "active" && h.status !== "active") cue("discard");
          }
        });
        if (focus && focus.seq !== prev.focus) {
          if (focus.kind === "say.judge") cue("faceoff");
          else if (focus.kind === "say.killtest") cue("coin");
          else if (focus.kind === "say.already_done") cue("prior");
          else if (focus.kind === "say.metareview") cue("insight");
        }
        if (snap.shuffle && !prev.shuffle) cue("shuffle");
        if (snap.end && !prev.end) cue("end");
      }
      prev = snap;
      return paint(m, cur, animate, events);
    } };
  } });
});
const t0 = Date.now();
const wait = (ms) => p.waitForTimeout(ms);
const speed = (s) => p.click(`#lv-speed button[data-s="${s}"]`);
const where = () => p.$eval("#lv-where", (e) => e.textContent);
const until = async (re, maxMs) => { const end = Date.now() + maxMs; while (Date.now() < end && !re.test(await where())) await wait(200); };

await p.goto(URL);
await wait(1500);
await p.click('.lv-views button[data-v="table"]');
await p.evaluate(() => window.scrollTo(0, document.querySelector(".tabs").offsetTop + 30));
await p.click("#lv-start");
const lead = (Date.now() - t0) / 1000;           // trim the page load from the video
await wait(1200);

await speed(4); await p.click("#lv-play");       // the deck is dealt out while the night reads
await until(/Generating/, 30000);
await speed(2); await until(/Critics/, 40000);   // hypotheses dealt one by one, papers pulled beside them
await speed(4); await until(/Tournament/, 30000); // critics stamp the cards
await speed(2); await wait(10000);               // debates: two cards face off, the table reshuffles
await speed(16); await until(/Round 2/, 40000);  // fast forward through the rest of the tournament
await speed(4); await until(/Critics/, 30000);   // evolved cards dealt
await speed(16); await until(/prior art/i, 40000);
await speed(4); await until(/kill-tests/i, 30000); // prior-art check sends a card to the discard pile
await speed(2); await wait(7000);                // kill-tests
await speed(16); await until(/brief/i, 20000);
if ((await p.textContent("#lv-play")) === "Pause") await p.click("#lv-play"); // at the end it reads "Replay"; don't restart
await wait(1500);
await p.click('.tabs button[data-tab="board"]'); // the leaderboard it produced
await wait(4000);

const cues = process.env.PEEL_SOUND ? await p.evaluate(() => window.__cues) : null;
await ctx.close(); await b.close();
const webm = join(dir, readdirSync(dir).find((f) => f.endsWith(".webm")));
execFileSync("ffmpeg", ["-y", "-loglevel", "error", "-ss", lead.toFixed(2), "-i", webm, "-c:v", "libx264", "-preset", "slow",
  "-crf", "24", "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-an", cues ? join(dir, "silent.mp4") : OUT]);
if (cues) {                                      // score it: cue times are relative to the trimmed video
  const json = join(dir, "cues.json"), wav = join(dir, "sfx.wav"), tmp = join(dir, "silent.mp4");
  writeFileSync(json, JSON.stringify(cues.map((c) => ({ ...c, t: (c.t - t0) / 1000 - lead }))));
  const secs = execFileSync("ffprobe", ["-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", tmp]).toString().trim();
  execFileSync("python3", ["scripts/live_sfx.py", json, wav, secs]);
  execFileSync("ffmpeg", ["-y", "-loglevel", "error", "-i", tmp, "-i", wav, "-af", "apad", "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-shortest", "-movflags", "+faststart", OUT]);
}
console.log("wrote", OUT);
