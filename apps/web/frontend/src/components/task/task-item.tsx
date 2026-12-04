'use client';

import { Task } from '@/types';
import { useCompleteTask, useUncompleteTask } from '@/hooks/use-tasks';
import { useTaskSelection } from '@/contexts/task-selection-context';
import { Checkbox } from '@/components/ui/checkbox';
import { SquareCheckbox } from './square-checkbox';
import { LinkifiedText } from './linkified-text';
import { cn } from '@/lib/utils';
import { Calendar, Flag, Hash, Inbox, MessageSquare } from 'lucide-react';
import { formatDueDate } from '@/lib/format';
import { SOMEDAY, daysFromToday } from '@/lib/dates';
import { useTodayKey } from '@/hooks/use-today';
import { DEFAULT_PRIORITY, priorityStyles } from '@/lib/priority';
import { StatusBadge } from './status-badge';

interface TaskItemProps {
  task: Task;
  onClick: () => void;
  showProject?: boolean;
  showDate?: boolean;
  completedStyle?: 'default' | 'green';
}

export function TaskItem({ task, onClick, showProject = true, showDate = true, completedStyle = 'default' }: TaskItemProps) {
  const completeTask = useCompleteTask();
  const uncompleteTask = useUncompleteTask();
  const { isSelected, toggle, selectedIds } = useTaskSelection();
  const selected = isSelected(task.id);
  const selectionActive = selectedIds.size > 0;

  const handleCheckboxChange = (checked: boolean) => {
    if (checked) {
      completeTask.mutate(task.id);
    } else {
      uncompleteTask.mutate(task.id);
    }
  };

  // The date chip and "overdue" are relative to today: render again when the day changes
  useTodayKey();
  const isDueDateOverdue = task.due_date && daysFromToday(task.due_date) < 0 && !task.completed;
  const priorityLevel = task.priority || DEFAULT_PRIORITY;
  // The date chip: a due date, or "Someday" for tasks scheduled without one
  const dateChip = (showDate || isDueDateOverdue) && task.due_date
    ? formatDueDate(task.due_date)
    : showDate && task.someday
      ? formatDueDate(SOMEDAY)
      : null;

  const handleTitleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault();
      onClick();
    }
  };

  return (
    // The row opens the task on click for the mouse; the title below is the keyboard path.
    // pr-5 is the gutter for the hover-only priority flag.
    <div
      className={cn(
        'group relative flex items-start gap-[6px] min-h-[43px] py-[9px] pr-5 border-b border-hairline',
        'cursor-pointer transition-colors',
        task.completed && 'opacity-50'
      )}
      onClick={onClick}
    >
      {/* Selection checkbox */}
      <SquareCheckbox
        checked={selected}
        onCheckedChange={() => toggle(task.id)}
        onClick={(e) => e.stopPropagation()}
        aria-label={`Select task: ${task.title}`}
        className={cn(
          'mt-[3px] transition-opacity',
          selectionActive
            ? 'opacity-100'
            : 'opacity-0 group-hover:opacity-100 focus-visible:opacity-100'
        )}
      />

      {/* Circular checkbox like Todoist */}
      <Checkbox
        checked={task.completed}
        onCheckedChange={handleCheckboxChange}
        aria-label={`Complete task: ${task.title}`}
        className={cn(
          'rounded-full size-[18px] border-2 shrink-0 mt-[2px] cursor-pointer',
          'data-[state=checked]:bg-gray-400 data-[state=checked]:border-gray-400',
          isDueDateOverdue ? 'border-red-500' : priorityStyles[priorityLevel].border
        )}
        onClick={(e) => e.stopPropagation()}
      />

      {/* Task content */}
      <div className="flex-1 min-w-0">
        {/* A div, not a <button>: Firefox does not start a drag of the draggable row from inside a button. */}
        <div
          role="button"
          tabIndex={0}
          onKeyDown={handleTitleKeyDown}
          className={cn(
            'text-body leading-[21px] text-ink whitespace-pre-wrap break-words',
            'rounded-[3px] outline-none focus-visible:ring-2 focus-visible:ring-ring',
            task.completed && completedStyle === 'default' && 'line-through text-gray-400',
            task.completed && completedStyle === 'green' && 'text-green-600'
          )}
        >
          <LinkifiedText text={task.title} />
        </div>

        {/* Metadata row - date, labels and comments below title */}
        {(dateChip || task.status || task.labels.length > 0 || task.comment_count > 0) && (
          <div className="flex items-center gap-2 text-caption">
            {task.status && <StatusBadge status={task.status} />}
            {dateChip && (
              <span className={cn(
                'flex items-center gap-1',
                isDueDateOverdue ? 'text-brand' : 'text-ink-muted'
              )}>
                <Calendar className="h-3 w-3" />
                {dateChip}
              </span>
            )}

            {task.comment_count > 0 && (
              <span
                className="flex items-center gap-1 text-ink-muted"
                title={`${task.comment_count} ${task.comment_count === 1 ? 'comment' : 'comments'}`}
              >
                <MessageSquare aria-hidden="true" className="h-3 w-3" />
                {task.comment_count}
              </span>
            )}

            {task.labels.length > 0 && (
              <span className="flex items-center gap-1">
                {task.labels.slice(0, 2).map((label) => (
                  <span
                    key={label.id}
                    className="text-xs"
                    style={{ color: label.color }}
                  >
                    @{label.name}
                  </span>
                ))}
                {task.labels.length > 2 && (
                  <span className="text-xs text-gray-400">+{task.labels.length - 2}</span>
                )}
              </span>
            )}
          </div>
        )}
      </div>

      {/* Project name on the right - like Todoist */}
      {showProject && (
        <span className="text-caption text-ink-subtle flex items-center gap-1 shrink-0 mt-[2px] w-[100px] justify-end">
          {task.project_name ? (
            <>
              <Hash className="h-3 w-3" />
              <span className="truncate">{task.project_name}</span>
            </>
          ) : (
            <>
              <Inbox className="h-3 w-3" />
              <span>Inbox</span>
            </>
          )}
        </span>
      )}

      {/* Priority flag, shown on hover in the gutter reserved by the row's right padding */}
      {priorityLevel < DEFAULT_PRIORITY && (
        <Flag
          aria-hidden="true"
          className={cn('absolute right-0 top-[11px] h-4 w-4 opacity-0 group-hover:opacity-60', priorityStyles[priorityLevel].text)}
        />
      )}
    </div>
  );
}
