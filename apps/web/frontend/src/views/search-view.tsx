'use client';

import { useSearchTasks } from '@/hooks/use-tasks';
import { TaskList } from '@/components/task';
import { useFilterByProject } from '@/contexts/project-filter-context';
import { Task } from '@/types';
import { TaskViewLayout } from './task-view-layout';
import { ViewProps } from './types';

// Stable fallback so the project filter memo does not recompute on every render while loading.
const EMPTY_TASKS: Task[] = [];

interface SearchViewProps extends ViewProps {
  query: string;
}

export function SearchView({ onTaskClick, query }: SearchViewProps) {
  const search = useSearchTasks(query);
  const tasks = useFilterByProject(search.data ?? EMPTY_TASKS);

  return (
    <TaskViewLayout title={`Search: ${query}`} queries={[search]} tasks={tasks} projectFilter addTask={{}}>
      <TaskList
        tasks={tasks}
        onTaskClick={onTaskClick}
        showProject={true}
        emptyMessage="No tasks match your search"
      />
    </TaskViewLayout>
  );
}
