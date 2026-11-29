"""Access only the kind cluster created for local inference experiments."""

import json
import subprocess
from pathlib import Path
from typing import Any

from load_test import git_sha

CONTEXT = "kind-s2z-local"
NAMESPACE = "s2z"
GATEWAY = "http://127.0.0.1:18080"
DEFAULT_KUBECONFIG = Path(".git/kind-local.kubeconfig")


class Cluster:
    def __init__(self, kubeconfig: Path = DEFAULT_KUBECONFIG) -> None:
        self.kubeconfig = kubeconfig

    def run(self, *args: str, timeout: float = 15) -> str:
        return subprocess.check_output(
            ["kubectl", "--kubeconfig", str(self.kubeconfig), "--context", CONTEXT,
             "--namespace", NAMESPACE, *args],
            text=True,
            timeout=timeout,
        ).strip()

    def data(self, *args: str) -> dict[str, Any]:
        return json.loads(self.run(*args, "-o", "json"))

    def deployment(self) -> dict[str, Any]:
        return self.data("get", "deployment", "worker")

    def workers(self) -> list[dict[str, Any]]:
        return self.data("get", "pods", "-l", "app=worker")["items"]

    def redis(self, *args: str) -> str:
        return self.run("exec", "redis-0", "--", "redis-cli", "--raw", *args)

    def events(self) -> dict[str, Any]:
        return self.data("get", "events")

    def image_id(self, image: str) -> str:
        ref = image if "/" in image else f"docker.io/library/{image}"
        inspected = subprocess.check_output(
            ["docker", "exec", "s2z-local-control-plane", "crictl", "inspecti", "-o", "json", ref],
            text=True,
            timeout=15,
        )
        return json.loads(inspected)["status"]["id"]

    def settings(self) -> dict[str, Any]:
        worker = self.deployment()["spec"]["template"]["spec"]
        worker_container = next(item for item in worker["containers"] if item["name"] == "worker")
        backend = next(item for item in worker["initContainers"] if item["name"] == "backend")
        model = next(item["value"] for item in worker_container["env"] if item["name"] == "MODEL")
        ready_pods = self.data("get", "pods", "-l", "app in (gateway,redis)")["items"]
        images = {
            container["name"]: container["imageID"]
            for pod in ready_pods for container in pod["status"].get("containerStatuses", [])
        }
        images.update(worker=self.image_id(worker_container["image"]), backend=self.image_id(backend["image"]))
        keda = self.data("get", "deployment", "keda-operator", "-n", "keda")
        scaler = self.data("get", "scaledobject", "worker")["spec"]
        return {
            "git_sha": git_sha(),
            "env": "local-kind",
            "context": CONTEXT,
            "namespace": NAMESPACE,
            "backend": "llm-d-inference-sim",
            "backend_image": backend["image"],
            "backend_args": backend["args"],
            "model": model,
            "image_digest": images,
            "keda": {
                "chart": keda["metadata"]["labels"].get("helm.sh/chart"),
                "image": keda["spec"]["template"]["spec"]["containers"][0]["image"],
                **scaler,
            },
        }
