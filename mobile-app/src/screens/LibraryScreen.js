import React, { useState } from 'react';
import { View, Text, TouchableOpacity, TextInput, StyleSheet, ScrollView } from 'react-native';
import { Search, BookOpen, Video } from 'lucide-react-native';

export default function LibraryScreen({ recipes, onSelectRecipe, onSelectVideo }) {
  const [tab, setTab] = useState('recipes');
  const [query, setQuery] = useState('');

  const filtered = recipes.filter((r) => r.title.toLowerCase().includes(query.toLowerCase()));

  return (
    <ScrollView contentContainerStyle={styles.container}>
      <Text style={styles.pageTitle}>Recipe & Video Library</Text>

      <View style={styles.searchBox}>
        <Search size={20} color="#64748B" />
        <TextInput
          style={styles.searchInput}
          value={query}
          onChangeText={setQuery}
          placeholder="Search winter recipes..."
        />
      </View>

      <View style={styles.toggleRow}>
        <TouchableOpacity
          style={[styles.toggleBtn, tab === 'recipes' && styles.toggleActive]}
          onPress={() => setTab('recipes')}
        >
          <BookOpen size={18} color={tab === 'recipes' ? '#FFFFFF' : '#1E293B'} />
          <Text style={[styles.toggleText, tab === 'recipes' && { color: '#FFFFFF' }]}>Recipes</Text>
        </TouchableOpacity>
        <TouchableOpacity
          style={[styles.toggleBtn, tab === 'videos' && styles.toggleActive]}
          onPress={() => setTab('videos')}
        >
          <Video size={18} color={tab === 'videos' ? '#FFFFFF' : '#1E293B'} />
          <Text style={[styles.toggleText, tab === 'videos' && { color: '#FFFFFF' }]}>Videos</Text>
        </TouchableOpacity>
      </View>

      {tab === 'recipes' ? (
        filtered.map((rec) => (
          <TouchableOpacity key={rec.recipeId} style={styles.card} onPress={() => onSelectRecipe(rec)}>
            <Text style={styles.cardTitle}>{rec.title}</Text>
            <Text style={styles.cardBody}>{rec.cuisine} • {rec.cookTimeMinutes} mins • {rec.verificationStatus}</Text>
          </TouchableOpacity>
        ))
      ) : (
        <TouchableOpacity style={styles.card} onPress={onSelectVideo}>
          <Text style={styles.cardTitle}>Gajar Ka Halwa — Winter Reel (58s)</Text>
          <Text style={styles.cardBody}>Vertical 9:16 • Subtitles: Hindi & English • Tap to open Studio</Text>
        </TouchableOpacity>
      )}
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  container: { padding: 18, paddingBottom: 110, gap: 16 },
  pageTitle: { fontSize: 24, fontWeight: '800', color: '#1E293B' },
  searchBox: { flexDirection: 'row', alignItems: 'center', gap: 10, backgroundColor: '#FFFFFF', borderWidth: 1, borderColor: '#FCD34D', borderRadius: 16, paddingHorizontal: 14, paddingVertical: 10 },
  searchInput: { flex: 1, fontSize: 16 },
  toggleRow: { flexDirection: 'row', gap: 10 },
  toggleBtn: { flex: 1, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 8, padding: 14, borderRadius: 16, backgroundColor: '#FFFFFF', borderWidth: 1, borderColor: '#FDE68A' },
  toggleActive: { backgroundColor: '#EA580C', borderColor: '#EA580C' },
  toggleText: { fontSize: 16, fontWeight: '700', color: '#1E293B' },
  card: { backgroundColor: '#FFFFFF', borderRadius: 22, padding: 18, borderWidth: 1, borderColor: '#FDE68A', gap: 6 },
  cardTitle: { fontSize: 19, fontWeight: '700', color: '#1E293B' },
  cardBody: { fontSize: 15, color: '#475569' },
});

