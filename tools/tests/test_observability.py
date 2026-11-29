"""Verify the local scrape and dashboard contracts without a running cluster."""

import json
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
OBSERVABILITY = ROOT / "observability"


def test_service_monitors_select_matching_named_ports() -> None:
    monitors = list(yaml.safe_load_all((OBSERVABILITY / "service-monitors.yaml").read_text()))
    services = {
        document["metadata"]["name"]: document
        for name in ("gateway", "worker")
        for document in yaml.safe_load_all((ROOT / "deploy/base" / f"{name}.yaml").read_text())
        if document["kind"] == "Service"
    }
    expected = {
        "s2z-gateway": ("gateway", "http"),
        "s2z-worker": ("worker", "metrics"),
        "s2z-backend": ("worker", "backend"),
    }
    assert len(monitors) == len(expected)
    assert {monitor["metadata"]["name"] for monitor in monitors} == set(expected)
    for monitor in monitors:
        metadata, spec = monitor["metadata"], monitor["spec"]
        service_name, port_name = expected[metadata["name"]]
        service = services[service_name]
        assert monitor["apiVersion"] == "monitoring.coreos.com/v1"
        assert monitor["kind"] == "ServiceMonitor"
        assert metadata["namespace"] == "s2z"
        assert spec["selector"]["matchLabels"] == {"app": service["metadata"]["labels"]["app"]}
        assert port_name in {port["name"] for port in service["spec"]["ports"]}
        (endpoint,) = spec["endpoints"]
        assert endpoint["port"] == port_name
        assert endpoint["path"] == "/metrics"
        assert {"targetLabel": "job", "replacement": metadata["name"]} in endpoint["relabelings"]


@pytest.mark.parametrize(
    "title, metrics",
    [
        ("Queue", ("queue_lag", "queue_pending")),
        ("Worker replicas", ("kube_deployment_spec_replicas", "kube_deployment_status_replicas_ready")),
        ("Worker pool nodes", ('kube_node_labels{label_pool="workers"}',)),
        ("Job latency", ("worker_job_seconds_bucket", "histogram_quantile(0.50", "histogram_quantile(0.95")),
        ("Time to first token", ("worker_ttft_seconds_bucket",)),
        ("Backend readiness", ("worker_backend_ready_seconds",)),
        ("Reclaims", ("worker_reclaimed_total",)),
        ("Dead-lettered jobs", ("worker_dlq_total",)),
        ("Duplicate completions", ("duplicate_completions_total",)),
    ],
)
def test_dashboard_query_contract(title: str, metrics: tuple[str, ...]) -> None:
    dashboard = json.loads((OBSERVABILITY / "grafana-dashboard.json").read_text())
    (panel,) = [panel for panel in dashboard["panels"] if panel["title"] == title]
    assert panel["datasource"] == {"type": "prometheus", "uid": "prometheus"}
    queries = " ".join(target["expr"] for target in panel["targets"])
    assert all(metric in queries for metric in metrics)
