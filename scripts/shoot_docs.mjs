// Re-takes the UI stills in docs/. Usage: onion replay && onion serve &   then   node scripts/shoot_docs.mjs
// Needs Playwright (Chromium).
import { createRequire } from "node:module";

const { chromium } = createRequire(import.meta.url)("playwright");
const BASE = process.env.PEEL_URL || "http://127.0.0.1:8377/";
const b = await chromium.launch();

async function page(w, h, scale, theme = "light") {
  const p = await b.newPage({ viewport: { width: w, height: h }, deviceScaleFactor: scale, colorScheme: theme });
  await p.goto(BASE); await p.waitForTimeout(1500);
  return p;
}
const tab = async (p, t) => { await p.click(`.tabs button[data-tab="${t}"]`); await p.waitForTimeout(700); };
const seek = (p, v) => p.$eval("#lv-scrub", (e, v) => { e.value = v; e.dispatchEvent(new Event("input", { bubbles: true })); }, v);
const toLive = (p) => p.evaluate(() => window.scrollTo(0, document.querySelector(".tabs").offsetTop - 10));

let p = await page(1440, 1000, 1); await p.screenshot({ path: "docs/ui-tournament.png" }); await p.close();
p = await page(1440, 1040, 1); await tab(p, "split"); await p.screenshot({ path: "docs/ui-disagreement.png" }); await p.close();
p = await page(1440, 900, 1); await tab(p, "safety"); await p.screenshot({ path: "docs/ui-safety.png" }); await p.close();

for (const theme of ["light", "dark"]) {           // the card table mid-debate
  p = await page(1440, 980, 2, theme); await tab(p, "live");
  await p.click('.lv-views button[data-v="table"]'); await seek(p, 46); await toLive(p); await p.waitForTimeout(1200);
  await p.screenshot({ path: theme === "dark" ? "docs/ui-live-dark.png" : "docs/ui-live.png" }); await p.close();
}
p = await page(1440, 1000, 2); await tab(p, "live");  // a judge's debate in the transcript
await p.click('.lv-views button[data-v="transcript"]'); await seek(p, 64); await toLive(p); await p.$eval("#lv-feed", (f) => { f.scrollTop = f.scrollHeight; }); await p.waitForTimeout(1200);
await p.screenshot({ path: "docs/ui-debate.png" }); await p.close();
await b.close();
console.log("wrote docs/ui-*.png");
