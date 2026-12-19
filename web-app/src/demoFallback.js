// Clean showcase fallback data when running on Vercel without an active backend or when EC2 is paused.

const DEMO_RECIPES = [
  {
    recipeId: 'rec_gajar_01',
    title: 'Traditional Gajar Ka Halwa',
    cuisine: 'North Indian Winter Dessert',
    cookTimeMinutes: 40,
    servings: 6,
    verificationStatus: 'SAVED',
    ingredients: [
      { name: 'Red Carrots (Gajar)', originalExpression: 'aadha kilo', estimatedQuantity: 500, unit: 'g', needsUserConfirmation: false },
      { name: 'Desi Ghee', originalExpression: 'thoda sa ghee', estimatedQuantity: 2, unit: 'tbsp', needsUserConfirmation: true },
      { name: 'Full-Cream Milk (Doodh)', originalExpression: 'ek katori', estimatedQuantity: 240, unit: 'ml', needsUserConfirmation: false },
      { name: 'Khoya (Milk Solids)', originalExpression: 'thoda sa', estimatedQuantity: 80, unit: 'g', needsUserConfirmation: true },
    ],
    timeline: [
      { stepNumber: 1, timestampStart: '00:08', timestampEnd: '00:22', translatedInstruction: 'Warm pure desi ghee in a heavy kadhai on low flame.', visualCue: 'Ghee melts smoothly without smoking (zero reused oil).' },
      { stepNumber: 2, timestampStart: '00:23', timestampEnd: '00:46', translatedInstruction: 'Slow-roast grated red carrots until their colour deepens.', visualCue: 'Carrots soften and release sweet aroma.' },
      { stepNumber: 3, timestampStart: '00:47', timestampEnd: '01:12', translatedInstruction: 'Simmer with milk and fold in khoya & crushed cardamom.', visualCue: 'Glossy halwa pulls away from the kadhai edges.' },
    ],
  },
  {
    recipeId: 'rec_cake_02',
    title: 'Homemade Fresh Eggless Plum Cake',
    cuisine: 'Homemade Fresh Cakes (Pure Veg)',
    cookTimeMinutes: 35,
    servings: 8,
    verificationStatus: 'APPROVED',
    ingredients: [
      { name: 'Whole Wheat & Fine Flour', originalExpression: 'do katori', estimatedQuantity: 2, unit: 'cup', needsUserConfirmation: false },
      { name: 'Warm Jaggery Syrup', originalExpression: 'ek katori', estimatedQuantity: 240, unit: 'ml', needsUserConfirmation: false },
      { name: 'Pure Butter / Cold-Pressed Oil', originalExpression: 'thoda sa', estimatedQuantity: 3, unit: 'tbsp', needsUserConfirmation: true },
    ],
    timeline: [
      { stepNumber: 1, timestampStart: '00:05', timestampEnd: '00:18', translatedInstruction: 'Soak chopped dates, cashews, and raisins in warm juice.', visualCue: 'Dry fruits turn plump before folding into eggless batter.' },
      { stepNumber: 2, timestampStart: '00:19', timestampEnd: '00:35', translatedInstruction: 'Bake fresh to order until a toothpick comes out clean.', visualCue: 'Golden crust without palm oil or preservatives.' },
    ],
  },
];

const DEMO_CLIPS = [
  {
    clipId: 'demo_clip_1',
    title: 'Nani Late-Night Kitchen Cook (Demo Reel)',
    filename: 'demo_cook_1.mp4',
    source: 'Showcase Demo',
    videoUrl: 'https://www.w3schools.com/html/mov_bbb.mp4',
  },
  {
    clipId: 'demo_clip_2',
    title: 'Eggless Cake & Fresh Chapati Prep (Demo)',
    filename: 'demo_cook_2.mp4',
    source: 'Showcase Demo',
    videoUrl: 'https://www.w3schools.com/html/mov_bbb.mp4',
  },
];

const DEMO_INVENTORY = [
  { name: 'Red Carrots', available: 2.0, unit: 'kg', lowStock: true },
  { name: 'Desi Ghee', available: 1.5, unit: 'kg', lowStock: false },
  { name: 'Jaggery (Gud)', available: 3.0, unit: 'kg', lowStock: false },
  { name: 'White Sesame Seeds (Til)', available: 0.2, unit: 'kg', lowStock: true },
];

const DEMO_MENU = [
  { menuId: 'menu_1', name: 'Homemade Eggless Cake (250g)', priceInr: 220, isWinterSpecial: true, category: 'Homemade Fresh Cakes' },
  { menuId: 'menu_2', name: 'Gajar Ka Halwa (250g)', priceInr: 180, isWinterSpecial: true, category: 'Desserts' },
  { menuId: 'menu_3', name: 'Fresh Chapati & Home Curry Meal', priceInr: 140, isWinterSpecial: false, category: 'Late Night Meals' },
];

export function handleDemoFallback(path, options = {}) {
  const cleanPath = String(path || '').split('?')[0];
  let body = {};
  if (typeof options.body === 'string') {
    try { body = JSON.parse(options.body); } catch {}
  }

  if (cleanPath === '/recipes') return DEMO_RECIPES;
  if (cleanPath.endsWith('/approve')) return { verificationStatus: 'APPROVED' };
  if (cleanPath.startsWith('/videos/')) {
    return {
      sessionId: 'demo_session',
      outputs: [
        { videoId: 'vid_vert_01', format: 'VERTICAL_9_16', durationSeconds: 58, videoUrl: 'https://www.w3schools.com/html/mov_bbb.mp4', subtitlesAvailable: ['hi', 'en'] },
        { videoId: 'vid_horiz_01', format: 'HORIZONTAL_16_9', durationSeconds: 185, videoUrl: 'https://www.w3schools.com/html/mov_bbb.mp4', subtitlesAvailable: ['hi', 'en'] },
      ],
      socialContent: {
        title: 'Fresh Late-Night Homemade Food — No Palm Oil, Cooked On The Spot',
        instagramCaption: 'Cooked fresh at midnight by Nani — pure ghee, eggless cakes & warm chapati-curry.',
        hashtags: ['#NaniKiKitchen', '#HomemadeFreshCakes', '#AndaazSe', '#AWS'],
      },
    };
  }
  if (cleanPath.startsWith('/seasonal/')) {
    return {
      dishes: [
        { name: 'Eggless Plum Cake (Christmas Special)', reason: 'Zero palm oil, baked fresh on order for late-night Zomato customers', suggestedPrice: 240, estimatedMargin: '64%', ingredientsNeeded: ['Whole wheat', 'Jaggery', 'Dry fruits'] },
        { name: 'Traditional Gajar Ka Halwa', reason: 'High winter demand from students & elders after 10 PM', suggestedPrice: 180, estimatedMargin: '60%', ingredientsNeeded: ['Red carrots', 'Desi ghee', 'Khoya'] },
      ],
    };
  }
  if (cleanPath === '/kitchen/menu') return DEMO_MENU;
  if (cleanPath === '/kitchen/inventory') return DEMO_INVENTORY;
  if (cleanPath === '/kitchen/advisor/history') {
    return [{ sender: 'ai', text: 'Namaste Nani! (Showcase Demo Mode — live AWS backend activates automatically when connected.)' }];
  }
  if (cleanPath === '/kitchen/advisor/chat') {
    const q = String(body.query || '').toLowerCase();
    let reply = 'Namaste Nani! Red Carrots (2.0 kg) and Til (0.2 kg) are running low for tonight’s late orders. Should I add Eggless Plum Cake to tonight’s menu?';
    if (q.includes('cook') || q.includes('today')) {
      reply = 'Tonight you have plenty of Desi Ghee (1.5 kg) and Jaggery (3.0 kg) for Gajar Ka Halwa and Eggless Cakes!';
    }
    return { reply, suggestions: ['Check low stock', 'What can I cook today?', 'Christmas menu ideas'] };
  }
  if (cleanPath === '/editor/clips') return DEMO_CLIPS;
  if (cleanPath === '/editor/ai-history') {
    return [{ sender: 'ai', text: 'Namaste Nani! In Showcase Demo Mode you can preview how Story Director + AWS captions work together.' }];
  }
  if (cleanPath === '/editor/merge-edit' || cleanPath === '/editor/ai-command') {
    const editedResult = {
      status: 'COMPLETED',
      title: body.title || 'Nani Kitchen Story Reel (Demo Preview)',
      styleApplied: 'Warm Festive Pop',
      editedVideoUrl: 'https://www.w3schools.com/html/mov_bbb.mp4',
      storyVerification: { coherenceScore: 9, clarityScore: 9, emotionScore: 8, visualCompletenessScore: 10, criticPassed: true },
      qaReport: { passed: true, syncScore: 96 },
      transcripts: [
        { fullText: 'First warm a spoon of pure desi ghee, roast the carrots slowly until soft, then finish with milk and cardamom.' },
      ],
    };
    if (cleanPath === '/editor/ai-command') {
      return {
        reply: 'Done, Nani! Applied golden animated captions & story-verified cuts (Showcase Demo Mode).',
        appliedConfig: body.currentConfig || {},
        selectedClipIds: body.clipIds?.length ? body.clipIds : ['demo_clip_1'],
        editedResult,
      };
    }
    return editedResult;
  }
  if (cleanPath === '/sessions') return { sessionId: 'demo_sess_1', status: 'RECORDING_STARTED' };
  return {};
}

