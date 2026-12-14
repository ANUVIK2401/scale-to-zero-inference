# Demo video

A 78 second, silent, captioned demo of the project, built with [Remotion](https://www.remotion.dev) 4.0.549.

Every number in the video is read from `src/data.json`, which `tools/build_video_data.py` writes from files under `results/`. Each entry keeps the exact value, the rounded display string and its source path. The build fails if a file or field is missing.

## Build

```sh
make video
```

That runs the data script, then renders `out/s2z-demo.mp4` (H.264, CRF 20, x264 preset veryfast), `out/poster.jpg` and `out/s2z-demo-loop.gif`.

## License

Remotion is not MIT licensed. Its [License and Pricing page](https://www.remotion.dev/docs/license/pricing), checked on 2026-12-13, says it is free for individuals and companies of up to 3 people, with unlimited commercial use, under its [terms](https://www.remotion.dev/docs/terms). This repository qualifies as an individual project.

Fonts are Inter and JetBrains Mono (SIL Open Font License), loaded through `@remotion/google-fonts`. No music, logos or brand marks are used.
