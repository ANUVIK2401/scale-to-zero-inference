#!/usr/bin/env bash
# Cold-start trials on the GKE trial cluster with a fast reset between runs.
# Touches only the worker ScaledObject (pause annotation), the worker Deployment's
# Ollama image (e1-e2a only) and the `workers` node pool (resize, and the autoscaling
# toggle if resize is rejected). Needs KUBECONFIG (GKE-scoped), STATE (last reset JSON)
# and LOGDIR in the environment. Run from the repo root.
#
#   tools/gke_trials.sh trials <results-subdir> <passes>
#   tools/gke_trials.sh e1-e2a
set -uo pipefail

PROJECT="${PROJECT:-project-906be6f7-8479-464b-a26}"
ZONE=us-central1-a
CLUSTER=s2z-gke
NS=s2z
BASE_URL=http://127.0.0.1:28080
CONTEXT="gke_${PROJECT}_${ZONE}_${CLUSTER}"
IMAGES_JSON=results/gke/images/93de1c8d6449-20261129193412/images.json
ANNOTATION=autoscaling.keda.sh/paused-replicas
: "${KUBECONFIG:?}" "${STATE:?}" "${LOGDIR:?}"
FWD=""

log() { printf '%s %s\n' "$(date -u +%FT%TZ)" "$*" >&2; }
k() { kubectl --context "$CONTEXT" --request-timeout=30s -n "$NS" "$@"; }

count_nodes() {
  local out
  out="$(k get nodes -l pool=workers -o name)" || return 1
  if [ -z "$out" ]; then echo 0; else printf '%s\n' "$out" | wc -l | tr -d ' '; fi
}

count_pods() {
  local out
  out="$(k get pods -l app=worker -o name)" || return 1
  if [ -z "$out" ]; then echo 0; else printf '%s\n' "$out" | wc -l | tr -d ' '; fi
}

replicas() { k get deployment worker -o jsonpath='{.spec.replicas}'; }
pause_value() { k get scaledobject worker -o jsonpath="{.metadata.annotations.autoscaling\.keda\.sh/paused-replicas}"; }
pool() { gcloud container node-pools "$@" --cluster "$CLUSTER" --zone "$ZONE" --project "$PROJECT" --quiet; }

ensure_forward() {
  if curl -fsS --max-time 3 "$BASE_URL/healthz" >/dev/null 2>&1; then return 0; fi
  if [ -n "$FWD" ]; then kill "$FWD" 2>/dev/null || true; fi
  kubectl --context "$CONTEXT" -n "$NS" port-forward --address 127.0.0.1 svc/gateway 28080:8080 \
    >"$LOGDIR/gateway-forward.log" 2>&1 &
  FWD=$!
  curl --retry 15 --retry-connrefused --retry-delay 1 -fsS --max-time 3 "$BASE_URL/healthz" >/dev/null
}

cleanup() {
  if [ -n "$FWD" ]; then kill "$FWD" 2>/dev/null || true; fi
  if [ -n "$(pause_value 2>/dev/null)" ]; then
    k annotate scaledobject worker "$ANNOTATION-" >/dev/null 2>&1 || true
  fi
}
trap cleanup EXIT

# Pause KEDA at 0, resize the pool to 0, confirm 0 nodes and pods, unpause. Writes JSON to stdout.
reset_workers() {
  local t0=$SECONDS started method="keda-pause+resize" resize_rc fallback=false resize_s zero_s
  local resize_err="$LOGDIR/resize.err" t_resize
  started="$(date -u +%FT%TZ)"
  k annotate scaledobject worker "$ANNOTATION=0" --overwrite >/dev/null || return 1
  until [ "$(replicas)" = 0 ]; do
    if (( SECONDS - t0 > 180 )); then log "deployment did not reach 0 replicas within 180 s"; return 1; fi
    sleep 1
  done
  local paused_s=$((SECONDS - t0))
  t_resize=$SECONDS
  gcloud container clusters resize "$CLUSTER" --node-pool workers --num-nodes 0 \
    --zone "$ZONE" --project "$PROJECT" --quiet >/dev/null 2>"$resize_err"
  resize_rc=$?
  if [ "$resize_rc" -ne 0 ]; then
    log "resize rejected (rc $resize_rc): $(tr '\n' ' ' <"$resize_err" | head -c 300)"
    fallback=true
    method="keda-pause+disable-autoscaling+resize+enable-autoscaling"
    pool update workers --no-enable-autoscaling >/dev/null 2>>"$resize_err" || { log "disable autoscaling failed"; return 1; }
    gcloud container clusters resize "$CLUSTER" --node-pool workers --num-nodes 0 \
      --zone "$ZONE" --project "$PROJECT" --quiet >/dev/null 2>>"$resize_err"
    resize_rc=$?
    pool update workers --enable-autoscaling --min-nodes 0 --max-nodes 2 >/dev/null 2>>"$resize_err" ||
      { log "RE-ENABLE AUTOSCALING FAILED"; return 1; }
    [ "$resize_rc" -eq 0 ] || { log "resize after disabling autoscaling failed"; return 1; }
  fi
  resize_s=$((SECONDS - t_resize))
  until [ "$(count_nodes)" = 0 ] && [ "$(count_pods)" = 0 ]; do
    if (( SECONDS - t0 > 900 )); then log "worker nodes or pods not gone within 900 s"; return 1; fi
    sleep 3
  done
  zero_s=$((SECONDS - t0))
  k annotate scaledobject worker "$ANNOTATION-" >/dev/null || return 1
  [ -z "$(pause_value)" ] || { log "pause annotation still set"; return 1; }
  jq -n --arg method "$method" --arg started "$started" --arg finished "$(date -u +%FT%TZ)" \
    --argjson fallback "$fallback" --argjson paused_s "$paused_s" --argjson resize_s "$resize_s" \
    --argjson zero_s "$zero_s" --argjson nodes 0 \
    '{method:$method, fallback_used:$fallback, started_utc:$started, finished_utc:$finished,
      pause_to_zero_replicas_s:$paused_s, resize_calls_s:$resize_s, reset_to_zero_nodes_s:$zero_s,
      worker_nodes_confirmed:$nodes, pause_annotation_removed:true}'
}

# 0 = profile passed, 1 = profile failed (folder kept), 9 = precondition failure, stop.
trial() {
  local sub="$1" log_out run rc autoscaling before after
  ensure_forward || { log "gateway port-forward on 28080 failed"; return 9; }
  [ "$(count_nodes)" = 0 ] && [ "$(count_pods)" = 0 ] && [ "$(replicas)" = 0 ] || { log "not at zero"; return 9; }
  [ -z "$(pause_value)" ] || { log "pause annotation set"; return 9; }
  autoscaling="$(pool describe workers --format='value(autoscaling.enabled)')"
  [ "$autoscaling" = True ] || { log "autoscaling not enabled: '$autoscaling'"; return 9; }
  before="$(cat "$STATE")"
  log "trial $sub: 0 worker nodes, 0 replicas, autoscaling enabled; submitting"
  log_out="$LOGDIR/profile-$(date -u +%H%M%S).out"
  uv run --project tools python tools/measure_cold_start.py --environment gke \
    --kubeconfig "$KUBECONFIG" --context "$CONTEXT" --namespace "$NS" \
    --gateway "$BASE_URL" --results "results/gke/$sub" \
    --idle-timeout 1500 --timeout 900 --max-tokens 16 >"$log_out" 2>"$log_out.err"
  rc=$?
  run="$(head -1 "$log_out")"
  log "profile rc=$rc run=$run; resetting"
  after="$(reset_workers)" || { log "RESET FAILED"; return 9; }
  printf '%s\n' "$after" >"$STATE"
  if [ -f "$run/settings.json" ]; then
    jq -S --argjson before "$before" --argjson after "$after" --arg autoscaling "$autoscaling" \
      '. + {reset_method_before_run:$before, reset_method_after_run:$after,
            node_pool_autoscaling_enabled_at_submit:($autoscaling=="True")}' \
      "$run/settings.json" >"$run/settings.tmp" && mv "$run/settings.tmp" "$run/settings.json"
  fi
  log "reset done: $(printf '%s' "$after" | jq -c '{method,reset_to_zero_nodes_s}')"
  [ "$rc" -eq 0 ] && jq -e '.passed == true' "$run/outcome.json" >/dev/null 2>&1
}

trials() {
  local sub="$1" want="$2" pass=0 attempts=0 rc
  while [ "$pass" -lt "$want" ] && [ "$attempts" -lt $((want + 3)) ]; do
    attempts=$((attempts + 1))
    trial "$sub"; rc=$?
    if [ "$rc" -eq 0 ]; then pass=$((pass + 1)); elif [ "$rc" -ge 9 ]; then return 9; fi
    log "$sub: $pass/$want passed after $attempts attempts"
  done
  [ "$pass" -eq "$want" ]
}

set_ollama_image() {
  k patch deployment worker --type=strategic -p "$(jq -nc --arg image "$1" \
    '{spec:{template:{spec:{initContainers:[{name:"ollama",image:$image}]}}}}')" >/dev/null || return 1
  [ "$(k get deployment worker -o json | jq -r '.spec.template.spec.initContainers[] | select(.name=="ollama") | .image')" = "$1" ]
}

case "${1:-}" in
  trials) trials "$2" "$3" ;;
  e1-e2a)
    registry="$(jq -r .registry "$IMAGES_JSON")"; tag="$(jq -r .tag "$IMAGES_JSON")"
    trials e1 5 || exit 1
    set_ollama_image "$registry/ollama-baked:$tag" || exit 1
    log "worker ollama image set to $registry/ollama-baked:$tag"
    trials e2/baked 5; status=$?
    set_ollama_image "$registry/ollama:$tag" && log "restored stock ollama image"
    exit "$status" ;;
  *) echo "usage: $0 trials <subdir> <passes> | e1-e2a" >&2; exit 2 ;;
esac
