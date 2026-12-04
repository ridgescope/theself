import { useMutation, useQueryClient } from '@tanstack/react-query';
import { tasksApi } from '@/lib/api';
import { placeTask } from '@/lib/task-order';
import { Task } from '@/types';
import {
  CacheSnapshot,
  TASK_UPDATE_MUTATION_KEY,
  cachedProjects,
  cachedTaskData,
  cancelTaskQueries,
  findCachedTask,
  invalidateTaskData,
  listCoversSpace,
  listParams,
  rememberTaskSpace,
  rollback,
  settleOptimisticUpdate,
  spaceOfTask,
} from './cache';

/** Filters of a plain project list (`GET /tasks?project_id=…`), the only lists a moved task is inserted into. */
const PROJECT_LIST_PARAMS = new Set(['project_id', 'deleted', 'completed', 'space']);

/**
 * Move a task to a place in a project: a section (null: outside sections) and
 * an index among the open tasks there (drag and drop in a project view).
 * Cached lists show the new place immediately; a failed move puts them back.
 */
export function useMoveTask() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationKey: TASK_UPDATE_MUTATION_KEY,
    mutationFn: ({ id, projectId, sectionId, index }: { id: string; projectId: string | null; sectionId: string | null; index: number }) =>
      tasksApi.move(id, projectId, sectionId, index, spaceOfTask(queryClient, id)),
    meta: { errorMessage: "Couldn't move task" },
    onMutate: async ({ id, projectId, sectionId, index }) => {
      // Remember the task's space now: the view may change before the request is sent
      spaceOfTask(queryClient, id);
      await cancelTaskQueries(queryClient);
      const snapshot: CacheSnapshot = [];
      const cached = findCachedTask(queryClient, id)?.task;
      if (!cached) return { snapshot };

      const projects = cachedProjects(queryClient);
      const moved: Task = {
        ...cached,
        project_id: projectId,
        section_id: sectionId,
        project_name: projects.find((p) => p.id === projectId)?.name ?? null,
      };
      const destination = projectId ?? 'inbox';

      for (const [key, data] of cachedTaskData(queryClient)) {
        let next: Task[] | Task | undefined;
        if (!Array.isArray(data)) {
          next = data.id === id ? moved : undefined;
        } else {
          const params = listParams(key);
          const listProject = params?.project_id;
          const has = data.some((task) => task.id === id);
          if (listProject === undefined) {
            // Not ordered by project: the task keeps its place and only changes its fields.
            next = has ? data.map((task) => (task.id === id ? moved : task)) : undefined;
          } else if (listProject !== destination) {
            next = has ? data.filter((task) => task.id !== id) : undefined;
          } else {
            // Every space has an Inbox: only a list of the task's own space is its destination
            const belongs =
              has ||
              (listCoversSpace(params, moved.space_id) &&
                Object.keys(params ?? {}).every((param) => PROJECT_LIST_PARAMS.has(param)) &&
                !(params?.completed === 'false' && moved.completed));
            next = belongs ? placeTask(data.filter((task) => task.id !== id), moved, index) : undefined;
          }
        }
        if (next !== undefined) {
          queryClient.setQueryData(key, next);
          snapshot.push([key, data]);
        }
      }
      return { snapshot };
    },
    onError: (_error, _variables, context) => rollback(queryClient, context),
    onSettled: () => settleOptimisticUpdate(queryClient),
  });
}

/**
 * Move a task to another space, into a project there (null: its Inbox).
 * Not optimistic: the task changes database, and the lists follow the answer.
 */
export function useTransferTask() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: ({ id, spaceId, projectId }: { id: string; spaceId: string; projectId: string | null }) =>
      tasksApi.transfer(id, spaceId, projectId, spaceOfTask(queryClient, id)),
    meta: { errorMessage: "Couldn't move the task to the other space" },
    onSuccess: (task) => {
      rememberTaskSpace(task.id, task.space_id);
      queryClient.setQueryData(['tasks', 'detail', task.id], task);
      queryClient.invalidateQueries({ queryKey: ['comments', task.id] });
      // Its place in the Ongoing lane moved with it, to the other space's ordering
      queryClient.invalidateQueries({ queryKey: ['taskPositions'] });
      invalidateTaskData(queryClient, { counts: true });
    },
  });
}
