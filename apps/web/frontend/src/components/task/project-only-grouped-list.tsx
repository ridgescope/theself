'use client';

import { useMemo, useState } from 'react';
import { useSpace } from '@/contexts/space-context';
import { Task, Project } from '@/types';
import { EmptyState } from './empty-state';
import { groupByProject } from './group-by-project';
import { ProjectSection } from './project-section';

interface ProjectOnlyGroupedListProps {
  tasks: Task[];
  projects: Project[];
  onTaskClick: (task: Task) => void;
  emptyMessage?: string;
}

/** Tasks grouped by project only (no date level), each group with its own "Add task". */
export function ProjectOnlyGroupedList({
  tasks,
  projects,
  onTaskClick,
  emptyMessage = 'No tasks',
}: ProjectOnlyGroupedListProps) {
  // Key of the project whose add-task form is open; only one is open at a time.
  const [activeAddTaskKey, setActiveAddTaskKey] = useState<string | null>(null);
  const { spaces, current } = useSpace();
  const groups = useMemo(
    () => groupByProject(tasks, projects, { spaces, currentId: current.id }),
    [tasks, projects, spaces, current.id]
  );

  if (tasks.length === 0) {
    return <EmptyState message={emptyMessage} />;
  }

  return (
    <div className="space-y-4">
      {groups.map((group) => {
        const key = group.key;
        return (
          <ProjectSection
            key={key}
            group={group}
            onTaskClick={onTaskClick}
            addTask={{
              open: activeAddTaskKey === key,
              onOpenChange: (open) => setActiveAddTaskKey(open ? key : null),
            }}
          />
        );
      })}
    </div>
  );
}
