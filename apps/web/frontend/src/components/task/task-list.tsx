'use client';

import { Task } from '@/types';
import { EmptyState } from './empty-state';
import { TaskItem } from './task-item';

interface TaskListProps {
  tasks: Task[];
  onTaskClick: (task: Task) => void;
  showProject?: boolean;
  emptyMessage?: string;
}

export function TaskList({ tasks, onTaskClick, showProject = true, emptyMessage = 'No tasks' }: TaskListProps) {
  if (tasks.length === 0) {
    return <EmptyState message={emptyMessage} />;
  }

  return (
    <div className="divide-y divide-gray-100">
      {tasks.map((task) => (
        <TaskItem
          key={task.id}
          task={task}
          onClick={() => onTaskClick(task)}
          showProject={showProject}
        />
      ))}
    </div>
  );
}
