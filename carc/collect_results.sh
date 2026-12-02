#!/usr/bin/env bash
set -euo pipefail

script_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
# shellcheck source=carc/config.sh
source "$script_dir/config.sh"

fetch_results() {
    local command
    printf -v command 'bash -s -- %q %q %q' "$SCRATCH_ROOT" "$model_job" "$e2e_job"
    ssh -o BatchMode=yes -o ConnectTimeout=15 carc-xfer "$command" <<'REMOTE'
set -euo pipefail
cd -- "$1"
model_job=$2
e2e_job=$3
logs=("slurm/s2z-model-load-$model_job.out" "slurm/s2z-vllm-e2e-$e2e_job.out")
for log in "${logs[@]}"; do
    if [[ ! -f $log ]]; then
        printf 'Missing Slurm output: %s/%s\n' "$PWD" "$log" >&2
        exit 1
    fi
done
paths=("${logs[@]}")
for path in "results/carc/e1c/$model_job" "results/carc/e2c/$model_job" "results/carc/e5/$e2e_job"; do
    if [[ -d $path ]]; then
        paths+=("$path")
    fi
done
tar -cf - -- "${paths[@]}"
REMOTE
}

publish_results() {
    local index relative source dest parent log
    for index in "${!runs[@]}"; do
        relative=${runs[index]}
        log=${logs[index]}
        source=$stage/results/carc/$relative
        dest=$output/$relative
        mkdir -p "$source"
        cp -p "$stage/slurm/$log" "$source/slurm.out"
        if [[ -e $dest || -L $dest ]]; then
            if [[ ! -d $dest || -L $dest ]] || ! diff -qr "$source" "$dest"; then
                fail "Existing result differs: $dest"
            fi
        fi
    done
    for relative in "${runs[@]}"; do
        source=$stage/results/carc/$relative
        dest=$output/$relative
        parent=${dest%/*}
        mkdir -p "$parent"
        mv -n "$source" "$parent/"
        if [[ -d $source ]]; then
            if [[ ! -d $dest || -L $dest ]] || ! diff -qr "$source" "$dest"; then
                fail "Existing result differs: $dest"
            fi
        fi
        printf 'Collected %s\n' "$dest"
    done
}

dry_run=false
if [[ ${1:-} == --dry-run ]]; then
    dry_run=true
    shift
fi
[[ $# == 2 ]] || fail "Usage: $0 [--dry-run] MODEL_LOAD_JOB_ID VLLM_E2E_JOB_ID"
model_job=$1
e2e_job=$2
[[ $model_job =~ ^[1-9][0-9]*$ && $e2e_job =~ ^[1-9][0-9]*$ && $model_job != "$e2e_job" ]] ||
    fail 'Provide two distinct positive numeric Slurm job IDs'

output=$(cd "$script_dir/.." && pwd -P)/results/carc
runs=("e1c/$model_job" "e2c/$model_job" "e5/$e2e_job")
logs=("s2z-model-load-$model_job.out" "s2z-model-load-$model_job.out" "s2z-vllm-e2e-$e2e_job.out")
if $dry_run; then
    for index in "${!runs[@]}"; do
        printf 'carc-xfer:%s/results/carc/%s -> %s/%s/\n' "$SCRATCH_ROOT" "${runs[index]}" "$output" "${runs[index]}"
        printf 'carc-xfer:%s/slurm/%s -> %s/%s/slurm.out\n' "$SCRATCH_ROOT" "${logs[index]}" "$output" "${runs[index]}"
    done
    exit
fi

umask 077
mkdir -p "$script_dir/.w3-tools"
stage=$(mktemp -d "$script_dir/.w3-tools/collect.XXXXXXXX")
trap 'find "$stage" -depth -delete' EXIT
fetch_results > "$stage/transfer.tar"
tar -xf "$stage/transfer.tar" -C "$stage"
publish_results
