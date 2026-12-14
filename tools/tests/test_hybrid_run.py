import hybrid_run as h
import pytest


def test_deploy():
    for lane in ("chat", "warm", "elastic"):
        args = h.flags(lane)
        assert "--no-allow-unauthenticated" in args and "--max-instances=1" in args
        assert "--gpu=1" in args
        assert [s for s in args if s.startswith("--min-instances=")] == [
            "--min-instances=" + ("0" if lane == "elastic" else "1")
        ]
    with pytest.raises(ValueError):
        h.flags("other")


def test_lanes():
    from hybrid_pair import database, window

    assert len({database(x) for x in h.LANES}) == 3
    assert window(65) == (120, 1560)


def test_reject_foreign_url(monkeypatch):
    from hybrid_pair import verify

    prefix = "s2z-pair-0123456789"
    monkeypatch.setattr("hybrid_pair.gcloud", lambda *args: "https://verified.run.app")
    entry = {lane: dict(service=f"{prefix}-{lane}", url="https://foreign.run.app") for lane in h.LANES}
    with pytest.raises(ValueError):
        verify(prefix, entry)


def test_cleanup_after_provision_failure(monkeypatch, tmp_path):
    from threading import Event

    finished = Event()
    deleted = []

    def provision(pair):
        if pair[0] == "chat":
            raise ValueError("failed")
        if pair[0] == "elastic":
            finished.set()

    def teardown(name):
        assert finished.is_set()
        deleted.append(name)

    monkeypatch.setattr(h, "RESULTS", tmp_path)
    monkeypatch.setattr(h, "provision", provision)
    monkeypatch.setattr(h, "teardown", teardown)
    monkeypatch.setattr(h, "gcloud", lambda *args: "")
    with pytest.raises(ValueError):
        h.lease()
    assert len(deleted) == 3


def test_gateway_readiness(monkeypatch):
    import hybrid_pair as pair
    from unittest.mock import Mock

    get = Mock(side_effect=[pair.requests.ConnectionError(), Mock()])
    monkeypatch.setattr(pair.requests, "get", get)
    pair.ready(pair.LIVE, Mock(poll=lambda: None))
    assert get.call_count == 2


def test_lease_and_release(monkeypatch, tmp_path):
    import json

    monkeypatch.setattr(h, "RESULTS", tmp_path)
    calls = []

    def gcloud(*args, **kwargs):
        calls.append(args[1:3])
        if "services" in args and "describe" in args:
            return json.dumps({"status": {"latestReadyRevisionName": "test", "url": "https://test.run.app"}})
        if "revisions" in args:
            return "image-digest"
        return ""

    monkeypatch.setattr(h, "gcloud", gcloud)
    monkeypatch.setattr(
        h.time, "sleep", lambda _: next(tmp_path.glob("hybrid/*")).joinpath("release").touch()
    )
    h.lease()
    assert calls.count(("services", "delete")) == 3
    assert calls.count(("services", "list")) == 1
    assert len(json.loads(next(tmp_path.rglob("services.json")).read_text())) == 3


def test_paired_workflow(monkeypatch, tmp_path):
    import json
    from unittest.mock import Mock
    import hybrid_pair as p

    root = tmp_path / "s2z-pair-123456789a"
    root.mkdir()
    data = {lane: dict(service=f"{root.name}-{lane}", url="https://verified.run.app") for lane in h.LANES}
    (root / "services.json").write_text(json.dumps(data))
    monkeypatch.setattr(p, "gcloud", lambda *args: "https://verified.run.app")
    monkeypatch.setattr(p, "launch", Mock(return_value=Mock(pid=42, poll=lambda: None)))
    monkeypatch.setattr(p.requests, "get", Mock(return_value=Mock(text="")))
    monkeypatch.setattr(p, "TokenFile", Mock())
    monkeypatch.setattr(
        p.redis.Redis,
        "from_url",
        Mock(return_value=Mock(info=lambda _: dict(process_id=42), xlen=lambda _: 100)),
    )
    monkeypatch.setattr(p.time, "sleep", lambda _: None)
    monkeypatch.setattr(p, "window", lambda now: (10, 1450))
    monkeypatch.setattr(
        p, "run_trace", lambda *a, **kw: dict(valid=True, start_unix_s=10, chat={}, batch={}, control={})
    )
    p.trial(root)
    assert json.loads((root / "trace.json").read_text())["valid"]
    assert p.launch.call_count == 6


def test_cleanup_transient_failures(monkeypatch):
    from unittest.mock import Mock
    from subprocess import CalledProcessError, TimeoutExpired

    cli = Mock(
        side_effect=[
            TimeoutExpired("delete", 1),
            CalledProcessError(1, "delete", stderr="retry"),
            CalledProcessError(1, "delete", stderr="service not found"),
        ]
    )
    monkeypatch.setattr(h, "gcloud", cli)
    monkeypatch.setattr(h.time, "sleep", lambda _: None)
    h.teardown("test-service")
    assert cli.call_count == 3
    cli.side_effect = TimeoutExpired("delete", 1)
    with pytest.raises(RuntimeError, match="test-service"):
        h.teardown("test-service")


def test_packed_workers(monkeypatch):
    import hybrid_pair as pair
    from unittest.mock import Mock

    launch = Mock()
    monkeypatch.setattr(pair, "launch", launch)
    for lane in h.LANES:
        pair.worker(None, None, {lane: {"url": "https://test.run.app"}}, Mock(), lane, packed=True)
        assert launch.call_args.kwargs["WORKER_CONCURRENCY"] == ("4" if lane == "chat" else "32")


def test_baked_eager(monkeypatch):
    monkeypatch.setenv("S2Z_BAKED_REPO","s2z-test")
    for lane in h.LANES:
        args=h.flags(lane)
        assert any("/s2z-test/s2z-vllm-qwen2.5-1.5b:v0.10.2" in s for s in args)
        assert any("--model=/models/Qwen2.5-1.5B-Instruct," in s and "--enforce-eager" in s for s in args)
    monkeypatch.setenv("S2Z_BAKED_REPO","bad/path")
    with pytest.raises(ValueError):
        h.flags("chat")


def test_baked_provision_records_deployed_config(monkeypatch):
    from unittest.mock import Mock

    monkeypatch.setenv("S2Z_BAKED_REPO", "test-baked")
    cloud = Mock(side_effect=[
        "",
        '{"status":{"latestReadyRevisionName":"rev","url":"https://test.run.app"}}',
        "test-baked/model@sha256:abc\n",
        "",
    ])
    monkeypatch.setattr(h, "gcloud", cloud)
    lane, record = h.provision(("elastic", "trial"))
    assert lane == "elastic"
    assert record["revision"] == "rev"
    assert record["image"] == "test-baked/model@sha256:abc"
    assert list(cloud.call_args_list[0].args[6:]) == record["args"]
    h.teardown("trial")
    assert cloud.call_args.args[:4] == ("run", "services", "delete", "trial")
