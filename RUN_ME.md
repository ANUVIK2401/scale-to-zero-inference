# RUN_ME: actions only the owner can do

Claude prepares; you run. Paste results back (or edit PROGRESS.md) and say "continue".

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

Then say "continue"; Claude checks CI (T0.9).

## G1 / Cloud Run GPU: owner-only create and delete commands

The repo's `.claude/settings.json` denies `gcloud * create *` and `gcloud * delete *`, so these run by hand.
Project `project-906be6f7-8479-464b-a26`, region `europe-west1`.

### Teardown (run when the Cloud Run GPU work is finished)

```bash
P=project-906be6f7-8479-464b-a26
gcloud run services delete s2z-vllm --region=europe-west1 --project=$P --quiet
# Only if E2a/E2b below were run:
gcloud storage rm -r gs://s2z-weights-${P: -12} --project=$P
gcloud artifacts repositories delete s2z-cloudrun --location=europe-west1 --project=$P --quiet
# Proof: only cloud-run-source-deploy (us-central1) may remain.
gcloud run services list --project=$P
gcloud storage buckets list --project=$P --format="value(name)"
gcloud artifacts repositories list --project=$P
```

Until then the service is left at manual scaling 0 (`--scaling=0`), which runs no instances and bills no GPU time.

### Optional: enable E2a (weights on a Cloud Storage volume) and E2b (weights baked into the image)

```bash
P=project-906be6f7-8479-464b-a26; B=s2z-weights-${P: -12}
gcloud storage buckets create gs://$B --location=europe-west1 --uniform-bucket-level-access --project=$P
gcloud artifacts repositories create s2z-cloudrun --repository-format=docker --location=europe-west1 --project=$P
```

Then Claude can run `deploy/cloudrun/gcs.cloudbuild.yaml` and `deploy/cloudrun/baked.cloudbuild.yaml` and
`tools/cloudrun_bench.py cold --experiment e2a --variant gcs` / `--experiment e2b --variant baked`.
