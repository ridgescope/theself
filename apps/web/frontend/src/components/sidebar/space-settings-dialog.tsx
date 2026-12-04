'use client';

import { useId, useState } from 'react';
import { ArrowDown, ArrowUp } from 'lucide-react';
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { StatusBadge } from '@/components/task/status-badge';
import { useEditStatuses, useStatuses } from '@/hooks/use-statuses';
import { useRenameSpace } from '@/hooks/use-spaces';
import { Space, Status } from '@/types';
import { LabelsEditor } from '@/components/settings/labels-editor';
import { DeleteItemDialog, EditableItemRow } from '@/components/settings/editable-item';
import { colorInput, iconButton, textInput } from '@/components/settings/name-color-fields';
import { Button } from '@/components/ui/button';

/** Colours offered for a new status: the ones the first statuses of a space use, and two more. */
const NEW_STATUS_COLORS = ['#2563eb', '#d97706', '#0d9488', '#dc2626', '#7c3aed', '#64748b'];

/**
 * Settings of one space, opened from the "…" menu of the space in the sidebar: the name of an organization (its
 * administrators only), its statuses (the states an open task can be given) and its labels. Every member of the
 * space can edit the statuses and labels, as they can its projects.
 */
export function SpaceSettingsDialog({ space, open, onClose }: { space: Space; open: boolean; onClose: () => void }) {
  return (
    <Dialog open={open} onOpenChange={(isOpen) => !isOpen && onClose()}>
      <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-[520px]">
        <DialogHeader>
          <DialogTitle>Settings of {space.name}</DialogTitle>
          <DialogDescription>
            {space.kind === 'organization' && space.role === 'owner'
              ? 'The name of the organization, and the statuses and the labels the tasks of this space can be given.'
              : 'The statuses and the labels the tasks of this space can be given.'}
          </DialogDescription>
        </DialogHeader>
        {/* Mounted with the dialog, so nothing is fetched for a space whose settings were never opened */}
        {open && (
          <div className="space-y-6">
            {space.kind === 'organization' && space.role === 'owner' && <SpaceName space={space} />}
            <Statuses spaceId={space.id} />
            <LabelsEditor spaceId={space.id} project={null} />
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}

/**
 * The name of an organization. Saved only by "Save" (or Enter in the field); Escape or closing the dialog drops the
 * edit. A refused name (another space of yours has it) stays in the field to be corrected; the toast says why.
 */
function SpaceName({ space }: { space: Space }) {
  const rename = useRenameSpace(space.id);
  const [draft, setDraft] = useState<string | null>(null);
  const nameId = useId();

  const next = (draft ?? space.name).trim();
  const canSave = next.length > 0 && next !== space.name && !rename.isPending;

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        if (canSave) rename.mutate(next, { onSuccess: () => setDraft(null) });
      }}
    >
      <label htmlFor={nameId} className="text-body font-semibold text-ink">
        Name
      </label>
      <p className="mb-2 mt-0.5 text-caption text-ink-subtle">
        Agents find the space by its name too: instructions that name it need the new one.
      </p>
      <div className="flex items-center gap-1.5">
        <input
          id={nameId}
          value={draft ?? space.name}
          maxLength={120}
          disabled={rename.isPending}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Escape' && draft !== null) {
              // Put the name back without closing the dialog
              setDraft(null);
              e.stopPropagation();
            }
          }}
          className={textInput}
        />
        <Button type="submit" variant="brand" size="compact" disabled={!canSave}>
          {rename.isPending ? 'Saving...' : 'Save'}
        </Button>
      </div>
    </form>
  );
}

function Statuses({ spaceId }: { spaceId: string }) {
  const { data: statuses = [], isLoading, error } = useStatuses(spaceId);
  const { create, update, remove, reorder } = useEditStatuses(spaceId);
  const [deleting, setDeleting] = useState<Status | null>(null);
  const [name, setName] = useState('');
  const [color, setColor] = useState<string | null>(null);
  const nameId = useId();

  // The first of the offered colours that no status has yet
  const nextColor = color ?? NEW_STATUS_COLORS.find((c) => !statuses.some((s) => s.color === c)) ?? NEW_STATUS_COLORS[0];
  const canAdd = name.trim().length > 0 && !create.isPending;

  const move = (index: number, by: -1 | 1) => {
    const ids = statuses.map((status) => status.id);
    [ids[index], ids[index + by]] = [ids[index + by], ids[index]];
    reorder.mutate(ids);
  };

  if (isLoading) return <p className="text-ui text-ink-subtle">Loading...</p>;
  if (error) return <p role="alert" className="text-ui text-red-600">{error.message}</p>;

  return (
    <div>
      <h3 className="text-body font-semibold text-ink">Statuses</h3>
      <p className="mb-2 mt-0.5 text-caption text-ink-subtle">
        The states an open task can be in. A task has at most one, and loses it when it is completed.
      </p>
      {statuses.length === 0 && <p className="mb-3 text-ui text-ink-subtle">This space has no statuses.</p>}
      <ul className="space-y-1.5">
        {statuses.map((status, index) => (
          <EditableItemRow
            key={status.id}
            item={status}
            noun="status"
            onRecolor={(newColor) => update.mutate({ id: status.id, color: newColor })}
            onRename={(newName) => update.mutate({ id: status.id, name: newName })}
            onDelete={() => setDeleting(status)}
          >
            <button type="button" className={iconButton} disabled={index === 0} onClick={() => move(index, -1)} aria-label={`Move ${status.name} up`}>
              <ArrowUp aria-hidden="true" className="h-4 w-4" />
            </button>
            <button
              type="button"
              className={iconButton}
              disabled={index === statuses.length - 1}
              onClick={() => move(index, 1)}
              aria-label={`Move ${status.name} down`}
            >
              <ArrowDown aria-hidden="true" className="h-4 w-4" />
            </button>
          </EditableItemRow>
        ))}
      </ul>

      <form
        className="mt-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (!canAdd) return;
          create.mutate(
            { name: name.trim(), color: nextColor },
            {
              onSuccess: () => {
                setName('');
                setColor(null);
              },
            }
          );
        }}
      >
        <label htmlFor={nameId} className="mb-1.5 block text-ui font-medium text-ink">
          New status
        </label>
        <div className="flex items-center gap-1.5">
          <input type="color" aria-label="Colour of the new status" value={nextColor} onChange={(e) => setColor(e.target.value)} className={colorInput} />
          <input
            id={nameId}
            value={name}
            maxLength={100}
            onChange={(e) => setName(e.target.value)}
            placeholder="Name, e.g. On hold"
            className={textInput}
          />
          <Button type="submit" variant="brand" size="compact" disabled={!canAdd}>
            Add
          </Button>
        </div>
        {name.trim() && (
          <div className="mt-2 text-caption text-ink-subtle">
            Looks like <StatusBadge status={{ id: 'new', name: name.trim(), color: nextColor }} className="ml-1" />
          </div>
        )}
      </form>

      <DeleteItemDialog
        item={deleting}
        noun="status"
        consequence="will be left without a status"
        onDelete={(id) => remove.mutate(id)}
        onClose={() => setDeleting(null)}
      />
    </div>
  );
}
