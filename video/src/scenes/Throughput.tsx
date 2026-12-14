import React from "react";
import { interpolate } from "remotion";
import data from "../data.json";
import timing from "../timing.json";
import { C, Head, Label, MONO, Num, prog, Scene, useSec, useTheme } from "../ui";

const T = data.throughput;
const EV = timing.ev.throughput;
const W = 1000;
const H = 470;
const maxY = Math.max(...T.map((r) => r.tokens_per_s.value));
const lx = (c: number): number => (Math.log2(c) / Math.log2(32)) * W;
const ly = (v: number): number => H - (v / maxY) * H;
const pts = T.map((r) => ({ x: lx(r.concurrency.value), y: ly(r.tokens_per_s.value) }));

export const Throughput: React.FC<{ dur: number }> = ({ dur }) => {
  const t = useSec();
  const th = useTheme();
  const stopTimes = EV.stops;
  const at = Math.min(Math.max(t, stopTimes[0]), stopTimes[stopTimes.length - 1]);
  const mx = interpolate(at, stopTimes, pts.map((p) => p.x));
  const my = interpolate(at, stopTimes, pts.map((p) => p.y));
  const reached = stopTimes.filter((stop) => stop <= at).length - 1;
  const sample = T[reached];
  const badge = prog(t, EV.badge, 0.5);
  const path = pts.slice(0, reached + 1).map((p, i) => `${i ? "L" : "M"}${p.x},${p.y}`).join(" ");
  const reqs = sample.concurrency.value;
  return (
    <Scene dur={dur} index={7} name="throughput">
      <Head size={72}>Batching on one warm L4 GPU</Head>
      <div style={{ display: "flex", gap: 60, marginTop: 26, opacity: 1 - prog(t, EV.p50, 0.24) }}>
        <svg width={W + 120} height={H + 150} style={{ overflow: "visible" }}>
          <g transform="translate(60,30)">
            <line x1={0} y1={H} x2={W} y2={H} stroke={th.fg} strokeWidth={4} />
            <path d={`${path} L${mx},${my}`} fill="none" stroke={C.ok} strokeWidth={10} />
            {pts.map((p, i) => (
              <g key={i} opacity={prog(t, stopTimes[i] - 0.15, 0.2)}>
                <circle cx={p.x} cy={p.y} r={12} fill={C.ok} />
                <text x={p.x - (i === pts.length - 1 ? 65 : 0)} y={p.y - (i === pts.length - 1 ? 0 : 50)} fill={th.fg} fontFamily={MONO} fontSize={34} textAnchor={i === pts.length - 1 ? "end" : "middle"}>
                  {T[i].tokens_per_s.display}
                </text>
                <line x1={p.x} y1={p.y} x2={p.x} y2={H} stroke={th.rule} strokeWidth={3} strokeDasharray="6 8" />
                <text x={p.x} y={H + 52} fill={th.dim} fontFamily={MONO} fontSize={36} textAnchor="middle">
                  {T[i].concurrency.display}
                </text>
              </g>
            ))}
            <circle cx={mx} cy={my} r={22} fill={C.ok} />
            <circle cx={mx} cy={my} r={44} fill="none" stroke={C.ok} strokeWidth={4} opacity={0.4} />
            <text x={W / 2} y={H + 112} fill={th.dim} fontFamily={MONO} fontSize={28} textAnchor="middle" letterSpacing={1.5}>
              CONCURRENT REQUESTS
            </text>
          </g>
        </svg>
        <div style={{ flex: 1 }}>
          <Label>Measured tokens / s</Label>
          <div style={{ marginTop: 6 }}>
            <Num size={122} color={C.ok}>
              {sample.tokens_per_s.display}
            </Num>
          </div>
          <div style={{ marginTop: 20, display: "grid", gridTemplateColumns: "repeat(8, 1fr)", gap: 6, width: 360 }}>
            {Array.from({ length: 32 }, (_, i) => (
              <div key={i} style={{ aspectRatio: "1", background: i < reqs ? C.flight : "rgba(107,102,91,0.2)" }} />
            ))}
          </div>
          <div style={{ marginTop: 14 }}>
            <Label size={24}>{reqs} {reqs === 1 ? "request" : "requests"} in flight</Label>
          </div>
          <div
            style={{
              marginTop: 22,
              opacity: badge,
              transform: `scale(${1 + (1 - badge) * 0.4})`,
              transformOrigin: "0 50%",
            }}
          >
            <Num size={116} color={C.burn}>
              ×{data.throughput_speedup.display}
            </Num>
          </div>
        </div>
      </div>
      {t >= EV.p50 && <BatchLatency t={t} />}
    </Scene>
  );
};

// Keep concurrency in the same order as the first chart. Time is measured
// on the warm GPU here, separate from the next-burst experiment.
const BatchLatency = ({ t }: { t: number }) => {
  const enter = prog(t, EV.p50, 0.36);
  return (
    <div style={{
      position: "absolute", left: 120, top: 205, width: 1680, height: 690, background: C.ink,
      boxSizing: "border-box", padding: "42px 60px", color: C.paper, opacity: enter, transform: `translateY(${(1 - enter) * 72}px)`,
    }}>
      <div style={{ display: "flex", justifyContent: "space-between", fontSize: 42, fontWeight: 800 }}>
        <span>Concurrent requests</span><span>Median latency</span>
      </div>
      {T.map((sample, i) => {
        const fill = prog(t, EV.p50 + 0.18 + 0.29 * i, 0.64);
        const color = i === 0 ? C.burn : i === T.length - 1 ? C.okOnInk : C.dimOnInk;
        return (
          <div key={sample.concurrency.value} style={{
            display: "grid", gridTemplateColumns: "160px 1fr 300px", gap: 32,
            alignItems: "center", height: 128, borderBottom: `2px solid ${C.ruleOnInk}`,
          }}>
            <Num size={64} color={C.paper}>{sample.concurrency.display}</Num>
            <div style={{ height: 58, width: `${100 * fill * sample.p50_ms.value / T[0].p50_ms.value}%`, background: color }} />
            <div style={{ textAlign: "right", opacity: fill }}>
              <Num size={72} color={color}>{sample.p50_ms.display} s</Num>
            </div>
          </div>
        );
      })}
    </div>
  );
};
