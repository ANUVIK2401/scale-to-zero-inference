# Scale-to-zero LLM inference: where the cold start actually goes

An always-on inference worker bills you for every idle hour. For async and batch work, nobody is waiting at the keyboard, so the worker should disappear when the queue is empty and come back when a job arrives. That idea is simple. The two hard questions are whether jobs survive while capacity vanishes under them, and how long the first job waits when everything starts from zero.

## The system

A Rust gateway accepts a job, writes it to a Redis hash, and appends it to a Redis Stream. A Rust worker sidecar runs next to the model backend in the same pod. It reads from a consumer group, streams the completion from the backend, marks the job done with an idempotent Lua script, and only then acknowledges the stream entry. If a worker dies mid-job, the entry stays pending and another worker reclaims it after a visibility timeout. KEDA watches the stream lag and scales the worker Deployment between 0 and N. On GKE, the cluster autoscaler adds and removes the CPU worker nodes underneath.

## Does anything get lost?

On GKE I ran three failure scenarios, each with a 200-job burst: force-deleting 25 ready worker pods, letting KEDA scale to zero mid-burst, and deleting a worker VM. All 200 jobs finished in every scenario, with 0 lost, 0 duplicates and 0 dead-lettered. That is 0 lost jobs out of 600. The design does the work here: acknowledgment happens after the result is written, and completion is idempotent, so a reclaimed job that finishes twice is still counted once.

## Where the cold start goes

The baseline (E1) starts from zero worker nodes with the stock Ollama image and pulls `qwen2.5:0.5b` at startup. Over 5 runs, the median time from enqueue to first token was 194981 ms. The profiler splits that by phase: about 64000 ms to provision a node, 94352 ms of reported image pull for a 3.39 GB compressed image, and 15917 ms of model load.

The obvious fix is to bake the model into the image (E2a). It cut model load roughly in half but made the image larger, so the median only fell to 186156 ms, a 4.5 percent change that sits inside E1's own spread.

The fix that mattered was GKE Image streaming (E2b). With streaming on and the baked image, the median fell to 111325 ms, a 42.9 percent reduction from E1. Streaming with the stock image reached 115705 ms, so streaming did most of the work. Reported pull time dropped from 94352 ms to 4829 ms, but model load rose to 29704 ms, because the image reads moved into container start instead of disappearing. Measuring end to end, from enqueue to first token, is what keeps that shift honest.

## The cost of zero

In the burst, idle, burst run (E5), 50 warm jobs had a median time to first token of 41806 ms. After 600 seconds idle, the pool was back to zero replicas and zero nodes, and the next 50 jobs had a median of 242158 ms. That gap is the price of paying nothing while idle.

This is why scale-to-zero is the wrong choice for chat with a tight time-to-first-token target. It fits work that can wait minutes, like batch summarization or offline evaluation. Interactive traffic needs a warm floor.

## What this does not show

Everything above ran on CPU nodes with a small model. It shows that CPU scale-to-zero works and where its cold start goes. A GPU path on USC CARC with vLLM is written as a runbook, but those jobs have not run.

## Update: GPU scale-from-zero on Cloud Run (L4)

The same gateway, queue and worker now also drive vLLM on Cloud Run with one L4 and min instances 0. From zero, a `qwen2.5-1.5b` job waited a median 175764 ms for its first token. vLLM logged 60.20 s downloading weights, 62.33 s loading them and 30.7 s in torch.compile. With `--enforce-eager`, the median was 149935 ms. Weight downloads took a median 14.73 s for 0.5B and 114.30 s for 7B AWQ. Cloud Run kept an idle instance through a 600 s gap, so the second burst was warm with a p50 of 5222 ms. The full results compare the alternate weight sources and the longer idle gap. [Cloud Run results](results.md#cloud-run-gpu-method)

Model size moved the eager cold start from a median 83755 ms for 0.5B to 200071 ms for 7B AWQ, mostly through download time. [E6](results.md#cloud-run-cold-start-by-model-size-e6)

Once warm, one L4 went from 49.5 tokens/s at concurrency 1 to 934.2 tokens/s at concurrency 32. [E7](results.md#cloud-run-throughput-by-concurrency-e7)

The code, raw results and a source file for every number are in the repo.
