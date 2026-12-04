export interface Label {
  id: string;
  name: string;
  color: string;
}

/** The status a task carries: enough to show it. */
export interface TaskStatus {
  id: string;
  name: string;
  color: string;
}

/** A status of a space, as its settings list it. */
export interface Status extends TaskStatus {
  space_id: string;
  position: number;
  /** Open tasks that have it. */
  task_count: number;
}

export interface Task {
  id: string;
  /** The space the task lives in. */
  space_id: string;
  title: string;
  description: string | null;
  due_date: string | null;
  /** Scheduled for "some day" instead of a date. Never set together with due_date. */
  someday: boolean;
  priority: number | null;
  project_id: string | null;
  /** Section of the project the task is filed under; null outside sections. */
  section_id: string | null;
  duration: number | null; // estimated duration in minutes
  completed: boolean;
  completed_at: string | null;
  deleted: boolean;
  created_at: string;
  updated_at: string;
  labels: Label[];
  /** The state of an open task, one of the statuses of its space; most tasks have none. */
  status: TaskStatus | null;
  project_name: string | null;
  section_name: string | null;
  /** Raised by every change of the task itself; an edit can name the version it was made from. */
  version: number;
  /** null for tasks from before this was recorded. */
  created_by: Actor | null;
  updated_by: Actor | null;
  comment_count: number;
}

/** A note on a task, written by a person or an agent. */
export interface TaskComment {
  id: string;
  task_id: string;
  space_id: string;
  body: string;
  author: Actor;
  created_at: string;
  updated_at: string;
  /** Its text was changed after it was written. */
  edited: boolean;
}

/** Who created or changed something: a person or an agent. */
export interface Actor {
  type: 'user' | 'agent';
  id: string | null;
  name: string | null;
}

export interface Project {
  id: string;
  /** The space the project lives in. */
  space_id: string;
  name: string;
  /** Parent project of a subproject; null for a top-level project. Nesting is one level deep. */
  parent_id: string | null;
  /** What the project is about, shown at the top of its page; plain text, or null. */
  description: string | null;
  /** Order among the projects that share the same parent. */
  position: number;
  task_count: number;
  created_at: string;
  updated_at: string;
}

/**
 * A separate set of projects and tasks, in its own database: the user's
 * personal space, or an organization shared by its members.
 */
/** Role in a space: 'owner' is an administrator of it (manages its members), 'member' is everyone else. */
export type SpaceRole = 'owner' | 'member';

export interface Space {
  id: string;
  name: string;
  kind: 'personal' | 'organization';
  /** The current user's role in the space. */
  role: SpaceRole;
}

export interface SpaceMember {
  /** null for a person added by email who has not signed in yet. */
  user_id: string | null;
  email: string;
  name: string | null;
  picture: string | null;
  role: SpaceRole;
  pending: boolean;
}

/** An agent's access to the account, with rights of its own: a token issued in Settings ('personal'), or an application connected through OAuth ('oauth'). */
export interface AgentGrant {
  id: string;
  name: string;
  kind: 'personal' | 'oauth';
  /** null: every space of the user. */
  space_id: string | null;
  space_name: string | null;
  can_write: boolean;
  can_delete: boolean;
  /** The beginning of the token, to tell which one it is. */
  token_hint: string | null;
  created_at: string;
  last_used_at: string | null;
  expires_at: string | null;
}

/** The answer to issuing a grant: the only time its token is seen. */
export interface AgentGrantCreated extends AgentGrant {
  token: string;
}

export interface AgentGrantCreate {
  name: string;
  space_id: string | null;
  can_write: boolean;
  can_delete: boolean;
}

/** A named group of tasks inside a project. */
export interface Section {
  id: string;
  space_id: string;
  name: string;
  project_id: string;
  /** Order among the sections of the project. */
  position: number;
  /** Its tasks are hidden in the project view. */
  collapsed: boolean;
}

export interface LabelWithCount extends Label {
  space_id: string;
  /** The project the label belongs to (it is for that project's tasks and its subprojects'); null: the whole space. */
  project_id: string | null;
  project_name: string | null;
  task_count: number;
  created_at: string;
  updated_at: string;
}

export interface TaskCreate {
  /** The space to create the task in when it is not the current one. Sent as the request's space, not in the body. */
  space_id?: string;
  title: string;
  description?: string;
  due_date?: string;
  someday?: boolean;
  priority?: number;
  project_id?: string;
  /** A task created in a section gets the section's project. */
  section_id?: string;
  duration?: number;
  label_ids?: string[];
}

export interface TaskUpdate {
  title?: string;
  description?: string;
  due_date?: string | null;
  someday?: boolean;
  priority?: number | null;
  project_id?: string | null;
  section_id?: string | null;
  duration?: number | null;
  label_ids?: string[];
  /** null takes the status away. */
  status_id?: string | null;
}

/**
 * The fields of one change made to several tasks at once (`POST /tasks/batch-update`):
 * those that do not depend on the task. The endpoint also takes `labels_add` and
 * `labels_remove`, which the web app has no control for.
 */
export type TaskBatchUpdate = Pick<
  TaskUpdate,
  'due_date' | 'someday' | 'priority' | 'project_id' | 'section_id' | 'status_id'
>;

export interface ProjectCreate {
  name: string;
  /** Top-level project to create a subproject under. */
  parent_id?: string;
}
