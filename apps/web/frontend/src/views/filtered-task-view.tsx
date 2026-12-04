'use client';

import { ReactNode, useState } from 'react';
import { useTasks } from '@/hooks/use-tasks';
import { TaskList } from '@/components/task';
import { useFilterByProject, useFilterBySpaceAndProject } from '@/contexts/project-filter-context';
import { useSpace } from '@/contexts/space-context';
import { Task } from '@/types';
import { TaskViewLayout } from './task-view-layout';

// Stable fallback so the project filter memo does not recompute on every render while loading.
const EMPTY_TASKS: Task[] = [];

interface FilteredTaskViewProps {
  title: string;
  /** `GET /tasks` filter. `deleted=false` and the "Show completed" toggle are added here. */
  filter: Record<string, string>;
  onTaskClick: (task: Task) => void;
  /** Show the project name on each row of the default flat list. */
  showProject?: boolean;
  emptyMessage?: string;
  /** Show "Add task" under the list, optionally prefilled with a project. Pass false to hide it. */
  addTask?: { defaultProjectId?: string } | false;
  /** Offer the project filter. For lists that span projects. */
  projectFilter?: boolean;
  /** The list spans the user's spaces and offers the space filter (Overdue, No date). */
  allSpaces?: boolean;
  /** Replace the default flat TaskList. */
  renderList?: (tasks: Task[]) => ReactNode;
}

/**
 * A view backed by one filtered task query with a "Show completed" toggle:
 * Inbox, Overdue, No date, a project, a label.
 */
export function FilteredTaskView({
  title,
  filter,
  onTaskClick,
  showProject = true,
  emptyMessage = 'No tasks',
  addTask = {},
  projectFilter = false,
  allSpaces = false,
  renderList,
}: FilteredTaskViewProps) {
  const [showCompleted, setShowCompleted] = useState(false);
  const { scope } = useSpace();

  const query = useTasks({
    deleted: 'false',
    ...filter,
    ...(showCompleted ? {} : { completed: 'false' }),
    ...(allSpaces && scope ? { space: scope } : {}),
  });
  const allTasks = query.data ?? EMPTY_TASKS;
  // One of the two filters applies, or neither; the other does nothing
  const byProject = useFilterByProject(allTasks, { enabled: projectFilter && !allSpaces });
  const tasks = useFilterBySpaceAndProject(byProject, { enabled: allSpaces });

  return (
    <TaskViewLayout
      title={title}
      queries={[query]}
      tasks={tasks}
      showCompleted={showCompleted}
      onShowCompletedChange={setShowCompleted}
      projectFilter={projectFilter}
      spaceFilter={allSpaces}
      addTask={addTask || undefined}
    >
      {renderList ? (
        renderList(tasks)
      ) : (
        <TaskList
          tasks={tasks}
          onTaskClick={onTaskClick}
          showProject={showProject}
          emptyMessage={emptyMessage}
        />
      )}
    </TaskViewLayout>
  );
}
