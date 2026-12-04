'use client';

import { Hash, Inbox } from 'lucide-react';
import { Task } from '@/types';
import { AddTaskInline } from '@/components/quick-add';
import { ProjectGroup } from './group-by-project';
import { TaskItem } from './task-item';

interface ProjectSectionProps {
  group: ProjectGroup;
  onTaskClick: (task: Task) => void;
  completedStyle?: 'default' | 'green';
  /** Makes each task draggable (Today view: drag into the Ongoing lane). */
  onTaskDragStart?: (e: React.DragEvent, taskId: string) => void;
  /** Makes the section a drop target for tasks dragged out of the Ongoing lane. */
  onOngoingTaskDropped?: (taskId: string) => void;
  /** Per-project "Add task" form; omit to hide it. */
  addTask?: {
    open: boolean;
    onOpenChange: (open: boolean) => void;
    defaultDueDate?: string;
  };
}

/** A project header followed by that project's tasks and an optional "Add task". */
export function ProjectSection({
  group,
  onTaskClick,
  completedStyle = 'default',
  onTaskDragStart,
  onOngoingTaskDropped,
  addTask,
}: ProjectSectionProps) {
  return (
    <div
      onDragOver={(e) => {
        if (onOngoingTaskDropped) {
          e.preventDefault();
          e.dataTransfer.dropEffect = 'move';
        }
      }}
      onDrop={(e) => {
        if (!onOngoingTaskDropped) return;
        e.preventDefault();
        const taskId = e.dataTransfer.getData('text/plain');
        const source = e.dataTransfer.getData('application/source');
        if (taskId && source === 'ongoing') {
          onOngoingTaskDropped(taskId);
        }
      }}
    >
      <div className="flex items-center gap-1.5 mb-1 text-ui text-ink-muted">
        {group.projectId ? (
          <Hash className="h-3.5 w-3.5" />
        ) : (
          <Inbox className="h-3.5 w-3.5" />
        )}
        <span>{group.projectName}</span>
      </div>

      <div className="divide-y divide-gray-100 ml-5">
        {group.tasks.map((task) => (
          <div
            key={task.id}
            draggable={!!onTaskDragStart}
            onDragStart={(e) => onTaskDragStart?.(e, task.id)}
          >
            <TaskItem
              task={task}
              onClick={() => onTaskClick(task)}
              showProject={false}
              showDate={false}
              completedStyle={completedStyle}
            />
          </div>
        ))}
      </div>

      {addTask && (
        <AddTaskInline
          size="compact"
          className="ml-5"
          defaultProjectId={group.projectId ?? undefined}
          defaultSpaceId={group.spaceId}
          defaultDueDate={addTask.defaultDueDate}
          open={addTask.open}
          onOpenChange={addTask.onOpenChange}
        />
      )}
    </div>
  );
}
