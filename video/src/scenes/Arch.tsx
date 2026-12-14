import React from "react";
import { useCurrentFrame } from "remotion";
import { requestAt } from "../request-flow";
import { C, FPS, MONO, Scene, lin } from "../ui";

const icons = {
  client: "M8 10H72V54H8Z M40 54V68 M23 68H57 M20 24L28 32L20 40 M37 40H51",
  gateway: "M17 12H63V68H17Z M3 40H48 M36 28L48 40L36 52 M63 40H77",
  redis: "M5 20L40 6L75 20L40 34Z M5 37L40 51L75 37 M5 54L40 68L75 54",
  worker: "M14 14H66V66H14Z M29 29H51V51H29Z M27 4V14 M53 4V14 M27 66V76 M53 66V76 M4 27H14 M4 53H14 M66 27H76 M66 53H76",
  result: "M40 5A35 35 0 1 0 40 75A35 35 0 1 0 40 5 M22 40L35 53L58 28",
  failed: "M40 5A35 35 0 1 0 40 75A35 35 0 1 0 40 5 M27 27L53 53 M27 53L53 27",
};

export const Icon = ({ name, color }: { name: keyof typeof icons; color: string }) => (
  <svg width={82} height={82} viewBox="0 0 80 80" fill="none" stroke={color} strokeWidth={5} strokeLinejoin="round" strokeLinecap="round">
    <path d={icons[name]} />
  </svg>
);

export const Ticket = ({ x, y, color, id }: { x: number; y: number; color: string; id: string }) => (
  <div style={{
    position: "absolute", left: x - 95, top: y - 41, width: 190, height: 82,
    background: color, color: C.paper, fontFamily: MONO, fontSize: 44, fontWeight: 700,
    display: "flex", alignItems: "center", justifyContent: "center", gap: 14, borderRadius: 12,
  }}>
    <span style={{ width: 13, height: 13, background: C.paper, borderRadius: "50%" }} />
    {id}
  </div>
);

const stations = [
  ["client", "Client", "POST /v1/jobs"],
  ["gateway", "Rust gateway", "Accept request"],
  ["redis", "Redis Stream", "Queue job"],
  ["worker", "Worker A", "Run inference"],
] as const;
const captions = {
  client: "The client sends a prompt.",
  gateway: "The gateway assigns a job ID.",
  queued: "Redis holds the job while KEDA starts a worker.",
  running: "Worker A starts processing the queued prompt.",
  idle: "The client fetches the result. Workers scale to zero.",
};

export const Arch: React.FC<{ dur: number }> = ({ dur }) => {
  const t = useCurrentFrame() / FPS;
  const { phase, title, jobId } = requestAt(t);
  const done = phase === "idle";
  const color = done ? C.ok : C.flight;
  const step = lin(t, 0.42, 0.56) + lin(t, 1.5, 0.6) + lin(t, 4.1, 0.7);
  const x = 165 + 450 * step * (1 - lin(t, 6.4, 0.82));
  const detail = phase in captions ? captions[phase as keyof typeof captions] : "";
  return (
    <Scene dur={dur} index={2} name="architecture">
      <div style={{ fontSize: 84, fontWeight: 800, letterSpacing: -2 }}>{title}</div>
      <div style={{ position: "relative", marginTop: 104, height: 424 }}>
        {stations.map(([icon, label, sub], i) => {
          const active = Math.abs(x - (165 + i * 450)) < 150;
          const status = done && i === 0 ? "Result ready" : i === 3 ? workerState(t) : sub;
          return (
            <div key={icon} style={{ position: "absolute", left: i * 450 - 30, width: 390, textAlign: "center" }}>
              <Icon name={done && !i ? "result" : icon} color={active ? color : C.dim} />
              <div style={{ fontSize: 50, fontWeight: 800, marginTop: 10, color: active ? color : C.ink }}>{label}</div>
              <div style={{ fontFamily: MONO, fontSize: 32, marginTop: 6, color: C.dim }}>{status}</div>
            </div>
          );
        })}
        <svg width={1680} height={100} style={{ position: "absolute", top: 256 }}>
          <path d="M165 50H1515" stroke={C.rule} strokeWidth={8} />
          <path d={`M${done ? 1515 : 165} 50H${x}`} stroke={color} strokeWidth={8} />
          {stations.map(([icon], i) => <circle key={icon} cx={165 + 450 * i} cy={50} r={16} fill={done || i <= step ? color : C.dim} />)}
        </svg>
        <Ticket x={x} y={306} color={color} id={phase === "client" ? "POST" : jobId} />
      </div>
      <div style={{ fontSize: 51, fontWeight: 800, color }}>{detail}</div>
    </Scene>
  );
};

const workerState = (t: number) => {
  if (t < 3.7 || t > 7.28) return "0 replicas";
  if (t < 4.72) return "Starting…";
  return t < 6.4 ? "Run inference" : "Finished";
};
