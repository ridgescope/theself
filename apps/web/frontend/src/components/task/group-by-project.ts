import { orderProjects, projectPath } from '@/lib/projects';
import { Project, Space, Task } from '@/types';

export interface ProjectGroup {
  /** Unique among the groups of a list (two spaces each have an Inbox group). */
  key: string;
  /** null for an Inbox group. */
  projectId: string | null;
  /** The space of the group's tasks. */
  spaceId: string;
  /** "Parent / Child" for a subproject; prefixed with the space name for a space other than the current one. */
  projectName: string;
  tasks: Task[];
}

/** The user's spaces and the current one, for lists that show tasks of several spaces. */
export interface SpaceNames {
  spaces: Space[];
  currentId: string;
}

/**
 * Group tasks by project: Inbox first, then projects in sidebar order (every
 * top-level project followed by its subprojects). In a list that spans spaces
 * the groups go space after space, and groups of a space other than the
 * current one say which space they are from.
 * Only groups that contain tasks are returned; task order is preserved.
 */
export function groupByProject(tasks: Task[], projects: Project[], spaceNames?: SpaceNames): ProjectGroup[] {
  const projectById = new Map(projects.map((p) => [p.id, p]));
  const projectOrder = new Map(orderProjects(projects).map((p, index) => [p.id, index]));
  const spaceOrder = new Map((spaceNames?.spaces ?? []).map((space, index) => [space.id, index]));
  const groups = new Map<string, ProjectGroup>();

  const nameOf = (projectId: string | null, spaceId: string) => {
    const project = projectId === null ? null : projectById.get(projectId);
    const name = projectId === null ? 'Inbox' : project ? projectPath(project, projects) : 'Unknown Project';
    const space = spaceNames && spaceId !== spaceNames.currentId
      ? spaceNames.spaces.find((s) => s.id === spaceId)
      : undefined;
    return space ? `${space.name} · ${name}` : name;
  };

  tasks.forEach((task) => {
    const projectId = task.project_id || null;
    const key = projectId ?? `inbox:${task.space_id}`;
    const group = groups.get(key);
    if (group) {
      group.tasks.push(task);
    } else {
      groups.set(key, {
        key,
        projectId,
        spaceId: task.space_id,
        projectName: nameOf(projectId, task.space_id),
        tasks: [task],
      });
    }
  });

  const last = Number.MAX_SAFE_INTEGER;
  const rank = (group: ProjectGroup) => [
    spaceOrder.get(group.spaceId) ?? last,
    group.projectId === null ? -1 : projectOrder.get(group.projectId) ?? last,
  ];
  return Array.from(groups.values()).sort((a, b) => {
    const [spaceA, projectA] = rank(a);
    const [spaceB, projectB] = rank(b);
    return spaceA - spaceB || projectA - projectB;
  });
}
