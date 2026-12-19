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
              transform: `scale(${interpolate(sp, [0, 1], [1.6, 1])}) translateY(${interpolate(sp, [0, 1], [-10, 0])}px)`,
              textShadow: "0 4px 0 rgba(0,0,0,0.35), 0 8px 26px rgba(0,0,0,0.65)",
              WebkitTextStroke: last ? `2px ${accent}` : undefined,
            }}>{w}</span>
          );
        })}
      </div>
    </div>
  );
};

/* Result reveal: kicker + dish name with a shine sweep and a one-time sparkle burst */
const RevealCard: React.FC<{ title: string; t: number; at: number; fps: number; width: number; height: number; font: string; accent: string }> = ({ title, t, at, fps, width, height, font, accent }) => {
  const rel = t - at;
  if (rel < 0 || rel > 3.0) return null;
  const sp = spring({ frame: Math.round(rel * fps), fps, config: { damping: 14, stiffness: 160 } });
  const out = interpolate(rel, [2.5, 3.0], [1, 0], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  const shine = interpolate(rel, [0.35, 1.25], [-40, 140], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  const vertical = height > width;
  const cx = width / 2, cy = Math.round(height * (vertical ? 0.17 : 0.15)) + 40;
  const burst = interpolate(rel, [0.15, 1.0], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  return (
    <>
      {Array.from({ length: 10 }).map((_, i) => {
        const ang = (i / 10) * Math.PI * 2;
        const r = 40 + burst * (vertical ? 210 : 260);
        const s = 10 * (1 - burst) + 2;
        return <div key={i} style={{ position: "absolute", left: cx + Math.cos(ang) * r - s / 2, top: cy + Math.sin(ang) * r * 0.55 - s / 2, width: s, height: s,
          transform: "rotate(45deg)", background: i % 2 ? "#FDE68A" : "#FFFFFF", opacity: (1 - burst) * 0.9 }} />;
      })}
      <div style={{ position: "absolute", top: Math.round(height * (vertical ? 0.13 : 0.11)), left: 0, right: 0, display: "flex", flexDirection: "column", alignItems: "center",
        opacity: out * sp, transform: `scale(${interpolate(sp, [0, 1], [0.85, 1])})` }}>
        <div style={{ fontFamily: "Poppins", fontWeight: 700, fontSize: vertical ? 18 : 16, letterSpacing: 5, color: "#111827", background: "#FBBF24", padding: "4px 14px", borderRadius: 999, marginBottom: 10 }}>
          THE RESULT
        </div>
        <div style={{ position: "relative", overflow: "hidden", padding: "2px 10px" }}>
          <div style={{ fontFamily: font, fontWeight: 700, fontSize: vertical ? 50 : 48, color: "#FFFFFF", textAlign: "center", lineHeight: 1.05, maxWidth: width * 0.86, textShadow: "0 4px 22px rgba(0,0,0,0.7)" }}>
            {title}
          </div>
          <div style={{ position: "absolute", top: 0, bottom: 0, left: `${shine}%`, width: "30%", transform: "skewX(-20deg)",
            background: "linear-gradient(90deg, rgba(255,255,255,0) 0%, rgba(255,255,255,0.45) 50%, rgba(255,255,255,0) 100%)" }} />
        </div>
        <div style={{ width: interpolate(sp, [0, 1], [0, 140]), height: 3, marginTop: 10, borderRadius: 2, background: `linear-gradient(90deg, ${accent}, #FBBF24)` }} />
      </div>
    </>
  );
};

/* Small accent sticker (emoji) that pops, floats up and fades */
const Sticker: React.FC<{ emoji: string; t: number; at: number; fps: number; side: number; width: number; height: number }> = ({ emoji, t, at, fps, side, width, height }) => {
  const rel = t - at;
  if (rel < 0 || rel > 1.5) return null;
  const sp = spring({ frame: Math.round(rel * fps), fps, config: { damping: 9, stiffness: 240 } });
  const out = interpolate(rel, [1.1, 1.5], [1, 0], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  const y = interpolate(rel, [0, 1.5], [0, -36]);
  return (
    <div style={{ position: "absolute", top: Math.round(height * 0.46) + y, [side ? "right" : "left"]: Math.round(width * 0.09),
      fontSize: 64, opacity: out, transform: `scale(${sp}) rotate(${side ? 8 : -8}deg)`, filter: "drop-shadow(0 6px 10px rgba(0,0,0,0.35))" } as React.CSSProperties}>
      {emoji}
    </div>
  );
};


/* ---------------- Catchy pack ---------------- */
const clamp01 = (v: number) => Math.max(0, Math.min(1, v));

/* "YOU'LL NEED" ingredient rundown: chips pop in one by one */
const IngredientRundown: React.FC<{ items: { emoji: string; text: string }[]; t: number; at: number; fps: number; width: number; height: number; accent: string }> = ({ items, t, at, fps, width, height, accent }) => {
  const rel = t - at;
  const total = 1.0 + items.length * 0.2 + 1.2;
  if (rel < 0 || rel > total) return null;
  const out = interpolate(rel, [total - 0.4, total], [1, 0], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  const vertical = height > width;
  const head = spring({ frame: Math.round(rel * fps), fps, config: { damping: 12, stiffness: 220 } });
  return (
    <div style={{ position: "absolute", top: Math.round(height * (vertical ? 0.36 : 0.3)), left: 0, right: 0, display: "flex", flexDirection: "column", alignItems: "center", opacity: out }}>
      <div style={{ fontFamily: "Poppins", fontWeight: 800, fontSize: vertical ? 22 : 20, letterSpacing: 4, color: "#111827", background: "#FBBF24", padding: "6px 18px", borderRadius: 999,
        transform: `scale(${interpolate(head, [0, 1], [0.4, 1])}) rotate(${interpolate(head, [0, 1], [-6, 0])}deg)`, boxShadow: "0 8px 22px rgba(0,0,0,0.35)" }}>
        YOU'LL NEED
      </div>
      <div style={{ display: "flex", flexWrap: "wrap", justifyContent: "center", gap: "10px 12px", maxWidth: width * 0.9, marginTop: 14 }}>
        {items.map((it, i) => {
          const f = Math.round((rel - 0.25 - i * 0.2) * fps);
          const sp = f >= 0 ? spring({ frame: f, fps, config: { damping: 9, stiffness: 260, mass: 0.6 } }) : 0;
          return (
            <div key={i} style={{ opacity: f >= 0 ? 1 : 0, transform: `scale(${interpolate(sp, [0, 1], [0.2, 1])}) rotate(${interpolate(sp, [0, 1], [i % 2 ? 10 : -10, 0])}deg)`,
              display: "flex", alignItems: "center", gap: 8, background: "rgba(255,251,240,0.97)", borderRadius: 999, padding: "8px 16px",
              boxShadow: "0 8px 20px rgba(0,0,0,0.35)", borderBottom: `4px solid ${accent}` }}>
              {it.emoji ? <span style={{ fontSize: vertical ? 30 : 26 }}>{it.emoji}</span> : null}
              <span style={{ fontFamily: "Poppins", fontWeight: 700, fontSize: vertical ? 24 : 21, color: "#1F2937" }}>{it.text}</span>
            </div>
          );
        })}
      </div>
    </div>
  );
};

/* Big step numeral that punches in with speed rays at the start of each step */
const StepNumeral: React.FC<{ n: number; t: number; at: number; fps: number; width: number; height: number; accent: string }> = ({ n, t, at, fps, width, height, accent }) => {
  const rel = t - at;
  if (rel < 0 || rel > 0.95) return null;
  const vertical = height > width;
  const sp = spring({ frame: Math.round(rel * fps), fps, config: { damping: 8, stiffness: 300, mass: 0.7 } });
  const out = interpolate(rel, [0.55, 0.95], [1, 0], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  const grow = interpolate(rel, [0.55, 0.95], [1, 1.5], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  const size = vertical ? 150 : 120;
  const cy = Math.round(height * (vertical ? 0.27 : 0.25));
  const rays = interpolate(rel, [0, 0.5], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  return (
    <>
      {Array.from({ length: 12 }).map((_, i) => {
        const ang = (i / 12) * Math.PI * 2;
        const r0 = size * 0.62 + rays * 30, r1 = r0 + 34 * (1 - rays) + 10;
        return <div key={i} style={{ position: "absolute", left: width / 2 + Math.cos(ang) * r0, top: cy + Math.sin(ang) * r0, width: r1 - r0, height: 5, borderRadius: 3,
          background: i % 2 ? "#FDE68A" : "#FFFFFF", transformOrigin: "0 50%", transform: `rotate(${ang}rad)`, opacity: out * (1 - rays * 0.4) }} />;
      })}
      <div style={{ position: "absolute", left: width / 2 - size / 2, top: cy - size / 2, width: size, height: size, borderRadius: "50%", display: "flex", alignItems: "center", justifyContent: "center",
        background: `radial-gradient(circle at 35% 30%, #FDBA74, ${accent})`, border: "6px solid #FFFFFF", boxShadow: "0 14px 34px rgba(0,0,0,0.45)",
        opacity: out, transform: `scale(${interpolate(sp, [0, 1], [0.1, 1]) * grow}) rotate(${interpolate(sp, [0, 1], [-25, 0])}deg)` }}>
        <span style={{ fontFamily: "Anton, Poppins", fontWeight: 900, fontSize: size * 0.62, color: "#FFFFFF", textShadow: "0 4px 0 rgba(0,0,0,0.25)", lineHeight: 1 }}>{n}</span>
      </div>
    </>
  );
};


export const NaniKitchenReel: React.FC<ReelOverlayProps> = (props) => {
  const {
    title = "",
    subtitle = "",
    titleFontFamily = "DM Serif Display",
    accent = "#EA580C",
    themes = {},
    phrases = [],
    steps = [],
    chips = [],
    sectionCuts = [],
    vfx = { level: "subtle", particles: "none", lightLeaks: true, progressBar: true },
    showStepBadges = true,
    showTitle = true,
    showOutro = true,
    outroText = "Made with Nani's Kitchen AI",
    fonts = [],
    reel = {},
  } = props;
  useFonts(fonts);
  const frame = useCurrentFrame();
  const { fps, width, height, durationInFrames } = useVideoConfig();
  const t = frame / fps;
  const totalSec = durationInFrames / fps;
  const vertical = height > width;
  const fallbackTheme: Theme = {
    fontFamily: "Montserrat", fontWeight: 800, text: "#FFFFFF", highlight: "#FBBF24", bg: "pill", bgColor: "rgba(15,23,42,0.72)",
    stroke: 0, shadow: true, upper: false, animation: "karaoke_pop", fontSizePx: vertical ? 48 : 42, position: "bottom",
  };

  const phrase = phrases.find((p) => t >= p.start && t < p.end) || null;
  const th = phrase ? themes[phrase.section] || themes["PROCESS"] || fallbackTheme : fallbackTheme;

  // Caption vertical placement inside Instagram / YouTube safe zones
  const pos = th.position || "bottom";
  const capStyle: React.CSSProperties =
    pos === "top"
      ? { top: Math.round(height * (vertical ? 0.17 : 0.1)) }
      : pos === "middle"
      ? { top: "50%", transform: "translateY(-50%)" }
      : { bottom: Math.round(height * (vertical ? 0.235 : 0.085)) };

  // Title card
  const headline = (reel.headline || "").trim();
  const hookEnd = reel.hookEnd || 0;
  const headlineUntil = headline ? Math.max(2.3, hookEnd + 0.7) : 0;
  const titleStart = headline ? headlineUntil - 0.1 : hookEnd > 0 ? hookEnd : 0;
  const introLine = (reel.introLine || "").trim();
  const titleDur = titleStart + (introLine ? 4.2 : 2.6);
  const titleIn = spring({ frame: Math.max(0, frame - Math.round(titleStart * fps)), fps, config: { damping: 18, stiffness: 120 } });
  const titleOut = interpolate(t, [titleDur - 0.5, titleDur], [1, 0], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  const inTitle = t >= titleStart && t < titleDur;

  // Step lower-third: visible for the first 2.6s of each step only (less clutter)
  const step = steps.find((s) => t >= s.start && t < Math.min(s.end, s.start + 2.6)) || null;
  const stepF = step ? Math.round((t - step.start) * fps) : 0;
  const stepIn = step ? spring({ frame: stepF, fps, config: { damping: 16, stiffness: 170 } }) : 0;
  const stepOut = step ? interpolate(t, [Math.min(step.end, step.start + 2.6) - 0.35, Math.min(step.end, step.start + 2.6)], [1, 0], { extrapolateLeft: "clamp", extrapolateRight: "clamp" }) : 0;
  const stageLabel = (s: Step) => {
    if (s.label) return s.label;
    const st = s.stage.toUpperCase();
    if (st.includes("FUNNY") || st.includes("JOKE")) return "NANI MOMENT";
    if (st.includes("TASTE")) return "TASTE TEST";
    if (st.includes("TIP") || st.includes("SECRET")) return "CHEF'S TIP";
    if (st.includes("HOOK")) return "TODAY";
    return `STEP ${s.index}`;
  };

  // Ingredient chip
  const inReveal = reel.showcaseStart != null && t >= (reel.showcaseStart || 0) && t < (reel.showcaseStart || 0) + 3.2;
  const rundownAt = reel.ingredientsAt ?? titleDur + 0.2;
  const inRundown = (reel.catchLevel || "off") !== "off" && (reel.ingredients || []).length > 0 && t >= rundownAt - 0.2 && t < rundownAt + 1.0 + Math.min(6, (reel.ingredients || []).length) * 0.2 + 1.2;
  const chip = inRundown ? null : (showTitle && title && t < titleDur) || (headline && t < headlineUntil) || inReveal ? null : chips.find((c) => t >= c.t && t < c.t + 2.2) || null;
  const chipF = chip ? Math.round((t - chip.t) * fps) : 0;
  const chipIn = chip ? spring({ frame: chipF, fps, config: { damping: 13, stiffness: 220 } }) : 0;
  const chipOut = chip ? interpolate(t, [chip.t + 1.8, chip.t + 2.2], [1, 0], { extrapolateLeft: "clamp", extrapolateRight: "clamp" }) : 0;

  // Outro
  const outroStart = Math.max(0, totalSec - 2.4);
  const outroP = showOutro && totalSec > 6 ? interpolate(t, [outroStart, outroStart + 0.5], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" }) : 0;
  const inOutro = outroP > 0.01;

  const catchOn = (reel.catchLevel || "off") !== "off";
  const progressPct = Math.min(100, (frame / Math.max(1, durationInFrames - 1)) * 100);

  return (
    <AbsoluteFill style={{ backgroundColor: "transparent" }}>
      <Particles kind={vfx.particles} t={t} width={width} height={height} level={vfx.level} />
      {vfx.lightLeaks && sectionCuts.map((c, i) => <LightLeak key={i} t={t} at={c} />)}

      {vfx.progressBar && (
        <div style={{ position: "absolute", top: 0, left: 0, width: "100%", height: 4, backgroundColor: "rgba(255,255,255,0.18)" }}>
          <div style={{ width: `${progressPct}%`, height: "100%", background: `linear-gradient(90deg, ${accent}, #FBBF24)` }} />
          {(reel.stepMarks || []).map((m, i) => (
            <div key={i} style={{ position: "absolute", left: `${(m / Math.max(0.1, totalSec)) * 100}%`, top: 0, width: 3, height: "100%", background: "rgba(15,23,42,0.75)" }} />
          ))}
        </div>
      )}

      {/* Hook headline */}
      {headline && t < headlineUntil && (
        <HookHeadline text={headline} t={t} fps={fps} until={headlineUntil} width={width} height={height} font={(themes["HOOK"] || fallbackTheme).fontFamily} accent={accent} />
      )}

      {/* Catchy pack */}
      {catchOn && (reel.ingredients || []).length > 0 && (
        <IngredientRundown items={(reel.ingredients || []).slice(0, 6)} t={t} at={reel.ingredientsAt ?? titleDur + 0.2} fps={fps} width={width} height={height} accent={accent} />
      )}
      {catchOn && (reel.stepNums || []).map((sn, i) => (
        <StepNumeral key={`sn${i}`} n={sn.n} t={t} at={sn.t + 0.05} fps={fps} width={width} height={height} accent={accent} />
      ))}
      {catchOn && (reel.stepNums || []).map((sn, i) => {
        const o = interpolate(t, [sn.t - 0.02, sn.t + 0.04, sn.t + 0.2], [0, 0.28, 0], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
        return o > 0.001 ? <AbsoluteFill key={`cp${i}`} style={{ backgroundColor: `rgba(255,255,255,${o})` }} /> : null;
      })}

      {/* Flash cut out of the cold open */}
      {(reel.flashes || []).map((ft, i) => {
        const o = interpolate(t, [ft - 0.06, ft, ft + 0.16], [0, 0.6, 0], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
        return o > 0.001 ? <AbsoluteFill key={`fl${i}`} style={{ backgroundColor: `rgba(255,255,255,${o})` }} /> : null;
      })}

      {/* Result reveal */}
      {reel.showcaseStart != null && title && (
        <RevealCard title={title} t={t} at={(reel.showcaseStart || 0) + 0.15} fps={fps} width={width} height={height} font={titleFontFamily} accent={accent} />
      )}

      {/* Accent stickers */}
      {vfx.level !== "none" && (reel.stickers || []).map((st, i) => (
        <Sticker key={`st${i}`} emoji={st.emoji} t={t} at={st.t} fps={fps} side={i % 2} width={width} height={height} />
      ))}

      {/* Title card */}
      {showTitle && title && inTitle && (
        <div
          style={{
            position: "absolute",
            top: Math.round(height * (vertical ? 0.14 : 0.12)),
            left: 0,
            right: 0,
            display: "flex",
            flexDirection: "column",
            alignItems: "center",
            opacity: titleOut * interpolate(titleIn, [0, 1], [0, 1]),
            transform: `translateY(${interpolate(titleIn, [0, 1], [18, 0])}px)`,
          }}
        >
          <div style={{ fontFamily: "Poppins", fontWeight: 600, fontSize: vertical ? 20 : 18, letterSpacing: 4, color: "#FDE68A", textShadow: "0 2px 8px rgba(0,0,0,0.6)", marginBottom: 6 }}>
            {(subtitle || "NANI'S KITCHEN").toUpperCase()}
          </div>
          <div
            style={{
              fontFamily: titleFontFamily,
              fontWeight: 700,
              fontSize: vertical ? 54 : 52,
              color: "#FFFFFF",
              textAlign: "center",
              lineHeight: 1.05,
              maxWidth: width * 0.86,
              textShadow: "0 4px 22px rgba(0,0,0,0.65)",
            }}
          >
            {title}
          </div>
          <div style={{ width: interpolate(titleIn, [0, 1], [0, 120]), height: 3, marginTop: 12, borderRadius: 2, background: `linear-gradient(90deg, ${accent}, #FBBF24)` }} />
          {introLine && (
            <div style={{ fontFamily: "Poppins", fontWeight: 600, fontSize: vertical ? 24 : 22, color: "#FFF7E6", textAlign: "center", lineHeight: 1.3,
              maxWidth: width * 0.8, marginTop: 14, padding: "8px 16px", borderRadius: 12, background: "rgba(15,23,42,0.45)",
              textShadow: "0 2px 10px rgba(0,0,0,0.6)",
              opacity: interpolate(t, [titleStart + 0.5, titleStart + 0.9], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" }) }}>
              {introLine}
            </div>
          )}
        </div>
      )}

      {/* Step lower-third */}
      {showStepBadges && step && !inOutro && t >= titleDur - 0.2 && !(reel.showcaseStart != null && t >= reel.showcaseStart) && (
        <div
          style={{
            position: "absolute",
            top: Math.round(height * (vertical ? 0.085 : 0.07)),
            left: 28,
            opacity: stepOut,
            transform: `translateX(${interpolate(stepIn, [0, 1], [-60, 0])}px)`,
            display: "flex",
            flexDirection: "column",
            gap: 4,
            maxWidth: width * 0.7,
          }}
        >
          <div style={{ alignSelf: "flex-start", fontFamily: "Poppins", fontWeight: 700, fontSize: 15, letterSpacing: 2.5, color: "#111827", background: "#FBBF24", padding: "3px 10px", borderRadius: 6 }}>
            {stageLabel(step)}
            {step.stage.toUpperCase().includes("STEP") && step.total > 1 ? ` / ${step.total}` : ""}
          </div>
          <div style={{ fontFamily: titleFontFamily, fontWeight: 700, fontSize: vertical ? 30 : 28, color: "#FFFFFF", textShadow: "0 3px 12px rgba(0,0,0,0.7)", lineHeight: 1.1 }}>
            {step.title}
          </div>
        </div>
      )}

      {/* Ingredient chip */}
      {chip && !inOutro && (
        <div
          style={{
            position: "absolute",
            top: Math.round(height * (vertical ? 0.2 : 0.16)),
            right: 28,
            opacity: chipOut,
            transform: `scale(${interpolate(chipIn, [0, 1], [0.6, 1])})`,
            fontFamily: "Poppins",
            fontWeight: 700,
            fontSize: vertical ? 22 : 20,
            color: "#1F2937",
            background: "rgba(255,251,240,0.95)",
            padding: "6px 14px",
            borderRadius: 999,
            boxShadow: "0 6px 18px rgba(0,0,0,0.3)",
            borderLeft: `5px solid ${accent}`,
          }}
        >
          + {chip.text.length > 24 ? chip.text.slice(0, 23).trim() + "…" : chip.text}
        </div>
      )}

      {/* Captions */}
      {phrase && (
        <div style={{ position: "absolute", left: 0, right: 0, display: "flex", justifyContent: "center", ...capStyle }}>
          <CaptionBlock p={phrase} th={th} t={t} fps={fps} width={width} />
        </div>
      )}

      {/* Outro CTA: keeps the finished dish visible (no full-screen dim) */}
      {inOutro && (
        <div style={{ position: "absolute", left: 0, right: 0, bottom: Math.round(height * (vertical ? 0.36 : 0.2)), display: "flex", flexDirection: "column", alignItems: "center", gap: 10,
          opacity: outroP, transform: `translateY(${interpolate(outroP, [0, 1], [22, 0])}px)` }}>
          <div style={{ display: "flex", alignItems: "center", gap: 12, background: "rgba(255,251,240,0.96)", borderRadius: 999, padding: "12px 26px",
            boxShadow: "0 10px 30px rgba(0,0,0,0.35)", borderLeft: `6px solid ${accent}` }}>
            <span style={{ fontFamily: "Poppins", fontWeight: 700, fontSize: vertical ? 28 : 24, color: "#1F2937" }}>{outroText}</span>
          </div>
        </div>
      )}
    </AbsoluteFill>
  );
};
