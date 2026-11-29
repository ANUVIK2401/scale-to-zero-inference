from typing import cast

import pytest

from kube_local import Cluster

from measure_cold_start import (
    activation_evidence,
    build_phases,
    complete_profile,
    event_timestamp_ms,
    image_pull_ms,
    parse_timestamp_ms,
    phase_summary,
    pod_record,
    redis_evidence,
)


def test_parse_timestamp_preserves_milliseconds_and_offset() -> None:
    assert parse_timestamp_ms("1970-01-01T01:00:01.123456789+01:00") == 1123
    assert parse_timestamp_ms(None) is None
    assert parse_timestamp_ms("0001-01-01T00:00:00Z") is None


def test_event_timestamp_uses_most_recent_repetition() -> None:
    assert event_timestamp_ms({
        "eventTime": "1970-01-01T00:00:01Z",
        "series": {"lastObservedTime": "1970-01-01T00:00:04.123Z"},
    }) == 4123


def test_activation_ignores_previous_worker_samples() -> None:
    timeline = [
        {"observed_at_ms": 1000, "desired": 1},
        {"observed_at_ms": 2000, "desired": 0},
        {"observed_at_ms": 3000, "desired": 1},
    ]
    activation, _ = activation_evidence(timeline, [], 2100)
    assert activation == 3000


def test_redis_evidence_does_not_infer_a_token_from_empty_output() -> None:
    class RedisStub:
        def redis(self, operation: str, key: str, field: str) -> str:
            if operation == "HSTRLEN":
                assert key == "job:example" and field == "output"
                return "0"
            return "worker-one" if field == "worker" else "100"

    evidence = redis_evidence(cast(Cluster, RedisStub()), {"job_id": "example"})
    assert evidence["job"]["first_token_at"] is None
    assert evidence["job"]["finished_at"] == 100


@pytest.mark.parametrize(("message", "expected"), [
    ('Container image "example" already present on machine', 0),
    ('Successfully pulled image "example" in 1m2.309s (1m20s including waiting)', 62309),
    ('Successfully pulled image "example" in 5µs (5µs including waiting)', 0),
    ('Successfully pulled image "example"', None),
])
def test_image_pull_duration(message: str, expected: int | None) -> None:
    assert image_pull_ms(message) == expected


def test_kind_summary_leaves_node_phases_unavailable() -> None:
    job = {"enqueued_at": 3100, "first_token_at": 7100, "finished_at": 7280}
    pod = {
        "metadata": {"creationTimestamp": "1970-01-01T00:00:05Z"},
        "status": {
            "initContainerStatuses": [
                {"name": "backend", "state": {"running": {"startedAt": "1970-01-01T00:00:06Z"}}},
            ],
        },
    }
    pull = {
        "reason": "Pulled",
        "message": 'Container image "sim" already present on machine',
        "lastTimestamp": "1970-01-01T00:00:06Z",
    }
    rows = build_phases(job, pod, [pull], (4250, "deployment sample"), 6350)
    by_phase = {phase["phase"]: phase for phase in rows}
    assert tuple(by_phase) == tuple(f"T{i}" for i in range(10))
    assert by_phase["T2"]["timestamp_ms"] == 5000
    assert by_phase["T3"]["timestamp_ms"] is None
    assert by_phase["T4"]["timestamp_ms"] is None
    assert phase_summary(rows) == {
        "node_provisioning_ms": None,
        "image_pull_ms": 0,
        "model_load_ms": 350,
        "cold_to_first_token_ms": 4000,
    }


def test_node_provisioning_and_missing_model_duration() -> None:
    job = {"enqueued_at": 1000, "first_token_at": 9000}
    pod = {"metadata": {"creationTimestamp": "1970-01-01T00:00:03Z"}}
    node = {"status": {"conditions": [{
        "type": "Ready", "status": "True", "lastTransitionTime": "1970-01-01T00:00:08Z",
    }]}}
    events = [{"reason": "TriggeredScaleUp", "eventTime": "1970-01-01T00:00:04.125Z"}]
    rows = build_phases(job, pod, events, (2100, "event"), None, node)
    by_phase = {phase["phase"]: phase for phase in rows}
    assert by_phase["T3"]["timestamp_ms"] == 4125
    assert phase_summary(rows) == {
        "node_provisioning_ms": 5000,
        "image_pull_ms": None,
        "model_load_ms": None,
        "cold_to_first_token_ms": 8000,
    }


def test_activation_uses_event_when_its_time_falls_within_observation() -> None:
    timeline = [{"desired": 0, "observed_at_ms": 2000}, {"desired": 1, "observed_at_ms": 2350}]
    event = {
        "involvedObject": {"name": "worker"},
        "reason": "KEDAScaleTargetActivated",
        "lastTimestamp": "1970-01-01T00:00:02.25Z",
    }
    assert activation_evidence(timeline, [event], 2100) == (
        2250, "Kubernetes KEDAScaleTargetActivated event",
    )
    assert activation_evidence(timeline, [event], 2300) == (
        2350, "First sampled deployment with desired replicas above zero",
    )


def test_profile_requires_each_local_phase_with_the_two_node_phases_optional() -> None:
    phases = [
        {"phase": f"T{index}", "timestamp_ms": None if index in (3, 4) else 12}
        for index in range(10)
    ]
    summary = {"image_pull_ms": 0, "cold_to_first_token_ms": 7, "model_load_ms": 5}
    assert complete_profile(phases, summary, gke=False)
    assert not complete_profile(phases, summary, gke=True)
    assert not complete_profile([*phases[:1], {**phases[1], "timestamp_ms": None}, *phases[2:]],
                                summary, gke=False)
    assert not complete_profile([], {}, gke=False)


def test_pod_record_keeps_timing_without_container_settings() -> None:
    pod = {
        "metadata": {"name": "worker-x", "uid": "worker-uid", "creationTimestamp": "t2"},
        "spec": {"nodeName": "node-x", "containers": [{"env": [{"name": "TOKEN", "value": "fake"}]}]},
        "status": {"containerStatuses": [
            {"name": "worker", "imageID": "sha256:example", "state": {"running": {"startedAt": "t6"}}},
        ]},
    }
    assert pod_record(pod) == {
        "metadata": pod["metadata"],
        "node": "node-x",
        "containers": [{"name": "worker", "imageID": "sha256:example", "startedAt": "t6"}],
    }
