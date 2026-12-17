import React, { useState } from 'react';
import { View, Text, TextInput, TouchableOpacity, StyleSheet, ScrollView } from 'react-native';
import { Sparkles, Globe, ChefHat } from 'lucide-react-native';

export default function WelcomeScreen({ onComplete }) {
  const [kitchenName, setKitchenName] = useState("Nani's Winter Kitchen");
  const [location, setLocation] = useState('Pune, Maharashtra');
  const [cuisine, setCuisine] = useState('North Indian & Maharashtrian');
  const [language, setLanguage] = useState('Hindi + English');

  return (
    <ScrollView contentContainerStyle={styles.container}>
      <View style={styles.logoBox}>
        <ChefHat size={48} color="#FFFFFF" />
      </View>
      <Text style={styles.title}>Nani's Kitchen AI</Text>
      <Text style={styles.subtitle}>Record → Understand → Create → Preserve → Grow</Text>

      <View style={styles.card}>
        <Text style={styles.sectionTitle}>Quick Kitchen Setup</Text>

        <Text style={styles.label}>Kitchen Name</Text>
        <TextInput style={styles.input} value={kitchenName} onChangeText={setKitchenName} />

        <Text style={styles.label}>City / Region</Text>
        <TextInput style={styles.input} value={location} onChangeText={setLocation} />

        <Text style={styles.label}>Primary Cuisine</Text>
        <TextInput style={styles.input} value={cuisine} onChangeText={setCuisine} />

        <Text style={styles.label}>Preferred Language</Text>
        <View style={styles.langRow}>
          {['Hindi + English', 'Marathi + English', 'English'].map((lang) => (
            <TouchableOpacity
              key={lang}
              style={[styles.langChip, language === lang && styles.langChipActive]}
              onPress={() => setLanguage(lang)}
            >
              <Globe size={16} color={language === lang ? '#FFFFFF' : '#78350F'} />
              <Text style={[styles.langText, language === lang && { color: '#FFFFFF' }]}>{lang}</Text>
            </TouchableOpacity>
          ))}
        </View>
      </View>

      <TouchableOpacity
        style={styles.primaryBtn}
        onPress={() => onComplete({ kitchenName, location, cuisine, language })}
      >
        <Sparkles size={22} color="#FFFFFF" />
        <Text style={styles.primaryBtnText}>Enter Nani's Kitchen</Text>
      </TouchableOpacity>

      <TouchableOpacity
        style={styles.googleBtn}
        onPress={() => onComplete({ kitchenName, location, cuisine, language })}
      >
        <Text style={styles.googleBtnText}>Continue with Google / Phone</Text>
      </TouchableOpacity>
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  container: { flexGrow: 1, backgroundColor: '#FFFBF5', padding: 24, justifyContent: 'center', gap: 16 },
  logoBox: { width: 84, height: 84, borderRadius: 28, backgroundColor: '#EA580C', alignItems: 'center', justifyContent: 'center', alignSelf: 'center' },
  title: { fontSize: 30, fontWeight: '800', color: '#1E293B', textAlign: 'center' },
  subtitle: { fontSize: 14, fontWeight: '600', color: '#B45309', textAlign: 'center', marginBottom: 8 },
  card: { backgroundColor: '#FFFFFF', borderRadius: 24, padding: 20, borderWidth: 1, borderColor: '#FDE68A', gap: 10 },
  sectionTitle: { fontSize: 20, fontWeight: '700', color: '#1E293B', marginBottom: 4 },
  label: { fontSize: 15, fontWeight: '700', color: '#475569' },
  input: { borderWidth: 1, borderColor: '#FCD34D', borderRadius: 14, padding: 14, fontSize: 17, color: '#1E293B', backgroundColor: '#FFFBEB' },
  langRow: { flexDirection: 'row', flexWrap: 'wrap', gap: 8, marginTop: 4 },
  langChip: { flexDirection: 'row', alignItems: 'center', gap: 6, paddingHorizontal: 12, paddingVertical: 10, borderRadius: 14, backgroundColor: '#FEF3C7' },
  langChipActive: { backgroundColor: '#EA580C' },
  langText: { fontSize: 14, fontWeight: '700', color: '#78350F' },
  primaryBtn: { flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 10, backgroundColor: '#EA580C', padding: 18, borderRadius: 20 },
  primaryBtnText: { fontSize: 19, fontWeight: '800', color: '#FFFFFF' },
  googleBtn: { padding: 16, borderRadius: 20, borderWidth: 2, borderColor: '#FCD34D', alignItems: 'center', backgroundColor: '#FFFFFF' },
  googleBtnText: { fontSize: 17, fontWeight: '700', color: '#1E293B' },
});

