import { loadFont as loadBricolage } from "@remotion/google-fonts/BricolageGrotesque";
import { loadFont as loadMono } from "@remotion/google-fonts/JetBrainsMono";
import React, { createContext, useContext } from "react";
import { AbsoluteFill, Easing, interpolate, useCurrentFrame } from "remotion";
import timing from "./timing.json";

export const DISPLAY = loadBricolage("normal", { weights: ["500", "800"], subsets: ["latin"] }).fontFamily;
export const MONO = loadMono("normal", { weights: ["500", "700"], subsets: ["latin"] }).fontFamily;

/** Semantic palette: burn = money wasted or fault, flight = work in progress, ok = done and safe. */
export const C = {
  paper: "#eee9dd",
  ink: "#15130f",
  inkSoft: "#26231c",
  dim: "#6b665b",
  dimOnInk: "#a39d8e",
  rule: "#cdc6b5",
  ruleOnInk: "#3a362d",
  burn: "#ff4b1f",
  flight: "#2447f5",
  flightOnInk: "#6f8bff",
  ok: "#08734e",
  okOnInk: "#2fd592",
};

export interface Theme {
  bg: string;
  fg: string;
  dim: string;
  rule: string;
  flight: string;
  ok: string;
}
export const LIGHT: Theme = { bg: C.paper, fg: C.ink, dim: C.dim, rule: C.rule, flight: C.flight, ok: C.ok };
export const DARK: Theme = { bg: C.ink, fg: C.paper, dim: C.dimOnInk, rule: C.ruleOnInk, flight: C.flightOnInk, ok: C.okOnInk };

const ThemeCtx = createContext<Theme>(LIGHT);
export const useTheme = (): Theme => useContext(ThemeCtx);

export const FPS = timing.fps;
export const ease = Easing.bezier(0.16, 1, 0.3, 1);

/** Design seconds per real second inside the current scene (real length / design length). */
const ClockCtx = createContext<number>(1);
export const ClockProvider = ClockCtx.Provider;

/**
 * Scene time in design seconds. Animations and timing.json events are written in design
 * time; a scene stretched to fit narration (scale > 1) plays proportionally slower.
 */
export const useSec = (): number => useCurrentFrame() / FPS / useContext(ClockCtx);

/** 0..1 progress between two times (seconds), eased and clamped. */
export const prog = (t: number, start: number, dur: number): number =>
  interpolate(t, [start, start + dur], [0, 1], { easing: ease, extrapolateLeft: "clamp", extrapolateRight: "clamp" });

/** 0..1 linear progress between two times (seconds). */
export const lin = (t: number, start: number, dur: number): number =>
  interpolate(t, [start, start + dur], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });

/** Seeded PRNG so every frame is a pure function of time. */
export const rng = (seed: number): (() => number) => {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
};

/** A short, decaying shake used on impacts. */
export const shake = (t: number, at: number, amp = 14): number => {
  const d = t - at;
  if (d < 0 || d > 0.4) return 0;
  return Math.sin(d * 90) * amp * (1 - d / 0.4);
};

interface SceneProps {
  dur: number;
  index: number;
  name: string;
  dark?: boolean;
  children: React.ReactNode;
}

const GRAIN =
  "url(\"data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' width='240' height='240'><filter id='n'><feTurbulence type='fractalNoise' baseFrequency='.9' numOctaves='2' seed='4'/><feColorMatrix values='0 0 0 0 0  0 0 0 0 0  0 0 0 0 0  0 0 0 .55 0'/></filter><rect width='240' height='240' filter='url(%23n)'/></svg>\")";

export const Scene: React.FC<SceneProps> = ({ dur, index, name, dark = false, children }) => {
  const f = useCurrentFrame();
  const th = dark ? DARK : LIGHT;
  const push = 1 + 0.012 * (f / (dur * FPS));
  return (
    <ThemeCtx.Provider value={th}>
      <AbsoluteFill style={{ background: th.bg, fontFamily: DISPLAY, color: th.fg }}>
        <AbsoluteFill style={{ padding: "96px 120px 220px", transform: `scale(${push})`, transformOrigin: "30% 40%" }}>
          {children}
        </AbsoluteFill>
        <AbsoluteFill style={{ backgroundImage: GRAIN, opacity: dark ? 0.1 : 0.07, mixBlendMode: "multiply", pointerEvents: "none" }} />
        <div
          style={{
            position: "absolute",
            top: 44,
            left: 120,
            right: 120,
            display: "flex",
            justifyContent: "space-between",
            fontFamily: MONO,
            fontSize: 24,
            letterSpacing: 2,
            color: th.dim,
            textTransform: "uppercase",
          }}
        >
          <span>
            {String(index).padStart(2, "0")} / {name}
          </span>
          <span>scale-to-zero inference</span>
        </div>
      </AbsoluteFill>
    </ThemeCtx.Provider>
  );
};

interface NumProps {
  children: React.ReactNode;
  size: number;
  color?: string;
  weight?: 500 | 700;
}
export const Num: React.FC<NumProps> = ({ children, size, color, weight = 700 }) => {
  const th = useTheme();
  return (
    <span
      style={{
        fontFamily: MONO,
        fontWeight: weight,
        fontSize: size,
        color: color ?? th.fg,
        fontVariantNumeric: "tabular-nums",
        letterSpacing: -size * 0.03,
      }}
    >
      {children}
    </span>
  );
};

interface HeadProps {
  children: React.ReactNode;
  size?: number;
  at?: number;
  color?: string;
}
export const Head: React.FC<HeadProps> = ({ children, size = 96, at = 0, color }) => {
  const th = useTheme();
  const t = useSec();
  const p = prog(t, at, 0.5);
  return (
    <div
      style={{
        fontSize: size,
        fontWeight: 800,
        letterSpacing: -size * 0.03,
        lineHeight: 1.02,
        color: color ?? th.fg,
        opacity: at === 0 ? 1 : p,
        transform: `translateY(${(1 - p) * 12}px)`,
      }}
    >
      {children}
    </div>
  );
};

/** Small mono label. */
export const Label: React.FC<{ children: React.ReactNode; color?: string; size?: number }> = ({
  children,
  color,
  size = 28,
}) => {
  const th = useTheme();
  return (
    <span style={{ fontFamily: MONO, fontSize: size, letterSpacing: 1.5, textTransform: "uppercase", color: color ?? th.dim }}>
      {children}
    </span>
  );
};

export const STACK = ["Rust", "Tokio", "Axum", "Redis Streams", "KEDA", "GKE", "Cloud Run L4", "vLLM", "Terraform"];

/** The build stack as a row of chips; each chip fades in on a short stagger from `at`. */
export const StackStrip: React.FC<{ at?: number; size?: number }> = ({ at = 0, size = 24 }) => {
  const th = useTheme();
  const t = useSec();
  return (
    <div style={{ display: "flex", flexWrap: "wrap", gap: 12 }}>
      {STACK.map((s, i) => {
        const p = prog(t, at + i * 0.06, 0.3);
        return (
          <span
            key={s}
            style={{
              fontFamily: MONO,
              fontWeight: 700,
              fontSize: size,
              padding: "8px 16px",
              border: `2px solid ${th.rule}`,
              color: th.fg,
              opacity: p,
              transform: `translateY(${(1 - p) * 10}px)`,
            }}
          >
            {s}
          </span>
        );
      })}
    </div>
  );
};
