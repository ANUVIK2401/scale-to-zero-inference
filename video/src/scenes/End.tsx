import React from "react";
import timing from "../timing.json";
import { C, MONO, Scene, prog, useSec } from "../ui";
import { Prompt } from "./Hook";

export const End: React.FC<{ dur: number }> = ({ dur }) => {
  const t = useSec();
  const ev = timing.ev.end;
  const title = prog(t, 4.15, 0.48);
  return (
    <Scene dur={dur} index={11} name={t < 4.15 ? "the result" : "project"}>
      {t < 4.15 ? (
        <>
          <div style={{ fontSize: 146, fontWeight: 800, lineHeight: 1.03, letterSpacing: -5, marginTop: 26 }}>
            One request.
            <div style={{ color: C.ok, opacity: prog(t, 1.38, 0.35) }}>One result.</div>
          </div>
          <Prompt t={t} resolved />
        </>
      ) : (
        <div style={{ opacity: title, transform: `translateY(${20 * (1 - title)}px)`, marginTop: 48 }}>
          <div style={{ fontWeight: 800, fontSize: 110, letterSpacing: -4 }}>Scale-to-Zero LLM Inference</div>
          <div style={{ fontSize: 62, marginTop: 48, fontWeight: 800, opacity: prog(t, ev.name, 0.35) }}>Anuvik Thota</div>
          <div style={{ fontSize: 44, color: C.ok, fontWeight: 800, opacity: prog(t, ev.role, 0.35) }}>
            Open to software and ML infrastructure roles
          </div>
          <div style={{ borderTop: `3px solid ${C.rule}`, marginTop: 74, paddingTop: 42, fontFamily: MONO, opacity: prog(t, ev.links, 0.35) }}>
            <div style={{ color: C.flight, fontSize: 54, fontWeight: 700 }}>github.com/ANUVIK2401/scale-to-zero-inference</div>
            <div style={{ fontSize: 38, marginTop: 22 }}>linkedin.com/in/anuvik-thota</div>
          </div>
        </div>
      )}
    </Scene>
  );
};
