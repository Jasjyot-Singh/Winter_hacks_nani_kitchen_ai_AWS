import React, { useState } from 'react';
import {
  Search, X, MinusCircle, PlusCircle, BookOpen, ArrowLeft, Timer, Flame, Users, Mic, Check,
  Play, Download, Trash2, Library,
} from 'lucide-react';
import { C, Card, Modal, AlertDialog, TextBtn, Field, fmt, sameDish, recipeFor, formatWhen, downloadVideo, toast } from './shared.jsx';

// ------------------------------------------------------------------------------------------
// KITCHEN: active menu first, then dishes that are not on the menu, with search
// ------------------------------------------------------------------------------------------
function SearchField({ value, hint, onChange }) {
  return (
    <div className="flex items-center gap-2 focus-within:border-[#EA580C]"
      style={{ background: '#fff', border: `1px solid ${C.amberBorder}`, borderRadius: 18, padding: '0 12px', height: 56 }}>
      <Search size={20} color={C.slate} />
      <input value={value} onChange={(e) => onChange(e.target.value)} placeholder={hint}
        className="flex-1 outline-none bg-transparent" style={{ fontSize: 16, color: C.charcoal }} />
      {value && <button onClick={() => onChange('')} className="p-1 rounded-full hover:bg-black/5"><X size={20} color={C.slate} /></button>}
    </div>
  );
}

function SectionHeader({ title, count, dot }) {
  return (
    <div className="flex items-center gap-2">
      <span className="rounded-full" style={{ width: 10, height: 10, background: dot }} />
      <span style={{ fontSize: 18, fontWeight: 800, color: C.charcoal }}>{title}</span>
      <span style={{ fontSize: 14, fontWeight: 700, color: C.slate, background: C.amberLight, borderRadius: 10, padding: '2px 8px' }}>{count}</span>
    </div>
  );
}

const EmptyNote = ({ text }) => (
  <div style={{ fontSize: 14, color: C.slate, background: '#fff', borderRadius: 16, padding: 16 }}>{text}</div>
);

function DishCard({ name, subtitle, price, statusColor, primaryLabel, PrimaryIcon, primaryColor, onPrimary, secondaryLabel, onSecondary, onDelete }) {
  return (
    <Card style={{ padding: 16 }} className="flex flex-col gap-[10px]">
      <div className="flex items-start gap-[10px]">
        <div className="flex-1 flex flex-col gap-[2px] min-w-0">
          <div style={{ fontSize: 18, fontWeight: 800, color: C.charcoal }}>{name}</div>
          <div className="line-clamp-2" style={{ fontSize: 13, color: C.slate }}>{subtitle}</div>
        </div>
        {price != null && <div style={{ fontSize: 18, fontWeight: 800, color: statusColor }}>₹{price}</div>}
        {onDelete && (
          <button onClick={onDelete} title="Delete recipe" aria-label="Delete recipe"
            className="flex items-center justify-center rounded-full hover:bg-red-50 transition" style={{ width: 32, height: 32, color: C.danger }}>
            <Trash2 size={20} />
          </button>
        )}
      </div>
      <div className="flex gap-[10px]">
        <button onClick={onPrimary} className="flex-1 flex items-center justify-center gap-[6px] hover:bg-black/[0.03] transition"
          style={{ height: 44, borderRadius: 14, border: `1.5px solid ${primaryColor}`, color: primaryColor, fontWeight: 700, fontSize: 13 }}>
          <PrimaryIcon size={18} /> <span className="truncate">{primaryLabel}</span>
        </button>
        <button onClick={onSecondary} className="flex-1 flex items-center justify-center gap-[6px] hover:opacity-90 transition"
          style={{ height: 44, borderRadius: 14, background: C.charcoal, color: '#fff', fontWeight: 700, fontSize: 13 }}>
          <BookOpen size={18} /> <span className="truncate">{secondaryLabel}</span>
        </button>
      </div>
    </Card>
  );
}

export function KitchenScreen({ menuItems, recipes, seasonal, onRemoveFromMenu, onAddToMenu, onViewRecipe, onAddRecipeFor, onDeleteRecipe }) {
  const [search, setSearch] = useState('');
  const [deleteAsk, setDeleteAsk] = useState(null);
  const [priceAsk, setPriceAsk] = useState(null); // {dish, suggested}
  const [price, setPrice] = useState('');
  const q = search.trim();
  const has = (s) => s.toLowerCase().includes(q.toLowerCase());
  const activeMenu = menuItems.filter((m) => !q || has(m.name));
  const inactive = recipes.filter((r) => !menuItems.some((m) => sameDish(m.name, r.title)) && (!q || has(r.title)));
  const suggestions = seasonal.filter((s) => !menuItems.some((m) => sameDish(m.name, s.dishName)) && !recipes.some((r) => sameDish(r.title, s.dishName)) && (!q || has(s.dishName)));
  const ask = (dish, suggested) => { setPriceAsk({ dish, suggested }); setPrice(String(suggested)); };

  return (
    <div className="flex flex-col" style={{ padding: '14px 18px', gap: 14 }}>
      <div style={{ fontSize: 26, fontWeight: 800, color: C.charcoal }}>Kitchen</div>
      <SearchField value={search} hint="Search dishes and recipes..." onChange={setSearch} />
      <SectionHeader title="Active menu" count={menuItems.length} dot={C.emerald} />
      {activeMenu.length === 0 && <EmptyNote text={!q ? 'Nothing on the menu yet. Add a dish from below, or tap + to create a new one.' : `No active dish matches "${q}".`} />}
      {activeMenu.map((item) => {
        const rec = recipeFor(item.name, recipes);
        return (
          <DishCard key={`m-${item.name}`} name={item.name} subtitle={rec ? `${rec.cuisine} • ${rec.cookTimeMinutes} min` : 'No recipe saved yet'}
            price={item.priceInr} statusColor={C.emerald} primaryLabel="Remove" PrimaryIcon={MinusCircle} primaryColor={C.danger}
            onPrimary={() => onRemoveFromMenu(item.name)} secondaryLabel={rec ? 'View recipe' : 'Add recipe'}
            onSecondary={() => (rec ? onViewRecipe(rec) : onAddRecipeFor(item.name))}
            onDelete={rec ? () => setDeleteAsk(rec) : undefined} />
        );
      })}
      <div style={{ height: 4 }} />
      <SectionHeader title="Not on the menu" count={inactive.length} dot={C.slate} />
      {inactive.length === 0 && <EmptyNote text={!q ? 'All your saved recipes are on the menu.' : `No inactive dish matches "${q}".`} />}
      {inactive.map((r) => (
        <DishCard key={`r-${r.recipeId}`} name={r.title} subtitle={`${r.cuisine} • ${r.cookTimeMinutes} min • serves ${r.servings}`}
          price={null} statusColor="#94A3B8" primaryLabel="Add to menu" PrimaryIcon={PlusCircle} primaryColor={C.terracotta}
          onPrimary={() => ask(r.title, 180)} secondaryLabel="View recipe" onSecondary={() => onViewRecipe(r)}
          onDelete={() => setDeleteAsk(r)} />
      ))}
      {suggestions.length > 0 && (
        <>
          <div style={{ height: 4 }} />
          <SectionHeader title="Suggested for this season" count={suggestions.length} dot={C.saffron} />
          {suggestions.map((s) => (
            <DishCard key={`s-${s.dishName}`} name={s.dishName} subtitle={`${s.festival} • ${s.reason}`} price={s.priceInr} statusColor={C.saffron}
              primaryLabel="Add to menu" PrimaryIcon={PlusCircle} primaryColor={C.terracotta} onPrimary={() => ask(s.dishName, s.priceInr)}
              secondaryLabel="Add recipe" onSecondary={() => onAddRecipeFor(s.dishName)} />
          ))}
        </>
      )}
      <div style={{ height: 150 }} />
      {deleteAsk && (
        <AlertDialog title="Delete recipe?" confirm="Delete" confirmColor={C.danger} dismiss="Keep"
          text={`"${deleteAsk.title}" will be removed from your saved recipes. If it is on the menu, it stays there until you remove it.`}
          onConfirm={() => { const r = deleteAsk; setDeleteAsk(null); onDeleteRecipe && onDeleteRecipe(r); }}
          onDismiss={() => setDeleteAsk(null)} />
      )}
      {priceAsk && (
        <Modal onClose={() => setPriceAsk(null)}>
          <div style={{ fontSize: 22, fontWeight: 700, color: C.charcoal, marginBottom: 14 }}>Add to menu</div>
          <div className="flex flex-col gap-[10px]">
            <div style={{ fontWeight: 600, color: C.charcoal }}>{priceAsk.dish}</div>
            <Field label="Selling price (₹)" value={price} inputMode="numeric" onChange={(v) => setPrice(v.replace(/\D/g, '').slice(0, 5))} />
          </div>
          <div className="flex justify-end gap-2" style={{ marginTop: 18 }}>
            <TextBtn color={C.slate} bold={false} onClick={() => setPriceAsk(null)}>Cancel</TextBtn>
            <TextBtn onClick={() => { onAddToMenu(priceAsk.dish, parseInt(price, 10) || priceAsk.suggested); setPriceAsk(null); }}>Add</TextBtn>
          </div>
        </Modal>
      )}
    </div>
  );
}

// ------------------------------------------------------------------------------------------
// RECIPE PAGE (opened from the kitchen)
// ------------------------------------------------------------------------------------------
function InfoChip({ Icon, text }) {
  return (
    <div className="flex-1 flex items-center justify-center gap-[6px]" style={{ background: '#fff', borderRadius: 14, padding: '10px 0' }}>
      <Icon size={18} color={C.terracotta} />
      <span style={{ fontWeight: 700, fontSize: 13, color: C.charcoal }}>{text}</span>
    </div>
  );
}

export function RecipeScreen({ recipe, onMenu, onBack, onToggleMenu, onDelete }) {
  const [confirmDelete, setConfirmDelete] = useState(false);
  return (
    <div className="flex flex-col" style={{ padding: '10px 18px', gap: 14 }}>
      <button onClick={onBack} className="flex items-center gap-[6px] self-start" style={{ color: C.charcoal, fontWeight: 700, fontSize: 16 }}>
        <ArrowLeft size={22} /> Back to Kitchen
      </button>
      <div style={{ fontSize: 26, fontWeight: 800, color: C.charcoal }}>{recipe.title}</div>
      {recipe.description && <div style={{ fontSize: 15, color: C.slate }}>{recipe.description}</div>}
      <div className="flex gap-2">
        <InfoChip Icon={Timer} text={`Prep ${recipe.prepTimeMinutes}m`} />
        <InfoChip Icon={Flame} text={`Cook ${recipe.cookTimeMinutes}m`} />
        <InfoChip Icon={Users} text={`Serves ${recipe.servings}`} />
      </div>
      <Card style={{ padding: 18, borderRadius: 24 }} className="flex flex-col gap-2">
        <div style={{ fontSize: 18, fontWeight: 800, color: C.charcoal }}>Ingredients</div>
        {recipe.ingredients.length === 0 && <div style={{ color: C.slate, fontSize: 14 }}>No ingredients saved.</div>}
        {recipe.ingredients.map((ing, i) => {
          const qty = ing.estimatedQuantity > 0 ? `${fmt(ing.estimatedQuantity)} ${ing.unit}`.trim() : '';
          return (
            <div key={i} className="flex items-center justify-between gap-2" style={{ background: '#FFFBEB', borderRadius: 14, padding: '10px 12px' }}>
              <span className="flex-1" style={{ fontWeight: 600, color: C.charcoal }}>{ing.name}</span>
              {qty && <span style={{ fontWeight: 800, color: C.saffron }}>{qty}</span>}
            </div>
          );
        })}
      </Card>
      <Card style={{ padding: 18, borderRadius: 24 }} className="flex flex-col gap-3">
        <div style={{ fontSize: 18, fontWeight: 800, color: C.charcoal }}>Method</div>
        {recipe.timeline.length === 0 && <div style={{ color: C.slate, fontSize: 14 }}>No steps saved.</div>}
        {recipe.timeline.map((st, i) => (
          <div key={i} className="flex items-start gap-3">
            <div className="flex items-center justify-center rounded-full shrink-0" style={{ width: 30, height: 30, background: C.terracotta, color: '#fff', fontWeight: 800, fontSize: 14 }}>{st.stepNumber}</div>
            <div className="flex-1 flex flex-col gap-[2px]">
              <div style={{ fontSize: 15, color: C.charcoal, fontWeight: 500 }}>{st.translatedInstruction}</div>
              {st.visualCue && <div style={{ fontSize: 13, fontStyle: 'italic', color: C.slate }}>Look for: {st.visualCue}</div>}
            </div>
          </div>
        ))}
      </Card>
      {recipe.tips.length > 0 && (
        <div className="flex flex-col gap-[6px]" style={{ background: C.amberLight, border: '1px solid #FCD34D', borderRadius: 24, padding: 18 }}>
          <div style={{ fontSize: 18, fontWeight: 800, color: '#92400E' }}>Nani's tips</div>
          {recipe.tips.map((t, i) => <div key={i} style={{ fontSize: 14, color: '#78350F' }}>•  {t}</div>)}
        </div>
      )}
      <button onClick={onToggleMenu} className="w-full flex items-center justify-center gap-2 hover:opacity-95"
        style={{ height: 54, borderRadius: 20, background: onMenu ? C.danger : C.terracotta, color: '#fff', fontSize: 16, fontWeight: 700 }}>
        {onMenu ? <MinusCircle size={22} /> : <PlusCircle size={22} />} {onMenu ? 'Remove from active menu' : 'Add to menu'}
      </button>
      <TextBtn color={C.danger} style={{ alignSelf: 'center', fontWeight: 600 }} onClick={() => setConfirmDelete(true)}>Delete this recipe</TextBtn>
      <div style={{ height: 90 }} />
      {confirmDelete && (
        <AlertDialog title="Delete recipe?" confirm="Delete" confirmColor={C.danger} dismiss="Keep"
          text={`"${recipe.title}" will be removed from your saved recipes. If it is on the menu, it stays there until you remove it.`}
          onDismiss={() => setConfirmDelete(false)} onConfirm={() => { setConfirmDelete(false); onDelete(); }} />
      )}
    </div>
  );
}

// ------------------------------------------------------------------------------------------
// ADD A NEW DISH (full-screen form; voice or typing)
// ------------------------------------------------------------------------------------------
export function AddDishDialog({ initialName, onDismiss, onDictate, onStructure, onSave }) {
  const [name, setName] = useState(initialName || '');
  const [price, setPrice] = useState('180');
  const [addToMenu, setAddToMenu] = useState(true);
  const [ingredients, setIngredients] = useState('');
  const [steps, setSteps] = useState('');
  const [servings, setServings] = useState('4');
  const [cookMin, setCookMin] = useState('30');
  const [description, setDescription] = useState('');
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState(null);

  function fillFrom(j) {
    if (!name.trim() && j.title) setName(j.title);
    if (j.description != null) setDescription(j.description);
    if (j.servings > 0) setServings(String(j.servings));
    if (j.cookTimeMinutes > 0) setCookMin(String(j.cookTimeMinutes));
    if (Array.isArray(j.ingredients)) {
      setIngredients(j.ingredients.map((o) => {
        const q = Number(o?.estimatedQuantity) || 0;
        const qty = q > 0 ? `${fmt(q)} ${o?.unit || ''} ` : '';
        return `${qty}${o?.name || ''}`.trim();
      }).join('\n'));
    }
    if (Array.isArray(j.steps)) setSteps(j.steps.map((s) => (typeof s === 'string' ? s : s?.instruction || '')).join('\n'));
  }

  const speakWhole = () => onDictate('Speak your whole recipe: name, ingredients and steps', async (spoken) => {
    setBusy(true); setNote('Organising your recipe...');
    const j = await onStructure(spoken);
    if (j) { fillFrom(j); setNote('Done. Please check the details below and save.'); }
    else { setIngredients((v) => v.trim() ? v : spoken); setNote('Could not organise it automatically. Your words are in the ingredients box.'); }
    setBusy(false);
  });

  const micBtn = (onClick) => (
    <button type="button" onClick={onClick} className="p-1 rounded-full hover:bg-black/5 shrink-0" title="Speak"><Mic size={22} color={C.terracotta} /></button>
  );

  const save = async () => {
    setBusy(true);
    const ok = await onSave({
      title: name, priceInr: parseInt(price, 10) || 180, addToMenu, ingredients: ingredients.split('\n'), steps: steps.split('\n'),
      servings: parseInt(servings, 10) || 4, prepMinutes: 15, cookMinutes: parseInt(cookMin, 10) || 30, description,
    });
    setBusy(false);
    if (ok) onDismiss(); else setNote('Could not save right now. Check the connection and try again.');
  };

  return (
    <div className="fixed inset-0 z-[70] flex justify-center" style={{ background: 'rgba(15,23,42,0.35)' }}>
      <div className="w-full max-w-[480px] h-full flex flex-col" style={{ background: C.cream }}>
        <div className="flex items-center gap-1" style={{ padding: '6px 8px' }}>
          <button onClick={onDismiss} className="p-3 rounded-full hover:bg-black/5"><X size={24} color={C.charcoal} /></button>
          <div style={{ fontSize: 20, fontWeight: 800, color: C.charcoal }}>Add a new dish</div>
        </div>
        <div className="flex-1 overflow-y-auto flex flex-col" style={{ padding: '0 18px', gap: 14 }}>
          <button onClick={speakWhole} disabled={busy} className="w-full flex items-center justify-center gap-2 disabled:opacity-50 shrink-0"
            style={{ height: 58, borderRadius: 18, background: C.terracotta, color: '#fff', fontSize: 16, fontWeight: 700 }}>
            <Mic size={22} /> Speak the whole recipe
          </button>
          {busy && <div className="w-full h-1 rounded overflow-hidden" style={{ background: '#FED7AA' }}><div className="h-full w-1/3 animate-[loadbar_1.2s_ease-in-out_infinite]" style={{ background: C.terracotta }} /></div>}
          {note && <div style={{ fontSize: 13, color: C.slate }}>{note}</div>}
          <Field label="Dish name" value={name} onChange={setName} />
          <Field label="Price (₹)" value={price} inputMode="numeric" onChange={(v) => setPrice(v.replace(/\D/g, '').slice(0, 5))} />
          <div className="flex items-center">
            <span className="flex-1" style={{ fontWeight: 600, color: C.charcoal }}>Add to active menu now</span>
            <Switch checked={addToMenu} onChange={setAddToMenu} />
          </div>
          <div className="flex gap-[10px]">
            <Field style={{ flex: 1 }} label="Serves" value={servings} inputMode="numeric" onChange={(v) => setServings(v.replace(/\D/g, '').slice(0, 3))} />
            <Field style={{ flex: 1 }} label="Cook time (min)" value={cookMin} inputMode="numeric" onChange={(v) => setCookMin(v.replace(/\D/g, '').slice(0, 3))} />
          </div>
          <Field label="Ingredients (one per line)" value={ingredients} onChange={setIngredients} multiline rows={5}
            trailing={micBtn(() => onDictate('Say the ingredients', (t) => setIngredients((v) => `${v.trimEnd()}\n${t}`.trim())))} />
          <Field label="Method (one step per line)" value={steps} onChange={setSteps} multiline rows={6}
            trailing={micBtn(() => onDictate('Say the steps', (t) => setSteps((v) => `${v.trimEnd()}\n${t}`.trim())))} />
          <div style={{ height: 8 }} />
        </div>
        <div style={{ padding: 18 }}>
          <button onClick={save} disabled={!name.trim() || busy} className="w-full flex items-center justify-center gap-2 disabled:opacity-40"
            style={{ height: 56, borderRadius: 20, background: C.emerald, color: '#fff', fontSize: 17, fontWeight: 700 }}>
            <Check size={22} /> Save dish
          </button>
        </div>
      </div>
    </div>
  );
}

export function Switch({ checked, onChange }) {
  return (
    <button type="button" onClick={() => onChange(!checked)} className="relative transition-colors"
      style={{ width: 52, height: 32, borderRadius: 16, background: checked ? C.emerald : '#E2E8F0', border: checked ? 'none' : '2px solid #94A3B8' }}>
      <span className="absolute rounded-full transition-all"
        style={{ top: checked ? 4 : 4, left: checked ? 24 : 4, width: checked ? 24 : 18, height: checked ? 24 : 18, marginTop: checked ? 0 : 1, background: checked ? '#fff' : '#94A3B8' }} />
    </button>
  );
}

// ------------------------------------------------------------------------------------------
// VIDEO LIBRARY + PLAYER
// ------------------------------------------------------------------------------------------
export function LibraryScreen({ videos, onOpen, onDelete, onCreate }) {
  const [search, setSearch] = useState('');
  const [toDelete, setToDelete] = useState(null);
  const q = search.trim().toLowerCase();
  const shown = videos.filter((v) => !q || (v.title || '').toLowerCase().includes(q));
  return (
    <div className="flex flex-col" style={{ padding: '14px 18px', gap: 14 }}>
      <div style={{ fontSize: 26, fontWeight: 800, color: C.charcoal }}>Video Library</div>
      <div style={{ fontSize: 14, color: C.slate, marginTop: -10 }}>Your AI-edited reels, ready to share.</div>
      {videos.length > 3 && <SearchField value={search} hint="Search videos..." onChange={setSearch} />}
      {videos.length === 0 ? (
        <Card style={{ padding: 24 }} className="flex flex-col items-center text-center gap-[10px]">
          <Library size={44} color={C.terracotta} />
          <div style={{ fontSize: 18, fontWeight: 700, color: C.charcoal }}>No edited videos yet</div>
          <div style={{ fontSize: 14, color: C.slate }}>Record or upload a cooking video and let the AI edit it into a reel.</div>
          <button onClick={onCreate} style={{ background: C.terracotta, color: '#fff', fontWeight: 700, borderRadius: 16, padding: '10px 22px' }}>Create a video</button>
        </Card>
      ) : shown.map((v) => (
        <Card key={v.videoId} onClick={() => onOpen(v)} style={{ padding: 12 }} className="flex items-center gap-3 hover:shadow-md transition">
          <div className="flex items-center justify-center shrink-0" style={{ width: 56, height: 56, borderRadius: 16, background: C.charcoal }}>
            <Play size={30} color="#fff" fill="#fff" />
          </div>
          <div className="flex-1 min-w-0">
            <div className="truncate" style={{ fontSize: 16, fontWeight: 700, color: C.charcoal }}>{v.title || "Nani's Kitchen Reel"}</div>
            <div style={{ fontSize: 13, color: C.slate }}>{formatWhen(v.createdAt)}</div>
          </div>
          <button title="Download" className="p-2 rounded-full hover:bg-black/5"
            onClick={async (e) => { e.stopPropagation(); toast('Downloading to this device...'); const ok = await downloadVideo(v); if (!ok) toast('Opened the video - use your browser\'s save option'); }}>
            <Download size={22} color={C.terracotta} />
          </button>
          <button title="Delete" className="p-2 rounded-full hover:bg-black/5" onClick={(e) => { e.stopPropagation(); setToDelete(v); }}>
            <Trash2 size={22} color={C.danger} />
          </button>
        </Card>
      ))}
      <div style={{ height: 90 }} />
      {toDelete && (
        <AlertDialog title="Remove from library?" text="The video will no longer be listed here." confirm="Remove" confirmColor={C.danger} dismiss="Keep"
          onDismiss={() => setToDelete(null)} onConfirm={() => { const v = toDelete; setToDelete(null); onDelete(v); }} />
      )}
    </div>
  );
}

export function VideoPlayerScreen({ video, onBack }) {
  return (
    <div className="flex flex-col" style={{ padding: '10px 18px', gap: 14 }}>
      <button onClick={onBack} className="flex items-center gap-[6px] self-start" style={{ color: C.charcoal, fontWeight: 700, fontSize: 16 }}>
        <ArrowLeft size={22} /> Back to Library
      </button>
      <div style={{ fontSize: 22, fontWeight: 800, color: C.charcoal }}>{video.title || "Nani's Kitchen Reel"}</div>
      <div style={{ fontSize: 13, color: C.slate, marginTop: -8 }}>{formatWhen(video.createdAt)}</div>
      <div className="flex justify-center">
        <div style={{ width: 240, aspectRatio: '9 / 16', borderRadius: 24, overflow: 'hidden', background: '#000' }}>
          <video src={video.videoUrl} controls autoPlay loop playsInline className="w-full h-full object-contain" />
        </div>
      </div>
      <div style={{ height: 90 }} />
    </div>
  );
}
