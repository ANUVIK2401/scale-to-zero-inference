#!/usr/bin/env bash

APPTAINER_MODULE=apptainer/1.5.5
VLLM_URI=docker://vllm/vllm-openai@sha256:df2607b26bdda2875de4832f4d08da0055b4b6e3570347f3a849bcc652771dd6
REDIS_URI=docker://redis@sha256:4912adf5f3be2530b117c7d7729330e457da2f5cfb1d99d38743141735ca1e9d
MODEL_ID=Qwen/Qwen3-8B-AWQ
MODEL_REV=4da05a8edb55c6046cce958586c33b61da07bb79
PROJECT_ROOT=${CARC_PROJECT_ROOT:-/project2/xiangren_1987/athota/s2z-carc-w3}
SCRATCH_ROOT=${CARC_SCRATCH_ROOT:-/scratch1/athota/s2z-carc-w3}
VLLM_SIF=$SCRATCH_ROOT/images/vllm-v0.10.2.sif
REDIS_SIF=$SCRATCH_ROOT/images/redis-7.4.6-alpine.sif
MODEL_DIR=Qwen3-8B-AWQ-$MODEL_REV

fail() {
    printf '%s\n' "$*" >&2
    exit 1
}

print_cmd() {
    local rendered
    printf -v rendered '%q ' "$@"
    printf '%s\n' "${rendered% }"
}

load_apptainer() {
    type module >/dev/null 2>&1 || fail "Lmod unavailable. Start a login shell."
    module load "$APPTAINER_MODULE" || fail "Cannot load $APPTAINER_MODULE"
    command -v apptainer >/dev/null || fail "Apptainer missing after module load"
}

if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
    [[ ${1:-} == --dry-run ]] || fail "Source this file or use --dry-run"
    print_cmd module load "$APPTAINER_MODULE"
    printf 'vLLM %s -> %s\nRedis %s -> %s\nModel %s@%s (%s)\nProject %s\nScratch %s\n' \
        "$VLLM_URI" "$VLLM_SIF" "$REDIS_URI" "$REDIS_SIF" "$MODEL_ID" "$MODEL_REV" "$MODEL_DIR" "$PROJECT_ROOT" "$SCRATCH_ROOT"
fi
