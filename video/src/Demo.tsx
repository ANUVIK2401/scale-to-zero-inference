import React from "react";
import { AbsoluteFill, interpolate, Sequence, useCurrentFrame } from "remotion";
import data from "./data.json";
import { C, MONO, prog, Scene, Title } from "./ui";

const S = 30; // fps
const SCENES = [
  { id: "hook", dur: 5 * S },
  { id: "problem", dur: 7 * S },
  { id: "arch", dur: 13 * S },
  { id: "reliability", dur: 15 * S },
  { id: "cold", dur: 16 * S },
  { id: "throughput", dur: 8 * S },
  { id: "cost", dur: 7 * S },
  { id: "end", dur: 7 * S },
] as const;
export const TOTAL_FRAMES = SCENES.reduce((a, s) => a + s.dur, 0);

const R = data.reliability;
const CR = data.cold_cloudrun;
const G = data.cold_gke;
const T = data.throughput;
const K = data.cost;

const Big: React.FC<{ children: React.ReactNode; color?: string; size?: number }> = ({
  children,
  color = C.text,
  size = 120,
}) => <span style={{ fontFamily: MONO, fontWeight: 700, fontSize: size, color }}>{children}</span>;

/* a. hook */
const Hook: React.FC<{ dur: number }> = ({ dur }) => (
  <Scene dur={dur} caption="An async LLM platform that scales GPUs to zero and never drops a job.">
    <div style={{ display: "flex", flexDirection: "column", justifyContent: "center", height: "100%", gap: 50 }}>
      <Title size={104}>
        LLM inference that costs <span style={{ color: C.green }}>$0</span> when idle.
      </Title>
      <Title size={104} at={60} color={C.green}>
        {R.lost_total.display} of {R.jobs_total.display} jobs lost.
      </Title>
    </div>
  </Scene>
);

/* b. problem */
const Problem: React.FC<{ dur: number }> = ({ dur }) => {
  const f = useCurrentFrame();
  const burn = Math.floor(interpolate(f, [0, dur], [0, 99], { extrapolateRight: "clamp" }));
  const items = [
    { t: "Idle GPUs burn money", c: C.amber, at: 10 },
    { t: "Scale to zero: cold starts", c: C.blue, at: 60 },
    { t: "Scale to zero: lost jobs", c: C.red, at: 110 },
  ];
  return (
    <Scene dur={dur} caption="Keeping GPUs warm wastes money. Scaling to zero risks slow starts and dropped work.">
      <Title size={80}>The problem</Title>
      <div style={{ display: "flex", gap: 40, marginTop: 70 }}>
        {items.map((it, i) => {
          const p = prog(f, it.at, 24);
          return (
            <div
              key={it.t}
              style={{
                flex: 1,
                background: C.panel,
                border: `2px solid ${it.c}`,
                borderRadius: 24,
                padding: 44,
                height: 380,
                opacity: p,
                transform: `translateY(${(1 - p) * 50}px)`,
                display: "flex",
                flexDirection: "column",
                justifyContent: "space-between",
              }}
            >
              <div style={{ fontSize: 54, fontWeight: 800, color: it.c, lineHeight: 1.15 }}>{it.t}</div>
              <div style={{ fontFamily: MONO, fontSize: 40, color: C.dim }}>
                {i === 0 ? `GPU util 0%  ${"$".repeat(1 + (burn % 6))}` : i === 1 ? "first token: minutes" : "jobs die with workers"}
              </div>
            </div>
          );
        })}
      </div>
    </Scene>
  );
};

/* c. architecture */
const Box: React.FC<{ x: number; y: number; w: number; title: string; sub: string; color: string; p: number }> = ({
  x,
  y,
  w,
  title,
  sub,
  color,
  p,
}) => (
  <div
    style={{
      position: "absolute",
      left: x,
      top: y,
      width: w,
      height: 170,
      background: C.panel,
      border: `3px solid ${color}`,
      borderRadius: 20,
      padding: "22px 24px",
      opacity: p,
      transform: `scale(${0.9 + 0.1 * p})`,
    }}
  >
    <div style={{ fontSize: 38, fontWeight: 800 }}>{title}</div>
    <div style={{ fontFamily: MONO, fontSize: 25, color: C.dim, marginTop: 10, lineHeight: 1.3 }}>{sub}</div>
  </div>
);

const Arch: React.FC<{ dur: number }> = ({ dur }) => {
  const f = useCurrentFrame();
  const midY = 250;
  const nodes = [
    { x: 0, w: 220, t: "Client", s: "POST /jobs", c: C.dim },
    { x: 270, w: 280, t: "Rust gateway", s: "Tokio, Axum", c: C.blue },
    { x: 600, w: 310, t: "Redis Stream", s: "consumer group", c: C.amber },
    { x: 960, w: 280, t: "Rust workers", s: "pull, ack", c: C.blue },
  ];
  const backs = [
    { y: 20, t: "GKE CPU", s: "KEDA scales 0 to N", c: C.green },
    { y: 480, t: "Cloud Run L4", s: "vLLM, min 0", c: C.green },
  ];
  const bx = 1330;
  // dot path: through node centers, then fork to both backends
  const xs = [110, 410, 755, 1100, 1400];
  const t0 = 150;
  const seg = 40;
  const dotX = interpolate(f, xs.map((_, i) => t0 + i * seg), xs, {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const fork = prog(f, t0 + 3 * seg, seg);
  const dotOn = f >= t0 && f < t0 + 5 * seg + 40;
  return (
    <Scene dur={dur} caption="Jobs queue in Redis Streams. Workers pull them and run on either backend.">
      <Title size={64}>Architecture</Title>
      <div style={{ position: "relative", marginTop: 40, height: 660 }}>
        <div
          style={{
            position: "absolute",
            left: 110,
            top: midY + 84,
            height: 4,
            width: 1000 * prog(f, 20, 100),
            background: C.line,
          }}
        />
        {nodes.map((n, i) => (
          <Box key={n.t} x={n.x} y={midY} w={n.w} title={n.t} sub={n.s} color={n.c} p={prog(f, 10 + i * 18, 20)} />
        ))}
        {backs.map((b, i) => (
          <Box key={b.t} x={bx} y={b.y} w={350} title={b.t} sub={b.s} color={b.c} p={prog(f, 90 + i * 18, 20)} />
        ))}
        {dotOn &&
          [-1, 1].map((dir) => (
            <div
              key={dir}
              style={{
                position: "absolute",
                left: dotX - 18,
                top: midY + 68 + dir * fork * 230,
                width: 36,
                height: 36,
                borderRadius: 18,
                background: C.green,
                boxShadow: `0 0 30px ${C.green}`,
              }}
            />
          ))}
      </div>
    </Scene>
  );
};

/* d. reliability */
const Reliability: React.FC<{ dur: number }> = ({ dur }) => {
  const f = useCurrentFrame();
  const n = R.kill_jobs.value;
  const kill = 100;
  const reclaim = 170;
  const finish = 260;
  const workers = [0, 1, 2];
  const killed = f >= kill && f < reclaim + 30;
  const flash = interpolate(f, [kill, kill + 8, kill + 30], [0, 1, 0], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const badges = f >= 280;
  // pending dots on the killed worker turn amber until reclaimed, then finish
  const dotColor = (i: number, w: number, doneAt: number): string => {
    if (w === 1 && f >= kill && f < reclaim && doneAt >= kill) return C.amber;
    const at = w === 1 && doneAt >= kill ? Math.max(doneAt, reclaim + (i % 30)) : doneAt;
    return f >= at ? C.green : C.blue;
  };
  const done = Array.from({ length: n }, (_, i) => dotColor(i, i % 3, 20 + (i / n) * (finish - 40))).filter(
    (c) => c === C.green,
  ).length;
  return (
    <Scene
      dur={dur}
      caption={
        badges
          ? `Four fault runs, ${R.jobs_total.display} jobs: ${R.lost_total.display} lost.`
          : "Workers are killed mid-job. Pending jobs are reclaimed and redelivered."
      }
    >
      {!badges ? (
        <div style={{ display: "flex", gap: 60, height: "100%" }}>
          <div style={{ flex: 1.3, display: "flex", flexWrap: "wrap", gap: 10, alignContent: "center" }}>
            {Array.from({ length: n }, (_, i) => {
              const appear = prog(f, i * 0.4, 10);
              const w = i % 3;
              const doneAt = 20 + (i / n) * (finish - 40);
              const col = dotColor(i, w, doneAt);
              return (
                <div
                  key={i}
                  style={{ width: 26, height: 26, borderRadius: 13, background: col, opacity: appear }}
                />
              );
            })}
          </div>
          <div style={{ flex: 1, display: "flex", flexDirection: "column", justifyContent: "center", gap: 26 }}>
            <div style={{ display: "flex", gap: 20 }}>
              {workers.map((w) => {
                const dead = w === 1 && killed;
                return (
                  <div
                    key={w}
                    style={{
                      flex: 1,
                      height: 130,
                      borderRadius: 18,
                      border: `3px solid ${dead ? C.red : C.blue}`,
                      background: dead ? `rgba(255,77,109,${0.25 + flash * 0.6})` : C.panel,
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "center",
                      fontSize: 34,
                      fontWeight: 800,
                      color: dead ? C.red : C.text,
                    }}
                  >
                    {dead ? "killed" : `worker ${w + 1}`}
                  </div>
                );
              })}
            </div>
            {[
              ["Done", `${done} / ${n}`, C.text],
              ["Lost", R.kill_lost.display, C.green],
              ["Duplicates", R.kill_duplicates.display, C.green],
            ].map(([k, v, c]) => (
              <div
                key={k}
                style={{
                  display: "flex",
                  justifyContent: "space-between",
                  background: C.panel,
                  borderRadius: 18,
                  padding: "18px 30px",
                  fontSize: 50,
                  fontWeight: 800,
                }}
              >
                <span>{k}</span>
                <span style={{ fontFamily: MONO, color: c }}>{v}</span>
              </div>
            ))}
          </div>
        </div>
      ) : (
        <div style={{ display: "flex", flexDirection: "column", justifyContent: "center", height: "100%", gap: 40 }}>
          <div style={{ display: "flex", gap: 28 }}>
            {R.runs.map((r, i) => {
              const p = prog(f, 285 + i * 14, 20);
              return (
                <div
                  key={r.label}
                  style={{
                    flex: 1,
                    background: C.panel,
                    border: `2px solid ${C.green}`,
                    borderRadius: 22,
                    padding: 30,
                    height: 250,
                    opacity: p,
                    transform: `translateY(${(1 - p) * 60}px)`,
                  }}
                >
                  <div style={{ fontSize: 38, fontWeight: 800, lineHeight: 1.2, height: 100 }}>{r.label}</div>
                  <div style={{ fontFamily: MONO, fontSize: 40, color: C.green, marginTop: 30 }}>
                    {r.lost.display} of {r.jobs.display} lost
                  </div>
                </div>
              );
            })}
          </div>
          <div style={{ textAlign: "center", opacity: prog(f, 360, 20) }}>
            <Big color={C.green} size={150}>
              {R.lost_total.display} of {R.jobs_total.display} lost
            </Big>
          </div>
        </div>
      )}
    </Scene>
  );
};

/* e. cold start */
const Bar: React.FC<{ label: string; value: string; frac: number; color: string; p: number }> = ({
  label,
  value,
  frac,
  color,
  p,
}) => (
  <div style={{ marginBottom: 34 }}>
    <div style={{ fontSize: 34, fontWeight: 600, color: C.dim, marginBottom: 10 }}>{label}</div>
    <div style={{ display: "flex", alignItems: "center", gap: 24 }}>
      <div style={{ height: 70, width: 1250 * frac * p, background: color, borderRadius: 12 }} />
      <span style={{ fontSize: 56, fontWeight: 800, fontVariantNumeric: "tabular-nums", opacity: p }}>{value}</span>
    </div>
  </div>
);

const Cold: React.FC<{ dur: number }> = ({ dur }) => {
  const f = useCurrentFrame();
  const part = f < 170 ? 0 : f < 330 ? 1 : 2;
  const captions = [
    "Cloud Run L4: enqueue to first token, median of 5 valid trials.",
    "Baked image skips the download. Eager mode skips compile and graph capture.",
    "GKE CPU: a baked image plus image streaming cut cold start too.",
  ];
  const max = Math.max(...CR.phases.map((p) => p.baseline.value));
  return (
    <Scene dur={dur} caption={captions[part]}>
      {part === 0 && (
        <>
          <Title size={64}>Cold start, Cloud Run L4</Title>
          <div style={{ marginTop: 60 }}>
            <Bar label="Baseline (weights from Hugging Face)" value={`${CR.baseline_ms.display} s`} frac={1} color={C.amber} p={prog(f, 10, 40)} />
            <Bar
              label="Best (baked image, eager)"
              value={`${CR.best_ms.display} s`}
              frac={CR.best_ms.value / CR.baseline_ms.value}
              color={C.green}
              p={prog(f, 50, 40)}
            />
          </div>
          <div style={{ opacity: prog(f, 95, 20), marginTop: 10 }}>
            <Big color={C.green} size={110}>
              {CR.pct_faster.display}% faster
            </Big>
          </div>
        </>
      )}
      {part === 1 && (
        <>
          <Title size={60} at={170}>
            Where the time goes (median seconds per phase)
          </Title>
          <div style={{ marginTop: 40 }}>
            {CR.phases.map((ph, i) => {
              const p = prog(f, 180 + i * 10, 30);
              return (
                <div key={ph.name} style={{ display: "flex", alignItems: "center", marginBottom: 22, opacity: p }}>
                  <div style={{ width: 330, fontSize: 36, fontWeight: 600 }}>{ph.name}</div>
                  <div style={{ flex: 1 }}>
                    <div style={{ display: "flex", alignItems: "center", gap: 16 }}>
                      <div style={{ height: 30, width: 900 * (ph.baseline.value / max) * p, background: C.amber, borderRadius: 6 }} />
                      <span style={{ fontFamily: MONO, fontSize: 30 }}>{ph.baseline.display}</span>
                    </div>
                    <div style={{ display: "flex", alignItems: "center", gap: 16, marginTop: 6 }}>
                      <div
                        style={{
                          height: 30,
                          width: ph.best.value === null ? 0 : 900 * ((ph.best.value as number) / max) * p,
                          minWidth: ph.best.value === null ? 0 : 6,
                          background: C.green,
                          borderRadius: 6,
                        }}
                      />
                      <span style={{ fontFamily: MONO, fontSize: 30, color: C.green }}>{ph.best.display}</span>
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
          <div style={{ fontSize: 30, color: C.dim }}>
            <span style={{ color: C.amber }}>■</span> baseline &nbsp; <span style={{ color: C.green }}>■</span> best
            setup &nbsp; (phases overlap, so they do not sum)
          </div>
        </>
      )}
      {part === 2 && (
        <>
          <Title size={64} at={330}>
            Cold start, GKE CPU
          </Title>
          <div style={{ marginTop: 60 }}>
            <Bar label="Stock image, model fetched at start" value={`${G.baseline_ms.display} s`} frac={1} color={C.amber} p={prog(f, 340, 40)} />
            <Bar
              label="Baked image + image streaming"
              value={`${G.best_ms.display} s`}
              frac={G.best_ms.value / G.baseline_ms.value}
              color={C.green}
              p={prog(f, 375, 40)}
            />
          </div>
          <div style={{ opacity: prog(f, 410, 20), marginTop: 10 }}>
            <Big color={C.green} size={110}>
              {G.pct_faster.display}% faster
            </Big>
          </div>
        </>
      )}
    </Scene>
  );
};

/* f. throughput */
const Throughput: React.FC<{ dur: number }> = ({ dur }) => {
  const f = useCurrentFrame();
  const W = 1300;
  const H = 520;
  const maxY = Math.max(...T.map((t) => t.tokens_per_s.value));
  const lx = (c: number): number => (Math.log2(c) / Math.log2(32)) * W;
  const ly = (v: number): number => H - (v / maxY) * H;
  const pts = T.map((t) => [lx(t.concurrency.value), ly(t.tokens_per_s.value)] as const);
  const d = pts.map((p, i) => `${i ? "L" : "M"}${p[0]},${p[1]}`).join(" ");
  const draw = prog(f, 15, 120);
  return (
    <Scene dur={dur} caption="Batching on one L4 GPU: more concurrent requests, far more tokens per second.">
      <Title size={64}>Throughput on one L4</Title>
      <svg width={W + 300} height={H + 120} style={{ marginTop: 30, overflow: "visible" }}>
        <g transform="translate(120,20)">
          <line x1={0} y1={H} x2={W} y2={H} stroke={C.line} strokeWidth={3} />
          <path d={d} fill="none" stroke={C.green} strokeWidth={8} pathLength={1} strokeDasharray={1} strokeDashoffset={1 - draw} />
          {pts.map((p, i) => {
            const on = prog(f, 15 + i * 35, 15);
            return (
              <g key={i} opacity={on}>
                <circle cx={p[0]} cy={p[1]} r={14} fill={C.green} />
                <text x={p[0]} y={p[1] - 32} fill={C.text} fontFamily={MONO} fontSize={40} fontWeight={700} textAnchor={i === 0 ? "start" : "end"} dx={i === 0 || i === pts.length - 1 ? 0 : -24}>
                  {T[i].tokens_per_s.display}
                </text>
                <text x={p[0]} y={H + 60} fill={C.dim} fontFamily={MONO} fontSize={34} textAnchor="middle">
                  {T[i].concurrency.display}
                </text>
              </g>
            );
          })}
          <text x={W / 2} y={H + 110} fill={C.dim} fontSize={30} textAnchor="middle" fontFamily="inherit">
            concurrent requests
          </text>
          <text x={-20} y={-10} fill={C.dim} fontSize={30} fontFamily="inherit">
            tokens/s
          </text>
        </g>
      </svg>
    </Scene>
  );
};

/* g. cost */
const Cost: React.FC<{ dur: number }> = ({ dur }) => {
  const f = useCurrentFrame();
  return (
    <Scene dur={dur} caption="All GPU experiments ran on free trial credit. Cost is computed, not billed.">
      <div style={{ display: "flex", flexDirection: "column", justifyContent: "center", height: "100%", gap: 70 }}>
        <div style={{ opacity: prog(f, 5, 20) }}>
          <Big size={110}>{K.gpu_hours.display} GPU hours</Big>
          <div style={{ fontSize: 46, color: C.dim, marginTop: 10 }}>
            <span style={{ fontFamily: MONO, color: C.green, fontWeight: 700 }}>${K.usd.display}</span> computed on free
            trial credit
          </div>
        </div>
        <div style={{ display: "flex", gap: 40, opacity: prog(f, 60, 20) }}>
          {[
            ["Second burst, warm", K.warm_burst2_p50_ms.display, C.green],
            ["Second burst, after scale to zero", K.cold_burst2_p50_ms.display, C.amber],
          ].map(([k, v, c]) => (
            <div key={k} style={{ flex: 1, background: C.panel, borderRadius: 22, padding: 36, border: `2px solid ${c}` }}>
              <div style={{ fontSize: 36, color: C.dim, fontWeight: 600 }}>{k}, p50</div>
              <Big color={c} size={96}>
                {v} s
              </Big>
            </div>
          ))}
        </div>
      </div>
    </Scene>
  );
};

/* h. end card */
const End: React.FC<{ dur: number }> = ({ dur }) => (
  <Scene dur={dur} caption="Every number traces to a results file in the repo.">
    <div style={{ display: "flex", flexDirection: "column", justifyContent: "center", height: "100%", gap: 36 }}>
      <Title size={92}>Scale-to-Zero LLM Inference Platform</Title>
      <Title size={56} at={15} color={C.dim}>
        Anuvik Thota
      </Title>
      <Title size={46} at={30} color={C.green}>
        <span style={{ fontFamily: MONO }}>github.com/ANUVIK2401/scale-to-zero-inference</span>
      </Title>
    </div>
  </Scene>
);

const VIEWS: Record<(typeof SCENES)[number]["id"], React.FC<{ dur: number }>> = {
  hook: Hook,
  problem: Problem,
  arch: Arch,
  reliability: Reliability,
  cold: Cold,
  throughput: Throughput,
  cost: Cost,
  end: End,
};

export const Demo: React.FC = () => {
  let from = 0;
  return (
    <AbsoluteFill style={{ background: C.bg }}>
      {SCENES.map((s) => {
        const V = VIEWS[s.id];
        const el = (
          <Sequence key={s.id} from={from} durationInFrames={s.dur}>
            <V dur={s.dur} />
          </Sequence>
        );
        from += s.dur;
        return el;
      })}
    </AbsoluteFill>
  );
};
