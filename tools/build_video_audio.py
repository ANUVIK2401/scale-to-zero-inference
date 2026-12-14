"""Synthesize video/public/score.wav: a short score plus sound effects for the demo video.

Everything is generated here from math and a seeded RNG, so the file is original,
license-free and byte-identical between runs. Event times come from
video/src/timing.json, the same file the video's animations read, so sound and
picture cannot drift apart.
"""

from __future__ import annotations

import argparse
import json
import math
import random
import sys
import wave
from array import array
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parent.parent
SR = 32000
BPM = 96
BEAT = 60 / BPM
CHORD_SECONDS = 4 * BEAT * 2  # two bars per chord
PEAK = 0.89

# midi notes: pad voicing and bass root for Am9, Fmaj7, C, Em
PADS = [[57, 60, 64, 67, 71], [53, 57, 60, 64], [55, 60, 64, 67], [55, 59, 64, 67]]
ROOTS = [45, 41, 48, 40]

Win = list[tuple[float, float]]


def hz(midi: float) -> float:
    return 440.0 * 2 ** ((midi - 69) / 12)


def win(t: float, pts: Win) -> float:
    """Piecewise-linear gain envelope over absolute seconds."""
    if t <= pts[0][0]:
        return pts[0][1]
    for (t0, g0), (t1, g1) in zip(pts, pts[1:]):
        if t <= t1:
            return g0 if t1 == t0 else g0 + (g1 - g0) * (t - t0) / (t1 - t0)
    return pts[-1][1]


class Mix:
    """Stereo float buffer with note-level mixing."""

    def __init__(self, seconds: float) -> None:
        self.n = int(seconds * SR)
        self.l = [0.0] * self.n
        self.r = [0.0] * self.n
        self.rng = random.Random(2026)

    def add(self, t: float, samples: list[float], gain: float = 1.0, pan: float = 0.0) -> None:
        if gain <= 0.0:
            return
        start = int(t * SR)
        if start >= self.n or start + len(samples) <= 0:
            return
        gl = gain * math.cos((pan + 1) * math.pi / 4)
        gr = gain * math.sin((pan + 1) * math.pi / 4)
        lo = max(0, -start)
        hi = min(len(samples), self.n - start)
        l, r = self.l, self.r
        for i in range(lo, hi):
            v = samples[i]
            l[start + i] += v * gl
            r[start + i] += v * gr

    def noise(self, seconds: float) -> list[float]:
        rnd = self.rng.random
        return [rnd() * 2 - 1 for _ in range(int(seconds * SR))]


def tone(freq: float, seconds: float, attack: float = 0.005, decay: float = 0.15, harm: tuple[float, ...] = (1.0,)) -> list[float]:
    n = int(seconds * SR)
    w = 2 * math.pi * freq / SR
    a = max(1, int(attack * SR))
    tau = max(1.0, decay * SR)
    return [
        min(1.0, i / a) * math.exp(-i / tau) * sum(h * math.sin(w * (k + 1) * i) for k, h in enumerate(harm))
        for i in range(n)
    ]


def glide(f0: float, f1: float, seconds: float, shape: float = 1.0, level: float = 1.0) -> list[float]:
    """Sine sweep from f0 to f1 (exponential), with a fade in and out."""
    n = int(seconds * SR)
    out: list[float] = []
    ph = 0.0
    for i in range(n):
        x = i / max(1, n - 1)
        f = f0 * (f1 / f0) ** (x**shape)
        ph += 2 * math.pi * f / SR
        env = min(1.0, x / 0.08, (1 - x) / 0.2)
        out.append(math.sin(ph) * env * level)
    return out


def pad(freq: float, seconds: float) -> list[float]:
    n = int(seconds * SR)
    w = 2 * math.pi * freq / SR
    w2 = w * 1.004
    out = []
    for i in range(n):
        x = i / n
        env = min(1.0, x / 0.25, (1 - x) / 0.35)
        out.append((math.sin(w * i) + 0.55 * math.sin(w2 * i * 2) + 0.2 * math.sin(w * i * 3)) * env)
    return out


def kick(seconds: float = 0.28, f0: float = 130.0, f1: float = 42.0) -> list[float]:
    n = int(seconds * SR)
    ph = 0.0
    out = []
    for i in range(n):
        x = i / n
        f = f1 + (f0 - f1) * math.exp(-x * 11)
        ph += 2 * math.pi * f / SR
        out.append(math.sin(ph) * math.exp(-x * 5.5) * min(1.0, i / 40))
    return out


def burst(mix: Mix, seconds: float, decay: float, bright: float = 0.5) -> list[float]:
    """Noise burst with a one-pole lowpass; `bright` 0..1 sets the cutoff."""
    n = mix.noise(seconds)
    out = []
    y = 0.0
    k = 0.02 + bright * 0.9
    tau = decay * SR
    for i, v in enumerate(n):
        y += k * (v - y)
        out.append(y * math.exp(-i / tau))
    return out


def whoosh(mix: Mix, seconds: float) -> list[float]:
    n = mix.noise(seconds)
    out = []
    y = 0.0
    total = len(n)
    for i, v in enumerate(n):
        x = i / total
        k = 0.02 + 0.6 * math.sin(math.pi * x) ** 2
        y += k * (v - y)
        out.append(y * math.sin(math.pi * x) ** 1.4)
    return out


def scene_starts(timing: dict) -> dict[str, float]:
    t = 0.0
    out: dict[str, float] = {}
    for s in timing["scenes"]:
        out[s["id"]] = t
        t += s["dur"]
    return out


def total_seconds(timing: dict) -> float:
    return float(sum(s["dur"] for s in timing["scenes"]))


def chord_index(t: float, slam: float, tension: tuple[float, float]) -> int:
    if tension[0] <= t < tension[1]:
        return 0
    if t >= slam and t < slam + CHORD_SECONDS:
        return 2
    return int(t // CHORD_SECONDS) % 4


def render(timing: dict, seconds: float | None = None, music: bool = True) -> Mix:
    """Build the whole mix. `seconds` limits scheduling (used by tests).

    music=False writes the sound effects only, for use under an external track."""
    total = total_seconds(timing)
    limit = total if seconds is None else min(seconds, total)
    mix = Mix(limit)
    S = scene_starts(timing)
    EV = timing["ev"]
    live: Callable[[float], bool] = lambda t: t < limit
    if not music:
        sfx(mix, timing, scene_starts(timing), limit)
        return mix

    hook, arch, rel, cold, thr, cost, end = (S[k] for k in ("hook", "arch", "reliability", "cold", "throughput", "cost", "end"))
    K = scales(timing)
    lock = hook + EV["hook"]["stamp"] * K["hook"]
    slam = rel + EV["reliability"]["slam"] * K["reliability"]
    tension = (rel, slam)

    pad_gain: Win = [
        (0, 0.0), (0.5, 0.5), (lock - 0.05, 0.5), (lock, 0.0), (lock + 0.7, 0.0), (lock + 1.1, 0.45),
        (rel, 0.55), (rel + 0.2, 0.34), (slam - 0.02, 0.34), (slam, 0.95), (cold, 0.6),
        (thr, 0.7), (cost, 0.45), (end, 0.5), (total - 1.8, 0.45), (total, 0.0),
    ]
    bass_gain: Win = [
        (arch - 0.01, 0.0), (arch, 0.45), (rel - 0.01, 0.55), (rel, 0.0), (slam, 0.75),
        (cost, 0.7), (cost + 0.5, 0.3), (end, 0.3), (total - 2, 0.0),
    ]

    # pad: one chord per two bars
    t = 0.0
    while t < limit:
        idx = chord_index(t, slam, tension)
        # The pad has its own attack. Sampling the fade at zero dropped the entire first chord.
        g = win(t + 0.5, pad_gain)
        if g > 0:
            for k, m in enumerate(PADS[idx]):
                mix.add(t, pad(hz(m), CHORD_SECONDS + 0.4), 0.115 * g, pan=-0.5 + 0.25 * k)
        t += CHORD_SECONDS

    # A midrange piano figure stays audible on small speakers between bass pulses.
    for beat in range(math.ceil((min(limit, total - 2) - 0.08) / BEAT)):
        at = 0.08 + beat * BEAT
        chord = PADS[chord_index(at, slam, tension)]
        degree = (0, 2, 1, 3, 2, 1, 3, 2)[beat % 8]
        note = chord[degree] + (12 if beat % 8 in (1, 3, 6) else 0)
        gain = 0.21 if at < arch else 0.145
        if at >= end:
            gain *= (total - 2 - at) / (total - 2 - end)
        mix.add(at, tone(hz(note), 2.4, 0.012, 0.46, (1.0, 0.32, 0.09)), gain,
                pan=0.18 if beat % 2 else -0.18)

    # bass: eighth-note pulse on the chord root
    t = arch
    while live(t) and t < total - 2:
        g = win(t, bass_gain)
        if g > 0:
            idx = chord_index(t, slam, tension)
            mix.add(t, tone(hz(ROOTS[idx]), 0.3, 0.004, 0.11, (1.0, 0.35)), 0.34 * g)
        t += BEAT / 2

    # kick on the beat while the system is working (architecture, cold, throughput)
    for a, b in ((arch + EV["arch"]["scaleUp"][0] * K["arch"], rel), (cold, cost)):
        t = a
        while live(t) and t < b:
            mix.add(t, kick(), 0.46)
            t += BEAT

    # hats on the off-beat
    for a, b in ((arch + EV["arch"]["drainStart"] * K["arch"], rel), (cold, cost)):
        t = a + BEAT / 2
        while live(t) and t < b:
            mix.add(t, burst(mix, 0.05, 0.012, 0.95), 0.1, pan=0.3)
            t += BEAT

    # heartbeat under the fault runs: lub-dub every two beats, fading at the slam
    t = rel + 0.4
    while live(t) and t < slam - 0.5:
        mix.add(t, kick(0.22, 95, 38), 0.42)
        mix.add(t + 0.22, kick(0.2, 85, 36), 0.26)
        t += BEAT * 2

    # arpeggio: chord tones an octave up, eighths; rising line under the throughput curve
    def arp(a: float, b: float, base_gain: float, rising: bool) -> None:
        t = a
        i = 0
        while live(t) and t < b:
            idx = chord_index(t, slam, tension)
            tones = [m + 12 for m in PADS[idx]]
            step = int((t - a) / (BEAT / 2))
            m = tones[step % len(tones)] + (12 if rising and step > 6 else 0) + (step // 5 if rising else 0)
            mix.add(t, tone(hz(m), 0.34, 0.003, 0.09, (1.0, 0.3, 0.1)), base_gain, pan=0.45 if i % 2 else -0.45)
            t += BEAT / 2
            i += 1

    arp(arch + EV["arch"]["scaleUp"][1] * K["arch"], rel, 0.12, False)
    arp(cold, thr, 0.1, False)
    arp(thr, cost, 0.12, True)

    # tail chord: resolve on the repo card
    if live(end + 1.0):
        for k, m in enumerate(PADS[2]):
            mix.add(end + 0.3, tone(hz(m - 12), 4.5, 0.05, 1.6, (1.0, 0.4)), 0.12, pan=-0.4 + 0.27 * k)

    sfx(mix, timing, S, limit)
    return mix


def tick(mix: Mix, t: float, f: float = 1800.0, gain: float = 0.16, pan: float = 0.0) -> None:
    mix.add(t, tone(f, 0.05, 0.001, 0.012, (1.0, 0.5)), gain, pan)


def ping(mix: Mix, t: float, midi: float, gain: float = 0.3, long: bool = False) -> None:
    mix.add(t, tone(hz(midi), 1.3 if long else 0.6, 0.002, 0.35 if long else 0.16, (1.0, 0.45, 0.2)), gain)


def thud(mix: Mix, t: float, gain: float = 0.7, deep: bool = False) -> None:
    mix.add(t, kick(0.5 if deep else 0.3, 110 if deep else 150, 30 if deep else 44), gain)
    mix.add(t, burst(mix, 0.12, 0.03, 0.4), gain * 0.25)


def scales(timing: dict) -> dict[str, float]:
    """Real seconds per design second for each scene (events in timing.json are design time)."""
    return {s["id"]: s.get("scale", s["dur"] / s["design"]) for s in timing["scenes"]}


def sfx(mix: Mix, timing: dict, S: dict[str, float], limit: float) -> None:
    EV = timing["ev"]
    K = scales(timing)
    ok = lambda t: t < limit - 0.02
    d = json.loads((ROOT / "video/src/data.json").read_text())

    def at(scene: str, design: float) -> float:
        return S[scene] + design * K[scene]

    # Quiet accents on chapter changes.
    for s in timing["scenes"][1:]:
        b = S[s["id"]]
        if ok(b):
            mix.add(b - 0.27, whoosh(mix, 0.54), 0.5, pan=0.0)
            thud(mix, b - 0.02, 0.5)

    # Typing, a quiet three-note wait, then the abrupt disconnect.
    e = EV["hook"]
    for i in range(22):
        tick(mix, at("hook", e["typing"] + i * 0.061), 1300 + 105 * (i % 4), 0.09)
    for i, note in enumerate((72, 76, 79)):
        ping(mix, at("hook", e["wait"] + i * 0.24), note, 0.16)
    crash = at("hook", e["stamp"])
    thud(mix, crash, 0.62, deep=True)
    mix.add(crash, glide(620, 120, 0.31, 1.3, 0.25), 0.33)

    k = K["problem"]
    e = EV["problem"]
    for b in e["bursts"]:
        if ok(at("problem", b)):
            tick(mix, at("problem", b), 1200, 0.18)
            mix.add(at("problem", b), glide(110, 330, 0.6 * k, 1.4, 0.25), 0.55)  # cold-start riser
            tick(mix, at("problem", b + 0.6), 2200, 0.22)

    for i, seconds in enumerate((0.95, 2.0, 4.75, 6.4, 7.22)):
        ping(mix, S["arch"] + seconds, (57, 64, 69, 72, 76)[i], 0.21)
    e = EV["recovery"]
    thud(mix, at("recovery", e["crash"]), 0.75)
    for i, event in enumerate(("claim", "save", "ack", "result")):
        ping(mix, at("recovery", e[event]), (60, 64, 67, 72)[i], 0.25)
    ping(mix, at("end", 1.45), 76, 0.4, long=True)

    k = K["reliability"]
    e = EV["reliability"]
    for fault in e["faults"]:
        for i in range(16):  # panel filling
            tick(mix, at("reliability", fault - 2.2 + 0.1 + i * 0.1), 1000 + 40 * i, 0.07, pan=-0.2 + 0.4 * i / 16)
        tf = at("reliability", fault)
        thud(mix, tf, 0.9, deep=True)
        mix.add(tf, burst(mix, 0.5, 0.12, 0.8), 0.4)
        mix.add(tf + 0.05, tone(hz(76), 0.25, 0.002, 0.2, (1.0, 0.6)), 0.25)
        mix.add(tf + 0.2, tone(hz(70), 0.3, 0.002, 0.25, (1.0, 0.6)), 0.25)
        for j, m in enumerate((64, 68, 71)):  # reclaim: three rising notes
            ping(mix, tf + 0.9 * k + j * 0.12, m, 0.16)
        ping(mix, tf + 1.8 * k, 83, 0.22)
    sl = at("reliability", e["slam"])
    thud(mix, sl, 1.0, deep=True)
    for j, m in enumerate((60, 64, 67, 72)):
        ping(mix, sl + 0.03 + j * 0.05, m, 0.28, long=True)

    k = K["cold"]
    e = EV["cold"]
    cr_best = d["cold_cloudrun"]["best_ms"]["value"] / d["cold_cloudrun"]["baseline_ms"]["value"]
    gke_best = d["cold_gke"]["best_ms"]["value"] / d["cold_gke"]["baseline_ms"]["value"]
    for start, span, frac, slam_t in ((e["aStart"], e["aSpan"], cr_best, e["aSlam"]), (e["cStart"], e["cSpan"], gke_best, e["cSlam"])):
        t = start
        while t < start + span:
            tick(mix, at("cold", t), 1000 if t - start < span * frac else 700, 0.07)
            t += 0.25
        ping(mix, at("cold", start + span * frac), 84, 0.34, long=True)  # fast run finishes
        mix.add(at("cold", start + span), tone(hz(46), 0.6, 0.01, 0.4, (1.0, 0.7, 0.4)), 0.3)  # slow run finishes
        thud(mix, at("cold", slam_t), 0.85, deep=True)
        ping(mix, at("cold", slam_t) + 0.02, 79, 0.28, long=True)
    for j, tm in enumerate(e["morph"]):
        mix.add(at("cold", tm), burst(mix, 0.08, 0.02, 0.95), 0.5)
        mix.add(at("cold", tm), glide(900, 240, 0.28, 0.7, 0.4), 0.5)
        ping(mix, at("cold", tm) + 0.3, 72 + j * 2, 0.16)

    e = EV["throughput"]
    stops = e["stops"]
    mix.add(at("throughput", stops[0]), glide(220, 1400, (stops[-1] - stops[0]) * K["throughput"], 1.0, 0.3), 0.5)
    for s_ in stops:
        tick(mix, at("throughput", s_), 2400, 0.22)
    thud(mix, at("throughput", e["badge"]), 0.9, deep=True)
    ping(mix, at("throughput", e["badge"]), 86, 0.32, long=True)

    for name, events in (
        ("batch", ("jobs", "savings")),
        ("routing", ("live", "queue", "wake", "idle")),
        ("cost", ("baseline", "hybrid", "saving")),
    ):
        for index, event in enumerate(events):
            cue = at(name, EV[name][event])
            ping(mix, cue, (60, 64, 67, 72)[index], 0.2)
    thud(mix, at("cost", EV["cost"]["saving"]), 0.5, deep=True)

    e = EV["end"]
    for tt in (e["title"], e["name"], e["links"]):
        tick(mix, at("end", tt), 1600, 0.2)
    ping(mix, at("end", e["stack"]), 88, 0.4, long=True)


def write_wav(mix: Mix, path: Path) -> None:
    peak = max(max(abs(v) for v in mix.l), max(abs(v) for v in mix.r), 1e-9)
    scale = PEAK / peak if peak > PEAK else 1.0
    pcm = array("h")
    for lv, rv in zip(mix.l, mix.r):
        pcm.append(int(max(-1.0, min(1.0, lv * scale)) * 32767))
        pcm.append(int(max(-1.0, min(1.0, rv * scale)) * 32767))
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--timing", type=Path, default=ROOT / "video/src/timing.json")
    p.add_argument("--out", type=Path, default=ROOT / "video/public/score.wav")
    p.add_argument("--music-config", type=Path, default=ROOT / "video/src/music.json")
    p.add_argument("--sfx-only", action="store_true", help="effects only, for use under an external track")
    args = p.parse_args(argv)
    timing = json.loads(args.timing.read_text())
    external_track = json.loads(args.music_config.read_text())["src"]
    write_wav(render(timing, music=not (args.sfx_only or external_track)), args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
