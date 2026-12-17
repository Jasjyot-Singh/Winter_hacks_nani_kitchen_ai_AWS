import React, { useState, useEffect, useRef } from 'react';
import { View, Text, TouchableOpacity, TextInput, StyleSheet, ScrollView } from 'react-native';
import { Camera, Mic, Pause, Play, Square, Bluetooth } from 'lucide-react-native';
import { CameraView, useCameraPermissions } from 'expo-camera';

export default function CaptureScreen({ onFinishCapture }) {
  const [permission, requestPermission] = useCameraPermissions();
  const cameraRef = useRef(null);
  const [isRecording, setIsRecording] = useState(false);
  const [isPaused, setIsPaused] = useState(false);
  const [seconds, setSeconds] = useState(0);
  const [dishHint, setDishHint] = useState('');
  const [usePendant, setUsePendant] = useState(false);

  useEffect(() => {
    let timer;
    if (isRecording && !isPaused) {
      timer = setInterval(() => setSeconds((s) => s + 1), 1000);
    }
    return () => clearInterval(timer);
  }, [isRecording, isPaused]);

  const formatTime = (secs) => {
    const m = String(Math.floor(secs / 60)).padStart(2, '0');
    const s = String(secs % 60).padStart(2, '0');
    return `${m}:${s}`;
  };

  return (
    <ScrollView contentContainerStyle={styles.container}>
      <Text style={styles.pageTitle}>Smart Cooking Capture</Text>

      <View style={styles.previewBox}>
        {permission?.granted ? (
          <CameraView ref={cameraRef} style={StyleSheet.absoluteFill} facing="back" mode="video" />
        ) : (
          <TouchableOpacity onPress={requestPermission} style={{ alignItems: 'center', gap: 8 }}>
            <Camera size={48} color="#94A3B8" />
            <Text style={styles.previewText}>Tap to Enable Phone Camera</Text>
          </TouchableOpacity>
        )}
        <View style={{ backgroundColor: 'rgba(0,0,0,0.55)', paddingHorizontal: 14, paddingVertical: 6, borderRadius: 12 }}>
          <Text style={styles.timerText}>{formatTime(seconds)}</Text>
        </View>
      </View>

      <View style={styles.statusRow}>
        <View style={styles.pill}>
          <Mic size={16} color="#059669" />
          <Text style={styles.pillText}>Audio: Ready</Text>
        </View>
        <TouchableOpacity style={styles.pill} onPress={() => setUsePendant(!usePendant)}>
          <Bluetooth size={16} color={usePendant ? '#EA580C' : '#64748B'} />
          <Text style={styles.pillText}>{usePendant ? 'Pendant: Paired' : 'Phone Camera'}</Text>
        </TouchableOpacity>
      </View>

      <TextInput
        style={styles.input}
        value={dishHint}
        onChangeText={setDishHint}
        placeholder="Optional: Dish name (e.g., Gajar Ka Halwa)"
      />

      {!isRecording ? (
        <TouchableOpacity
          style={styles.startBtn}
          onPress={() => { setSeconds(0); setIsPaused(false); setIsRecording(true); }}
        >
          <Camera size={26} color="#FFFFFF" />
          <Text style={styles.btnText}>Start Recording</Text>
        </TouchableOpacity>
      ) : (
        <View style={styles.controlsRow}>
          <TouchableOpacity style={styles.pauseBtn} onPress={() => setIsPaused(!isPaused)}>
            {isPaused ? <Play size={24} color="#FFFFFF" /> : <Pause size={24} color="#FFFFFF" />}
            <Text style={styles.btnText}>{isPaused ? 'Resume' : 'Pause'}</Text>
          </TouchableOpacity>
          <TouchableOpacity
            style={styles.stopBtn}
            onPress={() => { setIsRecording(false); onFinishCapture({ dishHint, durationSeconds: seconds }); }}
          >
            <Square size={22} color="#FFFFFF" />
            <Text style={styles.btnText}>Stop & Process</Text>
          </TouchableOpacity>
        </View>
      )}
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  container: { padding: 18, paddingBottom: 110, gap: 16 },
  pageTitle: { fontSize: 24, fontWeight: '800', color: '#1E293B' },
  previewBox: { backgroundColor: '#1E293B', borderRadius: 24, height: 220, alignItems: 'center', justifyContent: 'center', gap: 10 },
  previewText: { color: '#CBD5E1', fontSize: 16, fontWeight: '600' },
  timerText: { color: '#FFFFFF', fontSize: 42, fontWeight: '800' },
  statusRow: { flexDirection: 'row', gap: 10 },
  pill: { flex: 1, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 6, backgroundColor: '#FFFFFF', padding: 12, borderRadius: 16, borderWidth: 1, borderColor: '#FDE68A' },
  pillText: { fontSize: 14, fontWeight: '700', color: '#1E293B' },
  input: { backgroundColor: '#FFFFFF', borderWidth: 1, borderColor: '#FCD34D', borderRadius: 16, padding: 14, fontSize: 17 },
  startBtn: { flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 10, backgroundColor: '#EA580C', padding: 20, borderRadius: 22 },
  controlsRow: { flexDirection: 'row', gap: 12 },
  pauseBtn: { flex: 1, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 8, backgroundColor: '#475569', padding: 18, borderRadius: 20 },
  stopBtn: { flex: 1, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 8, backgroundColor: '#DC2626', padding: 18, borderRadius: 20 },
  btnText: { color: '#FFFFFF', fontSize: 18, fontWeight: '800' },
});

