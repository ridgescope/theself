import { MutationObserver, QueryClient, QueryKey, useMutation, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { tasksApi } from '@/lib/api';
import { Task, TaskStatus } from '@/types';
import {
  CacheSnapshot,
  cachedTask,
  cachedTaskData,
  cancelTaskQueries,
  invalidateTaskData,
  listParams,
  spaceOfTask,
} from './cache';

/** Shared by complete and uncomplete so overlapping toggles can see each other. */
const TASK_COMPLETION_MUTATION_KEY = ['tasks', 'completion'];

/** Server timestamps are naive UTC, e.g. "2026-11-24T08:00:00". */
function serverNow(): string {
  return new Date().toISOString().slice(0, 19);
}

/**
 * True when a cached list can no longer contain the task once its completed
 * state is `completed`: the list asked for the opposite state, or it is the
 * overdue list, which only holds open tasks.
 */
function listExcludes(queryKey: QueryKey, completed: boolean): boolean {
  const filters = listParams(queryKey);
  if (!filters) return false;
  if (filters.completed === String(!completed)) return true;
  return completed && filters.overdue === 'true';
}

/**
 * Show a completion toggle immediately: mark the task in every cached copy and
 * drop it from lists that only hold tasks in the other state. Returns what was
 * overwritten, for `restoreTask`.
 */
async function applyOptimisticCompletion(
  queryClient: QueryClient,
  id: string,
  completed: boolean,
  /** Other fields that change with it (a reopened task gets its status back). */
  extra: Partial<Task> = {}
): Promise<{ snapshot: CacheSnapshot }> {
  await cancelTaskQueries(queryClient);
  // Remember the task's space before the task may leave every cached list
  spaceOfTask(queryClient, id);

  const completedAt = completed ? serverNow() : null;
  const patch = (task: Task): Task => ({ ...task, completed, completed_at: completedAt, ...extra });
  const snapshot: CacheSnapshot = [];

  for (const [key, data] of cachedTaskData(queryClient)) {
    if (Array.isArray(data)) {
      if (!data.some((task) => task.id === id)) continue;
      queryClient.setQueryData(
        key,
        listExcludes(key, completed)
          ? data.filter((task) => task.id !== id)
          : data.map((task) => (task.id === id ? patch(task) : task))
      );
    } else {
      if (data.id !== id) continue;
      queryClient.setQueryData(key, patch(data));
    }
    snapshot.push([key, data]);
  }
  return { snapshot };
}

/**
 * `current` with the task at `before[index]` put back where it was: after the
 * nearest task that preceded it in `before` and is still in the list.
 */
function putBack(current: Task[], before: Task[], index: number): Task[] {
  let at = 0;
  for (let i = index - 1; i >= 0; i--) {
    const found = current.findIndex((task) => task.id === before[i].id);
    if (found >= 0) {
      at = found + 1;
      break;
    }
  }
  return [...current.slice(0, at), before[index], ...current.slice(at)];
}

/**
 * Undo a failed toggle of one task: give it back its completion state in every
 * cached copy, return it to the lists it left and take it out of those it
 * entered. Only this task is touched: other toggles may have changed the same
 * lists meanwhile, and writing the old lists back would undo them too.
 */
function restoreTask(queryClient: QueryClient, id: string, context: { snapshot: CacheSnapshot } | undefined) {
  const restore = (now: Task, was: Task): Task => ({
    ...now,
    completed: was.completed,
    completed_at: was.completed_at,
    status: was.status,
  });
  for (const [key, before] of context?.snapshot ?? []) {
    const current = queryClient.getQueryData<Task[] | Task>(key);
    // Dropped since: the refetch that follows fills it
    if (!current) continue;
    if (!Array.isArray(before) || !Array.isArray(current)) {
      if (!Array.isArray(before) && !Array.isArray(current)) {
        queryClient.setQueryData(key, restore(current, before as Task));
      }
      continue;
    }
    const tasks = before as Task[];
    const index = tasks.findIndex((task) => task.id === id);
    const listed = current.some((task) => task.id === id);
    if (index < 0) {
      if (listed) queryClient.setQueryData(key, current.filter((task) => task.id !== id));
    } else if (listed) {
      queryClient.setQueryData(key, current.map((task) => (task.id === id ? restore(task, tasks[index]) : task)));
    } else {
      queryClient.setQueryData(key, putBack(current, tasks, index));
    }
  }
}

/**
 * Refetch after a completion toggle, but only once the last overlapping toggle
 * has settled: an earlier refetch could bring back a task whose request is
 * still in flight.
 */
function settleOptimisticCompletion(queryClient: QueryClient) {
  if (queryClient.isMutating({ mutationKey: TASK_COMPLETION_MUTATION_KEY }) === 1) {
    invalidateTaskData(queryClient, { counts: true });
  }
}

/** A completion that can still be undone: what the task had, and where it was, before it. */
interface UndoableCompletion {
  id: string;
  /** Completing takes the status away; undoing puts it back. */
  status: TaskStatus | null;
  /** The cached lists and copies as they were before the completion. */
  snapshot: CacheSnapshot;
}

/** How long "Undo" is offered after a completion. Each further completion starts the time again. */
const UNDO_WINDOW_MS = 5000;

/** The completions the toast on screen undoes: every one made while it was shown. */
const undoable = new Map<string, UndoableCompletion>();
let undoToastId: string | undefined;
let undoToastCount = 0;
let undoTimer: ReturnType<typeof setTimeout> | undefined;

function closeUndo() {
  clearTimeout(undoTimer);
  undoable.clear();
  if (undoToastId !== undefined) toast.dismiss(undoToastId);
  undoToastId = undefined;
}

function showUndo(queryClient: QueryClient) {
  // A toast of its own for every batch: one that is being dismissed is not brought back
  undoToastId ??= `task-completion-undo-${++undoToastCount}`;
  const shown = undoToastId;
  toast(undoable.size === 1 ? 'Task completed' : `${undoable.size} tasks completed`, {
    id: shown,
    // Closed by the timer below, which a further completion restarts
    duration: Infinity,
    action: {
      label: 'Undo',
      onClick: () => {
        const completions = [...undoable.values()];
        closeUndo();
        for (const completion of completions) {
          // A failure is reported by the mutation cache
          new MutationObserver(queryClient, undoCompletionOptions(queryClient)).mutate(completion).catch(() => {});
        }
      },
    },
    // Swiped away by the person
    onDismiss: () => {
      if (undoToastId === shown) {
        undoToastId = undefined;
        closeUndo();
      }
    },
  });
}

/** Offer to undo a completion that the server has made, together with those already on offer. */
function offerUndo(queryClient: QueryClient, completion: UndoableCompletion) {
  undoable.set(completion.id, completion);
  clearTimeout(undoTimer);
  undoTimer = setTimeout(closeUndo, UNDO_WINDOW_MS);
  showUndo(queryClient);
}

/** The task was reopened by other means: there is nothing left to undo for it. */
function withdrawUndo(queryClient: QueryClient, id: string) {
  if (!undoable.delete(id)) return;
  if (undoable.size === 0) closeUndo();
  else showUndo(queryClient);
}

/**
 * Put a reopened task back into the lists the completion took it out of, where
 * it was. Lists that were dropped since are left alone; the refetch that
 * follows fills them. What is overwritten is added to `undone`.
 */
function reinsertIntoLists(queryClient: QueryClient, { id, snapshot }: UndoableCompletion, undone: CacheSnapshot) {
  for (const [key, before] of snapshot) {
    if (!Array.isArray(before) || listExcludes(key, false)) continue;
    const current = queryClient.getQueryData<Task[]>(key);
    if (!Array.isArray(current) || current.some((task) => task.id === id)) continue;
    const tasks = before as Task[];
    const index = tasks.findIndex((task) => task.id === id);
    if (index < 0) continue;
    queryClient.setQueryData(key, putBack(current, tasks, index));
    undone.push([key, current]);
  }
}

/** Reopen a task that was just completed, as it was: with its status, at its place in the lists. */
function undoCompletionOptions(queryClient: QueryClient) {
  return {
    mutationKey: TASK_COMPLETION_MUTATION_KEY,
    mutationFn: async ({ id, status }: UndoableCompletion) => {
      const space = spaceOfTask(queryClient, id);
      const task = await tasksApi.uncomplete(id, space);
      return status ? tasksApi.update(id, { status_id: status.id }, space) : task;
    },
    meta: { errorMessage: "Couldn't undo the completion" },
    onMutate: async (completion: UndoableCompletion) => {
      const context = await applyOptimisticCompletion(queryClient, completion.id, false, { status: completion.status });
      reinsertIntoLists(queryClient, completion, context.snapshot);
      return context;
    },
    onError: (_error: Error, completion: UndoableCompletion, context: { snapshot: CacheSnapshot } | undefined) =>
      restoreTask(queryClient, completion.id, context),
    onSettled: () => settleOptimisticCompletion(queryClient),
  };
}

/**
 * Complete a task. The lists update immediately and the task is restored in them if the request fails.
 * Once the server has completed it, a toast offers to undo it for a few seconds.
 */
export function useCompleteTask() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationKey: TASK_COMPLETION_MUTATION_KEY,
    mutationFn: (id: string) => tasksApi.complete(id, spaceOfTask(queryClient, id)),
    meta: { errorMessage: "Couldn't complete task" },
    onMutate: async (id) => {
      const before = cachedTask(queryClient, id);
      const context = await applyOptimisticCompletion(queryClient, id, true);
      return { ...context, status: before?.status ?? null };
    },
    onError: (_error, id, context) => restoreTask(queryClient, id, context),
    onSuccess: (_task, id, context) =>
      offerUndo(queryClient, { id, status: context.status, snapshot: context.snapshot }),
    onSettled: () => settleOptimisticCompletion(queryClient),
  });
}

/**
 * Complete many tasks (those of them that are open). Each is a completion of
 * its own, so one toast offers to undo them all.
 */
export function useCompleteTasks() {
  const queryClient = useQueryClient();
  const completeTask = useCompleteTask();

  return (ids: string[]) => {
    for (const id of ids) {
      if (!cachedTask(queryClient, id)?.completed) completeTask.mutate(id);
    }
  };
}

/** Reopen a task. The lists update immediately and the task is restored in them if the request fails. */
export function useUncompleteTask() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationKey: TASK_COMPLETION_MUTATION_KEY,
    mutationFn: (id: string) => tasksApi.uncomplete(id, spaceOfTask(queryClient, id)),
    meta: { errorMessage: "Couldn't reopen task" },
    onMutate: (id) => {
      withdrawUndo(queryClient, id);
      return applyOptimisticCompletion(queryClient, id, false);
    },
    onError: (_error, id, context) => restoreTask(queryClient, id, context),
    onSettled: () => settleOptimisticCompletion(queryClient),
  });
}
