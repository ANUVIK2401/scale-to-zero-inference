import { loadFont as loadInter } from "@remotion/google-fonts/Inter";
import { loadFont as loadMono } from "@remotion/google-fonts/JetBrainsMono";
import React from "react";
import { AbsoluteFill, Easing, interpolate, useCurrentFrame } from "remotion";

export const SANS = loadInter("normal", { weights: ["400", "600", "800"], subsets: ["latin"] }).fontFamily;
export const MONO = loadMono("normal", { weights: ["500", "700"], subsets: ["latin"] }).fontFamily;

export const C = {
  bg: "#07090d",
  panel: "#11161f",
  line: "#273041",
  text: "#f4f7fb",
  dim: "#9aa6b8",
  green: "#3ee6a0",
  red: "#ff4d6d",
  amber: "#ffb547",
  blue: "#5cb4ff",
};

export const ease = Easing.bezier(0.16, 1, 0.3, 1);

/** 0..1 progress between two frames, eased and clamped. */
export const prog = (f: number, start: number, dur: number): number =>
  interpolate(f, [start, start + dur], [0, 1], { easing: ease, extrapolateLeft: "clamp", extrapolateRight: "clamp" });

export const Scene: React.FC<{ caption: string; children: React.ReactNode; dur: number }> = ({
  caption,
  children,
  dur,
}) => {
  const f = useCurrentFrame();
  const out = interpolate(f, [dur - 10, dur], [1, 0], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  const inn = prog(f, 0, 12);
  return (
    <AbsoluteFill style={{ background: C.bg, fontFamily: SANS, color: C.text, opacity: Math.min(out, inn) }}>
      <AbsoluteFill
        style={{
          backgroundImage: `radial-gradient(${C.line} 1px, transparent 1px)`,
          backgroundSize: "48px 48px",
          opacity: 0.35,
        }}
      />
      <AbsoluteFill style={{ padding: "80px 120px 200px" }}>{children}</AbsoluteFill>
      <div
        style={{
          position: "absolute",
          left: 0,
          right: 0,
          bottom: 56,
          display: "flex",
          justifyContent: "center",
        }}
      >
        <div
          style={{
            background: "rgba(0,0,0,0.78)",
            border: `1px solid ${C.line}`,
            borderRadius: 14,
            padding: "16px 32px",
            fontSize: 38,
            fontWeight: 600,
            maxWidth: 1600,
            textAlign: "center",
            transform: `translateY(${(1 - prog(f, 4, 16)) * 20}px)`,
            opacity: prog(f, 4, 16),
          }}
        >
          {caption}
        </div>
      </div>
    </AbsoluteFill>
  );
};

export const Title: React.FC<{ children: React.ReactNode; at?: number; size?: number; color?: string }> = ({
  children,
  at = 0,
  size = 72,
  color = C.text,
}) => {
  const f = useCurrentFrame();
  const p = prog(f, at, 20);
  return (
    <div
      style={{
        fontSize: size,
        fontWeight: 800,
        letterSpacing: -1.5,
        lineHeight: 1.1,
        color,
        opacity: p,
        transform: `translateY(${(1 - p) * 30}px)`,
      }}
    >
      {children}
    </div>
  );
};
