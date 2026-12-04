'use client';

import { createContext, useContext, useState, useCallback, ReactNode } from 'react';

interface TaskSelectionContextType {
  selectedIds: Set<string>;
  toggle: (id: string) => void;
  selectAll: (ids: string[]) => void;
  deselectAll: () => void;
  /** Drop every selected id that is not in `visibleIds`. */
  retainSelection: (visibleIds: string[]) => void;
  isSelected: (id: string) => boolean;
  isAllSelected: (ids: string[]) => boolean;
}

const TaskSelectionContext = createContext<TaskSelectionContextType | null>(null);

/**
 * Bulk selection. Invariant: only tasks currently on screen may be selected,
 * because bulk actions apply to the whole selection. The selection is cleared
 * when the view changes, and the active view prunes it (via `retainSelection`)
 * whenever its visible task set changes: search text, filters, completion.
 */
export function TaskSelectionProvider({ currentView, children }: { currentView: string; children: ReactNode }) {
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());

  // Clear selection when the view changes (state adjusted during render, no effect needed).
  const [lastView, setLastView] = useState(currentView);
  if (lastView !== currentView) {
    setLastView(currentView);
    setSelectedIds(new Set());
  }

  const toggle = useCallback((id: string) => {
    setSelectedIds(prev => {
      const next = new Set(prev);
      if (next.has(id)) {
        next.delete(id);
      } else {
        next.add(id);
      }
      return next;
    });
  }, []);

  const selectAll = useCallback((ids: string[]) => {
    setSelectedIds(new Set(ids));
  }, []);

  const deselectAll = useCallback(() => {
    setSelectedIds(new Set());
  }, []);

  const retainSelection = useCallback((visibleIds: string[]) => {
    setSelectedIds(prev => {
      if (prev.size === 0) return prev;
      const visible = new Set(visibleIds);
      const next = new Set([...prev].filter(id => visible.has(id)));
      return next.size === prev.size ? prev : next;
    });
  }, []);

  const isSelected = useCallback((id: string) => selectedIds.has(id), [selectedIds]);

  const isAllSelected = useCallback((ids: string[]) => {
    if (ids.length === 0) return false;
    return ids.every(id => selectedIds.has(id));
  }, [selectedIds]);

  return (
    <TaskSelectionContext.Provider value={{ selectedIds, toggle, selectAll, deselectAll, retainSelection, isSelected, isAllSelected }}>
      {children}
    </TaskSelectionContext.Provider>
  );
}

export function useTaskSelection() {
  const ctx = useContext(TaskSelectionContext);
  if (!ctx) throw new Error('useTaskSelection must be used within TaskSelectionProvider');
  return ctx;
}
