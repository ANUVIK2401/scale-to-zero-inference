import React from "react";
import { AbsoluteFill, Audio, Sequence, staticFile, useCurrentFrame } from "remotion";
import { Arch } from "./scenes/Arch";
import { Cold } from "./scenes/Cold";
import { Batch, Cost, Routing } from "./scenes/Cost";
import { End } from "./scenes/End";
import { Hook } from "./scenes/Hook";
import { Problem } from "./scenes/Problem";
import { Reliability } from "./scenes/Reliability";
import { Recovery } from "./scenes/Recovery";
import { Throughput } from "./scenes/Throughput";
import timing from "./timing.json";
import script from "./script.json";
import { C, ClockProvider, DISPLAY, FPS, prog } from "./ui";
import cues from "./voice-cues.json";
import music from "./music.json";

type SceneId = (typeof timing.scenes)[number]["id"];

const SCENES = timing.scenes.map((s) => ({
  id: s.id as SceneId,
  dur: Math.round(s.dur * FPS),
  scale: s.scale,
}));
export const TOTAL_FRAMES = SCENES.reduce((a, s) => a + s.dur, 0);

const VIEWS: Record<SceneId, React.FC<{ dur: number }>> = {
  hook: Hook,
  problem: Problem,
  arch: Arch,
  recovery: Recovery,
  reliability: Reliability,
  cold: Cold,
  throughput: Throughput,
  batch: Batch,
  routing: Routing,
  cost: Cost,
  end: End,
};

const SCORE_FULL = 0.30;
const SCORE_UNDER_VOICE = 0.135;

/** Score volume at frame f: dips while the narrator speaks, eases back between lines. */
const scoreVolume = (f: number): number => {
  const t = f / FPS;
  return bedLevel(t, SCORE_FULL, SCORE_UNDER_VOICE);
};

// Keep short breaths quiet. Recover gradually, then dip before the next word.
const bedLevel = (t: number, full: number, quiet: number): number => {
  const rise = cues.reduce((level, cue) => {
    const distance = Math.max((cue.start - t) / 0.4, (t - cue.end) / 0.85, 0);
    return Math.min(level, distance);
  }, 1);
  return quiet + (full - quiet) * rise ** 2 * (3 - 2 * rise);
};

const musicVolume = (f: number): number => {
  const t = f / FPS;
  const total = TOTAL_FRAMES / FPS;
  const edge = Math.max(0, Math.min(1, t / music.fadeIn, (total - t) / music.fadeOut));
  // Lift the quiet opening strings, then leave room for the crescendo.
  const swell = music.envelope.reduce((gain, [at, target], index) => {
    const previous = music.envelope[index - 1];
    if (!previous) return target;
    const fraction = Math.max(0, Math.min(1, (t - previous[0]) / (at - previous[0])));
    return gain + (target - gain) * fraction;
  }, 1);
  return edge * swell * bedLevel(t, music.level, music.underVoice);
};

const SUB_PAD = 0.12; // seconds a line lingers either side of its audio

/** Narration as subtitles, so a muted viewer gets the same story. */
const Subtitles: React.FC = () => {
  const f = useCurrentFrame();
  const t = f / FPS;
  const i = cues.findIndex((c) => t >= c.start - SUB_PAD && t <= c.end + SUB_PAD);
  if (i < 0) return null;
  const c = cues[i];
  const a = Math.min(prog(t, c.start - SUB_PAD, SUB_PAD + 0.1), 1 - prog(t, c.end, SUB_PAD));
  return (
    <div
      style={{
        position: "absolute",
        left: 120,
        bottom: 42,
        display: "flex",
        gap: 22,
        alignItems: "stretch",
        opacity: a,
        transform: `translateY(${(1 - a) * 12}px)`,
        background: "rgba(21,19,15,0.86)",
        padding: "13px 26px 13px 0",
        fontFamily: DISPLAY,
        fontSize: 46,
        fontWeight: 500,
        lineHeight: 1.25,
        color: C.paper,
        maxWidth: 1660,
      }}
    >
      <div style={{ width: 6, background: C.burn }} />
      <div>{script.clauses[i].text}</div>
    </div>
  );
};

const Progress = () => {
  const f = useCurrentFrame();
  return <div style={{ position: "absolute", bottom: 0, height: 7, background: C.burn, width: `${100 * (f + 1) / TOTAL_FRAMES}%` }} />;
};

export const Demo: React.FC = () => {
  const scenes = SCENES.map((s, i) => {
    const V = VIEWS[s.id];
    const from = SCENES.slice(0, i).reduce((sum, scene) => sum + scene.dur, 0);
    return (
      <Sequence key={s.id} from={from} durationInFrames={s.dur}>
        <ClockProvider value={s.scale}>
          <V dur={s.dur / FPS} />
        </ClockProvider>
      </Sequence>
    );
  });
  return (
    <AbsoluteFill style={{ background: C.paper }}>
      {scenes}
      <Subtitles />
      <Progress />
      {music.src ? (
        <>
          <Audio src={staticFile(music.src)} startFrom={Math.round(music.startFrom * FPS)} volume={musicVolume} />
          <Audio src={staticFile("score.wav")} volume={music.sfxLevel} />
        </>
      ) : (
        <Audio src={staticFile("score.wav")} volume={scoreVolume} />
      )}
      <Audio src={staticFile("voice.wav")} />
    </AbsoluteFill>
  );
};
