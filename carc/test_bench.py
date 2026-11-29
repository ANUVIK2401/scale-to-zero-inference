"""Focused protocol and accounting checks for the CARC benchmark."""
from concurrent.futures import ThreadPoolExecutor
import contextlib
import csv
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError

import gpu_busy
import load_test
import measure_start


class BenchTests(unittest.TestCase):
    def test_first_token_skips_metadata(self):
        stream = io.BytesIO(
            b'data: {"choices":[{"text":""}]}\n\n'
            b'data: {"choices":[{"text":" Paris"}]}\n\n'
        )
        with patch.object(measure_start.urllib.request, "urlopen", return_value=stream):
            self.assertEqual(measure_start.first_token("http://localhost", "test",
                                                       clock=iter((10, 11, 12, 13)).__next__),
                             13)

    def test_first_token_requires_content(self):
        stream = io.BytesIO(b'data: [DONE]\n\n')
        with patch.object(measure_start.urllib.request, "urlopen", return_value=stream):
            with self.assertRaisesRegex(RuntimeError, "without a token"):
                measure_start.first_token("http://localhost", "test")

    def test_gpu_busy_and_gap(self):
        data = io.StringIO(
            "timestamp, utilization.gpu [%]\n"
            "2026/11/28 01:00:01.000, 100 %\n"
            "2026/11/28 01:00:02.000, 50 %\n"
            "2026/11/28 01:00:03.000, 0 %\n"
            "2026/11/28 01:00:10.000, 100 %\n"
        )
        self.assertEqual(gpu_busy.summarize(data), (4, 2.0, 0.5, 1))

    def test_gpu_uses_exact_gap_boundary(self):
        data = io.StringIO(
            "timestamp, utilization.gpu [%]\n"
            "2026/11/28 01:00:01.000, 0 %\n"
            "2026/11/28 01:00:01.000, 100 %\n"
            "2026/11/28 01:00:03.500, 100 %\n"
        )
        self.assertEqual(gpu_busy.summarize(data), (3, 2.5, 2.5, 1))

    def test_gpu_requires_observable_interval(self):
        data = io.StringIO(
            "timestamp, utilization.gpu [%]\n"
            "2026/11/28 01:00:01.000, 0 %\n"
            "2026/11/28 01:00:10.000, 100 %\n"
        )
        with self.assertRaises(ValueError):
            gpu_busy.summarize(data)

    def test_gpu_cli_outputs_estimate(self):
        with tempfile.TemporaryDirectory() as temp:
            trace = Path(temp, "trace.csv")
            trace.write_text(
                "timestamp, utilization.gpu [%]\n"
                "2026/11/28 01:00:01.000, 0 %\n"
                "2026/11/28 01:00:02.000, 25 %\n"
            )
            with (patch("sys.argv", ["gpu_busy", str(trace)]),
                  contextlib.redirect_stdout(io.StringIO()) as result):
                gpu_busy.main()
        self.assertEqual(json.loads(result.getvalue()), {
            "samples": 2, "observed_seconds": 1.0, "gpu_busy_seconds": 0.25, "gaps": 0})

    def test_measurer_terminates_its_child_process_group(self):
        command = [sys.executable, "-c", "import time; time.sleep(60)"]
        with tempfile.TemporaryDirectory() as temp:
            with measure_start.service(command, Path(temp, "service.log")) as process:
                self.assertIsNone(process.poll())
            try:
                self.assertIsNotNone(process.returncode)
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait(timeout=5)

    def test_gpu_requires_two_samples(self):
        data = io.StringIO("timestamp, utilization.gpu [%]\n2026/11/28 01:00:01.000, 0 %\n")
        with self.assertRaisesRegex(ValueError, "two"):
            gpu_busy.summarize(data)

    def test_seed_and_phase_split(self):
        self.assertEqual(load_test.phase_counts(200), (100, 100))
        self.assertEqual(load_test.phase_counts(3), (2, 1))
        self.assertEqual(load_test.phase_counts(0), (0, 0))
        self.assertEqual(load_test.payloads(2, 42), load_test.payloads(2, 42))
        self.assertNotEqual(load_test.payloads(2, 42), load_test.payloads(2, 43))

    def test_submit_and_terminal_status(self):
        replies = [
            io.BytesIO(json.dumps({"job_id": "one"}).encode()),
            io.BytesIO(json.dumps({"job_id": "one", "status": "done"}).encode()),
        ]
        with patch.object(load_test.urllib.request, "urlopen", side_effect=replies):
            job = load_test.submit("http://localhost", "cold", 0, 42, {})
            self.assertEqual(job.job_id, "one")
            self.assertEqual(load_test.get_job("http://localhost", job)["status"], "done")

    def test_missing_job_id_is_recorded_as_lost(self):
        job = load_test.Submission("cold", 0, "one")
        error = HTTPError("http://localhost", 404, "missing", {}, None)
        with patch.object(load_test, "request_json", side_effect=error):
            self.assertEqual(load_test.get_job("http://localhost", job),
                             {"job_id": "one", "status": "lost"})

    def test_wrong_gateway_id_fails_even_if_status_is_valid(self):
        job = load_test.Submission("cold", 0, "one")
        with patch.object(load_test, "request_json", return_value={"job_id": "two", "status": "done"}):
            with self.assertRaisesRegex(ValueError, "Unexpected gateway status"):
                load_test.get_job("http://localhost", job)

    def test_wait_jobs_records_timeout_at_deadline(self):
        job = load_test.Submission("cold", 0, "one")
        with patch.object(load_test, "get_job", return_value={"job_id": "one", "status": "running"}):
            with ThreadPoolExecutor(1) as pool:
                results = tuple(load_test.wait_jobs(
                    pool, "http://localhost", (job,),
                    clock=iter((0, 899, 900)).__next__, sleep=lambda _: None))
        self.assertEqual(results, ((job, {"job_id": "one", "status": "timeout"}),))

    def test_health_deadline_prevents_probe(self):
        with patch.object(measure_start.urllib.request, "urlopen") as request:
            with self.assertRaisesRegex(TimeoutError, "/health"):
                measure_start.wait_health("http://localhost", Mock(), 5, clock=lambda: 5)
        request.assert_not_called()

    def test_health_exits_if_server_died(self):
        with self.assertRaisesRegex(RuntimeError, "before health"):
            measure_start.wait_health("http://localhost", Mock(poll=lambda: 1, returncode=1),
                                      5, clock=lambda: 0)

    def test_health_returns_timestamp_when_ready(self):
        response = Mock(status=200)
        request = Mock()
        request.__enter__ = Mock(return_value=response)
        request.__exit__ = Mock(return_value=False)
        with patch.object(measure_start.urllib.request, "urlopen", return_value=request):
            self.assertEqual(measure_start.wait_health(
                "http://localhost", Mock(poll=lambda: None), 5, clock=iter((3, 4)).__next__), 4)

    def test_load_cli_persists_both_bursts(self):
        def submit(_, phase, index, seed, payload):
            self.assertEqual(seed, 42)
            self.assertEqual(payload["max_tokens"], 32)
            return load_test.Submission(phase, index, phase + str(index))

        def get_job(_, job):
            return {"job_id": job.job_id, "status": "done", "attempts": 1,
                    "timings": {"created_at": 1000, "first_token_at": 1050, "finished_at": 1100}}

        with tempfile.TemporaryDirectory() as temp:
            with (patch("sys.argv", ["load_test", "--burst", "2", "--idle-seconds", "0", "--out", temp]),
                  patch.object(load_test, "submit", side_effect=submit),
                  patch.object(load_test, "get_job", side_effect=get_job),
                  patch.object(load_test, "backend_ready", side_effect=[False, True])):
                load_test.main()
            directory = Path(temp)
            summary = json.loads((directory / "load_summary.json").read_text())
            self.assertEqual(summary, {"seed": 42, "requested": 2, "outcomes": {"done": 2}})
            with (directory / "jobs.csv").open() as stream:
                jobs = list(csv.DictReader(stream))
            self.assertEqual([(j["phase"], j["job_id"], j["first_token_at"]) for j in jobs],
                             [("cold", "cold0", "1050"), ("warm", "warm0", "1050")])
            with (directory / "phases.csv").open() as stream:
                self.assertEqual([row["backend_ready_at_start"] for row in csv.DictReader(stream)],
                                 ["False", "True"])
            self.assertEqual(len((directory / "responses.jsonl").read_text().splitlines()), 2)
            self.assertEqual(len((directory / "submissions.jsonl").read_text().splitlines()), 2)

    def test_measure_cli_reports_three_elapsed_times(self):
        with (patch("sys.argv", ["measure_start", "--port", "80", "--model", "test",
                                 "--log", "service.log", "--", "server"]),
              patch.object(measure_start, "service", return_value=contextlib.nullcontext(None)) as service,
              patch.object(measure_start, "wait_health", return_value=12) as health,
              patch.object(measure_start, "first_token", return_value=13),
              patch.object(measure_start.time, "monotonic", return_value=10),
              contextlib.redirect_stdout(io.StringIO()) as result):
            measure_start.main()
        self.assertEqual(result.getvalue().strip(), "2.000000,3.000000,1.000000")
        service.assert_called_once_with(["server"], Path("service.log"))
        health.assert_called_once_with("http://127.0.0.1:80", None, 190)

    def test_duplicate_job_ids_fail(self):
        jobs = (load_test.Submission("cold", 0, "one"), load_test.Submission("cold", 1, "one"))
        with self.assertRaisesRegex(ValueError, "duplicate"):
            load_test.unique_jobs(jobs)

    def test_bad_job_id_fails_before_poll(self):
        stream = io.BytesIO(b'{"job_id":""}')
        with patch.object(load_test.urllib.request, "urlopen", return_value=stream):
            with self.assertRaisesRegex(ValueError, "job id"):
                load_test.submit("http://localhost", "cold", 0, 42, {})


if __name__ == "__main__":
    unittest.main()
