'use client';

import { Calendar, Flag, Inbox, Plus, X } from 'lucide-react';
import { DueDatePicker, PriorityPicker, ProjectPicker } from '@/components/pickers';
import { StatusBadge } from '@/components/task/status-badge';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { useSpace } from '@/contexts/space-context';
import { useLabels } from '@/hooks/use-labels';
import { useProjects } from '@/hooks/use-projects';
import { useStatuses } from '@/hooks/use-statuses';
import { useTransferTask, useUpdateTask } from '@/hooks/use-tasks';
import { useTodayKey } from '@/hooks/use-today';
import { scheduleFields, scheduleOf } from '@/lib/dates';
import { formatDueDate } from '@/lib/format';
import { DEFAULT_PRIORITY, priorityShortLabel, priorityStyles } from '@/lib/priority';
import { cn } from '@/lib/utils';
import { Task, TaskUpdate } from '@/types';
import { DurationField } from './duration-field';
import { LabelsField } from './labels-field';

/**
 * The side column of the task card: project, date, duration, status, priority
 * and labels. Each change is saved at once, whatever the texts are doing.
 */
export function TaskProperties({ task }: { task: Task }) {
  // undefined for a task of the current space
  const { otherSpace, spaces } = useSpace();
  const space = otherSpace(task.space_id);
  const spaceName = space ? spaces.find((s) => s.id === space)?.name : undefined;
  const { data: projects = [] } = useProjects(space);
  // What this task can carry: the labels of its space, of its project and of the project above
  const { data: labels = [] } = useLabels(task.space_id, task.project_id ?? 'inbox');
  // The statuses of the task's own space: each space keeps its own list
  const { data: statuses = [] } = useStatuses(task.space_id);
  const updateTask = useUpdateTask();
  const transferTask = useTransferTask();
  // The date says "Today" or "Tomorrow": render again when the day changes
  useTodayKey();

  const schedule = scheduleOf(task);
  const priority = task.priority || DEFAULT_PRIORITY;
  const selectedProject = projects.find((p) => p.id === task.project_id);
  const selectedLabelIds = task.labels.map((l) => l.id);

  const save = (data: TaskUpdate) => updateTask.mutate({ id: task.id, data });
  // A project of the task's own space is an ordinary update; one of another space moves the task there
  const changeProject = (projectId: string | null, spaceId: string) => {
    if (spaceId === task.space_id) {
      // The API takes '' for "Inbox".
      save({ project_id: projectId ?? '' });
    } else {
      transferTask.mutate({ id: task.id, spaceId, projectId });
    }
  };
  const toggleLabel = (labelId: string) => {
    save({
      label_ids: selectedLabelIds.includes(labelId)
        ? selectedLabelIds.filter((id) => id !== labelId)
        : [...selectedLabelIds, labelId],
    });
  };

  return (
    <div className="shrink-0 bg-surface-warm p-4 space-y-4 md:w-[260px]">
      {/* Project */}
      <div>
        <div className="text-caption text-ink-muted mb-1.5">Project</div>
        <ProjectPicker
          allSpaces
          onChange={changeProject}
          contentClassName="w-48"
        >
          <button className="flex items-center gap-2 text-ui text-ink hover:text-[#000000] w-full text-left cursor-pointer">
            <Inbox aria-hidden="true" className="h-4 w-4 shrink-0 text-ink-subtle" />
            <span className="min-w-0 break-words">
              {spaceName && `${spaceName} · `}
              {selectedProject?.name ?? task.project_name ?? 'Inbox'}
            </span>
          </button>
        </ProjectPicker>
      </div>

      {/* Due Date */}
      <div>
        <div className="text-caption text-ink-muted mb-1.5">Date</div>
        {/* Two sibling controls: the picker trigger and, when a date is set, "clear" */}
        <div className="group flex items-center gap-1">
          <DueDatePicker
            value={schedule}
            onChange={(value) => save(scheduleFields(value))}
            focusCalendar
          >
            <button className="flex min-w-0 flex-1 items-center justify-between text-left cursor-pointer">
              {schedule ? (
                <div className="flex items-center gap-2 text-ui text-ink">
                  <Calendar className="h-4 w-4 text-ink-subtle" />
                  <span>{formatDueDate(schedule)}</span>
                </div>
              ) : (
                <div className="flex items-center gap-2 text-ui text-ink-subtle">
                  <span>No date</span>
                </div>
              )}
              <Plus className="h-4 w-4 text-ink-subtle opacity-0 group-hover:opacity-100 transition-opacity" />
            </button>
          </DueDatePicker>
          {schedule && (
            <button
              type="button"
              aria-label="Remove date"
              title="No date"
              onClick={() => save(scheduleFields(null))}
              className="flex shrink-0 items-center rounded-[3px] text-ink-subtle hover:text-ink cursor-pointer outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
              <X aria-hidden="true" className="h-4 w-4" />
            </button>
          )}
        </div>
      </div>

      <div>
        <div className="text-caption text-ink-muted mb-1.5">Duration</div>
        <DurationField duration={task.duration || null} onChange={(minutes) => save({ duration: minutes })} />
      </div>

      {/* Status: optional, and only for an open task. Hidden in a space that keeps no statuses. */}
      {!task.completed && (statuses.length > 0 || task.status) && (
        <div>
          <div className="text-caption text-ink-muted mb-1.5">Status</div>
          {/* Like the date: the value opens the picker, the cross next to it takes the status away */}
          <div className="flex items-center gap-1">
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <button className="flex min-w-0 flex-1 items-center gap-2 text-left text-ui cursor-pointer" aria-label="Status">
                  {task.status ? <StatusBadge status={task.status} /> : <span className="text-ink-faint">No status</span>}
                </button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="start" className="w-48">
                {statuses.map((status) => (
                  <DropdownMenuItem key={status.id} onClick={() => save({ status_id: status.id })}>
                    <StatusBadge status={status} />
                  </DropdownMenuItem>
                ))}
              </DropdownMenuContent>
            </DropdownMenu>
            {task.status && (
              <button
                type="button"
                aria-label="Remove status"
                title="No status"
                onClick={() => save({ status_id: null })}
                className="flex shrink-0 items-center rounded-[3px] text-ink-subtle hover:text-ink cursor-pointer outline-none focus-visible:ring-2 focus-visible:ring-ring"
              >
                <X aria-hidden="true" className="h-4 w-4" />
              </button>
            )}
          </div>
        </div>
      )}

      {/* Priority */}
      <div>
        <div className="text-caption text-ink-muted mb-1.5">Priority</div>
        <PriorityPicker
          onChange={(p) => save({ priority: p })}
          labels="short"
          contentClassName="w-48"
        >
          <button className="flex items-center gap-2 text-ui w-full text-left cursor-pointer">
            <Flag className={cn('h-4 w-4', priorityStyles[priority].text)} />
            <span className={priorityStyles[priority].text}>{priorityShortLabel(priority)}</span>
          </button>
        </PriorityPicker>
      </div>

      <LabelsField labels={labels} selected={task.labels} onToggle={toggleLabel} />
    </div>
  );
}
