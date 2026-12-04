'use client';

import { ReactNode } from 'react';
import { Trash2 } from 'lucide-react';
import { ConfirmDialog } from '@/components/ui/confirm-dialog';
import { ColorField, NameField, iconButton } from './name-color-fields';

/** What the lists of statuses and of labels have in common. */
interface Item {
  id: string;
  name: string;
  color: string;
  /** Open tasks that have it. */
  task_count: number;
}

interface EditableItemRowProps {
  item: Item;
  /** What the item is, for the hint on its count: 'status', 'label'. */
  noun: string;
  onRecolor: (color: string) => void;
  onRename: (name: string) => void;
  onDelete: () => void;
  /** More buttons, before the delete button (statuses are reordered). */
  children?: ReactNode;
}

/** One status or label in its editor: colour, name, how many open tasks have it, and a delete button. */
export function EditableItemRow({ item, noun, onRecolor, onRename, onDelete, children }: EditableItemRowProps) {
  return (
    <li className="flex items-center gap-1.5">
      <ColorField item={item} onRecolor={onRecolor} />
      <NameField item={item} onRename={onRename} />
      {item.task_count > 0 && (
        <span className="shrink-0 text-caption text-ink-subtle" title={`Open tasks with this ${noun}`}>
          {item.task_count}
        </span>
      )}
      {children}
      <button type="button" className={iconButton} onClick={onDelete} aria-label={`Delete ${item.name}`}>
        <Trash2 aria-hidden="true" className="h-4 w-4" />
      </button>
    </li>
  );
}

interface DeleteItemDialogProps {
  /** The item to delete; null closes the dialog. */
  item: Item | null;
  noun: string;
  /** What happens to the open tasks that have it, after "N open tasks have it and": 'will lose it'. */
  consequence: string;
  onDelete: (id: string) => void;
  onClose: () => void;
}

/** Asks before a status or a label is deleted, saying how many open tasks it is taken from. */
export function DeleteItemDialog({ item, noun, consequence, onDelete, onClose }: DeleteItemDialogProps) {
  return (
    <ConfirmDialog
      open={item !== null}
      onOpenChange={(isOpen) => !isOpen && onClose()}
      title={`Delete the ${noun} “${item?.name}”?`}
      description={
        item && item.task_count > 0
          ? `${item.task_count} open ${item.task_count === 1 ? 'task has' : 'tasks have'} it and ${consequence}. Nothing else about them changes.`
          : 'No open task has it.'
      }
      confirmLabel="Delete"
      cancelLabel="Cancel"
      onConfirm={() => {
        if (item) onDelete(item.id);
        onClose();
      }}
      variant="destructive"
    />
  );
}
