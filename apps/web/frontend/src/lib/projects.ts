import { Project } from '@/types';

/** A top-level project with its subprojects. Nesting is one level deep. */
export interface ProjectNode {
  project: Project;
  children: Project[];
}

const byPosition = (a: Project, b: Project) => a.position - b.position;

/** Top-level projects in order, each with its subprojects in order. */
export function buildProjectTree(projects: Project[]): ProjectNode[] {
  const ids = new Set(projects.map((p) => p.id));
  const childrenByParent = new Map<string, Project[]>();
  const roots: Project[] = [];

  projects.forEach((project) => {
    if (project.parent_id && ids.has(project.parent_id)) {
      const siblings = childrenByParent.get(project.parent_id);
      if (siblings) {
        siblings.push(project);
      } else {
        childrenByParent.set(project.parent_id, [project]);
      }
    } else {
      roots.push(project);
    }
  });

  return roots.sort(byPosition).map((project) => ({
    project,
    children: (childrenByParent.get(project.id) ?? []).sort(byPosition),
  }));
}

/** Projects in display order: every top-level project followed by its subprojects. */
export function flattenProjectTree(tree: ProjectNode[]): Project[] {
  return tree.flatMap((node) => [node.project, ...node.children]);
}

/** Projects in display order (see `flattenProjectTree`). */
export function orderProjects(projects: Project[]): Project[] {
  return flattenProjectTree(buildProjectTree(projects));
}

/** "Parent / Child" for a subproject, the plain name for a top-level project. */
export function projectPath(project: Project, projects: Project[]): string {
  const parent = project.parent_id ? projects.find((p) => p.id === project.parent_id) : undefined;
  return parent ? `${parent.name} / ${project.name}` : project.name;
}

/**
 * The project list after moving `id` under `parentId` (null: top level) to
 * `index` among its new siblings, the moved project itself not counted.
 */
export function moveProject(
  projects: Project[],
  id: string,
  parentId: string | null,
  index: number
): Project[] {
  const moved = projects.find((p) => p.id === id);
  if (!moved) return projects;

  const siblings = projects
    .filter((p) => p.id !== id && (p.parent_id ?? null) === parentId)
    .sort(byPosition);
  siblings.splice(Math.min(index, siblings.length), 0, { ...moved, parent_id: parentId });
  const renumbered = new Map(siblings.map((p, position) => [p.id, { ...p, position }]));

  return orderProjects(projects.map((p) => renumbered.get(p.id) ?? p));
}
