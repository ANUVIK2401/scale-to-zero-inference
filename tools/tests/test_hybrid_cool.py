import json
from unittest.mock import Mock
import pytest
import hybrid_cool as cool


@pytest.fixture
def trial(monkeypatch, tmp_path):
    root = tmp_path / "s2z-pair-0123456789"
    root.mkdir()
    clock = Mock()
    clock.now = 0
    clock.monotonic = lambda: clock.now
    clock.time = lambda: clock.now + 1_700_000_000
    clock.sleep = lambda s: setattr(clock, "now", clock.now + s)
    monkeypatch.setattr(cool, "time", clock)
    cli = Mock()
    monkeypatch.setattr(cool, "gcloud", cli)
    client = Mock()
    client.xlen = lambda key: 50 if clock.now < 20 else 100
    client.xinfo_groups.return_value = [dict(name=b"workers", pending=0, lag=0)]
    client.xrange = lambda key: [(i, {b"job_id": str(i).encode()}) for i in range(client.xlen(key))]
    client.hget.return_value = b"done"
    return root, clock, cli, client


def test_both_drains(trial):
    root, clock, cli, client = trial
    events = []
    cool.control(
        client,
        root.name + "-elastic",
        lambda: events.append(("stop", clock.now)),
        lambda: events.append(("start", clock.now)),
        lambda: clock.now >= 40,
        root,
    )
    assert events == [("stop", 10), ("start", 20), ("stop", 30)]
    assert [c.args[-1] for c in cli.call_args_list] == ["--scaling=0", "--scaling=auto", "--scaling=0"]
    assert len(json.loads((root / "cooldown.json").read_text())) == 3


@pytest.mark.parametrize("blocked", ["pending", "lag", "failed"])
def test_no_early_shutdown(trial, blocked):
    root, clock, cli, client = trial
    if blocked == "failed":
        client.hget.return_value = b"failed"
    else:
        client.xinfo_groups.return_value[0][blocked] = 1
    cool.control(client, root.name + "-elastic", pytest.fail, pytest.fail, lambda: clock.now >= 12, root)
    cli.assert_not_called()


def test_service_guard(trial):
    root, clock, cli, client = trial
    with pytest.raises(ValueError):
        cool.control(client, root.name + "-chat", pytest.fail, pytest.fail, lambda: False, root)
    cli.assert_not_called()


def test_variable_burst_sizes(trial):
    root, clock, cli, client = trial
    client.xlen = lambda key: 13 if clock.now < 20 else 42
    cool.control(client, root.name + "-elastic", lambda: None, lambda: None, lambda: clock.now >= 40, root)
    assert [e["completed"] for e in json.loads((root / "cooldown.json").read_text())] == [13, 13, 42]
