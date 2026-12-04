import { useState } from 'react';
import { Task } from '@/types';

/** A list a task can be dropped into: the tasks of a project in one section, or outside sections (null). */
export interface TaskGroup {
  projectId: string;
  sectionId: string | null;
}

export interface TaskMove {
  id: string;
  projectId: string;
  sectionId: string | null;
  /** Index among the open tasks of the destination group, the moved task not counted. */
  index: number;
}

type DropPosition = 'before' | 'after';

const groupId = (group: TaskGroup) => `${group.projectId}:${group.sectionId ?? ''}`;

/**
 * HTML5 drag-and-drop of tasks between the groups of a project view: reorder
 * inside a group, or move to another section (or project) shown on the page.
 *
 * Spread `getTaskProps` on a wrapper of each task row and `getGroupProps` on
 * the element that holds the group (its header, rows and "Add task"). A task
 * row takes the dragged task before or after it, by pointer half; anywhere
 * else in the group it goes to the end, which is also how a task gets into an
 * empty or collapsed section.
 */
export function useTaskDrag(onMove: (move: TaskMove) => void) {
  const [draggedId, setDraggedId] = useState<string | null>(null);
  const [over, setOver] = useState<{ group: string; taskId: string | null; position: DropPosition } | null>(null);

  const reset = () => {
    setDraggedId(null);
    setOver(null);
  };

  const pointerPosition = (e: React.DragEvent): DropPosition => {
    const rect = e.currentTarget.getBoundingClientRect();
    return e.clientY < rect.top + rect.height / 2 ? 'before' : 'after';
  };

  /** `tasks`: the group's tasks as listed; `target`: the row dropped on, or null for the end of the group. */
  const drop = (group: TaskGroup, tasks: Task[], target: { taskId: string; position: DropPosition } | null) => {
    if (!draggedId || target?.taskId === draggedId) return;
    const rest = tasks.filter((task) => task.id !== draggedId);
    const slot = target
      ? rest.findIndex((task) => task.id === target.taskId) + (target.position === 'after' ? 1 : 0)
      : rest.length;
    // Already there: the dragged task sits at this slot of this group.
    if (tasks.findIndex((task) => task.id === draggedId) === slot) return;

    onMove({
      id: draggedId,
      projectId: group.projectId,
      sectionId: group.sectionId,
      index: rest.slice(0, slot).filter((task) => !task.completed).length,
    });
  };

  const getTaskProps = (group: TaskGroup, tasks: Task[], task: Task) => ({
    draggable: true,
    onDragStart: (e: React.DragEvent) => {
      setDraggedId(task.id);
      e.dataTransfer.effectAllowed = 'move';
      e.dataTransfer.setData('text/plain', task.id);
    },
    onDragOver: (e: React.DragEvent) => {
      if (!draggedId) return;
      e.preventDefault();
      // The row decides; the group around it must not turn this into "end of the group".
      e.stopPropagation();
      e.dataTransfer.dropEffect = 'move';
      const position = pointerPosition(e);
      setOver((prev) =>
        prev?.taskId === task.id && prev.position === position
          ? prev
          : { group: groupId(group), taskId: task.id, position }
      );
    },
    onDrop: (e: React.DragEvent) => {
      if (!draggedId) return;
      e.preventDefault();
      e.stopPropagation();
      drop(group, tasks, { taskId: task.id, position: pointerPosition(e) });
      reset();
    },
    // Fires on the source element however the drag ends, including a cancelled one.
    onDragEnd: reset,
  });

  const getGroupProps = (group: TaskGroup, tasks: Task[]) => ({
    onDragOver: (e: React.DragEvent) => {
      if (!draggedId) return;
      e.preventDefault();
      e.dataTransfer.dropEffect = 'move';
      const id = groupId(group);
      setOver((prev) => (prev?.group === id && prev.taskId === null ? prev : { group: id, taskId: null, position: 'after' }));
    },
    onDragLeave: (e: React.DragEvent) => {
      // dragleave also fires when moving onto a child element; ignore those.
      if (!e.currentTarget.contains(e.relatedTarget as Node | null)) {
        setOver(null);
      }
    },
    onDrop: (e: React.DragEvent) => {
      if (!draggedId) return;
      e.preventDefault();
      drop(group, tasks, null);
      reset();
    },
  });

  /** Edge of task `taskId` where the dragged task would land, or null. */
  const dropPosition = (taskId: string): DropPosition | null =>
    draggedId !== null && draggedId !== taskId && over?.taskId === taskId ? over.position : null;

  /** True while the dragged task would land at the end of `group`. */
  const isDropAtEnd = (group: TaskGroup) =>
    draggedId !== null && over?.taskId === null && over.group === groupId(group);

  return { draggedId, getTaskProps, getGroupProps, dropPosition, isDropAtEnd };
}

export type TaskDrag = ReturnType<typeof useTaskDrag>;
