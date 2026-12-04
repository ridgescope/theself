'use client';

import { useSpace } from '@/contexts/space-context';
import { FilteredTaskView } from './filtered-task-view';
import { ViewProps } from './types';

export function InboxView({ onTaskClick }: ViewProps) {
  // The Inbox of the current space: the personal one, or an organization's (opened from its sidebar block)
  const { current } = useSpace();

  return (
    <FilteredTaskView
      title={current.kind === 'personal' ? 'Inbox' : `${current.name} · Inbox`}
      filter={{ project_id: 'inbox' }}
      onTaskClick={onTaskClick}
      showProject={false}
    />
  );
}
