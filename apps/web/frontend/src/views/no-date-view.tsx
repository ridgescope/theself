'use client';

import { ProjectOnlyGroupedList } from '@/components/task';
import { FilteredTaskView } from './filtered-task-view';
import { ViewProps } from './types';
import { useScopedProjects } from './use-scope';

export function NoDateView({ projects, onTaskClick }: ViewProps) {
  const scopedProjects = useScopedProjects(projects);
  return (
    <FilteredTaskView
      title="No date"
      filter={{ has_due_date: 'false' }}
      onTaskClick={onTaskClick}
      projectFilter
      allSpaces
      renderList={(tasks) => (
        <ProjectOnlyGroupedList
          tasks={tasks}
          projects={scopedProjects}
          onTaskClick={onTaskClick}
          emptyMessage="No tasks without date"
        />
      )}
    />
  );
}
