'use client';

import { useState } from 'react';
import { ChevronDown, ChevronRight, Pencil } from 'lucide-react';
import { LinkifiedText } from '@/components/task/linkified-text';
import { AutosizeTextarea } from '@/components/ui/autosize-textarea';
import { useUpdateProject } from '@/hooks/use-projects';
import { useStoredFlag } from '@/hooks/use-stored-flag';
import { Project } from '@/types';
import { cn } from '@/lib/utils';
import { Button } from '@/components/ui/button';

/** localStorage: the ids of the projects whose description is folded to its first line. */
const COLLAPSED_KEY = 'theself.collapsedProjectDescriptions';
const MAX_LENGTH = 10_000;

/**
 * Optional plain-text description of a project under its title, edited in place by the user (with clickable links
 * and fold-to-one-line toggle). A project without one shows only a faint "Add description".
 */
export function ProjectDescription({ project }: { project: Project }) {
  const updateProject = useUpdateProject(project.space_id);
  const [collapsed, setCollapsed] = useStoredFlag(COLLAPSED_KEY, project.id);
  // The text being typed; null while the description is only shown
  const [draft, setDraft] = useState<string | null>(null);

  const description = project.description ?? '';

  const save = () => {
    const next = (draft ?? '').trim();
    if (next !== description) {
      updateProject.mutate({ id: project.id, data: { description: next || null } });
    }
    setDraft(null);
  };

  if (draft !== null) {
    return (
      <div className="mb-4">
        <AutosizeTextarea
          autoFocus
          aria-label="Description of the project"
          value={draft}
          maxLength={MAX_LENGTH}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Escape') {
              e.stopPropagation();
              setDraft(null);
            } else if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) {
              e.preventDefault();
              save();
            }
          }}
          className="min-h-[72px] w-full resize-none rounded-[5px] border border-hairline-strong px-3 py-2 text-ui leading-relaxed text-ink focus:border-ink-subtle focus:outline-none"
        />
        <div className="mt-2 flex items-center gap-2">
          <Button type="button" variant="brand" size="compact" onClick={save} className="h-[28px]">
            Save
          </Button>
          <button
            type="button"
            onClick={() => setDraft(null)}
            className="h-[28px] rounded-[5px] px-3 text-ui font-medium text-ink-muted transition-colors hover:bg-surface-hover cursor-pointer"
          >
            Cancel
          </button>
          <span className="text-caption text-ink-faint">⌘↵ saves · Esc cancels</span>
        </div>
      </div>
    );
  }

  if (!description) {
    return (
      <button
        type="button"
        onClick={() => setDraft('')}
        className="mb-3 block text-caption text-ink-faint transition-colors hover:text-ink-muted cursor-pointer"
      >
        Add description
      </button>
    );
  }

  return (
    <div className="group/description mb-4 flex items-start gap-1.5">
      <button
        type="button"
        onClick={() => setCollapsed(!collapsed)}
        aria-expanded={!collapsed}
        aria-label={collapsed ? 'Show the whole description' : 'Fold the description'}
        className="mt-[3px] shrink-0 rounded text-ink-subtle hover:text-ink cursor-pointer"
      >
        {collapsed ? <ChevronRight aria-hidden="true" className="h-3.5 w-3.5" /> : <ChevronDown aria-hidden="true" className="h-3.5 w-3.5" />}
      </button>
      <div
        className={cn(
          'min-w-0 flex-1 break-words text-ui leading-relaxed text-ink-muted',
          collapsed ? 'truncate' : 'whitespace-pre-wrap'
        )}
      >
        {/* Folded: the first line only */}
        <LinkifiedText text={collapsed ? description.split('\n')[0] : description} />
      </div>
      <button
        type="button"
        onClick={() => setDraft(description)}
        aria-label="Edit the description"
        title="Edit"
        className="mt-[1px] shrink-0 rounded p-0.5 text-ink-subtle opacity-40 transition-opacity hover:bg-surface-hover hover:text-ink focus-visible:opacity-100 group-hover/description:opacity-100 cursor-pointer"
      >
        <Pencil aria-hidden="true" className="h-3.5 w-3.5" />
      </button>
    </div>
  );
}
