import React, { useState } from 'react';
import { motion } from 'framer-motion';
import { UtensilsCrossed, Sparkles, AlertTriangle, ChevronRight, Video, Store, Film, ArrowLeft } from 'lucide-react';
import { C, Card, Field } from './shared.jsx';

export function WelcomeScreen({ onDone }) {
  const [kitchenName, setKitchenName] = useState("Nani's Kitchen");
  const [location, setLocation] = useState('Pune, Maharashtra');
  const [cuisine, setCuisine] = useState('North Indian & Maharashtrian');
  const [language, setLanguage] = useState('Hindi + English');
  return (
    <div className="min-h-full flex flex-col items-center" style={{ padding: '40px 22px 30px', gap: 18 }}>
      <div className="flex items-center justify-center" style={{ width: 88, height: 88, borderRadius: 28, background: `linear-gradient(135deg, ${C.terracotta}, ${C.saffron})` }}>
        <UtensilsCrossed size={46} color="#fff" />
      </div>
      <div style={{ fontSize: 30, fontWeight: 800, color: C.charcoal }}>Nani's Kitchen AI</div>
      <div style={{ fontSize: 13, fontWeight: 600, color: C.saffron, marginTop: -10 }}>Record → Understand → Create → Preserve → Grow</div>
      <Card style={{ width: '100%', padding: 18, borderRadius: 24 }}>
        <div className="flex flex-col" style={{ gap: 12 }}>
          <div style={{ fontSize: 20, fontWeight: 700, color: C.charcoal }}>Quick Kitchen Setup</div>
          <Field label="Kitchen Name" value={kitchenName} onChange={setKitchenName} />
          <Field label="City / Region" value={location} onChange={setLocation} />
          <Field label="Primary Cuisine" value={cuisine} onChange={setCuisine} />
          <div style={{ fontSize: 15, fontWeight: 700, color: C.slate }}>Preferred Language</div>
          <div className="flex flex-wrap gap-2">
            {['Hindi + English', 'Marathi', 'English'].map((l) => (
              <button key={l} onClick={() => setLanguage(l)} className="rounded-lg"
                style={{ padding: '6px 12px', fontWeight: 700, fontSize: 14, border: `1px solid ${language === l ? C.amberLight : '#CBD5E1'}`, background: language === l ? C.amberLight : 'transparent', color: C.charcoal }}>
                {l}
              </button>
            ))}
          </div>
        </div>
      </Card>
      <button onClick={() => onDone({ kitchenName, location, cuisine, language })}
        className="w-full flex items-center justify-center gap-2 rounded-[20px] active:scale-[0.99] transition"
        style={{ height: 60, background: C.terracotta, color: '#fff', fontSize: 19, fontWeight: 700 }}>
        <Sparkles size={22} /> Enter Nani's Kitchen
      </button>
    </div>
  );
}

function QuickTile({ label, Icon, tint, onClick }) {
  return (
    <Card onClick={onClick} style={{ flex: 1, borderRadius: 20, padding: '16px 6px' }} className="flex flex-col items-center gap-2 hover:shadow-md transition">
      <Icon size={28} color={tint} />
      <div style={{ fontSize: 14, fontWeight: 700, color: C.charcoal }}>{label}</div>
    </Card>
  );
}

export function HomeScreen({ recipesCount, videosCount, lowStockCount, onNavigate, onOpenAI }) {
  return (
    <div className="flex flex-col" style={{ padding: '10px 18px', gap: 16 }}>
      <div className="flex gap-3">
        {[[recipesCount, 'Saved Recipes'], [videosCount, 'Videos Created']].map(([n, l]) => (
          <Card key={l} style={{ flex: 1, padding: 16, borderRadius: 22 }}>
            <div style={{ fontSize: 28, fontWeight: 800, color: C.terracotta }}>{n}</div>
            <div style={{ fontSize: 14, fontWeight: 600, color: C.slate }}>{l}</div>
          </Card>
        ))}
      </div>
      {lowStockCount > 0 && (
        <button onClick={onOpenAI} className="flex items-center gap-3 text-left w-full"
          style={{ background: C.amberLight, border: '1px solid #FCD34D', borderRadius: 18, padding: 14 }}>
          <AlertTriangle color="#B45309" size={22} />
          <span className="flex-1" style={{ fontWeight: 700, color: '#92400E', fontSize: 15 }}>{lowStockCount} ingredients running low. Tap to ask AI.</span>
          <ChevronRight color="#B45309" size={22} />
        </button>
      )}
      <motion.button onClick={() => onNavigate('create')} animate={{ scale: [1, 1.02, 1] }} transition={{ duration: 2.8, repeat: Infinity, ease: 'easeInOut' }}
        className="w-full flex flex-col items-center justify-center text-center"
        style={{ borderRadius: 28, padding: '28px 16px', gap: 8, background: `linear-gradient(135deg, ${C.terracotta}, ${C.saffron})`, boxShadow: '0 10px 24px rgba(234,88,12,0.25)' }}>
        <div className="flex items-center justify-center rounded-full" style={{ width: 64, height: 64, background: 'rgba(255,255,255,0.2)' }}>
          <Video size={36} color="#fff" />
        </div>
        <div style={{ fontSize: 24, fontWeight: 800, color: '#fff' }}>Start Cooking</div>
        <div style={{ fontSize: 15, color: '#FFEDD5' }}>Record with phone camera or pendant</div>
      </motion.button>
      <div className="flex gap-3">
        <QuickTile label="Ask AI" Icon={Sparkles} tint={C.terracotta} onClick={onOpenAI} />
        <QuickTile label="Kitchen" Icon={Store} tint="#0284C7" onClick={() => onNavigate('kitchen')} />
        <QuickTile label="Recordings" Icon={Film} tint={C.emerald} onClick={() => onNavigate('recordings')} />
      </div>
      <Card onClick={() => onNavigate('library')} style={{ padding: 18, borderRadius: 22 }} className="flex items-center hover:shadow-md transition">
        <div className="flex-1">
          <div style={{ fontSize: 18, fontWeight: 700, color: C.charcoal }}>Video Library</div>
          <div style={{ fontSize: 14, color: C.slate }}>Watch your AI-edited reels</div>
        </div>
        <ChevronRight color={C.terracotta} />
      </Card>
      <div style={{ height: 80 }} />
    </div>
  );
}

export function ProfileScreen({ kitchenName, location, cuisine, language, onBack }) {
  return (
    <div className="flex flex-col" style={{ padding: '10px 18px', gap: 14 }}>
      <button onClick={onBack} className="flex items-center gap-2 self-start" style={{ color: C.charcoal, fontWeight: 700, fontSize: 16 }}>
        <ArrowLeft size={20} /> Back to Home
      </button>
      <div style={{ fontSize: 24, fontWeight: 800, color: C.charcoal }}>Profile & Settings</div>
      <Card style={{ padding: 20, borderRadius: 22 }} className="flex flex-col gap-2">
        <div style={{ fontSize: 20, fontWeight: 700, color: C.charcoal }}>{kitchenName}</div>
        <div style={{ fontSize: 16, color: C.slate }}>Location: {location}</div>
        <div style={{ fontSize: 16, color: C.slate }}>Cuisine: {cuisine}</div>
        <div style={{ fontSize: 16, color: C.slate }}>Language: {language}</div>
        <div style={{ fontSize: 16, fontWeight: 700, color: C.emerald }}>Smart Pendant: Ready for Pairing</div>
      </Card>
    </div>
  );
}
