'use client';

import { useId, useState } from 'react';
import { useRouter } from 'next/navigation';
import { useQueryClient } from '@tanstack/react-query';
import { Building2, User, X } from 'lucide-react';
import { Dialog, DialogContent, DialogTitle } from '@/components/ui/dialog';
import { useCreateOrganization } from '@/hooks/use-spaces';
import { Space } from '@/types';
import { Button } from '@/components/ui/button';

/** Dialog that creates an organization and opens it. */
export function NewOrganizationDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-[400px] p-0 gap-0" showCloseButton={false}>
        <NewOrganizationForm onClose={() => onOpenChange(false)} />
      </DialogContent>
    </Dialog>
  );
}

/** Icon of a space: a person for the personal space, a building for an organization. */
export function SpaceIcon({ space }: { space: Space }) {
  const Icon = space.kind === 'personal' ? User : Building2;
  return <Icon aria-hidden="true" className="h-4 w-4 shrink-0 text-ink-subtle" />;
}

function DialogHeader({ title, onClose }: { title: string; onClose: () => void }) {
  return (
    <div className="flex items-center justify-between gap-2 border-b border-hairline px-4 py-3">
      <DialogTitle className="min-w-0 truncate text-[16px] font-semibold text-ink">{title}</DialogTitle>
      <button
        type="button"
        onClick={onClose}
        aria-label="Close"
        className="rounded p-1 text-ink-muted hover:bg-surface-hover cursor-pointer"
      >
        <X aria-hidden="true" className="h-5 w-5" />
      </button>
    </div>
  );
}

function NewOrganizationForm({ onClose }: { onClose: () => void }) {
  const [name, setName] = useState('');
  const nameId = useId();
  const queryClient = useQueryClient();
  const createOrganization = useCreateOrganization();
  const router = useRouter();
  const canSubmit = name.trim().length > 0 && !createOrganization.isPending;

  return (
    <>
      <DialogHeader title="New organization" onClose={onClose} />
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (!canSubmit) return;
          createOrganization.mutate(name.trim(), {
            onSuccess: (space) => {
              // The new space must be in the list before it can become the current one.
              queryClient.setQueryData<Space[]>(['spaces'], (spaces) => [...(spaces ?? []), space]);
              onClose();
              router.push(`/?view=inbox&space=${encodeURIComponent(space.id)}`);
            },
          });
        }}
      >
        <div className="p-4">
          <label htmlFor={nameId} className="mb-2 block text-body font-semibold text-ink">
            Name
          </label>
          <input
            id={nameId}
            type="text"
            value={name}
            onChange={(e) => setName(e.target.value.slice(0, 120))}
            autoFocus
            className="h-[36px] w-full rounded-[5px] border border-hairline-strong px-3 text-body text-ink focus:border-ink-subtle focus:outline-none"
          />
          <p className="mt-2 text-ui text-ink-muted">
            An organization is a separate space with its own projects and tasks. Everyone you add to it sees all of
            them. You administer it: in Settings you add people and choose who else administers it.
          </p>
        </div>
        <div className="flex items-center justify-end gap-2 border-t border-hairline px-4 py-3">
          <Button type="button" variant="subtle" size="compact" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" variant="brand" size="compact" disabled={!canSubmit}>
            {createOrganization.isPending ? 'Creating...' : 'Create'}
          </Button>
        </div>
      </form>
    </>
  );
}
