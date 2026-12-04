'use client';

import { useEffect, useState } from 'react';
import { Task } from '@/types';
import { TaskItem } from './task-item';
import { SpacePosition, useReorderTasks } from '@/hooks/use-tasks';
import { useDragReorder } from '@/hooks/use-drag-reorder';
import { Play } from 'lucide-react';
import { cn } from '@/lib/utils';

interface OngoingSectionProps {
  tasks: Task[];
  /** The lane in order. Its tasks may be of several spaces; each space stores the positions of its own. */
  ongoing: SpacePosition[];
  onTaskClick: (task: Task) => void;
}

/**
 * The Today view's "Ongoing" lane: an explicitly ordered work queue.
 * Rows can be reordered by dragging, tasks dragged in from a project section
 * are appended, and rows dragged out onto a project section are removed by
 * the parent (see `onOngoingTaskDropped` on the project list).
 */
export function OngoingSection({ tasks, ongoing, onTaskClick }: OngoingSectionProps) {
  const ongoingTaskIds = ongoing.map((position) => position.task_id);
  // True while a task from outside the lane is being dragged over it.
  const [isDragOver, setIsDragOver] = useState(false);
  const reorderTasks = useReorderTasks();

  // Every space gets its own tasks with their index in the whole lane, so the
  // order across spaces is the same after a reload.
  const saveOrder = (taskIds: string[]) => {
    const bySpace = new Map<string, { taskIds: string[]; positions: number[] }>();
    taskIds.forEach((id, index) => {
      // The task itself knows best: its position row may be a stale copy from the space it was moved out of
      const spaceId =
        tasks.find((task) => task.id === id)?.space_id ?? ongoing.find((position) => position.task_id === id)?.space_id;
      if (!spaceId) return;
      const entry = bySpace.get(spaceId) ?? { taskIds: [], positions: [] };
      entry.taskIds.push(id);
      entry.positions.push(index);
      bySpace.set(spaceId, entry);
    });
    bySpace.forEach((entry, space) =>
      reorderTasks.mutate({ ...entry, contextType: 'ongoing', contextKey: 'ongoing', space })
    );
  };

  // Reorder over the full id list: it may contain tasks that are not shown today.
  const drag = useDragReorder({
    ids: ongoingTaskIds,
    onReorder: saveOrder,
    dragData: { 'application/source': 'ongoing' },
  });

  // A drag cancelled or dropped elsewhere never fires dragleave here: clear the highlight.
  useEffect(() => {
    const clear = () => setIsDragOver(false);
    window.addEventListener('dragend', clear);
    window.addEventListener('drop', clear);
    return () => {
      window.removeEventListener('dragend', clear);
      window.removeEventListener('drop', clear);
    };
  }, []);

  // Sort tasks by their position in ongoingTaskIds
  const sortedTasks = ongoingTaskIds
    .map(id => tasks.find(t => t.id === id))
    .filter((t): t is Task => t !== undefined);

  const handleDragOver = (e: React.DragEvent) => {
    e.preventDefault();
    e.dataTransfer.dropEffect = 'move';
    setIsDragOver(true);
  };

  const handleDragLeave = (e: React.DragEvent) => {
    if (!e.currentTarget.contains(e.relatedTarget as Node)) {
      setIsDragOver(false);
    }
  };

  const handleDrop = (e: React.DragEvent) => {
    e.preventDefault();
    setIsDragOver(false);

    // Reordering within the lane is handled per row by useDragReorder; here we
    // only accept tasks dragged in from a project section.
    const taskId = e.dataTransfer.getData('text/plain');
    const source = e.dataTransfer.getData('application/source');
    if (!taskId || source !== 'project') return;

    if (!ongoingTaskIds.includes(taskId)) {
      saveOrder([...ongoingTaskIds, taskId]);
    }
  };

  return (
    <div
      className="mb-4"
      onDragOver={handleDragOver}
      onDragLeave={handleDragLeave}
      onDrop={handleDrop}
    >
      <div className="flex items-center gap-1.5 mb-1 text-ui font-semibold text-gray-700">
        <Play className="h-3.5 w-3.5" />
        <span>Ongoing</span>
        {sortedTasks.length > 0 && (
          <span className="text-gray-400 font-normal">{sortedTasks.length}</span>
        )}
      </div>

      {sortedTasks.length === 0 ? (
        <div className={cn(
          'text-ui text-gray-400 py-3 text-center ml-5',
          isDragOver && 'border-t-2 border-brand'
        )}>
          Drag tasks here to set your work order
        </div>
      ) : (
        <div className="ml-5">
          {sortedTasks.map((task) => {
            const dropPosition = drag.dropPosition(task.id);
            return (
              <div
                key={task.id}
                {...drag.getItemProps(task.id)}
                className={cn(
                  drag.draggedId === task.id && 'opacity-50',
                  // The line is drawn on the edge where the dragged row will be inserted.
                  dropPosition && 'border-brand',
                  dropPosition === 'before' && 'border-t-2',
                  dropPosition === 'after' && 'border-b-2'
                )}
              >
                <TaskItem
                  task={task}
                  onClick={() => onTaskClick(task)}
                  showProject={true}
                  showDate={false}
                />
              </div>
            );
          })}
          {/* Drop indicator at the bottom for external drags */}
          {isDragOver && !drag.draggedId && (
            <div className="border-t-2 border-brand" />
          )}
        </div>
      )}
    </div>
  );
}
