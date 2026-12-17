import React, { useEffect, useState } from 'react';
import { View, Text, StyleSheet, ActivityIndicator } from 'react-native';
import { CheckCircle2 } from 'lucide-react-native';

const STEPS = [
  'Transcribing speech (Hindi / English)...',
  'Identifying ingredients & utensils...',
  'Matching spoken steps to video timestamps...',
  'Generating structured recipe & highlights...',
];

export default function ProcessingScreen({ onDone }) {
  const [stepIdx, setStepIdx] = useState(0);

  useEffect(() => {
    const interval = setInterval(() => {
      setStepIdx((prev) => {
        if (prev + 1 >= STEPS.length) {
          clearInterval(interval);
          setTimeout(onDone, 700);
          return prev;
        }
        return prev + 1;
      });
    }, 900);
    return () => clearInterval(interval);
  }, []);

  return (
    <View style={styles.container}>
      <ActivityIndicator size="large" color="#EA580C" />
      <Text style={styles.title}>AI Cooking Analysis</Text>
      <Text style={styles.subtitle}>Preserving Nani's exact words and visual cues...</Text>

      <View style={styles.card}>
        {STEPS.map((label, idx) => {
          const done = idx <= stepIdx;
          return (
            <View key={label} style={styles.stepRow}>
              <CheckCircle2 size={22} color={done ? '#059669' : '#CBD5E1'} />
              <Text style={[styles.stepText, !done && { color: '#94A3B8' }]}>{label}</Text>
            </View>
          );
        })}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: '#FFFBF5', padding: 24, justifyContent: 'center', alignItems: 'center', gap: 16 },
  title: { fontSize: 26, fontWeight: '800', color: '#1E293B' },
  subtitle: { fontSize: 16, color: '#475569', textAlign: 'center' },
  card: { width: '100%', backgroundColor: '#FFFFFF', borderRadius: 24, padding: 20, borderWidth: 1, borderColor: '#FDE68A', gap: 16, marginTop: 12 },
  stepRow: { flexDirection: 'row', alignItems: 'center', gap: 12 },
  stepText: { fontSize: 16, fontWeight: '700', color: '#1E293B', flex: 1 },
});

