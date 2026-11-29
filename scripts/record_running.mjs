// Records the Live floor following a night while it is actually running (not a replay).
// Usage: onion serve &  then start `onion run ...`, then  node scripts/record_running.mjs [out.mp4] [speedup]
// The UI is opened on the newest run and left to follow it until the run ends.
// Needs Playwright (Chromium) and ffmpeg. PEEL_THEME=dark records the dark theme.
import { createRequire } from "node:module";
import { execFileSync } from "node:child_process";
import { mkdtempSync, readdirSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const { chromium } = createRequire(import.meta.url)("playwright");
const BASE = process.env.PEEL_URL || "http://127.0.0.1:8377";
const OUT = process.argv[2] || "docs/live-running.mp4";
const SPEEDUP = Number(process.argv[3] || 2);
const W = 1440, H = 960;
const dir = mkdtempSync(join(tmpdir(), "peel-running-"));

// wait for a run that is in progress
const runs = async () => (await fetch(`${BASE}/api/runs`)).json();
let run;
for (let i = 0; i < 120 && !run; i++) {
  run = (await runs()).find((r) => r.status === "running");
  if (!run) await new Promise((r) => setTimeout(r, 500));
}
if (!run) throw new Error("no running night found");

const b = await chromium.launch();
const ctx = await b.newContext({ viewport: { width: W, height: H }, recordVideo: { dir, size: { width: W, height: H } },
  colorScheme: process.env.PEEL_THEME === "dark" ? "dark" : "light" });
const p = await ctx.newPage();
const t0 = Date.now();
await p.goto(`${BASE}/#live`);
await p.waitForTimeout(1500);
await p.click('.lv-views button[data-v="table"]');
await p.evaluate(() => window.scrollTo(0, document.querySelector(".tabs").offsetTop + 30));
const lead = (Date.now() - t0) / 1000;
for (;;) {                                   // follow until the night ends
  await p.waitForTimeout(2000);
  const r = (await runs()).find((x) => x.id === run.id);
  if (!r || r.status !== "running") break;
}
await p.waitForTimeout(6000);                // let the table settle on the final standings
await p.click('.tabs button[data-tab="board"]');
await p.waitForTimeout(4000);
await ctx.close(); await b.close();
const webm = join(dir, readdirSync(dir).find((f) => f.endsWith(".webm")));
execFileSync("ffmpeg", ["-y", "-loglevel", "error", "-ss", lead.toFixed(2), "-i", webm, "-vf", `setpts=PTS/${SPEEDUP}`,
  "-c:v", "libx264", "-preset", "slow", "-crf", "24", "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-an", OUT]);
console.log("wrote", OUT, "run", run.id);
