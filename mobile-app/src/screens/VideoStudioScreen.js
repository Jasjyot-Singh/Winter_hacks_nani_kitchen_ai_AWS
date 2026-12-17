import React, { useState } from 'react';
import { View, Text, TouchableOpacity, StyleSheet, ScrollView } from 'react-native';
import { Video, Share2, Download, Check } from 'lucide-react-native';

export default function VideoStudioScreen({ videoData, onSaveToLibrary }) {
  const [format, setFormat] = useState('VERTICAL_9_16');
  const [subtitles, setSubtitles] = useState(true);

  return (
    <ScrollView contentContainerStyle={styles.container}>
      <Text style={styles.pageTitle}>AI Video Studio</Text>

      <View style={styles.toggleRow}>
        <TouchableOpacity
          style={[styles.toggleBtn, format === 'VERTICAL_9_16' && styles.toggleActive]}
          onPress={() => setFormat('VERTICAL_9_16')}
        >
          <Text style={[styles.toggleText, format === 'VERTICAL_9_16' && { color: '#FFFFFF' }]}>Vertical (Reels)</Text>
        </TouchableOpacity>
        <TouchableOpacity
          style={[styles.toggleBtn, format === 'HORIZONTAL_16_9' && styles.toggleActive]}
          onPress={() => setFormat('HORIZONTAL_16_9')}
        >
          <Text style={[styles.toggleText, format === 'HORIZONTAL_16_9' && { color: '#FFFFFF' }]}>Horizontal (YouTube)</Text>
        </TouchableOpacity>
      </View>

      <View
        style={[
          styles.playerBox,
          format === 'VERTICAL_9_16'
            ? { aspectRatio: 9 / 16, width: 220, height: undefined, alignSelf: 'center' }
            : { aspectRatio: 16 / 9, width: '100%', height: undefined },
        ]}
      >
        <Video size={48} color="#FFFFFF" />
        <Text style={styles.playerText}>
          {format === 'VERTICAL_9_16' ? '9:16 Short-Form Reel (58s)' : '16:9 Full Recipe Video (3m 30s)'}
        </Text>
        <Text style={styles.subText}>{subtitles ? 'Subtitles: ON (Hindi + English)' : 'Subtitles: OFF'}</Text>
      </View>

      <TouchableOpacity style={styles.subBtn} onPress={() => setSubtitles(!subtitles)}>
        <Check size={20} color="#059669" />
        <Text style={styles.subBtnText}>Toggle Subtitles ({subtitles ? 'Enabled' : 'Disabled'})</Text>
      </TouchableOpacity>

      {videoData?.socialContent && (
        <View style={styles.card}>
          <Text style={styles.cardTitle}>{videoData.socialContent.title}</Text>
          <Text style={styles.cardBody}>{videoData.socialContent.instagramCaption}</Text>
          <Text style={styles.tags}>{videoData.socialContent.hashtags?.join(' ')}</Text>
        </View>
      )}

      <View style={styles.actionRow}>
        <TouchableOpacity style={styles.exportBtn} onPress={onSaveToLibrary}>
          <Download size={20} color="#FFFFFF" />
          <Text style={styles.btnText}>Save to Library</Text>
        </TouchableOpacity>
        <TouchableOpacity style={styles.shareBtn} onPress={onSaveToLibrary}>
          <Share2 size={20} color="#FFFFFF" />
          <Text style={styles.btnText}>Share</Text>
        </TouchableOpacity>
      </View>
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  container: { padding: 18, paddingBottom: 110, gap: 16 },
  pageTitle: { fontSize: 24, fontWeight: '800', color: '#1E293B' },
  toggleRow: { flexDirection: 'row', gap: 10 },
  toggleBtn: { flex: 1, padding: 14, borderRadius: 16, backgroundColor: '#FFFFFF', borderWidth: 1, borderColor: '#FDE68A', alignItems: 'center' },
  toggleActive: { backgroundColor: '#EA580C', borderColor: '#EA580C' },
  toggleText: { fontSize: 15, fontWeight: '700', color: '#1E293B' },
  playerBox: { backgroundColor: '#1E293B', borderRadius: 24, height: 220, alignItems: 'center', justifyContent: 'center', gap: 8 },
  playerText: { color: '#FFFFFF', fontSize: 18, fontWeight: '700' },
  subText: { color: '#FCD34D', fontSize: 14, fontWeight: '600' },
  subBtn: { flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 8, backgroundColor: '#FFFFFF', padding: 14, borderRadius: 16, borderWidth: 1, borderColor: '#FDE68A' },
  subBtnText: { fontSize: 16, fontWeight: '700', color: '#1E293B' },
  card: { backgroundColor: '#FFFFFF', borderRadius: 24, padding: 18, borderWidth: 1, borderColor: '#FDE68A', gap: 8 },
  cardTitle: { fontSize: 18, fontWeight: '700', color: '#1E293B' },
  cardBody: { fontSize: 15, color: '#475569' },
  tags: { fontSize: 14, fontWeight: '700', color: '#EA580C' },
  actionRow: { flexDirection: 'row', gap: 12 },
  exportBtn: { flex: 1, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 8, backgroundColor: '#059669', padding: 18, borderRadius: 20 },
  shareBtn: { flex: 1, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 8, backgroundColor: '#EA580C', padding: 18, borderRadius: 20 },
  btnText: { fontSize: 17, fontWeight: '800', color: '#FFFFFF' },
});

