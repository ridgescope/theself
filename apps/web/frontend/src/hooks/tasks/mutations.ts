import { useMutation, useQueryClient } from '@tanstack/react-query';
import { ApiError, BATCH_UPDATE_LIMIT, tasksApi } from '@/lib/api';
import { Task, TaskBatchUpdate, TaskCreate, TaskUpdate } from '@/types';
import {
  TASK_UPDATE_MUTATION_KEY,
  applyOptimisticUpdate,
  invalidateTaskData,
  rollback,
  settleOptimisticUpdate,
  spaceOfTask,
} from './cache';

export function useCreateTask() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (data: TaskCreate) => tasksApi.create(data),
    meta: { errorMessage: "Couldn't add task" },
    onSuccess: () => invalidateTaskData(queryClient, { counts: true }),
  });
}

/** The task as the server has it, from the error of an edit made from an older version; null for any other error. */
export function conflictingTask(error: unknown): Task | null {
  if (!(error instanceof ApiError) || error.status !== 409) return null;
  return (error.detail?.task as Task | undefined) ?? null;
}

/**
 * PATCH one task. The cache is updated immediately and rolled back if the request fails.
 * `expectedVersion` makes the save conditional: it fails with a conflict
 * (`conflictingTask`) if the task changed since that version.
 * `handlesConflict`: the caller resolves a conflict itself, so no error toast is shown for it.
 */
export function useUpdateTask({ handlesConflict = false }: { handlesConflict?: boolean } = {}) {
  const queryClient = useQueryClient();

  return useMutation({
    mutationKey: TASK_UPDATE_MUTATION_KEY,
    mutationFn: ({ id, data, expectedVersion }: { id: string; data: TaskUpdate; expectedVersion?: number }) =>
      tasksApi.update(id, data, spaceOfTask(queryClient, id), expectedVersion),
    meta: { errorMessage: "Couldn't save task", ...(handlesConflict ? { handledStatus: 409 } : {}) },
    onMutate: ({ id, data }) => applyOptimisticUpdate(queryClient, [id], data),
    onError: (_error, _variables, context) => rollback(queryClient, context),
    onSettled: () => settleOptimisticUpdate(queryClient),
  });
}

/**
 * The requests of one bulk update: a request works on one space and takes a
 * limited number of tasks, so the ids are grouped by space and cut into chunks.
 */
function batchesBySpace(ids: string[], spaceOf: (id: string) => string | undefined) {
  const bySpace = new Map<string | undefined, string[]>();
  for (const id of new Set(ids)) {
    const space = spaceOf(id);
    bySpace.set(space, [...(bySpace.get(space) ?? []), id]);
  }
  const batches: { space: string | undefined; ids: string[] }[] = [];
  for (const [space, spaceIds] of bySpace) {
    for (let start = 0; start < spaceIds.length; start += BATCH_UPDATE_LIMIT) {
      batches.push({ space, ids: spaceIds.slice(start, start + BATCH_UPDATE_LIMIT) });
    }
  }
  return batches;
}

/**
 * Apply the same change to many tasks as one mutation with a single invalidation.
 * Each request (`POST /tasks/batch-update`) changes all of its tasks or none.
 */
export function useBulkUpdateTasks() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationKey: TASK_UPDATE_MUTATION_KEY,
    mutationFn: async ({ ids, data }: { ids: string[]; data: TaskBatchUpdate }) => {
      const batches = batchesBySpace(ids, (id) => spaceOfTask(queryClient, id));
      const results = await Promise.allSettled(
        batches.map((batch) => tasksApi.batchUpdate(batch.ids, data, batch.space))
      );
      let failed = 0;
      let reason: unknown;
      results.forEach((result, index) => {
        if (result.status === 'fulfilled') return;
        failed += batches[index].ids.length;
        reason ??= result.reason;
      });
      if (failed > 0) {
        const why = reason instanceof Error ? reason.message : 'unknown error';
        // The whole of it failed for one reason: that error itself, which the client knows how to
        // react to (signed out, a space that is gone). Part of it: how much, and the first reason.
        if (failed === ids.length && batches.length === 1 && reason instanceof ApiError) throw reason;
        // The reason goes along as the cause: what is done about an answer does not depend on how it is worded here
        const message = `${failed} of ${ids.length} tasks were not updated (${why})`;
        const error = reason instanceof ApiError ? new ApiError(message, reason.status, reason.detail) : new Error(message);
        error.cause = reason;
        throw error;
      }
    },
    meta: { errorMessage: "Couldn't update tasks" },
    onMutate: ({ ids, data }) => applyOptimisticUpdate(queryClient, ids, data),
    // Some requests may have succeeded: roll back, then let the refetch show the real state.
    onError: (_error, _variables, context) => rollback(queryClient, context),
    onSettled: () => settleOptimisticUpdate(queryClient),
  });
}

export function useDeleteTask() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (id: string) => tasksApi.delete(id, spaceOfTask(queryClient, id)),
    meta: { errorMessage: "Couldn't delete task" },
    onSuccess: (_data, id) => {
      // Drop the detail copy first so the invalidation below does not refetch a deleted task.
      queryClient.removeQueries({ queryKey: ['tasks', 'detail', id] });
      invalidateTaskData(queryClient, { counts: true });
    },
  });
}

/** Delete many tasks as one mutation with a single invalidation. */
export function useBulkDeleteTasks() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: async (ids: string[]) => {
      const results = await Promise.allSettled(ids.map((id) => tasksApi.delete(id, spaceOfTask(queryClient, id))));
      const failures = results.filter((r): r is PromiseRejectedResult => r.status === 'rejected');
      if (failures.length > 0) {
        const reason = failures[0].reason instanceof Error ? failures[0].reason.message : 'unknown error';
        throw new Error(`${failures.length} of ${ids.length} tasks were not deleted (${reason})`);
      }
    },
    meta: { errorMessage: "Couldn't delete tasks" },
    // Runs on failure too: some of the requests may have succeeded.
    onSettled: (_data, _error, ids) => {
      ids.forEach((id) => queryClient.removeQueries({ queryKey: ['tasks', 'detail', id] }));
      invalidateTaskData(queryClient, { counts: true });
    },
  });
}
