# Owner checks and Cloud Run commands

## G2 / T0.10: CARC login check (needs USC VPN + Duo)

```bash
ssh <usc_netid>@discovery.usc.edu
noderes -c -g      # GPU nodes and types
noderes -f -g      # free GPUs right now
module avail apptainer
```

Paste back: the GPU types listed (for example V100, A40, A100, L40S) and the apptainer module name. They go in PROGRESS.md Decisions.

## G1 / T0.11: Google Cloud trial check

Console: Billing > Overview / Credits. Do not click Upgrade.

Paste back: remaining credit, expiry date, and confirm the account still says "Free trial". They go in the PROGRESS.md Trial credit log.

## G3-adjacent / T0.8: let gh push workflow files (one time)

The public repo `ANUVIK2401/scale-to-zero-inference` exists, but the push was rejected:
"refusing to allow an OAuth App to create or update workflow `.github/workflows/ci.yml` without `workflow` scope".

```bash
gh auth refresh -h github.com -s workflow    # opens a browser; approve
cd ~/Documents/Projects/scale-to-zero-inference && git push -u origin main
```

Check the CI result for T0.9 after the push.

## G1 / Cloud Run GPU resources

The benchmark used project `project-906be6f7-8479-464b-a26` and region `europe-west1`. See the [Cloud Run results](docs/results.md#cloud-run-gpu-method) for the measurements and teardown record.

### Teardown (run when the Cloud Run GPU work is finished)

```bash
P=project-906be6f7-8479-464b-a26
for SERVICE in s2z-vllm s2z-vllm-b s2z-vllm-c; do
  gcloud run services delete "$SERVICE" --region=europe-west1 --project="$P" --quiet
done
gcloud storage rm --recursive --all-versions "gs://s2z-weights-${P: -12}" --project="$P"
gcloud artifacts repositories delete s2z-cloudrun --location=europe-west1 --project="$P" --quiet
for REGION in europe-west1 us-central1; do
  gcloud run services list --region="$REGION" --project="$P"
  gcloud artifacts repositories list --location="$REGION" --project="$P"
done
gcloud storage buckets list --project="$P"
```

### Setup for a new E2a or E2b run

```bash
P=project-906be6f7-8479-464b-a26; B=s2z-weights-${P: -12}
gcloud storage buckets create gs://$B --location=europe-west1 --uniform-bucket-level-access --project=$P
gcloud artifacts repositories create s2z-cloudrun --repository-format=docker --location=europe-west1 --project=$P
```

The Cloud Build recipes are `deploy/cloudrun/gcs.cloudbuild.yaml` and `deploy/cloudrun/baked.cloudbuild.yaml`. If submitting local build context, point `--gcs-source-staging-dir` at an `s2z-*` bucket. Measure the variants with `tools/cloudrun_bench.py cold --experiment e2a --variant gcs` and `tools/cloudrun_bench.py cold --experiment e2b --variant baked`. Run each command again with `--eager` for that mode.
