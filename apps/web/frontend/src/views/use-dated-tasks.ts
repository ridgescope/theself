import { useTasks } from '@/hooks/use-tasks';
import { Task } from '@/types';
import { useScopeFilter } from './use-scope';

// Stable fallback so memos that depend on the lists do not recompute on every render while loading.
const EMPTY_TASKS: Task[] = [];

/**
 * The two lists Today and Upcoming are made of: every task with a due date
 * (open ones only, unless `showCompleted`) and the overdue ones, which the
 * server works out and which are always open.
 */
export function useDatedAndOverdueTasks(showCompleted: boolean) {
  const scopeFilter = useScopeFilter();
  const datedQuery = useTasks({
    has_due_date: 'true',
    deleted: 'false',
    ...scopeFilter,
    ...(showCompleted ? {} : { completed: 'false' }),
  });
  const overdueQuery = useTasks({ overdue: 'true', deleted: 'false', ...scopeFilter });

  return {
    datedQuery,
    overdueQuery,
    dated: datedQuery.data ?? EMPTY_TASKS,
    overdue: overdueQuery.data ?? EMPTY_TASKS,
  };
}

/** `tasks` followed by the overdue ones that are not already among them. */
export function withOverdue(tasks: Task[], overdue: Task[]): Task[] {
  const seen = new Set(tasks.map((task) => task.id));
  return [...tasks, ...overdue.filter((task) => !seen.has(task.id))];
}
