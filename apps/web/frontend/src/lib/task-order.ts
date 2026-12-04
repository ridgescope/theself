import { Task } from '@/types';

/**
 * Insert `task` into `list` (which must not contain it) as the `index`-th open
 * task of its section. Tasks of a project share one order and sections only
 * group them, so the task goes next to its new neighbours; with no neighbours
 * it goes to the end. Mirrors `POST /tasks/{id}/move`.
 */
export function placeTask(list: Task[], task: Task, index: number): Task[] {
  const group = list.filter((t) => !t.completed && (t.section_id ?? null) === (task.section_id ?? null));
  const at =
    index < group.length
      ? list.indexOf(group[index])
      : group.length > 0
        ? list.indexOf(group[group.length - 1]) + 1
        : list.length;
  return [...list.slice(0, at), task, ...list.slice(at)];
}
