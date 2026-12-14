import React from "react";
import data from "../data.json";
import timing from "../timing.json";
import { C, Label, MONO, Num, prog, rng, Scene, useSec } from "../ui";

const R = data.reliability;
const EV = timing.ev.reliability;
const COLS = 20;
const LEAD = 2.2;
const FILL = 1.6;
const NAMES = ["Pod kill", "Scale-down", "VM deletion", "Cloud Run update"];
const COLOR = {
  idle: C.ruleOnInk,
  flight: C.flightOnInk,
  pending: C.burn,
  done: C.okOnInk,
};

// The timeline illustrates redelivery. Only the final counts are measurements.
const panels = R.runs.map((run, index) => {
  const random = rng(100 + index);
  const fault = EV.faults[index];
  const cells = Array.from({ length: run.jobs.value }, (_, i) => {
    const arrival = fault - LEAD + (i / run.jobs.value) * FILL;
    const normal = arrival + 0.5 + random() * 2.4;
    const retry = fault + 0.9 + random() * 0.8;
    return { arrival, finish: normal > fault ? retry : normal };
  });
  return { fault, cells, run, name: NAMES[index] };
});

type PanelData = (typeof panels)[number];
type Phase = keyof typeof COLOR;

const phaseAt = (cell: PanelData["cells"][number], fault: number, t: number): Phase => {
  if (t < cell.arrival) return "idle";
  if (t >= cell.finish) return "done";
  return t >= fault ? "pending" : "flight";
};

const panelAt = (panel: PanelData, t: number) => {
  const states = panel.cells.map((cell) => phaseAt(cell, panel.fault, t));
  const count = states.filter((phase) => phase === "done").length;
  const complete = count === panel.cells.length;
  const started = t >= panel.fault - LEAD;
  const failed = t >= panel.fault;
  const color = complete ? COLOR.done : failed ? COLOR.pending : started ? COLOR.flight : C.dimOnInk;
  const status = complete ? `${panel.run.lost.display} lost` : failed ? "Retrying" : started ? "Running" : "Waiting";
  return { ...panel, states, count, color, status, started, complete };
};

const Panel = ({ panel, t }: { panel: ReturnType<typeof panelAt>; t: number }) => {
  const { fault, states, name, run, count, color, status, started, complete } = panel;
  const impact = t < fault ? 0 : 1 - prog(t, fault, 0.55);
  const lift = started ? prog(t, fault - LEAD, 0.32) - prog(t, fault + 1.7, 0.42) : 0;
  return (
    <div style={{ width: 390, transform: `translateY(${-10 * lift}px)` }}>
      <div style={{ height: 6, background: C.ruleOnInk, marginBottom: 22 }}>
        <div style={{ height: "100%", width: `${100 * prog(t, fault - LEAD, 0.55)}%`, background: color }} />
      </div>
      <div style={{ fontSize: 40, fontWeight: 800, color: started ? C.paper : C.dimOnInk }}>{name}</div>
      <div style={{ lineHeight: 1.25, marginTop: 10, marginBottom: 20 }}>
        <Num size={62} color={color}>{count}</Num>
        <Num size={40} color={started ? C.paper : C.dimOnInk}> / {run.jobs.display}</Num>
      </div>
      <div style={{ display: "grid", gridTemplateColumns: `repeat(${COLS}, 1fr)`, gap: 4 }}>
        {states.map((state, i) => (
          <div key={i} style={{
            aspectRatio: "1", background: COLOR[state], borderRadius: 2,
            transform: state === "pending" ? `scale(${1 + impact * 0.2})` : undefined,
          }} />
        ))}
      </div>
      <div style={{ fontFamily: MONO, fontSize: 32, fontWeight: 700, color, marginTop: 18 }}>
        {complete ? "✓ " : ""}{status}
      </div>
    </div>
  );
};

const Legend = () => (
  <div style={{ display: "flex", flexWrap: "wrap", columnGap: 48, rowGap: 20, alignItems: "center" }}>
    {([["Running", COLOR.flight], ["Pending retry", COLOR.pending], ["Completed", COLOR.done]] as const).map(([label, color]) => (
      <div key={label} style={{ display: "flex", alignItems: "center", gap: 14 }}>
        <div style={{ width: 25, height: 25, background: color }} />
        <Label size={26} color={C.paper}>{label}</Label>
      </div>
    ))}
    <div style={{ marginLeft: "auto" }}>
      <Label size={24}>Illustrated replay</Label>
    </div>
  </div>
);

const Score = ({ count, reveal }: { count: number; reveal: number }) => (
  <div style={{ display: "flex", alignItems: "center", flexWrap: "wrap", justifyContent: "space-between", gap: 30 }}>
    <div style={{ lineHeight: 1 }}>
      <Label size={30}>Jobs completed</Label>
      <div style={{ marginTop: 10 }}>
        <Num size={138} color={reveal > 0 ? C.okOnInk : C.paper}>{count}</Num>
        <Num size={74} color={C.dimOnInk}> / {R.jobs_total.display}</Num>
      </div>
    </div>
    <div style={{ position: "relative", width: 780 }}>
      <div style={{ fontSize: 66, fontWeight: 800, letterSpacing: -2, lineHeight: 1.06, opacity: 1 - reveal }}>
        {panels.length} failure tests<br />
        {R.runs[0].jobs.display} jobs per test
      </div>
      <div style={{
        position: "absolute", inset: 0, opacity: reveal, display: "flex", gap: 58,
        alignItems: "center", transform: `translateY(${(1 - reveal) * 24}px)`,
      }}>
        {[[R.lost_total.display, "lost"], [R.duplicates_total.display, "duplicates"]].map(([number, label]) => (
          <div key={label} style={{ display: "flex", gap: 16, alignItems: "baseline" }}>
            <Num size={124} color={C.okOnInk}>{number}</Num>
            <span style={{ fontSize: 56, fontWeight: 800 }}>{label}</span>
          </div>
        ))}
      </div>
    </div>
  </div>
);

export const Reliability: React.FC<{ dur: number }> = ({ dur }) => {
  const t = useSec();
  const current = panels.map((panel) => panelAt(panel, t));
  const completed = current.reduce((sum, panel) => sum + panel.count, 0);
  const reveal = prog(t, EV.slam, 0.4);
  return (
    <Scene dur={dur} index={4} name="reliability" dark>
      <Score count={completed} reveal={reveal} />
      <div style={{ display: "flex", flexWrap: "wrap", gap: 40, marginTop: 54, marginBottom: 44 }}>
        {current.map((panel) => <Panel key={panel.name} panel={panel} t={t} />)}
      </div>
      <Legend />
    </Scene>
  );
};
