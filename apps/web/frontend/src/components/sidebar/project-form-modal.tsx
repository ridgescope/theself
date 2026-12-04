'use client';

import { useId, useState } from 'react';
import { useCreateProject, useUpdateProject } from '@/hooks/use-projects';
import { Project } from '@/types';
import { Dialog, DialogContent, DialogTitle } from '@/components/ui/dialog';
import { X } from 'lucide-react';
import { useSpace } from '@/contexts/space-context';
import { LabelsEditor } from '@/components/settings/labels-editor';
import { Button } from '@/components/ui/button';

interface ProjectFormModalProps {
  open: boolean;
  onClose: () => void;
  /** Project to rename; omit (or null) to create a new project. */
  project?: Project | null;
  /** When creating: the top-level project the new one becomes a subproject of. */
  parent?: Project | null;
  /** The space of the project (and where a new one is created); the current space when omitted. */
  spaceId?: string;
}

const MAX_NAME_LENGTH = 120;

/** Add-project / edit-project dialog. */
export function ProjectFormModal({ open, onClose, project = null, parent = null, spaceId }: ProjectFormModalProps) {
  return (
    <Dialog open={open} onOpenChange={(isOpen) => !isOpen && onClose()}>
      <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-[440px] p-0 gap-0" showCloseButton={false}>
        {/* Keyed so the name field starts from the right project; it also remounts on every open. */}
        <ProjectForm
          key={project?.id ?? `new-${parent?.id ?? 'top'}`}
          project={project}
          parent={parent}
          spaceId={spaceId}
          onClose={onClose}
        />
      </DialogContent>
    </Dialog>
  );
}

function ProjectForm({
  project,
  parent,
  spaceId,
  onClose,
}: {
  project: Project | null;
  parent: Project | null;
  spaceId?: string;
  onClose: () => void;
}) {
  const [name, setName] = useState(project?.name ?? '');
  const nameId = useId();
  const createProject = useCreateProject(spaceId);
  const updateProject = useUpdateProject(spaceId);

  const isEdit = project !== null;
  const { current } = useSpace();
  const isPending = isEdit ? updateProject.isPending : createProject.isPending;
  const canSubmit = name.trim().length > 0 && !isPending;

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!canSubmit) return;

    const data = { name: name.trim() };
    if (project) {
      updateProject.mutate({ id: project.id, data }, { onSuccess: onClose });
    } else {
      createProject.mutate(parent ? { ...data, parent_id: parent.id } : data, { onSuccess: onClose });
    }
  };

  return (
    <>
      {/* Header */}
      <div className="flex items-center justify-between px-4 py-3 border-b border-hairline">
        <div className="flex min-w-0 items-center gap-2">
          <DialogTitle className="truncate text-[16px] font-semibold text-ink">
            {isEdit ? 'Edit project' : parent ? `Add subproject to ${parent.name}` : 'Add project'}
          </DialogTitle>
        </div>
        <button
          type="button"
          onClick={onClose}
          aria-label="Close"
          className="p-1 rounded hover:bg-surface-hover text-ink-muted cursor-pointer"
        >
          <X aria-hidden="true" className="h-5 w-5" />
        </button>
      </div>

      <form onSubmit={handleSubmit}>
        {/* Name input */}
        <div className="p-4">
          <label htmlFor={nameId} className="block text-body font-semibold text-ink mb-2">
            Name
          </label>
          <div className="relative">
            <input
              id={nameId}
              type="text"
              value={name}
              onChange={(e) => setName(e.target.value.slice(0, MAX_NAME_LENGTH))}
              className="w-full h-[36px] px-3 border border-hairline-strong rounded-[5px] text-body text-ink focus:outline-none focus:border-ink-subtle"
              autoFocus
            />
            <span className="absolute right-3 top-1/2 -translate-y-1/2 text-caption text-ink-faint">
              {name.length}/{MAX_NAME_LENGTH}
            </span>
          </div>
        </div>

        {/* The labels of an existing project. They are saved as they are edited, not with "Save". */}
        {project && (
          <div className="border-t border-hairline p-4">
            <LabelsEditor spaceId={spaceId ?? current.id} project={project} />
          </div>
        )}

        {/* Footer */}
        <div className="flex items-center justify-end gap-2 px-4 py-3 border-t border-hairline">
          <Button type="button" variant="subtle" size="compact" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" variant="brand" size="compact" disabled={!canSubmit}>
            {isEdit
              ? (isPending ? 'Saving...' : 'Save')
              : (isPending ? 'Adding...' : 'Add')}
          </Button>
        </div>
      </form>
    </>
  );
}
