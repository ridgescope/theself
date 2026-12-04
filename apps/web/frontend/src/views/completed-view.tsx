'use client';

import { useState } from 'react';
import { ChevronDown } from 'lucide-react';
import { useTasks } from '@/hooks/use-tasks';
import { ProjectGroupedTaskList } from '@/components/task';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { parseServerDate, toDateKey } from '@/lib/dates';
import { Task } from '@/types';
import { useFilterByProject } from '@/contexts/project-filter-context';
import { ViewProps } from './types';
import { TaskViewLayout } from './task-view-layout';

// Stable fallback so the project filter memo does not recompute on every render while loading.
const EMPTY_TASKS: Task[] = [];

/** Number of days back (today counts as day 1), or every completed task. */
type Range = number | 'all';

const RANGE_OPTIONS: { value: Range; label: string }[] = [
  { value: 1, label: 'Last day' },
  { value: 5, label: 'Last 5 days' },
  { value: 7, label: 'Last 7 days' },
  { value: 'all', label: 'All days' },
];

/** Local calendar day on which the task was completed. */
function getCompletedDateKey(task: Task): string | null {
  return task.completed_at ? toDateKey(parseServerDate(task.completed_at)) : null;
}

export function CompletedView({ projects, onTaskClick }: ViewProps) {
  const [range, setRange] = useState<Range>(1);

  const query = useTasks({
    completed: 'true',
    ...(range === 'all' ? {} : { completed_within_days: String(range) }),
    deleted: 'false',
  });

  const tasks = useFilterByProject(query.data ?? EMPTY_TASKS);

  const currentLabel = RANGE_OPTIONS.find(r => r.value === range)?.label ?? '';

  return (
    <TaskViewLayout title="Completed" queries={[query]} tasks={tasks} projectFilter>
      <div className="mb-4">
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <button className="inline-flex items-center gap-1 px-2 py-1 text-ui text-ink-muted hover:bg-stone-200/50 rounded cursor-pointer">
              {currentLabel}
              <ChevronDown className="h-3.5 w-3.5" />
            </button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="start">
            {RANGE_OPTIONS.map(opt => (
              <DropdownMenuItem
                key={opt.value}
                onClick={() => setRange(opt.value)}
              >
                {opt.label}
              </DropdownMenuItem>
            ))}
          </DropdownMenuContent>
        </DropdownMenu>
      </div>
      <ProjectGroupedTaskList
        tasks={tasks}
        projects={projects}
        onTaskClick={onTaskClick}
        emptyMessage="No completed tasks"
        getTaskDate={getCompletedDateKey}
        // Tasks completed before completion time was recorded have no date; only "All days" returns them.
        undatedLabel="No completion date"
        dateOrder="desc"
        collapseOverdueIntoToday={false}
        showAddTask={false}
        completedStyle="green"
      />
    </TaskViewLayout>
  );
}
