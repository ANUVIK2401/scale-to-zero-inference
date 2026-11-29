#!/usr/bin/env bash
# Run on hpc-transfer1 in a login shell.
set -euo pipefail

# shellcheck source=carc/config.sh
source "$(dirname "${BASH_SOURCE[0]}")/config.sh"

MODEL_FILES=(
    config.json generation_config.json merges.txt tokenizer.json tokenizer_config.json vocab.json
    model.safetensors.index.json model-00001-of-00002.safetensors model-00002-of-00002.safetensors
)

fetch_image() {
    local dest=$1 uri=$2
    if $dry_run; then
        print_cmd apptainer pull "$dest" "$uri"
    elif [[ ! -s $dest ]]; then
        apptainer pull --force "$dest.partial" "$uri"
        mv "$dest.partial" "$dest"
    fi
}

stage_weights() {
    local file base dest
    base=https://huggingface.co/$MODEL_ID/resolve/$MODEL_REV
    dest=$PROJECT_ROOT/models/$MODEL_DIR
    if $dry_run; then
        print_cmd curl --fail --location "$base/{model-file}"
        print_cmd sha256sum "${MODEL_FILES[@]}"
        print_cmd cp "$dest/{model-file}" "$SCRATCH_ROOT/models/$MODEL_DIR/"
        print_cmd sha256sum --check SHA256SUMS
        return
    fi

    mkdir -p "$dest" "$SCRATCH_ROOT/models/$MODEL_DIR"
    if [[ ! -s $dest/SHA256SUMS ]]; then
        for file in "${MODEL_FILES[@]}"; do
            [[ ! -s $dest/$file ]] || continue
            printf 'Downloading %s\n' "$file"
            curl --fail --location --retry 3 --retry-delay 2 --connect-timeout 20 \
                --max-time 1800 --silent --show-error "$base/$file" -o "$dest/$file.partial"
            [[ -s $dest/$file.partial ]] || fail "Empty Hugging Face response for $file"
            mv "$dest/$file.partial" "$dest/$file"
        done
        (cd "$dest" && sha256sum "${MODEL_FILES[@]}" > SHA256SUMS.partial && mv SHA256SUMS.partial SHA256SUMS)
    else
        (cd "$dest" && sha256sum --check SHA256SUMS)
    fi
    for file in "${MODEL_FILES[@]}" SHA256SUMS; do
        cp "$dest/$file" "$SCRATCH_ROOT/models/$MODEL_DIR/$file.partial"
        mv "$SCRATCH_ROOT/models/$MODEL_DIR/$file.partial" "$SCRATCH_ROOT/models/$MODEL_DIR/$file"
    done
    (cd "$SCRATCH_ROOT/models/$MODEL_DIR" && sha256sum --check SHA256SUMS)
}

dry_run=false
case ${1:-} in
    --dry-run) dry_run=true ;;
    '') ;;
    *) fail "Usage: $0 [--dry-run]" ;;
esac
[[ $# -le 1 ]] || fail "Usage: $0 [--dry-run]"

if $dry_run; then
    print_cmd module load "$APPTAINER_MODULE"
    print_cmd mkdir -p "$SCRATCH_ROOT/images" "$PROJECT_ROOT/models/$MODEL_DIR" "$SCRATCH_ROOT/models/$MODEL_DIR"
    print_cmd env "APPTAINER_CACHEDIR=$SCRATCH_ROOT/apptainer-cache" "APPTAINER_TMPDIR=$SCRATCH_ROOT/apptainer-tmp"
    fetch_image "$VLLM_SIF" "$VLLM_URI"
    fetch_image "$REDIS_SIF" "$REDIS_URI"
    stage_weights
    exit
fi

[[ $(hostname -s) == hpc-transfer1 ]] || fail 'Run setup on hpc-transfer1'
[[ $PROJECT_ROOT == /project2/* || $PROJECT_ROOT == /project/* ]] || fail 'Project root must be on project storage'
[[ $SCRATCH_ROOT == /scratch1/* ]] || fail 'Scratch root must be on /scratch1'
umask 077
export APPTAINER_CACHEDIR=$SCRATCH_ROOT/apptainer-cache
export APPTAINER_TMPDIR=$SCRATCH_ROOT/apptainer-tmp
export TMPDIR=$APPTAINER_TMPDIR
mkdir -p "$SCRATCH_ROOT/images" "$APPTAINER_CACHEDIR" "$APPTAINER_TMPDIR"
load_apptainer

stage_weights &
weights_pid=$!
trap 'kill "$weights_pid" 2>/dev/null || true' EXIT
fetch_image "$VLLM_SIF" "$VLLM_URI"
fetch_image "$REDIS_SIF" "$REDIS_URI"
wait "$weights_pid"
trap - EXIT
printf 'Staged %s and %s\n' "$VLLM_SIF" "$REDIS_SIF"
