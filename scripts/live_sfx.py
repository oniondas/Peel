"""Sound for the Live floor video, synthesized from scratch (no sample packs, no music).

    python3 scripts/live_sfx.py cues.json out.wav [video_seconds]

cues.json is what scripts/record_live.mjs collects while it renders: every movement
on the table with the exact time it starts and ends, {t: seconds into the video,
k: kind, x, y: place on the table, ...}.

It is close-up table foley, one small sound per thing that moves, placed on the
frame where it moves: a card dragging over felt for as long as it slides, a pat as
it settles, a paper flick when it turns over, a rubber stamp on the frame it hits
the card and a quieter tick as it lifts, a soft wooden knock for a ruling, counter
ticks for Elo and tokens. There is no beat and no bed of music; between movements
there is only a faint room tone. Nothing sweeps or swells. Every sound is generated
fresh with small random changes in pitch, weight and length, so no two are the
same, and everything gets lighter as the replay speeds up. Needs only numpy.
"""
import json
import sys
import wave

import numpy as np

SR = 48000
rng = np.random.default_rng(23)


def rnd(a, b):
    return a + (b - a) * rng.random()


# ------------------------------------------------------------------ building blocks
def t_(dur):
    return np.arange(max(1, int(dur * SR))) / SR


def env(dur, attack, decay):
    """Rounded attack, exponential decay (seconds)."""
    t = t_(dur)
    return np.sin(np.minimum(t / attack, 1.0) * np.pi / 2) ** 2 * np.exp(-np.maximum(t - attack, 0) / decay)


def band(dur, lo, hi, order=2):
    """Noise with a smooth band shape, made in the frequency domain. RMS 1."""
    n = max(64, int(dur * SR))
    spec = np.fft.rfft(rng.standard_normal(n))
    f = np.maximum(np.fft.rfftfreq(n, 1 / SR), 1.0)
    spec *= 1 / np.sqrt(1 + (lo / f) ** (2 * order)) / np.sqrt(1 + (f / hi) ** (2 * order))
    x = np.fft.irfft(spec, n)
    return x / (np.sqrt(np.mean(x ** 2)) + 1e-12)


def lowpass(x, hi, lo=0.0, order=2):
    n = len(x)
    f = np.maximum(np.fft.rfftfreq(n, 1 / SR), 1.0)
    g = 1 / np.sqrt(1 + (f / hi) ** (2 * order))
    if lo:
        g = g / np.sqrt(1 + (lo / f) ** (2 * order))
    return np.fft.irfft(np.fft.rfft(x) * g, n)


def tone(f0, dur, drop=0.0, rate=30.0):
    """Sine that starts `drop` (a fraction) above f0 and settles onto it."""
    t = t_(dur)
    f = f0 * (1 + drop * np.exp(-t * rate))
    return np.sin(2 * np.pi * np.cumsum(f) / SR + rnd(0, 0.4))


def mix(*parts):
    out = np.zeros(max(len(p) for p in parts))
    for p in parts:
        out[: len(p)] += p
    return out


def at(x, delay):
    return np.concatenate([np.zeros(int(max(delay, 0) * SR)), x])


# ------------------------------------------------------------------ the sounds (every call is a fresh take)
def pat(weight=1.0, paper=False, pile=False, snap=1.0, body=1.0):
    """A card set down on felt: the soft give of the cloth and the paper meeting it. No kick, no boom:
    the low part barely moves in pitch and dies in a few centiseconds. body=0 leaves only cloth and paper."""
    d = 0.14
    f0 = rnd(150, 190) * (1.15 if paper else 1.0)
    give = tone(f0, d, drop=rnd(0.08, 0.16), rate=60) * env(d, 0.005, rnd(0.016, 0.024) * snap)
    paper_ = band(d, rnd(380, 460), rnd(1500, 1900) * (1.2 if pile else 1.0)) * env(d, 0.002, rnd(0.008, 0.013) * snap)
    cloth = band(d, 160, 700) * env(d, 0.004, rnd(0.022, 0.032) * snap)
    return (give * 0.32 * body + paper_ * 0.3 + cloth * 0.34) * weight * (0.85 if paper else 1.0)


def drag(dur, dist, paper=False):
    """A single card pushed over felt for exactly as long as it moves: a low, close brush of fibre that
    fades with the card's speed. Kept dark and quiet so it never reads as air rushing past."""
    n = int(dur * SR)
    x = band(dur, rnd(240, 300), rnd(1100, 1400) * (1.1 if paper else 1.0))
    grain = 1 + lowpass(rng.standard_normal(n), rnd(40, 70))[:n] * 9   # fibre catching, slow and uneven
    u = np.arange(n) / n
    speed = (1 - u) ** 1.4
    return x[:n] * np.clip(grain, 0.2, 1.8) * speed * np.minimum(u * dur / 0.02, 1.0) * min(1.0, dist / 0.35) ** 0.5


def flick(snap=1.0):
    """A card turned over: the flex of the paper, then its edge."""
    d = 0.07
    flex = band(d, 240, 900) * env(d, 0.008, 0.016 * snap) * 0.5
    edge = at(band(0.03, 1100, rnd(3400, 4200)) * env(0.03, 0.002, rnd(0.006, 0.009) * snap), rnd(0.006, 0.012))
    return mix(flex, edge)


def stamp(verdict="revise", weight=1.0, snap=1.0):
    """A rubber stamp pressed onto a card on felt: low thud, the wooden handle, the inked rubber."""
    d = 0.2
    deep = {"reject": 0.88, "accept": 1.1}.get(verdict, 1.0)
    thud = tone(rnd(84, 100) * deep, d, drop=rnd(0.6, 1.0), rate=rnd(50, 70)) * env(d, 0.003, rnd(0.04, 0.055) * snap)
    wood = sum(tone(f * deep * rnd(0.96, 1.04), d) * env(d, 0.001, dec * snap) * a
               for f, dec, a in ((212, 0.024, 0.5), (347, 0.016, 0.3), (590, 0.009, 0.14)))
    ink = band(d, 260, rnd(1300, 1700)) * env(d, 0.002, rnd(0.016, 0.024) * snap)
    return (thud * 0.9 + wood * 0.45 + ink * 0.3) * weight


def unstick():
    """The stamp lifting off the ink."""
    d = 0.03
    return band(d, 1500, rnd(3800, 4800)) * env(d, 0.0025, rnd(0.004, 0.006))


def knock(snap=1.0):
    """A ruling: one soft knock of wood on wood."""
    d = 0.22
    f = rnd(355, 405)
    body = sum(tone(f * r * rnd(0.985, 1.015), d) * env(d, 0.0015, dec * snap) * a
               for r, dec, a in ((1, 0.05, 1.0), (2.71, 0.022, 0.32), (5.2, 0.009, 0.1)))
    tap = band(0.012, 800, 3200) * env(0.012, 0.0008, 0.002) * 0.5
    return lowpass(mix(body, tap), 3600)


def bup():
    """The 'vs' badge popping up between two cards."""
    d = 0.12
    return tone(rnd(165, 185), d, drop=0.45, rate=40) * env(d, 0.006, rnd(0.03, 0.04))


def counter(up=True):
    """One wheel of a mechanical counter turning over."""
    d = 0.05
    f = rnd(880, 980) if up else rnd(600, 670)
    return mix(tone(f, d) * env(d, 0.001, rnd(0.008, 0.012)) * 0.6, band(0.01, 1400, 4800) * env(0.01, 0.0006, 0.002) * 0.7)


def bead():
    """A token counted: one wooden bead touching the next."""
    d = 0.04
    f = rnd(1500, 1900)
    return mix(tone(f, d) * env(d, 0.0008, rnd(0.005, 0.008)), tone(f * 2.4, d) * env(d, 0.0005, 0.003) * 0.25)


def ticktock():
    """The hours on a kill-test tag."""
    def one(f):
        d = 0.05
        return mix(tone(f * rnd(0.97, 1.03), d) * env(d, 0.0008, 0.009), band(0.008, 1800, 5200) * env(0.008, 0.0005, 0.0016) * 0.8)
    return mix(one(1750), at(one(1320) * 0.8, rnd(0.125, 0.14)))


def pencil():
    """A card struck off: two short pencil strokes."""
    def stroke(d):
        n = int(d * SR)
        scratch = 1 + 0.9 * lowpass(rng.standard_normal(n), rnd(160, 240)) * 7
        return band(d, 900, rnd(3000, 3600))[:n] * np.clip(scratch, 0, 2.5) * np.sin(np.pi * np.arange(n) / n) ** 0.7
    return mix(stroke(rnd(0.05, 0.065)), at(stroke(rnd(0.04, 0.05)) * 0.8, rnd(0.085, 0.1)))


def tok(seat=0):
    """An agent leaning in to speak: a low knuckle on the table edge, a little different at every seat."""
    d = 0.1
    f = 228 + seat * 9 + rnd(-5, 5)
    return lowpass(mix(tone(f, d) * env(d, 0.002, rnd(0.022, 0.03)), tone(f * 2.3, d) * env(d, 0.001, 0.008) * 0.2), 1800)


def switch(deep=1.0):
    """A soft button: down, and up again."""
    def half(f, g):
        d = 0.05
        return mix(tone(f * deep * rnd(0.97, 1.03), d, drop=0.3, rate=80) * env(d, 0.0015, 0.014), band(0.008, 1500, 4200) * env(0.008, 0.0005, 0.0018) * 0.45) * g
    return mix(half(178, 1.0), at(half(236, 0.5), rnd(0.055, 0.07)))


# ------------------------------------------------------------------ putting them on the frames
def main(cue_path, out_path, length=None):
    cues = sorted(json.load(open(cue_path)), key=lambda c: c["t"])
    end = float(length) if length else max([c["t"] for c in cues] + [1]) + 2.0
    n = int(end * SR)
    L, R = np.zeros(n), np.zeros(n)

    def put(x, t, where=0.5, gain=1.0):
        s = int(round(t * SR))
        if s < 0 or s >= n:
            return
        x = x[: n - s] * gain * 10 ** (rnd(-1.5, 1.5) / 20)       # no two hits the same weight
        pan = float(np.clip((where - 0.5) * 1.3, -0.65, 0.65))
        L[s: s + len(x)] += x * np.sqrt((1 - pan) / 2)
        R[s: s + len(x)] += x * np.sqrt((1 + pan) / 2)

    # how fast the replay is running at each moment, read off the length of the card slides (0.7 s at 1x)
    tempo = [(c["t"], min(1.0, c["dur"] / 700)) for c in cues if c["k"] == "move"]

    def pace(t):
        best = min(tempo, key=lambda p: abs(p[0] - t)) if tempo else (0, 1.0)
        return best[1]

    def crowd(c, window=0.035):
        """Things that happen on the same frame share the room instead of piling up."""
        same = sum(1 for d in cues if d["k"] == c["k"] and abs(d["t"] - c["t"]) < window)
        return 1 / np.sqrt(same)

    ends = {c["id"]: c for c in cues if c["k"] in ("stop", "cancel")}
    counts = {}
    for c in cues:
        k, t, x = c["k"], c["t"], c.get("x", 0.5)
        sp = pace(t)                                              # 1 at 1x, 0.35 at 8x, 0.125 at 64x
        soft = sp ** 0.3                                          # lighter as it speeds up
        snap = 0.62 + 0.38 * sp ** 0.5                            # and shorter
        g = crowd(c) * soft
        counts[k] = counts.get(k, 0) + 1
        if k == "move":
            e = ends.get(c["id"])
            if not e:
                continue
            dist = float(np.hypot(e["x"] - c["x"], (e["y"] - c["y"]) * 0.56))
            dur = e["t"] - t
            if dist < 0.03 or dur < 0.03:
                continue                                          # the pile breathing, not a card travelling
            # Only a card moving on its own gets a slide. When several move together (dealing, re-sorting),
            # each is heard only as it is set down, so a group never turns into a wash of noise.
            solo = not any(d["k"] == "move" and d is not c and abs(d["t"] - t) < 0.15 and d["id"] in ends
                           and np.hypot(ends[d["id"]]["x"] - d["x"], ends[d["id"]]["y"] - d["y"]) > 0.03 for d in cues)
            if solo and dur > 0.12:
                put(drag(dur, dist, c.get("paper")), t, (x + e["x"]) / 2, 0.06 * soft)
        elif k == "land":
            pile = x < 0.14 or x > 0.86
            near = sum(1 for d in cues if d["k"] == "land" and abs(d["t"] - t) < 0.3)
            put(pat(1.0, c.get("paper"), pile, snap, body=1.0 if near < 3 else 0.35), t, x, 0.5 * g / max(1, near) ** 0.45)
        elif k == "flip":
            put(flick(snap), t + c["dur"] / 1000 * 0.42, x, 0.2 * g)   # the card is edge-on just before half way
        elif k == "stamp":
            hit = t + c["dur"] / 1000 * 0.4                        # tb-stamp meets the card at its 40% keyframe
            put(stamp(c.get("verdict"), 1.0, snap), hit, x, 0.46 * g)
            put(unstick(), hit + c["dur"] / 1000 * 0.26, x, 0.09 * g)
        elif k == "win":
            put(knock(snap), t, x, 0.3 * g)
        elif k == "vs":
            put(bup(), t + 0.02, x, 0.3 * g)
        elif k == "elo":
            put(counter(c.get("up")), t, x, 0.085 * g)
        elif k == "tok":
            put(bead(), t, 0.72, 0.05 * g)
        elif k == "tag":
            put(ticktock(), t + 0.03, x, 0.2)
        elif k == "why":
            put(pencil(), t, x, 0.12)
        elif k == "nod":
            put(tok(c.get("seat", 0)), t + 0.02, x, 0.2 * g)
        elif k == "switch":
            put(switch(), t, 0.3, 0.26)
        elif k == "tab":
            put(switch(0.85), t, 0.25, 0.26)

    # a small, soft room around the table
    ir = band(0.22, 200, 2600) * np.exp(-t_(0.22) / 0.05)
    ir = np.concatenate([np.zeros(int(0.007 * SR)), ir / np.sqrt(np.sum(ir ** 2))])

    def room(x):
        m = len(x) + len(ir)
        return np.fft.irfft(np.fft.rfft(x, m) * np.fft.rfft(ir, m), m)[: len(x)]
    L, R = L + 0.16 * room(L), R + 0.16 * room(R)

    st = np.stack([lowpass(x, 7500, lo=45) for x in (L, R)], 1)
    st *= 0.56 / np.quantile(np.abs(st[np.abs(st).max(1) > 1e-5]), 0.9995)
    # room tone, so the gaps are quiet rather than digitally empty
    hush = np.stack([lowpass(rng.standard_normal(n), 420, lo=60) for _ in range(2)], 1)
    fade = np.minimum(1, np.minimum(np.arange(n), n - np.arange(n)) / (0.4 * SR))[:, None]
    st += hush / np.sqrt(np.mean(hush ** 2)) * 0.0022 * fade
    st = np.tanh(st * 1.15) / 1.15                               # only rounds the rare peak
    with wave.open(out_path, "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes((np.clip(st, -0.98, 0.98) * 32767).astype("<i2").tobytes())
    print(f"{sum(counts.values())} sounds over {n / SR:.1f}s -> {out_path}  " + " ".join(f"{k}:{v}" for k, v in sorted(counts.items())))


if __name__ == "__main__":
    main(*sys.argv[1:4])
