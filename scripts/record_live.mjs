// Records docs/live-floor.mp4: the Live floor replaying the bundled night.
// Usage: onion replay && onion serve &   then   node scripts/record_live.mjs
// Needs Playwright (Chromium) and ffmpeg.
import { createRequire } from "node:module";
import { execFileSync } from "node:child_process";
import { mkdtempSync, readdirSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const { chromium } = createRequire(import.meta.url)("playwright"); // works with a global install too
const URL = process.env.PEEL_URL || "http://127.0.0.1:8377/#live";
const OUT = process.argv[2] || "docs/live-floor.mp4";
const W = 1440, H = 900;
const dir = mkdtempSync(join(tmpdir(), "peel-video-"));

const b = await chromium.launch();
const ctx = await b.newContext({ viewport: { width: W, height: H }, recordVideo: { dir, size: { width: W, height: H } } });
const p = await ctx.newPage();
const t0 = Date.now();
const wait = (ms) => p.waitForTimeout(ms);
const speed = (s) => p.click(`#lv-speed button[data-s="${s}"]`);
const where = () => p.$eval("#lv-where", (e) => e.textContent);
const until = async (re, maxMs) => { const end = Date.now() + maxMs; while (Date.now() < end && !re.test(await where())) await wait(200); };

await p.goto(URL);
await wait(1500);
await p.evaluate(() => window.scrollTo(0, document.querySelector(".tabs").offsetTop));
await p.click("#lv-start");
const lead = (Date.now() - t0) / 1000;           // trim the page load from the video
await wait(1200);

await speed(4); await p.click("#lv-play");       // reading, then the generator proposes
await until(/Critics/, 40000);
await speed(2); await wait(9000);                // critics, at reading pace
await until(/Tournament/, 30000);
await wait(11000);                               // a couple of debates turn by turn
await speed(16); await until(/Round 2/, 40000);  // fast forward through the tournament
await speed(4); await wait(9000);                // evolved hypotheses
await speed(64); await until(/kill-tests|brief/i, 40000);
await speed(4); await wait(8000);                // kill-tests and the end of the night
await p.click("#lv-play").catch(() => {});
await wait(1500);
await p.click('.tabs button[data-tab="board"]'); // the leaderboard it produced
await wait(4000);

await ctx.close(); await b.close();
const webm = join(dir, readdirSync(dir).find((f) => f.endsWith(".webm")));
execFileSync("ffmpeg", ["-y", "-loglevel", "error", "-ss", lead.toFixed(2), "-i", webm, "-c:v", "libx264", "-preset", "slow",
  "-crf", "24", "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-an", OUT]);
console.log("wrote", OUT);
