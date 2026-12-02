#!/bin/bash -l
#SBATCH --job-name=s2z-model-load
#SBATCH --account=xiangren_1987
#SBATCH --partition=gpu
#SBATCH --gres=gpu:a100:1
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=8
#SBATCH --mem=32G
#SBATCH --time=01:00:00
#SBATCH --signal=B:TERM@30
set -euo pipefail

script_dir=${CARC_SCRIPT_DIR:-${SLURM_SUBMIT_DIR:+$SLURM_SUBMIT_DIR/carc}}
script_dir=${script_dir:-$(dirname "${BASH_SOURCE[0]}")}
# shellcheck source=carc/job_common.sh
source "$script_dir/job_common.sh"

job_id=${SLURM_JOB_ID:-JOBID}
e1=$SCRATCH_ROOT/results/carc/e1c/$job_id
e2=$SCRATCH_ROOT/results/carc/e2c/$job_id
project_model=$PROJECT_ROOT/models/$MODEL_DIR
scratch_model=$SCRATCH_ROOT/models/$MODEL_DIR

if [[ ${1:-} == --dry-run && $# == 1 ]]; then
    JOB_TMP=/tmp/s2z-carc-JOBID.XXXXXXXX
    print_cmd module load "$APPTAINER_MODULE"
    print_cmd mkdir -p "$e1" "$e2" "$JOB_TMP/model"
    print_cmd cp -R "$scratch_model/." "$JOB_TMP/model/"
    printf 'Measure copy wall time, then run three fresh processes per tier.\n'
    for model in "$project_model" "$scratch_model" "$JOB_TMP/model"; do
        vllm_command "$model" PORT "$JOB_TMP/cache"
        print_cmd python3 "$script_dir/measure_start.py" --port PORT --model "$MODEL_ID" --log vllm.log -- "${VLLM_CMD[@]}"
    done
    printf 'Write %s/timings.csv and %s/{copy.csv,timings.csv}\n' "$e1" "$e2"
    exit
fi
[[ $# == 0 ]] || fail "Usage: $0 [--dry-run]"
[[ -s $project_model/SHA256SUMS ]] || fail "Missing model at $project_model"
[[ -s $scratch_model/SHA256SUMS ]] || fail "Missing model at $scratch_model"

begin_job "$e1"
mkdir -p "$e2" "$JOB_TMP/model"
cp "$e1/run.txt" "$e1/gpu.csv" "$e2/"
python3 - "$scratch_model" "$JOB_TMP/model" > "$e2/copy.csv" <<'PY'
import csv
import shutil
import sys
import time

source, destination = sys.argv[1:]
started = time.monotonic()
shutil.copytree(source, destination, dirs_exist_ok=True)
writer = csv.writer(sys.stdout)
writer.writerow(("source", "destination", "copy_seconds"))
writer.writerow((source, destination, f"{time.monotonic() - started:.6f}"))
PY

printf 'tier,trial,health_seconds,first_token_seconds,health_to_token_seconds,status\n' \
    | tee "$e1/timings.csv" > "$e2/timings.csv"
port=$(pick_ports 1)
failures=0
for trial in 1 2 3; do
    for tier in project scratch1 node_local; do
        case $tier in
            project) model=$project_model ;;
            scratch1) model=$scratch_model ;;
            node_local) model=$JOB_TMP/model ;;
        esac
        vllm_command "$model" "$port" "$JOB_TMP/cache-$tier-$trial"
        if timing=$(python3 "$script_dir/measure_start.py" --port "$port" \
            --model "$MODEL_ID" --log "$e1/$tier-$trial.log" -- "${VLLM_CMD[@]}"); then
            printf '%s,%s,%s,ok\n' "$tier" "$trial" "$timing" \
                | tee -a "$e1/timings.csv" >> "$e2/timings.csv"
        else
            timing=${timing:-,}
            printf '%s,%s,%s,,failed\n' "$tier" "$trial" "$timing" \
                | tee -a "$e1/timings.csv" >> "$e2/timings.csv"
            failures=$((failures + 1))
        fi
    done
done
[[ $failures == 0 ]] || fail "$failures failed cold starts. See $e1"
