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
