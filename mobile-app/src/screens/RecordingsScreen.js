import React from 'react';
import { View, Text, TouchableOpacity, StyleSheet, ScrollView } from 'react-native';
import { Film, Sparkles, ArrowLeft } from 'lucide-react-native';

const SAMPLE_RECORDINGS = [
  { id: 'rec_01', title: 'Gajar Ka Halwa — Morning Session', duration: '14:05', date: 'Today, 10:30 AM', status: 'Ready to Edit' },
  { id: 'rec_02', title: 'Til-Gud Laddoo Roasting', duration: '08:20', date: 'Yesterday', status: 'Reel Created' },
  { id: 'rec_03', title: 'Sarson Ka Saag Tempering', duration: '11:45', date: '2 days ago', status: 'Ready to Edit' },
];

export default function RecordingsScreen({ onMakeReel, onBack }) {
  return (
    <ScrollView contentContainerStyle={styles.container}>
      <TouchableOpacity style={styles.backRow} onPress={onBack}>
        <ArrowLeft size={22} color="#1E293B" />
        <Text style={styles.backText}>Back</Text>
      </TouchableOpacity>

      <Text style={styles.pageTitle}>My Recordings</Text>
      <Text style={styles.subtitle}>Select any recording to automatically edit & create a 9:16 Reel with captions.</Text>

      {SAMPLE_RECORDINGS.map((item) => (
        <View key={item.id} style={styles.card}>
          <View style={styles.rowGap}>
            <Film size={22} color="#EA580C" />
            <Text style={styles.cardTitle}>{item.title}</Text>
          </View>
          <Text style={styles.cardMeta}>{item.date} • Duration: {item.duration}</Text>
          <TouchableOpacity style={styles.reelBtn} onPress={() => onMakeReel(item)}>
            <Sparkles size={20} color="#FFFFFF" />
            <Text style={styles.reelBtnText}>Make Reel (Auto-Edit + Captions)</Text>
          </TouchableOpacity>
        </View>
      ))}
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  container: { padding: 18, paddingBottom: 110, gap: 14 },
  backRow: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  backText: { fontSize: 16, fontWeight: '700', color: '#1E293B' },
  pageTitle: { fontSize: 24, fontWeight: '800', color: '#1E293B' },
  subtitle: { fontSize: 15, color: '#475569' },
  card: { backgroundColor: '#FFFFFF', borderRadius: 22, padding: 18, borderWidth: 1, borderColor: '#FDE68A', gap: 10 },
  rowGap: { flexDirection: 'row', alignItems: 'center', gap: 10 },
  cardTitle: { fontSize: 18, fontWeight: '700', color: '#1E293B', flex: 1 },
  cardMeta: { fontSize: 14, color: '#64748B', fontWeight: '600' },
  reelBtn: { flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 8, backgroundColor: '#EA580C', padding: 15, borderRadius: 16, marginTop: 4 },
  reelBtnText: { color: '#FFFFFF', fontSize: 16, fontWeight: '800' },
});

