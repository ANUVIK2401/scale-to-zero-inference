from typing import Any, cast

import pytest

from chaos import Experiment, PAUSE
from kube_local import Cluster


class FakeCluster:
    def __init__(self) -> None:
        self.calls: list[tuple[str, ...]] = []

    def run(self, *args: str) -> str:
        self.calls.append(args)
        return ""


def test_kill_repeats_on_interval() -> None:
    fake = FakeCluster()
    now = 0.0
    experiment = Experiment(cast(Cluster, fake), "kill", 42, clock=lambda: now)
    pods: list[dict[str, Any]] = [{"metadata": {"name": "worker-x", "uid": "original"}}]
    experiment.kill(pods, 100)
    now = 19.9
    experiment.kill(pods, 80)
    assert not fake.calls
    now = 20.0
    experiment.kill(pods, 80)
    now = 40.0
    experiment.kill(pods, 40)
    assert [call[2] for call in fake.calls] == ["worker-x", "worker-x"]
    assert [action["open_jobs"] for action in experiment.actions] == [80, 40]


def test_scale_down_unpauses_after_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeCluster()
    experiment = Experiment(cast(Cluster, fake), "scaledown", 42)

    def timeout(*args: Any, **kwargs: Any) -> None:
        raise TimeoutError("simulated wait failure")

    monkeypatch.setattr("chaos.wait_for", timeout)
    with pytest.raises(TimeoutError, match="simulated wait failure"):
        experiment.scale_down(50)
    assert [call[2] for call in fake.calls] == [f"{PAUSE}=0", f"{PAUSE}-"]
