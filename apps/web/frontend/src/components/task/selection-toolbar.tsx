'use client';

import { useEffect, useState } from 'react';
import { useTaskSelection } from '@/contexts/task-selection-context';
import { useBulkDeleteTasks, useBulkUpdateTasks, useCompleteTasks } from '@/hooks/use-tasks';
import { DueDatePicker } from '@/components/pickers';
import { scheduleFields } from '@/lib/dates';
import { ConfirmDialog } from '@/components/ui/confirm-dialog';
import { Calendar, CircleCheck, Trash2, X } from 'lucide-react';

const actionClass =
  'flex items-center gap-1.5 text-ui hover:bg-white/10 rounded px-2 py-1 transition-colors cursor-pointer';

/** Floating bar with bulk actions for the selected tasks. */
export function SelectionToolbar() {
  const { selectedIds, deselectAll } = useTaskSelection();
  const bulkUpdate = useBulkUpdateTasks();
  const bulkDelete = useBulkDeleteTasks();
  const completeTasks = useCompleteTasks();
  const [confirmingDelete, setConfirmingDelete] = useState(false);

  // Escape clears the selection.
  const hasSelection = selectedIds.size > 0;
  useEffect(() => {
    if (!hasSelection) return;
    const handleKeyDown = (e: KeyboardEvent) => {
      // A popover, menu or dialog that is open closes on this Escape instead (it marks the event handled).
      if (e.key !== 'Escape' || e.defaultPrevented) return;
      // Escape in a text field belongs to that field.
      const target = e.target as HTMLElement | null;
      if (target?.closest('input, textarea, [contenteditable="true"]')) return;
      deselectAll();
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [hasSelection, deselectAll]);

  if (!hasSelection) return null;

  const count = selectedIds.size;
  const noun = count === 1 ? 'task' : 'tasks';

  const handleDateChange = (date: string | null) => {
    bulkUpdate.mutate({ ids: Array.from(selectedIds), data: scheduleFields(date) });
    deselectAll();
  };

  const handleComplete = () => {
    completeTasks(Array.from(selectedIds));
    deselectAll();
  };

  const handleDelete = () => {
    bulkDelete.mutate(Array.from(selectedIds));
    setConfirmingDelete(false);
    deselectAll();
  };

  return (
    <>
      <div role="toolbar" aria-label="Bulk actions" className="fixed bottom-6 left-1/2 -translate-x-1/2 z-50 flex items-center gap-3 bg-ink text-white rounded-lg shadow-lg px-4 py-2.5">
        <span className="text-ui font-medium whitespace-nowrap">
          {count} {noun} selected
        </span>

        <div className="w-px h-5 bg-white/20" />

        <button type="button" onClick={handleComplete} className={actionClass}>
          <CircleCheck aria-hidden="true" className="h-4 w-4" />
          <span>Complete</span>
        </button>

        <DueDatePicker onChange={handleDateChange} align="center" side="top" alwaysOfferNoDate>
          <button type="button" className={actionClass}>
            <Calendar aria-hidden="true" className="h-4 w-4" />
            <span className="whitespace-nowrap">Change date</span>
          </button>
        </DueDatePicker>

        <button type="button" onClick={() => setConfirmingDelete(true)} className={actionClass}>
          <Trash2 aria-hidden="true" className="h-4 w-4" />
          <span>Delete</span>
        </button>

        <div className="w-px h-5 bg-white/20" />

        <button
          type="button"
          onClick={deselectAll}
          aria-label="Clear selection"
          className={actionClass}
        >
          <X aria-hidden="true" className="h-4 w-4" />
        </button>
      </div>

      <ConfirmDialog
        open={confirmingDelete}
        onOpenChange={setConfirmingDelete}
        title={`Delete ${count} ${noun}?`}
        description={`The selected ${noun} will be removed from all lists.`}
        confirmLabel="Delete"
        variant="destructive"
        onConfirm={handleDelete}
      />
    </>
  );
}
