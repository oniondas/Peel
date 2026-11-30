/* Doodle portraits for the agents. Each one is a small hand-drawn face on a
   soft blob, built from wobbly paths so no two outlines are perfectly round.
   The wobble is seeded by the agent id, so every render draws the same face.
   Colours come from the theme tokens, so light and dark both work. */
(() => {
  const hash = (s) => { let h = 2166136261; for (const c of String(s)) h = Math.imul(h ^ c.charCodeAt(0), 16777619); return h >>> 0; };
  const rng = (seed) => () => ((seed = Math.imul(seed ^ (seed >>> 15), 2246822507) ^ Math.imul(seed ^ (seed >>> 13), 3266489909), (seed >>>= 0) / 4294967296));
  const f = (n) => +n.toFixed(2);

  // closed wobbly loop through n points, smoothed with Catmull-Rom
  function blob(cx, cy, rx, ry, wob, rnd, n = 9, rot = 0) {
    const ph = rnd() * 6.28, pts = [];
    for (let i = 0; i < n; i++) {
      const a = rot + (i / n) * Math.PI * 2, k = 1 + wob * (Math.sin(a * 2 + ph) * 0.5 + (rnd() - 0.5));
      pts.push([cx + Math.cos(a) * rx * k, cy + Math.sin(a) * ry * k]);
    }
    let d = `M${f(pts[0][0])} ${f(pts[0][1])}`;
    for (let i = 0; i < n; i++) {
      const p0 = pts[(i - 1 + n) % n], p1 = pts[i], p2 = pts[(i + 1) % n], p3 = pts[(i + 2) % n];
      d += `C${f(p1[0] + (p2[0] - p0[0]) / 6)} ${f(p1[1] + (p2[1] - p0[1]) / 6)} ${f(p2[0] - (p3[0] - p1[0]) / 6)} ${f(p2[1] - (p3[1] - p1[1]) / 6)} ${f(p2[0])} ${f(p2[1])}`;
    }
    return d + "Z";
  }

  const S = 'fill="none" stroke="var(--av-ink)" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"';
  const line = (d, extra = "") => `<path d="${d}" ${S} ${extra}/>`;
  const fill = (d, col, stroke = true) => `<path d="${d}" fill="${col}" ${stroke ? 'stroke="var(--av-ink)" stroke-width="2" stroke-linejoin="round"' : ""}/>`;
  const dot = (x, y, r = 1.7) => `<circle cx="${x}" cy="${y}" r="${r}" fill="var(--av-ink)"/>`;
  const SKIN = (c) => `color-mix(in srgb, ${c} var(--av-tint, 0%), var(--av-skin))`;
  let tone = "var(--muted)"; // accent of the face being drawn; set by svg() before each face
  const head = (rnd, cx = 24, cy = 27, r = 12) => fill(blob(cx, cy, r, r * 1.02, 0.06, rnd), SKIN(tone)) + cheeks(cx, cy, r);
  const cheeks = (cx, cy, r) => `<ellipse cx="${f(cx - r * 0.6)}" cy="${f(cy + r * 0.28)}" rx="2.3" ry="1.5" fill="var(--av-blush)"/><ellipse cx="${f(cx + r * 0.6)}" cy="${f(cy + r * 0.28)}" rx="2.3" ry="1.5" fill="var(--av-blush)"/>`;
  const tint = (c, k = 35) => `color-mix(in srgb, ${c} ${k}%, var(--av-face))`;

  // each face: (rnd, accent) -> svg body. Accent is the agent's tone colour.
  const FACES = {
    // a spark of an idea above a happy face
    generate: (r, c) => head(r) + dot(20, 26) + dot(28, 26) + line("M19.5 30.5q4.5 4.5 9 0") +
      line("M24 8.5v4M15.5 11.5l2.4 3M32.5 11.5l-2.4 3", `stroke="${c}" stroke-width="2.6"`) ,
    // round spectacles and a neat flat mouth: careful, can it be tested?
    methodologist: (r, c) => head(r) + fill("M12.6 24q-.8-10.6 11.4-10.6q11.2 0 11.4 10q-5-6.5-12.5-5.8q-6 .6-10.3 6.4Z", "var(--av-hair)") +
      fill(blob(19.5, 26, 3.9, 3.7, 0.05, r, 7), tint(c, 30)) + fill(blob(28.5, 26, 3.9, 3.7, 0.05, r, 7), tint(c, 30)) +
      line("M23.4 25.6q.6-.8 1.2 0") + dot(19.5, 26.3, 1.3) + dot(28.5, 26.3, 1.3) + line("M21 32.5h6") +
      line("M12.8 25.2l2.8.4M35.2 25.2l-2.8.4", `stroke="${c}"`),
    // one eyebrow up, mouth pulled sideways: hmm, is it wrong?
    skeptic: (r, c) => head(r) + fill("M15 20q1-6.5 8-7.5q-1 2.5 1 3q2-3.5 6-3q-1.5 1.5-.5 3.5q4 0 5 4q-9-3.8-19.5 0Z", "var(--av-hair)") + line("M17 21.5l5 .8M26.5 20.5q3-3 5.5-1.5") + dot(19.5, 25.5) + dot(28.5, 25) +
      line("M20 32q2.5-1.2 4.5-.2t4.5-1.4") + line("M37 12.5q0-3.5 3-3.5t3 3q0 2-2.5 3t-.5 3.5", "stroke-width=\"2.2\"") + dot(40.3, 21.4, 1.5).replace("var(--av-ink)", c),
    // wide eyes and a little sparkle: is it new?
    novelty: (r, c) => head(r) + fill(blob(19.5, 25.5, 2.9, 3.2, 0.04, r, 6), "var(--av-face)") + fill(blob(28.5, 25.5, 2.9, 3.2, 0.04, r, 6), "var(--av-face)") +
      dot(20, 26, 1.4) + dot(29, 26, 1.4) + fill(blob(24, 32.5, 1.8, 1.9, 0.08, r, 6), "var(--av-ink)", false) +
      `<path d="M38 7.5q.9 4.1 5 5q-4.1.9-5 5q-.9-4.1-5-5q4.1-.9 5-5Z" fill="${c}" stroke="var(--av-ink)" stroke-width="1.6" stroke-linejoin="round"/>` +
      `<path d="M10.5 12q.4 2 2.4 2.4q-2 .4-2.4 2.4q-.4-2-2.4-2.4q2-.4 2.4-2.4Z" fill="${c}"/>`,
    // curly court wig and a level gaze
    debate: (r, c) => {
      const wig = "color-mix(in srgb, var(--av-face) 70%, var(--muted))";
      const side = (x, dir) => [21.5, 26.5, 31.5].map((y) => fill(blob(x, y, 3.6, 2.7, 0.05, r, 7), wig)).join("") +
        [21.5, 26.5, 31.5].map((y) => line(`M${x - 1.6 * dir} ${y + 0.6}q${1.6 * dir} -1.8 ${3.2 * dir} 0`, 'stroke-width="1.4"')).join("");
      return side(12.2, 1) + side(35.8, -1) + head(r, 24, 27.5, 10.5) +
        fill("M13 22.5q-.5-11 11-11t11 11q-3.5-2.5-7.5-1.5q-3.5-2-7 0q-4-1-7.5 1.5Z", wig) +
        line("M18.5 26h3.2M26.3 26h3.2", 'stroke-width="2.3"') + dot(20.1, 28.1, 1.4) + dot(27.9, 28.1, 1.4) + line("M21 33q3 .8 6 0");
    },
    // a sprout growing from the top: refines the winners
    evolve: (r, c) => head(r) + line("M24 15.5q-.5-4 1-7") +
      fill("M25 10.5q4-5 9.5-3.5q-2 5.5-9.5 3.5Z", c) + fill("M24.2 12.5q-3.5-4.5-8.5-3q2 5 8.5 3Z", c) +
      line("M18.5 26q1.5-1.6 3 0M26.5 26q1.5-1.6 3 0") + line("M20.5 30.5q3.5 3.2 7 0"),
    // a big magnifier over one eye: finds what wins
    metareview: (r, c) => head(r, 21, 27) + dot(16.5, 26) + line("M15.5 32q3 1.6 6.5-.4") +
      line("M32 32.5l7 7", 'stroke-width="3.6"') + line("M32 32.5l7 7", `stroke="${c}" stroke-width="1.4"`) +
      fill(blob(27.5, 25.5, 6.5, 6.5, 0.04, r, 8), "var(--av-glass)") + dot(27.8, 25.8, 2.4) +
      line("M24.3 22.6q1.4-1.6 3.4-1.8", 'stroke="var(--av-face)" stroke-width="1.6"'),
    // peering over an open book: is it published?
    already_done: (r, c) => head(r, 24, 24, 10.8) + line("M18.5 22.5h3M26.5 22.5h3") + dot(20, 24.6) + dot(28, 24.6) +
      fill("M9.5 31q7.5-2 14.5 2v9.5q-7-4-14.5-2Z", tint("var(--c0)", 55)) + fill("M38.5 31q-7.5-2-14.5 2v9.5q7-4 14.5-2Z", tint("var(--c0)", 40)) +
      line("M13 34.5q4-.6 7.5 1M28 35.5q3.5-1.6 7.5-1", `stroke="var(--av-face)" stroke-width="1.6"`),
    // safety helmet and a determined frown: the cheapest way to disprove it
    killtest: (r, c) => head(r, 24, 28, 11) + fill("M12 23q0-11 12-11t12 11Z", c) + line("M10 23.2h28", 'stroke-width="2.6"') +
      line("M24 12.5v5", 'stroke="var(--av-face)" stroke-width="2"') + line("M18.5 26.6l3 .5M29.5 26.6l-3 .5") +
      dot(20, 29.2) + dot(28, 29.2) + line("M21 34h6"),
  };

  const TONE = { generate: "peel", methodologist: "c0", skeptic: "c1", novelty: "c2", debate: "ink", evolve: "leaf", metareview: "muted", already_done: "muted", killtest: "rust" };
  const cache = new Map();

  function svg(id) {
    if (cache.has(id)) return cache.get(id);
    const face = FACES[id];
    if (!face) return "";
    const t = TONE[id], c = t === "ink" ? "var(--muted)" : `var(--${t})`, rnd = rng(hash(id));
    tone = c;
    const bg = `<path d="${blob(24, 24, 22.5, 22.5, 0.045, rnd, 10)}" fill="color-mix(in srgb, ${c} var(--av-mix, 24%), var(--av-base, var(--card)))"/>`;
    const out = `<svg viewBox="0 0 48 48" width="100%" height="100%" aria-hidden="true" focusable="false">${bg}${face(rnd, c)}</svg>`;
    cache.set(id, out);
    return out;
  }

  window.PeelAvatars = { svg, ids: Object.keys(FACES) };
})();
