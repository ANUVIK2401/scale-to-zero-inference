import React from "react";
import { useCurrentFrame } from "remotion";
import { replayAt, requestAt } from "../request-flow";
import { C, FPS, MONO, Scene, lin } from "../ui";
import { Icon, Ticket } from "./Arch";

const hints = {
  replay: "Replay from Worker A.",
  failed: "No acknowledgment. Redis still has the job.",
  pending: "After a timeout, another worker can take over.",
  reclaimed: "Worker B uses XAUTOCLAIM to take over.",
  saved: "The retry writes the result to Redis.",
  acked: "Worker B acknowledges the job with XACK.",
  result: "GET /v1/jobs/",
};

const Station = ({ x, y, icon, label, color }: {
  x: number; y: number; icon: React.ComponentProps<typeof Icon>["name"]; label: string; color: string;
}) => (
  <div style={{ position: "absolute", top: y, left: x - 200, width: 400, textAlign: "center", color }}>
    <Icon name={icon} color={color} />
    <div style={{ fontSize: 48, fontWeight: 800, marginTop: 4 }}>{label}</div>
  </div>
);

const flow = (t: number) => {
  // Follow the same two-segment branches drawn below. Redis retains the
  // pending entry even while a worker owns it.
  if (t < 10.55) return { x: 840, y: 165 };
  const retry = lin(t, 13.55, 0.65);
  const save = lin(t, 15.5, 0.65);
  const x = 190 + 650 * retry + 650 * save;
  const y = 310 + 145 * lin(retry, 0.32, 0.36) - 145 * lin(save, 0.32, 0.36);
  return { x, y };
};

const Replay = ({ t }: { t: number }) => {
  const { title, phase, jobId } = requestAt(t);
  const down = phase !== "replay";
  const retry = t >= 13.55;
  const saved = t >= 16.1;
  const tone = saved ? C.okOnInk : retry || !down ? C.flightOnInk : C.burn;
  const ack = lin(t, 16.7, 0.7);
  const hint = phase in hints ? hints[phase as keyof typeof hints] : "";
  return (
    <>
      <div style={{ fontSize: 72, fontWeight: 800, lineHeight: 1.1, letterSpacing: -2 }}>{title}</div>
      <div style={{ position: "relative", marginTop: 52, height: 550, flexShrink: 0 }}>
        <svg width={1680} height={520} style={{ position: "absolute" }} fill="none" strokeWidth={7} strokeLinejoin="round">
          <path d="M190 310H398L632 165H840" stroke={down ? C.burn : C.flightOnInk} strokeDasharray={down ? "16 16" : undefined} />
          <path d="M190 310H398L632 455H840" stroke={retry ? tone : C.ruleOnInk} />
          <path d="M840 455H1048L1282 310H1490" stroke={saved ? C.okOnInk : C.ruleOnInk} />
          <circle cx={190} cy={310} r={14} fill={tone} />
          <circle cx={840} cy={455} r={14} fill={retry ? tone : C.dim} />
          {ack > 0 && ack < 1 && (
            <circle cx={840 - 650 * ack} cy={455 - 145 * lin(ack, 0.32, 0.36)} r={19} fill={C.paper} stroke={C.ok} />
          )}
          <circle cx={1490} cy={310} r={14} fill={saved ? C.okOnInk : C.dim} />
        </svg>
        <Station x={190} y={112} icon="redis" label="Redis Stream" color={C.paper} />
        <Station x={840} y={-30} icon={down ? "failed" : "worker"} label={down ? "A crashed" : "Worker A"} color={down ? C.burn : C.paper} />
        <Station x={840} y={258} icon="worker" label="Worker B" color={retry ? C.paper : C.dimOnInk} />
        <Station x={1490} y={112} icon={phase === "result" ? "client" : "result"} label={phase === "result" ? "Client" : "Result"} color={saved ? C.okOnInk : C.dimOnInk} />
        <div style={{ position: "absolute", left: 0, width: 380, top: 382, fontFamily: MONO, fontSize: 34, textAlign: "center", color: tone }}>
          {phase === "acked" || phase === "result" ? "ACKNOWLEDGED" : "PENDING"}
        </div>
        {/* A crash sends nothing back. Refocus on the existing pending entry. */}
        <div style={{ opacity: Math.min(1, Math.abs(t - 10.55) / 0.2) }}>
          <Ticket {...flow(t)} id={jobId} color={saved ? C.ok : down && !retry ? "#b33110" : C.flight} />
        </div>
      </div>
      <div style={{ fontSize: 49, fontWeight: 500, color: C.paper }}>{hint}{phase === "result" && jobId}</div>
    </>
  );
};

export const Recovery: React.FC<{ dur: number }> = ({ dur }) => {
  const frame = useCurrentFrame();
  return (
    <Scene dur={dur} index={3} name="failure replay" dark>
      <Replay t={replayAt + frame / FPS} />
    </Scene>
  );
};
