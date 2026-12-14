import React from "react";
import timing from "../timing.json";
import { C, MONO, Scene, lin, prog, useSec } from "../ui";

const prompt = "Summarize this report.";
const ev = timing.ev.hook;

export const Prompt = ({ t, resolved = false }: { t: number; resolved?: boolean }) => {
  const text = resolved ? prompt : prompt.slice(0, Math.floor(prompt.length * lin(t, ev.typing, ev.wait - ev.typing)));
  const stopped = t >= ev.stamp && !resolved;
  const done = resolved && t >= 1.45;
  const color = done ? C.ok : stopped ? "#bd3413" : C.flight;
  return (
    <div style={{ marginTop: 58 }}>
      <div style={{
        display: "flex", alignItems: "center", width: 1280, height: 132, background: C.ink,
        borderRadius: 66, color: C.paper, padding: "0 44px", gap: 26, fontSize: 60, fontWeight: 500,
      }}>
        <span style={{ fontFamily: MONO, color: C.okOnInk }}>›</span>
        <span>{text}<span style={{ color: C.burn, opacity: t < 1.7 && !resolved ? 1 : 0 }}>│</span></span>
        <span style={{ marginLeft: "auto", fontFamily: MONO, fontSize: 36, color: C.dimOnInk, opacity: resolved ? 1 : prog(t, 1.5, 0.22) }}>J-01</span>
      </div>
      <div style={{ display: "flex", alignItems: "center", gap: 26, height: 142, fontSize: 65, color, fontWeight: 800 }}>
        {stopped || done ? (
          <div style={{ opacity: prog(t, done ? 1.45 : ev.stamp, 0.28) }}>
            {done ? "✓  Summary ready" : "×  Worker disconnected"}
          </div>
        ) : [0, 1, 2].map((i) => (
          <div key={i} style={{
            width: 30, height: 30, borderRadius: "50%", background: color,
            opacity: resolved ? 1 : prog(t, ev.wait + i * 0.08, 0.25),
            transform: `translateY(${-18 * Math.sin(t * 9 - i * 1.35)}px)`,
          }} />
        ))}
      </div>
    </div>
  );
};

export const Hook: React.FC<{ dur: number }> = ({ dur }) => {
  const t = useSec();
  return (
    <Scene dur={dur} index={1} name="the request">
      <div style={{ fontSize: 146, fontWeight: 800, lineHeight: 1.03, letterSpacing: -5, marginTop: 26 }}>
        What happens when
        <div style={{ color: C.flight, transform: `translateY(${18 * (1 - prog(t, 0, 0.48))}px)` }}>a worker crashes?</div>
      </div>
      <Prompt t={t} />
    </Scene>
  );
};
