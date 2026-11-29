from smoke import evaluate, is_idle


def sample(at: int, desired: int, ready: int, pods: int) -> dict[str, int]:
    return {"observed_at_ms": at, "desired": desired, "ready": ready, "pods": pods}


def test_smoke_accepts_replicas_returning_to_idle() -> None:
    timeline = [sample(900, 0, 0, 0), sample(5900, 1, 0, 1),
                sample(6100, 2, 1, 2), sample(8000, 0, 0, 0)]
    result = evaluate(timeline, enqueue_ms=1000, polling_seconds=5, observation_ms=250)
    assert result["passed"]
    assert result["activation_ms"] == 4900
    assert result["peak_ready"] == 1
    assert result["returned_to_zero"]
    assert result["activation_timestamp_uncertainty_ms"] == 250


def test_smoke_rejects_no_ready_workers_and_late_activation() -> None:
    timeline = [sample(900, 0, 0, 0), sample(6300, 1, 0, 1), sample(8000, 0, 0, 0)]
    result = evaluate(timeline, enqueue_ms=1000, polling_seconds=5, observation_ms=250)
    assert not result["passed"]
    assert not result["activated_within_poll"]
    assert result["peak_ready"] == 0


def test_smoke_rejects_terminating_pods_as_idle() -> None:
    assert not is_idle(sample(5000, 0, 0, 1))
    result = evaluate([sample(900, 0, 0, 0), sample(4500, 1, 1, 1),
                       sample(8000, 0, 0, 1)], 1000, 5, 250)
    assert not result["returned_to_zero"]
    assert not result["passed"]


def test_empty_smoke_timeline_is_incomplete() -> None:
    assert not evaluate([], None, 5, 250)["passed"]
