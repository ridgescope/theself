'use client';

import { useId, useState } from 'react';
import { ChevronDown, ChevronRight, MoreHorizontal, Pencil, Trash2 } from 'lucide-react';
import { AddTaskInline } from '@/components/quick-add';
import { TaskItem } from '@/components/task';
import { ConfirmDialog } from '@/components/ui/confirm-dialog';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { useCreateSection, useDeleteSection, useUpdateSection } from '@/hooks/use-sections';
import { cn } from '@/lib/utils';
import { Project, Section, Task } from '@/types';
import { TaskDrag, TaskGroup } from './use-task-drag';
import { Button } from '@/components/ui/button';

interface ProjectTasksProps {
  project: Project;
  /** The project's tasks in project order. */
  tasks: Task[];
  /** The project's sections in order. */
  sections: Section[];
  onTaskClick: (task: Task) => void;
  /** Shared by every project block of the page, so tasks can be dragged between them. */
  drag: TaskDrag;
  /** Key of the group whose add-task form is open (one per page), and its setter. */
  activeAddTaskKey: string | null;
  onActiveAddTaskKeyChange: (key: string | null) => void;
}

/** Tasks of `tasks` per section id; tasks outside sections (or in a section that no longer exists) are under null. */
export function groupBySection(tasks: Task[], sections: Section[]): Map<string | null, Task[]> {
  const groups = new Map<string | null, Task[]>([[null, []], ...sections.map((s): [string, Task[]] => [s.id, []])]);
  tasks.forEach((task) => (groups.get(task.section_id) ?? groups.get(null)!).push(task));
  return groups;
}

/**
 * The body of a project: its tasks outside sections, then every section
 * (collapsible header, tasks, "Add task"), then "Add section". Tasks are
 * dragged to reorder them and to move them between sections.
 */
export function ProjectTasks({
  project,
  tasks,
  sections,
  onTaskClick,
  drag,
  activeAddTaskKey,
  onActiveAddTaskKeyChange,
}: ProjectTasksProps) {
  const [addingSection, setAddingSection] = useState(false);
  const [renamingId, setRenamingId] = useState<string | null>(null);
  const [deleting, setDeleting] = useState<Section | null>(null);
  const createSection = useCreateSection();
  const updateSection = useUpdateSection();
  const deleteSection = useDeleteSection();

  const tasksBySection = groupBySection(tasks, sections);

  const renderGroup = (sectionId: string | null, header?: React.ReactNode, collapsed = false) => {
    const group: TaskGroup = { projectId: project.id, sectionId };
    const groupTasks = tasksBySection.get(sectionId) ?? [];
    const addTaskKey = `${project.id}:${sectionId ?? ''}`;
    return (
      <div {...drag.getGroupProps(group, groupTasks)}>
        {header}
        {!collapsed &&
          groupTasks.map((task) => {
            const dropPosition = drag.dropPosition(task.id);
            return (
              <div
                key={task.id}
                {...drag.getTaskProps(group, groupTasks, task)}
                className={cn('relative', drag.draggedId === task.id && 'opacity-50')}
              >
                {dropPosition && (
                  // The line is on the edge where the dragged task will be inserted.
                  <div
                    aria-hidden="true"
                    className={cn(
                      'pointer-events-none absolute inset-x-0 z-10 h-0.5 bg-brand',
                      dropPosition === 'before' ? '-top-px' : '-bottom-px'
                    )}
                  />
                )}
                <TaskItem task={task} onClick={() => onTaskClick(task)} showProject={false} />
              </div>
            );
          })}
        {drag.isDropAtEnd(group) && (
          <div aria-hidden="true" className="relative h-0">
            <div className="pointer-events-none absolute inset-x-0 -top-px h-0.5 bg-brand" />
          </div>
        )}
        {!collapsed && (
          <AddTaskInline
            defaultProjectId={project.id}
            defaultSectionId={sectionId ?? undefined}
            open={activeAddTaskKey === addTaskKey}
            onOpenChange={(open) => onActiveAddTaskKeyChange(open ? addTaskKey : null)}
          />
        )}
      </div>
    );
  };

  return (
    <>
      {renderGroup(null)}

      {sections.map((section) => (
        <section key={section.id} className="mt-6">
          {renderGroup(
            section.id,
            renamingId === section.id ? (
              <SectionNameForm
                initialName={section.name}
                submitLabel="Save"
                onCancel={() => setRenamingId(null)}
                onSubmit={(name) => {
                  setRenamingId(null);
                  if (name !== section.name) {
                    updateSection.mutate({ id: section.id, data: { name } });
                  }
                }}
              />
            ) : (
              <SectionHeader
                section={section}
                openTaskCount={(tasksBySection.get(section.id) ?? []).filter((task) => !task.completed).length}
                onToggle={() => updateSection.mutate({ id: section.id, data: { collapsed: !section.collapsed } })}
                onRename={() => setRenamingId(section.id)}
                onDelete={() => setDeleting(section)}
              />
            ),
            section.collapsed
          )}
        </section>
      ))}

      {addingSection ? (
        <div className="mt-4">
          <SectionNameForm
            initialName=""
            submitLabel="Add section"
            onCancel={() => setAddingSection(false)}
            onSubmit={(name) =>
              createSection.mutate({ name, project_id: project.id }, { onSuccess: () => setAddingSection(false) })
            }
            isPending={createSection.isPending}
          />
        </div>
      ) : (
        <button
          type="button"
          onClick={() => setAddingSection(true)}
          className="mt-3 flex w-full items-center gap-3 rounded-[3px] py-1 text-ui font-semibold text-brand hover:text-brand-hover cursor-pointer outline-none focus-visible:ring-2 focus-visible:ring-ring"
        >
          <span aria-hidden="true" className="h-px flex-1 bg-hairline-strong" />
          Add section
          <span aria-hidden="true" className="h-px flex-1 bg-hairline-strong" />
        </button>
      )}

      <ConfirmDialog
        open={deleting !== null}
        onOpenChange={(open) => !open && setDeleting(null)}
        title="Delete section?"
        description={
          <>
            The <strong>{deleting?.name}</strong> section and all of its tasks will be permanently deleted.
          </>
        }
        confirmLabel="Delete"
        cancelLabel="Cancel"
        onConfirm={() => {
          if (deleting) {
            deleteSection.mutate(deleting.id, { onSuccess: () => setDeleting(null) });
          }
        }}
        variant="destructive"
      />
    </>
  );
}

interface SectionHeaderProps {
  section: Section;
  openTaskCount: number;
  onToggle: () => void;
  onRename: () => void;
  onDelete: () => void;
}

function SectionHeader({ section, openTaskCount, onToggle, onRename, onDelete }: SectionHeaderProps) {
  const Chevron = section.collapsed ? ChevronRight : ChevronDown;
  return (
    <div className="group/section flex items-center gap-1.5 border-b border-hairline-strong py-1.5">
      <button
        type="button"
        onClick={onToggle}
        aria-expanded={!section.collapsed}
        aria-label={`${section.collapsed ? 'Expand' : 'Collapse'} section ${section.name}`}
        className="flex h-5 w-5 shrink-0 items-center justify-center rounded text-ink-subtle hover:bg-surface-hover hover:text-ink cursor-pointer"
      >
        <Chevron aria-hidden="true" className="h-4 w-4" />
      </button>
      <h3 className="min-w-0 truncate text-body font-bold text-ink">{section.name}</h3>
      {openTaskCount > 0 && <span className="text-caption text-ink-faint">{openTaskCount}</span>}
      <DropdownMenu modal={false}>
        <DropdownMenuTrigger asChild>
          <button
            type="button"
            aria-label={`Actions for section ${section.name}`}
            className="ml-auto flex h-5 w-5 shrink-0 items-center justify-center rounded text-ink-subtle opacity-0 hover:bg-surface-hover hover:text-ink focus-visible:opacity-100 group-hover/section:opacity-100 data-[state=open]:opacity-100 cursor-pointer"
          >
            <MoreHorizontal aria-hidden="true" className="h-4 w-4" />
          </button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" side="bottom" sideOffset={4}>
          <DropdownMenuItem onClick={onRename}>
            <Pencil className="h-4 w-4 mr-2" />
            Rename
          </DropdownMenuItem>
          <DropdownMenuItem onClick={onDelete} className="text-red-600">
            <Trash2 className="h-4 w-4 mr-2" />
            Delete
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
    </div>
  );
}

const MAX_SECTION_NAME_LENGTH = 120;

interface SectionNameFormProps {
  initialName: string;
  submitLabel: string;
  onSubmit: (name: string) => void;
  onCancel: () => void;
  isPending?: boolean;
}

/** Inline name field used to add a section and to rename one. Escape cancels it. */
function SectionNameForm({ initialName, submitLabel, onSubmit, onCancel, isPending = false }: SectionNameFormProps) {
  const [name, setName] = useState(initialName);
  const inputId = useId();
  const canSubmit = name.trim().length > 0 && !isPending;

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        if (canSubmit) onSubmit(name.trim());
      }}
      onKeyDown={(e) => {
        if (e.key === 'Escape') {
          e.preventDefault();
          onCancel();
        }
      }}
    >
      <label htmlFor={inputId} className="sr-only">
        Section name
      </label>
      <input
        id={inputId}
        type="text"
        value={name}
        onChange={(e) => setName(e.target.value.slice(0, MAX_SECTION_NAME_LENGTH))}
        placeholder="Name this section"
        autoFocus
        className="h-[32px] w-full rounded-[5px] border border-hairline-strong px-2 text-body font-bold text-ink placeholder:font-normal placeholder:text-ink-faint focus:border-ink-subtle focus:outline-none"
      />
      <div className="mt-2 flex items-center gap-2">
        <Button type="submit" variant="brand" size="compact" disabled={!canSubmit} className="font-semibold">
          {submitLabel}
        </Button>
        <Button type="button" variant="subtle" size="compact" onClick={onCancel} className="font-semibold">
          Cancel
        </Button>
      </div>
    </form>
  );
}
