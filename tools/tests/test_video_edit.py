"""Editorial checks for the assembled demo, independent of local audio assets."""

import json
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[2] / "video" / "src"
MUSIC = json.loads((SRC / "music.json").read_text())
TIMING = json.loads((SRC / "timing.json").read_text())
CLAUSES = json.loads((SRC / "script.json").read_text())["clauses"]
CUES = json.loads((SRC / "voice-cues.json").read_text())


@pytest.mark.parametrize(("key", "ceiling"), [("underVoice", 0.03), ("level", 0.055), ("sfxLevel", 0.12)])
def test_music_is_audible_but_subtle(key: str, ceiling: float) -> None:
    assert 0 < MUSIC[key] <= ceiling


def test_music_ducks_during_speech() -> None:
    assert MUSIC["underVoice"] < MUSIC["level"]


@pytest.mark.parametrize("key", ["fadeIn", "fadeOut"])
def test_fades_have_nonzero_duration(key: str) -> None:
    assert MUSIC[key] > 0


def test_each_scene_has_narration_and_a_unique_id() -> None:
    ids = [scene["id"] for scene in TIMING["scenes"]]
    assert ids and len(ids) == len(set(ids))
    assert set(ids) == {clause["scene"] for clause in CLAUSES}


def test_every_voice_cue_has_one_nonempty_caption() -> None:
    assert len(CUES) == len(CLAUSES) > 0
    assert all(clause["text"].strip() for clause in CLAUSES)


def test_voice_cues_do_not_repeat_or_overlap() -> None:
    assert all(a["end"] <= b["start"] for a, b in zip(CUES, CUES[1:]))


def test_voice_cues_fit_their_rendered_scene_including_frame_rounding() -> None:
    fps = TIMING["fps"]
    start = 0
    for scene in TIMING["scenes"]:
        end = start + int(scene["dur"] * fps + 0.5)
        for clause, cue in zip(CLAUSES, CUES, strict=True):
            if clause["scene"] == scene["id"]:
                assert start / fps <= cue["start"] < cue["end"] <= end / fps, clause
        start = end


def test_external_song_leaves_only_effects_in_generated_audio(monkeypatch, tmp_path):
    import build_video_audio as audio

    config = tmp_path / "music.json"
    monkeypatch.setattr(audio, "render", lambda timing, music: music)
    monkeypatch.setattr(audio, "write_wav", lambda mix, path: path.write_text(str(mix)))
    output = tmp_path / "mix.txt"
    for src, expected in [("music.mp3", "False"), (None, "True")]:
        config.write_text(json.dumps({"src": src}))
        audio.main(["--music-config", str(config), "--out", str(output)])
        assert output.read_text() == expected


def test_results_hold_before_cut_and_align_with_narration():
    start = 0
    for scene in TIMING["scenes"]:
        name = scene["id"]
        events = TIMING["ev"][name]
        if name == "cold":
            assert scene["dur"] - events["cSlam"] * scene["scale"] >= 1.5
        if name == "throughput":
            cue = next(c for c, line in zip(CUES, CLAUSES, strict=True) if line["scene"] == name)
            reveal = start + events["badge"] * scene["scale"]
            assert cue["start"] < reveal <= cue["end"]
        start += scene["dur"]


def test_voice_builder_places_audio_at_caption_start(tmp_path, monkeypatch):
    import wave
    from array import array

    import build_video_voice as voice

    timing = tmp_path / "timing.json"
    script = tmp_path / "script.json"
    cues = tmp_path / "cues.json"
    wav = tmp_path / "voice.wav"
    timing.write_text(json.dumps({"scenes": [{"id": "hook", "design": 2}]}))
    script.write_text(json.dumps({
        "clauses": [{"scene": "hook", "text": "Hello"}],
        "gap": 0.3, "lead": 0.25, "tail": 0.5,
    }))
    monkeypatch.setattr(voice, "synth", lambda *args: [[0.5] * (voice.SR // 2)])
    assert voice.main([
        "--model-dir", str(tmp_path), "--script", str(script), "--timing", str(timing),
        "--cues", str(cues), "--out", str(wav),
    ]) == 0
    assert json.loads(cues.read_text()) == [{"start": 0.25, "end": 0.75}]
    with wave.open(str(wav)) as stream:
        assert stream.getframerate() == voice.SR
        samples = array("h", stream.readframes(stream.getnframes()))
    assert not any(samples[:voice.SR // 4])
    assert all(samples[voice.SR // 4:3 * voice.SR // 4])
    assert not any(samples[3 * voice.SR // 4:])


def test_opening_hook_asks_a_question() -> None:
    assert CLAUSES and CLAUSES[0]["scene"] == "hook"
    assert any("?" in line["text"] for line in CLAUSES if line["scene"] == "hook")


def test_recovery_has_its_own_scene_before_the_four_runs() -> None:
    ids = [scene["id"] for scene in TIMING["scenes"]]
    start = ids.index("arch")
    assert ids[start:start + 3] == ["arch", "recovery", "reliability"]


def test_four_distinct_fault_runs_account_for_all_jobs() -> None:
    data = json.loads((SRC / "data.json").read_text())["reliability"]
    runs = data["runs"]
    assert len(runs) == len({run["label"] for run in runs}) == 4
    counts = [run["jobs"]["value"] for run in runs]
    assert counts == [200] * 4
    assert sum(counts) == data["jobs_total"]["value"] == 800


def test_each_fault_occurs_once_before_the_reliability_result() -> None:
    events = TIMING["ev"]["reliability"]
    faults = events["faults"]
    assert len(faults) == 4
    assert faults == sorted(set(faults))
    assert 0 <= faults[0] < faults[-1] < events["slam"]


def test_reliability_result_stays_up_for_the_closing_line() -> None:
    scene = next(s for s in TIMING["scenes"] if s["id"] == "reliability")
    last = max(i for i, line in enumerate(CLAUSES) if line["scene"] == "reliability")
    duration = CUES[last]["end"] - CUES[last]["start"]
    hold = scene["dur"] - TIMING["ev"]["reliability"]["slam"] * scene["scale"]
    assert hold >= duration


def test_hybrid_uses_observed_results():
    names = [s["id"] for s in TIMING["scenes"]]
    assert names[-4:] == ["routing", "batch", "cost", "end"]
    voice = " ".join(c["text"] for c in CLAUSES if c["scene"] in names[-4:-1]).lower()
    assert "estimate" not in voice and "four gpu" not in voice
    assert "chat" in voice and "batch" in voice and "billable" in voice


def test_default_rebuild_uses_generated_score():
    assert MUSIC["src"] is None
