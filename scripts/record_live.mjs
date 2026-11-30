// Renders the Live floor replaying the bundled night, with its sound (docs/live-floor-dark.mp4 is the published take).
// Usage: onion replay && onion serve &   then   PEEL_THEME=dark node scripts/record_live.mjs [out.mp4]
// Needs Playwright (Chromium), ffmpeg and numpy.
//
// The page is not filmed in real time. Its clock is frozen and stepped one frame at a time (1/60 s), and each
// frame is a screenshot, so the video is exact and repeatable. The same pass lists every movement with the moment
// it starts and ends (cards sliding, flipping and settling, stamps coming down, Elo changing), read from the
// browser's own transitions and animations. scripts/live_sfx.py turns that list into the soundtrack, so each
// sound sits on the frame where its movement happens.
// PEEL_KEEP=dir keeps the silent video and cues.json there, to rework the sound without rendering again.
import { createRequire } from "node:module";
import { execFileSync, spawn } from "node:child_process";
import { mkdirSync, mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const { chromium } = createRequire(import.meta.url)("playwright"); // works with a global install too
const URL = process.env.PEEL_URL || "http://127.0.0.1:8377/#live";
const OUT = process.argv[2] || "docs/live-floor.mp4";
const W = 1440, H = 960, FPS = 60, DT = 1000 / FPS;
const dir = process.env.PEEL_KEEP || mkdtempSync(join(tmpdir(), "peel-video-"));
mkdirSync(dir, { recursive: true });

// Animations stay on the main thread, where the script below can hold them; otherwise a frame taken while the clock is stopped never arrives.
const b = await chromium.launch({ args: ["--disable-threaded-animation", "--run-all-compositor-stages-before-draw"] });
const ctx = await b.newContext({ viewport: { width: W, height: H }, colorScheme: process.env.PEEL_THEME === "dark" ? "dark" : "light" });
const p = await ctx.newPage();

// The page's animations are run by hand. Every frame, each CSS transition and animation is set to exactly the time
// that has passed on the frozen clock since it appeared, so timers and animations can never drift apart. The same
// pass writes down what moves and when (the cue list), in the clock the frames are taken on.
await p.addInitScript(() => {
  const cues = (window.__cues = []);
  const cue = (k, t, x = {}) => cues.push({ t, k, ...x });
  window.__cue = (k) => cue(k, performance.now());
  const at = (el) => {                                   // centre of an element, as a fraction of the table
    const r = el.getBoundingClientRect(), s = (document.querySelector(".tb-stage") || document.body).getBoundingClientRect();
    return { x: (r.x + r.width / 2 - s.x) / s.width, y: (r.y + r.height / 2 - s.y) / s.height };
  };
  const born = new Map(), slides = new Map(), faceDown = new WeakMap();
  let n = 0;

  function noted(a, t, dur) {                            // a new animation: what is it, to the ear?
    const el = a.effect.target;
    if (!(el instanceof Element) || a.effect.pseudoElement) return;
    const card = el.closest(".tc");
    if (a instanceof CSSTransition) {
      if (a.transitionProperty !== "transform") return;
      if (el.classList.contains("tc")) {
        const id = ++n; slides.set(a, { id, el, end: t + dur });
        cue("move", t, { id, ...at(el), dur, paper: el.classList.contains("paper") });
      } else if (el.classList.contains("tc-in")) {
        const down = card.classList.contains("down"), was = faceDown.has(card) ? faceDown.get(card) : card.classList.contains("paper");
        faceDown.set(card, down);
        if (was !== down) cue("flip", t, { ...at(card), dur });
        else if (card.classList.contains("lift")) cue("win", t, { ...at(card), dur });
      } else if (el.id === "tb-vs" && el.classList.contains("on")) cue("vs", t, at(el));
      return;
    }
    switch (a.animationName) {
      case "tb-stamp": cue("stamp", t, { ...at(el), dur, verdict: ["accept", "revise", "reject"].find((v) => el.classList.contains(v)) }); break;
      case "tb-land": cue("land", t, { ...at(card), dur, paper: card.classList.contains("paper") }); break;
      case "tb-elo-up": case "tb-elo-down": cue("elo", t, { ...at(el), up: a.animationName === "tb-elo-up" }); break;
      case "tb-pop": cue("tag", t, at(el)); break;
      case "tb-why": cue("why", t, at(el)); break;
      case "tb-nod": cue("nod", t, { ...at(el), seat: [...document.querySelectorAll(".tb-seat")].indexOf(el.closest(".tb-seat")) }); break;
      case "tb-tick": if (el.id === "meter-val") cue("tok", t); break;
    }
  }

  window.__tick = () => {
    const now = performance.now(), live = new Set(document.getAnimations());
    for (const a of live) {
      let b = born.get(a);
      const timing = a.effect.getComputedTiming();
      if (b === undefined) {
        born.set(a, (b = now)); a.pause(); a.currentTime = 0;
        noted(a, now + timing.delay, timing.duration);
      }
      if (now - b >= timing.endTime) a.finish(); else a.currentTime = now - b;
    }
    for (const [a, s] of slides) {                        // a slide ends where it stops, or where it is turned away
      if (a.playState === "finished") { cue("stop", s.end, { id: s.id, ...at(s.el) }); slides.delete(a); }
      else if (!live.has(a)) { cue("cancel", now, { id: s.id, ...at(s.el) }); slides.delete(a); }
    }
    for (const a of born.keys()) if (!live.has(a)) born.delete(a);
  };
});

await p.goto(URL);
await p.waitForTimeout(1500);
await p.click('.lv-views button[data-v="table"]');
await p.evaluate(() => window.scrollTo(0, document.querySelector(".tabs").offsetTop + 30));
await p.click("#lv-start");
await p.waitForTimeout(600);

// From here the page's clock only moves when we say so.
const cdp = await ctx.newCDPSession(p);
await cdp.send("Emulation.setVirtualTimePolicy", { policy: "pause" });
const advance = (budget) => new Promise((done) => { cdp.once("Emulation.virtualTimeBudgetExpired", done); cdp.send("Emulation.setVirtualTimePolicy", { policy: "advance", budget }); });
const t0 = await p.evaluate(() => { window.__cues.length = 0; return performance.now(); });

const silent = join(dir, "silent.mp4");
const ff = spawn("ffmpeg", ["-y", "-loglevel", "error", "-f", "image2pipe", "-framerate", String(FPS), "-c:v", "png", "-i", "-",
  "-c:v", "libx264", "-preset", "slow", "-crf", "20", "-pix_fmt", "yuv420p", "-movflags", "+faststart", silent], { stdio: ["pipe", "inherit", "inherit"] });
const encoded = new Promise((done, fail) => ff.on("close", (code) => (code ? fail(new Error("ffmpeg exited " + code)) : done())));

let frames = 0, where = "", playLabel = "";
async function frame() {
  await advance(DT);
  // move every animation to this instant, touch one pixel so there is always a new frame to take, read where the night is
  [where, playLabel] = await p.evaluate(() => {
    window.__tick();
    const d = window.__px || (window.__px = document.body.appendChild(Object.assign(document.createElement("i"), { style: "position:fixed;right:0;bottom:0;width:1px;height:1px" })));
    d.style.background = d.style.background ? "" : "#000";
    return [document.querySelector("#lv-where").textContent, document.querySelector("#lv-play").textContent];
  });
  const { data } = await cdp.send("Page.captureScreenshot", { format: "png", optimizeForSpeed: true });
  if (!ff.stdin.write(Buffer.from(data, "base64"))) await new Promise((r) => ff.stdin.once("drain", r));
  frames++;
}
const hold = async (seconds) => { for (let i = Math.round(seconds * FPS); i > 0; i--) await frame(); };
const until = async (re, maxSeconds = 40) => { for (let i = maxSeconds * FPS; i > 0 && !re.test(where) && playLabel !== "Replay"; i--) await frame(); };
const press = (sel, kind) => p.evaluate(([s, k]) => { document.querySelector(s).click(); window.__cue(k); }, [sel, kind]);
const speed = (s) => press(`#lv-speed button[data-s="${s}"]`, "switch");

// The night. It opens already moving and the pace climbs quickly, 4x to 8x to 16x, then eases for the ending.
await p.evaluate(() => document.querySelector('#lv-speed button[data-s="4"]').click());
await hold(0.1);
await press("#lv-play", "switch");
await until(/Generating/);                      // the deck is dealt out while the night reads
await hold(2.4);                                // the first hypotheses, their papers pulled beside them
await speed(8); await until(/Tournament/);      // the rest are dealt, three critics stamp every card
await hold(2.2);                                // the first debates: two cards face off
await speed(16); await until(/Round 2/);        // the rest of round one
await until(/Tournament/);                      // evolved cards dealt and stamped
await speed(16); await until(/prior art/i);     // round two's twelve debates, the standings re-sorting after each
await speed(8); await until(/kill-tests/i);     // the prior-art check sends a card to the discard pile
await speed(4); await until(/brief/i);          // kill-tests tag the leaders
for (let i = 0; i < 20 * FPS && playLabel === "Pause"; i++) await frame();
await hold(1.2);
await press('.tabs button[data-tab="board"]', "tab"); // the leaderboard it produced
await hold(2.4);

const cues = (await p.evaluate(() => window.__cues)).map((c) => ({ ...c, t: (c.t - t0 - DT) / 1000 })); // seconds into the video
ff.stdin.end();
await encoded;
await ctx.close(); await b.close();

const json = join(dir, "cues.json"), wav = join(dir, "sfx.wav");
writeFileSync(json, JSON.stringify(cues));
execFileSync("python3", ["scripts/live_sfx.py", json, wav, (frames / FPS).toFixed(3)], { stdio: "inherit" });
execFileSync("ffmpeg", ["-y", "-loglevel", "error", "-i", silent, "-i", wav, "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", OUT]);
console.log(`wrote ${OUT}: ${frames} frames, ${(frames / FPS).toFixed(1)} s, ${cues.length} sound cues`);
