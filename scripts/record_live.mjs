// Records docs/live-floor.mp4: the Live floor replaying the bundled night.
// Usage: onion replay && onion serve &   then   node scripts/record_live.mjs [out.mp4]   (PEEL_THEME=dark for dark mode)
// Needs Playwright (Chromium) and ffmpeg.
import { createRequire } from "node:module";
import { execFileSync } from "node:child_process";
import { mkdtempSync, readdirSync } from "node:fs";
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

await ctx.close(); await b.close();
const webm = join(dir, readdirSync(dir).find((f) => f.endsWith(".webm")));
execFileSync("ffmpeg", ["-y", "-loglevel", "error", "-ss", lead.toFixed(2), "-i", webm, "-c:v", "libx264", "-preset", "slow",
  "-crf", "24", "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-an", OUT]);
console.log("wrote", OUT);
