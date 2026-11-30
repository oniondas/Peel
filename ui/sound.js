/* Table sounds for replays: the same close-up foley as the Live floor video (scripts/live_sfx.py), made live
   with Web Audio. Nothing is recorded or downloaded; every sound is built from noise and sine waves on the spot,
   with small random changes so no two are alike. Each one is started by the movement it belongs to (a card
   sliding, settling or turning over, a stamp coming down, an Elo number changing), read from the page's own
   transition and animation events, so it stays on that movement at any speed.
   It plays only while a finished night is replaying, never while following a live one, and the transport's
   Sound button mutes it (remembered in this browser). */
(() => {
  let ctx = null, out = null, noise = null, on = true, replaying = false;
  try { on = localStorage.getItem("peel.sound") !== "off"; } catch (e) {}
  const rnd = (a, b) => a + (b - a) * Math.random();
  const spd = () => parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--lv-spd")) || 1;

  function start() {                                    // after a click: browsers only allow audio after one
    if (!ctx) {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (!AC) return false;
      ctx = new AC();
      noise = ctx.createBuffer(1, ctx.sampleRate * 2, ctx.sampleRate);
      const d = noise.getChannelData(0);
      for (let i = 0; i < d.length; i++) d[i] = Math.random() * 2 - 1;
      // master: gentle top roll-off and a small, soft room
      const top = ctx.createBiquadFilter(); top.type = "lowpass"; top.frequency.value = 7500;
      const low = ctx.createBiquadFilter(); low.type = "highpass"; low.frequency.value = 45;
      const room = ctx.createConvolver(), wet = ctx.createGain(), master = ctx.createGain();
      const ir = ctx.createBuffer(2, Math.round(ctx.sampleRate * 0.23), ctx.sampleRate);
      for (let c = 0; c < 2; c++) { const x = ir.getChannelData(c); for (let i = Math.round(ctx.sampleRate * 0.007); i < x.length; i++) x[i] = (Math.random() * 2 - 1) * Math.exp(-i / ctx.sampleRate / 0.05) * 0.5; }
      room.buffer = ir; wet.gain.value = 0.16; master.gain.value = 1.7;   // about the loudness of the video (-20 LUFS)
      const limit = ctx.createDynamicsCompressor();                          // only catches the rare pile-up
      limit.threshold.value = -6; limit.knee.value = 6; limit.ratio.value = 12; limit.attack.value = 0.002; limit.release.value = 0.12;
      out = ctx.createGain();
      out.connect(low); low.connect(top); top.connect(master); top.connect(room); room.connect(wet); wet.connect(master); const trim = ctx.createGain(); trim.gain.value = 0.8;
      master.connect(limit); limit.connect(trim); trim.connect(ctx.destination);
    }
    if (ctx.state === "suspended") ctx.resume();
    return true;
  }
  const live = () => on && replaying && ctx && ctx.state === "running" && !document.hidden;

  // ------------------------------------------------------------ building blocks
  // gain envelope: rounded attack, exponential decay
  function env(g, t, peak, attack, decay) {
    g.gain.setValueAtTime(0, t);
    g.gain.linearRampToValueAtTime(peak, t + attack);
    g.gain.setTargetAtTime(0, t + attack, decay);
  }
  function chain(src, nodes) {
    let n = src;
    for (const x of nodes) { n.connect(x); n = x; }
    return n;
  }
  function pan(where) { const p = ctx.createStereoPanner ? ctx.createStereoPanner() : null; if (p) p.pan.value = Math.max(-0.65, Math.min(0.65, (where - 0.5) * 1.3)); return p; }
  function filt(type, f, q = 0.7) { const b = ctx.createBiquadFilter(); b.type = type; b.frequency.value = f; b.Q.value = q; return b; }
  // band-limited noise burst
  function hiss(t, lo, hi, peak, attack, decay, where, len) {
    const s = ctx.createBufferSource(); s.buffer = noise;
    const g = ctx.createGain(), p = pan(where);
    // filtered white noise is much quieter than the band-shaped noise the video uses; bring it to the same level
    const k = 1 / (0.577 * Math.sqrt(Math.max(50, hi - lo) / (ctx.sampleRate / 2)));
    peak *= k;
    env(g, t, peak, attack, decay);
    g._k = k;
    const last = chain(s, [filt("highpass", lo), filt("highpass", lo), filt("lowpass", hi), filt("lowpass", hi), g, ...(p ? [p] : [])]);
    last.connect(out);
    s.start(t, Math.random() * 1.5); s.stop(t + (len || attack + decay * 7));
    return g;
  }
  // sine that settles from a little above its pitch
  function tone(t, f, peak, attack, decay, where, drop = 0, rate = 30) {
    const o = ctx.createOscillator(), g = ctx.createGain(), p = pan(where);
    o.frequency.setValueAtTime(f * (1 + drop), t);
    if (drop) o.frequency.setTargetAtTime(f, t, 1 / rate);
    env(g, t, peak, attack, decay);
    o.connect(g); (p ? (g.connect(p), p) : g).connect(out);
    o.start(t); o.stop(t + attack + decay * 7);
  }

  // ------------------------------------------------------------ the sounds
  const V = 1;                                            // per-sound levels match scripts/live_sfx.py
  const S = {
    pat(t, x, snap, body, gain) {                         // a card set down on felt
      tone(t, rnd(150, 190), 0.32 * body * gain * V, 0.005, rnd(0.016, 0.024) * snap, x, rnd(0.08, 0.16), 60);
      hiss(t, rnd(380, 460), rnd(1500, 1900), 0.3 * gain * V, 0.002, rnd(0.008, 0.013) * snap, x);
      hiss(t, 160, 700, 0.34 * gain * V, 0.004, rnd(0.022, 0.032) * snap, x);
    },
    drag(t, x, dur, dist, gain) {                               // one card pushed over felt, fading with its speed
      const g = hiss(t, rnd(240, 300), rnd(1100, 1400), 0, 0.02, dur, x, dur + 0.05);
      const peak = g._k * gain * 0.06 * V * Math.min(1, dist / 450) ** 0.5;
      g.gain.cancelScheduledValues(t); g.gain.setValueAtTime(0, t);
      g.gain.linearRampToValueAtTime(peak, t + 0.02);
      g.gain.exponentialRampToValueAtTime(0.0001, t + dur);
    },
    flick(t, x, snap) {                                   // a card turned over
      hiss(t, 240, 900, 0.5 * 0.2 * V, 0.008, 0.016 * snap, x);
      hiss(t + rnd(0.006, 0.012), 1100, rnd(3400, 4200), 0.2 * V, 0.002, rnd(0.006, 0.009) * snap, x);
    },
    stamp(t, x, verdict, snap, gain) {                    // a rubber stamp pressed onto a card
      const deep = { reject: 0.88, accept: 1.1 }[verdict] || 1, k = 0.46 * gain * V;
      tone(t, rnd(84, 100) * deep, 0.9 * k, 0.003, rnd(0.04, 0.055) * snap, x, rnd(0.6, 1.0), 60);
      [[212, 0.024, 0.5], [347, 0.016, 0.3], [590, 0.009, 0.14]].forEach(([f, d, a]) => tone(t, f * deep * rnd(0.96, 1.04), 0.45 * a * k, 0.001, d * snap, x));
      hiss(t, 260, rnd(1300, 1700), 0.3 * k, 0.002, rnd(0.016, 0.024) * snap, x);
    },
    unstick(t, x) { hiss(t, 1500, rnd(3800, 4800), 0.09 * V, 0.0025, rnd(0.004, 0.006), x); },
    knock(t, x, snap, gain) {                             // a ruling: one soft knock of wood on wood
      const f = rnd(355, 405);
      [[1, 0.05, 1], [2.71, 0.022, 0.32], [5.2, 0.009, 0.1]].forEach(([r, d, a]) => tone(t, f * r * rnd(0.985, 1.015), 0.3 * a * gain * V, 0.0015, d * snap, x));
      hiss(t, 800, 3200, 0.15 * gain * V, 0.0008, 0.002, x);
    },
    bup(t, x, gain) { tone(t, rnd(165, 185), 0.3 * gain * V, 0.006, rnd(0.03, 0.04), x, 0.45, 40); },
    counter(t, x, up, gain) {                             // a wheel of a mechanical counter turning over
      tone(t, up ? rnd(880, 980) : rnd(600, 670), 0.6 * 0.085 * gain * V, 0.001, rnd(0.008, 0.012), x);
      hiss(t, 1400, 4800, 0.7 * 0.085 * gain * V, 0.0006, 0.002, x);
    },
    bead(t, gain) { const f = rnd(1500, 1900); tone(t, f, 0.05 * gain * V, 0.0008, rnd(0.005, 0.008), 0.72); tone(t, f * 2.4, 0.0125 * gain * V, 0.0005, 0.003, 0.72); },
    ticktock(t, x) {                                      // the hours on a kill-test tag
      [[0, 1750, 1], [rnd(0.125, 0.14), 1320, 0.8]].forEach(([dt, f, a]) => {
        tone(t + dt, f * rnd(0.97, 1.03), 0.2 * a * V, 0.0008, 0.009, x);
        hiss(t + dt, 1800, 5200, 0.16 * a * V, 0.0005, 0.0016, x);
      });
    },
    pencil(t, x) {                                        // a card struck off: two short strokes
      [[0, rnd(0.05, 0.065), 1], [rnd(0.085, 0.1), rnd(0.04, 0.05), 0.8]].forEach(([dt, d, a]) => {
        const g = hiss(t + dt, 900, rnd(3000, 3600), 0, 0.01, d, x, d + 0.02);
        g.gain.cancelScheduledValues(t + dt); g.gain.setValueAtTime(0, t + dt);
        g.gain.linearRampToValueAtTime(g._k * 0.12 * a * V, t + dt + d * 0.3); g.gain.linearRampToValueAtTime(0, t + dt + d);
      });
    },
    nod(t, x, seat, gain) { const f = 228 + seat * 9 + rnd(-5, 5); tone(t, f, 0.2 * gain * V, 0.002, rnd(0.022, 0.03), x); tone(t, f * 2.3, 0.04 * gain * V, 0.001, 0.008, x); },
    click(t, deep = 1) {                                  // a soft button, down and up
      [[0, 178, 1], [rnd(0.055, 0.07), 236, 0.5]].forEach(([dt, f, a]) => {
        tone(t + dt, f * deep * rnd(0.97, 1.03), 0.26 * a * V, 0.0015, 0.014, 0.3, 0.3, 80);
        hiss(t + dt, 1500, 4200, 0.12 * a * V, 0.0005, 0.0018, 0.3);
      });
    },
  };

  // ------------------------------------------------------------ what moves, and when
  const where = (el) => {
    const r = el.getBoundingClientRect(), st = (document.querySelector(".tb-stage") || document.body).getBoundingClientRect();
    return st.width ? (r.x + r.width / 2 - st.x) / st.width : 0.5;
  };
  const pace = () => { const s = spd(); return { soft: s ** 0.6, snap: 0.62 + 0.38 * s } };   // lighter and shorter as it speeds up
  const recent = { land: [], stamp: [], elo: [] };
  function crowd(kind, now, win) {                       // things on the same beat share the room instead of piling up
    const r = recent[kind]; while (r.length && now - r[0] > win) r.shift(); r.push(now);
    return r.length;
  }
  const faceDown = new WeakMap();

  document.addEventListener("transitionstart", (e) => {
    const el = e.target;
    if (!live() || !(el instanceof Element) || e.propertyName !== "transform") return;
    const t = ctx.currentTime, { soft, snap } = pace();
    if (el.classList.contains("tc")) {
      // only a card moving on its own gets a slide; cards moving together are heard as they are set down
      if (el._moved && el._group === 1) {
        const dur = parseFloat(getComputedStyle(el).transitionDuration) || 0.7;
        if (dur > 0.12) S.drag(t, where(el), dur, el._moved, soft);
      }
    } else if (el.classList.contains("tc-in")) {
      const card = el.parentElement, down = card.classList.contains("down");
      const was = faceDown.has(card) ? faceDown.get(card) : card.classList.contains("paper");
      faceDown.set(card, down);
      const dur = parseFloat(getComputedStyle(el).transitionDuration) || 0.6;
      if (was !== down) S.flick(t + dur * 0.42, where(card), snap);
      else if (card.classList.contains("lift")) S.knock(t, where(card), snap, soft);
    } else if (el.id === "tb-vs" && el.classList.contains("on")) S.bup(t + 0.02, where(el), soft);
  });

  document.addEventListener("animationstart", (e) => {
    const el = e.target;
    if (!live() || !(el instanceof Element) || e.pseudoElement) return;
    const t = ctx.currentTime, now = performance.now(), { soft, snap } = pace(), card = el.closest(".tc");
    const dur = parseFloat(getComputedStyle(el).animationDuration) || 0.5;
    switch (e.animationName) {
      case "tb-land": {
        const n = crowd("land", now, 300), x = where(card);
        S.pat(t, x, snap, n < 3 ? 1 : 0.35, soft * 0.5 / n ** 0.45 * (card.classList.contains("paper") ? 0.85 : 1));
        break;
      }
      case "tb-stamp": {
        const hit = t + dur * 0.4, n = crowd("stamp", now, 35);    // meets the card at its 40% keyframe
        S.stamp(hit, where(el), ["accept", "revise", "reject"].find((v) => el.classList.contains(v)), snap, soft / Math.sqrt(n));
        S.unstick(hit + dur * 0.26, where(el));
        break;
      }
      case "tb-elo-up": case "tb-elo-down": S.counter(t, where(el), e.animationName === "tb-elo-up", soft / Math.sqrt(crowd("elo", now, 35))); break;
      case "tb-pop": S.ticktock(t + 0.03, where(el)); break;
      case "tb-why": S.pencil(t, where(el)); break;
      case "tb-nod": S.nod(t + 0.02, where(el), [...document.querySelectorAll(".tb-seat")].indexOf(el.closest(".tb-seat")), soft); break;
      case "tb-tick": if (el.id === "meter-val") S.bead(t, soft); break;
    }
  });

  // the transport's own buttons click softly
  document.addEventListener("click", (e) => {
    const b = e.target.closest && e.target.closest(".lv-transport button");
    if (b && b.id !== "lv-sound" && on && start()) S.click(ctx.currentTime + 0.01);
  }, true);

  // ------------------------------------------------------------ mute
  const btn = document.getElementById("lv-sound");
  function show() {
    if (!btn) return;
    btn.setAttribute("aria-pressed", String(on));
    btn.textContent = on ? "Sound on" : "Sound off";
    btn.title = on ? "Table sounds play during replays. Click to mute." : "Muted. Click to hear the table during replays.";
  }
  btn && btn.addEventListener("click", () => {
    on = !on;
    try { localStorage.setItem("peel.sound", on ? "on" : "off"); } catch (e) {}
    if (on && start()) S.click(ctx.currentTime + 0.01, 1.1);
    show();
  });
  show();

  window.PeelSound = {
    // live.js says, every paint, whether a finished night is replaying (not a live night being followed)
    replaying(v) { replaying = !!v; if (v && on) start(); },
  };
})();
