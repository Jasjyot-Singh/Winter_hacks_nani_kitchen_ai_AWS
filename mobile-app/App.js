import React, { useState, useEffect } from 'react';
import { StyleSheet, Text, View, TouchableOpacity, SafeAreaView } from 'react-native';
import { StatusBar } from 'expo-status-bar';
import { Home, PlusCircle, Store, BookOpen, Sparkles, User } from 'lucide-react-native';
import { api } from './src/api';

import WelcomeScreen from './src/screens/WelcomeScreen';
import HomeScreen from './src/screens/HomeScreen';
import CaptureScreen from './src/screens/CaptureScreen';
import ProcessingScreen from './src/screens/ProcessingScreen';
import RecipeDetailsScreen from './src/screens/RecipeDetailsScreen';
import VideoStudioScreen from './src/screens/VideoStudioScreen';
import WinterKitchenScreen from './src/screens/WinterKitchenScreen';
import MenuInventoryScreen from './src/screens/MenuInventoryScreen';
import AIAssistantModal from './src/screens/AIAssistantModal';
import LibraryScreen from './src/screens/LibraryScreen';
import ProfileScreen from './src/screens/ProfileScreen';
import RecordingsScreen from './src/screens/RecordingsScreen';

const TABS = [
  { id: 'home', label: 'Home', Icon: Home },
  { id: 'create', label: 'Create', Icon: PlusCircle },
  { id: 'kitchen', label: 'Kitchen', Icon: Store },
  { id: 'library', label: 'Library', Icon: BookOpen },
];

export default function App() {
  const [onboarded, setOnboarded] = useState(false);
  const [profile, setProfile] = useState(null);
  const [screen, setScreen] = useState('home'); // home, create, processing, recipe_details, video_studio, kitchen, menu_inventory, library, profile
  const [aiOpen, setAiOpen] = useState(false);

  const [recipes, setRecipes] = useState([]);
  const [selectedRecipe, setSelectedRecipe] = useState(null);
  const [videoData, setVideoData] = useState(null);
  const [seasonal, setSeasonal] = useState(null);
  const [menuItems, setMenuItems] = useState([]);
  const [inventory, setInventory] = useState([]);
  const [chatMessages, setChatMessages] = useState([
    { sender: 'ai', text: 'Namaste Nani! Ask me about your winter menu, stock, or festival specials.' }
  ]);

  useEffect(() => {
    api.getRecipes().then((data) => {
      setRecipes(data);
      if (data?.length) setSelectedRecipe(data[0]);
    }).catch(() => {});
    api.getVideos('sess_987654').then(setVideoData).catch(() => {});
    api.getSeasonalRecommendations('Maharashtra').then(setSeasonal).catch(() => {});
    api.getInventory().then(setInventory).catch(() => {});
    api.getMenu().then(setMenuItems).catch(() => {});
  }, []);

  if (!onboarded) {
    return (
      <SafeAreaView style={styles.container}>
        <StatusBar style="dark" />
        <WelcomeScreen onComplete={(prof) => { setProfile(prof); setOnboarded(true); }} />
      </SafeAreaView>
    );
  }

  const handleApproveRecipe = async (recipeId) => {
    try {
      await api.approveRecipe(recipeId, { approvedBy: 'usr_nani_001', publishToLibrary: true });
    } catch {}
    setRecipes((prev) => prev.map((r) => (r.recipeId === recipeId ? { ...r, verificationStatus: 'APPROVED' } : r)));
    if (selectedRecipe?.recipeId === recipeId) {
      setSelectedRecipe({ ...selectedRecipe, verificationStatus: 'APPROVED' });
    }
  };

  const handleSendChat = async (query) => {
    setChatMessages((prev) => [...prev, { sender: 'user', text: query }]);
    try {
      const res = await api.advisorChat({ kitchenId: 'kit_01', query });
      setChatMessages((prev) => [...prev, { sender: 'ai', text: res.reply }]);
    } catch {
      setChatMessages((prev) => [...prev, { sender: 'ai', text: 'You have Jaggery and Ghee in stock for Gajar Ka Halwa and Til-Gud Laddoo!' }]);
    }
  };

  const lowStockCount = inventory.filter((i) => i.lowStock).length;

  return (
    <SafeAreaView style={styles.container}>
      <StatusBar style="dark" />

      {/* Header with Avatar -> Profile */}
      <View style={styles.header}>
        <View>
          <Text style={styles.headerTitle}>Namaste, Nani!</Text>
          <Text style={styles.headerSub}>{profile?.kitchenName || "Nani's Kitchen AI"}</Text>
        </View>
        <TouchableOpacity style={styles.avatarBtn} onPress={() => setScreen('profile')}>
          <User size={22} color="#78350F" />
        </TouchableOpacity>
      </View>

      {/* Active Screen */}
      <View style={{ flex: 1 }}>
        {screen === 'home' && (
          <HomeScreen
            profile={profile}
            recipesCount={recipes.length}
            videosCount={videoData?.outputs?.length || 2}
            lowStockCount={lowStockCount}
            onNavigate={setScreen}
            onOpenAI={() => setAiOpen(true)}
          />
        )}
        {screen === 'create' && (
          <CaptureScreen onFinishCapture={() => setScreen('recordings')} />
        )}
        {screen === 'recordings' && (
          <RecordingsScreen
            onMakeReel={async (item) => {
              try {
                const sess = await api.createSession({ userId: 'usr_nani_001', dishHint: item.title });
                await api.completeSession(sess.sessionId, { durationSeconds: 60 });
              } catch {}
              setScreen('processing');
            }}
            onBack={() => setScreen('home')}
          />
        )}
        {screen === 'processing' && (
          <ProcessingScreen onDone={() => setScreen('recipe_details')} />
        )}
        {screen === 'recipe_details' && (
          <RecipeDetailsScreen
            recipe={selectedRecipe || recipes[0]}
            onApprove={handleApproveRecipe}
            onGoVideoStudio={() => setScreen('video_studio')}
          />
        )}
        {screen === 'video_studio' && (
          <VideoStudioScreen
            videoData={videoData}
            onSaveToLibrary={() => setScreen('library')}
          />
        )}
        {screen === 'kitchen' && (
          <WinterKitchenScreen
            seasonal={seasonal}
            onAddToMenu={(rec) => setMenuItems((prev) => [...prev, { name: rec.dishName, priceInr: rec.suggestedSellingPriceInr }])}
            onOpenMenuInventory={() => setScreen('menu_inventory')}
            onOpenAI={() => setAiOpen(true)}
          />
        )}
        {screen === 'menu_inventory' && (
          <MenuInventoryScreen
            menuItems={menuItems}
            inventory={inventory}
            onBack={() => setScreen('kitchen')}
          />
        )}
        {screen === 'library' && (
          <LibraryScreen
            recipes={recipes}
            onSelectRecipe={(rec) => { setSelectedRecipe(rec); setScreen('recipe_details'); }}
            onSelectVideo={() => setScreen('video_studio')}
          />
        )}
        {screen === 'profile' && (
          <ProfileScreen profile={profile} onBack={() => setScreen('home')} />
        )}
      </View>

      {/* Persistent Floating AI Kitchen Assistant Button */}
      <TouchableOpacity style={styles.fab} onPress={() => setAiOpen(true)} activeOpacity={0.9}>
        <Sparkles size={24} color="#FFFFFF" />
        <Text style={styles.fabText}>Ask AI</Text>
      </TouchableOpacity>

      {/* AI Kitchen Assistant Modal (Screen 9) */}
      <AIAssistantModal
        visible={aiOpen}
        onClose={() => setAiOpen(false)}
        messages={chatMessages}
        onSend={handleSendChat}
      />

      {/* 4 Primary Bottom Navigation Tabs */}
      <View style={styles.bottomNav}>
        {TABS.map(({ id, label, Icon }) => {
          const active = screen === id || (id === 'create' && ['processing', 'recipe_details', 'video_studio'].includes(screen)) || (id === 'kitchen' && screen === 'menu_inventory');
          return (
            <TouchableOpacity key={id} style={[styles.navItem, active && styles.navItemActive]} onPress={() => setScreen(id)}>
              <Icon size={25} color={active ? '#EA580C' : '#64748B'} />
              <Text style={[styles.navLabel, active && { color: '#EA580C' }]}>{label}</Text>
            </TouchableOpacity>
          );
        })}
      </View>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: '#FFFBF5' },
  header: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', paddingHorizontal: 20, paddingVertical: 14, borderBottomWidth: 1, borderBottomColor: '#FDE68A' },
  headerTitle: { fontSize: 22, fontWeight: '800', color: '#1E293B' },
  headerSub: { fontSize: 13, color: '#B45309', fontWeight: '600' },
  avatarBtn: { width: 44, height: 44, borderRadius: 22, backgroundColor: '#FEF3C7', alignItems: 'center', justifyContent: 'center', borderWidth: 1, borderColor: '#FCD34D' },
  fab: { position: 'absolute', right: 18, bottom: 84, flexDirection: 'row', alignItems: 'center', gap: 8, backgroundColor: '#1E293B', paddingHorizontal: 18, paddingVertical: 14, borderRadius: 28, elevation: 6 },
  fabText: { color: '#FFFFFF', fontSize: 16, fontWeight: '800' },
  bottomNav: { flexDirection: 'row', justifyContent: 'space-around', backgroundColor: '#FFFFFF', borderTopWidth: 1, borderTopColor: '#FDE68A', paddingVertical: 10 },
  navItem: { alignItems: 'center', paddingHorizontal: 16, paddingVertical: 6, borderRadius: 16 },
  navItemActive: { backgroundColor: '#FFF7ED' },
  navLabel: { fontSize: 13, fontWeight: '700', color: '#64748B', marginTop: 2 },
});
