import React from 'react';
import { View, Text, TouchableOpacity, StyleSheet, ScrollView } from 'react-native';
import { Camera, Sparkles, Snowflake, BookOpen, AlertTriangle, ChevronRight } from 'lucide-react-native';

export default function HomeScreen({ profile, recipesCount, videosCount, lowStockCount, onNavigate, onOpenAI }) {
  return (
    <ScrollView contentContainerStyle={styles.container}>
      {/* Kitchen Overview */}
      <View style={styles.statsRow}>
        <View style={styles.statCard}>
          <Text style={styles.statNum}>{recipesCount}</Text>
          <Text style={styles.statLabel}>Saved Recipes</Text>
        </View>
        <View style={styles.statCard}>
          <Text style={styles.statNum}>{videosCount}</Text>
          <Text style={styles.statLabel}>Videos Created</Text>
        </View>
      </View>

      {lowStockCount > 0 && (
        <TouchableOpacity style={styles.warningCard} onPress={() => onNavigate('menu_inventory')}>
          <AlertTriangle size={22} color="#B45309" />
          <Text style={styles.warningText}>{lowStockCount} ingredients running low. Tap to check stock.</Text>
          <ChevronRight size={20} color="#B45309" />
        </TouchableOpacity>
      )}

      {/* Quick Actions */}
      <TouchableOpacity style={styles.startBtn} onPress={() => onNavigate('create')} activeOpacity={0.85}>
        <View style={styles.startIconWrap}>
          <Camera size={34} color="#FFFFFF" />
        </View>
        <Text style={styles.startBtnTitle}>Record a Cooking Session</Text>
        <Text style={styles.startBtnSub}>Hands-free phone camera or pendant</Text>
      </TouchableOpacity>

      <View style={styles.quickRow}>
        <TouchableOpacity style={styles.quickCard} onPress={onOpenAI}>
          <Sparkles size={26} color="#EA580C" />
          <Text style={styles.quickText}>Ask AI</Text>
        </TouchableOpacity>
        <TouchableOpacity style={styles.quickCard} onPress={() => onNavigate('kitchen')}>
          <Snowflake size={26} color="#0284C7" />
          <Text style={styles.quickText}>Winter Ideas</Text>
        </TouchableOpacity>
        <TouchableOpacity style={styles.quickCard} onPress={() => onNavigate('recordings')}>
          <BookOpen size={26} color="#059669" />
          <Text style={styles.quickText}>Recordings</Text>
        </TouchableOpacity>
      </View>

      {/* Seasonal Highlights */}
      <View style={styles.seasonalCard}>
        <View style={styles.rowGap}>
          <Snowflake size={20} color="#D97706" />
          <Text style={styles.seasonalBadge}>Seasonal Highlights • {profile?.location || 'Winter'}</Text>
        </View>
        <Text style={styles.cardTitle}>Upcoming: Christmas & Makar Sankranti</Text>
        <Text style={styles.cardBody}>
          Suggested winter specials: Gajar Ka Halwa, Til-Gud Laddoo, and Plum Cake.
        </Text>
        <TouchableOpacity onPress={() => onNavigate('kitchen')}>
          <Text style={styles.linkText}>Explore Winter Kitchen →</Text>
        </TouchableOpacity>
      </View>
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  container: { padding: 18, paddingBottom: 110, gap: 16 },
  statsRow: { flexDirection: 'row', gap: 12 },
  statCard: { flex: 1, backgroundColor: '#FFFFFF', borderRadius: 20, padding: 16, borderWidth: 1, borderColor: '#FDE68A', alignItems: 'center' },
  statNum: { fontSize: 28, fontWeight: '800', color: '#EA580C' },
  statLabel: { fontSize: 14, fontWeight: '600', color: '#475569' },
  warningCard: { flexDirection: 'row', alignItems: 'center', gap: 10, backgroundColor: '#FEF3C7', padding: 14, borderRadius: 16, borderWidth: 1, borderColor: '#FCD34D' },
  warningText: { flex: 1, fontSize: 15, fontWeight: '700', color: '#92400E' },
  startBtn: { backgroundColor: '#EA580C', borderRadius: 26, padding: 24, alignItems: 'center', gap: 8 },
  startIconWrap: { width: 60, height: 60, borderRadius: 30, backgroundColor: 'rgba(255,255,255,0.2)', alignItems: 'center', justifyContent: 'center' },
  startBtnTitle: { fontSize: 22, fontWeight: '800', color: '#FFFFFF' },
  startBtnSub: { fontSize: 15, color: '#FFEDD5' },
  quickRow: { flexDirection: 'row', gap: 10 },
  quickCard: { flex: 1, backgroundColor: '#FFFFFF', borderRadius: 20, padding: 16, alignItems: 'center', gap: 8, borderWidth: 1, borderColor: '#FDE68A' },
  quickText: { fontSize: 15, fontWeight: '700', color: '#1E293B' },
  seasonalCard: { backgroundColor: '#FFFBEB', borderRadius: 24, padding: 20, borderWidth: 1, borderColor: '#FDE68A', gap: 8 },
  rowGap: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  seasonalBadge: { fontSize: 14, fontWeight: '700', color: '#92400E' },
  cardTitle: { fontSize: 20, fontWeight: '700', color: '#1E293B' },
  cardBody: { fontSize: 16, color: '#475569' },
  linkText: { fontSize: 16, fontWeight: '700', color: '#EA580C', marginTop: 4 },
});

