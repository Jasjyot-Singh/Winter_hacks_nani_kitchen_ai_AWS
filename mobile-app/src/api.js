const URLS = [
  'http://localhost:8080/api/v1',
  'http://192.168.29.56:8080/api/v1',
];

export async function apiFetch(path, options = {}) {
  let lastErr;
  for (const base of URLS) {
    try {
      const res = await fetch(`${base}${path}`, {
        headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
        ...options,
      });
      if (!res.ok) throw new Error(`API error: ${res.status}`);
      return await res.json();
    } catch (e) {
      lastErr = e;
    }
  }
  throw lastErr;
}

export const api = {
  createSession: (data) => apiFetch('/sessions', { method: 'POST', body: JSON.stringify(data) }),
  completeSession: (id, data) => apiFetch(`/sessions/${id}/complete`, { method: 'POST', body: JSON.stringify(data) }),
  getRecipes: () => apiFetch('/recipes'),
  approveRecipe: (id, data) => apiFetch(`/recipes/${id}/approve`, { method: 'PUT', body: JSON.stringify(data) }),
  getVideos: (sessionId) => apiFetch(`/videos/${sessionId}`),
  getSeasonalRecommendations: (region = 'Maharashtra') => apiFetch(`/seasonal/recommendations?region=${region}`),
  getMenu: () => apiFetch('/kitchen/menu'),
  getInventory: () => apiFetch('/kitchen/inventory'),
  advisorChat: (data) => apiFetch('/kitchen/advisor/chat', { method: 'POST', body: JSON.stringify(data) }),
};
