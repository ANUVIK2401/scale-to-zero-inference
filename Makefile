SHELL := /bin/bash
.DEFAULT_GOAL := test
KIND_CLUSTER := s2z-local
KIND_KUBECONFIG := $(abspath $(shell git rev-parse --git-dir)/kind-local.kubeconfig)
LOCAL_KUBECTL := kubectl --kubeconfig "$(KIND_KUBECONFIG)" --context kind-$(KIND_CLUSTER)
KEDA_VERSION = $(shell cat deploy/keda.version)
MONITORING_VERSION = $(shell cat observability/chart.version)

.PHONY: video build test fmt fmt-check lint cargo-test pytest up-compose down-compose
.PHONY: kind-cluster keda-install images-kind images-amd64 up down
.PHONY: monitoring-core monitoring

build:
	cargo build --workspace

fmt:
	cargo fmt --all

fmt-check:
	cargo fmt --all -- --check

lint:
	cargo clippy --workspace --all-targets -- -D warnings

cargo-test:
	cargo test --workspace

pytest:
	uv run --project tools pytest -q tools/tests

test: fmt-check lint cargo-test pytest

up-compose:
	COMPOSE_DISABLE_ENV_FILE=1 docker compose up -d --build

down-compose:
	COMPOSE_DISABLE_ENV_FILE=1 docker compose down

kind-cluster:
	@if kind get clusters | rg -Fxq '$(KIND_CLUSTER)'; then \
		kind export kubeconfig --name "$(KIND_CLUSTER)" --kubeconfig "$(KIND_KUBECONFIG)"; \
	else \
		kind create cluster --config deploy/kind.yaml --kubeconfig "$(KIND_KUBECONFIG)" --wait 120s; \
	fi
	$(LOCAL_KUBECTL) wait --for=condition=Ready nodes --all --timeout=120s

keda-install: kind-cluster
	helm upgrade --install keda keda --repo https://kedacore.github.io/charts \
		--version "$(KEDA_VERSION)" --namespace keda --create-namespace \
		--kubeconfig "$(KIND_KUBECONFIG)" --kube-context kind-$(KIND_CLUSTER) --wait --timeout 180s
	$(LOCAL_KUBECTL) wait --for=condition=Established crd/scaledobjects.keda.sh --timeout=60s

images-kind: kind-cluster
	docker buildx build --platform linux/arm64 --load --provenance=false --build-arg BIN=gateway -t s2z-gateway:kind .
	docker buildx build --platform linux/arm64 --load --provenance=false --build-arg BIN=worker -t s2z-worker:kind .
	kind load docker-image --name "$(KIND_CLUSTER)" s2z-gateway:kind s2z-worker:kind
	docker exec "$(KIND_CLUSTER)-control-plane" crictl pull docker.io/library/redis:7
	docker exec "$(KIND_CLUSTER)-control-plane" crictl pull ghcr.io/llm-d/llm-d-inference-sim:v1.2.0

images-amd64:
	docker buildx build --platform linux/amd64 --load --provenance=false --build-arg BIN=gateway -t s2z-gateway:amd64 .
	docker buildx build --platform linux/amd64 --load --provenance=false --build-arg BIN=worker -t s2z-worker:amd64 .

up: keda-install images-kind
	@restart=false; \
	if $(LOCAL_KUBECTL) -n s2z get deployment gateway -o name >/dev/null 2>&1; then restart=true; fi; \
	$(LOCAL_KUBECTL) apply -k deploy/overlays/local && \
	if $$restart; then $(LOCAL_KUBECTL) -n s2z rollout restart deployment/gateway deployment/worker; fi
	$(LOCAL_KUBECTL) -n s2z rollout status statefulset/redis --timeout=120s
	$(LOCAL_KUBECTL) -n s2z rollout status deployment/gateway --timeout=120s
	$(LOCAL_KUBECTL) -n s2z wait --for=condition=Ready scaledobject/worker --timeout=120s
	curl -fsS --max-time 3 --retry 10 --retry-delay 1 --retry-all-errors http://127.0.0.1:18080/healthz

down:
	kind delete cluster --name "$(KIND_CLUSTER)" --kubeconfig "$(KIND_KUBECONFIG)"

monitoring-core: kind-cluster
	helm upgrade --install s2z-monitoring kube-prometheus-stack \
		--repo https://prometheus-community.github.io/helm-charts --version "$(MONITORING_VERSION)" \
		--namespace monitoring --create-namespace --values observability/prometheus-values.yaml \
		--kubeconfig "$(KIND_KUBECONFIG)" --kube-context kind-$(KIND_CLUSTER) --wait --timeout 300s
	$(LOCAL_KUBECTL) -n monitoring wait --for=create pod -l app.kubernetes.io/name=prometheus --timeout=120s
	$(LOCAL_KUBECTL) -n monitoring wait --for=condition=Ready pod -l app.kubernetes.io/name=prometheus --timeout=120s

monitoring: monitoring-core
	$(LOCAL_KUBECTL) apply -f observability/service-monitors.yaml
	@set -o pipefail; \
	$(LOCAL_KUBECTL) -n monitoring create configmap s2z-inference-dashboard \
		--from-file=s2z-inference.json=observability/grafana-dashboard.json --dry-run=client -o yaml | \
	$(LOCAL_KUBECTL) label --local -f - grafana_dashboard=1 -o yaml | \
	$(LOCAL_KUBECTL) -n monitoring apply -f -

KOKORO_DIR ?= $(HOME)/.cache/kokoro

video:
	uv run --project tools python tools/build_video_data.py
	uv run --project tools --with kokoro-onnx python tools/build_video_voice.py --model-dir $(KOKORO_DIR)
	uv run --project tools python tools/build_video_audio.py
	cd video && npm ci && npm run render && npm run poster && npm run gif
