# W2 GKE prep

Checked November 28, 2026, Pacific time, in `s2z-gke` on `prep/gke`. Google Cloud checks stayed read-only. After the owner enabled the GKE API, Terraform initialized, validated, and saved a plan with **9 to add, 0 to change, 0 to destroy**. The binary plan is local at `infra/gke/tfplan`. [Saved plan text](gke_plan.txt)

## Project and billing

| Fact | Evidence and source |
| --- | --- |
| Active CLI account `anuvikt@gmail.com` | `gcloud auth list` and `gcloud config list` returned this account. [Auth list](https://docs.cloud.google.com/sdk/gcloud/reference/auth/list) · [Config list](https://docs.cloud.google.com/sdk/gcloud/reference/config/list) |
| Active project `project-906be6f7-8479-464b-a26` | `gcloud config list` confirmed it. [Project dashboard](https://console.cloud.google.com/home/dashboard?project=project-906be6f7-8479-464b-a26) |
| `billingEnabled: true` | `gcloud billing projects describe project-906be6f7-8479-464b-a26` confirmed the billing link. [Billing API field](https://docs.cloud.google.com/billing/docs/reference/rest/v1/projects/getBillingInfo) |
| Free Trial, $298.55 remaining, 19 days left | Owner's November 28 console check. Recheck the exact expiry and balance before use. [Billing credits](https://console.cloud.google.com/billing/credits?project=project-906be6f7-8479-464b-a26) · [Free Trial terms](https://docs.cloud.google.com/free/docs/free-cloud-features) |
| CLI and Terraform installed, ADC configured | CLI commands and Terraform v1.17.2 ran. The owner supplied the ADC status. Local validation did not use ADC. [ADC documentation](https://docs.cloud.google.com/docs/authentication/application-default-credentials) |

## Quota and APIs

`gcloud compute regions describe us-central1` returned status `UP` and zones `us-central1-a`, `us-central1-b`, `us-central1-c` and `us-central1-f`. These are the exact regional quota metrics relevant to the design. [Regions API](https://docs.cloud.google.com/compute/docs/reference/rest/v1/regions/get) · [Project quota console](https://console.cloud.google.com/iam-admin/quotas?project=project-906be6f7-8479-464b-a26)

| Metric | Used | Limit | Configuration |
| --- | ---: | ---: | --- |
| `CPUS` | 0 | 200 | Google documents a shared CPU quota for E2 and N1. |
| `E2_CPUS` | 0 | 24 | Reported separately by this project. The steady-state peak of 10 vCPUs is within both observed limits. |
| `IN_USE_ADDRESSES` | 0 | 8 | Up to three ephemeral VM IPs in steady state. |

The peak is 2 for the system node plus 2 × 4 for worker nodes. GKE upgrades may temporarily add a node, and regional limits do not establish global quota or availability in `us-central1-a`. [Compute quota reference](https://docs.cloud.google.com/compute/resource-usage) · [E2 machine sizes](https://cloud.google.com/products/compute/pricing/general-purpose) · [Node upgrades](https://docs.cloud.google.com/kubernetes-engine/docs/concepts/node-pool-upgrade-strategies)

`gcloud services list --enabled --project=project-906be6f7-8479-464b-a26` returned 40 services after the owner enabled GKE. The list includes `container.googleapis.com`, `compute.googleapis.com`, and `artifactregistry.googleapis.com`. `cloudresourcemanager.googleapis.com` remained absent from the list. The plan succeeded, and provisioning must still exercise the project IAM call that grants the node service account its role. [Service Usage list](https://docs.cloud.google.com/sdk/gcloud/reference/services/list) · [Project IAM API](https://docs.cloud.google.com/resource-manager/reference/rest/v3/projects/getIamPolicy)

<details>
<summary>Full enabled service list after GKE enablement</summary>

```text
analyticshub.googleapis.com
artifactregistry.googleapis.com
autoscaling.googleapis.com
backupdr.googleapis.com
bigquery.googleapis.com
bigqueryconnection.googleapis.com
bigquerydatapolicy.googleapis.com
bigquerydatatransfer.googleapis.com
bigquerymigration.googleapis.com
bigqueryreservation.googleapis.com
bigquerystorage.googleapis.com
cloudapis.googleapis.com
cloudbuild.googleapis.com
cloudtrace.googleapis.com
compute.googleapis.com
container.googleapis.com
containerfilesystem.googleapis.com
containerregistry.googleapis.com
dataform.googleapis.com
dataplex.googleapis.com
datastore.googleapis.com
dns.googleapis.com
file.googleapis.com
gkebackup.googleapis.com
iam.googleapis.com
iamcredentials.googleapis.com
logging.googleapis.com
monitoring.googleapis.com
networkconnectivity.googleapis.com
oslogin.googleapis.com
pubsub.googleapis.com
run.googleapis.com
servicemanagement.googleapis.com
servicenetworking.googleapis.com
serviceusage.googleapis.com
sql-component.googleapis.com
storage-api.googleapis.com
storage-component.googleapis.com
storage.googleapis.com
telemetry.googleapis.com
```

</details>

## Configuration and references

- The pinned Google provider is v8.12.0. The cluster uses one zone, `us-central1-a`, and separately managed pools. `initial_node_count = 0` sets worker startup capacity, while the pool manages autoscaling within `min_node_count = 0` and `max_node_count = 2`. The Terraform taint enum is `NO_SCHEDULE` and the pod effect is `NoSchedule`. The system pool stays at one node. [Provider release](https://github.com/hashicorp/terraform-provider-google/releases/tag/v8.12.0) · [Cluster schema](https://raw.githubusercontent.com/hashicorp/terraform-provider-google/v8.12.0/website/docs/r/container_cluster.html.markdown) · [Node pool schema](https://raw.githubusercontent.com/hashicorp/terraform-provider-google/v8.12.0/website/docs/r/container_node_pool.html.markdown) · [GKE autoscaling](https://docs.cloud.google.com/kubernetes-engine/docs/concepts/cluster-autoscaler)
- A dedicated VPC and regional subnet hold the Pod and Service ranges. Nodes use a dedicated service account with the standard GKE node role and repository-scoped Artifact Registry read access. Node egress uses ephemeral external IPs for Docker Hub and the baseline Ollama model pull. Services are internal and accessed by port-forward. [GKE service accounts](https://docs.cloud.google.com/kubernetes-engine/docs/how-to/service-accounts) · [Artifact Registry access](https://docs.cloud.google.com/artifact-registry/docs/integrate-gke) · [Artifact repository schema](https://raw.githubusercontent.com/hashicorp/terraform-provider-google/v8.12.0/website/docs/r/artifact_registry_repository.html.markdown) · [VPC-native clusters](https://docs.cloud.google.com/kubernetes-engine/docs/concepts/alias-ips)
- The GKE overlay patches main's `deploy/base`. Redis uses AOF on a 10 GiB `standard-rwo` claim. Ollama is a native sidecar that stays alive while the worker drains. Ollama readiness probes `/`. The worker's `GET /drain` is invoked via its lifecycle hook, and pod termination grace is 360 seconds. [Redis disk class](https://docs.cloud.google.com/kubernetes-engine/docs/how-to/persistent-volumes/gce-pd-csi-driver) · [Sidecar lifecycle](https://kubernetes.io/docs/concepts/workloads/pods/sidecar-containers/#sidecar-containers-and-pod-lifecycle) · [Worker HTTP route](../crates/worker/src/main.rs#L38) · [Qwen model tag](https://ollama.com/library/qwen2.5/tags)
- The runbook reads its pins from main: KEDA 2.18.3 (`deploy/keda.version`) and kube-prometheus-stack 94.2.1 (`observability/chart.version`). Redis Streams `lagCount` on Redis 7 supports activation from zero, with `activationLagCount = 0` to activate on positive lag. Pending work can remain after undelivered lag falls to zero. The smaller-image experiment keeps image streaming disabled. That option requires `containerfilesystem.googleapis.com`, which is now enabled. [KEDA chart](https://github.com/kedacore/charts/blob/v2.18.3/keda/Chart.yaml) · [Redis Streams scaler](https://keda.sh/docs/2.18/scalers/redis-streams/) · [KEDA pause](https://keda.sh/docs/2.18/concepts/scaling-deployments/#pausing-autoscaling) · [Prometheus chart](https://github.com/prometheus-community/helm-charts/blob/kube-prometheus-stack-94.2.1/charts/kube-prometheus-stack/Chart.yaml) · [Image streaming requirements](https://docs.cloud.google.com/kubernetes-engine/docs/how-to/image-streaming)

## Open questions before provisioning

- Does the Free Trial console still show sufficient unexpired credit, and is the billing account's monthly zonal-cluster free allowance available? Destroy by December 15, 2026, or earlier if the trial closes sooner. [Billing credits](https://console.cloud.google.com/billing/credits?project=project-906be6f7-8479-464b-a26) · [GKE pricing](https://cloud.google.com/kubernetes-engine/pricing)
- Will project IAM, the global CPU quota, and E2 availability in `us-central1-a` allow provisioning? The successful plan leaves those apply-time checks open. [Quotas](https://console.cloud.google.com/iam-admin/quotas?project=project-906be6f7-8479-464b-a26) · [Terraform plan](https://developer.hashicorp.com/terraform/cli/commands/plan)
- Confirm the selected Regular channel supports native sidecars, then confirm scheduling and scale-down in the smoke test. [GKE release channels](https://docs.cloud.google.com/kubernetes-engine/docs/concepts/release-channels)
- Confirm the actual image transfer sizes, autoscaler delays and E3 recovery with the runbook. Main's `measure_cold_start.py` runs on GKE for smoke, E1 and E2a. Its `chaos.py`, `load_test.py` burst mode and `smoke.py` are bound to kind, so the runbook uses shell commands for E3 and E5 and feeds `analyze.py` for E5. [Runbook](../tools/gke_run.md) · [Experiment tooling status](../PROGRESS.md)

## Local verification

- Helm `v4.3.2+g8346aaa` runs from PATH. The GKE auth plugin reports `Kubernetes v37.0.0-22-gb501ae55e` from `/opt/homebrew/share/google-cloud-sdk/bin`. The runbook adds that directory to PATH when needed. [Helm](https://helm.sh/docs/helm/helm_version/) · [GKE kubectl access](https://docs.cloud.google.com/kubernetes-engine/docs/how-to/cluster-access-for-kubectl)
- Terraform format, provider initialization and validation completed. Validation emitted one documented bootstrap-pool deprecation warning. [Terraform validate](https://developer.hashicorp.com/terraform/cli/commands/validate)
- `kubectl kustomize deploy/overlays/gke` renders. The render has two Redis Streams triggers (lag and pending entries), the `pool=workers` node selector, the `workload=llm` toleration, the Ollama sidecar, grace 360 s, the worker `preStop` drain and a `standard-rwo` Redis claim, and no simulator. [Overlay](../deploy/overlays/gke/kustomization.yaml) · [Runbook](../tools/gke_run.md)
- After rebasing onto main, `make test` exited 0 with 86 Python tests passed and 36 Rust tests passed, 0 failed. `sfk-test` exited 0 with the same Rust suites. The plan was regenerated with the OPTIMIZE_UTILIZATION autoscaling profile and still shows 9 to add, 0 to change, 0 to destroy. [Plan text](gke_plan.txt)
