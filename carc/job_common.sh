#!/usr/bin/env bash

# shellcheck source=carc/config.sh
source "$(dirname "${BASH_SOURCE[0]}")/config.sh"

begin_job() {
    local out=$1
    [[ -n ${SLURM_JOB_ID:-} && -n ${SLURM_JOB_GPUS:-} ]] || fail 'Submit with sbatch and one GPU'
    [[ $SLURM_JOB_GPUS != *,* ]] || fail "Expected one Slurm GPU, got $SLURM_JOB_GPUS"
    [[ -s $VLLM_SIF ]] || fail "Missing staged image: $VLLM_SIF"
    load_apptainer
    command -v python3 >/dev/null || fail 'Missing python3'
    command -v nvidia-smi >/dev/null || fail 'Missing nvidia-smi'
    [[ -n ${CUDA_VISIBLE_DEVICES:-} ]] || fail 'Slurm did not set CUDA_VISIBLE_DEVICES'
    GPU_UUID=$(nvidia-smi -i "$SLURM_JOB_GPUS" --query-gpu=uuid --format=csv,noheader)
    export NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost
    [[ $GPU_UUID == GPU-* && $GPU_UUID != *$'\n'* ]] || fail "Could not identify the assigned GPU: $GPU_UUID"
    mkdir -p "$out"
    stat -f -c "%T" /tmp > "$out/tmp_filesystem.txt"
    nvidia-smi -i "$GPU_UUID" --query-gpu=name,uuid,driver_version,memory.total --format=csv > "$out/gpu.csv"
    {
        printf 'job_id=%s\nnode=%s\nimage=%s\nmodel=%s@%s\ncuda_visible_devices=%s\n' \
            "$SLURM_JOB_ID" "$(hostname)" "$VLLM_URI" "$MODEL_ID" "$MODEL_REV" "$CUDA_VISIBLE_DEVICES"
        apptainer --version
    } > "$out/run.txt"
    JOB_TMP=$(mktemp -d "/tmp/s2z-carc-$SLURM_JOB_ID.XXXXXXXX")
    trap 'cleanup_job' EXIT
    trap 'exit 143' TERM
    trap 'exit 130' INT
}

cleanup_job() {
    find "$JOB_TMP" -depth -delete
}

# Hold all sockets until the ports have been allocated.
pick_ports() {
    python3 - "$1" <<'PY'
import contextlib
import socket
import sys

with contextlib.ExitStack() as stack:
    sockets = [stack.enter_context(socket.socket()) for _ in range(int(sys.argv[1]))]
    for listener in sockets:
        listener.bind(("127.0.0.1", 0))
    print(*(listener.getsockname()[1] for listener in sockets))
PY
}

vllm_command() {
    local model=$1 port=$2 cache=$3
    VLLM_CMD=(
        apptainer run --nv --cleanenv --no-mount home
        --bind "$model:$model:ro,$JOB_TMP:$JOB_TMP"
        --env "CUDA_VISIBLE_DEVICES=${CUDA_VISIBLE_DEVICES:-slurm-gpu}"
        --env "HF_HUB_OFFLINE=1,TRANSFORMERS_OFFLINE=1,VLLM_NO_USAGE_STATS=1"
        --env "HF_HOME=$cache/hf,VLLM_CACHE_ROOT=$cache/vllm,XDG_CACHE_HOME=$cache"
        "$VLLM_SIF" --model "$model" --served-model-name "$MODEL_ID"
        --host 127.0.0.1 --port "$port" --max-model-len 2048 --enforce-eager
        --max-num-seqs 16 --gpu-memory-utilization 0.82 --dtype half --disable-log-requests
    )
}

if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
    [[ ${1:-} == --dry-run ]] || fail "Source this file or use --dry-run"
    JOB_TMP=/tmp/s2z-carc-JOBID.XXXXXXXX
    print_cmd module load "$APPTAINER_MODULE"
    print_cmd nvidia-smi -i SLURM_JOB_GPUS --query-gpu=uuid --format=csv,noheader
    vllm_command "$PROJECT_ROOT/models/$MODEL_DIR" PORT "$JOB_TMP/cache"
    print_cmd "${VLLM_CMD[@]}"
fi
