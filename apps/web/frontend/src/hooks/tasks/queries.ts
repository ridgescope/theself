import { useQueries, useQuery, useQueryClient } from '@tanstack/react-query';
import { useSpace } from '@/contexts/space-context';
import { ApiError, tasksApi, searchApi } from '@/lib/api';
import { TASK_UPDATE_MUTATION_KEY, findCachedTask, spaceOfTask } from './cache';

/**
 * Tasks are changed by others while a page is open: by agents, by other
 * members, in another tab. Lists that have gone stale are loaded again when the
 * person comes back to the window, and the task card on screen asks every
 * half a minute (`useTask`, `useComments`).
 */
export const SEE_OTHERS_CHANGES_ON_FOCUS = true;
export const OPEN_TASK_POLL_MS = 30_000;

/**
 * A task list. `params` are the `GET /tasks` filters plus, optionally, `space`:
 * a space id, or ALL_SPACES for a list that spans spaces. Without it the list
 * is of the current space. The space is part of the query key.
 */
export function useTasks(params?: Record<string, string>) {
  const { current } = useSpace();
  const withSpace = { space: current.id, ...params };

  return useQuery({
    queryKey: ['tasks', withSpace],
    queryFn: () => tasksApi.list(withSpace),
    refetchOnWindowFocus: SEE_OTHERS_CHANGES_ON_FOCUS,
  });
}

/** Several task lists at once, one query per entry of `paramsList` (same cache entries as `useTasks`). */
export function useTaskLists(paramsList: Record<string, string>[]) {
  const { current } = useSpace();

  return useQueries({
    queries: paramsList.map((params) => {
      const withSpace = { space: current.id, ...params };
      return {
        queryKey: ['tasks', withSpace],
        queryFn: () => tasksApi.list(withSpace),
        refetchOnWindowFocus: SEE_OTHERS_CHANGES_ON_FOCUS,
      };
    }),
  });
}

/**
 * Live copy of one task. Seeded from whichever list the task was opened from,
 * then kept fresh by the same invalidations (and optimistic updates) as lists,
 * so it stays available even after the task leaves the list it was opened from.
 */
export function useTask(id: string | null) {
  const queryClient = useQueryClient();

  return useQuery({
    queryKey: ['tasks', 'detail', id],
    queryFn: () => tasksApi.get(id!, spaceOfTask(queryClient, id!)),
    enabled: !!id,
    // A task that is not there will not appear on a second try (the id may come from a link)
    retry: (failures, error) => !(error instanceof ApiError && error.status === 404) && failures < 3,
    refetchOnWindowFocus: SEE_OTHERS_CHANGES_ON_FOCUS,
    // Not while an edit is being saved: an answer from before it would briefly put the old value back
    refetchInterval: () => (queryClient.isMutating({ mutationKey: TASK_UPDATE_MUTATION_KEY }) ? false : OPEN_TASK_POLL_MS),
    initialData: () => (id ? findCachedTask(queryClient, id)?.task : undefined),
    initialDataUpdatedAt: () => (id ? findCachedTask(queryClient, id)?.updatedAt : undefined),
  });
}

export function useSearchTasks(query: string) {
  const { current } = useSpace();

  return useQuery({
    queryKey: ['search', query, current.id],
    queryFn: () => searchApi.search(query, current.id),
    enabled: query.length > 0,
  });
}
