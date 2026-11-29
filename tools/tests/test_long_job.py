"""Long-job evidence must distinguish inevitable drain from recovered pending delivery."""

import csv
import json
from pathlib import Path
from typing import Any

import pytest

import long_job
from long_job import baseline_stranded, initial_zero, long_job_verdict, was_interrupted


def sample(
    status: str = "running", desired: int = 1, ready: int = 1, pods: int = 1,
    pending: int = 0,
) -> dict[str, str | int | None]:
    return {"status": status, "desired": desired, "ready": ready,
            "pods": pods, "pending": pending}


def test_baseline_requires_real_zero_and_own_pending_entry() -> None:
    assert baseline_stranded(sample(desired=0, ready=0, pods=0, pending=1))
    assert not baseline_stranded(sample(desired=0, ready=0, pods=1, pending=1))
    assert not baseline_stranded(sample(desired=0, ready=0, pods=0, pending=0))
    assert not baseline_stranded(sample("done", desired=0, ready=0, pods=0, pending=1))


def test_zero_before_activation_is_not_interruption() -> None:
    waiting = sample("queued", desired=0, ready=0, pods=0)
    assert initial_zero(waiting)
    assert not was_interrupted([waiting, sample(), sample("done", desired=0)])
    assert was_interrupted([waiting, sample(), sample(desired=0, pending=1)])


def test_verdict_requires_reclaim_same_id_and_mitigation() -> None:
    baseline = {"job_id": "one", "status": "done", "attempts": 2}
    retry = {"job_id": "two", "status": "done", "attempts": 1}
    evidence = [sample(), sample("done")]
    assert long_job_verdict("one", baseline, retry, evidence, True)
    assert not long_job_verdict("wrong", baseline, retry, evidence, True)
    assert not long_job_verdict("one", {**baseline, "attempts": 1}, retry, evidence, True)
    assert not long_job_verdict("one", baseline, retry, evidence, False)
    assert not long_job_verdict("one", baseline, retry, [], True)
    assert not long_job_verdict("one", baseline, retry, [sample(desired=0)], True)
    assert not long_job_verdict("one", baseline, retry, [sample(), sample(desired=0)], True)
    assert not long_job_verdict("one", baseline, {**retry, "status": "failed"}, evidence, True)


def test_lost_job_is_recorded_without_attempts(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(long_job, "read_sample", lambda cluster: {
        "desired": 0, "ready": 0, "pods": 0, "observed_at_ms": 100,
    })
    monkeypatch.setattr(long_job, "read_job", lambda *args: {
        "job_id": "gone", "status": "lost",
    })
    timeline: list[long_job.Row] = []
    row, stranded = long_job.observe_job(None, None, "", "gone", "lag_only", 2, timeline)
    assert row == {"job_id": "gone", "status": "lost"}
    assert timeline[0]["attempts"] is None
    assert not stranded


def test_runner_records_recovery_and_restores_settings(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    triggers = [
        {"metadata": {"lagCount": "8"}},
        {"metadata": {"pendingEntriesCount": "8"}},
    ]
    pod = {
        "terminationGracePeriodSeconds": 45,
        "initContainers": [
            {"name": "backend", "args": ["--time-to-first-token", "400ms"]},
        ],
        "containers": [
            {"name": "worker", "env": [
                {"name": "MODEL", "value": "sim"},
                {"name": "DRAIN_TIMEOUT", "value": "30"},
                {"name": "VISIBILITY_TIMEOUT_MS", "value": "7000"},
            ]},
        ],
    }

    class FakeCluster:
        def __init__(self) -> None:
            self.patches: list[tuple[str, Any]] = []

        def settings(self) -> dict[str, Any]:
            return {"keda": {"cooldownPeriod": 15, "triggers": triggers}}

        def deployment(self) -> dict[str, Any]:
            return {"spec": {"template": {"spec": pod}}}

        def run(self, *args: str) -> str:
            self.patches.append((args[1], json.loads(args[-1])))
            return ""

        def redis(self, *args: str) -> str:
            if args[0] == "EVAL":
                assert args[-1] == "one"
                return "1"
            assert args in (
                ("HGET", "job:one", "duplicate_completions"),
                ("HGET", "job:two", "duplicate_completions"),
            )
            return "1" if args[1] == "job:one" else ""

        def events(self) -> dict[str, list[object]]:
            return {"items": []}

    initial = {"observed_at_ms": 100, "desired": 0, "ready": 0, "pods": 0}
    active = {**initial, "desired": 1, "ready": 1, "pods": 1}
    samples = iter([initial, active, initial, active, initial, initial, active, active, initial])
    statuses = iter([
        ("one", "running", 1), ("one", "running", 1), ("one", "done", 2),
        ("two", "queued", 0), ("two", "running", 1), ("two", "done", 1),
    ])
    ids = iter([["one"], ["two"]])
    monkeypatch.setattr(long_job, "read_sample", lambda cluster: next(samples))
    monkeypatch.setattr(long_job, "submit_jobs", lambda *args: next(ids))

    def read_job(session: object, gateway: str, expected_id: str) -> long_job.Row:
        job_id, status, attempts = next(statuses)
        assert job_id == expected_id
        return {"job_id": job_id, "status": status, "attempts": attempts}

    observe = long_job.observe_job
    monkeypatch.setattr(long_job, "read_job", read_job)
    monkeypatch.setattr(long_job, "observe_job", lambda *a: observe(*a, sleep=lambda _: None))
    cluster = FakeCluster()
    result = long_job.run_long_jobs(cluster, None, "", tmp_path, 42, 2)
    assert result["passed"]
    assert result["done"] == 2
    assert result["duplicates"] == 1
    assert result["lost"] == 0
    assert cluster.patches[1][1]["spec"]["triggers"] == triggers[:1]
    assert cluster.patches[2][1]["spec"]["triggers"] == triggers
    assert cluster.patches[3][1] == {"spec": {"cooldownPeriod": 15, "triggers": triggers}}
    assert [item["value"] for item in cluster.patches[4][1]] == [
        45, pod["initContainers"][0]["args"], pod["containers"][0]["env"],
    ]
    with (tmp_path / "accepted.csv").open() as source:
        assert [row["job_id"] for row in csv.DictReader(source)] == ["one", "two"]
    assert (tmp_path / "events.json").is_file()
