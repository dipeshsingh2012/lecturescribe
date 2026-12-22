import { create } from 'zustand';

/**
 * Checks whether the current browser URL is directly targeting a full-page
 * Assignments workspace (`?tab=assignments&notebook=...` or `&studio=...`).
 * Used to initialize collapsed chrome on first paint (preventing mount/effect
 * race conditions across browsers).
 */
export function isNotebookUrlActive() {
  try {
    if (typeof window === 'undefined') return false;
    const params = new URLSearchParams(window.location.search);
    const tab = (params.get('tab') || '').trim().toLowerCase();
    const nb = (params.get('notebook') || '').trim();
    const studio = (params.get('studio') || '').trim();
    return tab === 'assignments' && (nb.length > 0 || studio.length > 0);
  } catch {
    return false;
  }
}

const initialNotebookActive = isNotebookUrlActive();

export const useNotebookChromeStore = create((set) => ({
  isNotebookActive: initialNotebookActive,
  isOuterChromeCollapsed: initialNotebookActive,
  isNotebookHeaderCollapsed: true,

  enterNotebookMode: () =>
    set({
      isNotebookActive: true,
      isOuterChromeCollapsed: true,
      isNotebookHeaderCollapsed: true
    }),

  exitNotebookMode: () =>
    set({
      isNotebookActive: false,
      isOuterChromeCollapsed: false,
      isNotebookHeaderCollapsed: true
    }),

  toggleOuterChrome: () =>
    set((state) => ({
      isOuterChromeCollapsed: !state.isOuterChromeCollapsed
    })),

  setOuterChromeCollapsed: (collapsed) =>
    set({ isOuterChromeCollapsed: Boolean(collapsed) }),

  toggleNotebookHeader: () =>
    set((state) => ({
      isNotebookHeaderCollapsed: !state.isNotebookHeaderCollapsed
    })),

  setNotebookHeaderCollapsed: (collapsed) =>
    set({ isNotebookHeaderCollapsed: Boolean(collapsed) }),

  resetChrome: () =>
    set({
      isNotebookActive: false,
      isOuterChromeCollapsed: false,
      isNotebookHeaderCollapsed: true
    })
}));
