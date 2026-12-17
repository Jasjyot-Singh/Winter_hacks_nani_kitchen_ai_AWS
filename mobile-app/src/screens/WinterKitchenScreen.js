import React from 'react';
import { View, Text, TouchableOpacity, StyleSheet, ScrollView } from 'react-native';
import { Snowflake, PlusCircle, Sparkles, ShoppingBag } from 'lucide-react-native';

export default function WinterKitchenScreen({ seasonal, onAddToMenu, onOpenMenuInventory, onOpenAI }) {
  return (
    <ScrollView contentContainerStyle={styles.container}>
      <Text style={styles.pageTitle}>Winter Kitchen Intelligence</Text>

      <TouchableOpacity style={styles.menuBanner} onPress={onOpenMenuInventory}>
        <ShoppingBag size={22} color="#FFFFFF" />
        <Text style={styles.menuBannerText}>Manage Menu & Inventory</Text>
      </TouchableOpacity>

      {seasonal?.recommendations?.map((rec, idx) => (
        <View key={idx} style={styles.card}>
          <View style={styles.rowGap}>
            <Snowflake size={18} color="#0284C7" />
            <Text style={styles.festivalBadge}>{rec.festival}</Text>
          </View>
          <Text style={styles.cardTitle}>{rec.dishName}</Text>
          <Text style={styles.cardBody}>{rec.reason}</Text>
          <Text style={styles.stockText}>In Stock: {rec.ingredientsAlreadyInStock?.join(', ')}</Text>
          <Text style={styles.missingText}>Need to Buy: {rec.missingIngredients?.join(', ')}</Text>
          <Text style={styles.priceText}>Suggested Price: ₹{rec.suggestedSellingPriceInr}</Text>

          <View style={styles.btnRow}>
            <TouchableOpacity style={styles.addBtn} onPress={() => onAddToMenu(rec)}>
              <PlusCircle size={18} color="#FFFFFF" />
              <Text style={styles.btnText}>Add to Menu</Text>
            </TouchableOpacity>
            <TouchableOpacity style={styles.askBtn} onPress={onOpenAI}>
              <Sparkles size={18} color="#EA580C" />
              <Text style={styles.askText}>Ask AI</Text>
            </TouchableOpacity>
          </View>
        </View>
      ))}
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  container: { padding: 18, paddingBottom: 110, gap: 16 },
  pageTitle: { fontSize: 24, fontWeight: '800', color: '#1E293B' },
  menuBanner: { flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 10, backgroundColor: '#1E293B', padding: 16, borderRadius: 18 },
  menuBannerText: { color: '#FFFFFF', fontSize: 17, fontWeight: '700' },
  card: { backgroundColor: '#FFFFFF', borderRadius: 24, padding: 18, borderWidth: 1, borderColor: '#FDE68A', gap: 8 },
  rowGap: { flexDirection: 'row', alignItems: 'center', gap: 6 },
  festivalBadge: { fontSize: 14, fontWeight: '700', color: '#0369A1' },
  cardTitle: { fontSize: 20, fontWeight: '800', color: '#1E293B' },
  cardBody: { fontSize: 15, color: '#475569' },
  stockText: { fontSize: 14, fontWeight: '600', color: '#059669' },
  missingText: { fontSize: 14, fontWeight: '600', color: '#DC2626' },
  priceText: { fontSize: 16, fontWeight: '800', color: '#B45309' },
  btnRow: { flexDirection: 'row', gap: 10, marginTop: 6 },
  addBtn: { flex: 1, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 6, backgroundColor: '#EA580C', padding: 14, borderRadius: 14 },
  btnText: { color: '#FFFFFF', fontSize: 15, fontWeight: '700' },
  askBtn: { flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 6, backgroundColor: '#FFF7ED', padding: 14, borderRadius: 14, borderWidth: 1, borderColor: '#FDBA74', paddingHorizontal: 18 },
  askText: { color: '#EA580C', fontSize: 15, fontWeight: '700' },
});

