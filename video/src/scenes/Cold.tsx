import React from "react";
import data from "../data.json";
import timing from "../timing.json";
import { C, Head, Label, lin, Num, prog, useSec, useTheme } from "../ui";
import { Scene } from "../ui";

const CR = data.cold_cloudrun;
const G = data.cold_gke;
const EV = timing.ev.cold;
const TRACK = 1250;

interface RaceProps {
  baseS: number;
  bestS: number;
  baseDisp: string;
  bestDisp: string;
  baseLabel: string;
  bestLabel: string;
  start: number;
  span: number;
  slamAt: number;
  pct: string;
}

/** Two stopwatches on one shared axis. The fast one stops; the slow one keeps burning. */
const Race: React.FC<RaceProps> = ({ baseS, bestS, baseDisp, bestDisp, baseLabel, bestLabel, start, span, slamAt, pct }) => {
  const t = useSec();
  const th = useTheme();
  const k = lin(t, start, span);
  const baseE = k * baseS;
  const bestE = Math.min(baseE, bestS);
  const bestDone = baseE >= bestS;
  const baseDone = k >= 1;
  const slam = prog(t, slamAt, 0.45);
  const px = (e: number): number => (e / baseS) * TRACK;
  const row = (label: string, e: number, color: string, done: boolean, final: string): React.ReactElement => (
    <div style={{ marginBottom: 34 }}>
      <div style={{ fontSize: 36, fontWeight: 500, color: th.dim, marginBottom: 12 }}>{label}</div>
      <div style={{ display: "flex", alignItems: "center", gap: 28 }}>
        <div style={{ width: TRACK, height: 76, background: "rgba(107,102,91,0.16)", position: "relative" }}>
          <div style={{ width: px(e), height: 76, background: color }} />
        </div>
        <div style={{ width: 300 }}>
          {/* a value shows only once its bar has stopped, so two bars never show the same number */}
          <span style={{ opacity: done ? 1 : 0 }}>
            <Num size={74} color={color}>
              {final}
            </Num>
            <Num size={36} color={th.dim} weight={500}>
              {" "}
              s
            </Num>
          </span>
        </div>
      </div>
    </div>
  );
  return (
    <>
      {row(baseLabel, baseE, baseDone ? C.burn : th.dim, baseDone, baseDisp)}
      {row(bestLabel, bestE, C.ok, bestDone, bestDisp)}
      <div
        style={{
          marginTop: 10,
          opacity: slam,
          transform: `scale(${1 + (1 - slam) * 0.3})`,
          transformOrigin: "0 50%",
        }}
      >
        <Num size={148} color={C.ok}>
          {pct}%
        </Num>
        <span style={{ fontSize: 70, fontWeight: 800, marginLeft: 22 }}>less time</span>
      </div>
    </>
  );
};

/** Focus on the two startup steps named by the narrator. */
const skipped = CR.phases.filter((phase) => ["download", "torch.compile"].includes(phase.name));
const PhaseRows: React.FC = () => {
  const t = useSec();
  const max = Math.max(...skipped.map((phase) => phase.baseline.value));
  return (
    <div style={{ marginTop: 60 }}>
      <Label size={32}>Median time before optimization</Label>
      {skipped.map((phase, i) => {
        const at = EV.morph[i];
        const p = prog(t, at, 0.6);
        return (
          <div key={phase.name} style={{ marginTop: 58, opacity: p }}>
            <div style={{ display: "flex", alignItems: "center", gap: 48 }}>
              <div style={{ width: 590, fontSize: 58, fontWeight: 800 }}>
                {phase.name === "download" ? "Model download" : "Compilation"}
              </div>
              <div style={{ width: 670 }}>
                <div style={{ height: 64, width: 670 * p * phase.baseline.value / max, background: C.burn }} />
              </div>
              <Num size={72}>{phase.baseline.display} s</Num>
            </div>
            <div style={{ marginTop: 6, fontSize: 50, color: C.ok, opacity: prog(t, at + 0.42, 0.4) }}>
              {phase.name === "download" ? "Skipped by packaging the model in the image" : "Skipped by running in eager mode"}
            </div>
          </div>
        );
      })}
    </div>
  );
};

export const Cold: React.FC<{ dur: number }> = ({ dur }) => {
  const t = useSec();
  const part = t < EV.bStart ? 0 : t < EV.cStart - 0.2 ? 1 : 2;
  return (
    <Scene dur={dur} index={6} name="cold start">
      {part === 0 && (
        <>
          <Head size={72}>Cloud Run L4 · Median time to first token</Head>
          <div style={{ marginTop: 44 }}>
            <Race
              baseS={CR.baseline_ms.value / 1000}
              bestS={CR.best_ms.value / 1000}
              baseDisp={CR.baseline_ms.display}
              bestDisp={CR.best_ms.display}
              baseLabel="Baseline: weights pulled from Hugging Face"
              bestLabel={`Best: ${CR.best_label.display.replace(/^E2b · /, "").toLowerCase()}`}
              start={EV.aStart}
              span={EV.aSpan}
              slamAt={EV.aSlam}
              pct={CR.pct_faster.display}
            />
          </div>
        </>
      )}
      {part === 1 && (
        <>
          <Head size={72}>Two steps we could skip</Head>
          <PhaseRows />
        </>
      )}
      {part === 2 && (
        <>
          <Head size={72}>GKE CPU · Median time to first token</Head>
          <div style={{ marginTop: 44 }}>
            <Race
              baseS={G.baseline_ms.value / 1000}
              bestS={G.best_ms.value / 1000}
              baseDisp={G.baseline_ms.display}
              bestDisp={G.best_ms.display}
              baseLabel="Stock image, model fetched at start"
              bestLabel="Baked image + image streaming"
              start={EV.cStart}
              span={EV.cSpan}
              slamAt={EV.cSlam}
              pct={G.pct_faster.display}
            />
          </div>
        </>
      )}
    </Scene>
  );
};
