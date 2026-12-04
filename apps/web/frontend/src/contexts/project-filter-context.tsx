'use client';

import { createContext, useCallback, useContext, useMemo, useState, ReactNode } from 'react';
import { useSpace } from '@/contexts/space-context';
import { useProjects } from '@/hooks/use-projects';
import { Task } from '@/types';

/** Filter key of tasks that have no project. */
export const INBOX_FILTER_KEY = 'inbox';

interface ProjectFilterContextType {
  /** Chosen project ids (and INBOX_FILTER_KEY). Empty means "no filter". */
  selectedKeys: ReadonlySet<string>;
  toggle: (key: string) => void;
  clear: () => void;
}

const ProjectFilterContext = createContext<ProjectFilterContextType | null>(null);

/**
 * Project filter of the lists that span projects (Today, Upcoming, ...).
 * One filter is shared by all of them, so it survives switching between those
 * views; it lives in memory only and is gone after a reload.
 */
export function ProjectFilterProvider({ children }: { children: ReactNode }) {
  const [chosen, setChosen] = useState<ReadonlySet<string>>(new Set());
  // Chosen projects may be of any space while the lists span spaces
  const { scope } = useSpace();
  const { data: projects } = useProjects(scope);

  // A deleted project must not leave a filter behind that nothing on screen can undo.
  const selectedKeys = useMemo(() => {
    if (chosen.size === 0 || !projects) return chosen;
    const known = new Set([INBOX_FILTER_KEY, ...projects.map((p) => p.id)]);
    const valid = [...chosen].filter((key) => known.has(key));
    return valid.length === chosen.size ? chosen : new Set(valid);
  }, [chosen, projects]);

  const toggle = useCallback((key: string) => {
    setChosen((prev) => {
      const next = new Set(prev);
      if (next.has(key)) {
        next.delete(key);
      } else {
        next.add(key);
      }
      return next;
    });
  }, []);

  const clear = useCallback(() => setChosen(new Set()), []);

  const value = useMemo(() => ({ selectedKeys, toggle, clear }), [selectedKeys, toggle, clear]);

  return <ProjectFilterContext.Provider value={value}>{children}</ProjectFilterContext.Provider>;
}

export function useProjectFilter() {
  const ctx = useContext(ProjectFilterContext);
  if (!ctx) throw new Error('useProjectFilter must be used within ProjectFilterProvider');
  return ctx;
}

/**
 * For Today, Upcoming, Overdue and No date, which span spaces: the tasks that
 * pass the space filter and then the project filter. A chosen project of a
 * space that is filtered out does not count, as the filter control does not show it.
 * `enabled: false` (a list of one space): the tasks as they are, and no projects are loaded.
 */
export function useFilterBySpaceAndProject(tasks: Task[], { enabled = true }: { enabled?: boolean } = {}): Task[] {
  const { selectedKeys } = useProjectFilter();
  const { scope, spaceFilter } = useSpace();
  const { data: projects } = useProjects(scope, { enabled });
  return useMemo(() => {
    if (!enabled) return tasks;
    const inSpaces = spaceFilter.size === 0 ? tasks : tasks.filter((task) => spaceFilter.has(task.space_id));
    if (selectedKeys.size === 0) return inSpaces;
    const hidden = new Set(
      spaceFilter.size === 0 ? [] : (projects ?? []).filter((p) => !spaceFilter.has(p.space_id)).map((p) => p.id)
    );
    const keys = [...selectedKeys].filter((key) => !hidden.has(key));
    if (keys.length === 0) return inSpaces;
    return inSpaces.filter((task) => keys.includes(task.project_id ?? INBOX_FILTER_KEY));
  }, [enabled, tasks, selectedKeys, spaceFilter, projects]);
}

/**
 * The tasks that pass the project filter (all of them when no project is chosen).
 * `enabled: false`: the tasks as they are.
 */
export function useFilterByProject(tasks: Task[], { enabled = true }: { enabled?: boolean } = {}): Task[] {
  const { selectedKeys } = useProjectFilter();
  return useMemo(
    () =>
      !enabled || selectedKeys.size === 0
        ? tasks
        : tasks.filter((task) => selectedKeys.has(task.project_id ?? INBOX_FILTER_KEY)),
    [enabled, tasks, selectedKeys]
  );
}
