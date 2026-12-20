import React, { useEffect, useRef, useState } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import { Film, Sparkles, Images, Video, SlidersHorizontal, Mic, SendHorizontal, MessagesSquare, ChevronDown, Check } from 'lucide-react';
import { api, lastError, DEFAULT_CONFIG } from './api.js';
import { C, Markdown, Spinner } from './shared.jsx';

export const INITIAL_EDITOR_CHAT = [{ isUser: false, text: 'Namaste Nani! Speak or type how you want your video edited - e.g. "Fast festive reel with neon captions" or "Calm vintage look with sitar music".' }];

/** Editor state that outlives the Create screen (lives in App), so a render keeps going while you switch tabs. */
export const newEditorSession = () => ({
  selectedIds: [], customCaptions: {}, config: { ...DEFAULT_CONFIG }, chatHistory: INITIAL_EDITOR_CHAT,
  isEditing: false, isChatBusy: false, editError: null, editedResult: null, previewUrl: null,
});

const PRESETS = [['energetic', 'Energetic Reels'], ['cozy_vlog', 'Cozy Vlog'], ['cinematic', 'Cinematic Film'], ['aesthetic', 'Aesthetic'], ['documentary', 'Documentary'], ['traditional', 'Traditional']];
function applyPreset(c, p) {
  switch (p) {
    case 'energetic': return { ...c, stylePreset: p, captionStyle: 'neon_pop', musicTrack: 'upbeat_festive', colorLook: 'vibrant_pop', speed: 1.15, clipDuration: 2.2 };
    case 'cinematic': return { ...c, stylePreset: p, captionStyle: 'classic_white', musicTrack: 'calm_lofi', colorLook: 'cinematic', transition: 'dissolve', speed: 0.95, clipDuration: 3.5 };
    case 'aesthetic': return { ...c, stylePreset: p, captionStyle: 'clean_pill', musicTrack: 'calm_lofi', colorLook: 'crisp_bright', transition: 'fade', speed: 1.0, clipDuration: 3.0 };
    case 'documentary': return { ...c, stylePreset: p, captionStyle: 'classic_white', musicTrack: 'traditional_sitar', colorLook: 'vintage_film', transition: 'dissolve', speed: 0.92, clipDuration: 3.8 };
    case 'traditional': return { ...c, stylePreset: p, captionStyle: 'terracotta_bold', musicTrack: 'traditional_sitar', colorLook: 'warm_golden', transition: 'slideup', speed: 1.0, clipDuration: 3.0 };
    default: return { ...c, stylePreset: p, captionStyle: 'karaoke_gold', musicTrack: 'warm_acoustic', colorLook: 'warm_golden', transition: 'smoothleft', speed: 1.0, clipDuration: 3.0 };
  }
}
const FORMATS = [['VERTICAL_9_16', '9:16 Reels'], ['SQUARE_1_1', '1:1 Square'], ['HORIZONTAL_16_9', '16:9 YouTube']];
const MUSIC = [['auto', '✨ AI Auto'], ['jolly', 'Jolly & Happy'], ['piano_calm', 'Calm Piano'], ['sad_emotional', 'Emotional / Nostalgic Piano'], ['warm_acoustic', 'Warm Acoustic'], ['upbeat_festive', 'Upbeat Festive'], ['calm_lofi', 'Calm Lo-Fi'], ['cinematic', 'Cinematic Swell'], ['traditional_sitar', 'Traditional Indian'], ['christmas_bells', 'Winter / Christmas Bells'], ['none', 'No Music (Voice Only)']];
const CAPTION_STYLES = [['auto', '✨ AI Auto'], ['karaoke_gold', 'Karaoke Gold'], ['clean_pill', 'Clean Pill'], ['neon_pop', 'Neon Pop'], ['classic_white', 'Classic White'], ['terracotta_bold', 'Terracotta Bold'], ['minimal_clean', 'Minimal Clean'], ['bold_outline', 'Bold Outline'], ['highlight_box', 'Highlight Box'], ['elegant_serif', 'Elegant Serif'], ['handwritten_warm', 'Handwritten Warm'], ['festive_gold', 'Festive Gold'], ['glass_frost', 'Frosted Glass'], ['paper_label', 'Paper Label'], ['cinema_subtitle', 'Cinema Subtitle'], ['bubbly_fun', 'Bubbly Fun'], ['desi_warm', 'Desi Warm'], ['headline_impact', 'Headline Impact']];
const CAPTION_ANIMS = [['auto', '✨ AI Auto'], ['karaoke_pop', 'Karaoke Pop'], ['word_pop', 'Word Pop'], ['highlight_sweep', 'Highlight Sweep'], ['fade_soft', 'Soft Fade'], ['rise_mask', 'Rise Up'], ['blur_in', 'Blur In'], ['bounce_up', 'Bounce Up'], ['slide_in', 'Slide In'], ['zoom_punch', 'Zoom Punch'], ['typewriter', 'Typewriter'], ['glow_pulse', 'Glow Pulse'], ['word_flash', 'Word Flash']];
const SIZES = [['small', 'Small'], ['medium', 'Medium'], ['large', 'Large']];
const POSITIONS = [['bottom', 'Bottom'], ['middle', 'Middle'], ['top', 'Top']];
const LOOKS = [['auto', '✨ AI Auto'], ['natural_true', 'Natural True'], ['warm_golden', 'Warm Golden Kitchen'], ['golden_hour', 'Golden Hour'], ['vibrant_pop', 'Vibrant Reels Pop'], ['crisp_bright', 'Crisp & Bright'], ['soft_pastel', 'Soft Pastel'], ['teal_orange', 'Teal & Orange Cinematic'], ['cinematic', 'Cinematic Moody'], ['moody_dark', 'Moody Dark'], ['vintage_film', "Nani's Vintage Film"], ['festive_glow', 'Festive Glow']];
const TRANSITIONS = [['auto', '✨ AI Auto'], ['cut', 'Cut'], ['fade', 'Fade'], ['dissolve', 'Dissolve'], ['fadeblack', 'Fadeblack'], ['smoothleft', 'Smoothleft'], ['smoothright', 'Smoothright'], ['slideleft', 'Slideleft'], ['slideup', 'Slideup'], ['zoomin', 'Zoomin'], ['wipeleft', 'Wipeleft'], ['circleopen', 'Circleopen'], ['radial', 'Radial'], ['pixelize', 'Pixelize']];
const DEPTHS = [['quick_reel', 'Quick Reel'], ['full_story', 'Full Story (Steps+Jokes)'], ['chaptered_long', 'Chaptered Complete']];
const SUGGESTIONS = ['Which music fits Gajar Halwa?', 'Fast festive reel + neon captions', 'Vintage look + calm lofi music', 'Traditional sitar + classic white'];
const SWATCHES = ['#FFFFFF', '#FDE047', '#38BDF8', '#FB7185', '#4ADE80', '#FB923C', '#0F172A', '#EA580C', '#7C3AED'];

function Chip({ selected, onClick, children, small }) {
  return (
    <button onClick={onClick} className="shrink-0 flex items-center gap-1 whitespace-nowrap transition"
      style={{ height: 32, padding: '0 12px', borderRadius: 8, fontSize: small ? 11 : 12, fontWeight: 700, color: C.charcoal,
        background: selected ? '#FFEDD5' : 'transparent', border: `1px solid ${selected ? '#FFEDD5' : '#CBD5E1'}` }}>
      {selected && <Check size={14} />}{children}
    </button>
  );
}

function OptionGroup({ label, options, selectedKey, onSelect }) {
  return (
    <div className="flex flex-col gap-1">
      <div style={{ fontSize: 12, fontWeight: 700, color: C.charcoal }}>{label}</div>
      <div className="flex gap-[6px] overflow-x-auto no-scrollbar">
        {options.map(([k, t]) => <Chip key={k} selected={selectedKey === k} onClick={() => onSelect(k)}>{t}</Chip>)}
      </div>
    </div>
  );
}

function ColorSwatchRow({ label, selectedHex, includeNone, onSelect }) {
  const [showCustom, setShowCustom] = useState(false);
  const [hexDraft, setHexDraft] = useState(selectedHex?.startsWith('#') ? selectedHex : '#FDE047');
  useEffect(() => { setHexDraft(selectedHex?.startsWith('#') ? selectedHex : '#FDE047'); }, [selectedHex]);
  const valid = /^#[0-9A-Fa-f]{6}$/.test(hexDraft.trim());
  const isNone = (selectedHex || '').toLowerCase() === 'none';
  return (
    <div className="flex flex-col gap-1">
      <div className="flex justify-between items-center">
        <span style={{ fontSize: 12, fontWeight: 700, color: C.charcoal }}>{label}</span>
        <span style={{ fontSize: 11, fontWeight: 600, color: C.slate }}>{!selectedHex ? 'Auto' : isNone ? 'None' : selectedHex.toUpperCase()}</span>
      </div>
      <div className="flex gap-2 items-center overflow-x-auto no-scrollbar">
        <Chip small selected={!selectedHex} onClick={() => { setShowCustom(false); onSelect(''); }}>Auto</Chip>
        {includeNone && <Chip small selected={isNone} onClick={() => { setShowCustom(false); onSelect('none'); }}>None</Chip>}
        {SWATCHES.map((hex) => {
          const sel = (selectedHex || '').toLowerCase() === hex.toLowerCase();
          return (
            <button key={hex} onClick={() => { setShowCustom(false); onSelect(hex); }} className="shrink-0 flex items-center justify-center rounded-full"
              style={{ width: 30, height: 30, background: hex, border: `${sel ? 3 : 1.5}px solid ${sel ? C.terracotta : '#CBD5E1'}` }}>
              {sel && <Check size={16} color={hex === '#0F172A' || hex === '#7C3AED' ? '#fff' : C.charcoal} />}
            </button>
          );
        })}
        <Chip small selected={showCustom || ((selectedHex || '').startsWith('#') && !SWATCHES.some((s) => s.toLowerCase() === selectedHex.toLowerCase()))} onClick={() => setShowCustom(!showCustom)}>#Hex</Chip>
      </div>
      {showCustom && (
        <div className="flex gap-2 items-center" style={{ paddingTop: 4 }}>
          <input value={hexDraft} onChange={(e) => setHexDraft(e.target.value.slice(0, 7))} placeholder="#RRGGBB"
            className="flex-1 outline-none" style={{ border: '1px solid #CBD5E1', borderRadius: 4, padding: '10px 12px', fontSize: 14, background: '#fff' }} />
          <button disabled={!valid} onClick={() => { onSelect(hexDraft.trim().toUpperCase()); setShowCustom(false); }}
            className="disabled:opacity-40" style={{ background: '#6750A4', color: '#fff', borderRadius: 12, padding: '10px 16px', fontSize: 12, fontWeight: 700 }}>Apply</button>
        </div>
      )}
    </div>
  );
}

function ClipGridCard({ clip, isSelected, orderNumber, onTap, onLongPress }) {
  const timer = useRef(null);
  const fired = useRef(false);
  const [thumbOk, setThumbOk] = useState(true);
  const down = () => { fired.current = false; timer.current = setTimeout(() => { fired.current = true; if (navigator.vibrate) navigator.vibrate(30); onLongPress(); }, 450); };
  const cancel = () => clearTimeout(timer.current);
  const up = () => { clearTimeout(timer.current); if (!fired.current) onTap(); };
  return (
    <div onPointerDown={down} onPointerUp={up} onPointerLeave={cancel} onPointerCancel={cancel}
      onContextMenu={(e) => { e.preventDefault(); }}
      className="flex-1 min-w-0 overflow-hidden cursor-pointer select-none"
      style={{ background: '#fff', borderRadius: 18, border: `${isSelected ? 2.5 : 1}px solid ${isSelected ? C.terracotta : C.amberBorder}`, touchAction: 'manipulation' }}>
      <div className="relative w-full flex items-center justify-center" style={{ height: 145, background: C.charcoal }}>
        {thumbOk && clip.videoUrl ? (
          <video src={`${clip.videoUrl}#t=0.5`} muted playsInline preload="metadata" onError={() => setThumbOk(false)}
            className="absolute inset-0 w-full h-full object-cover pointer-events-none" />
        ) : <Film size={36} color="#94A3B8" />}
        <div className="absolute flex items-center justify-center rounded-full"
          style={{ top: 8, right: 8, width: 28, height: 28, border: '1px solid #fff', background: isSelected ? C.terracotta : 'rgba(0,0,0,0.55)', color: '#fff', fontWeight: 800, fontSize: 13 }}>
          {isSelected ? orderNumber : '+'}
        </div>
      </div>
      <div style={{ padding: 10 }}>
        <div className="truncate" style={{ fontWeight: 700, fontSize: 13, color: C.charcoal }}>{clip.title}</div>
        <div style={{ fontSize: 11, color: C.slate }}>{clip.source}</div>
      </div>
    </div>
  );
}

export default function EditorLab({ session: s, update, clips, onUploadGallery, onRecordLive, onStartVoice, onSpeakReply }) {
  const [showCustomize, setShowCustomize] = useState(false);
  const [showTextInputs, setShowTextInputs] = useState(false);
  const [chatExpanded, setChatExpanded] = useState(false);
  const [chatInput, setChatInput] = useState('');
  const chatEnd = useRef(null);

  useEffect(() => {
    (async () => {
      const saved = await api.getEditorChatHistory();
      update((cur) => (saved.length && !cur.isChatBusy ? { ...cur, chatHistory: saved } : cur));
    })();
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { chatEnd.current?.scrollIntoView({ block: 'end' }); }, [s.chatHistory, s.isChatBusy, chatExpanded]);

  const activeVideoUrl = s.editedResult?.editedVideoUrl || s.previewUrl;
  const selectionMode = s.selectedIds.length > 0;
  const setConfig = (fn) => update((cur) => ({ ...cur, config: fn(cur.config) }));

  const executeChatCommand = (raw) => {
    const cmd = (raw || '').trim();
    if (!cmd || s.isEditing || s.isChatBusy) return;
    setChatInput(''); setChatExpanded(true);
    const cur = s;
    update((c) => ({ ...c, chatHistory: [...c.chatHistory, { isUser: true, text: cmd }], isChatBusy: true, editError: null }));
    (async () => {
      const caps = cur.selectedIds.map((id) => cur.customCaptions[id] || '');
      const res = await api.editorAiCommand(cmd, cur.selectedIds, cur.config, caps);
      if (res) {
        update((c) => ({
          ...c, config: res.appliedConfig, selectedIds: res.selectedClipIds.length ? res.selectedClipIds : c.selectedIds,
          editedResult: res.editedResult || c.editedResult, chatHistory: [...c.chatHistory, { isUser: false, text: res.reply }], isChatBusy: false,
        }));
        onSpeakReply(res.reply);
      } else {
        const err = `Could not reach AI Video Editor${lastError ? ` (${lastError})` : ''}`;
        update((c) => ({ ...c, editError: err, chatHistory: [...c.chatHistory, { isUser: false, text: err }], isChatBusy: false }));
      }
    })();
  };

  const runEdit = () => {
    const cur = s;
    update((c) => ({ ...c, isEditing: true, editError: null }));
    (async () => {
      const caps = cur.selectedIds.map((id) => cur.customCaptions[id] || '');
      const res = await api.mergeEditClips(cur.selectedIds, cur.config, caps);
      if (res) { update((c) => ({ ...c, editedResult: res, isEditing: false })); setShowCustomize(false); }
      else update((c) => ({ ...c, editError: `Could not generate video${lastError ? ` (${lastError})` : ''}`, isEditing: false }));
    })();
  };

  const r = s.editedResult;
  const fmtActive = r?.format || s.config.format;
  const boxStyle = fmtActive === 'VERTICAL_9_16' ? { width: 185, aspectRatio: '9 / 16' } : fmtActive === 'SQUARE_1_1' ? { width: 240, aspectRatio: '1 / 1' } : { width: '100%', aspectRatio: '16 / 9' };
  const cfg = s.config;

  return (
    <div className="relative">
      <div className="flex flex-col" style={{ padding: 16, gap: 14 }}>
        {/* 1. TOP RESERVED AREA FOR FINAL EDITED REEL */}
        <div className="flex flex-col items-center" style={{ background: '#0F172A', borderRadius: 24, padding: 12 }}>
          <div className="w-full flex justify-between items-center" style={{ paddingBottom: 8 }}>
            <div className="flex items-center gap-[6px]">
              <Film size={18} color="#FBBF24" />
              <span style={{ color: '#fff', fontWeight: 700, fontSize: 15 }}>{r ? 'Final AI-Edited Reel' : s.previewUrl ? 'Clip Preview' : 'Final Edited Reel'}</span>
            </div>
            {r && <span style={{ color: '#34D399', fontWeight: 700, fontSize: 13 }}>{r.clipCount} clips merged</span>}
          </div>
          {r?.styleApplied && <div className="w-full truncate text-center" style={{ color: '#FDE68A', fontSize: 11, fontWeight: 600, paddingBottom: 8 }}>{r.styleApplied}</div>}
          {s.isEditing ? (
            <div className="w-full flex flex-col items-center justify-center gap-3" style={{ height: 235 }}>
              <Spinner size={36} color={C.terracotta} stroke={4} />
              <span style={{ color: '#fff', fontWeight: 600 }}>AI editing clips, captions & music...</span>
              <span className="text-center" style={{ color: '#CBD5E1', fontSize: 12, padding: '0 16px' }}>
                A full edit can take 10–30 minutes on the cloud server. Keep this tab open; the reel appears here when it is ready.
              </span>
            </div>
          ) : activeVideoUrl ? (
            <div style={{ ...boxStyle, borderRadius: 16, overflow: 'hidden', background: '#000' }}>
              <video key={activeVideoUrl} src={activeVideoUrl} controls autoPlay loop playsInline className="w-full h-full object-contain" />
            </div>
          ) : (
            <div className="w-full flex flex-col items-center justify-center gap-2 text-center" style={{ height: 200, borderRadius: 16, background: '#1E293B' }}>
              <Sparkles size={40} color="#FBBF24" />
              <span style={{ color: '#fff', fontWeight: 700, fontSize: 16 }}>Your Final Edited Reel Plays Here</span>
              <span style={{ color: '#CBD5E1', fontSize: 13 }}>Long-press clips OR ask the AI Editor below</span>
            </div>
          )}
          {r && r.segments.length > 0 && (
            <div className="w-full flex flex-col gap-1" style={{ marginTop: 10, borderRadius: 14, background: '#1E293B', padding: 10 }}>
              <div className="flex justify-between">
                <span style={{ color: '#FBBF24', fontSize: 11, fontWeight: 800 }}>AI Studio Plan ({r.plannerSource || 'Auto'})</span>
                {r.qaPassed === true && <span style={{ color: '#34D399', fontSize: 11, fontWeight: 700 }}>{r.totalDurationSec != null ? `${r.totalDurationSec}s • ` : ''}QA Passed ✓</span>}
              </div>
              {r.durationReason && <div style={{ color: '#CBD5E1', fontSize: 11 }}>{r.durationReason}</div>}
              {r.storyCoherenceScore != null && (
                <div style={{ color: '#6EE7B7', fontSize: 11, fontWeight: 600 }}>
                  {r.storyVerified === true ? 'Story Verified ✓' : 'Story Draft'} • Coherence {r.storyCoherenceScore}/10 • Clarity {r.storyClarityScore}/10
                  {r.storyVisualScore != null ? ` • Visual ${r.storyVisualScore}/10` : ''}{r.storyLogLine ? ` — ${r.storyLogLine}` : ''}
                </div>
              )}
              {r.transcriptSummary && <div style={{ color: '#93C5FD', fontSize: 11 }}>{r.transcriptSummary}</div>}
              {r.segments.map((seg, i) => (
                <div key={i} style={{ color: '#E2E8F0', fontSize: 12 }}>#{i + 1} {seg.role ? `[${seg.role}] ` : ''}{seg.caption} ({seg.startSec}s–{seg.endSec}s)</div>
              ))}
            </div>
          )}
        </div>

        {/* 2. ADD NEW VIDEO (GALLERY OR RECORD) */}
        <div className="flex gap-[10px]">
          <button onClick={onUploadGallery} className="flex-1 flex items-center justify-center gap-[6px] hover:bg-orange-50 transition"
            style={{ height: 50, borderRadius: 16, border: `1.5px solid ${C.amberBorder}`, background: '#fff', fontWeight: 700, color: C.charcoal }}>
            <Images size={22} color={C.terracotta} /> Gallery
          </button>
          <button onClick={onRecordLive} className="flex-1 flex items-center justify-center gap-[6px] hover:opacity-95 transition"
            style={{ height: 50, borderRadius: 16, background: C.charcoal, fontWeight: 700, color: '#fff' }}>
            <Video size={22} color="#FBBF24" /> Record
          </button>
        </div>

        {/* 3. ALL CLIPS HEADER */}
        <div className="flex justify-between items-center">
          <div>
            <div style={{ fontSize: 20, fontWeight: 800, color: C.charcoal }}>All Clips ({clips.length})</div>
            <div style={{ fontSize: 13, color: selectionMode ? C.terracotta : C.slate, fontWeight: selectionMode ? 700 : 400 }}>
              {selectionMode ? `Tap clips to add/remove • ${s.selectedIds.length} selected` : 'Long-press a clip to select multiple • Tap to preview'}
            </div>
          </div>
          {selectionMode && <button onClick={() => { update((c) => ({ ...c, selectedIds: [] })); setShowCustomize(false); }} style={{ color: C.terracotta, fontWeight: 700, padding: '8px 10px' }}>Clear</button>}
        </div>

        {/* 4. 2-COLUMN VISUAL CLIPS GRID */}
        {Array.from({ length: Math.ceil(clips.length / 2) }, (_, i) => clips.slice(i * 2, i * 2 + 2)).map((row, ri) => (
          <div key={ri} className="flex gap-[10px]">
            {row.map((clip) => {
              const idx = s.selectedIds.indexOf(clip.clipId);
              const sel = idx >= 0;
              return (
                <ClipGridCard key={clip.clipId} clip={clip} isSelected={sel} orderNumber={idx + 1}
                  onTap={() => {
                    if (selectionMode) update((c) => ({ ...c, selectedIds: sel ? c.selectedIds.filter((x) => x !== clip.clipId) : [...c.selectedIds, clip.clipId] }));
                    else update((c) => ({ ...c, editedResult: null, previewUrl: clip.videoUrl }));
                  }}
                  onLongPress={() => { if (!sel) update((c) => ({ ...c, selectedIds: c.selectedIds.includes(clip.clipId) ? c.selectedIds : [...c.selectedIds, clip.clipId] })); }} />
              );
            })}
            {row.length === 1 && <div className="flex-1" />}
          </div>
        ))}
        <div style={{ height: 250 }} />
      </div>

      {/* 5. BOTTOM DOCKED EDITOR CONTROLS + VOICE AI VIDEO CHATBOT */}
      <div className="fixed left-1/2 -translate-x-1/2 w-full max-w-[480px] z-30" style={{ bottom: 'calc(80px + env(safe-area-inset-bottom))' }}>
        <div className="flex flex-col gap-2" style={{ background: '#fff', borderRadius: '24px 24px 0 0', border: `1px solid ${C.amberBorder}`, boxShadow: '0 -6px 24px rgba(0,0,0,0.10)', padding: 12 }}>
          {s.editError && <div style={{ color: '#DC2626', fontSize: 12, fontWeight: 700 }}>{s.editError}</div>}

          <AnimatePresence>
            {selectionMode && (
              <motion.div initial={{ y: 30, opacity: 0 }} animate={{ y: 0, opacity: 1 }} exit={{ y: 30, opacity: 0 }} className="flex flex-col gap-2">
                <div className="flex gap-2">
                  <button onClick={() => { const v = !showCustomize; setShowCustomize(v); if (v) setChatExpanded(false); }} className="flex items-center gap-1"
                    style={{ height: 46, padding: '0 16px', borderRadius: 14, border: `1.5px solid ${showCustomize ? C.terracotta : C.amberBorder}`, background: showCustomize ? '#FFF7ED' : '#fff', fontWeight: 700, fontSize: 13, color: C.charcoal }}>
                    <SlidersHorizontal size={18} color={C.terracotta} /> Customize
                  </button>
                  <button disabled={s.isEditing} onClick={runEdit} className="flex-1 flex items-center justify-center gap-[6px] disabled:opacity-60"
                    style={{ height: 46, borderRadius: 14, background: C.terracotta, color: '#fff', fontWeight: 800, fontSize: 15 }}>
                    <Sparkles size={18} /> {s.isEditing ? 'Generating...' : `Edit (${s.selectedIds.length})`}
                  </button>
                </div>
                {showCustomize && (
                  <div className="flex flex-col overflow-y-auto" style={{ maxHeight: 260, borderRadius: 16, background: '#FFFBEB', padding: 12, gap: 10 }}>
                    <OptionGroup label="0. Studio Preset" options={PRESETS} selectedKey={cfg.stylePreset} onSelect={(p) => setConfig((c) => applyPreset(c, p))} />
                    <OptionGroup label="1. Format" options={FORMATS} selectedKey={cfg.format} onSelect={(v) => setConfig((c) => ({ ...c, format: v }))} />
                    <OptionGroup label="2. Music Track" options={MUSIC} selectedKey={cfg.musicTrack} onSelect={(v) => setConfig((c) => ({ ...c, musicTrack: v }))} />
                    <OptionGroup label="3. Caption Style" options={CAPTION_STYLES} selectedKey={cfg.captionStyle} onSelect={(v) => setConfig((c) => ({ ...c, captionStyle: v, addCaptions: true }))} />
                    <OptionGroup label="3b. Caption Animation" options={CAPTION_ANIMS} selectedKey={cfg.captionAnimation} onSelect={(v) => setConfig((c) => ({ ...c, captionAnimation: v, addCaptions: true }))} />
                    <ColorSwatchRow label="Text Color" selectedHex={cfg.captionColor} onSelect={(v) => setConfig((c) => ({ ...c, captionColor: v, addCaptions: true }))} />
                    <ColorSwatchRow label="Highlight Color" selectedHex={cfg.captionHighlightColor} onSelect={(v) => setConfig((c) => ({ ...c, captionHighlightColor: v, addCaptions: true }))} />
                    <ColorSwatchRow label="Backdrop Pill" includeNone selectedHex={cfg.captionBgColor} onSelect={(v) => setConfig((c) => ({ ...c, captionBgColor: v, addCaptions: true }))} />
                    <OptionGroup label="Caption Size & Position" options={SIZES} selectedKey={cfg.captionFontSize} onSelect={(v) => setConfig((c) => ({ ...c, captionFontSize: v }))} />
                    <OptionGroup label="Position" options={POSITIONS} selectedKey={cfg.captionPosition} onSelect={(v) => setConfig((c) => ({ ...c, captionPosition: v }))} />
                    <OptionGroup label="4. Color Look" options={LOOKS} selectedKey={cfg.colorLook} onSelect={(v) => setConfig((c) => ({ ...c, colorLook: v }))} />
                    <OptionGroup label="5. Transitions" options={TRANSITIONS} selectedKey={cfg.transition} onSelect={(v) => setConfig((c) => ({ ...c, transition: v }))} />
                    <OptionGroup label="5b. Story Coverage Depth" options={DEPTHS} selectedKey={cfg.editMode} onSelect={(v) => setConfig((c) => ({ ...c, editMode: v }))} />
                    <div style={{ fontSize: 12, fontWeight: 700, color: C.charcoal }}>6. Pacing & Overlays</div>
                    <div className="flex gap-[6px] overflow-x-auto no-scrollbar">
                      <Chip selected={cfg.speed > 1.05} onClick={() => setConfig((c) => ({ ...c, speed: 1.15, clipDuration: 2.0 }))}>Fast 1.15x</Chip>
                      <Chip selected={cfg.speed >= 0.95 && cfg.speed <= 1.05} onClick={() => setConfig((c) => ({ ...c, speed: 1.0, clipDuration: 3.0 }))}>Normal 1.0x</Chip>
                      <Chip selected={cfg.speed < 0.95} onClick={() => setConfig((c) => ({ ...c, speed: 0.9, clipDuration: 4.0 }))}>Slow 0.9x</Chip>
                      <Chip selected={cfg.addCaptions} onClick={() => setConfig((c) => ({ ...c, addCaptions: !c.addCaptions }))}>{cfg.addCaptions ? 'Captions ON' : 'Captions OFF'}</Chip>
                      <Chip selected={cfg.showStepBadges} onClick={() => setConfig((c) => ({ ...c, showStepBadges: !c.showStepBadges }))}>Step Badges</Chip>
                      <Chip selected={cfg.showOutro} onClick={() => setConfig((c) => ({ ...c, showOutro: !c.showOutro }))}>Outro</Chip>
                      <Chip selected={cfg.smartSequence} onClick={() => setConfig((c) => ({ ...c, smartSequence: !c.smartSequence }))}>Smart Order</Chip>
                      <Chip selected={showTextInputs} onClick={() => setShowTextInputs(!showTextInputs)}>Edit Text</Chip>
                    </div>
                    {showTextInputs && (
                      <>
                        <LabeledInput label="Opening Title" value={cfg.title} onChange={(v) => setConfig((c) => ({ ...c, title: v }))} />
                        {s.selectedIds.map((cid, idx) => (
                          <LabeledInput key={cid} label={`Clip #${idx + 1} caption (blank = AI)`} value={s.customCaptions[cid] || ''}
                            onChange={(v) => update((c) => ({ ...c, customCaptions: { ...c.customCaptions, [cid]: v } }))} />
                        ))}
                      </>
                    )}
                  </div>
                )}
              </motion.div>
            )}
          </AnimatePresence>

          {chatExpanded && (
            <div className="flex flex-col gap-2" style={{ borderRadius: 16, background: '#F8FAFC', border: '1px solid #E2E8F0', padding: 10 }}>
              <div className="flex justify-between items-center">
                <span style={{ fontSize: 13, fontWeight: 800, color: C.charcoal }}>AI Video Editor Assistant</span>
                <div className="flex">
                  <button onClick={async () => { const h = await api.clearEditorChatHistory(); update((c) => ({ ...c, chatHistory: h })); }} style={{ fontSize: 12, color: C.terracotta, fontWeight: 700, padding: '2px 8px' }}>Clear</button>
                  <button onClick={() => setChatExpanded(false)} style={{ fontSize: 12, color: C.slate, fontWeight: 700, padding: '2px 8px' }}>Hide</button>
                </div>
              </div>
              <div className="flex flex-col gap-[6px] overflow-y-auto" style={{ maxHeight: 130 }}>
                {s.chatHistory.slice(-6).map((m, i) => (
                  <div key={i} className={`flex ${m.isUser ? 'justify-end' : 'justify-start'}`}>
                    <div style={{ maxWidth: 260, padding: '7px 10px', borderRadius: 14, fontSize: 12, background: m.isUser ? C.terracotta : '#fff', color: m.isUser ? '#fff' : C.charcoal, border: m.isUser ? 'none' : '1px solid #E2E8F0' }}>
                      {m.isUser ? m.text : <Markdown text={m.text} />}
                    </div>
                  </div>
                ))}
                {s.isChatBusy && <div style={{ fontSize: 11, fontWeight: 700, color: C.saffron }}>Nani AI Director is thinking / rendering...</div>}
                <div ref={chatEnd} />
              </div>
              <div className="flex gap-[6px] overflow-x-auto no-scrollbar">
                {SUGGESTIONS.map((sg) => (
                  <button key={sg} onClick={() => executeChatCommand(sg)} className="shrink-0 whitespace-nowrap"
                    style={{ height: 32, padding: '0 12px', borderRadius: 8, border: '1px solid #CBD5E1', fontSize: 11, color: C.charcoal, background: '#fff' }}>{sg}</button>
                ))}
              </div>
            </div>
          )}

          <div className="flex items-center gap-2">
            <button disabled={s.isEditing} onClick={() => onStartVoice((spoken) => executeChatCommand(spoken))} title="Speak command"
              className="shrink-0 flex items-center justify-center rounded-full disabled:opacity-50" style={{ width: 46, height: 46, background: C.terracotta }}>
              <Mic size={22} color="#fff" />
            </button>
            <div className="flex-1 flex items-center min-w-0" style={{ border: '1px solid #CBD5E1', borderRadius: 16, height: 52, paddingLeft: 14 }}>
              <input value={chatInput} onChange={(e) => setChatInput(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter') executeChatCommand(chatInput); }}
                placeholder="Tell AI to edit (e.g. neon, fast, sitar)..." className="flex-1 min-w-0 outline-none bg-transparent" style={{ fontSize: 13, color: C.charcoal }} />
              <button onClick={() => { const v = !chatExpanded; setChatExpanded(v); if (v) setShowCustomize(false); }} className="p-3">
                {chatExpanded ? <ChevronDown size={22} color={C.charcoal} /> : <MessagesSquare size={22} color={C.charcoal} />}
              </button>
            </div>
            <button disabled={s.isEditing || !chatInput.trim()} onClick={() => executeChatCommand(chatInput)} title="Apply AI edit"
              className="shrink-0 flex items-center justify-center rounded-full" style={{ width: 46, height: 46, background: chatInput.trim() ? C.charcoal : '#E2E8F0' }}>
              <SendHorizontal size={20} color={chatInput.trim() ? '#fff' : C.slate} />
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}

function LabeledInput({ label, value, onChange }) {
  return (
    <label className="block relative" style={{ border: '1px solid #CBD5E1', borderRadius: 4, padding: '18px 12px 8px', background: '#fff' }}>
      <span className="absolute" style={{ top: 3, left: 12, fontSize: 11, color: C.slate }}>{label}</span>
      <input value={value} onChange={(e) => onChange(e.target.value)} className="w-full outline-none bg-transparent" style={{ fontSize: 14, color: C.charcoal }} />
    </label>
  );
}
