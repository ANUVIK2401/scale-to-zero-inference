import argparse
import csv
import json
from collections.abc import Callable
from pathlib import Path

import pytest
import requests

from load_test import Row, run_burst_sequence, wait_for_sample


def test_burst_sequence_waits_for_scale_down_and_retains_accepted_ids(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    calls: list[tuple[str, str, int]] = []
    observations = iter([
        {"desired": 1, "ready": 1, "pods": 1},
        {"desired": 0, "ready": 0, "pods": 1},
        {"desired": 0, "ready": 0, "pods": 0},
        {"desired": 0, "ready": 0, "pods": 0},
    ])
    expected = {"warmup": ["primer"], "warm": ["warm-a", "warm-b"], "cold": ["cold-a", "cold-b"]}

    def fake_burst(
        session: requests.Session, gateway: str, directory: Path, count: int, seed: int,
        max_tokens: int, timeout: float, *, run_id: str,
    ) -> list[Row]:
        calls.append((directory.name, run_id, seed))
        assert count == len(expected[directory.name])
        with (directory / "accepted.csv").open("w", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(["job_id"])
            writer.writerows([job_id] for job_id in expected[directory.name])
        return [{"job_id": job_id, "status": "done"} for job_id in expected[directory.name]]

    monkeypatch.setattr("load_test.run_burst", fake_burst)
    result = run_burst_sequence(
        requests.Session(), "http://gateway", tmp_path,
        argparse.Namespace(burst=2, seed=42, max_tokens=8, timeout=3),
        lambda: next(observations), clock=lambda: 0, sleep=lambda seconds: None,
    )
    assert [call[0] for call in calls] == ["warmup", "warm", "cold"]
    assert len({call[1] for call in calls}) == 3
    assert [call[2] for call in calls] == [42, 42, 42]
    assert result["passed"] is True
    with (tmp_path / "jobs.csv").open() as stream:
        rows = [(row["phase"], row["job_id"]) for row in csv.DictReader(stream)]
    assert rows == [("warm", "warm-a"), ("warm", "warm-b"), ("cold", "cold-a"), ("cold", "cold-b")]
    with (tmp_path / "accepted.csv").open() as stream:
        assert [row["job_id"] for row in csv.DictReader(stream)] == [
            "primer", "warm-a", "warm-b", "cold-a", "cold-b",
        ]
    checkpoints = json.loads((tmp_path / "checkpoints.json").read_text())
    assert checkpoints["cold_before_submit"]["pods"] == 0


def test_wait_for_sample_has_a_bounded_failure() -> None:
    clock = iter([0.0, 0.0, 0.5, 1.0])
    never: Callable[[], dict[str, int]] = lambda: {"ready": 1}
    with pytest.raises(TimeoutError, match="before the cold burst"):
        wait_for_sample(never, lambda sample: sample["ready"] == 0, 1.0, "before the cold burst",
                        clock=lambda: next(clock), sleep=lambda seconds: None)


def test_burst_sequence_retains_id_after_poll_failure(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    def fail_after_accepting(
        session: requests.Session, gateway: str, directory: Path, count: int, seed: int,
        max_tokens: int, timeout: float, *, run_id: str,
    ) -> list[Row]:
        (directory / "accepted.csv").write_text("job_id\nprimer\n")
        raise requests.HTTPError("lost client access while polling")

    monkeypatch.setattr("load_test.run_burst", fail_after_accepting)
    with pytest.raises(requests.HTTPError):
        run_burst_sequence(requests.Session(), "http://gateway", tmp_path,
                           argparse.Namespace(burst=2, seed=42, max_tokens=8, timeout=3), lambda: {})
    with (tmp_path / "accepted.csv").open() as stream:
        assert list(csv.DictReader(stream)) == [{"phase": "warmup", "job_id": "primer"}]
