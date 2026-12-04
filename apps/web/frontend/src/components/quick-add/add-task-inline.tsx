'use client';

import { useState } from 'react';
import { Plus } from 'lucide-react';
import { cn } from '@/lib/utils';
import { AddTaskForm } from './add-task-form';

interface AddTaskInlineProps {
  defaultProjectId?: string;
  /** Section of `defaultProjectId` to create tasks in. */
  defaultSectionId?: string;
  /** Space to create tasks in (a list that spans spaces); defaults to the current space. */
  defaultSpaceId?: string;
  defaultDueDate?: string;
  /**
   * Controlled open state, for lists where only one form may be open at a
   * time. Leave both undefined to let the component manage it.
   */
  open?: boolean;
  onOpenChange?: (open: boolean) => void;
  /** 'compact' is the tighter variant used under a project section. */
  size?: 'default' | 'compact';
  /** Extra classes (indentation) applied to both the button and the form. */
  className?: string;
}

/** "+ Add task" button that expands into the inline add-task form. */
export function AddTaskInline({
  defaultProjectId,
  defaultSectionId,
  defaultSpaceId,
  defaultDueDate,
  open: controlledOpen,
  onOpenChange,
  size = 'default',
  className,
}: AddTaskInlineProps) {
  const [uncontrolledOpen, setUncontrolledOpen] = useState(false);
  const open = controlledOpen ?? uncontrolledOpen;
  const setOpen = onOpenChange ?? setUncontrolledOpen;
  const compact = size === 'compact';

  if (open) {
    return (
      <div className={cn(compact ? 'mt-1' : 'mt-2', className)}>
        <AddTaskForm
          variant="inline"
          defaultProjectId={defaultProjectId}
          defaultSectionId={defaultSectionId}
          defaultSpaceId={defaultSpaceId}
          defaultDueDate={defaultDueDate}
          onClose={() => setOpen(false)}
        />
      </div>
    );
  }

  return (
    <button
      type="button"
      className={cn(
        'flex items-center gap-2 text-ink-subtle hover:text-brand transition-colors cursor-pointer',
        compact ? 'mt-1 py-1' : 'mt-2 py-2',
        className
      )}
      onClick={() => setOpen(true)}
    >
      <Plus aria-hidden="true" className="h-4 w-4" />
      <span className="text-body">Add task</span>
    </button>
  );
}
