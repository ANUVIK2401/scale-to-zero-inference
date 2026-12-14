import json
import wave
from pathlib import Path

import build_video_audio as bva


def _timing() -> dict:
    return json.loads((bva.ROOT / "video/src/timing.json").read_text())


def test_render_is_deterministic_and_bounded(tmp_path: Path) -> None:
    timing = _timing()
    a, b = tmp_path / "a.wav", tmp_path / "b.wav"
    bva.write_wav(bva.render(timing, seconds=8), a)
    bva.write_wav(bva.render(timing, seconds=8), b)
    assert a.read_bytes() == b.read_bytes()
    with wave.open(str(a)) as w:
        assert w.getnframes() == 8 * bva.SR
        assert w.getnchannels() == 2
    pcm = a.read_bytes()[44:]
    assert max(abs(int.from_bytes(pcm[i : i + 2], "little", signed=True)) for i in range(0, len(pcm), 2)) <= 32767 * 0.9


def test_total_matches_scene_durations() -> None:
    timing = _timing()
    assert bva.total_seconds(timing) == sum(s["dur"] for s in timing["scenes"])
    starts = bva.scene_starts(timing)
    assert starts["hook"] == 0 and starts["end"] == bva.total_seconds(timing) - timing["scenes"][-1]["dur"]


def test_every_event_fits_inside_its_scene() -> None:
    timing = _timing()
    dur = {s["id"]: s["design"] for s in timing["scenes"]}

    def flat(v: object) -> list[float]:
        if isinstance(v, (int, float)):
            return [float(v)]
        if isinstance(v, list):
            return [x for i in v for x in flat(i)]
        return []

    for scene, events in timing["ev"].items():
        for name, v in events.items():
            for t in flat(v):
                assert 0 <= t <= dur[scene], f"{scene}.{name}={t} outside {dur[scene]}s design scene"


def test_narration_script_fits_its_scenes() -> None:
    script = json.loads((bva.ROOT / "video/src/script.json").read_text())
    dur = {s["id"]: s["dur"] for s in _timing()["scenes"]}
    assert script["clauses"], "no narration"
    for c in script["clauses"]:
        assert c["scene"] in dur, c
        assert 0 <= c.get("at", 0) < dur[c["scene"]], c


def test_voice_cues_are_ordered_and_inside_the_film() -> None:
    cues = json.loads((bva.ROOT / "video/src/voice-cues.json").read_text())
    total = bva.total_seconds(_timing())
    assert all(0 <= c["start"] < c["end"] <= total for c in cues)
    assert all(a["end"] <= b["start"] for a, b in zip(cues, cues[1:]))


def test_opening_has_music_before_first_effect(monkeypatch):
    monkeypatch.setattr(bva, "sfx", lambda *args: None)
    mix = bva.render(_timing(), seconds=5)
    for second in range(5):
        samples = mix.l[second * bva.SR:(second + 1) * bva.SR]
        assert sum(x * x for x in samples) / len(samples) > 0.0004
