'use client';

import { FilteredTaskView } from './filtered-task-view';
import { ViewProps } from './types';

interface LabelViewProps extends ViewProps {
  labelId: string;
}

export function LabelView({ labels, onTaskClick, labelId }: LabelViewProps) {
  return (
    <FilteredTaskView
      title={labels.find(l => l.id === labelId)?.name || 'Label'}
      filter={{ label_id: labelId }}
      onTaskClick={onTaskClick}
      projectFilter
    />
  );
}
