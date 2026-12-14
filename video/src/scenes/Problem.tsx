import React from "react";
import timing from "../timing.json";
import { C, Head, Label, lin, prog, Scene, useSec, useTheme } from "../ui";

const EV = timing.ev.problem;
const W = 1320; // chart width
const T0 = EV.cursorStart; // chart time origin (scene seconds)
const SPAN = EV.cursorEnd - T0;
const xAt = (t: number): number => ((t - T0) / SPAN) * W;
const COLD_GAP = 0.6;
const BLOCK = 0.8;

const Lane: React.FC<{ title: string; sub: string; y: number; children: React.ReactNode }> = ({ title, sub, y, children }) => {
  const th = useTheme();
  return (
    <div style={{ position: "absolute", left: 0, top: y, width: "100%", height: 230 }}>
      <div style={{ position: "absolute", left: 0, top: 0, width: 330 }}>
        <div style={{ fontSize: 46, fontWeight: 800, lineHeight: 1.05 }}>{title}</div>
        <div style={{ marginTop: 10 }}>
          <Label size={24}>{sub}</Label>
        </div>
      </div>
      <div style={{ position: "absolute", left: 360, top: 0, width: W, height: 230, borderBottom: `3px solid ${th.fg}` }}>{children}</div>
    </div>
  );
};

export const Problem: React.FC<{ dur: number }> = ({ dur }) => {
  const t = useSec();
  const cursor = Math.min(Math.max(t, T0), EV.cursorEnd);
  const cx = xAt(cursor);
  const reveal = prog(t, 0.1, 0.5);

  return (
    <Scene
      dur={dur}
      index={5}
      name="the catch"
    >
      <Head size={84}>Idle cost or a slower start?</Head>
      <div style={{ position: "relative", marginTop: 40, opacity: reveal }}>
        {/* always-on lane: cost climbs the whole time, requests or not */}
        <Lane title="Always warm" sub="Pay even at idle" y={0}>
          <div
            style={{
              position: "absolute",
              left: 0,
              bottom: 0,
              width: Math.max(0, cx),
              height: 110,
              background: C.burn,
            }}
          />
          <div style={{ fontSize: 36, fontWeight: 800 }}>GPU stays on between requests</div>
        </Lane>
        {/* scale-to-zero lane: bills only during bursts, with a startup wait before each */}
        <Lane title="Scale to zero" sub="Wait for startup" y={300}>
          {EV.bursts.map((b) => {
            const gapW = (COLD_GAP / SPAN) * W;
            const blkW = (BLOCK / SPAN) * W;
            const gp = lin(t, b, COLD_GAP);
            const bp = lin(t, b + COLD_GAP, BLOCK);

            return (
              <React.Fragment key={b}>
                <div
                  style={{
                    position: "absolute",
                    left: xAt(b),
                    bottom: 0,
                    width: gapW * gp,
                    opacity: gp > 0 ? 1 : 0,
                    height: 110,
                    backgroundImage: `repeating-linear-gradient(135deg, ${C.flight} 0 6px, transparent 6px 16px)`,
                    border: `3px solid ${C.flight}`,
                  }}
                />
                <div
                  style={{
                    position: "absolute",
                    left: xAt(b + COLD_GAP),
                    bottom: 0,
                    width: blkW * bp,
                    height: 110,
                    background: C.burn,
                  }}
                />
              </React.Fragment>
            );
          })}
          <div style={{ fontSize: 36, fontWeight: 800, color: C.flight }}>
            Striped time = waiting for a GPU
          </div>
        </Lane>
        <div
          style={{
            position: "absolute",
            left: 360 + cx,
            boxShadow: `0 300px 0 ${C.ink}`,
            top: 60,
            width: 4,
            height: 182,
            background: C.ink,
            opacity: t > T0 ? 1 : 0,
          }}
        />
        <div style={{ position: "absolute", left: 360, top: 560, width: W, display: "flex", justifyContent: "space-between" }}>
          <Label size={22}>time →</Label>
          <Label size={22}>illustrative, not measured</Label>
        </div>
      </div>
    </Scene>
  );
};
