import React, { useEffect, useRef, useState } from 'react';
import { motion } from 'framer-motion';
import {
  Smartphone, Mic, AudioLines, Video, Cpu, Zap, ZapOff, RotateCw, Minus, Plus, Square, Play, Circle, Server, X, SwitchCamera,
} from 'lucide-react';
import { api, EMPTY_HW, getServerUrl, apiOrigin } from './api.js';
import { C, Field, Spinner } from './shared.jsx';

const Live = '#22C55E'; const Off = '#94A3B8'; const Warn = '#F59E0B'; const Bad = '#DC2626'; const DarkCard = '#0F172A';

export const RecordingModes = {
  PHONE: 'PHONE_CAM_PHONE_MIC',
  PHONE_CAM_HW_MIC: 'PHONE_CAM_HW_MIC',
  HW: 'HW_CAM_HW_MIC',
  HW_CAM_PHONE_MIC: 'HW_CAM_PHONE_MIC',
  needsNaniMic: (m) => m === 'PHONE_CAM_HW_MIC' || m === 'HW_CAM_HW_MIC',
  needsNaniCamera: (m) => m === 'HW_CAM_HW_MIC' || m === 'HW_CAM_PHONE_MIC',
};

const MODE_UI = [
  { id: RecordingModes.PHONE, title: 'Phone camera + phone mic', subtitle: 'Simplest. Everything from this phone.', Cam: Smartphone, MicI: Mic },
  { id: RecordingModes.PHONE_CAM_HW_MIC, title: 'Phone camera + Nani mic', subtitle: 'Phone films, the Nani mic records clear voice. Auto-synced.', Cam: Smartphone, MicI: AudioLines },
  { id: RecordingModes.HW, title: 'Nani camera + Nani mic', subtitle: 'Hands-free: both from the Nani hardware.', Cam: Video, MicI: AudioLines },
  { id: RecordingModes.HW_CAM_PHONE_MIC, title: 'Nani camera + phone mic', subtitle: 'Nani camera films, this phone records the sound.', Cam: Video, MicI: Mic },
];

/** Polls the backend for hardware status while active. */
export function useHardwareStatus(active, intervalMs = 600) {
  const [st, setSt] = useState(EMPTY_HW);
  useEffect(() => {
    if (!active) return undefined;
    let alive = true; let t;
    const tick = async () => {
      const s = await api.getHardwareStatus();
      if (!alive) return;
      setSt(s); t = setTimeout(tick, intervalMs);
    };
    tick();
    return () => { alive = false; clearTimeout(t); };
  }, [active, intervalMs]);
  return st;
}

export function RecordSheet({ selectedMode, onSelectMode, onSetServer, onStart, onDismiss }) {
  const status = useHardwareStatus(true);
  const [dish, setDish] = useState('');
  const modeInfo = status.modes.find((m) => m.id === selectedMode);
  const canStart = selectedMode === RecordingModes.PHONE || modeInfo?.available === true;
  return (
    <div className="fixed inset-0 z-[60] flex items-end justify-center" style={{ background: 'rgba(15,23,42,0.45)' }} onClick={onDismiss}>
      <motion.div initial={{ y: 80, opacity: 0 }} animate={{ y: 0, opacity: 1 }} transition={{ type: 'spring', damping: 26, stiffness: 260 }}
        onClick={(e) => e.stopPropagation()} className="w-full max-w-[480px] overflow-y-auto"
        style={{ background: C.cream, borderRadius: '28px 28px 0 0', maxHeight: '92vh' }}>
        <div className="flex justify-center" style={{ padding: '10px 0 14px' }}><span style={{ width: 32, height: 4, borderRadius: 2, background: '#CBD5E1' }} /></div>
        <div className="flex flex-col" style={{ padding: '0 18px 28px', gap: 12 }}>
          <div style={{ fontSize: 22, fontWeight: 800, color: C.charcoal }}>Record a cooking video</div>
          <div style={{ fontSize: 13, color: C.slate, marginTop: -6 }}>Choose where the picture and the sound come from.</div>
          {MODE_UI.map((m) => {
            const info = status.modes.find((x) => x.id === m.id);
            const available = m.id === RecordingModes.PHONE || info?.available === true;
            const reason = available ? '' : ((info?.reason || '').trim() || (status.reachable ? 'Hardware not connected' : 'Checking...'));
            return <ModeCard key={m.id} ui={m} selected={selectedMode === m.id} available={available} reason={reason} onClick={() => onSelectMode(m.id)} />;
          })}
          {selectedMode !== RecordingModes.PHONE && (
            <HardwarePanel status={status} needMic={RecordingModes.needsNaniMic(selectedMode)} needCamera={RecordingModes.needsNaniCamera(selectedMode)} />
          )}
          <Field label="Dish name (optional)" value={dish} onChange={setDish} />
          <button disabled={!canStart} onClick={() => onStart(selectedMode, dish.trim() || 'Live Kitchen Clip')}
            className="w-full flex items-center justify-center gap-2 disabled:opacity-40"
            style={{ height: 58, borderRadius: 20, background: canStart ? C.terracotta : '#CBD5E1', color: '#fff', fontSize: 17, fontWeight: 700 }}>
            <Circle size={18} fill="#fff" /> {canStart ? 'Start recording' : 'Connect the hardware first'}
          </button>
          <ServerRow status={status} onSetServer={onSetServer} />
        </div>
      </motion.div>
    </div>
  );
}

function ModeCard({ ui, selected, available, reason, onClick }) {
  return (
    <button onClick={onClick} className="w-full flex items-center text-left"
      style={{ background: selected ? '#FFF1E6' : '#fff', border: `${selected ? 2 : 1}px solid ${selected ? C.terracotta : C.amberBorder}`, borderRadius: 18, padding: 14 }}>
      <div className="flex items-center justify-center shrink-0" style={{ width: 52, height: 52, borderRadius: 14, background: selected ? C.terracotta : '#FEF3C7' }}>
        <ui.Cam size={20} color={selected ? '#fff' : C.saffron} /><ui.MicI size={18} color={selected ? '#fff' : C.saffron} />
      </div>
      <div className="flex-1 min-w-0" style={{ marginLeft: 12 }}>
        <div style={{ fontWeight: 700, fontSize: 15, color: C.charcoal }}>{ui.title}</div>
        <div style={{ fontSize: 12, color: C.slate }}>{ui.subtitle}</div>
        <div className="flex items-center" style={{ marginTop: 4, gap: 6 }}>
          <span className="rounded-full shrink-0" style={{ width: 8, height: 8, background: available ? Live : Off }} />
          <span className="truncate" style={{ fontSize: 11, fontWeight: 600, color: available ? C.emerald : C.slate }}>{available ? 'Ready' : reason}</span>
        </div>
      </div>
      <span className="shrink-0 flex items-center justify-center rounded-full" style={{ width: 20, height: 20, margin: '0 10px', border: `2px solid ${selected ? C.terracotta : C.slate}` }}>
        {selected && <span className="rounded-full" style={{ width: 10, height: 10, background: C.terracotta }} />}
      </span>
    </button>
  );
}

function StatusRow({ label, ok, detail, action, onAction }) {
  return (
    <div className="flex items-center w-full">
      <span className="rounded-full shrink-0" style={{ width: 10, height: 10, background: ok ? Live : Off }} />
      <span className="shrink-0" style={{ marginLeft: 10, width: 104, color: '#fff', fontSize: 14, fontWeight: 600 }}>{label}</span>
      <span className="flex-1 line-clamp-2" style={{ color: ok ? '#86EFAC' : '#94A3B8', fontSize: 12 }}>{detail}</span>
      {action && <button onClick={onAction} style={{ color: '#FBBF24', fontWeight: 700, fontSize: 13, padding: '4px 8px' }}>{action}</button>}
    </div>
  );
}

const SmallRound = ({ Icon, onClick }) => (
  <button onClick={onClick} className="flex items-center justify-center rounded-full" style={{ width: 30, height: 30, background: '#334155' }}><Icon size={18} color="#fff" /></button>
);

export function LevelMeter({ levelDbfs, peakDbfs, clipping }) {
  const norm = (db) => Math.min(1, Math.max(0, (db + 60) / 60));
  const level = norm(levelDbfs); const peak = norm(peakDbfs);
  const bar = clipping ? Bad : level > 0.8 ? Warn : Live;
  return (
    <div className="w-full">
      <div className="relative w-full overflow-hidden" style={{ height: 18, borderRadius: 9, background: '#1E293B', border: '1px solid #334155' }}>
        <div className="absolute inset-y-0 left-0" style={{ width: `${level * 100}%`, background: bar, borderRadius: 9, transition: 'width 120ms linear' }} />
        <div className="absolute inset-y-0" style={{ left: `calc(${peak * 100}% - 3px)`, width: 3, background: 'rgba(255,255,255,0.8)', transition: 'left 200ms linear' }} />
      </div>
      <div className="flex justify-between" style={{ paddingTop: 2 }}>
        <span style={{ color: '#64748B', fontSize: 10 }}>quiet</span>
        <span style={{ color: '#CBD5E1', fontSize: 10, fontWeight: 700 }}>{Math.round(Math.max(levelDbfs, -99))} dB</span>
        <span style={{ color: '#64748B', fontSize: 10 }}>loud</span>
      </div>
    </div>
  );
}

/** Live hardware status + mic test tools. */
export function HardwarePanel({ status, needMic, needCamera }) {
  const [gain, setGain] = useState(3);
  const [testState, setTestState] = useState('idle'); // idle | starting | recording | processing | done
  const [testSessionId, setTestSessionId] = useState(null);
  const [testStartedAt, setTestStartedAt] = useState(0);
  const [testElapsed, setTestElapsed] = useState(0);
  const [testResult, setTestResult] = useState(null);
  const [testError, setTestError] = useState('');
  const [showLogs, setShowLogs] = useState(false);
  const [playing, setPlaying] = useState(false);
  const audioRef = useRef(null);
  const sidRef = useRef(null);
  sidRef.current = testSessionId;

  useEffect(() => () => {
    if (audioRef.current) audioRef.current.pause();
    // sheet closed while recording -> tell the laptop to drop it, so the mic is never left "busy"
    if (sidRef.current) api.cancelHardwareSession(sidRef.current);
  }, []);
  useEffect(() => {
    if (testState !== 'recording') return undefined;
    const t = setInterval(() => setTestElapsed(Date.now() - testStartedAt), 250);
    return () => clearInterval(t);
  }, [testState, testStartedAt]);

  const onTest = async () => {
    if (testState === 'idle' || testState === 'done') {
      setTestError(''); setTestResult(null);
      if (audioRef.current) { audioRef.current.pause(); audioRef.current = null; } setPlaying(false);
      setTestState('starting');
      const start = await api.startMicTest();
      if (!start.sessionId) { setTestError(start.error || 'Could not start'); setTestState('idle'); return; }
      setTestSessionId(start.sessionId); setTestStartedAt(Date.now()); setTestElapsed(0); setTestState('recording');
    } else if (testState === 'recording') {
      const sid = testSessionId; if (!sid) return;
      setTestState('processing');
      const r = await api.stopMicTest(sid);
      setTestSessionId(null);
      if (r.error) { setTestError(r.error); setTestState('idle'); } else { setTestResult(r); setTestState('done'); }
    }
  };

  const togglePlay = () => {
    if (audioRef.current) { audioRef.current.pause(); audioRef.current = null; }
    if (playing) { setPlaying(false); return; }
    const a = new Audio(testResult.audioUrl);
    a.onended = () => setPlaying(false);
    a.play().then(() => setPlaying(true)).catch((e) => setTestError(`Playback failed: ${e.message}`));
    audioRef.current = a;
  };

  const secs = Math.floor(testElapsed / 1000);
  const mmss = (s) => `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`;
  const logLines = [...(needMic ? [status.micInfo, ...status.micLogs] : []), ...(needCamera ? [status.cameraInfo, ...status.cameraLogs] : [])].filter((l) => l && String(l).trim());

  return (
    <div className="flex flex-col" style={{ background: DarkCard, borderRadius: 20, padding: 16, gap: 10 }}>
      <div className="flex items-center">
        <Cpu size={22} color="#FBBF24" />
        <span className="flex-1" style={{ marginLeft: 8, color: '#fff', fontWeight: 700, fontSize: 16 }}>Nani hardware</span>
        <span style={{ color: '#94A3B8', fontSize: 12 }}>{status.transport === 'wifi' ? 'via Wi-Fi' : 'via laptop (USB)'}</span>
      </div>
      {status.transport !== 'wifi' && (
        <StatusRow label="Laptop hub" ok={status.hubOnline}
          detail={!status.reachable ? 'Backend not reachable' : status.hubOnline ? 'Online' : 'Offline'}
          action={status.reachable && !status.hubOnline ? 'Start' : null} onAction={() => api.startHardwareHub()} />
      )}
      {needMic && (
        <StatusRow label="Nani mic" ok={status.micReady}
          detail={status.micReady && status.micSimulated ? 'Simulated (no hardware)' : status.micReady ? `Live on ${status.micPort || 'Wi-Fi'}` : status.micError || 'Not connected'}
          action={status.hubOnline && !status.micReady ? 'Retry' : null} onAction={() => api.connectHardwareMic()} />
      )}
      {needCamera && (
        <StatusRow label="Nani camera" ok={status.cameraReady}
          detail={status.cameraReady ? `Live on ${status.cameraPort || 'Wi-Fi'}  |  ${Math.round(status.cameraFps)} fps  |  ${status.cameraSize}` : status.cameraError || 'Not connected'}
          action={status.hubOnline && !status.cameraReady ? 'Retry' : null} onAction={() => api.connectHardwareCamera()} />
      )}
      {needCamera && status.cameraReady && (
        <>
          <CameraPreview active rotation={status.cameraRotation} height={220} />
          <div className="flex gap-2">
            <CamButton Icon={status.cameraFlash ? ZapOff : Zap} label={status.cameraFlash ? 'Turn light off' : 'Turn light on'} onClick={() => api.cameraControl({ flash: true })} />
            <CamButton Icon={RotateCw} label={`Rotate ${status.cameraRotation}°`} onClick={() => api.cameraControl({ rotation: (status.cameraRotation + 90) % 360 })} />
          </div>
          <div style={{ color: '#CBD5E1', fontSize: 12 }}>Point the camera at the stove. Rotate until the preview is upright - recordings use the same rotation.</div>
        </>
      )}
      {needMic && (status.micReady || testState === 'recording' || testState === 'processing') && (
        <>
          <LevelMeter levelDbfs={status.micLevelDbfs} peakDbfs={status.micPeakDbfs} clipping={status.micClipping} />
          <div style={{ color: status.micClipping ? '#FCA5A5' : '#CBD5E1', fontSize: 12 }}>
            {status.micClipping ? 'Too loud - lower the gain' : status.micLevelDbfs < -55 ? 'Very quiet - speak near the mic or raise the gain' : 'Speak or tap a spoon - the bar should move'}
          </div>
          <div className="flex items-center gap-2">
            <span style={{ color: '#fff', fontSize: 13, fontWeight: 600 }}>Gain</span>
            <SmallRound Icon={Minus} onClick={() => { if (gain > 0) { const g = gain - 1; setGain(g); api.setHardwareMicGain(g); } }} />
            <span style={{ color: '#fff', fontWeight: 700, fontSize: 15, width: 18, textAlign: 'center' }}>{gain}</span>
            <SmallRound Icon={Plus} onClick={() => { if (gain < 8) { const g = gain + 1; setGain(g); api.setHardwareMicGain(g); } }} />
            <span className="flex-1" />
            <button onClick={async () => { await api.runHardwareMicCheck(); setShowLogs(true); }} style={{ color: '#FBBF24', fontWeight: 700, fontSize: 14, padding: '6px 10px' }}>Mic check</button>
          </div>
          <button onClick={onTest} disabled={testState === 'starting' || testState === 'processing'}
            className="w-full flex items-center justify-center gap-[6px] disabled:opacity-60"
            style={{ height: 52, borderRadius: 14, background: testState === 'recording' ? Bad : '#334155', color: '#fff', fontWeight: 700, fontSize: 15 }}>
            {testState === 'recording' ? <Square size={18} fill="#fff" /> : <Mic size={20} />}
            {testState === 'starting' ? 'Starting...' : testState === 'recording' ? `Stop recording  ${mmss(secs)}` : testState === 'processing' ? 'Saving...' : testState === 'done' ? 'Record again with Nani mic' : 'Record with Nani mic'}
          </button>
          {testState === 'recording' && <div style={{ color: '#FCA5A5', fontSize: 12 }}>Recording from the Nani mic - talk, cook, take as long as you like. Tap Stop to finish.</div>}
        </>
      )}
      {testError && <div style={{ color: '#FCA5A5', fontSize: 12 }}>{testError}</div>}
      {testResult && (
        <div className="flex items-center w-full" style={{ borderRadius: 14, background: '#1E293B', padding: 10 }}>
          <button onClick={togglePlay} className="p-1">{playing ? <Square size={28} color={Live} fill={Live} /> : <Play size={32} color={Live} fill={Live} />}</button>
          <div className="flex-1" style={{ marginLeft: 6 }}>
            <div style={{ color: '#fff', fontWeight: 700, fontSize: 14 }}>Nani mic recording - {Math.floor(testResult.durationSec / 60)}:{String(Math.floor(testResult.durationSec) % 60).padStart(2, '0')}</div>
            <div style={{ color: '#CBD5E1', fontSize: 11 }}>
              Peak {Math.round(testResult.peakDbfs)} dB  |  avg {Math.round(testResult.rmsDbfs)} dB  |  {testResult.peakDbfs < -50 ? 'Almost silent - check the wiring' : testResult.peakDbfs > -1 ? 'Clipping - lower the gain' : testResult.lostPackets > 0 ? `${testResult.lostPackets} audio packets lost - try a shorter USB cable` : 'Sounds good'}
            </div>
          </div>
        </div>
      )}
      {logLines.length > 0 && (
        <>
          <button onClick={() => setShowLogs(!showLogs)} className="self-start" style={{ color: '#93C5FD', fontSize: 12 }}>{showLogs ? 'Hide device log' : 'Show device log'}</button>
          {showLogs && (
            <div className="w-full" style={{ borderRadius: 10, background: '#000', padding: 8 }}>
              {logLines.slice(-12).map((l, i) => <div key={i} style={{ color: '#86EFAC', fontSize: 10, fontFamily: 'monospace' }}>{l}</div>)}
            </div>
          )}
        </>
      )}
    </div>
  );
}

const CamButton = ({ Icon, label, onClick }) => (
  <button onClick={onClick} className="flex-1 flex items-center justify-center gap-[6px]" style={{ background: '#334155', borderRadius: 12, padding: '8px 8px' }}>
    <Icon size={18} color="#FBBF24" /><span style={{ fontSize: 13, fontWeight: 600, color: '#fff' }}>{label}</span>
  </button>
);

/** Backend address: laptop by default; a deployed URL can be saved in this browser. */
function ServerRow({ status, onSetServer }) {
  const [editing, setEditing] = useState(false);
  const serverUrl = getServerUrl();
  const [text, setText] = useState(serverUrl);
  return (
    <div className="flex flex-col" style={{ background: '#fff', border: `1px solid ${C.amberBorder}`, borderRadius: 16, padding: 12, gap: 6 }}>
      <div className="flex items-center">
        <Server size={18} color={C.saffron} />
        <div className="flex-1 min-w-0" style={{ marginLeft: 8 }}>
          <div style={{ fontWeight: 700, fontSize: 13, color: C.charcoal }}>Server</div>
          <div className="truncate" style={{ fontSize: 12, color: status.reachable ? C.emerald : Bad }}>
            {(serverUrl || `Laptop (${apiOrigin()})`) + (status.reachable ? '  -  connected' : '  -  not reachable')}
          </div>
        </div>
        <button onClick={() => setEditing(!editing)} style={{ color: C.terracotta, fontWeight: 700, fontSize: 14, padding: '6px 10px' }}>{editing ? 'Close' : 'Change'}</button>
      </div>
      {editing && (
        <>
          <Field label="Deployed server URL (leave empty for laptop)" placeholder="https://your-server.example.com" value={text} onChange={setText} />
          <div className="flex gap-2">
            <button onClick={() => { onSetServer(text.trim()); setEditing(false); }} style={{ background: C.charcoal, color: '#fff', borderRadius: 20, padding: '8px 20px', fontWeight: 600 }}>Save</button>
            <button onClick={() => { setText(''); onSetServer(''); setEditing(false); }} style={{ border: '1px solid #94A3B8', color: C.terracotta, borderRadius: 20, padding: '8px 20px', fontWeight: 600 }}>Use laptop</button>
          </div>
        </>
      )}
    </div>
  );
}

/** Live view of the Nani camera (polls the latest frame ~6 times a second). */
export function CameraPreview({ active, rotation, height = 220 }) {
  const [src, setSrc] = useState(null);
  const [box, setBox] = useState({ w: 0, h: 0 });
  const urlRef = useRef(null);
  useEffect(() => {
    if (!active) return undefined;
    let alive = true; let t;
    const tick = async () => {
      try {
        const res = await fetch(api.cameraSnapshotUrl(), { cache: 'no-store' });
        if (res.ok) {
          const b = await res.blob();
          if (alive && b.size) {
            const u = URL.createObjectURL(b);
            if (urlRef.current) URL.revokeObjectURL(urlRef.current);
            urlRef.current = u; setSrc(u);
          }
        }
      } catch { /* keep the last frame */ }
      if (alive) t = setTimeout(tick, 160);
    };
    tick();
    return () => { alive = false; clearTimeout(t); };
  }, [active]);
  useEffect(() => () => { if (urlRef.current) URL.revokeObjectURL(urlRef.current); }, []);
  const sideways = rotation % 180 === 90;
  const k = sideways && box.w ? box.h / box.w : 1;
  return (
    <div className="relative w-full flex items-center justify-center overflow-hidden" style={{ height, borderRadius: 16, background: '#000' }}>
      {!src ? <span style={{ color: '#94A3B8', fontSize: 13 }}>Waiting for the camera picture...</span> : (
        <img src={src} alt="Nani camera live view" onLoad={(e) => setBox({ w: e.target.naturalWidth, h: e.target.naturalHeight })}
          className="w-full h-full object-contain" style={{ transform: `rotate(${rotation}deg) scale(${k})` }} />
      )}
      <div className="absolute flex items-center" style={{ top: 8, left: 8, borderRadius: 8, background: 'rgba(0,0,0,0.55)', padding: '3px 8px', gap: 5 }}>
        <span className="rounded-full" style={{ width: 7, height: 7, background: src ? Live : Off }} />
        <span style={{ color: '#fff', fontSize: 10, fontWeight: 700 }}>LIVE</span>
      </div>
    </div>
  );
}

/** Full-screen recorder for modes 3 + 4 (Nani camera): live preview, timer, sound level, stop.
 *  phoneLevel != null means the sound comes from this device's mic (mode 4). */
export function HardwareRecordingScreen({ startedAtMs, processing, onStop, onCancel, phoneLevel }) {
  const status = useHardwareStatus(!processing, 400);
  const [now, setNow] = useState(Date.now());
  const [lvl, setLvl] = useState(-90);
  useEffect(() => {
    if (processing) return undefined;
    const t = setInterval(() => { setNow(Date.now()); if (phoneLevel) setLvl(phoneLevel()); }, phoneLevel ? 120 : 250);
    return () => clearInterval(t);
  }, [processing, phoneLevel]);
  const secs = Math.max(0, Math.floor((now - startedAtMs) / 1000));
  const blink = Math.floor(now / 500) % 2 === 0;
  return (
    <div className="fixed inset-0 z-[90] flex items-center justify-center" style={{ background: DarkCard }}>
      <div className="w-full max-w-[480px] flex flex-col items-center" style={{ padding: 28, gap: 18 }}>
        {processing ? (
          <>
            <Spinner size={40} />
            <div style={{ color: '#fff', fontSize: 17, fontWeight: 700 }}>Putting the video and sound together...</div>
          </>
        ) : (
          <>
            <div className="flex items-center">
              <span className="rounded-full" style={{ width: 14, height: 14, background: blink ? Bad : 'rgba(220,38,38,0.3)' }} />
              <span style={{ marginLeft: 10, color: '#fff', fontSize: 34, fontWeight: 800, fontFamily: 'monospace' }}>
                REC  {String(Math.floor(secs / 60)).padStart(2, '0')}:{String(secs % 60).padStart(2, '0')}
              </span>
            </div>
            <CameraPreview active={!processing} rotation={status.cameraRotation} height={240} />
            <div style={{ color: '#CBD5E1', fontSize: 15 }}>{phoneLevel ? 'Nani camera + phone mic are recording' : 'Nani camera + Nani mic are recording'}</div>
            {phoneLevel ? <LevelMeter levelDbfs={lvl} peakDbfs={lvl} clipping={lvl > -1} />
              : <LevelMeter levelDbfs={status.micLevelDbfs} peakDbfs={status.micPeakDbfs} clipping={status.micClipping} />}
            {!status.cameraReady && status.reachable && <div style={{ color: '#FCA5A5', fontWeight: 700 }}>Camera signal lost!</div>}
            {!phoneLevel && !status.micReady && status.reachable && <div style={{ color: '#FCA5A5', fontWeight: 700 }}>Mic signal lost!</div>}
            <button onClick={onStop} className="flex items-center justify-center rounded-full" style={{ width: 96, height: 96, background: Bad }}>
              <Square size={44} color="#fff" fill="#fff" />
            </button>
            <button onClick={onCancel} style={{ color: '#94A3B8', padding: '8px 14px' }}>Discard</button>
          </>
        )}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- browser media helpers

function pickMime(kind) {
  const list = kind === 'video'
    ? ['video/mp4;codecs=avc1.42E01E,mp4a.40.2', 'video/mp4', 'video/webm;codecs=vp9,opus', 'video/webm;codecs=vp8,opus', 'video/webm']
    : ['audio/mp4', 'audio/webm;codecs=opus', 'audio/webm', 'audio/ogg'];
  if (typeof MediaRecorder === 'undefined') return '';
  return list.find((m) => MediaRecorder.isTypeSupported(m)) || '';
}

/** Records sound from this device's mic (mode 4). Returns { stop(): Promise<Blob>, cancel(), level(): dBFS }. */
export async function startPhoneAudioRecorder() {
  const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false } });
  const mime = pickMime('audio');
  const rec = new MediaRecorder(stream, mime ? { mimeType: mime } : undefined);
  const chunks = [];
  rec.ondataavailable = (e) => { if (e.data && e.data.size) chunks.push(e.data); };
  const ctx = new (window.AudioContext || window.webkitAudioContext)();
  const src = ctx.createMediaStreamSource(stream);
  const an = ctx.createAnalyser(); an.fftSize = 1024; src.connect(an);
  const buf = new Float32Array(an.fftSize);
  rec.start(1000);
  const cleanup = () => { stream.getTracks().forEach((t) => t.stop()); try { ctx.close(); } catch { /* closed */ } };
  return {
    level: () => {
      an.getFloatTimeDomainData(buf);
      let peak = 0; for (let i = 0; i < buf.length; i++) peak = Math.max(peak, Math.abs(buf[i]));
      return peak <= 0 ? -90 : 20 * Math.log10(peak);
    },
    stop: () => new Promise((resolve) => {
      rec.onstop = () => { cleanup(); resolve(new Blob(chunks, { type: rec.mimeType || mime || 'audio/webm' })); };
      try { rec.stop(); } catch { cleanup(); resolve(null); }
    }),
    cancel: () => { try { rec.stop(); } catch { /* stopped */ } cleanup(); },
  };
}

/** In-browser replacement for Android's system camera app: live preview, record, stop. */
export function PhoneCameraRecorder({ dish, onDone, onCancel }) {
  const videoRef = useRef(null);
  const streamRef = useRef(null);
  const recRef = useRef(null);
  const chunksRef = useRef([]);
  const [facing, setFacing] = useState('environment');
  const [recording, setRecording] = useState(false);
  const [startedAt, setStartedAt] = useState(0);
  const [now, setNow] = useState(Date.now());
  const [error, setError] = useState('');

  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        if (streamRef.current) streamRef.current.getTracks().forEach((t) => t.stop());
        const s = await navigator.mediaDevices.getUserMedia({ video: { facingMode: facing, width: { ideal: 1080 }, height: { ideal: 1920 } }, audio: true });
        if (!alive) { s.getTracks().forEach((t) => t.stop()); return; }
        streamRef.current = s;
        if (videoRef.current) { videoRef.current.srcObject = s; videoRef.current.play().catch(() => {}); }
        setError('');
      } catch (e) {
        setError(e.name === 'NotAllowedError' ? 'Camera and microphone permission is needed to record.' : `Camera could not start: ${e.message}`);
      }
    })();
    return () => { alive = false; };
  }, [facing]);
  useEffect(() => () => { if (streamRef.current) streamRef.current.getTracks().forEach((t) => t.stop()); }, []);
  useEffect(() => {
    if (!recording) return undefined;
    const t = setInterval(() => setNow(Date.now()), 250);
    return () => clearInterval(t);
  }, [recording]);

  const start = () => {
    if (!streamRef.current) return;
    const mime = pickMime('video');
    const rec = new MediaRecorder(streamRef.current, mime ? { mimeType: mime, videoBitsPerSecond: 6_000_000 } : undefined);
    chunksRef.current = [];
    rec.ondataavailable = (e) => { if (e.data && e.data.size) chunksRef.current.push(e.data); };
    rec.onstop = () => {
      const blob = new Blob(chunksRef.current, { type: rec.mimeType || mime || 'video/webm' });
      if (streamRef.current) streamRef.current.getTracks().forEach((t) => t.stop());
      onDone(blob);
    };
    rec.start(1000);
    recRef.current = rec;
    setStartedAt(Date.now()); setNow(Date.now()); setRecording(true);
  };
  const stop = () => { setRecording(false); try { recRef.current && recRef.current.stop(); } catch { /* stopped */ } };
  const cancel = () => {
    if (recRef.current && recording) { recRef.current.onstop = null; try { recRef.current.stop(); } catch { /* stopped */ } }
    if (streamRef.current) streamRef.current.getTracks().forEach((t) => t.stop());
    onCancel();
  };
  const secs = Math.max(0, Math.floor((now - startedAt) / 1000));

  return (
    <div className="fixed inset-0 z-[90] flex items-center justify-center" style={{ background: '#000' }}>
      <div className="relative w-full max-w-[480px] h-full flex flex-col">
        <video ref={videoRef} muted playsInline className="flex-1 w-full object-cover" style={{ minHeight: 0, background: '#000' }} />
        <div className="absolute top-0 inset-x-0 flex items-center justify-between" style={{ padding: 16 }}>
          <button onClick={cancel} className="rounded-full p-2" style={{ background: 'rgba(0,0,0,0.45)' }}><X size={24} color="#fff" /></button>
          <div className="flex items-center gap-2 rounded-full" style={{ background: 'rgba(0,0,0,0.45)', padding: '6px 14px' }}>
            {recording && <span className="rounded-full animate-pulse" style={{ width: 10, height: 10, background: Bad }} />}
            <span style={{ color: '#fff', fontWeight: 700, fontFamily: recording ? 'monospace' : undefined }}>
              {recording ? `${String(Math.floor(secs / 60)).padStart(2, '0')}:${String(secs % 60).padStart(2, '0')}` : dish}
            </span>
          </div>
          <button onClick={() => !recording && setFacing(facing === 'environment' ? 'user' : 'environment')} disabled={recording}
            className="rounded-full p-2 disabled:opacity-40" style={{ background: 'rgba(0,0,0,0.45)' }}><SwitchCamera size={24} color="#fff" /></button>
        </div>
        {error && <div className="absolute inset-x-6 top-1/2 -translate-y-1/2 text-center" style={{ color: '#FCA5A5', fontWeight: 700 }}>{error}</div>}
        <div className="flex justify-center" style={{ padding: '20px 0 34px', background: 'rgba(0,0,0,0.6)' }}>
          <button onClick={recording ? stop : start} disabled={!!error} className="flex items-center justify-center rounded-full disabled:opacity-40"
            style={{ width: 78, height: 78, border: '4px solid #fff', background: 'transparent' }}>
            {recording ? <span style={{ width: 30, height: 30, borderRadius: 6, background: Bad }} /> : <span className="rounded-full" style={{ width: 60, height: 60, background: Bad }} />}
          </button>
        </div>
      </div>
    </div>
  );
}
