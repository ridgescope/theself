import { Task } from '@/types';

/** URL parameter that names the task whose card is open. */
export const TASK_PARAM = 'task';

/**
 * The address of a task: the page it is listed on (its project, or the Inbox of its space) with its card open.
 * The same address the MCP server gives agents as `web_url` (`_task_url` in the backend's `mcp_server/server.py`).
 */
export function taskUrl(task: Pick<Task, 'id' | 'space_id' | 'project_id'>): string {
  const params = new URLSearchParams({ space: task.space_id });
  if (task.project_id) params.set('view', `project-${task.project_id}`);
  params.set(TASK_PARAM, task.id);
  return `${window.location.origin}/?${params}`;
}
