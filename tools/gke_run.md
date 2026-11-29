# Owner runbook for the CPU-only GKE trial

Run from `~/Documents/Projects/s2z-gke` on `prep/gke`, starting November 29, 2026. These commands are for the owner and include cloud mutations. Recheck the [trial balance and expiry](https://console.cloud.google.com/billing/credits?project=project-906be6f7-8479-464b-a26) first. Stay on the Free Trial, use CPU nodes and port-forward only, and destroy by December 15 or earlier if the trial expires first. Review the plan before apply, review each experiment estimate before starting, and confirm the VM belongs to the worker pool before the E3 node deletion.

## Credit estimates

USD credit draw, rounded up to the next cent. System node hour ≈ $0.074 and worker node hour ≈ $0.141, including $0.005 for the ephemeral IPv4 address and $0.00165 for the 30 GB boot disk (`30 × $0.04 / 730`). Add about $0.0014 per cluster hour for the 10 GB Redis balanced disk after deployment. The estimate assumes GKE's monthly $74.40 fee credit is available. If it is exhausted, add $0.10 per cluster hour. The rows total 16.25 system and 17 worker node-hours, or $3.68. Allow $5 in trial credit for provisioning delays, storage and egress, or $6 if the GKE fee credit is exhausted. Check actual credit after the session. A running system node with Redis costs about $1.81 per extra day even when worker nodes are at zero.

| Step | System node-hours | Worker node-hours | Estimated credit |
| --- | ---: | ---: | ---: |
| 1. Check prerequisites and review plan | 0 | 0 | $0.00 |
| 2. Apply and connect, including bootstrap | 0.50 | 0 | $0.04 |
| 3. Build and push images | 0.75 | 0 | $0.06 |
| 4. Install KEDA | 0.25 | 0 | $0.02 |
| 5. Install Prometheus and deploy | 0.50 | 0 | $0.04 |
| 6. Smoke and worker scale-down | 0.50 | 0.50 | $0.11 |
| 7. E1, five cold starts | 2.50 | 2.50 | $0.55 |
| 8. E2a, baked model, five runs | 2.50 | 2.50 | $0.55 |
| 8. E2b, smaller image, five runs | 2.50 | 2.50 | $0.55 |
| 8. E2c, cron warm window, five runs | 2.50 | 2.50 | $0.55 |
| 9. E3, three 200-job runs | 2.25 | 4.50 | $0.81 |
| 10. E5, warm and cold bursts | 0.75 | 1.50 | $0.27 |
| 11. Final scale to zero | 0.25 | 0.50 | $0.09 |
| 12. Teardown and check | 0.50 | 0 | $0.04 |

Worker totals assume at most one worker for single-job runs and up to two for bursts. Artifact Registry storage has a billing-account allowance of 0.5 GiB-month, then $0.000136986/GiB-hour. Same-region delivery from the registry is free. The number of worker node-hours is measured from node timestamps in the run evidence. [E2 pricing](https://cloud.google.com/products/compute/pricing/general-purpose) · [Disks](https://cloud.google.com/products/block-storage) · [IPv4](https://cloud.google.com/vpc/network-pricing#ipaddress) · [GKE](https://cloud.google.com/kubernetes-engine/pricing) · [Artifact Registry](https://cloud.google.com/artifact-registry/pricing)

## 1. Preflight and review the saved plan

The GKE, Compute Engine, and Artifact Registry APIs are enabled. Helm and the GKE auth plugin are installed. Open a Bash shell and use it for the sections below. The preflight adds the Cloud SDK bin directory when the installed plugin is missing from PATH. [Helm](https://helm.sh/docs/helm/helm_version/) · [GKE authentication plugin](https://docs.cloud.google.com/kubernetes-engine/docs/how-to/cluster-access-for-kubectl)

```bash
cd ~/Documents/Projects/s2z-gke
set -eo pipefail
test "$(git branch --show-current)" = prep/gke
if ! command -v gke-gcloud-auth-plugin >/dev/null &&
   [ -x /opt/homebrew/share/google-cloud-sdk/bin/gke-gcloud-auth-plugin ]; then
  export PATH="/opt/homebrew/share/google-cloud-sdk/bin:$PATH"
fi
for executable in gcloud terraform docker kubectl helm gke-gcloud-auth-plugin jq curl python3; do
  command -v "$executable" >/dev/null || { printf 'Missing %s\n' "$executable"; exit 1; }
done
docker info --format '{{.ServerVersion}}'
export PROJECT=project-906be6f7-8479-464b-a26
export ZONE=us-central1-a REGION=us-central1 CLUSTER=s2z-gke NS=s2z
export SESSION="$(mktemp -d)" BASE_URL=http://127.0.0.1:18080
export KUBECONFIG="$SESSION/kubeconfig"
export REGISTRY="$REGION-docker.pkg.dev/$PROJECT/$CLUSTER"
export REV="$(git rev-parse --short=12 HEAD)-$(date -u +%Y%m%d%H%M%S)"
gcloud config list --format='yaml(core.account,core.project)'
test "$(gcloud config list --format='value(core.account)')" = anuvikt@gmail.com
test "$(gcloud billing projects describe "$PROJECT" --format='value(billingEnabled)' |
  tr '[:upper:]' '[:lower:]')" = true
gcloud compute regions describe "$REGION" --project="$PROJECT" \
  --flatten=quotas --filter='quotas.metric=CPUS OR quotas.metric=E2_CPUS' \
  --format='table(quotas.metric,quotas.usage,quotas.limit)'
enabled_services="$(gcloud services list --enabled --project="$PROJECT" --format='value(config.name)')"
for api in container.googleapis.com compute.googleapis.com artifactregistry.googleapis.com; do
  printf '%s\n' "$enabled_services" | grep -Fx "$api"
done
if ! printf '%s\n' "$enabled_services" | grep -Fx cloudresourcemanager.googleapis.com; then
  printf '%s\n' 'Resource Manager API is absent from the list. Verify access for project IAM before provisioning.'
fi
terraform -chdir=infra/gke init -input=false
terraform -chdir=infra/gke validate -no-color
terraform -chdir=infra/gke plan -input=false -no-color -var="project_id=$PROJECT" -out=tfplan
terraform -chdir=infra/gke show -no-color tfplan | tee docs/gke_plan.txt
```

The [saved plan](../docs/gke_plan.txt) shows 9 additions, 0 changes, and 0 deletions for the trial project. Review the zonal Standard cluster, two node pools, regional Docker registry, VPC and subnet, and node IAM. Keep the binary plan and state local. Stop here for read-only preparation. Step 2 starts owner-only provisioning. If provisioning or an experiment stops midway, go directly to step 12 to clean up.

## 2. Apply and connect

```bash
terraform -chdir=infra/gke apply -input=false tfplan
gcloud container clusters get-credentials "$CLUSTER" --zone="$ZONE" --project="$PROJECT"
kubectl get nodes -o wide
kubectl version
kubectl get sc standard-rwo
kubectl api-resources --api-group=apps
```

Confirm the one system node is Ready, worker nodes are absent and the selected server supports native sidecars (stable in Kubernetes 1.33). The separate kubeconfig scopes the remaining Kubernetes commands to this cluster.

## 3. Build and push linux/amd64 images

The Rust builds use the committed tree as context so local Terraform files and other untracked files stay outside it. The baseline and both Ollama image variants use the same release and registry. E2b copies the CPU libraries from the upstream image and retains the same runtime dependencies. [Docker push authentication](https://docs.cloud.google.com/artifact-registry/docs/docker/authentication) · [Upstream Ollama image](https://github.com/ollama/ollama/blob/v0.17.7/Dockerfile)

```bash
gcloud auth configure-docker "$REGION-docker.pkg.dev"
for bin in gateway worker; do
  git archive HEAD | docker buildx build --platform linux/amd64 \
    --build-arg "BIN=$bin" --push -t "$REGISTRY/$bin:$REV" -f Dockerfile -
done

mkdir -p "$SESSION/baseline" "$SESSION/baked" "$SESSION/small"
printf '%s\n' 'FROM ollama/ollama:0.17.7' > "$SESSION/baseline/Dockerfile"
docker buildx build --platform linux/amd64 --provenance=false --sbom=false \
  --push -t "$REGISTRY/ollama:$REV" "$SESSION/baseline"
cat > "$SESSION/baked/Dockerfile" <<'DOCKER'
ARG BASE
FROM ${BASE}
ENV OLLAMA_MODELS=/opt/ollama-models
RUN set -eu; ollama serve & pid=$!; trap 'kill "$pid"' EXIT; \
    for attempt in $(seq 1 30); do ollama list >/dev/null 2>&1 && break; sleep 1; done; \
    ollama list >/dev/null; ollama pull qwen2.5:0.5b
DOCKER
cat > "$SESSION/small/Dockerfile" <<'DOCKER'
ARG BASE
FROM ${BASE} AS upstream
FROM ubuntu:24.04
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates libvulkan1 libopenblas0 && rm -rf /var/lib/apt/lists/*
COPY --from=upstream /usr/bin/ollama /usr/bin/ollama
COPY --from=upstream /usr/lib/ollama/libggml-base.so* /usr/lib/ollama/
COPY --from=upstream /usr/lib/ollama/libggml-cpu*.so* /usr/lib/ollama/
DOCKER
for variant in baked small; do
  docker buildx build --platform linux/amd64 --provenance=false --sbom=false \
    --build-arg "BASE=$REGISTRY/ollama:$REV" --push \
    -t "$REGISTRY/ollama-$variant:$REV" "$SESSION/$variant"
done
```

## 4. Install KEDA

```bash
helm repo add kedacore https://kedacore.github.io/charts
helm repo update kedacore
helm upgrade --install keda kedacore/keda --version 2.18.3 \
  --namespace keda --create-namespace --atomic --timeout 8m
kubectl wait --for=condition=Established crd/scaledobjects.keda.sh --timeout=120s
```

## 5. Install Prometheus, then deploy the overlay

The chart runs a small Prometheus with short retention. The worker PodMonitor follows worker Pods during autoscaling. Access both gateway and Prometheus via loopback port-forward.

```bash
helm repo add prometheus-community https://prometheus-community.github.io/helm-charts
helm repo update prometheus-community
helm upgrade --install prom prometheus-community/kube-prometheus-stack \
  --version 80.13.3 --namespace monitoring --create-namespace --atomic --timeout 8m \
  --set grafana.enabled=false --set alertmanager.enabled=false \
  --set kubeControllerManager.enabled=false --set kubeScheduler.enabled=false \
  --set kubeEtcd.enabled=false --set kubeProxy.enabled=false \
  --set defaultRules.create=false --set nodeExporter.enabled=false \
  --set prometheus.serviceAccount.createTokenSecret=false \
  --set prometheus.prometheusSpec.retention=12h \
  --set prometheus.prometheusSpec.retentionSize=1GB \
  --set prometheus.prometheusSpec.resources.requests.cpu=100m \
  --set prometheus.prometheusSpec.resources.requests.memory=256Mi \
  --set prometheus.prometheusSpec.podMonitorSelectorNilUsesHelmValues=false

kubectl kustomize deploy/overlays/gke | sed \
  -e "s|s2z/gateway:local|$REGISTRY/gateway:$REV|g" \
  -e "s|s2z/worker:local|$REGISTRY/worker:$REV|g" \
  -e "s|ollama/ollama:0.17.7|$REGISTRY/ollama:$REV|g" > "$SESSION/apps.yaml"
kubectl apply --server-side -f "$SESSION/apps.yaml"
kubectl -n "$NS" rollout status statefulset/redis --timeout=8m
kubectl -n "$NS" rollout status deployment/gateway --timeout=8m
kubectl -n "$NS" wait --for=condition=Ready scaledobject/worker --timeout=120s
kubectl -n "$NS" get svc
kubectl -n "$NS" exec redis-0 -- redis-cli XINFO GROUPS jobs

kubectl -n "$NS" apply -f - <<'YAML'
apiVersion: monitoring.coreos.com/v1
kind: PodMonitor
metadata:
  name: gateway
spec:
  selector:
    matchLabels:
      app: gateway
  podMetricsEndpoints:
    - port: http
      interval: 5s
---
apiVersion: monitoring.coreos.com/v1
kind: PodMonitor
metadata:
  name: worker
spec:
  selector:
    matchLabels:
      app: worker
  podMetricsEndpoints:
    - port: metrics
      interval: 5s
YAML

kubectl -n "$NS" port-forward svc/gateway 18080:8080 > "$SESSION/gateway.log" 2>&1 &
GW_FORWARD=$!
kubectl -n monitoring port-forward svc/prom-kube-prometheus-stack-prometheus 19090:9090 \
  > "$SESSION/prometheus.log" 2>&1 &
PROM_FORWARD=$!
curl --retry 15 --retry-connrefused --retry-delay 1 --fail --silent --show-error "$BASE_URL/healthz"
curl --retry 15 --retry-connrefused --retry-delay 1 --fail --silent --show-error \
  http://127.0.0.1:19090/-/ready
```

## 6. Smoke from zero

Load these helpers in the same shell. Each run preserves accepted IDs, timestamped snapshots and metrics, and writes a CSV and summary. The app tools in this worktree are stubs, so the commands below use the job API directly. The `wait_zero` helper checks desired replicas, actual pods and worker nodes for up to 25 minutes.

```bash
k() { kubectl --request-timeout=15s -n "$NS" "$@"; }

wait_zero() {
  local deadline=$((SECONDS + 1500)) status pods nodes
  until (( SECONDS >= deadline )); do
    status="$(k get deployment/worker -o jsonpath='{.spec.replicas}')" || return
    pods="$(k get pods -l app=worker -o name)" || return
    nodes="$(k get nodes -l pool=workers -o name)" || return
    if [ "$status" = 0 ] && [ -z "$pods" ] && [ -z "$nodes" ]; then
      date -u +%FT%TZ
      return 0
    fi
    sleep 10
  done
  k get deploy,so,pods,nodes -o wide >&2
  return 1
}

new_run() {
  RUN="results/gke/$1/$(date -u +%Y%m%dT%H%M%SZ)"
  mkdir -p "$(dirname "$RUN")"
  mkdir "$RUN"
  local spec images
  spec="$(k get scaledobject worker -o json | jq -c '.spec')"
  images="$(k get deployment gateway worker -o json | jq -c     '[.items[] | .spec.template.spec | (.initContainers // []) + .containers | .[] | .image]')"
  jq -n --arg sha "$(git rev-parse HEAD)" --arg run "$1" --arg image_tag "$REV"     --argjson keda "$spec" --argjson images "$images"     '{git_sha:$sha,run:$run,env:"gke",backend:"ollama",model:"qwen2.5:0.5b",
      seed:42,keda:$keda,image_tag:$image_tag,images:$images}' > "$RUN/settings.json"
  : > "$RUN/timeline.ndjson"
  RUN_STARTED="$(date +%s)"
  (
    for sample in $(seq 1 660); do
      k get pods,nodes,deployments,events -o json |
        jq -c --arg at "$(date -u +%FT%TZ)" '{at:$at,items:.items}'         >> "$RUN/timeline.ndjson" || true
      sleep 5
    done
  ) 2> "$RUN/collector.log" &
  COLLECTOR=$!
}

capture_queue() {
  local phase="$1"
  k exec redis-0 -- redis-cli XINFO GROUPS jobs > "$RUN/redis-groups-$phase.txt"
  k exec redis-0 -- redis-cli XPENDING jobs workers > "$RUN/redis-pending-$phase.txt"
}

close_run() {
  kill "$COLLECTOR" 2>/dev/null || true
  wait "$COLLECTOR" 2>/dev/null || true
  capture_queue final
  curl -fsS --max-time 10 http://127.0.0.1:19090/api/v1/targets > "$RUN/prom-targets.json"
  curl -fsS --max-time 10 -G http://127.0.0.1:19090/api/v1/query \
    --data-urlencode "query=sum(increase(duplicate_completions_total{namespace=\"$NS\"}[$(($(date +%s) - RUN_STARTED + 1))s]))" \
    > "$RUN/duplicate-completions.json"
  k get events --sort-by=.metadata.creationTimestamp > "$RUN/events.txt"
  jq -s '
    [.[] | .items[] | select(.kind=="Pod" and (.metadata.labels.app=="worker" or
      .metadata.labels.app=="gateway")) |
      ((.status.initContainerStatuses // []) + (.status.containerStatuses // []))[] |
      select(.imageID != null and .imageID != "") | {name,image,imageID}] | unique
  ' "$RUN/timeline.ndjson" > "$RUN/image-digests.json"
  jq --slurpfile digests "$RUN/image-digests.json" '. + {image_digests:$digests[0]}' \
    "$RUN/settings.json" > "$RUN/settings.tmp"
  mv "$RUN/settings.tmp" "$RUN/settings.json"
}

cat > "$SESSION/jobs.py" <<'PY'
import collections
import csv
import json
import math
import os
from pathlib import Path
import random
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

mode, directory = sys.argv[1:3]
run = Path(directory)
base = os.environ["BASE_URL"]
accepted = run / "accepted.ndjson"
terminal = {"done", "failed", "dead"}


def request(path, payload=None, key=None):
    data = None if payload is None else json.dumps(payload).encode()
    headers = {} if key is None else {"Content-Type": "application/json", "Idempotency-Key": key}
    try:
        with urlopen(Request(base + path, data, headers), timeout=5) as response:
            return response.status, json.load(response)
    except HTTPError as error:
        return error.code, {}
    except (URLError, TimeoutError):
        return 0, {}


def submit(phase, count, tokens):
    rng = random.Random(42)
    with accepted.open("a") as rows:
        for index in range(count):
            sample = rng.randrange(10000)
            prompt = f"Continue counting from {sample} with numeral values and commas."
            payload = {"messages": [{"role": "user", "content": prompt}],
                       "max_tokens": tokens, "temperature": 0}
            key = f"{run.parent.name}-{run.name}-{phase}-{index}"
            for retry in range(3):
                code, body = request("/v1/jobs", payload, key)
                if code == 202 or code in range(400, 500) and code != 429:
                    break
                if retry < 2:
                    time.sleep(1)
            rows.write(json.dumps({"phase": phase, "index": index, "http": code,
                                   "job_id": body.get("job_id")}) + "\n")
            rows.flush()


def summarize(rows, last, misses):
    keys = ("enqueued_at", "claimed_at", "first_token_at", "finished_at")
    counts = collections.defaultdict(collections.Counter)
    samples = collections.defaultdict(list)
    with (run / "jobs.csv").open("w", newline="") as file:
        out = csv.writer(file)
        out.writerow(["phase", "index", "submission_http", "job_id", "status", "attempts", *keys])
        for row in rows:
            job_id = row["job_id"]
            job = last.get(job_id, {})
            default = "rejected_or_unknown_submission" if job_id is None else (
                "missing" if misses[job_id] >= 2 else "incomplete"
            )
            status = job.get("status", default)
            timings = job.get("timings", {})
            out.writerow([row["phase"], row["index"], row["http"], job_id,
                          status, job.get("attempts"), *(timings.get(k) for k in keys)])
            counts[row["phase"]][status] += 1
            if status == "done" and all(timings.get(k) is not None for k in keys):
                start, _, first, finish = [timings[k] for k in keys]
                samples[row["phase"]].append((first - start, finish - start))

    def percentiles(values):
        ordered = sorted(values)
        if not ordered:
            return "unavailable"
        return "/".join(str(ordered[math.ceil(len(ordered) * p) - 1]) for p in (0.5, 0.95))

    with (run / "summary.md").open("w") as summary:
        for phase, outcomes in counts.items():
            print(f"## {phase}\n", file=summary)
            print(f"Outcomes {dict(outcomes)}.\n", file=summary)
            valid = samples[phase]
            print(f"TTFT p50/p95 (ms) {percentiles(v[0] for v in valid)}.\n"
                  f"Latency p50/p95 (ms) {percentiles(v[1] for v in valid)}.\n", file=summary)
        print("Use captured metrics and events for duplicate completions and worker node lifetime.",
              file=summary)


def observe(seconds):
    rows = [json.loads(line) for line in accepted.read_text().splitlines()]
    pending = {row["job_id"] for row in rows if row["job_id"]}
    misses = collections.Counter()
    last = {}
    deadline = time.monotonic() + seconds
    with ThreadPoolExecutor(max_workers=12) as pool:
        while pending and time.monotonic() < deadline:
            ids = sorted(pending)
            results = pool.map(lambda job: request("/v1/jobs/" + job), ids)
            for job, (code, value) in zip(ids, results):
                if code == 404:
                    misses[job] += 1
                    last.pop(job, None)
                elif code == 200:
                    misses[job] = 0
                    if value.get("status") in terminal:
                        last[job] = value
                        pending.remove(job)
            if pending:
                time.sleep(2)
    (run / "terminal.json").write_text(json.dumps(last, indent=2) + "\n")
    summarize(rows, last, misses)


if mode == "submit":
    submit(sys.argv[3], int(sys.argv[4]), int(sys.argv[5]))
elif mode == "watch":
    observe(int(sys.argv[3]))
else:
    sys.exit("expected submit or watch")
PY

submit() { python3 "$SESSION/jobs.py" submit "$RUN" "$1" "$2" "$3"; }
watch_jobs() { python3 "$SESSION/jobs.py" watch "$RUN" "${1:-1200}"; }

cold_once() {
  wait_zero
  new_run "$1"
  date -u +%FT%TZ > "$RUN/idle-before.txt"
  submit cold 1 16
  watch_jobs
  local job worker
  job="$(jq -er '.job_id' "$RUN/accepted.ndjson")"
  worker="$(k exec redis-0 -- redis-cli --raw HGET "job:$job" worker)"
  if [ -n "$worker" ]; then
    k exec redis-0 -- redis-cli --raw HGET "worker:$worker" backend_ready_at \
      > "$RUN/backend-ready-ms.txt"
  fi
  wait_zero > "$RUN/idle-after.txt"
  close_run
  jq -e --arg job "$job" '.[$job].status == "done"' "$RUN/terminal.json" >/dev/null
}

cold_once smoke
```

Confirm the timeline shows a worker node appear, a job finish and the worker node disappear with the system node still Ready. Record from job completion to the first snapshot with the worker node absent. Start E1 only after the smoke passes.

## 7. E1 baseline, five cold starts

```bash
for trial in 1 2 3 4 5; do cold_once e1; done
```

For each cold run, write the phase table in `summary.md` using the collected evidence below. Mark missing timestamps as unavailable. Use milliseconds consistently. Ollama confirms local weights at T7, and first inference can still map those weights into memory before T8. [Architecture timing contract](../docs/ARCHITECTURE.md#28-cold-start-phases-profiler-output-per-run)

| Phase | Recorded evidence |
| --- | --- |
| T0, T8, T9 | `jobs.csv` fields `enqueued_at`, `first_token_at`, `finished_at` |
| T1 | HPA `SuccessfulRescale` event or first observed positive Deployment replicas |
| T2, T3 | `FailedScheduling` and `TriggeredScaleUp` events scoped to the worker Pod |
| T4 | The worker Node's Ready condition `lastTransitionTime` |
| T5 | Worker and Ollama `Pulled` event messages with pull durations |
| T6 | Earliest startedAt across worker and Ollama init-container statuses |
| T7 | `backend-ready-ms.txt` |

```bash
jq -s '[.[] | .items[] | select(.kind=="Event") |
  {object:.involvedObject.name,reason,message,at:(.eventTime // .firstTimestamp //
  .metadata.creationTimestamp)}] | unique | sort_by(.at)' "$RUN/timeline.ndjson"
jq -s '[.[] | .items[] | select(.kind=="Node" and .metadata.labels.pool=="workers") |
  {node:.metadata.name,ready:[.status.conditions[] | select(.type=="Ready" and
   .status=="True") | .lastTransitionTime]}] | unique' "$RUN/timeline.ndjson"
jq -s '[.[] | .items[] | select(.kind=="Pod" and .metadata.labels.app=="worker") |
  (.status.initContainerStatuses // []) + (.status.containerStatuses // []) | .[] |
  {name,start:.state.running.startedAt}] | unique' "$RUN/timeline.ndjson"
cat "$RUN/jobs.csv" "$RUN/backend-ready-ms.txt"
```

## 8. E2, one change at a time

Use the E1 phase-table method for the baked and smaller images. Confirm the smaller image has fewer compressed layer bytes before running it. A cron sample starts with zero nodes, records the cron activation and waits for the worker to be Ready before submitting. Its job latency measures the effect of shifting the cold start before user traffic. Include the warm-window node time in the comparison. [KEDA cron trigger](https://keda.sh/docs/2.18/scalers/cron/)

```bash
ollama_image() {
  k patch deployment worker --type=strategic -p "$(jq -nc --arg image "$1"     '{spec:{template:{spec:{initContainers:[{name:"ollama",image:$image}]}}}}')"
}

compressed_bytes() {
  docker buildx imagetools inspect --raw "$1" | jq -er '[.layers[].size] | add'
}

worker_ready() {
  local deadline=$((SECONDS + 600)) ready
  until (( SECONDS >= deadline )); do
    ready="$(k get deployment worker -o jsonpath='{.status.readyReplicas}')"
    if [ "${ready:-0}" -gt 0 ]; then return 0; fi
    sleep 5
  done
  return 1
}

wait_zero
ollama_image "$REGISTRY/ollama-baked:$REV"
for trial in 1 2 3 4 5; do cold_once e2/baked; done

test "$(compressed_bytes "$REGISTRY/ollama-small:$REV")"   -lt "$(compressed_bytes "$REGISTRY/ollama:$REV")"
ollama_image "$REGISTRY/ollama-small:$REV"
for trial in 1 2 3 4 5; do cold_once e2/small-image; done

ollama_image "$REGISTRY/ollama:$REV"
remove_cron() {
  k patch scaledobject worker --type=json -p='[{"op":"remove","path":"/spec/triggers/1"}]'
}

cron_once() (
  wait_zero
  new_run e2/cron
  local window
  window="$(python3 - <<'PY'
from datetime import datetime, timedelta, timezone
start = datetime.now(timezone.utc) + timedelta(minutes=2)
end = start + timedelta(minutes=12)
print(start.strftime("%M %H * * *"), end.strftime("%M %H * * *"), sep="|")
PY
)"
  trap 'remove_cron' EXIT
  k patch scaledobject worker --type=json -p "$(jq -nc     --arg start "${window%|*}" --arg end "${window#*|}"     '[{op:"add",path:"/spec/triggers/-",value:{type:"cron",metadata:
      {timezone:"Etc/UTC",start:$start,end:$end,desiredReplicas:"1"}}}]')"
  k get scaledobject worker -o json | jq '.spec' > "$RUN/cron-scaler.json"
  worker_ready
  date -u +%FT%TZ > "$RUN/worker-ready-before-submit.txt"
  submit cron-warm 1 16
  watch_jobs
  remove_cron
  trap - EXIT
  wait_zero > "$RUN/idle-after.txt"
  close_run
  jq -e 'length == 1 and all(.[]; .status == "done")' "$RUN/terminal.json" >/dev/null
)
for trial in 1 2 3 4 5; do cron_once; done
```

## 9. E3, pod kill, forced scale-down and worker VM deletion

Use 200 jobs per scenario with the same seed and 32-token cap. Confirm active Redis lag or pending work before a disruption. The pause annotation requests zero replicas while preserving the ScaledObject's normal bounds. Record when the deployment requests zero and when the pods actually terminate. The 360-second grace window can last beyond the 30-second pause. [KEDA pause semantics](https://keda.sh/docs/2.18/concepts/scaling-deployments/#pausing-autoscaling)

```bash
burst_begin() {
  wait_zero
  new_run "e3/$1"
  submit burst 200 32
  worker_ready
  capture_queue before
  cat "$RUN/redis-groups-before.txt" "$RUN/redis-pending-before.txt"
}

queue_active() {
  local lag pending
  lag="$(k exec redis-0 -- redis-cli --raw XINFO GROUPS jobs | awk '$0 == "lag" {getline; print}')"
  pending="$(k exec redis-0 -- redis-cli --raw XPENDING jobs workers | sed -n '1p')"
  (( ${lag:-0} + ${pending:-0} > 0 ))
}

burst_end() {
  watch_jobs
  capture_queue after
  wait_zero > "$RUN/idle-after.txt"
  close_run
  cat "$RUN/summary.md"
}

burst_begin pod-kill
RANDOM=42
for attempt in 1 2 3 4 5; do
  queue_active || break
  pod="$(k get pods -l app=worker -o json | jq -r --argjson draw "$RANDOM" '
    [.items[] | select(.status.phase=="Running" and .metadata.deletionTimestamp==null) |
     .metadata.name] | sort | if length>0 then .[$draw % length] else empty end')"
  if [ -n "$pod" ]; then
    printf '%s pod-kill %s\n' "$(date -u +%FT%TZ)" "$pod" >> "$RUN/chaos.log"
    k delete pod "$pod" --grace-period=0 --force --wait=false
  fi
  sleep 20
done
test -s "$RUN/chaos.log"
burst_end

burst_begin paused-zero
(
  queue_active
  trap 'k annotate scaledobject worker autoscaling.keda.sh/paused-replicas-' EXIT
  k annotate scaledobject worker autoscaling.keda.sh/paused-replicas=0 --overwrite
  k wait deployment/worker --for=jsonpath='{.spec.replicas}'=0 --timeout=120s
  date -u +%FT%TZ > "$RUN/paused-zero-at.txt"
  sleep 30
)
burst_end

burst_begin node-delete
queue_active
node="$(k get pods -l app=worker -o json | jq -er '
  [.items[] | select(.status.phase=="Running" and .metadata.deletionTimestamp==null) |
   .spec.nodeName][0]')"
provider_id="$(k get node "$node" -o json | jq -er '
  select(.metadata.labels.pool=="workers" and
    .metadata.labels["cloud.google.com/gke-nodepool"]=="workers") | .spec.providerID')"
prefix="gce://$PROJECT/$ZONE/"
[[ "$provider_id" == "$prefix"* ]]
vm="${provider_id#"$prefix"}"
[[ "$vm" == gke-s2z-gke-workers-* ]]
printf '%s worker-vm %s\n' "$(date -u +%FT%TZ)" "$provider_id" | tee "$RUN/chaos.log"
gcloud compute instances delete "$vm" --project="$PROJECT" --zone="$ZONE"
burst_end
```

Confirm accepted jobs reached a terminal state and preserve any rejected, missing or incomplete jobs in the summary. A timeout can mean Redis pending entries remain with zero undelivered lag. Preserve that outcome before optionally submitting a sentinel job to wake the reclaimer. A retry is visible in `attempts`. Duplicate completions are a separate metric. Use the metric query and scrape evidence, and record gaps during termination as unknown.

## 10. E5, warm burst, idle, cold burst

Start with zero workers, use a primer to make one worker Ready, then send the warm burst. Let KEDA and the node autoscaler return to zero before sending the identical cold burst. Compare p50/p95 TTFT and end-to-end job latency from `summary.md`. Keep the primer out of the warm and cold statistics.

```bash
wait_zero
new_run e5
submit primer 1 16
watch_jobs 600
jq -e 'length == 1 and all(.[]; .status == "done")' "$RUN/terminal.json" >/dev/null
worker_ready
date -u +%FT%TZ > "$RUN/warm-before.txt"
submit warm 50 32
watch_jobs
wait_zero > "$RUN/cold-before.txt"
submit cold 50 32
watch_jobs
wait_zero > "$RUN/idle-after.txt"
close_run
cat "$RUN/summary.md"
```

## 11. Verify workers at zero and record credit

Stop submitting traffic. Restore the stock image and the single Redis Streams trigger if a variant was interrupted. Clear the pause annotation if present. Let the queue drain and verify the worker pool reaches zero through autoscaling.

```bash
k get scaledobject worker -o json | jq '{triggers:.spec.triggers, annotations:.metadata.annotations}'
k exec redis-0 -- redis-cli XINFO GROUPS jobs
k exec redis-0 -- redis-cli XPENDING jobs workers
wait_zero
k get nodes -L pool
gcloud container node-pools describe workers --cluster="$CLUSTER" \
  --project="$PROJECT" --zone="$ZONE" --format='yaml(autoscaling,instanceGroupUrls)'
```

Log remaining trial credit and expiry in `PROGRESS.md` from the billing console. When finishing the session, continue directly to teardown.

## 12. Destroy and verify

Keep the experiment files. Delete the app namespace while the cluster still exists so the CSI driver can delete Redis storage. If provisioning or an experiment fails, still destroy any resources Terraform created. Use this block from a fresh Bash shell if an earlier command exited the original session. Review the destroy prompt before confirming.

```bash
cd ~/Documents/Projects/s2z-gke
export PROJECT=project-906be6f7-8479-464b-a26 ZONE=us-central1-a REGION=us-central1 CLUSTER=s2z-gke NS=s2z
if [ -z "${SESSION:-}" ]; then
  SESSION="$(mktemp -d)"
fi
export KUBECONFIG="$SESSION/kubeconfig"
for forward in "${GW_FORWARD:-}" "${PROM_FORWARD:-}"; do
  if [ -n "$forward" ]; then kill "$forward" 2>/dev/null || true; fi
done

redis_disk=""
if gcloud container clusters get-credentials "$CLUSTER" --zone="$ZONE" --project="$PROJECT"; then
  redis_pv="$(kubectl -n "$NS" get pvc data-redis-0 --ignore-not-found \
    -o jsonpath='{.spec.volumeName}')" || redis_pv=""
  if [ -n "$redis_pv" ]; then
    redis_disk="$(kubectl get pv "$redis_pv" -o jsonpath='{.spec.csi.volumeHandle}')" || redis_disk=""
  fi
  kubectl delete namespace "$NS" --ignore-not-found --timeout=8m ||
    printf 'Namespace cleanup failed. Check for the Redis disk after destroy.\n' >&2
  if [ -n "$redis_pv" ]; then
    kubectl wait --for=delete "pv/$redis_pv" --timeout=8m ||
      printf 'Verify Redis PV deletion in Compute Engine after destroy.\n' >&2
  fi
fi
terraform -chdir=infra/gke destroy -var="project_id=$PROJECT"
terraform -chdir=infra/gke state list

gcloud container clusters list --project="$PROJECT" --filter="name=$CLUSTER"
gcloud compute instances list --project="$PROJECT" --filter='name~^gke-s2z-gke-'
disk_filter="name~^gke-s2z-gke- OR labels.goog-k8s-cluster-name=$CLUSTER"
if [ -n "$redis_disk" ]; then disk_filter="$disk_filter OR name=${redis_disk##*/}"; fi
gcloud compute disks list --project="$PROJECT" --filter="$disk_filter"
gcloud compute firewall-rules list --project="$PROJECT" --filter='name~^gke-s2z-gke-'
gcloud compute forwarding-rules list --project="$PROJECT"
gcloud artifacts repositories list --project="$PROJECT" --location="$REGION"
```

Confirm the project console has no resources from this run. If a leftover appears, match its name and ownership to this deployment before deleting it. Use the disk name saved from the PV and the Terraform resource names above. Record the final credit, the teardown time and any leftover cleanup in `PROGRESS.md`. [GKE deletion](https://docs.cloud.google.com/kubernetes-engine/docs/how-to/deleting-a-cluster) · [Terraform destroy](https://developer.hashicorp.com/terraform/cli/commands/destroy)
