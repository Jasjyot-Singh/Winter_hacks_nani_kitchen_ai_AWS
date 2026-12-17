import React, { useState } from 'react';
import { View, Text, TouchableOpacity, TextInput, StyleSheet, Modal, ScrollView } from 'react-native';
import { X, Send, Sparkles } from 'lucide-react-native';

export default function AIAssistantModal({ visible, onClose, messages, onSend }) {
  const [input, setInput] = useState('');

  const handleSend = () => {
    if (!input.trim()) return;
    onSend(input.trim());
    setInput('');
  };

  return (
    <Modal visible={visible} animationType="slide">
      <View style={styles.container}>
        <View style={styles.header}>
          <View style={styles.titleRow}>
            <Sparkles size={24} color="#EA580C" />
            <Text style={styles.headerTitle}>AI Kitchen Assistant</Text>
          </View>
          <TouchableOpacity onPress={onClose} style={styles.closeBtn}>
            <X size={26} color="#1E293B" />
          </TouchableOpacity>
        </View>

        <ScrollView contentContainerStyle={styles.chatArea}>
          {messages.map((m, i) => (
            <View key={i} style={[styles.bubble, m.sender === 'user' ? styles.userBubble : styles.aiBubble]}>
              <Text style={[styles.bubbleText, m.sender === 'user' && { color: '#FFFFFF' }]}>{m.text}</Text>
            </View>
          ))}
        </ScrollView>

        <View style={styles.quickRow}>
          {['What for Christmas?', 'Check low stock'].map((q) => (
            <TouchableOpacity key={q} style={styles.quickChip} onPress={() => onSend(q)}>
              <Text style={styles.quickText}>{q}</Text>
            </TouchableOpacity>
          ))}
        </View>

        <View style={styles.inputRow}>
          <TextInput
            style={styles.input}
            value={input}
            onChangeText={setInput}
            placeholder="Ask Nani's Kitchen AI..."
          />
          <TouchableOpacity style={styles.sendBtn} onPress={handleSend}>
            <Send size={22} color="#FFFFFF" />
          </TouchableOpacity>
        </View>
      </View>
    </Modal>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: '#FFFBF5', paddingTop: 48 },
  header: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', paddingHorizontal: 20, paddingBottom: 14, borderBottomWidth: 1, borderBottomColor: '#FDE68A' },
  titleRow: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  headerTitle: { fontSize: 22, fontWeight: '800', color: '#1E293B' },
  closeBtn: { padding: 8 },
  chatArea: { padding: 18, gap: 10 },
  bubble: { padding: 14, borderRadius: 18, maxWidth: '85%' },
  userBubble: { backgroundColor: '#EA580C', alignSelf: 'flex-end' },
  aiBubble: { backgroundColor: '#FEF3C7', alignSelf: 'flex-start' },
  bubbleText: { fontSize: 16, color: '#1E293B' },
  quickRow: { flexDirection: 'row', gap: 8, paddingHorizontal: 18, paddingBottom: 8 },
  quickChip: { backgroundColor: '#FFFFFF', borderWidth: 1, borderColor: '#FCD34D', paddingHorizontal: 12, paddingVertical: 8, borderRadius: 16 },
  quickText: { fontSize: 14, fontWeight: '700', color: '#92400E' },
  inputRow: { flexDirection: 'row', gap: 10, padding: 16, borderTopWidth: 1, borderTopColor: '#FDE68A', backgroundColor: '#FFFFFF' },
  input: { flex: 1, borderWidth: 1, borderColor: '#FCD34D', borderRadius: 16, paddingHorizontal: 14, paddingVertical: 12, fontSize: 16 },
  sendBtn: { backgroundColor: '#EA580C', borderRadius: 16, paddingHorizontal: 18, justifyContent: 'center' },
});

