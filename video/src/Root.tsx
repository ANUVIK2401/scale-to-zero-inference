import { Composition } from "remotion";
import { Demo, TOTAL_FRAMES } from "./Demo";
import { Reliability } from "./scenes/Reliability";
import timing from "./timing.json";
import { ClockProvider } from "./ui";

const V_SEC = 8;
const REL_DESIGN = timing.scenes.find((s) => s.id === "reliability")?.design ?? 16;

/** 1080x1920 cut of the reliability grid, compressed to 8 s, for vertical feeds. */
const Vertical: React.FC = () => (
  <ClockProvider value={V_SEC / REL_DESIGN}>
    <Reliability dur={V_SEC} />
  </ClockProvider>
);

export const Root: React.FC = () => (
  <>
    <Composition id="Demo" component={Demo} durationInFrames={TOTAL_FRAMES} fps={30} width={1920} height={1080} />
    <Composition id="Vertical" component={Vertical} durationInFrames={V_SEC * 30} fps={30} width={1080} height={1920} />
  </>
);
