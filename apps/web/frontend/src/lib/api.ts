import { ApiError, apiFetch, readError } from '@/lib/http';
import { getCurrentSpaceId } from '@/lib/space';
import { Status, AgentGrant, AgentGrantCreate, AgentGrantCreated, TaskComment, Section, Space, SpaceMember, SpaceRole, Task, Project, LabelWithCount, TaskBatchUpdate, TaskCreate, TaskUpdate, ProjectCreate } from '@/types';

export { ApiError };

/**
 * `space`: the space the call works on (a space id, or ALL_SPACES for a listing
 * that spans spaces). Defaults to the current space; without one the server
 * uses the personal space.
 */
async function fetchApi<T>(
  endpoint: string,
  options?: RequestInit,
  space?: string
): Promise<T> {
  const spaceId = space ?? getCurrentSpaceId();
  // A caller's own headers stay; the space is added unless the caller names one
  const headers = new Headers(options?.headers);
  if (spaceId && !headers.has('X-Space-Id')) headers.set('X-Space-Id', spaceId);
  const response = await apiFetch(endpoint, { ...options, headers });

  // The session has ended: everything on screen belongs to it, so the app leaves for the login page
  if (response.status === 401) {
    window.location.href = '/login';
    throw new ApiError('Unauthorized', 401);
  }

  if (!response.ok) {
    throw await readError(response);
  }

  if (response.status === 204) {
    return undefined as T;
  }

  return response.json();
}

/** How many tasks one `POST /tasks/batch-update` takes. */
export const BATCH_UPDATE_LIMIT = 50;

// Tasks. The optional `space` of each call names the space of the task when it is not the current one.
export const tasksApi = {
  /** `params.space` is not a filter: it is the space (or ALL_SPACES) to list from. */
  list: (params?: Record<string, string>) => {
    const { space, ...filters } = params ?? {};
    const query = Object.keys(filters).length > 0 ? '?' + new URLSearchParams(filters).toString() : '';
    return fetchApi<Task[]>(`/tasks${query}`, undefined, space);
  },
  get: (id: string, space?: string) => fetchApi<Task>(`/tasks/${id}`, undefined, space),
  /** `data.space_id` is not sent in the body: it is the space the task is created in. */
  create: ({ space_id, ...data }: TaskCreate) =>
    fetchApi<Task>('/tasks', {
      method: 'POST',
      body: JSON.stringify(data),
    }, space_id),
  /**
   * `expectedVersion`: the version of the task the edit was made from. If the
   * task has changed since, nothing is saved and the call fails with a 409
   * ApiError whose `detail.task` is the task as it is now.
   */
  update: (id: string, data: TaskUpdate, space?: string, expectedVersion?: number) =>
    fetchApi<Task>(`/tasks/${id}`, {
      method: 'PATCH',
      body: JSON.stringify(expectedVersion === undefined ? data : { ...data, expected_version: expectedVersion }),
    }, space),
  /**
   * The same change for up to BATCH_UPDATE_LIMIT tasks of one space (`space`),
   * made for all of them or, if one cannot be changed, for none.
   */
  batchUpdate: (ids: string[], data: TaskBatchUpdate, space?: string) =>
    fetchApi<Task[]>('/tasks/batch-update', {
      method: 'POST',
      body: JSON.stringify({ task_ids: ids, ...data }),
    }, space),
  delete: (id: string, space?: string) =>
    fetchApi<void>(`/tasks/${id}`, { method: 'DELETE' }, space),
  complete: (id: string, space?: string) =>
    fetchApi<Task>(`/tasks/${id}/complete`, { method: 'POST' }, space),
  uncomplete: (id: string, space?: string) =>
    fetchApi<Task>(`/tasks/${id}/uncomplete`, { method: 'POST' }, space),
  /** Put a task into a project (null: inbox) and section (null: outside sections) at `index` among the open tasks there. */
  move: (id: string, projectId: string | null, sectionId: string | null, index: number, space?: string) =>
    fetchApi<Task>(`/tasks/${id}/move`, {
      method: 'POST',
      body: JSON.stringify({ project_id: projectId, section_id: sectionId, index }),
    }, space),
  /** Move a task from `space` (its current space) to `toSpace`, into `projectId` there (null: its Inbox). */
  transfer: (id: string, toSpace: string, projectId: string | null, space?: string) =>
    fetchApi<Task>(`/tasks/${id}/transfer`, {
      method: 'POST',
      body: JSON.stringify({ space_id: toSpace, project_id: projectId }),
    }, space),
  /** `positions`: explicit positions, one per task, instead of 0..n-1 (a list that spans spaces). */
  reorder: (taskIds: string[], contextType: string, contextKey: string, space?: string, positions?: number[]) =>
    fetchApi<void>(
      `/tasks/reorder?context_type=${encodeURIComponent(contextType)}&context_key=${encodeURIComponent(contextKey)}` +
        (positions ? `&positions=${positions.join(',')}` : ''),
      {
        method: 'POST',
        body: JSON.stringify(taskIds),
      },
      space
    ),
  getPositions: (contextType: string, contextKey: string, space?: string) =>
    fetchApi<{ task_id: string; position: number }[]>(
      `/tasks/positions?context_type=${encodeURIComponent(contextType)}&context_key=${encodeURIComponent(contextKey)}`,
      undefined,
      space
    ),
  deletePosition: (id: string, contextType: string, contextKey: string, space?: string) =>
    fetchApi<void>(
      `/tasks/${id}/position?context_type=${encodeURIComponent(contextType)}&context_key=${encodeURIComponent(contextKey)}`,
      { method: 'DELETE' },
      space
    ),
};

// Comments of a task. `space` is the space of the task.
export const commentsApi = {
  list: (taskId: string, space?: string) => fetchApi<TaskComment[]>(`/tasks/${taskId}/comments`, undefined, space),
  create: (taskId: string, body: string, space?: string) =>
    fetchApi<TaskComment>(`/tasks/${taskId}/comments`, {
      method: 'POST',
      body: JSON.stringify({ body }),
    }, space),
  delete: (taskId: string, id: string, space?: string) =>
    fetchApi<void>(`/tasks/${taskId}/comments/${id}`, { method: 'DELETE' }, space),
};

// Spaces and their members (these calls do not depend on the current space)
export const spacesApi = {
  list: () => fetchApi<Space[]>('/spaces'),
  create: (name: string) =>
    fetchApi<Space>('/spaces', {
      method: 'POST',
      body: JSON.stringify({ name }),
    }),
  rename: (id: string, name: string) =>
    fetchApi<Space>(`/spaces/${id}`, {
      method: 'PATCH',
      body: JSON.stringify({ name }),
    }),
  members: (id: string) => fetchApi<SpaceMember[]>(`/spaces/${id}/members`),
  addMember: (id: string, email: string, role: SpaceRole) =>
    fetchApi<SpaceMember>(`/spaces/${id}/members`, {
      method: 'POST',
      body: JSON.stringify({ email, role }),
    }),
  setMemberRole: (id: string, userId: string, role: SpaceRole) =>
    fetchApi<SpaceMember>(`/spaces/${id}/members/${userId}`, {
      method: 'PATCH',
      body: JSON.stringify({ role }),
    }),
  setInvitedRole: (id: string, email: string, role: SpaceRole) =>
    fetchApi<SpaceMember>(`/spaces/${id}/invitations/${encodeURIComponent(email)}`, {
      method: 'PATCH',
      body: JSON.stringify({ role }),
    }),
  removeMember: (id: string, userId: string) =>
    fetchApi<void>(`/spaces/${id}/members/${userId}`, { method: 'DELETE' }),
  cancelInvitation: (id: string, email: string) =>
    fetchApi<void>(`/spaces/${id}/invitations/${encodeURIComponent(email)}`, { method: 'DELETE' }),
};

// Agent grants: tokens for LLM agents (these calls do not depend on the current space)
export const agentsApi = {
  list: () => fetchApi<AgentGrant[]>('/auth/agents'),
  create: (data: AgentGrantCreate) =>
    fetchApi<AgentGrantCreated>('/auth/agents', {
      method: 'POST',
      body: JSON.stringify(data),
    }),
  revoke: (id: string) => fetchApi<void>(`/auth/agents/${id}`, { method: 'DELETE' }),
};

// Projects
export const projectsApi = {
  list: (space?: string) => fetchApi<Project[]>('/projects', undefined, space),
  create: (data: ProjectCreate, space?: string) =>
    fetchApi<Project>('/projects', {
      method: 'POST',
      body: JSON.stringify(data),
    }, space),
  update: (id: string, data: Partial<Project>, space?: string) =>
    fetchApi<Project>(`/projects/${id}`, {
      method: 'PATCH',
      body: JSON.stringify(data),
    }, space),
  delete: (id: string, space?: string) =>
    fetchApi<void>(`/projects/${id}`, { method: 'DELETE' }, space),
  /** Put a project under `parentId` (null: top level) at `index` among its new siblings. */
  move: (id: string, parentId: string | null, index: number, space?: string) =>
    fetchApi<Project>(`/projects/${id}/move`, {
      method: 'POST',
      body: JSON.stringify({ parent_id: parentId, index }),
    }, space),
};

// Sections
export const sectionsApi = {
  list: (space?: string) => fetchApi<Section[]>('/sections', undefined, space),
  create: (data: { name: string; project_id: string }, space?: string) =>
    fetchApi<Section>('/sections', {
      method: 'POST',
      body: JSON.stringify(data),
    }, space),
  update: (id: string, data: { name?: string; collapsed?: boolean }, space?: string) =>
    fetchApi<Section>(`/sections/${id}`, {
      method: 'PATCH',
      body: JSON.stringify(data),
    }, space),
  delete: (id: string, space?: string) =>
    fetchApi<void>(`/sections/${id}`, { method: 'DELETE' }, space),
};

// Labels
export const labelsApi = {
  /** `projectId`: only the labels a task of that project can carry ('inbox': of a task outside projects). */
  list: (space?: string, projectId?: string) =>
    fetchApi<LabelWithCount[]>(projectId ? `/labels?project_id=${encodeURIComponent(projectId)}` : '/labels', undefined, space),
  /** `project_id` null: a label of the space. */
  create: (data: { name: string; color: string; project_id: string | null }, space: string) =>
    fetchApi<LabelWithCount>('/labels', { method: 'POST', body: JSON.stringify(data) }, space),
  update: (id: string, data: { name?: string; color?: string }, space: string) =>
    fetchApi<LabelWithCount>(`/labels/${id}`, { method: 'PATCH', body: JSON.stringify(data) }, space),
  delete: (id: string, space: string) => fetchApi<void>(`/labels/${id}`, { method: 'DELETE' }, space),
};

// Statuses of a space: the states an open task can be given
export const statusesApi = {
  list: (space?: string) => fetchApi<Status[]>('/statuses', undefined, space),
  create: (data: { name: string; color: string }, space: string) =>
    fetchApi<Status>('/statuses', { method: 'POST', body: JSON.stringify(data) }, space),
  update: (id: string, data: { name?: string; color?: string }, space: string) =>
    fetchApi<Status>(`/statuses/${id}`, { method: 'PATCH', body: JSON.stringify(data) }, space),
  delete: (id: string, space: string) => fetchApi<void>(`/statuses/${id}`, { method: 'DELETE' }, space),
  reorder: (statusIds: string[], space: string) =>
    fetchApi<Status[]>('/statuses/reorder', { method: 'POST', body: JSON.stringify({ status_ids: statusIds }) }, space),
};

// Search
export const searchApi = {
  search: (query: string, space?: string) =>
    fetchApi<Task[]>(`/search?q=${encodeURIComponent(query)}`, undefined, space),
};
