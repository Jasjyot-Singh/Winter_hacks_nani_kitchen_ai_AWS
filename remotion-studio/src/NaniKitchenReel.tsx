import React, { useEffect, useState } from "react";
import {
  AbsoluteFill,
  continueRender,
  delayRender,
  interpolate,
  spring,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";

/* ------------------------------------------------------------------ */
/* Types (all styling decisions are made in Python: style_library.py)  */
/* ------------------------------------------------------------------ */
export interface Word {
  w: string;
  s: number; // absolute timeline seconds
  e: number;
  em?: boolean; // emphasis (ingredient / key word)
}
export interface Phrase {
  start: number;
  end: number;
  words: Word[];
  section: string;
}
export interface Step {
  start: number;
  end: number;
  title: string;
  stage: string;
  index: number;
  total: number;
  section: string;
  label?: string;
}
export interface ReelGfx {
  headline?: string;
  introLine?: string; // one line of background under the dish name (plain recipe-story style)
  hookEnd?: number;
  showcaseStart?: number | null;
  cta?: string;
  stickers?: { t: number; emoji: string }[];
  flashes?: number[];
  template?: string;
  // "Catchy pack"
  tagline?: string;
  ingredients?: { emoji: string; text: string }[];
  ingredientsAt?: number;
  stepNums?: { t: number; n: number }[];
  moments?: number[];
  stepMarks?: number[];
  cta2?: string;
  catchLevel?: string; // max | standard | off
}
export interface Theme {
  fontFamily: string;
  fontWeight: number;
  text: string;
  highlight: string;
  bg: string; // none | pill | box | word_box | paper | glass
  bgColor: string;
  stroke: number;
  strokeColor?: string;
  shadow: boolean;
  upper: boolean;
  glow?: boolean;
  gradient?: string;
  animation: string;
  fontSizePx: number;
  position: string; // top | middle | bottom
}
export interface ReelOverlayProps {
  title: string;
  subtitle: string;
  titleFontFamily: string;
  accent: string;
  themes: Record<string, Theme>;
  phrases: Phrase[];
  steps: Step[];
  chips: { t: number; text: string }[];
  sectionCuts: number[];
  beats: number[];
  vfx: { level: string; particles: string; lightLeaks: boolean; progressBar: boolean };
  showStepBadges: boolean;
  showTitle: boolean;
  showOutro: boolean;
  outroText: string;
  fonts: { family: string; file: string; weight?: number; style?: string }[];
  durationSec: number;
  reel?: ReelGfx;
}

/* ------------------------------------------------------------------ */
/* Font loading from public/fonts                                      */
/* ------------------------------------------------------------------ */
const useFonts = (fonts: ReelOverlayProps["fonts"]) => {
  const [handle] = useState(() => delayRender("Loading caption fonts"));
  useEffect(() => {
    const jobs = (fonts || []).map((f) => {
      const face = new FontFace(f.family, `url(${staticFile("fonts/" + f.file)})`, {
        weight: f.weight ? String(f.weight) : "100 900",
        style: f.style || "normal",
      });
      return face
        .load()
        .then((loaded) => {
          (document.fonts as any).add(loaded);
        })
        .catch(() => undefined);
    });
    Promise.all(jobs).then(() => continueRender(handle));
  }, [fonts, handle]);
};

/* deterministic pseudo-random */
const rnd = (i: number, salt: number) => {
  const x = Math.sin(i * 127.1 + salt * 311.7) * 43758.5453;
  return x - Math.floor(x);
};

/* ------------------------------------------------------------------ */
/* Captions                                                            */
/* ------------------------------------------------------------------ */
const textShadowFor = (th: Theme) => {
  const parts: string[] = [];
  if (th.stroke > 0) {
    const c = th.strokeColor || "rgba(0,0,0,0.95)";
    const s = th.stroke / 2;
    parts.push(`${s}px ${s}px 0 ${c}`, `-${s}px ${s}px 0 ${c}`, `${s}px -${s}px 0 ${c}`, `-${s}px -${s}px 0 ${c}`, `0 ${s}px 0 ${c}`, `0 -${s}px 0 ${c}`);
  }
  if (th.shadow) parts.push("0 4px 14px rgba(0,0,0,0.55)");
  if (th.glow) parts.push(`0 0 18px ${th.highlight}`);
  return parts.join(", ") || "none";
};

const containerBg = (th: Theme): React.CSSProperties => {
  switch (th.bg) {
    case "pill":
      return { backgroundColor: th.bgColor, borderRadius: 22, padding: "12px 24px", boxShadow: "0 10px 30px rgba(0,0,0,0.35)" };
    case "box":
      return { backgroundColor: th.bgColor, borderRadius: 8, padding: "10px 20px" };
    case "glass":
      return {
        backgroundColor: th.bgColor,
        borderRadius: 22,
        padding: "12px 24px",
        border: "1px solid rgba(255,255,255,0.28)",
        boxShadow: "0 8px 32px rgba(0,0,0,0.25), inset 0 1px 0 rgba(255,255,255,0.25)",
        backdropFilter: "blur(10px)",
      };
    case "paper":
      return {
        background: `linear-gradient(175deg, ${th.bgColor} 0%, #F3E6CD 100%)`,
        borderRadius: 6,
        padding: "12px 24px",
        boxShadow: "0 6px 18px rgba(60,40,20,0.35)",
        transform: "rotate(-1.2deg)",
        border: "1px solid rgba(120,80,40,0.25)",
      };
    default:
      return { padding: "6px 12px" };
  }
};

const CaptionBlock: React.FC<{ p: Phrase; th: Theme; t: number; fps: number; width: number }> = ({ p, th, t, fps, width }) => {
  const rel = t - p.start;
  const relF = Math.max(0, Math.round(rel * fps));
  const outF = Math.max(0, Math.round((p.end - t) * fps));
  const sp = spring({ frame: relF, fps, config: { damping: 14, stiffness: 190 } });
  const fadeIn = interpolate(relF, [0, 4], [0, 1], { extrapolateRight: "clamp" });
  const fadeOut = interpolate(outF, [0, 4], [0, 1], { extrapolateRight: "clamp" });
  let opacity = Math.min(fadeIn, fadeOut);
  let transform = "none";
  let filter: string | undefined;

  switch (th.animation) {
    case "bounce_up":
      transform = `translateY(${interpolate(sp, [0, 1], [40, 0])}px) scale(${interpolate(sp, [0, 1], [0.85, 1])})`;
      break;
    case "slide_in":
      transform = `translateX(${interpolate(sp, [0, 1], [-90, 0])}px)`;
      break;
    case "zoom_punch":
      transform = `scale(${interpolate(sp, [0, 1], [1.28, 1])})`;
      break;
    case "rise_mask":
      transform = `translateY(${interpolate(sp, [0, 1], [26, 0])}px)`;
      break;
    case "blur_in":
      filter = `blur(${interpolate(relF, [0, 7], [8, 0], { extrapolateRight: "clamp" })}px)`;
      break;
    case "fade_soft":
      opacity = Math.min(interpolate(relF, [0, 7], [0, 1], { extrapolateRight: "clamp" }), interpolate(outF, [0, 7], [0, 1], { extrapolateRight: "clamp" }));
      break;
    case "karaoke_pop":
      transform = `scale(${interpolate(sp, [0, 1], [0.92, 1])})`;
      break;
    default:
      break;
  }

  const words = p.words;
  if (th.animation === "word_flash") {
    // one or two big words at a time, timed to speech
    let idx = 0;
    for (let i = 0; i < words.length; i++) if (t >= words[i].s - 0.02) idx = i;
    const chunkStart = idx - (idx % 2);
    const chunk = words.slice(chunkStart, chunkStart + 2);
    const lf = Math.max(0, Math.round((t - chunk[0].s) * fps));
    const pop = spring({ frame: lf, fps, config: { damping: 10, stiffness: 260 } });
    return (
      <div style={{ opacity, transform: `scale(${interpolate(pop, [0, 1], [0.8, 1])})`, ...containerBg(th) }}>
        <span style={{ fontFamily: th.fontFamily, fontWeight: th.fontWeight, fontSize: th.fontSizePx * 1.25, color: chunk.some((c) => c.em) ? th.highlight : th.text, textShadow: textShadowFor(th), textTransform: th.upper ? "uppercase" : "none" }}>
          {chunk.map((c) => c.w).join(" ")}
        </span>
      </div>
    );
  }

  return (
    <div
      style={{
        opacity,
        transform,
        filter,
        maxWidth: Math.round(width * 0.86),
        display: "flex",
        flexWrap: "wrap",
        justifyContent: "center",
        alignItems: "baseline",
        gap: `${Math.round(th.fontSizePx * 0.1)}px ${Math.round(th.fontSizePx * 0.3)}px`,
        ...containerBg(th),
      }}
    >
      {words.map((wd, i) => {
        const active = t >= wd.s - 0.03 && t <= wd.e + 0.05;
        const spoken = t > wd.e;
        const upcoming = t < wd.s - 0.03;
        let color = th.text;
        let wTransform = "none";
        let wOpacity = 1;
        let bg: string | undefined;
        if (th.animation === "karaoke_pop" || th.animation === "glow_pulse") {
          // Only the word being spoken is highlighted; key words keep the colour once said.
          if (active) {
            color = th.highlight;
            wTransform = "scale(1.08)";
          } else if (wd.em && spoken) color = th.highlight;
        } else if (th.animation === "highlight_sweep" || th.bg === "word_box") {
          if (active) {
            bg = th.bg === "word_box" ? th.bgColor : th.highlight;
            color = th.bg === "word_box" ? th.highlight : "#111827";
          }
        } else if (th.animation === "word_pop" || th.animation === "typewriter") {
          if (upcoming) wOpacity = th.animation === "typewriter" ? 0 : 0.0;
          const lf = Math.max(0, Math.round((t - wd.s) * fps));
          const ps = spring({ frame: lf, fps, config: { damping: 12, stiffness: 260 } });
          if (!upcoming && th.animation === "word_pop") wTransform = `translateY(${interpolate(ps, [0, 1], [10, 0])}px) scale(${interpolate(ps, [0, 1], [0.7, 1])})`;
          if (wd.em) color = th.highlight;
        } else {
          if (wd.em && (spoken || active)) color = th.highlight;
        }
        const gradient = th.gradient && !bg;
        return (
          <span
            key={i}
            style={{
              display: "inline-block",
              fontFamily: th.fontFamily,
              fontWeight: th.fontWeight,
              fontSize: th.fontSizePx,
              lineHeight: 1.18,
              letterSpacing: th.upper ? 0.5 : 0,
              textTransform: th.upper ? "uppercase" : "none",
              color: gradient ? "transparent" : color,
              backgroundImage: gradient ? th.gradient : undefined,
              WebkitBackgroundClip: gradient ? "text" : undefined,
              backgroundColor: bg,
              borderRadius: bg ? 8 : undefined,
              padding: bg ? "0 8px" : undefined,
              textShadow: gradient ? "none" : textShadowFor(th),
              filter: gradient ? "drop-shadow(0 3px 8px rgba(0,0,0,0.6))" : th.animation === "glow_pulse" && active ? `drop-shadow(0 0 10px ${th.highlight})` : undefined,
              transform: wTransform,
              opacity: wOpacity,
            }}
          >
            {wd.w}
          </span>
        );
      })}
    </div>
  );
};

/* ------------------------------------------------------------------ */
/* VFX                                                                 */
/* ------------------------------------------------------------------ */
const Particles: React.FC<{ kind: string; t: number; width: number; height: number; level: string }> = ({ kind, t, width, height, level }) => {
  if (!kind || kind === "none") return null;
  const count = level === "medium" ? 22 : 12;
  const els: React.ReactNode[] = [];
  for (let i = 0; i < count; i++) {
    const r1 = rnd(i, 1), r2 = rnd(i, 2), r3 = rnd(i, 3);
    if (kind === "snow") {
      const speed = 40 + r2 * 60;
      const y = ((r1 * height + t * speed) % (height + 40)) - 20;
      const x = r3 * width + Math.sin(t * 0.8 + i) * 18;
      const s = 3 + r2 * 4;
      els.push(<div key={i} style={{ position: "absolute", left: x, top: y, width: s, height: s, borderRadius: s, background: "rgba(255,255,255,0.75)", filter: "blur(0.6px)" }} />);
    } else if (kind === "steam") {
      const life = 6 + r2 * 4;
      const ph = ((t + r1 * life) % life) / life;
      const x = width * (0.3 + 0.4 * r3) + Math.sin(ph * 6 + i) * 20;
      const y = height * (0.78 - 0.5 * ph);
      const s = 60 + 90 * ph;
      const op = Math.sin(ph * Math.PI) * 0.10;
      els.push(<div key={i} style={{ position: "absolute", left: x - s / 2, top: y - s / 2, width: s, height: s, borderRadius: s, background: "radial-gradient(circle, rgba(255,255,255,0.9) 0%, rgba(255,255,255,0) 70%)", opacity: op, filter: "blur(8px)" }} />);
    } else if (kind === "bokeh") {
      const x = r1 * width + Math.sin(t * 0.25 + i) * 30;
      const y = r2 * height + Math.cos(t * 0.2 + i) * 30;
      const s = 30 + r3 * 70;
      const op = 0.05 + 0.06 * (0.5 + 0.5 * Math.sin(t * 0.7 + i));
      els.push(<div key={i} style={{ position: "absolute", left: x, top: y, width: s, height: s, borderRadius: s, background: "radial-gradient(circle, rgba(255,214,150,0.9) 0%, rgba(255,214,150,0) 70%)", opacity: op }} />);
    } else if (kind === "sparkle") {
      const tw = Math.max(0, Math.sin(t * (1.5 + r2) + i * 2));
      const x = r1 * width;
      const y = r3 * height * 0.6;
      const s = 4 + 6 * tw;
      els.push(<div key={i} style={{ position: "absolute", left: x, top: y, width: s, height: s, transform: "rotate(45deg)", background: "rgba(255,240,200,0.9)", opacity: tw * 0.35, filter: "blur(0.5px)" }} />);
    }
  }
  return <AbsoluteFill style={{ pointerEvents: "none" }}>{els}</AbsoluteFill>;
};

const LightLeak: React.FC<{ t: number; at: number }> = ({ t, at }) => {
  const d = t - at;
  if (d < -0.15 || d > 0.75) return null;
  const p = interpolate(d, [-0.15, 0.25, 0.75], [0, 1, 0], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  const x = interpolate(d, [-0.15, 0.75], [-20, 120]);
  return (
    <AbsoluteFill
      style={{
        background: `radial-gradient(ellipse 60% 80% at ${x}% 40%, rgba(255,170,80,0.55) 0%, rgba(255,120,60,0.18) 40%, rgba(255,120,60,0) 70%)`,
        opacity: p * 0.55,
      }}
    />
  );
};

/* ------------------------------------------------------------------ */
/* Main composition                                                    */
/* ------------------------------------------------------------------ */
/* ------------------------------------------------------------------ */
/* Hook headline: words slam in one by one (scroll-stopper)            */
/* ------------------------------------------------------------------ */
const HookHeadline: React.FC<{ text: string; t: number; fps: number; until: number; width: number; height: number; font: string; accent: string }> = ({ text, t, fps, until, width, height, font, accent }) => {
  const words = text.split(/\s+/).filter(Boolean);
  const outP = interpolate(t, [until - 0.35, until], [1, 0], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  const vertical = height > width;
  return (
    <div style={{ position: "absolute", top: Math.round(height * (vertical ? 0.3 : 0.26)), left: 0, right: 0, display: "flex", justifyContent: "center", opacity: outP }}>
      <div style={{ display: "flex", flexWrap: "wrap", justifyContent: "center", maxWidth: width * 0.88, gap: "4px 14px" }}>
        {words.map((w, i) => {
          const at = 0.12 + i * 0.16;
          const f = Math.round((t - at) * fps);
          const sp = f >= 0 ? spring({ frame: f, fps, config: { damping: 11, stiffness: 260, mass: 0.7 } }) : 0;
          const last = i === words.length - 1;
          return (
            <span key={i} style={{
              fontFamily: font, fontWeight: 900, fontSize: vertical ? 64 : 58, lineHeight: 1.02, letterSpacing: -0.5,
              color: last ? "#FBBF24" : "#FFFFFF", textTransform: "uppercase",
              opacity: f >= 0 ? 1 : 0, display: "inline-block",
