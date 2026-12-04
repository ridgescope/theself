'use client';

import { Dialog, DialogContent, DialogTitle } from '@/components/ui/dialog';
import { AddTaskForm } from './add-task-form';

interface AddTaskModalProps {
  open: boolean;
  onClose: () => void;
  defaultProjectId?: string;
  defaultDueDate?: string;
}

/**
 * Dialog wrapper around the shared add-task form. The form is unmounted with
 * the dialog content, so it always opens with fresh defaults.
 */
export function AddTaskModal({ open, onClose, defaultProjectId, defaultDueDate }: AddTaskModalProps) {
  return (
    <Dialog open={open} onOpenChange={(isOpen) => !isOpen && onClose()}>
      <DialogContent className="sm:max-w-[550px] p-0 gap-0" showCloseButton={false}>
        <DialogTitle className="sr-only">Add new task</DialogTitle>
        <AddTaskForm
          variant="modal"
          defaultProjectId={defaultProjectId}
          defaultDueDate={defaultDueDate}
          onClose={onClose}
        />
      </DialogContent>
    </Dialog>
  );
}
