import React from "react";
import data from "../data.json";
import timing from "../timing.json";
import { C, Head, Label, MONO, Num, Scene, lin, prog, useSec } from "../ui";
import { Icon } from "./Arch";

const M = data.hybrid;
const Lane = ({ lane, clock }: { lane: "chat" | "batch"; clock: number }) => {
  const batch = lane === "batch";
  const jobs = M.timeline[lane];
  const color = batch ? C.flightOnInk : C.okOnInk;
  const done = jobs.filter((r) => r.done <= clock).length;
  const pending = jobs.some((r) => r.at <= clock && clock < r.done);
  const [start, ready, stop, restart, reloaded, finalStop] = M.lifecycle;
  const off = clock < start || clock >= finalStop || (clock >= stop && clock < restart);
  const waking = clock < ready || (clock >= restart && clock < reloaded);
  const state = off ? "Scaled to zero" : waking ? "Loading model" : pending ? "Processing" : "Idle · still warm";
  return (
    <div
      style={{
        display: "grid",
        gridTemplateColumns: "360px 650px 230px 1fr",
        alignItems: "center",
        height: 242,
        borderTop: `2px solid ${C.ruleOnInk}`,
      }}
    >
      <div>
        <div style={{ fontSize: 57, fontWeight: 800 }}>{batch ? "Batch jobs" : "Live chat"}</div>
        <Label size={26}>{batch ? "2 bursts of 50" : "Every 14.3 s"}</Label>
      </div>
      <div style={{ display: "grid", gridTemplateColumns: "repeat(20, 22px)", gap: 8 }}>
        {jobs.map((r, i) => (
          <div
            key={i}
            style={{
              height: 22,
              borderRadius: batch ? 3 : 12,
              background: clock >= r.done ? color : clock >= r.at ? C.paper : C.ruleOnInk,
            }}
          />
        ))}
      </div>
      <div>
        <Num color={color} size={57}>
          {done}
        </Num>
        <Num size={32}>/100</Num>
      </div>
      <div style={{ color }}>
        <div style={{ opacity: !batch || !off ? 1 : 0.15 }}>
          <Icon name="worker" color={color} />
        </div>
        <div style={{ fontSize: 40, fontWeight: 800 }}>{batch ? state : "Always warm"}</div>
      </div>
    </div>
  );
};

export const Routing: React.FC<{ dur: number }> = ({ dur }) => {
  const t = useSec();
  // Slow down both cold starts and compress the idle gap.
  const clock = 150 * lin(t, 0.4, 2) + 930 * lin(t, 2.4, 2)
    + 120 * lin(t, 4.4, 2) + 240 * lin(t, 6.4, 1.1);
  return (
    <Scene dur={dur} index={8} name="Hybrid test · Cloud Run L4" dark>
      <Head size={76}>Keep chat warm. Shut down idle GPUs.</Head>
      <div style={{ display: "flex", justifyContent: "space-between", margin: "36px 0 16px" }}>
        <Label>24 min · variable speed</Label>
        <Label color={C.paper}>White = pending · Color = done</Label>
        <Label color={C.paper}>
          {String(Math.floor(clock / 60)).padStart(2, "0")}:{String(Math.floor(clock % 60)).padStart(2, "0")}
        </Label>
      </div>
      <div style={{ height: 6, width: `${clock / 14.4}%`, background: C.paper }} />
      <Lane lane="chat" clock={clock} />
      <Lane lane="batch" clock={clock} />
      <div style={{ fontSize: 36, marginTop: 16, color: C.dimOnInk }}>
        The model ships inside the server image. Both runs used eager mode.
      </div>
    </Scene>
  );
};

export const Batch: React.FC<{ dur: number }> = ({ dur }) => {
  const t = useSec();
  return (
    <Scene dur={dur} index={9} name="Time to completion">
      <Head size={72}>What if the model ships with the server?</Head>
      <div style={{ display: "grid", gridTemplateColumns: "640px 1fr", marginTop: 85 }}>
        <div style={{ opacity: prog(t, 0.15, 0.48) }}>
          <Label size={32}>100 chat replies</Label>
          <div style={{ marginTop: 38 }}>
            <Num size={106} color={C.ok}>
              {M.chat_ms.display} ms
            </Num>
          </div>
          <div style={{ fontSize: 45, fontWeight: 800 }}>p50 response</div>
          <div style={{ fontSize: 37, marginTop: 28 }}>95th percentile · {M.chat_p95.display} ms</div>
        </div>
        <div style={{ borderLeft: `3px solid ${C.rule}`, paddingLeft: 66, opacity: prog(t, 0.2, 0.4) }}>
          <Label size={32}>100 on-demand jobs · two cold starts</Label>
          {[
            ["Batch metric", "Download", "Baked"],
            ["p50", M.old_median + " s", M.median + " s"],
            ["95th percentile", M.old_p95 + " s", M.cold_p95 + " s"],
          ].map(([name, a, b], i) => (
            <div
              key={name}
              style={{
                display: "grid",
                gridTemplateColumns: "1fr 245px 260px",
                marginTop: 35,
                borderBottom: i === 0 ? `2px solid ${C.rule}` : undefined,
                paddingBottom: 12,
                opacity: prog(t, 0.35 + i * 0.56, 0.42),
                fontSize: i ? 44 : 32,
                fontWeight: i ? 800 : 500,
                color: i === 2 ? C.flight : C.ink,
              }}
            >
              <div>{name}</div>
              {[a, b].map((v, k) => (
                <div key={k} style={{ textAlign: "right", fontFamily: MONO }}>
                  {v}
                </div>
              ))}
            </div>
          ))}
        </div>
      </div>
      <div
        style={{
          marginTop: 74,
          borderTop: `3px solid ${C.rule}`,
          paddingTop: 24,
          fontSize: 42,
          opacity: prog(t, 4.4, 0.5),
        }}
      >
        {M.improvement}% lower batch p50 (nearest rank) · Previous chat p50 {M.old_chat} ms, p95 {M.old_chat_p95} ms.
      </div>
    </Scene>
  );
};

const TimeBar = ({ hybrid, t }: { hybrid: boolean; t: number }) => {
  const ev = timing.ev.cost;
  const reveal = prog(t, hybrid ? ev.hybrid : ev.baseline, 0.8);
  const total = hybrid ? M.hybrid_min : M.baseline_min;
  return (
    <div style={{ marginTop: 46, opacity: reveal }}>
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "baseline",
          fontSize: 47,
          fontWeight: 800,
        }}
      >
        <span>{hybrid ? "Warm chat + on-demand batch" : "Both GPUs warm · same workload"}</span>
        <Num size={51}>{total.display} GPU-min</Num>
      </div>
      <div style={{ display: "flex", height: 54, marginTop: 14, background: C.ruleOnInk }}>
        <div
          style={{ width: `${((100 * M.chat_min.value) / M.baseline_min.value) * reveal}%`, background: C.okOnInk }}
        />
        <div
          style={{
            width: `${((100 * (total.value - M.chat_min.value)) / M.baseline_min.value) * reveal}%`,
            background: C.flightOnInk,
          }}
        />
      </div>
    </div>
  );
};

export const Cost: React.FC<{ dur: number }> = ({ dur }) => {
  const t = useSec();
  return (
    <Scene dur={dur} index={10} name="Cloud Monitoring · Billable instance time" dark>
      <Head size={73}>How much GPU time did we save?</Head>
      <div style={{ display: "flex", gap: 50, marginTop: 38 }}>
        <Label color={C.okOnInk}>Shared chat</Label>
        <Label color={C.flightOnInk}>Batch</Label>
        <Label>{M.observed} min metered · {M.off} min confirmed off</Label>
      </div>
      <TimeBar hybrid={false} t={t} />
      <TimeBar hybrid t={t} />
      <div
        style={{
          marginTop: 38,
          fontSize: 74,
          fontWeight: 800,
          color: C.okOnInk,
          opacity: prog(t, timing.ev.cost.saving, 0.5),
        }}
      >
        {M.reduction.display}% less billable GPU time
        <div style={{ fontSize: 36, marginTop: 12, color: C.paper }}>
          Batch alone used {M.batch_pct}% less. Chat stayed warm throughout.
        </div>
      </div>
    </Scene>
  );
};
