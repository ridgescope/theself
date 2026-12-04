'use client';

import { ReactNode, useEffect, useState } from 'react';
import { Task } from '@/types';
import { useAddTaskSpace } from './use-scope';
import { AddTaskInline } from '@/components/quick-add';
import { useTaskSelection } from '@/contexts/task-selection-context';
import { ViewHeader } from './view-header';

/** The parts of a React Query result the layout needs. */
interface QueryState {
  data: unknown;
  isLoading: boolean;
  error: Error | null;
  refetch: () => unknown;
}

interface TaskViewLayoutProps {
  title: string;
  /** Every query the view depends on; drives the loading and error states. */
  queries: QueryState[];
  /** The tasks the view shows. Used for the count, "Select all" and selection pruning. */
  tasks: Task[];
  /** Number shown in the header when it differs from `tasks.length` (tasks hidden in collapsed sections are counted, not selectable). */
  taskCount?: number;
  /**
   * Tasks shown in `children` under headers of their own (subproject sections).
   * They are on screen, so they may stay selected, but this header does not count them.
   */
  sectionTasks?: Task[];
  showCompleted?: boolean;
  /** Provide to show the "Show completed" toggle. */
  onShowCompletedChange?: (show: boolean) => void;
  /**
   * Show the project filter in the header. The view applies it: `tasks` (and the
   * list it renders) must already be filtered with `useFilterByProject`.
   */
  projectFilter?: boolean;
  /** The list spans spaces: show the space filter. The view applies it. */
  spaceFilter?: boolean;
  /** Show an "Add task" form under the list, optionally prefilled with a project. */
  addTask?: { defaultProjectId?: string };
  /** The task list (and anything else between the header and "Add task"). */
  children: ReactNode;
}

/**
 * Frame shared by every dashboard view: loading state, error state, header,
 * list slot and the optional "Add task" toggle. It also keeps the bulk
 * selection limited to the tasks this view currently shows.
 */
export function TaskViewLayout({
  title,
  queries,
  tasks,
  taskCount,
  sectionTasks,
  showCompleted,
  onShowCompletedChange,
  projectFilter,
  spaceFilter,
  addTask,
  children,
}: TaskViewLayoutProps) {
  const [showAddTask, setShowAddTask] = useState(false);
  const { retainSelection } = useTaskSelection();

  const addTaskSpace = useAddTaskSpace();
  const isLoading = queries.some((q) => q.isLoading);
  const failed = queries.filter((q) => q.error);
  // A failed refetch keeps the previous data; only a query with nothing to show blocks the view.
  const isBlocked = failed.some((q) => q.data === undefined);
  const errorMessage = failed[0]?.error?.message;
  const retry = () => failed.forEach((q) => q.refetch());

  // Bulk actions apply to the whole selection, so it must never contain a task
  // that is not on screen (after a search/filter change, completion, reload...).
  const visibleIdsKey =
    isLoading || isBlocked ? '' : [...tasks, ...(sectionTasks ?? [])].map((t) => t.id).join(',');
  useEffect(() => {
    retainSelection(visibleIdsKey ? visibleIdsKey.split(',') : []);
  }, [visibleIdsKey, retainSelection]);

  if (isLoading) {
    return <div className="text-center py-12 text-gray-500">Loading...</div>;
  }

  if (isBlocked) {
    return (
      <>
        <h1 className="mb-4 text-title font-bold text-ink">{title}</h1>
        <div className="flex flex-col items-center justify-center gap-1 py-12 text-muted-foreground">
          <p>Couldn&apos;t load tasks</p>
          <p className="text-ui">{errorMessage}</p>
          <RetryButton onClick={retry} />
        </div>
      </>
    );
  }

  return (
    <>
      <ViewHeader
        title={title}
        taskCount={taskCount ?? tasks.length}
        showCompleted={showCompleted}
        onShowCompletedChange={onShowCompletedChange}
        allTaskIds={tasks.map((t) => t.id)}
        projectFilter={projectFilter}
        spaceFilter={spaceFilter}
      />
      {failed.length > 0 && (
        <div className="mb-4 flex items-center justify-between gap-3 rounded-[5px] border border-red-200 bg-red-50 px-3 py-2 text-ui text-red-700">
          <span>Couldn&apos;t refresh tasks ({errorMessage}). Showing the last loaded data.</span>
          <RetryButton onClick={retry} />
        </div>
      )}
      {children}
      {addTask && (
        <AddTaskInline
          defaultProjectId={addTask.defaultProjectId}
          defaultSpaceId={spaceFilter ? addTaskSpace : undefined}
          open={showAddTask}
          onOpenChange={setShowAddTask}
        />
      )}
    </>
  );
}

function RetryButton({ onClick }: { onClick: () => void }) {
  return (
    <button
      onClick={onClick}
      className="shrink-0 text-ui font-medium text-brand hover:underline cursor-pointer"
    >
      Try again
    </button>
  );
}
