import { QueryClient, QueryKey } from '@tanstack/react-query';
import { ALL_SPACES } from '@/lib/space';
import { LabelWithCount, Project, Status, Task, TaskUpdate } from '@/types';

/**
 * Query key roots whose data contains Task objects:
 * ['tasks', params] lists, ['tasks', 'detail', id] single tasks and ['search', query] results.
 */
export const TASK_DATA_KEYS: QueryKey[] = [['tasks'], ['search']];

/** Cached lists and single tasks as they were before an optimistic change. */
export type CacheSnapshot = [QueryKey, unknown][];

/**
 * Invalidate everything that renders tasks. Pass `counts` when the change can
 * alter the task counts shown per project and label (sidebar) or per status (space settings).
 */
export function invalidateTaskData(queryClient: QueryClient, { counts = false } = {}) {
  for (const queryKey of TASK_DATA_KEYS) {
    queryClient.invalidateQueries({ queryKey });
  }
  if (counts) {
    queryClient.invalidateQueries({ queryKey: ['projects'] });
    queryClient.invalidateQueries({ queryKey: ['labels'] });
    queryClient.invalidateQueries({ queryKey: ['statuses'] });
  }
}

/** Stop in-flight fetches so an older response cannot overwrite an optimistic value. */
export function cancelTaskQueries(queryClient: QueryClient) {
  return Promise.all(TASK_DATA_KEYS.map((queryKey) => queryClient.cancelQueries({ queryKey })));
}

/** Every cached list of tasks and single task, with its query key. */
export function cachedTaskData(queryClient: QueryClient): [QueryKey, Task[] | Task][] {
  return TASK_DATA_KEYS.flatMap((queryKey) =>
    queryClient
      .getQueriesData<Task[] | Task>({ queryKey })
      .filter((entry): entry is [QueryKey, Task[] | Task] => !!entry[1])
  );
}

/** The `GET /tasks` filters of a cached list, from its query key; null for a single task or a search. */
export function listParams(queryKey: QueryKey): Record<string, string> | null {
  const params = queryKey[0] === 'tasks' ? queryKey[1] : undefined;
  return params && typeof params === 'object' ? (params as Record<string, string>) : null;
}

/** True when a list with these params shows tasks of the space: it is of that space, or spans all of them. */
export function listCoversSpace(params: Record<string, string> | null, spaceId: string): boolean {
  const space = params?.space;
  return space === undefined || space === ALL_SPACES || space === spaceId;
}

/** Rewrite the given tasks in every cached list/detail; returns what was overwritten. */
function patchCachedTasks(
  queryClient: QueryClient,
  ids: ReadonlySet<string>,
  patch: (task: Task) => Task
): CacheSnapshot {
  const snapshot: CacheSnapshot = [];
  for (const [key, data] of cachedTaskData(queryClient)) {
    if (Array.isArray(data)) {
      if (!data.some((task) => ids.has(task.id))) continue;
      queryClient.setQueryData(key, data.map((task) => (ids.has(task.id) ? patch(task) : task)));
    } else {
      if (!ids.has(data.id)) continue;
      queryClient.setQueryData(key, patch(data));
    }
    snapshot.push([key, data]);
  }
  return snapshot;
}

/** Every cached project, of the current space and of any other space that has been listed. */
export function cachedProjects(queryClient: QueryClient): Project[] {
  return queryClient.getQueriesData<Project[]>({ queryKey: ['projects'] }).flatMap(([, list]) => list ?? []);
}

/** Build the function that applies a PATCH payload to a cached Task. */
function taskUpdater(queryClient: QueryClient, data: TaskUpdate): (task: Task) => Task {
  const { label_ids, project_id, status_id, ...fields } = data;
  // Keys that are present but undefined are not sent to the server, so skip them here too.
  const direct = Object.fromEntries(
    Object.entries(fields).filter(([, value]) => value !== undefined)
  ) as Partial<Task>;
  const projects = cachedProjects(queryClient);
  const labels = queryClient.getQueriesData<LabelWithCount[]>({ queryKey: ['labels'] }).flatMap(([, list]) => list ?? []);
  const statuses = queryClient.getQueriesData<Status[]>({ queryKey: ['statuses'] }).flatMap(([, list]) => list ?? []);

  return (task) => {
    const next: Task = { ...task, ...direct };
    if (project_id !== undefined) {
      // The API takes '' (or null) for "Inbox".
      next.project_id = project_id || null;
      next.project_name = projects.find((p) => p.id === next.project_id)?.name ?? null;
      // Sections belong to a project: another project takes the task out of its section.
      if (next.project_id !== task.project_id && data.section_id === undefined) {
        next.section_id = null;
      }
    }
    if (status_id !== undefined) {
      const status = status_id ? statuses.find((s) => s.id === status_id) : undefined;
      next.status = status ? { id: status.id, name: status.name, color: status.color } : null;
    }
    if (label_ids !== undefined) {
      next.labels = label_ids.flatMap((id) => {
        const label = labels.find((l) => l.id === id) ?? task.labels.find((l) => l.id === id);
        return label ? [{ id: label.id, name: label.name, color: label.color }] : [];
      });
    }
    return next;
  };
}

/** Show a PATCH of the given tasks immediately; returns what was overwritten, for `rollback`. */
export async function applyOptimisticUpdate(
  queryClient: QueryClient,
  ids: string[],
  data: TaskUpdate
): Promise<{ snapshot: CacheSnapshot }> {
  await cancelTaskQueries(queryClient);
  return { snapshot: patchCachedTasks(queryClient, new Set(ids), taskUpdater(queryClient, data)) };
}

/** Shared by single and bulk updates and moves so overlapping optimistic updates can see each other. */
export const TASK_UPDATE_MUTATION_KEY = ['tasks', 'update'];

/**
 * Refetch after an optimistic update, but only once the last overlapping update
 * has settled: an earlier refetch could return data from before a still-pending
 * PATCH and briefly overwrite its optimistic value.
 */
export function settleOptimisticUpdate(queryClient: QueryClient) {
  if (queryClient.isMutating({ mutationKey: TASK_UPDATE_MUTATION_KEY }) === 1) {
    invalidateTaskData(queryClient, { counts: true });
  }
}

/** Put back everything an optimistic update overwrote. */
export function rollback(queryClient: QueryClient, context: { snapshot: CacheSnapshot } | undefined) {
  context?.snapshot.forEach(([key, data]) => queryClient.setQueryData(key, data));
}

/** Newest cached copy of a task, taken from any list or search result that contains it. */
export function findCachedTask(queryClient: QueryClient, id: string) {
  let found: { task: Task; updatedAt: number } | undefined;
  for (const queryKey of TASK_DATA_KEYS) {
    for (const query of queryClient.getQueryCache().findAll({ queryKey })) {
      const data = query.state.data;
      if (!Array.isArray(data)) continue;
      const task = (data as Task[]).find((t) => t.id === id);
      if (task && (!found || query.state.dataUpdatedAt > found.updatedAt)) {
        found = { task, updatedAt: query.state.dataUpdatedAt };
      }
    }
  }
  return found;
}

/** The cached task as the card or a list has it: its detail copy, else the newest listed one. */
export function cachedTask(queryClient: QueryClient, id: string): Task | undefined {
  return queryClient.getQueryData<Task>(['tasks', 'detail', id]) ?? findCachedTask(queryClient, id)?.task;
}

/**
 * The space of every task that has been looked up. An optimistic update may take the task out of every cached list
 * (completing it in a list of open tasks) before the request that needs its
 * space is made: `onMutate` runs before `mutationFn`.
 */
const knownTaskSpaces = new Map<string, string>();

/** From now on requests about this task go to this space (it was moved there). */
export function rememberTaskSpace(id: string, spaceId: string) {
  knownTaskSpaces.set(id, spaceId);
}

/**
 * The space of a task, taken from its cached copy, when it is not necessarily
 * the current one (lists that span spaces show tasks of other spaces).
 * undefined means "the current space".
 */
export function spaceOfTask(queryClient: QueryClient, id: string): string | undefined {
  // The newest copy decides: a task moved to another space elsewhere (another
  // tab) is first seen in a freshly loaded list, while its detail copy is old.
  const detail = queryClient.getQueryState<Task>(['tasks', 'detail', id]);
  const listed = findCachedTask(queryClient, id);
  const newest =
    detail?.data && (!listed || detail.dataUpdatedAt >= listed.updatedAt) ? detail.data : listed?.task;
  const spaceId = newest?.space_id;
  if (spaceId) {
    knownTaskSpaces.set(id, spaceId);
  }
  return spaceId ?? knownTaskSpaces.get(id);
}
