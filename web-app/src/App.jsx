import React, { useCallback, useEffect, useRef, useState } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import { Home, PlusCircle, Store, BookOpen, User, Sparkles, Plus, Volume2, VolumeX, X, Mic, SendHorizontal, WifiOff } from 'lucide-react';
import { api, setServerUrl, lastError } from './api.js';
import { C, Markdown, AlertDialog, listenOnce, speak, stopSpeaking, sameDish, setToastHandler, toast } from './shared.jsx';
import { WelcomeScreen, HomeScreen, ProfileScreen } from './Screens.jsx';
import { KitchenScreen, RecipeScreen, AddDishDialog, LibraryScreen, VideoPlayerScreen } from './Kitchen.jsx';
import EditorLab, { newEditorSession } from './EditorLab.jsx';
import { RecordSheet, RecordingModes, HardwareRecordingScreen, PhoneCameraRecorder, startPhoneAudioRecorder } from './Hardware.jsx';

const PROFILE_KEY = 'nani_profile';
const MODE_KEY = 'nani_record_mode';
const DEFAULT_SUGGESTIONS = ['Check low stock', 'Add Plum Cake to menu at ₹350', "What can I cook today?"];
const FIRST_CHAT = [{ isUser: false, text: 'Namaste Nani! Ask me anything about your winter menu, stock, or festival specials.' }];

const loadProfile = () => { try { return JSON.parse(localStorage.getItem(PROFILE_KEY) || 'null'); } catch { return null; } };

export default function App() {
  const [profile, setProfile] = useState(loadProfile);
  const [screen, setScreenRaw] = useState('home');
  const [aiOpen, setAiOpen] = useState(false);

  const [recipes, setRecipes] = useState([]);
  const [editedVideos, setEditedVideos] = useState([]);
  const [seasonal, setSeasonal] = useState([]);
  const [menuItems, setMenuItems] = useState([]);
  const [inventory, setInventory] = useState([]);
  const [editorClips, setEditorClips] = useState([]);
  const [selectedRecipe, setSelectedRecipe] = useState(null);
  const [selectedVideo, setSelectedVideo] = useState(null);
  const [backendDown, setBackendDown] = useState(false);
  const [reloadTick, setReloadTick] = useState(0);

  const [chatMessages, setChatMessages] = useState(FIRST_CHAT);
  const [chatSuggestions, setChatSuggestions] = useState(DEFAULT_SUGGESTIONS);
  const [chatLoading, setChatLoading] = useState(false);
  const [ttsEnabled, setTtsEnabled] = useState(true);

  const [editor, setEditor] = useState(newEditorSession);
  const updateEditor = useCallback((fn) => setEditor((cur) => (typeof fn === 'function' ? fn(cur) : { ...cur, ...fn })), []);

  const [addDishOpen, setAddDishOpen] = useState(false);
  const [addDishPrefill, setAddDishPrefill] = useState('');

  const [recordSheetOpen, setRecordSheetOpen] = useState(false);
  const [recordMode, setRecordMode] = useState(() => localStorage.getItem(MODE_KEY) || RecordingModes.PHONE);
  const [hwNotice, setHwNotice] = useState(null);
  const [camRec, setCamRec] = useState(null); // { dish, hwSession }
  const [hwRec, setHwRec] = useState(null); // { sid, mode, startedAt, processing, dish }
  const phoneAudioRef = useRef(null); // { rec, leadMs }

  const [listening, setListening] = useState(null); // prompt text while the mic is open
  const recogRef = useRef(null);
  const [toastMsg, setToastMsg] = useState(null);
  const galleryRef = useRef(null);
  const screenRef = useRef(screen); screenRef.current = screen;

  useEffect(() => {
    let t;
    setToastHandler((m) => { setToastMsg(m); clearTimeout(t); t = setTimeout(() => setToastMsg(null), 2600); });
    return () => setToastHandler(null);
  }, []);

  const setScreen = (s) => { setScreenRaw(s); window.scrollTo({ top: 0 }); };

  // Browser back button behaves like Android's Back (sub-screens go up, never out of the app)
  useEffect(() => {
    const onPop = () => {
      const cur = screenRef.current;
      if (aiOpen) { stopSpeaking(); setAiOpen(false); }
      else if (cur === 'recipe_details') setScreenRaw('kitchen');
      else if (cur === 'video_player') setScreenRaw('library');
      else if (cur === 'recordings') setScreenRaw('create');
      else if (cur !== 'home') setScreenRaw('home');
      window.history.pushState(null, '', window.location.href);
    };
    window.history.pushState(null, '', window.location.href);
    window.addEventListener('popstate', onPop);
    return () => window.removeEventListener('popstate', onPop);
  }, [aiOpen]);

  // Reload live data on every screen change (same as the app)
  useEffect(() => {
    if (!profile) return;
    let alive = true;
    (async () => {
      const [r, v, s, m, inv, clips] = await Promise.all([
        api.getRecipes(), api.getEditedVideos(), api.getSeasonal(), api.getMenu(), api.getInventory(), api.getEditorClips(),
      ]);
      if (!alive) return;
      setRecipes(r); if (v) setEditedVideos(v); setSeasonal(s); setMenuItems(m); setInventory(inv); setEditorClips(clips);
      setBackendDown(v === null);
      if (chatMessages.length <= 1) {
        const saved = await api.getChatHistory();
        if (alive && saved.length) setChatMessages(saved);
      }
    })();
    return () => { alive = false; };
  }, [screen, profile, reloadTick]); // eslint-disable-line react-hooks/exhaustive-deps

  // ---------------------------------------------------------------- voice input
  const startVoiceInputFor = (cb, prompt, lang = 'en-IN') => {
    stopSpeaking();
    setListening(prompt);
    recogRef.current = listenOnce(lang, (t) => { setListening(null); cb(t); }, (err) => { setListening(null); if (err) toast(err); });
    if (!recogRef.current) setListening(null);
  };
  const dictateRecipe = (prompt, cb) => startVoiceInputFor(cb, prompt, 'hi-IN');

  // ---------------------------------------------------------------- kitchen AI chat
  const sendChatQuery = async (query) => {
    const q = query.trim(); if (!q) return;
    setChatMessages((m) => [...m, { isUser: true, text: q }]);
    setChatLoading(true);
    const res = await api.advisorChat(q);
    const reply = res ? res.reply : `Could not reach Nani's Kitchen AI${lastError ? ` (${lastError})` : ''}. Please check the server and try again.`;
    setChatMessages((m) => [...m, { isUser: false, text: reply }]);
    if (res && res.suggestions.length) setChatSuggestions(res.suggestions);
    setChatLoading(false);
    if (res && ttsEnabled) speak(reply);
    setMenuItems(await api.getMenu());
    setInventory(await api.getInventory());
  };

  // ---------------------------------------------------------------- uploads + recording
  const onGalleryFile = async (e) => {
    const f = e.target.files && e.target.files[0]; e.target.value = '';
    if (!f) return;
    toast('Uploading clip...');
    const up = await api.uploadEditorClip(f, 'Gallery Clip', 'From Gallery');
    if (up) { setEditorClips((c) => [up, ...c]); toast('Clip added'); } else toast(`Upload failed${lastError ? `: ${lastError}` : ''}`);
  };

  const startRecording = async (mode, dish) => {
    setRecordSheetOpen(false);
    if (mode === RecordingModes.PHONE) { setCamRec({ dish, hwSession: null }); return; }
    if (mode === RecordingModes.PHONE_CAM_HW_MIC) {
      const r = await api.startHardwareSession(mode, dish);
      if (!r.sessionId) { setHwNotice(`Nani mic could not start: ${r.error}`); return; }
      setCamRec({ dish, hwSession: r.sessionId });
      return;
    }
    if (mode === RecordingModes.HW) {
      const r = await api.startHardwareSession(mode, dish);
      if (!r.sessionId) { setHwNotice(`Nani hardware could not start: ${r.error}`); return; }
      setHwRec({ sid: r.sessionId, mode, startedAt: Date.now(), processing: false, dish });
      return;
    }
    if (mode === RecordingModes.HW_CAM_PHONE_MIC) {
      let rec;
      const a0 = performance.now();
      try { rec = await startPhoneAudioRecorder(); } catch (e) {
        setHwNotice(e.name === 'NotAllowedError' ? 'Microphone permission is needed to record sound with the phone.' : `Phone mic could not start: ${e.message}`); return;
      }
      // Clock sync: this device starts recording first; the laptop starts the camera during the request,
      // so the audio leads the video by (request midpoint - recorder start).
      const r0 = performance.now();
      const r = await api.startHardwareSession(mode, dish);
      const r1 = performance.now();
      if (!r.sessionId) { rec.cancel(); setHwNotice(`Nani camera could not start: ${r.error}`); return; }
      phoneAudioRef.current = { rec, leadMs: (r0 + r1) / 2 - a0 };
      setHwRec({ sid: r.sessionId, mode, startedAt: Date.now(), processing: false, dish });
    }
  };

  const onCameraDone = async (blob) => {
    const { dish, hwSession } = camRec; setCamRec(null);
    if (screen !== 'recordings') setScreen('recordings');
    if (hwSession) {
      // Mode 2: stop the Nani mic, then let the backend swap in its (auto-synced) audio
      toast('Saving with Nani mic audio...');
      const stop = await api.stopHardwareSession(hwSession);
      const { clip, warning } = await api.uploadHardwareSessionVideo(hwSession, blob, dish);
      if (clip) setEditorClips((c) => [clip, ...c]);
      const msg = warning || stop.error;
      setHwNotice(!clip ? `Upload failed: ${msg || 'unknown error'}` : msg ? `Saved, but: ${msg}` : 'Saved with Nani mic audio (auto-synced).');
    } else {
      toast('Uploading recording...');
      const up = await api.uploadEditorClip(blob, dish, 'Live Camera');
      if (up) { setEditorClips((c) => [up, ...c]); toast('Recording saved'); } else toast(`Upload failed${lastError ? `: ${lastError}` : ''}`);
      api.createAndCompleteSession(dish, blob);
    }
  };
  const onCameraCancel = () => {
    if (camRec?.hwSession) api.cancelHardwareSession(camRec.hwSession);
    setCamRec(null);
  };

  const onHwStop = async () => {
    const cur = hwRec; if (!cur) return;
    setHwRec({ ...cur, processing: true });
    if (cur.mode === RecordingModes.HW_CAM_PHONE_MIC) {
      const pa = phoneAudioRef.current; phoneAudioRef.current = null;
      const blob = pa ? await pa.rec.stop() : null;
      const stop = await api.stopHardwareSession(cur.sid); // laptop builds the camera video
      const { clip, warning } = blob ? await api.uploadHardwareSessionAudio(cur.sid, blob, pa.leadMs, cur.dish) : { clip: null, warning: 'Phone audio was not recorded' };
      if (clip) setEditorClips((c) => [clip, ...c]);
      setHwNotice(!clip ? `Recording failed: ${warning || stop.error || 'unknown error'}` : warning ? `Saved, but: ${warning}` : `Saved "${clip.title}" - Nani camera video with phone sound.`);
    } else {
      const { clip, error } = await api.stopHardwareSession(cur.sid);
      if (clip) setEditorClips((c) => [clip, ...c]);
      setHwNotice(clip ? `Saved "${clip.title}" from the Nani camera + mic.` : `Recording failed: ${error || 'unknown error'}`);
    }
    setHwRec(null);
  };
  const onHwCancel = () => {
    if (phoneAudioRef.current) { phoneAudioRef.current.rec.cancel(); phoneAudioRef.current = null; }
    if (hwRec) api.cancelHardwareSession(hwRec.sid);
    setHwRec(null);
  };

  // ---------------------------------------------------------------- onboarding
  if (!profile) {
    return (
      <Frame>
        <WelcomeScreen onDone={(p) => { localStorage.setItem(PROFILE_KEY, JSON.stringify(p)); setProfile(p); }} />
      </Frame>
    );
  }

  const tabs = [['home', 'Home', Home], ['create', 'Create', PlusCircle], ['kitchen', 'Kitchen', Store], ['library', 'Library', BookOpen]];
  const isSel = (id) => screen === id || (id === 'create' && screen === 'recordings') || (id === 'kitchen' && screen === 'recipe_details') || (id === 'library' && screen === 'video_player');
  const showExtFab = !['recordings', 'create', 'recipe_details', 'video_player', 'kitchen'].includes(screen);

  return (
    <Frame>
      {/* top bar */}
      <div className="sticky top-0 z-40 flex items-center justify-between" style={{ background: C.cream, padding: '14px 20px', boxShadow: '0 1px 2px rgba(0,0,0,0.06)' }}>
        <div>
          <div style={{ fontSize: 22, fontWeight: 800, color: C.charcoal }}>Namaste, Nani!</div>
          <div style={{ fontSize: 13, fontWeight: 600, color: C.saffron }}>{profile.kitchenName}</div>
        </div>
        <button onClick={() => setScreen('profile')} className="flex items-center justify-center rounded-full" style={{ width: 44, height: 44, background: C.amberLight }}>
          <User size={22} color="#78350F" fill="#78350F" />
        </button>
      </div>
      {backendDown && (
        <div className="flex items-center gap-2" style={{ background: '#FEE2E2', color: '#991B1B', fontSize: 13, fontWeight: 600, padding: '8px 20px' }}>
          <WifiOff size={16} /> Server not reachable. Set the server address in Create → Record.
        </div>
      )}

      <AnimatePresence mode="wait">
        <motion.div key={screen} initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.15 }} style={{ paddingBottom: 90 }}>
          {screen === 'home' && (
            <HomeScreen recipesCount={recipes.length} videosCount={editedVideos.length} lowStockCount={inventory.filter((i) => i.lowStock).length}
              onNavigate={setScreen} onOpenAI={() => setAiOpen(true)} />
          )}
          {(screen === 'create' || screen === 'recordings') && (
            <EditorLab session={editor} update={updateEditor} clips={editorClips}
              onUploadGallery={() => galleryRef.current && galleryRef.current.click()}
              onRecordLive={() => setRecordSheetOpen(true)}
              onStartVoice={(cb) => startVoiceInputFor(cb, "Tell Nani's Video Editor what to change...")}
              onSpeakReply={(t) => { if (ttsEnabled) speak(t); }} />
          )}
          {screen === 'kitchen' && (
            <KitchenScreen menuItems={menuItems} recipes={recipes} seasonal={seasonal}
              onRemoveFromMenu={async (name) => { const m = await api.removeMenuItem(name); if (m) setMenuItems(m); }}
              onAddToMenu={async (name, price) => { const m = await api.addMenuItem(name, price); if (m) setMenuItems(m); }}
              onViewRecipe={(r) => { setSelectedRecipe(r); setScreen('recipe_details'); }}
              onAddRecipeFor={(dish) => { setAddDishPrefill(dish); setAddDishOpen(true); }}
              onDeleteRecipe={async (r) => { if (await api.deleteRecipe(r.recipeId)) setRecipes(await api.getRecipes()); else toast('Could not delete the recipe'); }} />
          )}
          {screen === 'recipe_details' && selectedRecipe && (
            <RecipeScreen recipe={selectedRecipe} onMenu={menuItems.some((m) => sameDish(m.name, selectedRecipe.title))} onBack={() => setScreen('kitchen')}
              onToggleMenu={async () => {
                const existing = menuItems.find((m) => sameDish(m.name, selectedRecipe.title));
                const m = existing ? await api.removeMenuItem(existing.name) : await api.addMenuItem(selectedRecipe.title, 180);
                if (m) setMenuItems(m);
              }}
              onDelete={async () => {
                if (await api.deleteRecipe(selectedRecipe.recipeId)) { setRecipes(await api.getRecipes()); setSelectedRecipe(null); setScreen('kitchen'); }
                else toast('Could not delete the recipe');
              }} />
          )}
          {screen === 'library' && (
            <LibraryScreen videos={editedVideos} onOpen={(v) => { setSelectedVideo(v); setScreen('video_player'); }}
              onDelete={async (v) => { if (await api.deleteEditedVideo(v.videoId)) { const l = await api.getEditedVideos(); if (l) setEditedVideos(l); } else toast('Could not remove the video'); }}
              onCreate={() => setScreen('create')} />
          )}
          {screen === 'video_player' && selectedVideo && <VideoPlayerScreen video={selectedVideo} onBack={() => setScreen('library')} />}
          {screen === 'profile' && <ProfileScreen {...profile} onBack={() => setScreen('home')} />}
        </motion.div>
      </AnimatePresence>

      {/* floating action buttons */}
      <div className="fixed z-40 left-1/2 -translate-x-1/2 w-full max-w-[480px] pointer-events-none" style={{ bottom: 'calc(96px + env(safe-area-inset-bottom))' }}>
        <div className="flex flex-col items-end gap-3" style={{ paddingRight: 16 }}>
          {screen === 'kitchen' && (
            <>
              <button onClick={() => setAiOpen(true)} title="Ask AI" className="pointer-events-auto flex items-center justify-center rounded-full shadow-lg" style={{ width: 40, height: 40, background: C.charcoal }}>
                <Sparkles size={22} color="#fff" />
              </button>
              <button onClick={() => { setAddDishPrefill(''); setAddDishOpen(true); }} title="Add a new dish" className="pointer-events-auto flex items-center justify-center rounded-full shadow-lg" style={{ width: 56, height: 56, background: C.terracotta }}>
                <Plus size={30} color="#fff" />
              </button>
            </>
          )}
          {showExtFab && (
            <button onClick={() => setAiOpen(true)} className="pointer-events-auto flex items-center gap-2 shadow-lg" style={{ height: 56, padding: '0 20px', borderRadius: 28, background: C.charcoal, color: '#fff', fontWeight: 700, fontSize: 16 }}>
              <Sparkles size={22} /> Ask AI
            </button>
          )}
        </div>
      </div>

      {/* bottom navigation */}
      <nav className="fixed bottom-0 left-1/2 -translate-x-1/2 w-full max-w-[480px] z-50 flex" style={{ background: '#fff', boxShadow: '0 -1px 6px rgba(0,0,0,0.06)', height: 'calc(80px + env(safe-area-inset-bottom))', paddingBottom: 'env(safe-area-inset-bottom)' }}>
        {tabs.map(([id, label, Icon]) => {
          const sel = isSel(id);
          return (
            <button key={id} onClick={() => setScreen(id)} className="flex-1 flex flex-col items-center justify-center gap-1">
              <span className="flex items-center justify-center transition-colors" style={{ width: 64, height: 32, borderRadius: 16, background: sel ? '#FFF7ED' : 'transparent' }}>
                <Icon size={24} color={sel ? C.terracotta : C.slate} fill={sel && id === 'create' ? '#FFEDD5' : 'none'} />
              </span>
              <span style={{ fontSize: 12, fontWeight: 700, color: sel ? C.terracotta : C.slate }}>{label}</span>
            </button>
          );
        })}
      </nav>

      <input ref={galleryRef} type="file" accept="video/*" className="hidden" onChange={onGalleryFile} />

      {/* AI kitchen assistant */}
      <AnimatePresence>
        {aiOpen && (
          <AssistantOverlay messages={chatMessages} suggestions={chatSuggestions} isLoading={chatLoading} ttsEnabled={ttsEnabled}
            onToggleTts={() => { const v = !ttsEnabled; setTtsEnabled(v); if (!v) stopSpeaking(); }}
            onDismiss={() => { stopSpeaking(); setAiOpen(false); }}
            onClear={async () => {
              stopSpeaking();
              const ok = await api.clearChatHistory();
              setChatMessages([{ isUser: false, text: ok ? 'Namaste Nani! Fresh conversation started. How can I help your kitchen today?' : 'Namaste Nani! Fresh conversation started.' }]);
              setChatSuggestions(DEFAULT_SUGGESTIONS);
            }}
            onVoiceInput={() => startVoiceInputFor((t) => sendChatQuery(t), 'Ask Nani\'s Kitchen AI...')}
            onSend={sendChatQuery} />
        )}
      </AnimatePresence>

      {recordSheetOpen && (
        <RecordSheet selectedMode={recordMode} onSelectMode={(m) => { setRecordMode(m); localStorage.setItem(MODE_KEY, m); }}
          onSetServer={(u) => { setServerUrl(u); setReloadTick((t) => t + 1); }}
          onStart={startRecording} onDismiss={() => setRecordSheetOpen(false)} />
      )}
      {camRec && <PhoneCameraRecorder dish={camRec.dish} onDone={onCameraDone} onCancel={onCameraCancel} />}
      {hwRec && (
        <HardwareRecordingScreen startedAtMs={hwRec.startedAt} processing={hwRec.processing} onStop={onHwStop} onCancel={onHwCancel}
          phoneLevel={hwRec.mode === RecordingModes.HW_CAM_PHONE_MIC ? () => (phoneAudioRef.current ? phoneAudioRef.current.rec.level() : -90) : null} />
      )}
      {hwNotice && <AlertDialog title="Recording" text={hwNotice} confirm="OK" onConfirm={() => setHwNotice(null)} onDismiss={() => setHwNotice(null)} />}

      {addDishOpen && (
        <AddDishDialog initialName={addDishPrefill} onDismiss={() => setAddDishOpen(false)} onDictate={dictateRecipe}
          onStructure={(text) => api.structureRecipe(text)}
          onSave={async (dish) => {
            const ok = await api.createRecipe(dish);
            if (ok && dish.addToMenu) { const m = await api.addMenuItem(dish.title.trim(), dish.priceInr); if (m) setMenuItems(m); }
            if (ok) setRecipes(await api.getRecipes());
            return ok;
          }} />
      )}

      {listening && (
        <div className="fixed inset-0 z-[100] flex items-end justify-center" style={{ background: 'rgba(15,23,42,0.35)' }} onClick={() => { recogRef.current && recogRef.current.stop(); }}>
          <div className="w-full max-w-[480px] flex flex-col items-center gap-3" style={{ background: '#fff', borderRadius: '28px 28px 0 0', padding: '26px 20px 40px' }}>
            <div className="relative flex items-center justify-center">
              <span className="absolute rounded-full animate-ping" style={{ width: 70, height: 70, background: '#FED7AA' }} />
              <span className="relative flex items-center justify-center rounded-full" style={{ width: 70, height: 70, background: C.terracotta }}><Mic size={32} color="#fff" /></span>
            </div>
            <div style={{ fontSize: 16, fontWeight: 700, color: C.charcoal, textAlign: 'center' }}>{listening}</div>
            <div style={{ fontSize: 13, color: C.slate }}>Listening... tap anywhere to stop</div>
          </div>
        </div>
      )}

      {toastMsg && (
        <div className="fixed left-1/2 -translate-x-1/2 z-[110]" style={{ bottom: 110, background: '#323232', color: '#fff', borderRadius: 20, padding: '10px 18px', fontSize: 14, maxWidth: 420 }}>{toastMsg}</div>
      )}
    </Frame>
  );
}

function Frame({ children }) {
  return (
    <div className="min-h-screen w-full" style={{ background: '#F1EBE3' }}>
      <div className="relative mx-auto w-full max-w-[480px] min-h-screen" style={{ background: C.cream, boxShadow: '0 0 40px rgba(0,0,0,0.06)' }}>
        {children}
      </div>
    </div>
  );
}

function AssistantOverlay({ messages, suggestions, isLoading, ttsEnabled, onToggleTts, onDismiss, onClear, onVoiceInput, onSend }) {
  const [input, setInput] = useState('');
  const end = useRef(null);
  useEffect(() => { end.current?.scrollIntoView({ block: 'end' }); }, [messages, isLoading]);
  const send = (t) => { const v = (t ?? input).trim(); if (!v || isLoading) return; setInput(''); onSend(v); };
  return (
    <motion.div initial={{ y: '100%' }} animate={{ y: 0 }} exit={{ y: '100%' }} transition={{ type: 'tween', duration: 0.25 }}
      className="fixed inset-0 z-[65] flex justify-center" style={{ background: 'transparent' }}>
      <div className="w-full max-w-[480px] h-full flex flex-col" style={{ background: C.cream }}>
        <div className="flex items-center" style={{ padding: '14px 12px 14px 18px', borderBottom: `1px solid ${C.amberBorder}` }}>
          <Sparkles size={24} color={C.terracotta} />
          <span className="flex-1" style={{ marginLeft: 8, fontSize: 19, fontWeight: 800, color: C.charcoal }}>AI Kitchen Assistant</span>
          <button onClick={onToggleTts} className="p-2 rounded-full hover:bg-black/5" title={ttsEnabled ? 'Mute voice' : 'Speak replies'}>
            {ttsEnabled ? <Volume2 size={22} color={C.terracotta} /> : <VolumeX size={22} color={C.slate} />}
          </button>
          <button onClick={onClear} style={{ color: C.terracotta, fontWeight: 700, padding: '6px 10px' }}>Clear</button>
          <button onClick={onDismiss} className="p-2 rounded-full hover:bg-black/5"><X size={24} color={C.charcoal} /></button>
        </div>
        <div className="flex-1 overflow-y-auto flex flex-col gap-3" style={{ padding: 16 }}>
          {messages.map((m, i) => (
            <div key={i} className={`flex ${m.isUser ? 'justify-end' : 'justify-start'}`}>
              <div style={{ maxWidth: 290, padding: '12px 14px', borderRadius: 20, background: m.isUser ? C.terracotta : C.amberLight, color: m.isUser ? '#fff' : C.charcoal, fontSize: 15, lineHeight: '21px' }}>
                {m.isUser ? m.text : <Markdown text={m.text} />}
              </div>
            </div>
          ))}
          {isLoading && (
            <div className="flex">
              <div style={{ padding: '12px 14px', borderRadius: 20, background: C.amberLight, color: C.saffron, fontWeight: 700, fontSize: 14 }}>Nani AI is checking your kitchen...</div>
            </div>
          )}
          <div ref={end} />
        </div>
        <div className="flex gap-2 overflow-x-auto no-scrollbar" style={{ padding: '0 14px 8px' }}>
          {suggestions.map((p) => (
            <button key={p} onClick={() => send(p)} className="shrink-0 whitespace-nowrap"
              style={{ height: 34, padding: '0 14px', borderRadius: 8, border: '1px solid #CBD5E1', background: '#fff', fontWeight: 700, fontSize: 13, color: C.charcoal }}>{p}</button>
          ))}
        </div>
        <div className="flex items-center gap-2" style={{ background: '#fff', padding: '10px 14px calc(10px + env(safe-area-inset-bottom))' }}>
          <button onClick={onVoiceInput} className="shrink-0 flex items-center justify-center" style={{ width: 50, height: 50, borderRadius: 16, background: C.amberLight }}>
            <Mic size={22} color={C.terracotta} />
          </button>
          <input value={input} onChange={(e) => setInput(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter') send(); }}
            placeholder="Ask Nani's Kitchen AI..." className="flex-1 min-w-0 outline-none"
            style={{ height: 54, border: '1px solid #CBD5E1', borderRadius: 16, padding: '0 14px', fontSize: 16, color: C.charcoal }} />
          <button onClick={() => send()} className="shrink-0 flex items-center justify-center" style={{ width: 50, height: 50, borderRadius: 16, background: C.terracotta }}>
            <SendHorizontal size={22} color="#fff" />
          </button>
        </div>
      </div>
    </motion.div>
  );
}
