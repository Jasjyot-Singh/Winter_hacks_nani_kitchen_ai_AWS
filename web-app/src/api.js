// Nani's Kitchen web client: talks to the real Spring Boot backend only (no mock / demo data).
// Backend address: the "Server" setting in the record sheet (saved in this browser), else VITE_API_URL, else the
// live AWS EC2 backend (public HTTPS address, not a secret).
const LIVE_BACKEND = 'https://52-66-245-210.sslip.io';
const DEFAULT_ORIGIN = clean(import.meta.env.VITE_API_URL || LIVE_BACKEND);
const STORE_KEY = 'nani_server_url';

function clean(u) {
  return String(u || '').trim().replace(/\/api\/v1\/?$/, '').replace(/\/+$/, '');
}

export function getServerUrl() {
  try { return localStorage.getItem(STORE_KEY) || ''; } catch { return ''; }
}
export function setServerUrl(url) {
  try {
    const c = clean(url);
    if (c) localStorage.setItem(STORE_KEY, c); else localStorage.removeItem(STORE_KEY);
  } catch { /* storage blocked */ }
}
export function apiOrigin() {
  return clean(getServerUrl()) || DEFAULT_ORIGIN;
}
export function defaultOrigin() { return DEFAULT_ORIGIN; }
const base = () => `${apiOrigin()}/api/v1`;

export let lastError = null;

/** Media URLs come back as http://localhost:8080/... ; point them at the server we actually talk to. */
export function mediaUrl(url) {
  if (!url) return '';
  return url.replace(/^https?:\/\/(localhost|127\.0\.0\.1):8080/, apiOrigin());
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// A render can outlast any HTTP request (25+ min on a small EC2 instance), so edits run as a background job on the
// backend and are polled here. Falls back to the direct endpoint on a backend without /editor/jobs.
async function runEditJob(kind, body) {
  let start;
  try {
    start = await call('/editor/jobs', { method: 'POST', body: { ...body, kind }, timeoutMs: 30000 });
  } catch (e) {
    if (e.status === 404 || e.status === 405) return call(`/editor/${kind}`, { method: 'POST', body, timeoutMs: 1800000 });
    throw e;
  }
  const deadline = Date.now() + 90 * 60 * 1000;
  let misses = 0;
  while (Date.now() < deadline) {
    await sleep(5000);
    let job;
    try { job = await call(`/editor/jobs/${encodeURIComponent(start.jobId)}`, { timeoutMs: 15000 }); misses = 0; }
    catch (e) {
      if (e.status === 404) throw new Error('The server restarted and lost this edit. Please try again.');
      if (++misses > 24) throw e;   // ~2 minutes of failed checks in a row
      continue;
    }
    if (job.status === 'DONE') { lastError = null; return job.result; }
    if (job.status === 'FAILED') {
      lastError = (job.result && job.result.error) || 'Video edit failed';
      const err = new Error(lastError); err.status = job.httpStatus; err.body = job.result;
      throw err;
    }
  }
  lastError = 'Timed out waiting for the edit to finish';
  throw new Error(lastError);
}

async function call(path, { method = 'GET', body, form, timeoutMs = 8000 } = {}) {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeoutMs);
  try {
    const opts = { method, signal: ctrl.signal };
    if (form) opts.body = form;
    else if (body !== undefined) {
      opts.body = typeof body === 'string' ? body : JSON.stringify(body);
      opts.headers = { 'Content-Type': 'application/json' };
    }
    const res = await fetch(`${base()}${path}`, opts);
    const text = await res.text();
    let json = null;
    try { json = text ? JSON.parse(text) : null; } catch { json = null; }
    if (!res.ok) {
      const msg = (json && json.error) || `Server HTTP ${res.status} ${text.slice(0, 120)}`;
      lastError = msg;
      const err = new Error(msg); err.status = res.status; err.body = json;
      throw err;
    }
    lastError = null;
    return json;
  } catch (e) {
    if (e.name === 'AbortError') { lastError = 'Timed out waiting for the server'; throw new Error(lastError); }
    if (!e.status) lastError = e.message === 'Failed to fetch' ? 'Backend not reachable' : e.message;
    throw e;
  } finally {
    clearTimeout(timer);
  }
}

const safe = async (fn, fallback) => { try { return await fn(); } catch { return fallback; } };

// ---------------------------------------------------------------- parsing (mirrors the Android ApiClient)
const num = (v, d) => (typeof v === 'number' && !Number.isNaN(v) ? v : (v != null && v !== '' && !Number.isNaN(Number(v)) ? Number(v) : d));

function parseRecipe(o) {
  return {
    recipeId: o.recipeId || '',
    title: o.title || '',
    cuisine: o.cuisine || '',
    prepTimeMinutes: num(o.prepTimeMinutes, 15),
    cookTimeMinutes: num(o.cookTimeMinutes, 30),
    servings: num(o.servings, 4),
    verificationStatus: o.verificationStatus || 'SAVED',
    description: o.description || '',
    tips: Array.isArray(o.naniTips) ? o.naniTips.map(String) : [],
    ingredients: (o.ingredients || []).map((i) => ({
      name: i.name || '',
      originalExpression: i.originalExpression || '',
      estimatedQuantity: num(i.estimatedQuantity, 1),
      unit: i.unit || '',
      needsUserConfirmation: !!i.needsUserConfirmation,
    })),
    timeline: (o.timeline || []).map((t, k) => ({
      stepNumber: num(t.stepNumber, k + 1),
      translatedInstruction: t.translatedInstruction || '',
      visualCue: t.visualCue || '',
    })),
  };
}

const parseClip = (o) => ({
  clipId: o.clipId || '', title: o.title || '', filename: o.filename || '', source: o.source || '', videoUrl: mediaUrl(o.videoUrl || ''),
});

export const DEFAULT_CONFIG = {
  stylePreset: '', captionStyle: 'auto', captionAnimation: 'auto', captionColor: '', captionHighlightColor: '', captionBgColor: '',
  captionFontSize: 'medium', captionPosition: 'bottom', musicTrack: 'auto', colorLook: 'auto', transition: 'auto',
  clipDuration: 3.0, speed: 1.0, showStepBadges: true, showOutro: true, smartSequence: true, editMode: 'full_story',
  addCaptions: true, format: 'VERTICAL_9_16', title: "Nani's Kitchen Special", extra: {},
};
const EXTRA_KEYS = ['captionFont', 'titleFont', 'vfxLevel', 'particles', 'hookHeadline', 'ctaText', 'stickers', 'jumpCuts', 'targetDurationSec', 'language', 'catchLevel'];

export function parseConfig(o) {
  if (!o) return { ...DEFAULT_CONFIG };
  const c = { ...DEFAULT_CONFIG };
  for (const k of Object.keys(DEFAULT_CONFIG)) if (k !== 'extra' && o[k] !== undefined && o[k] !== null) c[k] = o[k];
  c.extra = {};
  for (const k of EXTRA_KEYS) if (o[k] !== undefined && o[k] !== null) c.extra[k] = o[k];
  return c;
}
function configToJson(c) {
  const { extra, ...rest } = c;
  return { ...rest, ...(extra || {}) };
}

function parseResult(o) {
  const qa = o.qaReport || null;
  const plan = o.editingPlan || null;
  const sv = o.storyVerification || null;
  const tr = Array.isArray(o.transcripts) && o.transcripts.length ? o.transcripts[0] : null;
  const has = (obj, k) => obj && obj[k] !== undefined && obj[k] !== null;
  return {
    status: o.status || '',
    format: o.format || '',
    clipCount: num(o.clipCount, 0),
    editedVideoUrl: mediaUrl(o.editedVideoUrl || ''),
    segments: (o.aiSegments || []).map((s) => ({
      clipName: s.clipName || '', startSec: num(s.startSec, 0), endSec: num(s.endSec, 0), caption: s.caption || '', role: s.role || '',
    })),
    styleApplied: o.styleApplied || '',
    appliedConfig: o.appliedConfig ? parseConfig(o.appliedConfig) : null,
    qaPassed: has(qa, 'qaPassed') ? !!qa.qaPassed : null,
    plannerSource: (plan && plan.plannerSource) || '',
    durationReason: (plan && plan.durationReason) || '',
    totalDurationSec: has(qa, 'totalDurationSec') ? num(qa.totalDurationSec, null) : null,
    transcriptSummary: tr ? `Transcript (${tr.engine || ''}): ${tr.fullText || ''}` : '',
    storyCoherenceScore: has(sv, 'coherenceScore') ? sv.coherenceScore : null,
    storyClarityScore: has(sv, 'clarityScore') ? sv.clarityScore : null,
    storyVisualScore: has(sv, 'visualCompletenessScore') ? sv.visualCompletenessScore : null,
    storyLogLine: (sv && sv.storyLogLine) || '',
    storyVerified: has(sv, 'criticPassed') ? !!sv.criticPassed : null,
  };
}

const parseMenu = (arr) => (Array.isArray(arr) ? arr.map((m) => ({ name: m.name || '', priceInr: num(m.priceInr, 180) })) : []);
const parseChat = (arr) => (Array.isArray(arr) ? arr.map((o) => ({ isUser: o.sender === 'user', text: o.text || '' })) : []);

function ext(blob) {
  const t = (blob && blob.type) || '';
  if (t.includes('mp4')) return t.startsWith('audio') ? 'm4a' : 'mp4';
  if (t.includes('webm')) return 'webm';
  if (t.includes('ogg')) return 'ogg';
  return 'mp4';
}

// ---------------------------------------------------------------- endpoints
export const api = {
  // recipes
  getRecipes: () => safe(async () => (await call('/recipes')).map(parseRecipe), []),
  structureRecipe: (text) => safe(() => call('/recipes/structure', { method: 'POST', body: { text }, timeoutMs: 90000 }), null),
  createRecipe: (d) => safe(async () => {
    const ingredients = d.ingredients.filter((s) => s.trim()).map((s) => ({ name: s.trim(), originalExpression: s.trim() }));
    const steps = d.steps.filter((s) => s.trim()).map((s) => s.trim());
    await call('/recipes', {
      method: 'POST',
      body: { title: d.title.trim(), description: d.description || '', servings: d.servings, prepTimeMinutes: d.prepMinutes, cookTimeMinutes: d.cookMinutes, ingredients, steps },
      timeoutMs: 20000,
    });
    return true;
  }, false),
  deleteRecipe: (id) => safe(async () => { await call(`/recipes/${encodeURIComponent(id)}`, { method: 'DELETE' }); return true; }, false),

  // edited video library
  getEditedVideos: () => safe(async () => (await call('/editor/edited')).map((o) => ({
    videoId: o.videoId || '', title: o.title || '', createdAt: o.createdAt || '', videoUrl: mediaUrl(o.videoUrl || ''),
  })), null),
  deleteEditedVideo: (id) => safe(async () => { await call(`/editor/edited/${encodeURIComponent(id)}`, { method: 'DELETE' }); return true; }, false),

  // capture sessions (phone camera recordings)
  createAndCompleteSession: (dishHint, blob) => safe(async () => {
    const created = await call('/sessions', { method: 'POST', body: { userId: 'usr_nani_001', dishHint } });
    const sid = created.sessionId;
    if (blob) {
      const fd = new FormData(); fd.append('file', blob, `${sid}.${ext(blob)}`);
      await safe(() => call(`/sessions/${sid}/upload`, { method: 'POST', form: fd, timeoutMs: 300000 }), null);
    }
    await call(`/sessions/${sid}/complete`, { method: 'POST', body: { durationSeconds: 60 } });
    return sid;
  }, null),

  // kitchen
  getSeasonal: () => safe(async () => ((await call('/seasonal/recommendations?region=Maharashtra')).recommendations || []).map((r) => ({
    dishName: r.dishName || '', festival: r.festival || '', reason: r.reason || '',
    inStock: r.ingredientsAlreadyInStock || [], missing: r.missingIngredients || [], priceInr: num(r.suggestedSellingPriceInr, 180),
  })), []),
  getMenu: () => safe(async () => parseMenu(await call('/kitchen/menu')), []),
  addMenuItem: (name, priceInr) => safe(async () => parseMenu(await call('/kitchen/menu', { method: 'POST', body: { name, priceInr, isWinterSpecial: true } })), null),
  removeMenuItem: (name) => safe(async () => parseMenu(await call(`/kitchen/menu/${encodeURIComponent(name)}`, { method: 'DELETE' })), null),
  getInventory: () => safe(async () => (await call('/kitchen/inventory')).map((s) => ({
    name: s.name || '', available: num(s.available, 1), unit: s.unit || '', lowStock: !!s.lowStock,
  })), []),

  // kitchen AI assistant
  getChatHistory: () => safe(async () => parseChat(await call('/kitchen/advisor/history?kitchenId=kit_01')), []),
  clearChatHistory: () => safe(async () => { await call('/kitchen/advisor/history?kitchenId=kit_01', { method: 'DELETE' }); return true; }, false),
  advisorChat: (query) => safe(async () => {
    const o = await call('/kitchen/advisor/chat', { method: 'POST', body: { kitchenId: 'kit_01', query }, timeoutMs: 60000 });
    return { reply: o.reply || '', suggestions: o.suggestions || [] };
  }, null),

  // AI video editor
  getEditorClips: () => safe(async () => (await call('/editor/clips')).map(parseClip), []),
  uploadEditorClip: (blob, title, source) => safe(async () => {
    const fd = new FormData();
    fd.append('title', title); fd.append('source', source);
    fd.append('file', blob, `clip_${Date.now()}.${ext(blob)}`);
    return parseClip(await call('/editor/clips/upload', { method: 'POST', form: fd, timeoutMs: 600000 }));
  }, null),
  mergeEditClips: (clipIds, config, customCaptions = [], prompt = '') => safe(async () =>
    parseResult(await runEditJob('merge-edit', { ...configToJson(config), clipIds, customCaptions, prompt })), null),
  editorAiCommand: (command, clipIds, currentConfig, customCaptions = []) => safe(async () => {
    const o = await runEditJob('ai-command', { command, clipIds, customCaptions, currentConfig: configToJson(currentConfig) });
    return {
      reply: o.reply || 'Done, Nani!',
      appliedConfig: parseConfig(o.appliedConfig),
      selectedClipIds: o.selectedClipIds || [],
      editedResult: o.editedResult ? parseResult(o.editedResult) : null,
    };
  }, null),
  getEditorChatHistory: () => safe(async () => parseChat(await call('/editor/ai-history')), []),
  clearEditorChatHistory: () => safe(async () => {
    await call('/editor/ai-history', { method: 'DELETE' });
    return [{ isUser: false, text: 'Namaste Nani! Fresh Video Editor session started. Tell me what video look you want or ask for suggestions!' }];
  }, []),

  // Nani hardware (pendant camera + mic)
  getHardwareStatus: async () => {
    try {
      const o = await call('/hardware/status', { timeoutMs: 4000 });
      const mic = o.mic || {}; const cam = o.camera || {};
      return {
        reachable: true,
        transport: o.transport || 'usb',
        hubOnline: !!o.hubOnline, micReady: !!o.micReady, cameraReady: !!o.cameraReady,
        micPort: mic.port || '', micInfo: mic.info || '', micSimulated: !!mic.simulated,
        micLevelDbfs: num(mic.levelDbfs, -120), micPeakDbfs: num(mic.peakDbfs, -120), micClipping: !!mic.clipping,
        micLostPackets: num(mic.lostPackets, 0), micError: mic.error || '',
        cameraError: cam.error || '', cameraPort: cam.port && cam.port !== 'null' ? cam.port : '', cameraInfo: cam.info || '',
        cameraFps: num(cam.fps, 0), cameraSize: cam.size || '', cameraRotation: num(cam.rotation, 0), cameraFlash: !!cam.flash,
        cameraLogs: cam.logs || [], micLogs: mic.logs || [], wifiDevices: (o.wifiDevices || []).length,
        modes: (o.modes || []).map((m) => ({ id: m.id, label: m.label, available: !!m.available, reason: m.reason || '' })),
      };
    } catch (e) {
      return { ...EMPTY_HW, reachable: false, micError: e.message || '' };
    }
  },
  startHardwareHub: () => safe(async () => { await call('/hardware/hub/start', { method: 'POST', body: {}, timeoutMs: 10000 }); return true; }, false),
  connectHardwareMic: () => safe(async () => { await call('/hardware/mic/connect', { method: 'POST', body: {}, timeoutMs: 10000 }); return true; }, false),
  connectHardwareCamera: () => safe(async () => { await call('/hardware/camera/connect', { method: 'POST', body: {}, timeoutMs: 10000 }); return true; }, false),
  setHardwareMicGain: (level) => safe(async () => { await call('/hardware/mic/gain', { method: 'POST', body: { level } }); return true; }, false),
  runHardwareMicCheck: () => safe(async () => { await call('/hardware/mic/diag', { method: 'POST', body: {} }); return true; }, false),
  cameraControl: (body) => safe(async () => { await call('/hardware/camera/control', { method: 'POST', body }); return true; }, false),
  cameraSnapshotUrl: () => `${base()}/hardware/camera/snapshot?t=${Date.now()}`,
  startMicTest: async () => {
    try { const o = await call('/hardware/mic/test/start', { method: 'POST', body: {} }); return { sessionId: o.sessionId, error: null }; }
    catch (e) { return { sessionId: null, error: e.message || 'Could not start' }; }
  },
  stopMicTest: async (sid) => {
    try {
      const o = await call(`/hardware/mic/test/${sid}/stop`, { method: 'POST', body: {}, timeoutMs: 180000 });
      const a = o.audio || {};
      return {
        audioUrl: mediaUrl(o.audioUrl || ''), durationSec: num(a.durationSec, 0), rmsDbfs: num(a.rmsDbfs, -120),
        peakDbfs: num(a.peakDbfs, -120), lostPackets: num(a.lostPackets, 0), error: o.audioUrl ? '' : (o.error || 'Something went wrong'),
      };
    } catch (e) { return { audioUrl: '', durationSec: 0, rmsDbfs: -120, peakDbfs: -120, lostPackets: 0, error: e.message || 'Something went wrong' }; }
  },
  startHardwareSession: async (mode, dishHint) => {
    try { const o = await call('/hardware/sessions', { method: 'POST', body: { mode, dishHint }, timeoutMs: 10000 }); return { sessionId: o.sessionId, error: null }; }
    catch (e) { return { sessionId: null, error: e.message || 'Something went wrong' }; }
  },
  stopHardwareSession: async (sid) => {
    try {
      const o = await call(`/hardware/sessions/${sid}/stop`, { method: 'POST', body: {}, timeoutMs: 240000 });
      return { clip: o.clip ? parseClip(o.clip) : null, error: o.videoError || o.error || null };
    } catch (e) { return { clip: null, error: e.message || 'Something went wrong' }; }
  },
  cancelHardwareSession: (sid) => safe(() => call(`/hardware/sessions/${sid}`, { method: 'DELETE' }), null),
  uploadHardwareSessionVideo: async (sid, blob, title) => {
    try {
      const fd = new FormData(); fd.append('title', title); fd.append('file', blob, `phone_${Date.now()}.${ext(blob)}`);
      const o = await call(`/hardware/sessions/${sid}/video`, { method: 'POST', form: fd, timeoutMs: 300000 });
      return { clip: o.clip ? parseClip(o.clip) : null, warning: o.warning || null };
    } catch (e) { return { clip: null, warning: e.message || 'Backend not reachable' }; }
  },
  uploadHardwareSessionAudio: async (sid, blob, leadMs, title) => {
    try {
      const fd = new FormData(); fd.append('leadMs', String(Math.round(leadMs))); fd.append('title', title);
      fd.append('file', blob, `phone_audio.${ext(blob)}`);
      const o = await call(`/hardware/sessions/${sid}/audio`, { method: 'POST', form: fd, timeoutMs: 300000 });
      return { clip: o.clip ? parseClip(o.clip) : null, warning: o.warning || null };
    } catch (e) { return { clip: null, warning: e.message || 'Backend not reachable' }; }
  },
};

export const EMPTY_HW = {
  reachable: false, transport: 'usb', hubOnline: false, micReady: false, cameraReady: false, micPort: '', micInfo: '',
  micSimulated: false, micLevelDbfs: -120, micPeakDbfs: -120, micClipping: false, micLostPackets: 0, micError: '',
  cameraError: '', cameraPort: '', cameraInfo: '', cameraFps: 0, cameraSize: '', cameraRotation: 0, cameraFlash: false,
  cameraLogs: [], micLogs: [], wifiDevices: 0, modes: [],
};
