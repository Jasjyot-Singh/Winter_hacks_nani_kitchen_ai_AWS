import React from 'react';
import { View, Text, TouchableOpacity, StyleSheet, ScrollView } from 'react-native';
import { CheckCircle2, Video, AlertCircle } from 'lucide-react-native';

export default function RecipeDetailsScreen({ recipe, onApprove, onGoVideoStudio }) {
  if (!recipe) return null;

  return (
    <ScrollView contentContainerStyle={styles.container}>
      <Text style={styles.title}>{recipe.title}</Text>
      <Text style={styles.meta}>
        {recipe.cuisine} • Prep {recipe.prepTimeMinutes}m • Cook {recipe.cookTimeMinutes}m • {recipe.servings} servings
      </Text>

      <View style={styles.card}>
        <Text style={styles.sectionTitle}>Ingredients (Confirm Estimates)</Text>
        {recipe.ingredients?.map((ing, i) => (
          <View key={i} style={styles.ingRow}>
            <View style={{ flex: 1 }}>
              <Text style={styles.ingName}>{ing.name}</Text>
              <Text style={styles.ingOrig}>Nani said: "{ing.originalExpression}"</Text>
            </View>
            <View style={styles.qtyBox}>
              <Text style={styles.ingQty}>{ing.estimatedQuantity} {ing.unit}</Text>
              {ing.needsUserConfirmation && <AlertCircle size={16} color="#D97706" />}
            </View>
          </View>
        ))}
      </View>

      <View style={styles.card}>
        <Text style={styles.sectionTitle}>Cooking Steps & Visual Cues</Text>
        {recipe.timeline?.map((step) => (
          <View key={step.stepNumber} style={styles.stepBox}>
            <Text style={styles.stepTime}>Step {step.stepNumber} ({step.timestampStart} - {step.timestampEnd})</Text>
            <Text style={styles.stepText}>{step.translatedInstruction}</Text>
            <Text style={styles.visualCue}>Visual cue: {step.visualCue}</Text>
          </View>
        ))}
      </View>

      {recipe.verificationStatus !== 'APPROVED' && (
        <TouchableOpacity style={styles.approveBtn} onPress={() => onApprove(recipe.recipeId)}>
          <CheckCircle2 size={22} color="#FFFFFF" />
          <Text style={styles.btnText}>Verify & Save to Library</Text>
        </TouchableOpacity>
      )}

      <TouchableOpacity style={styles.videoBtn} onPress={onGoVideoStudio}>
        <Video size={22} color="#FFFFFF" />
        <Text style={styles.btnText}>Create Video in Studio</Text>
      </TouchableOpacity>
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  container: { padding: 18, paddingBottom: 110, gap: 16 },
  title: { fontSize: 24, fontWeight: '800', color: '#1E293B' },
  meta: { fontSize: 15, color: '#475569', fontWeight: '600' },
  card: { backgroundColor: '#FFFFFF', borderRadius: 24, padding: 18, borderWidth: 1, borderColor: '#FDE68A', gap: 12 },
  sectionTitle: { fontSize: 19, fontWeight: '700', color: '#1E293B' },
  ingRow: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', backgroundColor: '#FFFBEB', padding: 12, borderRadius: 14 },
  ingName: { fontSize: 16, fontWeight: '700', color: '#1E293B' },
  ingOrig: { fontSize: 13, color: '#92400E' },
  qtyBox: { flexDirection: 'row', alignItems: 'center', gap: 6 },
  ingQty: { fontSize: 16, fontWeight: '800', color: '#B45309' },
  stepBox: { backgroundColor: '#F8FAFC', padding: 12, borderRadius: 14, gap: 4 },
  stepTime: { fontSize: 14, fontWeight: '800', color: '#EA580C' },
  stepText: { fontSize: 16, fontWeight: '600', color: '#1E293B' },
  visualCue: { fontSize: 14, color: '#64748B', fontStyle: 'italic' },
  approveBtn: { flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 10, backgroundColor: '#059669', padding: 18, borderRadius: 20 },
  videoBtn: { flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 10, backgroundColor: '#EA580C', padding: 18, borderRadius: 20 },
  btnText: { fontSize: 18, fontWeight: '800', color: '#FFFFFF' },
});

