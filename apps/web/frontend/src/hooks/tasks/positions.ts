import { useMutation, useQueries, useQueryClient } from '@tanstack/react-query';
import { tasksApi } from '@/lib/api';
import { spaceOfTask } from './cache';

export function useReorderTasks() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: ({
      taskIds,
      contextType,
      contextKey,
      space,
      positions,
    }: {
      taskIds: string[];
      contextType: string;
      contextKey: string;
      /** The space whose ordering is written, when it is not the current one. */
      space?: string;
      /** Explicit positions, one per task, instead of 0..n-1 (a list that spans spaces). */
      positions?: number[];
    }) => tasksApi.reorder(taskIds, contextType, contextKey, space, positions),
    meta: { errorMessage: "Couldn't save the new order" },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['tasks'] });
      queryClient.invalidateQueries({ queryKey: ['taskPositions'] });
    },
  });
}

export interface SpacePosition {
  task_id: string;
  position: number;
  space_id: string;
}

/**
 * The positions of one ordering context in several spaces, merged into one
 * list by position (ties: the order of `spaceIds`). Used by the Ongoing lane,
 * which may hold tasks of every space.
 */
export function useTaskPositionsInSpaces(contextType: string, contextKey: string, spaceIds: string[]): SpacePosition[] {
  return useQueries({
    queries: spaceIds.map((spaceId) => ({
      queryKey: ['taskPositions', contextType, contextKey, spaceId],
      queryFn: () => tasksApi.getPositions(contextType, contextKey, spaceId),
    })),
    combine: (results) =>
      results
        .flatMap((result, index) =>
          (result.data ?? []).map((position): SpacePosition => ({ ...position, space_id: spaceIds[index] }))
        )
        .sort(
          (a, b) => a.position - b.position || spaceIds.indexOf(a.space_id) - spaceIds.indexOf(b.space_id)
        ),
  });
}

export function useDeleteTaskPosition() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: ({
      id,
      contextType,
      contextKey,
    }: {
      id: string;
      contextType: string;
      contextKey: string;
    }) => tasksApi.deletePosition(id, contextType, contextKey, spaceOfTask(queryClient, id)),
    meta: { errorMessage: "Couldn't save the new order" },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['taskPositions'] });
      queryClient.invalidateQueries({ queryKey: ['tasks'] });
    },
  });
}
