import React from 'react';
import { apiOrigin } from './api.js';

// ---------------------------------------------------------------- palette (same as the Android app)
export const C = {
  cream: '#FFFBF5', charcoal: '#1E293B', terracotta: '#EA580C', saffron: '#D97706', amberLight: '#FEF3C7',
  amberBorder: '#FDE68A', emerald: '#059669', slate: '#475569', danger: '#DC2626', dark: '#0F172A',
};

// ---------------------------------------------------------------- dish name matching (KitchenLibraryScreens.kt)
export const normDish = (s) => String(s || '').toLowerCase().replace(/\(.*?\)/g, ' ').replace(/[^a-z0-9 ]/g, ' ').trim().replace(/\s+/g, ' ');
export function sameDish(a, b) {
  const x = normDish(a); const y = normDish(b);
  if (x.length < 3 || y.length < 3) return false;
  return x === y || x.includes(y) || y.includes(x);
}
export const recipeFor = (name, recipes) => recipes.find((r) => sameDish(r.title, name));

export const fmt = (d) => (Number.isInteger(d) ? String(d) : String(Number(d.toFixed(2))));

export function formatWhen(iso) {
  const d = new Date(iso);
  if (!iso || Number.isNaN(d.getTime())) return '';
  const mon = d.toLocaleString('en-GB', { month: 'short' });
  let h = d.getHours(); const ampm = h >= 12 ? 'PM' : 'AM'; h = h % 12 || 12;
  return `${d.getDate()} ${mon} ${d.getFullYear()}, ${h}:${String(d.getMinutes()).padStart(2, '0')} ${ampm}`;
}

// ---------------------------------------------------------------- chat markdown (ChatFormat.kt)
export function stripMarkdown(s) {
  return String(s || '')
    .replace(/^#{1,6}\s*/gm, '')
    .replace(/\*\*(.+?)\*\*/g, '$1').replace(/\*(.+?)\*/g, '$1').replace(/`(.+?)`/g, '$1')
    .replace(/^\s*([-*•])\s+/gm, '')
    .replace(/^\s*(-{3,}|\*{3,}|_{3,})\s*$/gm, '')
    .replace(/\n{3,}/g, '\n\n').trim();
}

function inline(text, keyBase) {
  const out = []; let rest = text; let k = 0;
  const re = /(\*\*(.+?)\*\*|\*(.+?)\*|`(.+?)`)/;
  while (rest.length) {
    const m = rest.match(re);
    if (!m) { out.push(rest); break; }
    if (m.index > 0) out.push(rest.slice(0, m.index));
    if (m[2] !== undefined) out.push(<b key={`${keyBase}-${k++}`}>{m[2]}</b>);
    else if (m[3] !== undefined) out.push(<i key={`${keyBase}-${k++}`}>{m[3]}</i>);
    else out.push(<code key={`${keyBase}-${k++}`} style={{ fontFamily: 'monospace', background: 'rgba(0,0,0,0.06)', padding: '0 3px', borderRadius: 4 }}>{m[4]}</code>);
    rest = rest.slice(m.index + m[0].length);
  }
  return out;
}

export function Markdown({ text }) {
  const lines = String(text || '').split('\n');
  const out = []; let blank = false;
  lines.forEach((raw, i) => {
    const line = raw.trimEnd();
    if (/^\s*(-{3,}|\*{3,}|_{3,})\s*$/.test(line)) return;
    if (!line.trim()) { if (!blank && out.length) out.push(<div key={i} style={{ height: 6 }} />); blank = true; return; }
    blank = false;
    const h = line.match(/^#{1,6}\s*(.*)$/);
    if (h) { out.push(<div key={i} style={{ fontWeight: 700, fontSize: 17 }}>{inline(h[1], i)}</div>); return; }
    const li = line.match(/^\s*[-*•]\s+(.*)$/);
    if (li) { out.push(<div key={i}>{'  •  '}{inline(li[1], i)}</div>); return; }
    out.push(<div key={i}>{inline(line, i)}</div>);
  });
  return <div>{out}</div>;
}

// ---------------------------------------------------------------- voice input + speech output (browser APIs)
export function speechSupported() {
  return typeof window !== 'undefined' && !!(window.SpeechRecognition || window.webkitSpeechRecognition);
}

/** One-shot speech-to-text, like Android's RecognizerIntent. lang: en-IN for chat, hi-IN for recipes. */
export function listenOnce(lang, onText, onError) {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SR) { onError && onError('Voice input needs Chrome or Edge. Please type instead.'); return null; }
  const rec = new SR();
  rec.lang = lang; rec.interimResults = false; rec.maxAlternatives = 1; rec.continuous = false;
  let got = false;
  rec.onresult = (e) => { got = true; const t = e.results?.[0]?.[0]?.transcript || ''; if (t) onText(t); };
  rec.onerror = (e) => { if (e.error !== 'no-speech' && e.error !== 'aborted') onError && onError(`Voice input failed: ${e.error}`); };
  rec.onend = () => { if (!got) onError && onError(null); };
  try { rec.start(); } catch (e) { onError && onError(String(e.message || e)); }
  return rec;
}

let pollyAudio = null;
let speakSeq = 0;

function speakWithBrowser(text) {
  try {
    if (!('speechSynthesis' in window)) return;
    window.speechSynthesis.cancel();
    const u = new SpeechSynthesisUtterance(text);
    u.lang = /[\u0900-\u097F]/.test(text) ? 'hi-IN' : 'en-IN';
    const voices = window.speechSynthesis.getVoices();
    const v = voices.find((x) => x.lang === u.lang) || voices.find((x) => x.lang?.startsWith('en'));
    if (v) u.voice = v;
    window.speechSynthesis.speak(u);
  } catch { /* speech not available */ }
}

/** Speaks a reply with Amazon Polly (POST /api/v1/kitchen/tts on the backend); the browser voice is only a fallback. */
export async function speak(text) {
  const clean = stripMarkdown(text);
  if (!clean) return;
  stopSpeaking();
  const my = ++speakSeq;
  try {
    const res = await fetch(`${apiOrigin()}/api/v1/kitchen/tts`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text: clean.slice(0, 2900), lang: /[\u0900-\u097F]/.test(clean) ? 'hi-IN' : 'en-IN' }),
    });
    if (my !== speakSeq) return; // stopped or replaced meanwhile
    if (res.ok && (res.headers.get('content-type') || '').includes('audio')) {
      const url = URL.createObjectURL(await res.blob());
      if (my !== speakSeq) { URL.revokeObjectURL(url); return; }
      pollyAudio = new Audio(url);
      pollyAudio.onended = () => URL.revokeObjectURL(url);
      await pollyAudio.play();
      return;
    }
  } catch { /* backend TTS unavailable */ }
  if (my === speakSeq) speakWithBrowser(clean);
}

export function stopSpeaking() {
  speakSeq++;
  try { if (pollyAudio) { pollyAudio.pause(); pollyAudio = null; } } catch { /* ignore */ }
  try { window.speechSynthesis && window.speechSynthesis.cancel(); } catch { /* ignore */ }
}

// ---------------------------------------------------------------- small UI primitives
export function Card({ children, style, className = '', onClick }) {
  return (
    <div onClick={onClick} className={className}
      style={{ background: '#fff', border: `1px solid ${C.amberBorder}`, borderRadius: 22, cursor: onClick ? 'pointer' : undefined, ...style }}>
      {children}
    </div>
  );
}

export function Modal({ children, onClose, wide }) {
  return (
    <div className="fixed inset-0 z-[80] flex items-center justify-center p-5" style={{ background: 'rgba(15,23,42,0.45)' }} onClick={onClose}>
      <div onClick={(e) => e.stopPropagation()} className="w-full" style={{ maxWidth: wide ? 440 : 380, background: '#fff', borderRadius: 28, padding: 22, boxShadow: '0 20px 50px rgba(0,0,0,0.25)' }}>
        {children}
      </div>
    </div>
  );
}

export function AlertDialog({ title, text, confirm, confirmColor = C.terracotta, dismiss, onConfirm, onDismiss }) {
  return (
    <Modal onClose={onDismiss}>
      {title && <div style={{ fontSize: 22, color: C.charcoal, marginBottom: 12 }}>{title}</div>}
      {text && <div style={{ fontSize: 14, color: C.slate, lineHeight: 1.45 }}>{text}</div>}
      <div className="flex justify-end gap-2" style={{ marginTop: 20 }}>
        {dismiss && <TextBtn onClick={onDismiss} color={C.slate}>{dismiss}</TextBtn>}
        <TextBtn onClick={onConfirm} color={confirmColor} bold>{confirm}</TextBtn>
      </div>
    </Modal>
  );
}

export function TextBtn({ children, onClick, color = C.terracotta, bold = true, style, disabled }) {
  return (
    <button onClick={onClick} disabled={disabled} className="rounded-full hover:bg-black/5 transition disabled:opacity-40"
      style={{ color, fontWeight: bold ? 700 : 500, fontSize: 14, padding: '8px 12px', ...style }}>{children}</button>
  );
}

export function Field({ label, value, onChange, placeholder, multiline, rows = 3, type = 'text', inputMode, maxLength, trailing, style }) {
  const common = {
    value, placeholder, maxLength, inputMode,
    onChange: (e) => onChange(e.target.value),
    className: 'w-full outline-none bg-transparent',
    style: { fontSize: 16, color: C.charcoal, resize: 'vertical' },
  };
  return (
    <label className="block" style={style}>
      <div className="relative" style={{ border: '1px solid #CBD5E1', borderRadius: 16, padding: label ? '18px 14px 10px' : '13px 14px', background: 'transparent' }}>
        {label && <span className="absolute" style={{ top: 5, left: 14, fontSize: 11.5, color: C.slate }}>{label}</span>}
        <div className="flex items-start gap-2">
          {multiline ? <textarea rows={rows} {...common} /> : <input type={type} {...common} />}
          {trailing}
        </div>
      </div>
    </label>
  );
}

export function Spinner({ size = 22, color = '#FBBF24', stroke = 3 }) {
  return (
    <span className="inline-block animate-spin rounded-full"
      style={{ width: size, height: size, border: `${stroke}px solid ${color}33`, borderTopColor: color }} />
  );
}

/** Saves a finished reel to this device (browser download), like the Android "Download to gallery" button. */
export async function downloadVideo(v) {
  const name = `${(v.title || "Nani's Kitchen Reel").replace(/[^A-Za-z0-9 _-]/g, '').trim() || 'Nani Reel'} ${String(v.videoId || '').slice(-6)}.mp4`;
  try {
    const res = await fetch(v.videoUrl);
    if (!res.ok) throw new Error(String(res.status));
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a'); a.href = url; a.download = name;
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 30000);
    return true;
  } catch {
    // fall back to opening the file; the browser's own save option still works
    window.open(v.videoUrl, '_blank', 'noopener');
    return false;
  }
}

let toastHandler = null;
export const setToastHandler = (fn) => { toastHandler = fn; };
export const toast = (msg) => toastHandler && toastHandler(msg);
