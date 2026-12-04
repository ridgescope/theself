'use client';

import { Check, ListFilter, Minus, X } from 'lucide-react';
import { StatusBadge } from '@/components/task/status-badge';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { LabelWithCount, Status, Task } from '@/types';
import { cn } from '@/lib/utils';

/** Which tasks of a project page are shown. Nothing chosen: all of them. */
export interface TaskFilter {
  /** A status id, 'any' (every task that has a status), 'none' (those without), or null: no matter. */
  status: string | null;
  /** Labels a task must have, every one of them. */
  withLabels: string[];
  /** Labels a task must not have. */
  withoutLabels: string[];
}

export const NO_FILTER: TaskFilter = { status: null, withLabels: [], withoutLabels: [] };

export const isFiltering = (filter: TaskFilter) =>
  filter.status !== null || filter.withLabels.length > 0 || filter.withoutLabels.length > 0;

export function passes(task: Task, filter: TaskFilter): boolean {
  if (filter.status === 'any' && !task.status) return false;
  if (filter.status === 'none' && task.status) return false;
  if (filter.status && filter.status !== 'any' && filter.status !== 'none' && task.status?.id !== filter.status) return false;
  const has = new Set(task.labels.map((label) => label.id));
  return filter.withLabels.every((id) => has.has(id)) && !filter.withoutLabels.some((id) => has.has(id));
}

const optionClass = 'flex w-full items-center gap-2 rounded px-2 py-1.5 text-left text-ui text-ink hover:bg-surface-hover cursor-pointer';

interface ProjectTaskFilterProps {
  filter: TaskFilter;
  onChange: (filter: TaskFilter) => void;
  statuses: Status[];
  /** The labels the tasks on this page can carry. */
  labels: LabelWithCount[];
}

/**
 * The filter of a project page: by status, and by labels a task must or must not have. A label is clicked through
 * "with", "without" and off. Hidden when the space has neither statuses nor labels for this project.
 */
export function ProjectTaskFilter({ filter, onChange, statuses, labels }: ProjectTaskFilterProps) {
  if (statuses.length === 0 && labels.length === 0) return null;

  const active = isFiltering(filter);
  const chosen = (filter.status ? 1 : 0) + filter.withLabels.length + filter.withoutLabels.length;

  const setStatus = (status: string | null) => onChange({ ...filter, status: filter.status === status ? null : status });
  const cycleLabel = (id: string) => {
    const withLabels = filter.withLabels.filter((other) => other !== id);
    const withoutLabels = filter.withoutLabels.filter((other) => other !== id);
    if (filter.withLabels.includes(id)) onChange({ ...filter, withLabels, withoutLabels: [...withoutLabels, id] });
    else if (filter.withoutLabels.includes(id)) onChange({ ...filter, withLabels, withoutLabels });
    else onChange({ ...filter, withLabels: [...withLabels, id], withoutLabels });
  };

  const statusOption = (value: string, content: React.ReactNode) => (
    <li key={value}>
      <button type="button" role="menuitemradio" aria-checked={filter.status === value} onClick={() => setStatus(value)} className={optionClass}>
        <span className="flex h-4 w-4 shrink-0 items-center justify-center">
          {filter.status === value && <Check aria-hidden="true" className="h-4 w-4 text-brand" />}
        </span>
        {content}
      </button>
    </li>
  );

  return (
    <div className="mb-3 flex items-center gap-2">
      <Popover>
        <PopoverTrigger asChild>
          <button
            type="button"
            aria-label={active ? `Filter tasks (${chosen} chosen)` : 'Filter tasks'}
            className={cn(
              'flex h-7 items-center gap-1.5 rounded-[5px] px-2 text-ui cursor-pointer transition-colors',
              active ? 'bg-brand/10 text-brand hover:bg-brand/15' : 'text-ink-muted hover:bg-surface-hover hover:text-ink'
            )}
          >
            <ListFilter aria-hidden="true" className="h-4 w-4" />
            Filter
            {active && <span className="font-medium">· {chosen}</span>}
          </button>
        </PopoverTrigger>
        <PopoverContent align="start" className="w-64 p-1">
          <div className="max-h-[min(24rem,var(--radix-popover-content-available-height))] overflow-y-auto">
            {statuses.length > 0 && (
              <>
                <div className="px-2 pb-1 pt-1.5 text-caption text-ink-muted">Status</div>
                <ul role="menu" aria-label="Status">
                  {statuses.map((status) => statusOption(status.id, <StatusBadge status={status} />))}
                  {statusOption('any', 'Any status')}
                  {statusOption('none', 'No status')}
                </ul>
              </>
            )}
            {labels.length > 0 && (
              <>
                <div className="px-2 pb-1 pt-2 text-caption text-ink-muted">
                  Labels <span className="text-ink-faint">· click again to exclude</span>
                </div>
                <ul aria-label="Labels">
                  {labels.map((label) => {
                    const included = filter.withLabels.includes(label.id);
                    const excluded = filter.withoutLabels.includes(label.id);
                    return (
                      <li key={label.id}>
                        <button
                          type="button"
                          aria-label={`${label.name}: ${included ? 'with' : excluded ? 'without' : 'not filtered'}`}
                          onClick={() => cycleLabel(label.id)}
                          className={optionClass}
                        >
                          <span className="flex h-4 w-4 shrink-0 items-center justify-center">
                            {included && <Check aria-hidden="true" className="h-4 w-4 text-brand" />}
                            {excluded && <Minus aria-hidden="true" className="h-4 w-4 text-ink-muted" />}
                          </span>
                          <span className={cn('truncate', excluded && 'line-through opacity-60')} style={{ color: label.color }}>
                            @{label.name}
                          </span>
                          {label.project_name && <span className="ml-auto shrink-0 truncate text-caption text-ink-faint">{label.project_name}</span>}
                        </button>
                      </li>
                    );
                  })}
                </ul>
              </>
            )}
          </div>
        </PopoverContent>
      </Popover>
      {active && (
        <button
          type="button"
          onClick={() => onChange(NO_FILTER)}
          className="flex h-7 items-center gap-1 rounded-[5px] px-2 text-ui text-ink-muted hover:bg-surface-hover hover:text-ink cursor-pointer"
        >
          <X aria-hidden="true" className="h-3.5 w-3.5" />
          Clear
        </button>
      )}
    </div>
  );
}
