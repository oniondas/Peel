"""Sound for the Live floor video, synthesized from scratch (no sample packs).

    python3 scripts/live_sfx.py cues.json out.wav [video_seconds]

cues.json is what scripts/record_live.mjs logs while the replay plays: a list of
{t: seconds into the video, k: kind, ...}. Every sound is built here from noise,
sines and simple filters: paper flicks off the deck, cards sliding onto felt,
rubber stamps, a riffle shuffle, a coin for the kill-test price, and a small
marimba that plays up a D-major pentatonic as hypotheses are dealt, so the
night builds into a tune. Needs only numpy.
"""
import json
import sys
import wave

import numpy as np

SR = 48000
rng = np.random.default_rng(7)


# ------------------------------------------------------------------ building blocks
def t_(dur):
    return np.arange(int(dur * SR)) / SR


def env(dur, attack=0.002, tau=0.05):
    t = t_(dur)
    return np.minimum(t / attack, 1.0) * np.exp(-np.maximum(t - attack, 0) / tau)


def onepole(x, cutoff, high=False):
    """One-pole low/high-pass. cutoff may be an array (a sweep)."""
    c = np.broadcast_to(np.asarray(cutoff, float), x.shape)
    a = np.exp(-2 * np.pi * c / SR)
    y, z = np.empty_like(x), 0.0
    for i in range(len(x)):
        z = (1 - a[i]) * x[i] + a[i] * z
        y[i] = z
    return x - y if high else y


def band(x, lo, hi):
    return onepole(onepole(x, hi), lo, high=True)


def noise(dur):
    return rng.standard_normal(int(dur * SR))


def sine(f, dur, phase=0.0):
    f = np.broadcast_to(np.asarray(f, float), (int(dur * SR),))
    return np.sin(2 * np.pi * np.cumsum(f) / SR + phase)


def norm(x, peak=1.0):
    m = np.max(np.abs(x)) or 1.0
    return x / m * peak


def mix(*parts):
    n = max(len(p) for p in parts)
    out = np.zeros(n)
    for p in parts:
        out[: len(p)] += p
    return out


def at(x, delay):
    return np.concatenate([np.zeros(int(delay * SR)), x])


# ------------------------------------------------------------------ instruments
PENTA = [0, 2, 4, 7, 9]  # D major pentatonic, from D4


def note(step, octave=0):
    k, o = step % 5, step // 5 + octave
    return 293.66 * 2 ** ((PENTA[k] + 12 * o) / 12)


def marimba(f, dur=0.9, bright=1.0):
    """Wooden bar: fundamental, a fast 4th partial, and a soft mallet tick."""
    body = sine(f, dur) * env(dur, 0.002, 0.32) + 0.35 * bright * sine(f * 3.93, dur) * env(dur, 0.001, 0.05)
    body += 0.12 * sine(f * 9.2, dur) * env(dur, 0.0005, 0.012) * bright
    tick = band(noise(0.02), 1500, 5000) * env(0.02, 0.0005, 0.004) * 0.25
    return mix(body, tick)


def felt_tap(dur=0.09, pitch=180):
    """A card landing on cloth: a soft low thump with almost no click."""
    thump = sine(pitch * np.exp(-t_(dur) * 18), dur) * env(dur, 0.001, 0.02)
    cloth = onepole(onepole(noise(dur), 700), 700) * env(dur, 0.001, 0.012) * 3.5
    return mix(thump * 0.8, cloth)


def swish(dur, f0, f1, tau=None):
    """Air pushed by a moving card: noise through a sweeping low-pass."""
    cut = np.geomspace(f0, f1, int(dur * SR))
    shape = np.sin(np.pi * np.clip(t_(dur) / dur, 0, 1)) ** 1.5
    return onepole(onepole(noise(dur), cut), cut) * shape * 2.6


def flick(bright=4200):
    """Paper edge snapping off a deck."""
    return band(noise(0.035), bright * 0.6, bright * 1.6) * env(0.035, 0.0008, 0.007)


def stamp(verdict):
    """Rubber stamp: a weighty thump, the pad's soft 'pomf', and a tiny peel as it lifts."""
    d = 0.28
    thump = sine(95 * np.exp(-t_(d) * 9) + 40, d) * env(d, 0.0015, 0.06)
    pomf = band(noise(d), 300, 1400) * env(d, 0.001, 0.025) * 0.9
    peel = at(band(noise(0.03), 2500, 7000) * env(0.03, 0.002, 0.008) * 0.25, 0.11)
    base = mix(thump * 1.1, pomf, peel)
    if verdict == "accept":
        ding = at(marimba(note(9), 0.5, 0.6) * 0.32, 0.05)          # bright B5
        return mix(base, ding)
    if verdict == "reject":
        knock = at(marimba(note(0, -1), 0.35, 0.3) * 0.35, 0.03)    # low D3, muted
        return mix(base * 1.15, knock)
    return mix(base, at(marimba(note(5), 0.4, 0.4) * 0.2, 0.05))  # revise: neutral D5


def riffle():
    """Two half-decks interleaving: a run of tiny ticks that speeds up, then the deck squared twice."""
    out = np.zeros(int(1.1 * SR))
    n, t = 34, 0.0
    for i in range(n):
        gap = 0.028 - 0.016 * np.sin(np.pi * i / n)                # fast in the middle
        t += gap * (0.85 + 0.3 * rng.random())
        c = band(noise(0.006), 2200 + 1500 * rng.random(), 7000) * env(0.006, 0.0003, 0.0012) * (0.6 + 0.4 * rng.random())
        s = int(t * SR); out[s: s + len(c)] += c
    out = mix(out, at(swish(0.25, 1200, 4000) * 0.15, 0.02))
    tail = mix(at(felt_tap(0.08, 220) * 0.7, t + 0.08), at(felt_tap(0.08, 200) * 0.55, t + 0.2))
    return mix(out, tail)


def coin():
    """A small coin set down on the table: inharmonic ring with one bounce."""
    def ring(level, dur):
        f = 2350
        parts = [(1.0, 0.18), (2.76, 0.09), (5.40, 0.05), (8.93, 0.03)]
        return level * sum(a * sine(f * r, dur, rng.random() * 6) * env(dur, 0.0005, tau) for (r, tau), a in zip(parts, [1, .6, .35, .2]))
    return mix(ring(0.5, 0.6), at(ring(0.22, 0.4), 0.11), at(felt_tap(0.05, 300) * 0.4, 0.0))


def page_flip():
    d = 0.32
    rustle = band(noise(d), 1200, 6000) * (0.6 + 0.4 * np.abs(np.sin(2 * np.pi * 23 * t_(d)))) * np.sin(np.pi * t_(d) / d) ** 2
    return mix(rustle * 0.8, at(flick(3000) * 0.8, d - 0.04))


def insight():
    """Meta-review finds a pattern: a soft two-note bell, D6 and F#6."""
    return mix(marimba(note(10), 1.2, 0.3) * 0.5, at(marimba(note(12), 1.2, 0.3) * 0.45, 0.12))


def faceoff():
    """Two cards slapped into the arena, left then right, with air rising between them."""
    L = mix(swish(0.16, 5000, 1500) * 0.5, at(felt_tap(0.09, 160), 0.13))
    R = at(mix(swish(0.16, 5000, 1500) * 0.5, at(felt_tap(0.09, 150), 0.13)), 0.09)
    rise = band(noise(0.55), 300, 1800) * np.linspace(0, 1, int(0.55 * SR)) ** 2 * np.exp(-np.linspace(0, 1, int(0.55 * SR)) * 0.5) * 0.18
    return (L, R, at(rise, 0.2))


def win(m=0):
    """Winner's chime: a rising pair that climbs the scale match by match."""
    return mix(marimba(note(5 + m % 5), 0.9) * 0.45, at(marimba(note(8 + m % 5), 1.0) * 0.5, 0.1))


def bed(dur):
    """A barely-there felt-room pad (D, A, F#) that breathes slowly under everything."""
    t = t_(dur)
    pad = sum(a * sine(f, dur, i) for i, (f, a) in enumerate([(146.83, 1), (220.0, .7), (369.99, .35), (146.83 * 1.003, .5)]))
    swell = 0.6 + 0.4 * np.sin(2 * np.pi * t / 9.0)
    fade = np.minimum(1, t / 2.5) * np.minimum(1, (dur - t) / 2.5)
    return onepole(pad, 900) * swell * fade


def discard():
    """Card flicked off toward the discard pile: a falling swish and a soft drop."""
    return mix(flick(3600) * 0.6, at(swish(0.3, 3500, 500) * 0.55, 0.02), at(felt_tap(0.12, 120) * 0.8, 0.28))


def finale():
    notes = [(0, 0), (2, .11), (3, .22), (5, .34), (7, .5), (10, .7)]
    return mix(*[at(marimba(note(s), 1.6, 0.7) * 0.42, d) for s, d in notes])


# ------------------------------------------------------------------ score
def main(cue_path, out_path, length=None):
    cues = sorted(json.load(open(cue_path)), key=lambda c: c["t"])
    end = float(length) if length else max([c["t"] for c in cues] + [1]) + 3.0
    L = np.zeros(int(end * SR)); R = np.zeros_like(L)
    last, deals, matches = {}, 0, 0
    min_gap = {"paper": 0.045, "stamp": 0.055, "deal": 0.07, "discard": 0.12, "shuffle": 1.2, "faceoff": 0.6, "coin": 0.3}

    def put(x, t, pan=0.0, gain=1.0):
        s = int(t * SR)
        if s < 0 or s >= len(L):
            return
        x = x[: len(L) - s] * gain
        L[s: s + len(x)] += x * np.sqrt((1 - pan) / 2)
        R[s: s + len(x)] += x * np.sqrt((1 + pan) / 2)

    # a few takes of each sound, so repeats are never identical
    takes = {"paper": [flick(2600 + 500 * i) for i in range(4)], "tap": [felt_tap(0.09, 170 + 15 * i) for i in range(4)],
             "deal": [swish(0.17, 6000, 1400) for _ in range(4)]}
    pick = lambda k: takes[k][rng.integers(len(takes[k]))]

    for c in cues:
        k, t = c["k"], c["t"]
        if t < 0:
            continue
        if t - last.get(k, -9) < min_gap.get(k, 0):
            continue
        last[k] = t
        # quieter when the replay is racing (many cues close together)
        busy = sum(1 for d in cues if abs(d["t"] - t) < 0.4)
        g = 1.0 if busy < 6 else 6 / busy
        if k == "paper":
            put(pick("paper") * 0.35, t, -0.55, g)
        elif k == "deal":
            pan = 0.35 if c.get("evolved") else -0.45
            put(pick("deal") * 0.45, t, pan, g)
            put(pick("tap") * 0.8, t + 0.16, pan * 0.4, g)
            n = note(deals % 11, 1 if c.get("evolved") else 0)
            put(marimba(n, 0.9, 0.8) * 0.33, t + 0.17, pan * 0.3, g)
            deals += 1
        elif k == "stamp":
            put(stamp(c.get("v")) * 0.55, t + 0.04, rng.uniform(-0.2, 0.2), g)
        elif k == "faceoff":
            l, r, rise = faceoff()
            put(l * 0.8, t, -0.5); put(r * 0.8, t, 0.5); put(rise, t, 0)
            put(win(matches), t + 0.95, 0.0, 0.9 * g)
            matches += 1
        elif k == "shuffle":
            put(riffle() * 0.7, t, 0.0, g)
        elif k == "discard":
            put(discard() * 0.7, t, 0.6, g)
        elif k == "coin":
            put(coin() * 0.55, t + 0.1, 0.2)
        elif k == "prior":
            put(page_flip() * 0.5, t, 0.3)
        elif k == "insight":
            put(insight() * 0.6, t, 0.0)
        elif k == "end":
            put(finale(), t + 0.2, 0.0)

    b = bed(len(L) / SR)
    L += b * 0.035; R += b * 0.035

    # small warm room: convolve with a short decaying noise tail
    ir_t = t_(0.45)
    ir = onepole(noise(0.45), 3500) * np.exp(-ir_t / 0.11)
    ir /= np.sqrt(np.sum(ir ** 2))
    def room(x):
        n = len(x) + len(ir)
        return np.fft.irfft(np.fft.rfft(x, n) * np.fft.rfft(ir, n), n)[: len(x)]
    L, R = L + 0.16 * room(L), R + 0.16 * room(R)

    # round off the top end so nothing hisses, then gentle bus compression
    L, R = onepole(onepole(L, 8000), 8000), onepole(onepole(R, 8000), 8000)
    # gentle bus compression and a ceiling just under full scale
    st = np.stack([L, R], 1)
    peak = np.max(np.abs(st)) or 1
    st = np.tanh(st / peak * 1.6) / np.tanh(1.6) * 0.89
    with wave.open(out_path, "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes((st * 32767).astype("<i2").tobytes())
    print(f"{len(cues)} cues -> {out_path} ({len(L) / SR:.1f}s)")


if __name__ == "__main__":
    main(*sys.argv[1:4])
