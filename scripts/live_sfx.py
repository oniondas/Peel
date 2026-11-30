"""Sound for the Live floor video, synthesized from scratch (no sample packs).

    python3 scripts/live_sfx.py cues.json out.wav [video_seconds]

cues.json is what scripts/record_live.mjs logs while the replay plays: a list of
{t: seconds into the video, k: kind, ...}.

The score is a slow, cozy groove made only of card-table sounds: a soft
riffle on the off-beats like brushes, a felt-padded pulse, a quiet kalimba
walking through Dmaj9, Bm9, Gmaj7 and A. Everything the table does lands on
that grid (snapped to the nearest sixteenth): cards slide in and their note
comes from the chord that is playing, critics press stamps softly, debates
slap two cards down on the beat, and shuffles are a real riffle and bridge.
Every hit is generated fresh with small random changes, so nothing repeats
exactly. The top end is rolled off so nothing is sharp. Needs only numpy.
"""
import json
import sys
import wave

import numpy as np

SR = 48000
BPM = 92
BEAT = 60 / BPM
SIX = BEAT / 4                     # a sixteenth
BAR = BEAT * 4
rng = np.random.default_rng(11)
rnd = lambda a, b: a + (b - a) * rng.random()


# ------------------------------------------------------------------ building blocks
def t_(dur):
    return np.arange(int(dur * SR)) / SR


def env(dur, attack=0.003, tau=0.05):
    t = t_(dur)
    return np.minimum(t / attack, 1.0) * np.exp(-np.maximum(t - attack, 0) / tau)


def onepole(x, cutoff, high=False):
    c = np.broadcast_to(np.asarray(cutoff, float), x.shape)
    a = np.exp(-2 * np.pi * c / SR)
    y, z = np.empty_like(x), 0.0
    for i in range(len(x)):
        z = (1 - a[i]) * x[i] + a[i] * z
        y[i] = z
    return x - y if high else y


def lp(x, c):                      # two poles: soft, no hiss
    return onepole(onepole(x, c), c)


def noise(dur):
    return rng.standard_normal(int(dur * SR))


def sine(f, dur, phase=0.0):
    f = np.broadcast_to(np.asarray(f, float), (int(dur * SR),))
    return np.sin(2 * np.pi * np.cumsum(f) / SR + phase)


def mix(*parts):
    n = max(len(p) for p in parts)
    out = np.zeros(n)
    for p in parts:
        out[: len(p)] += p
    return out


def at(x, delay):
    return np.concatenate([np.zeros(int(max(delay, 0) * SR)), x])


# ------------------------------------------------------------------ harmony
def hz(midi):
    return 440 * 2 ** ((midi - 69) / 12)

# one bar each: Dmaj9, Bm9, Gmaj7, A(add9). Tones low to high, as MIDI numbers.
CHORDS = [[50, 57, 61, 64, 66, 69, 73, 76], [47, 54, 57, 61, 62, 66, 69, 73],
          [43, 50, 54, 57, 62, 66, 69, 74], [45, 52, 57, 59, 61, 64, 69, 71]]


def chord_at(t):
    return CHORDS[int(t // BAR) % 4]


# ------------------------------------------------------------------ instruments (every call is a fresh take)
def kalimba(f, dur=1.1, vel=1.0):
    """Soft tine: rounded attack, warm body, a faint upper ring that dies fast."""
    d = dur * rnd(0.9, 1.1)
    body = sine(f, d, rnd(0, 6)) * env(d, 0.004, rnd(0.32, 0.42))
    ring = 0.18 * sine(f * rnd(5.9, 6.1), d) * env(d, 0.002, 0.04)
    thumb = lp(noise(0.03), 900) * env(0.03, 0.001, 0.006) * 0.5
    return lp(mix(body + ring, thumb), 3800) * vel


def felt_pat(vel=1.0, pitch=None):
    """A card pressed onto cloth: a cushioned low pat, no click."""
    d = 0.14
    p = pitch or rnd(120, 160)
    body = sine(p * np.exp(-t_(d) * rnd(10, 16)) + 40, d) * env(d, 0.004, rnd(0.03, 0.045))
    cloth = lp(noise(d), rnd(500, 750)) * env(d, 0.002, 0.02) * 3.0
    return (body * 0.5 + cloth) * vel


def brush(vel=1.0):
    """A thumb run along a deck edge: a short, soft burst of paper, like a brush on a snare."""
    d = rnd(0.05, 0.09)
    shape = np.sin(np.pi * t_(d) / d) ** rnd(1.2, 2.2)
    return lp(onepole(noise(d), 350, high=True), rnd(2200, 3400)) * shape * vel * 0.9


def card_slap(vel=1.0):
    """A card laid down with a little intent: paper snap through a soft filter plus a pat."""
    d = 0.09
    snap = lp(noise(d), rnd(1600, 2400)) * env(d, 0.002, rnd(0.012, 0.02)) * 2.2
    return mix(snap, felt_pat(0.6)) * vel


def slide(dur=None, vel=1.0, down=False):
    """A card pushed across felt: a hush that opens and closes."""
    d = dur or rnd(0.16, 0.24)
    cut = np.geomspace(*(rnd(2400, 3000), rnd(600, 900)) if down else (rnd(900, 1200), rnd(2200, 2900)), int(d * SR))
    shape = np.sin(np.pi * t_(d) / d) ** 1.6
    return lp(noise(d), cut) * shape * 2.4 * vel


def flick(vel=1.0):
    d = 0.03
    return lp(onepole(noise(d), 700, high=True), rnd(2000, 2800)) * env(d, 0.001, 0.006) * 1.6 * vel


def riffle(beats=4):
    """Riffle shuffle on the grid: two half-decks ticking through on 32nds, a soft bridge, then the deck squared."""
    n = int(beats * 8)
    out = np.zeros(int((beats * BEAT + 1.0) * SR))
    for i in range(n):
        t = max(0.0, i * SIX / 2 + rnd(-0.004, 0.004))
        v = (0.45 + 0.55 * np.sin(np.pi * (i + 0.5) / n)) * rnd(0.7, 1.0)
        d = rnd(0.008, 0.014)
        c = lp(onepole(noise(d), 600, high=True), rnd(2000, 3000)) * env(d, 0.0005, 0.003) * v * 1.5
        s = int(t * SR); out[s: s + len(c)] += c
    bridge = at(slide(BEAT * 0.9, 0.7), beats * BEAT - BEAT * 0.5)
    squared = mix(at(felt_pat(0.8), beats * BEAT + SIX * 2), at(felt_pat(0.6), beats * BEAT + SIX * 3))
    return mix(out, bridge, squared)


def page(vel=1.0):
    d = 0.3
    rust = lp(onepole(noise(d), 500, high=True), 2600) * (0.55 + 0.45 * np.abs(np.sin(2 * np.pi * rnd(16, 24) * t_(d)))) * np.sin(np.pi * t_(d) / d) ** 2
    return rust * 1.4 * vel


def chips(vel=1.0):
    """Two clay poker chips set down: a warm little clack, then a second."""
    def clack():
        d = 0.06
        f = rnd(1100, 1400)
        return lp(sine(f, d, rnd(0, 6)) * env(d, 0.0008, 0.012) + lp(noise(d), 2500) * env(d, 0.0005, 0.004), 3000)
    return mix(clack(), at(clack() * 0.7, SIX * 0.5)) * vel


# ------------------------------------------------------------------ score
def main(cue_path, out_path, length=None):
    cues = sorted(json.load(open(cue_path)), key=lambda c: c["t"])
    end = float(length) if length else max([c["t"] for c in cues] + [1]) + 3.0
    n = int(end * SR)
    L = np.zeros(n); R = np.zeros(n)

    def put(x, t, pan=0.0, gain=1.0):
        s = int(t * SR)
        if s < 0 or s >= n:
            return
        x = x[: n - s] * gain
        L[s: s + len(x)] += x * np.sqrt((1 - pan) / 2)
        R[s: s + len(x)] += x * np.sqrt((1 + pan) / 2)

    first = max(0.0, min(c["t"] for c in cues) - BEAT) if cues else 0.0
    finale = next((c["t"] for c in cues if c["k"] == "end"), end)
    grid0 = first                                   # the groove starts a beat before the first thing happens
    snap = lambda t: grid0 + round((t - grid0) / SIX) * SIX
    groove_end = snap(finale) + BAR

    # ---- the groove
    swing = SIX * 0.12
    t, i = grid0, 0
    while t < min(groove_end, end - 0.5):
        step = i % 16
        fade = min(1.0, (t - grid0) / (BAR * 0.75) + 0.25)
        st = t + (swing if step % 2 else 0) + rnd(-0.004, 0.004)
        if step % 2 == 1:                                    # off-sixteenths: soft brushes
            put(brush(rnd(0.10, 0.16)), st, rnd(-0.3, 0.3), fade)
        if step % 4 == 2:                                    # off-beats a touch stronger
            put(brush(rnd(0.2, 0.26)), st, rnd(-0.2, 0.2), fade)
        if step in (0, 8) or (step == 10 and rng.random() < 0.35):
            put(felt_pat(rnd(0.32, 0.4), rnd(70, 85)), st, 0, fade)        # padded pulse on 1 and 3
        if step in (4, 12):
            put(card_slap(rnd(0.16, 0.22)), st, rnd(-0.1, 0.1), fade)       # a card laid down on 2 and 4
        if step % 4 == 0:                                    # quiet kalimba walking the chord
            ch = chord_at(t - grid0)
            pick = [0, 3, 1, 4][(step // 4)] if rng.random() < 0.8 else rng.integers(2, 6)
            put(kalimba(hz(ch[pick] + 12), 1.2, rnd(0.07, 0.1)), st + 0.01, rnd(-0.25, 0.25), fade)
        t += SIX; i += 1
    # a warm bed under it: the chord's low tones, very quiet, breathing with the bar
    for b in range(int((groove_end - grid0) / BAR) + 1):
        tb = grid0 + b * BAR
        if tb >= end - 0.5:
            break
        ch = chord_at(tb - grid0 + 0.01)
        d = min(BAR + 0.6, end - tb)
        pad = sum(sine(hz(m), d, rnd(0, 6)) * a for m, a in zip(ch[:3], (1, .6, .4)))
        pad = lp(pad, 700) * np.sin(np.pi * np.clip(t_(d) / d, 0, 1)) ** 0.8 * 0.035
        put(pad, tb, 0)

    # ---- the table, on the grid
    used = {}                                                  # one sound of a kind per sixteenth
    deals, matches = 0, 0

    def slot(t, kind, spread=2):
        s = snap(t)
        for k in range(spread + 1):
            key = (kind, round((s + k * SIX - grid0) / SIX))
            if key not in used:
                used[key] = True
                return s + k * SIX
        return None

    for c in cues:
        k, t = c["k"], c["t"]
        if t < 0:
            continue
        busy = sum(1 for d in cues if abs(d["t"] - t) < 0.5)
        g = 1.0 if busy < 5 else (5 / busy) ** 0.7
        if k == "paper":
            s = slot(t, "paper", 1)
            if s is not None:
                put(flick(rnd(0.3, 0.45)), s, rnd(-0.7, -0.4), g)
        elif k == "deal":
            s = slot(t, "deal", 3)
            if s is None:
                continue
            pan = 0.35 if c.get("evolved") else -0.4
            put(slide(None, 0.55), s - 0.12, pan, g)
            put(felt_pat(0.55), s, pan * 0.5, g)
            ch = chord_at(s - grid0)
            tone = ch[3 + deals % 5] + (12 if c.get("evolved") else 0)
            put(kalimba(hz(tone), 1.3, 0.42), s + 0.005, pan * 0.4, g)
            deals += 1
        elif k == "stamp":
            s = slot(t + c.get("j", 0) * SIX, "stamp", 2)
            if s is None:
                continue
            ch = chord_at(s - grid0)
            tone = {"accept": ch[6], "reject": ch[1], "revise": ch[4]}.get(c.get("v"), ch[4])
            put(felt_pat(rnd(0.5, 0.65)), s, rnd(-0.25, 0.25), g)
            put(kalimba(hz(tone), 0.9, 0.24 if c.get("v") != "reject" else 0.3), s + 0.004, rnd(-0.2, 0.2), g)
        elif k == "faceoff":
            s = slot(t, "faceoff", 4)
            if s is None:
                continue
            put(card_slap(0.75), s, -0.5, g); put(card_slap(0.75), s + SIX * 2, 0.5, g)
            ch = chord_at(s + BEAT - grid0)
            up = matches % 3
            put(kalimba(hz(ch[4 + up]), 1.2, 0.36), s + BEAT * 2, 0, g)
            put(kalimba(hz(ch[5 + up]), 1.3, 0.34), s + BEAT * 2 + SIX, 0, g)
            matches += 1
        elif k == "shuffle":
            s = slot(t, "shuffle", 0)
            put(riffle(4) * 0.85, s, 0, 1.0)
        elif k == "discard":
            s = slot(t, "discard", 2)
            if s is not None:
                put(slide(0.26, 0.6, down=True), s - 0.1, 0.6, g); put(felt_pat(0.6, 110), s + SIX, 0.6, g)
        elif k == "coin":
            s = slot(t, "coin", 2)
            if s is not None:
                put(chips(0.42), s, 0.25)
        elif k == "prior":
            s = slot(t, "prior", 2)
            if s is not None:
                put(page(0.6), s - 0.08, 0.3)
        elif k == "insight":
            s = slot(t, "insight", 4)
            if s is not None:
                ch = chord_at(s - grid0)
                for j, m in enumerate(ch[4:8]):
                    put(kalimba(hz(m), 1.2, 0.26), s + j * SIX, rnd(-0.3, 0.3))
        elif k == "end":
            s = snap(t)
            for j, m in enumerate([62, 66, 69, 73, 74, 78]):     # a last Dmaj9 run
                put(kalimba(hz(m), 1.8, 0.4), s + j * SIX * 1.5, (j - 2.5) * 0.12)
            put(felt_pat(0.6, 75), s, 0)

    # small warm room
    ir = lp(noise(0.5), 2500) * np.exp(-t_(0.5) / 0.13)
    ir /= np.sqrt(np.sum(ir ** 2))
    def room(x):
        m = len(x) + len(ir)
        return np.fft.irfft(np.fft.rfft(x, m) * np.fft.rfft(ir, m), m)[: len(x)]
    L, R = L + 0.22 * room(L), R + 0.22 * room(R)

    # roll off rumble below ~65 Hz and everything sharp above ~5 kHz, then level to about -18 LUFS-ish RMS
    L, R = [lp(onepole(onepole(x, 65, high=True), 65, high=True), 5200) for x in (L, R)]
    st = np.stack([L, R], 1)
    loud = np.sqrt(np.mean(st[np.abs(st).max(1) > 1e-4] ** 2)) or 1
    st *= 0.09 / loud
    st = np.tanh(st * 1.2) / 1.2                                # only touches the rare peak
    st = np.clip(st, -0.95, 0.95)
    with wave.open(out_path, "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes((st * 32767).astype("<i2").tobytes())
    print(f"{len(cues)} cues on a {BPM} bpm grid -> {out_path} ({n / SR:.1f}s)")


if __name__ == "__main__":
    main(*sys.argv[1:4])
