import React from 'react';
import { View, Text, TouchableOpacity, StyleSheet, ScrollView } from 'react-native';
import { ArrowLeft, User, Globe, Bell, Bluetooth } from 'lucide-react-native';

export default function ProfileScreen({ profile, onBack }) {
  return (
    <ScrollView contentContainerStyle={styles.container}>
      <TouchableOpacity style={styles.backRow} onPress={onBack}>
        <ArrowLeft size={22} color="#1E293B" />
        <Text style={styles.backText}>Back to Home</Text>
      </TouchableOpacity>

      <Text style={styles.pageTitle}>Profile & Settings</Text>

      <View style={styles.card}>
        <View style={styles.rowGap}>
          <User size={22} color="#EA580C" />
          <Text style={styles.sectionTitle}>{profile?.kitchenName || "Nani's Winter Kitchen"}</Text>
        </View>
        <Text style={styles.bodyText}>Location: {profile?.location || 'Pune, Maharashtra'}</Text>
        <Text style={styles.bodyText}>Cuisine: {profile?.cuisine || 'North Indian & Maharashtrian'}</Text>
      </View>

      <View style={styles.card}>
        <View style={styles.settingRow}>
          <Globe size={20} color="#475569" />
          <Text style={styles.settingText}>Language: {profile?.language || 'Hindi + English'}</Text>
        </View>
        <View style={styles.settingRow}>
          <Bell size={20} color="#475569" />
          <Text style={styles.settingText}>Processing Notifications: Enabled</Text>
        </View>
        <View style={styles.settingRow}>
          <Bluetooth size={20} color="#475569" />
          <Text style={styles.settingText}>Smart Pendant Hardware: Ready for Pairing</Text>
        </View>
      </View>
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  container: { padding: 18, paddingBottom: 110, gap: 16 },
  backRow: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  backText: { fontSize: 16, fontWeight: '700', color: '#1E293B' },
  pageTitle: { fontSize: 24, fontWeight: '800', color: '#1E293B' },
  card: { backgroundColor: '#FFFFFF', borderRadius: 24, padding: 18, borderWidth: 1, borderColor: '#FDE68A', gap: 12 },
  rowGap: { flexDirection: 'row', alignItems: 'center', gap: 10 },
  sectionTitle: { fontSize: 20, fontWeight: '700', color: '#1E293B' },
  bodyText: { fontSize: 16, color: '#475569' },
  settingRow: { flexDirection: 'row', alignItems: 'center', gap: 10, paddingVertical: 6 },
  settingText: { fontSize: 16, fontWeight: '600', color: '#1E293B' },
});

