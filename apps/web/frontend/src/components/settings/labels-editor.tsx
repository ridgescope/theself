'use client';

import { useId, useState } from 'react';
import { Button } from '@/components/ui/button';
import { useEditLabels, useLabels } from '@/hooks/use-labels';
import { useProjects } from '@/hooks/use-projects';
import { LabelWithCount, Project } from '@/types';
import { DeleteItemDialog, EditableItemRow } from './editable-item';
import { colorInput, textInput } from './name-color-fields';

const NEW_LABEL_COLORS = ['#e11d48', '#0284c7', '#7c3aed', '#16a34a', '#ea580c', '#475569'];

/**
 * The labels of one level: of a space (`project` null), or of a project. A label of a space can be put on any of
 * its tasks; a label of a project on the tasks of that project and of its subprojects.
 *
 * The labels of this level are edited here. The ones that come from above (the space's, and for a subproject its
 * parent's) are listed without controls: they are edited where they belong.
 */
export function LabelsEditor({ spaceId, project }: { spaceId: string; project: Project | null }) {
  const { data: labels = [], isLoading, error } = useLabels(spaceId);
  const { data: projects = [] } = useProjects(spaceId);
  const { create, update, remove } = useEditLabels(spaceId);
  const [deleting, setDeleting] = useState<LabelWithCount | null>(null);
  const [name, setName] = useState('');
  const [color, setColor] = useState<string | null>(null);
  const nameId = useId();

  const ownerId = project?.id ?? null;
  const own = labels.filter((label) => label.project_id === ownerId);
  const parent = project?.parent_id ? projects.find((p) => p.id === project.parent_id) : undefined;
  // From the nearest level up: the parent project's, then the space's
  const inherited = project
    ? [
        ...(parent ? [{ from: parent.name, labels: labels.filter((label) => label.project_id === parent.id) }] : []),
        { from: 'the space', labels: labels.filter((label) => label.project_id === null) },
      ].filter((level) => level.labels.length > 0)
    : [];

  // The first of the offered colours that no label of the space has yet
  const nextColor = color ?? NEW_LABEL_COLORS.find((c) => !labels.some((label) => label.color === c)) ?? NEW_LABEL_COLORS[0];
  const canAdd = name.trim().length > 0 && !create.isPending;

  const add = () => {
    if (!canAdd) return;
    create.mutate(
      { name: name.trim(), color: nextColor, project_id: ownerId },
      {
        onSuccess: () => {
          setName('');
          setColor(null);
        },
      }
    );
  };

  if (isLoading) return <p className="text-ui text-ink-subtle">Loading...</p>;
  if (error) return <p role="alert" className="text-ui text-red-600">{error.message}</p>;

  return (
    <div>
      <h3 className="text-body font-semibold text-ink">Labels</h3>
      <p className="mb-2 mt-0.5 text-caption text-ink-subtle">
        {project
          ? 'For the tasks of this project and of its subprojects.'
          : 'For any task of this space. A project can have labels of its own, in its settings.'}
      </p>
      {own.length === 0 && <p className="mb-3 text-ui text-ink-subtle">{project ? 'This project has no labels of its own.' : 'This space has no labels.'}</p>}
      <ul className="space-y-1.5">
        {own.map((label) => (
          <EditableItemRow
            key={label.id}
            item={label}
            noun="label"
            onRecolor={(newColor) => update.mutate({ id: label.id, color: newColor })}
            onRename={(newName) => update.mutate({ id: label.id, name: newName })}
            onDelete={() => setDeleting(label)}
          />
        ))}
      </ul>

      {/* Not a form: the editor may sit inside one (the project's own, with its name) */}
      <div className="mt-3">
        <label htmlFor={nameId} className="sr-only">
          New label
        </label>
        <div className="flex items-center gap-1.5">
          <input type="color" aria-label="Colour of the new label" value={nextColor} onChange={(e) => setColor(e.target.value)} className={colorInput} />
          <input
            id={nameId}
            value={name}
            maxLength={100}
            onChange={(e) => setName(e.target.value)}
            placeholder="New label"
            onKeyDown={(e) => {
              if (e.key === 'Enter') {
                e.preventDefault();
                add();
              }
            }}
            className={textInput}
          />
          <Button type="button" variant="brand" size="compact" onClick={add} disabled={!canAdd}>
            Add
          </Button>
        </div>
      </div>

      {inherited.map((level) => (
        <div key={level.from} className="mt-4">
          <div className="mb-1 text-caption text-ink-muted">
            From {level.from} <span className="text-ink-faint">· edited there</span>
          </div>
          <ul aria-label={`Labels from ${level.from}`} className="flex flex-wrap gap-x-3 gap-y-1">
            {level.labels.map((label) => (
              <li key={label.id} className="text-ui" style={{ color: label.color }}>
                @{label.name}
              </li>
            ))}
          </ul>
        </div>
      ))}

      <DeleteItemDialog
        item={deleting}
        noun="label"
        consequence="will lose it"
        onDelete={(id) => remove.mutate(id)}
        onClose={() => setDeleting(null)}
      />
    </div>
  );
}
