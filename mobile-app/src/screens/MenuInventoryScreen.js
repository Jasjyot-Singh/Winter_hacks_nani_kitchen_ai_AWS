import React from 'react';
import { View, Text, TouchableOpacity, StyleSheet, ScrollView } from 'react-native';
import { ArrowLeft, AlertTriangle } from 'lucide-react-native';

export default function MenuInventoryScreen({ menuItems, inventory, onBack }) {
  return (
    <ScrollView contentContainerStyle={styles.container}>
      <TouchableOpacity style={styles.backRow} onPress={onBack}>
        <ArrowLeft size={22} color="#1E293B" />
        <Text style={styles.backText}>Back to Winter Kitchen</Text>
      </TouchableOpacity>

      <Text style={styles.pageTitle}>Menu & Inventory</Text>

      <View style={styles.card}>
        <Text style={styles.sectionTitle}>Current Cloud Kitchen Menu</Text>
        {menuItems.map((item, i) => (
          <View key={i} style={styles.rowItem}>
            <Text style={styles.itemName}>{item.name}</Text>
            <Text style={styles.itemPrice}>₹{item.priceInr}</Text>
          </View>
        ))}
      </View>

      <View style={styles.card}>
        <Text style={styles.sectionTitle}>Ingredient Stock & Shopping List</Text>
        {inventory.map((ing, i) => (
          <View key={i} style={styles.rowItem}>
            <View style={{ flexDirection: 'row', alignItems: 'center', gap: 6 }}>
              {ing.lowStock && <AlertTriangle size={16} color="#DC2626" />}
              <Text style={styles.itemName}>{ing.name}</Text>
            </View>
            <Text style={[styles.itemQty, ing.lowStock && { color: '#DC2626' }]}>
              {ing.available} {ing.unit} {ing.lowStock ? '(Low)' : ''}
            </Text>
          </View>
        ))}
      </View>
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  container: { padding: 18, paddingBottom: 110, gap: 16 },
  backRow: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  backText: { fontSize: 16, fontWeight: '700', color: '#1E293B' },
  pageTitle: { fontSize: 24, fontWeight: '800', color: '#1E293B' },
  card: { backgroundColor: '#FFFFFF', borderRadius: 24, padding: 18, borderWidth: 1, borderColor: '#FDE68A', gap: 10 },
  sectionTitle: { fontSize: 18, fontWeight: '700', color: '#1E293B' },
  rowItem: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', backgroundColor: '#FFFBEB', padding: 12, borderRadius: 14 },
  itemName: { fontSize: 16, fontWeight: '700', color: '#1E293B' },
  itemPrice: { fontSize: 16, fontWeight: '800', color: '#059669' },
  itemQty: { fontSize: 15, fontWeight: '700', color: '#059669' },
});

