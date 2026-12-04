'use client';

import { FilteredTaskView } from './filtered-task-view';
import { ViewProps } from './types';

export function OverdueView({ onTaskClick }: ViewProps) {
  return (
    <FilteredTaskView
      title="Overdue"
      filter={{ overdue: 'true' }}
      onTaskClick={onTaskClick}
      emptyMessage="No overdue tasks"
      projectFilter
      allSpaces
    />
  );
}
