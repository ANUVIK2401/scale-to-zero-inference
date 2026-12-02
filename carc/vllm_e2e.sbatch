#!/bin/bash -l
#SBATCH --job-name=s2z-vllm-e2e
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
out=$SCRATCH_ROOT/results/carc/e5/$job_id
model=$SCRATCH_ROOT/models/$MODEL_DIR
bin=$SCRATCH_ROOT/bin
pids=()
sampler=

stack_commands() {
    local redis_url=redis://127.0.0.1:$redis_port
    backend=http://127.0.0.1:$vllm_port
    gateway=http://127.0.0.1:$gateway_port
    worker=http://127.0.0.1:$worker_port
    redis_cmd=(apptainer exec --cleanenv --no-mount home --bind "$JOB_TMP:$JOB_TMP"
        "$REDIS_SIF" redis-server --bind 127.0.0.1 --port "$redis_port" --dir "$JOB_TMP/redis"
        --appendonly yes --save "")
    gateway_cmd=(env "REDIS_URL=$redis_url" "LISTEN_ADDR=127.0.0.1:$gateway_port" MAX_QUEUE=256 "$bin/gateway")
    worker_cmd=(env "REDIS_URL=$redis_url" "LISTEN_ADDR=127.0.0.1:$worker_port" "BACKEND_URL=$backend"
        BACKEND_HEALTH_PATH=/health BACKEND_KIND=vllm WORKER_ENV=carc "MODEL=$MODEL_ID"
        "WORKER_ID=carc-$job_id" WORKER_CONCURRENCY=8 WORKER_PREFETCH=8 "$bin/worker")
    load_cmd=(python3 "$script_dir/load_test.py" --url "$gateway" --backend-health "$backend/health"
        --burst 200 --seed 42 --idle-seconds 10 --out "$out")
    vllm_command "$model" "$vllm_port" "$JOB_TMP/cache"
}

wait_url() {
    local pid=$1 url=$2
    local deadline=$((SECONDS + 45))
    while (( SECONDS < deadline )); do
        kill -0 "$pid" 2>/dev/null || fail "Process $pid exited before $url was ready. See $out"
        if curl -fsS --max-time 1 "$url" >/dev/null 2>&1; then return; fi
        sleep 0.2
    done
    fail "Timed out waiting for $url. See $out"
}

# Called by the EXIT trap.
# shellcheck disable=SC2329
finish_stack() {
    local status=$? pid deadline
    trap - EXIT
    if [[ -n $sampler ]]; then
        kill "$sampler" 2>/dev/null || true
        wait "$sampler" 2>/dev/null || true
    fi
    for pid in "${pids[@]}"; do kill -TERM -- "-$pid" 2>/dev/null || true; done
    deadline=$((SECONDS + 8))
    for pid in "${pids[@]}"; do
        while kill -0 -- "-$pid" 2>/dev/null && (( SECONDS < deadline )); do sleep 0.2; done
        kill -KILL -- "-$pid" 2>/dev/null || true
        wait "$pid" 2>/dev/null || true
    done
    cleanup_job
    exit "$status"
}

if [[ ${1:-} == --dry-run && $# == 1 ]]; then
    JOB_TMP=/tmp/s2z-carc-JOBID.XXXXXXXX
    redis_port=REDIS_PORT gateway_port=GATEWAY_PORT worker_port=WORKER_PORT vllm_port=VLLM_PORT
    stack_commands
    print_cmd module load "$APPTAINER_MODULE"
    print_cmd mkdir -p "$out" "$JOB_TMP/redis"
    print_cmd setsid "${redis_cmd[@]}"
    print_cmd setsid "${gateway_cmd[@]}"
    print_cmd nvidia-smi -i GPU_UUID --query-gpu=timestamp,utilization.gpu --format=csv --loop-ms=1000
    print_cmd setsid "${VLLM_CMD[@]}"
    print_cmd setsid "${worker_cmd[@]}"
    print_cmd "${load_cmd[@]}"
    print_cmd python3 "$script_dir/gpu_busy.py" "$out/gpu_samples.csv"
    printf 'Capture gateway and worker metrics, then stop all services.\n'
    exit
fi

[[ $# == 0 ]] || fail "Usage: $0 [--dry-run]"
[[ -s $model/SHA256SUMS ]] || fail "Missing model at $model"
[[ -s $REDIS_SIF ]] || fail "Missing Redis image $REDIS_SIF"
[[ -x $bin/gateway && -x $bin/worker ]] || fail "Missing static binaries at $bin"
command -v setsid >/dev/null || fail 'Missing setsid'
umask 077
begin_job "$out"
trap 'finish_stack' EXIT
mkdir "$JOB_TMP/redis"
ports=$(pick_ports 4)
read -r redis_port gateway_port worker_port vllm_port <<< "$ports"
stack_commands

setsid "${redis_cmd[@]}" > "$out/redis.log" 2>&1 &
pids+=("$!")
redis_pid=$!
redis_cli=(apptainer exec --cleanenv --no-mount home "$REDIS_SIF" redis-cli -p "$redis_port")
deadline=$((SECONDS + 20))
until [[ $("${redis_cli[@]}" PING 2>/dev/null || true) == PONG ]]; do
    if ! kill -0 "$redis_pid" 2>/dev/null || (( SECONDS >= deadline )); then
        fail "Redis failed to start. See $out/redis.log"
    fi
    sleep 0.2
done
setsid "${gateway_cmd[@]}" > "$out/gateway.log" 2>&1 &
gateway_pid=$!
pids+=("$gateway_pid")
wait_url "$gateway_pid" "$gateway/healthz"
TZ=UTC stdbuf -oL nvidia-smi -i "$GPU_UUID" --query-gpu=timestamp,utilization.gpu --format=csv --loop-ms=1000 \
    > "$out/gpu_samples.csv" 2> "$out/gpu_sampler.log" &
sampler=$!
setsid "${VLLM_CMD[@]}" > "$out/vllm.log" 2>&1 &
vllm_pid=$!
pids+=("$vllm_pid")
setsid "${worker_cmd[@]}" > "$out/worker.log" 2>&1 &
worker_pid=$!
pids+=("$worker_pid")
wait_url "$worker_pid" "$worker/healthz"

status=0
setsid "${load_cmd[@]}" > "$out/load_test.log" 2>&1 &
load_pid=$!
pids+=("$load_pid")
deadline=$((SECONDS + 180))
while kill -0 "$load_pid" 2>/dev/null; do
    for pid in "$redis_pid" "$gateway_pid" "$vllm_pid" "$worker_pid"; do
        kill -0 "$pid" 2>/dev/null || fail "Service $pid exited during the benchmark. See $out"
    done
    if (( SECONDS >= deadline )) && ! curl -fsS --max-time 2 "$backend/health" >/dev/null; then
        fail "vLLM backend unavailable during the benchmark. See $out/vllm.log"
    fi
    sleep 1
done
wait "$load_pid" || status=$?
kill "$sampler" 2>/dev/null || true
wait "$sampler" 2>/dev/null || true
sampler=
python3 "$script_dir/gpu_busy.py" "$out/gpu_samples.csv" > "$out/gpu_busy.json" || status=1
curl -fsS --max-time 5 "$gateway/metrics" > "$out/gateway.prom" || status=1
curl -fsS --max-time 5 "$worker/metrics" > "$out/worker.prom" || status=1
"${redis_cli[@]}" --raw HGET "worker:carc-$job_id" backend_ready_at > "$out/backend_ready_at_ms.txt" || status=1
[[ $(< "$out/backend_ready_at_ms.txt") =~ ^[0-9]+$ ]] || status=1
exit "$status"
