// Seconds from the architecture cut. The second scene replays the worker step.
export const replayAt = 263 / 30;
const steps = [
  [0, "client", "One request, from prompt to result"],
  [0.95, "gateway", "One request, from prompt to result"],
  [2, "queued", "One request, from prompt to result"],
  [4.75, "running", "One request, from prompt to result"],
  [6.4, "idle", "One request, from prompt to result"],
  [replayAt, "replay", "What if the worker stops?"],
  [9.65, "failed", "Worker A crashes mid-job"],
  [10.95, "pending", "Redis keeps the job pending"],
  [14.15, "reclaimed", "Worker B retries the same job"],
  [16.1, "saved", "Worker B saves the result once"],
  [17.4, "acked", "Redis clears the pending entry"],
  [18.45, "result", "The result is ready"],
] as const;

export const requestAt = (seconds: number) => {
  if (!Number.isFinite(seconds)) throw new RangeError("Expected a finite playback time");
  const [start, phase, title] = steps.reduce<(typeof steps)[number]>(
    (current, next) => next[0] <= seconds ? next : current, steps[0],
  );
  return { jobId: "J-01", start, phase, title };
};
