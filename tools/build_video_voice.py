"""Narrate the demo video with the Kokoro TTS model (kokoro-onnx, local and free).

Reads video/src/script.json, speaks each clause, fits every scene's length to its
narration and writes:
  video/public/voice.wav        the narration track (generated, not committed)
  video/src/voice-cues.json     start/end seconds of every clause (ducking + subtitles)
  video/src/timing.json         scene `dur` updated so the narration fits

Clauses with `atd` are anchored in the scene's design time (the time its animation
events are written in); the scene is stretched until every anchored clause fits
before the next one. `speed` and `hold` slow a key line and leave a pause after it.

Needs kokoro-onnx in the running interpreter and the model files:
  --model-dir DIR containing kokoro-v1.0.onnx and voices-v1.0.bin
"""

from __future__ import annotations

import argparse
import json
import sys
import wave
from array import array
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SR = 24000


def synth(clauses: list[dict], script: dict, model_dir: Path) -> list[list[float]]:
    from kokoro_onnx import Kokoro  # imported here so tests do not need the model

    k = Kokoro(str(model_dir / "kokoro-v1.0.onnx"), str(model_dir / "voices-v1.0.bin"))
    out = []
    for c in clauses:
        samples, sr = k.create(c["text"], voice=script["voice"], speed=c.get("speed", script["speed"]), lang="en-us")
        assert sr == SR, sr
        out.append(trim(list(samples)))
    return out


def trim(x: list[float], thr: float = 0.004) -> list[float]:
    idx = [i for i, v in enumerate(x) if abs(v) > thr]
    if not idx:
        return x
    pad = int(0.03 * SR)
    return x[max(0, idx[0] - pad): idx[-1] + pad]


def place(
    clauses: list[dict], lens: list[float], design: float, script: dict, target: float | None = None
) -> tuple[float, float, list[tuple[float, float]]]:
    """Smallest animation scale >= 1 at which every anchored clause starts on time.

    Narration after the last animation event holds the final frame instead of
    stretching the whole scene. Returns (scale, dur, [(start, end)])."""
    s = target / design if target else 1.0
    while True:
        spans: list[tuple[float, float]] = []
        cursor = script["lead"]
        ok = True
        for c, L in zip(clauses, lens):
            want = max(c["atd"] * s, script["lead"]) if "atd" in c else cursor
            at = max(want, cursor)
            if at > want + 0.25:
                ok = False
            spans.append((at, at + L))
            cursor = at + L + script["gap"] + c.get("hold", 0.0)
        if ok:
            dur = max(target or design * s, cursor - script["gap"] + script["tail"])
            return round(s, 3), round(dur, 2), spans
        s += 0.01


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--script", type=Path, default=ROOT / "video/src/script.json")
    p.add_argument("--timing", type=Path, default=ROOT / "video/src/timing.json")
    p.add_argument("--out", type=Path, default=ROOT / "video/public/voice.wav")
    p.add_argument("--cues", type=Path, default=ROOT / "video/src/voice-cues.json")
    p.add_argument("--model-dir", type=Path, required=True)
    args = p.parse_args(argv)
    script = json.loads(args.script.read_text())
    timing = json.loads(args.timing.read_text())
    clips = synth(script["clauses"], script, args.model_dir)

    cues: list[dict[str, float]] = []
    placed: list[tuple[float, list[float]]] = []
    t0 = 0.0
    for sc in timing["scenes"]:
        idx = [i for i, c in enumerate(script["clauses"]) if c["scene"] == sc["id"]]
        lens = [len(clips[i]) / SR for i in idx]
        scale, dur, spans = place([script["clauses"][i] for i in idx], lens, sc["design"], script, sc.get("target"))
        sc["dur"] = dur
        sc["scale"] = scale
        for i, (a, b) in zip(idx, spans):
            cues.append({"start": round(t0 + a, 3), "end": round(t0 + b, 3)})
            placed.append((t0 + a, clips[i]))
        t0 += dur

    mix = [0.0] * int(t0 * SR + SR)
    for start, clip in placed:
        i0 = int(start * SR)
        for i, v in enumerate(clip):
            mix[i0 + i] += v
    peak = max(1e-6, max(abs(v) for v in mix))
    pcm = array("h", (int(v / peak * 0.9 * 32767) for v in mix))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(args.out), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())
    args.cues.write_text(json.dumps(cues, indent=1) + "\n")
    args.timing.write_text(json.dumps(timing, indent=2) + "\n")
    print(f"total {t0:.1f}s", {s["id"]: s["dur"] for s in timing["scenes"]})
    return 0


if __name__ == "__main__":
    sys.exit(main())
