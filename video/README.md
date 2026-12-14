# Demo video

A 106-second narrated project demo with captions, music and sound effects, built with [Remotion](https://www.remotion.dev) 4.0.549.

Each benchmark figure is read from `src/data.json`, which `tools/build_video_data.py` writes from files under `results/`. Each entry keeps the exact value, the rounded display string and its source path. The build fails if a file or field is missing.

## Build

Run from the repository root with Node, npm and uv installed. Place `kokoro-v1.0.onnx` and `voices-v1.0.bin` in `~/.cache/kokoro` or set `KOKORO_DIR` to their directory.

The published V13 MP4 in `showcase/` uses Ludwig Göransson’s “Can You Hear The Music” from *Oppenheimer*. The standalone recording is excluded from Git. The repository license does not cover that recording.

Local builds default to the synthesized score with `"src": null` in `video/src/music.json`. To use your own authorized copy of the V13 track, place it at `video/public/music.mp3` and set `"src": "music.mp3"` before building. Vercel serves the checked-in video from `showcase/` on pushes to `main`.

```sh
make video
```

That runs the data script and the audio script, then renders `out/s2z-demo.mp4` (H.264, CRF 20, x264 preset veryfast), `out/poster.jpg` and `out/s2z-demo-loop.gif`.

## License

Remotion is not MIT licensed. Its [License and Pricing page](https://www.remotion.dev/docs/license/pricing), checked on 2026-12-13, says it is free for individuals and companies of up to 3 people, with unlimited commercial use, under its [terms](https://www.remotion.dev/docs/terms). This repository qualifies as an individual project.

Fonts are Bricolage Grotesque and JetBrains Mono (SIL Open Font License), loaded through `@remotion/google-fonts`. No logos or brand marks are used.

## Audio

The audio builder reads `src/music.json`. With an external track selected it generates effects only in `public/score.wav`. Otherwise it adds the synthesized score. Rebuild that WAV whenever you switch modes. To render with existing narration and dependencies, run from the repository root.

```sh
python3 tools/build_video_audio.py
(cd video && npm run render)
```

The V10 edit starts 3.4 seconds into the local recording of “Can You Hear the Music”. `envelope` pairs elapsed seconds with gain multipliers. This lifts the quieter opening strings and keeps the later crescendo behind the narration. The base gain is 0.026 during speech and up to 0.052 between lines, before the envelope and fades. Effects use 0.075 gain. The song and the generated WAV files stay local.

## Narration

`tools/build_video_voice.py` uses Kokoro with the voice and clauses in `src/script.json`. It writes `public/voice.wav`, updates scene lengths in `src/timing.json` and writes `src/voice-cues.json` for caption timing and music ducking. Run the voice step before generating effects so they follow the final timeline.

Each scene’s `dur` is its duration in seconds. Animation events use design seconds multiplied by `scale`. An explicit `atd` anchors a line to a design time. The renderer rounds each scene to whole frames.

## Request animation

In the horizontal demo, `src/scenes/Arch.tsx` follows one illustrative job through the gateway, Redis and a worker. `src/scenes/Recovery.tsx` replays the worker step with a crash. The next scene shows four 200-job fault runs. Each panel animates illustrative per-job timing, with measured totals from the three GKE runs and one Cloud Run run. J-01 is an example ID. The animation compresses startup and timeout intervals.

`src/request-flow.ts` uses elapsed seconds from the architecture cut. Its replay starts after 263 frames at 30 fps in V10. If you change the narration, check these cues against the new scene lengths. Run the timeline checks from the project root with Node 23.

```sh
node --experimental-strip-types --test video/tests/request-flow.test.mjs
```


## V13 paired GPU benchmark

The closing sequence starts at 72.2 seconds. Each square or circle represents a real request, colored at its observed completion time. Cold starts and shutdown come from [Cloud Run logs](../results/cloudrun-gpu/hybrid/s2z-pair-85af533c80/lifecycle.json). See the [experiment design and rerun instructions](../docs/hybrid.md) and the [validated summary](../results/cloudrun-gpu/hybrid/s2z-pair-85af533c80/summary.json).

The two policies share the same 100 chat requests. Two separate batch services each ran the same 100 prompts. The comparison uses 14 metered minutes and 10 minutes confirmed off by scaling history and shutdown logs. V12 supplies the runtime download comparison. Both runs used eager mode and 32 concurrent batch requests. The replay slows down during the two starts. Billed dollars, energy use and a larger fleet are outside this experiment. The earlier four-GPU projection is retired.

The script pins one trace. When selecting another run, refresh the service lifecycle log and worker metrics, verify its timing, update the narration and captions, and rerender.
