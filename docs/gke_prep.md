# W2 GKE prep

Checked November 28, 2026, Pacific time, in `s2z-gke` on `prep/gke`. Today's Google Cloud commands were limited to the read-only checks below. Terraform initialized its provider and validated locally. [Plan status and validation record](gke_plan.txt)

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

`gcloud services list --enabled --project=project-906be6f7-8479-464b-a26` returned 33 services. `compute.googleapis.com` and `artifactregistry.googleapis.com` were enabled. `container.googleapis.com` was absent. `containerregistry.googleapis.com` is a separate service. The owner enables the GKE API tomorrow. The Resource Manager API was also absent and is used by Terraform to grant the GKE node service account its project role. [Service Usage list](https://docs.cloud.google.com/sdk/gcloud/reference/services/list) · [Enable syntax](https://docs.cloud.google.com/sdk/gcloud/reference/services/enable) · [Project IAM API](https://docs.cloud.google.com/resource-manager/reference/rest/v3/projects/getIamPolicy)

```bash
gcloud services enable container.googleapis.com --project=project-906be6f7-8479-464b-a26
gcloud services enable cloudresourcemanager.googleapis.com --project=project-906be6f7-8479-464b-a26
```

<details>
<summary>Full enabled service list</summary>

```text
analyticshub.googleapis.com
artifactregistry.googleapis.com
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
containerregistry.googleapis.com
dataform.googleapis.com
dataplex.googleapis.com
datastore.googleapis.com
iam.googleapis.com
iamcredentials.googleapis.com
logging.googleapis.com
monitoring.googleapis.com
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
- The standalone GKE overlay composes the app while `deploy/base` is empty. Redis uses AOF on a 10 GiB `standard-rwo` claim. Ollama is a native sidecar that stays alive while the worker drains. Ollama readiness probes `/`. The worker's `GET /drain` is invoked via its lifecycle hook, and pod termination grace is 360 seconds. [Redis disk class](https://docs.cloud.google.com/kubernetes-engine/docs/how-to/persistent-volumes/gce-pd-csi-driver) · [Sidecar lifecycle](https://kubernetes.io/docs/concepts/workloads/pods/sidecar-containers/#sidecar-containers-and-pod-lifecycle) · [Worker HTTP route](../crates/worker/src/main.rs#L38) · [Qwen model tag](https://ollama.com/library/qwen2.5/tags)
- The runbook pins KEDA 2.18.3 and kube-prometheus-stack 80.13.3. Redis Streams `lagCount` on Redis 7 supports activation from zero, with `activationLagCount = 0` to activate on positive lag. Pending work can remain after undelivered lag falls to zero. The smaller-image experiment keeps image streaming disabled. That option requires `containerfilesystem.googleapis.com`, which was absent from the checked list. [KEDA chart](https://github.com/kedacore/charts/blob/v2.18.3/keda/Chart.yaml) · [Redis Streams scaler](https://keda.sh/docs/2.18/scalers/redis-streams/) · [KEDA pause](https://keda.sh/docs/2.18/concepts/scaling-deployments/#pausing-autoscaling) · [Prometheus chart](https://github.com/prometheus-community/helm-charts/blob/kube-prometheus-stack-80.13.3/charts/kube-prometheus-stack/Chart.yaml) · [Image streaming requirements](https://docs.cloud.google.com/kubernetes-engine/docs/how-to/image-streaming)

## Open questions before provisioning

- Does the Free Trial console still show sufficient unexpired credit, and is the billing account's monthly zonal-cluster free allowance available? Destroy by December 15, 2026, or earlier if the trial closes sooner. [Billing credits](https://console.cloud.google.com/billing/credits?project=project-906be6f7-8479-464b-a26) · [GKE pricing](https://cloud.google.com/kubernetes-engine/pricing)
- Will GKE API enablement, project IAM, the global CPU quota, and E2 availability in `us-central1-a` allow the planned capacity? Terraform validation checks configuration, while the owner plan and cluster creation will exercise credentials and eventually API constraints. [Quotas](https://console.cloud.google.com/iam-admin/quotas?project=project-906be6f7-8479-464b-a26) · [Terraform plan](https://developer.hashicorp.com/terraform/cli/commands/plan)
- Can the owner shell resolve `helm` and `gke-gcloud-auth-plugin`? Both were absent from the prep shell's PATH. Confirm the selected Regular channel supports native sidecars, then confirm scheduling and scale-down in the smoke test. [GKE kubectl access](https://docs.cloud.google.com/kubernetes-engine/docs/how-to/cluster-access-for-kubectl) · [Helm installation](https://helm.sh/docs/intro/install/) · [GKE release channels](https://docs.cloud.google.com/kubernetes-engine/docs/concepts/release-channels)
- Confirm the actual image transfer sizes, autoscaler delays and E3 recovery with the runbook. The four repo experiment scripts are still stubs on this branch. The runbook includes shell commands to collect evidence independently. [Runbook](../tools/gke_run.md) · [Experiment tooling status](../PROGRESS.md)

## Local verification

- Terraform format, provider initialization and validation completed. Validation emitted one documented bootstrap-pool deprecation warning. [Validation record](gke_plan.txt) · [Terraform validate](https://developer.hashicorp.com/terraform/cli/commands/validate)
- Kustomize rendered the manifests. Local checks exercised worker placement and termination settings, and mocked the Ollama startup, gateway outcome collection and partial-deployment teardown paths. [Overlay](../deploy/overlays/gke/kustomization.yaml) · [Runbook](../tools/gke_run.md)
- `sfk-test` passed 34 Rust tests with a command-scoped SDK override and an isolated Redis 7 container. The original SDK path in `.cargo/config.toml` was unavailable on this machine. [Test configuration](../.cargo/config.toml)
