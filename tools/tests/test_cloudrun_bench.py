import pytest

from cloudrun_bench import deploy_args, latencies, log_ms, log_phases, percentile, phase_row

SYS = "projects/p/logs/run.googleapis.com%2Fvarlog%2Fsystem"
OUT = "projects/p/logs/run.googleapis.com%2Fstdout"
ERR = "projects/p/logs/run.googleapis.com%2Fstderr"
AUDIT = "projects/p/logs/cloudaudit.googleapis.com%2Fsystem_event"


def entry(ts: str, log: str, text: str) -> dict[str, object]:
    return {"timestamp": ts, "logName": log, "textPayload": text}


def test_log_ms_truncates_nanoseconds() -> None:
    assert log_ms({"timestamp": "1970-01-01T00:00:01.123456789Z"}) == 1123
    assert log_ms({"timestamp": "1970-01-01T00:00:02Z"}) == 2000


def test_log_phases_picks_first_of_each_kind() -> None:
    logs = [
        entry("1970-01-01T00:00:00.500Z", AUDIT, ""),
        entry("1970-01-01T00:00:00.700Z", OUT, "old instance shutting down"),
        entry("1970-01-01T00:00:01Z", SYS, "Starting new instance. Reason: AUTOSCALING"),
        entry("1970-01-01T00:00:05Z", OUT, "vLLM API server version 0.10.2"),
        entry("1970-01-01T00:00:09Z", ERR, "INFO:     Application startup complete."),
        entry("1970-01-01T00:00:10Z", SYS, 'STARTUP HTTP probe succeeded after 4 attempts'),
    ]
    assert log_phases(logs) == {"instance_start_ms": 1000, "container_start_ms": 5000,
                                "vllm_ready_ms": 9000, "probe_ok_ms": 10000}
    assert log_phases([]) == dict.fromkeys(("instance_start_ms", "container_start_ms", "vllm_ready_ms",
                                            "probe_ok_ms"))


def test_percentile_nearest_rank() -> None:
    assert percentile([], 50) is None
    assert percentile([5], 95) == 5
    values = list(range(1, 21))
    assert (percentile(values, 50), percentile(values, 95), percentile(values, 100)) == (10, 19, 20)


def test_latencies_only_done_rows() -> None:
    rows = [{"status": "done", "created_at": 100, "finished_at": 350},
            {"status": "failed", "created_at": 100, "finished_at": 900},
            {"status": "done", "created_at": 100, "finished_at": None}]
    assert latencies(rows) == [250]


def test_phase_row_relative_to_enqueue() -> None:
    trial = {"trial": 0, "revision": "r", "status": "done", "instances_before_job": 0, "enqueued_at": 1000,
             "instance_start_ms": 1500, "container_start_ms": None, "vllm_ready_ms": 4000,
             "first_token_at": 4200, "finished_at": 4300}
    row = phase_row(trial)
    assert (row["instance_start"], row["container_start"], row["vllm_ready"], row["first_token"], row["done"]) == \
        (500, None, 3000, 3200, 3300)
    assert row["valid"] is True
    assert phase_row({**trial, "instance_start_ms": 700})["valid"] is True, "within 2 s slack"
    assert phase_row({**trial, "instance_start_ms": -1500})["valid"] is False, "started long before enqueue"
    assert row["start_to_first_token"] == 2700
    assert phase_row({**trial, "instances_before_job": 1})["valid"] is False


@pytest.mark.parametrize("invalid_trial", [{"status": "running"}, {"first_token_at": None}])
def test_phase_row_requires_completion_with_first_token(invalid_trial: dict[str, object]) -> None:
    trial = {"trial": 0, "revision": "r", "status": "done", "instances_before_job": 0,
             "enqueued_at": 1000, "instance_start_ms": 1500, "first_token_at": 4200,
             "finished_at": 4300}
    assert phase_row(trial)["valid"] is True
    assert phase_row({**trial, **invalid_trial})["valid"] is False


def test_deploy_args_baked_uses_prefixed_registry_package() -> None:
    baked = deploy_args("baked", "qwen2.5-1.5b", eager=False)
    assert baked[0] == ("--image=europe-west1-docker.pkg.dev/project-906be6f7-8479-464b-a26/"
                        "s2z-cloudrun/s2z-vllm-qwen2.5-1.5b:v0.10.2")


def test_deploy_args_variants() -> None:
    hf = deploy_args("hf", "qwen2.5-1.5b", eager=False)
    assert "--image=docker.io/vllm/vllm-openai:v0.10.2" in hf
    assert any(a.startswith("--args=--model=Qwen/Qwen2.5-1.5B-Instruct,--dtype=float16") for a in hf)
    assert "--min-instances=0" in hf and "--max-instances=1" in hf and "--no-allow-unauthenticated" in hf
    gcs = deploy_args("gcs", "qwen2.5-7b-awq", eager=True)
    assert any("--model=/weights/Qwen2.5-7B-Instruct-AWQ,--dtype=auto" in a and a.endswith("--enforce-eager")
               for a in gcs)
    assert any(a.startswith("--add-volume=name=weights,type=cloud-storage") for a in gcs)


def test_deploy_args_gcs_uses_instance_local_file_cache() -> None:
    gcs = deploy_args("gcs", "qwen2.5-1.5b", eager=False)
    assert "--add-volume=name=weights-cache,type=in-memory,size-limit=4Gi" in gcs
    assert "--add-volume-mount=volume=weights-cache,mount-path=/mnt/weights-cache" in gcs
    assert any("cache-dir=cr-volume:weights-cache" in arg and
               "file-cache-cache-file-for-range-read=true" in arg for arg in gcs)
