'use client';

import { useEffect, useRef } from 'react';
import { Calendar, ChevronDown, Flag, Inbox, X } from 'lucide-react';
import { useSpace } from '@/contexts/space-context';
import { useProjects } from '@/hooks/use-projects';
import { useTodayKey } from '@/hooks/use-today';
import { ALL_SPACES } from '@/lib/space';
import { DueDatePicker, PriorityPicker, ProjectPicker } from '@/components/pickers';
import { formatDueDate } from '@/lib/format';
import { priorityShortLabel, priorityStyles } from '@/lib/priority';
import { cn } from '@/lib/utils';
import { useAddTaskForm } from './use-add-task-form';
import { Button } from '@/components/ui/button';

interface AddTaskFormProps {
  /**
   * 'inline': bordered card embedded in a list; stays open after submit and
   * keeps date/priority/project for rapid entry; Escape cancels it, and so does
   * a click elsewhere on the page while no text has been typed.
   * 'modal': borderless body for a Dialog; resets and closes after submit.
   */
  variant: 'inline' | 'modal';
  defaultProjectId?: string;
  /** Section of `defaultProjectId` to create the task in. */
  defaultSectionId?: string;
  /** Space of `defaultProjectId` (or of the Inbox the task goes to). Defaults to the current space. */
  defaultSpaceId?: string;
  defaultDueDate?: string;
  onClose: () => void;
}

/** The two variants share structure and behaviour and differ only in these classes. */
const styles = {
  inline: {
    form: 'border border-[#b8b8b8] rounded-[10px] bg-white',
    fields: 'p-2 pb-0',
    title: 'text-body font-semibold mb-1',
    description: 'text-ink',
    chips: 'gap-1 px-2 py-2',
    chip: 'gap-1 px-1.5 font-semibold text-ink-muted hover:bg-surface-hover',
    chipIdle: '',
    dateChipActive: 'text-green-600',
    footer: 'px-2 py-2 border-[#f0f0f0]',
    project: 'gap-1 font-semibold',
    button: 'font-semibold',
  },
  modal: {
    form: '',
    fields: 'p-4 pb-2',
    title: 'text-[16px] font-medium mb-2',
    description: 'text-ink-subtle',
    chips: 'gap-1.5 px-4 py-2',
    chip: 'gap-1.5 px-2 border',
    chipIdle: 'border-hairline-strong text-ink-muted hover:bg-surface-hover',
    dateChipActive: 'border-green-200 bg-green-50 text-green-700',
    footer: 'px-4 py-3 border-hairline',
    project: 'gap-1.5',
    button: 'font-medium',
  },
};

export function AddTaskForm({
  variant,
  defaultProjectId,
  defaultSectionId,
  defaultSpaceId,
  defaultDueDate,
  onClose,
}: AddTaskFormProps) {
  const { spaces, otherSpace } = useSpace();
  const isModal = variant === 'modal';
  const s = styles[variant];

  const form = useAddTaskForm({
    defaultProjectId,
    defaultSectionId,
    // undefined for the current space
    defaultSpaceId: otherSpace(defaultSpaceId),
    defaultDueDate,
    keepFieldsAfterSubmit: !isModal,
    onSubmitted: isModal ? onClose : undefined,
  });
  // The task can go to any space of the user, so the picker and the name on its trigger cover all of them
  const { data: projects = [] } = useProjects(spaces.length > 1 ? ALL_SPACES : undefined);

  const selectedProject = projects.find((p) => p.id === form.projectId);
  // Said on the trigger when the task goes to a space other than the current one
  const otherSpaceName = form.spaceId ? spaces.find((s) => s.id === form.spaceId)?.name : undefined;
  // The date chip says "Today" or "Tomorrow": render again when the day changes
  useTodayKey();
  const priorityStyle = form.priority ? priorityStyles[form.priority] : undefined;

  // An inline form with no text closes when the user clicks elsewhere on the page.
  //
  // Where the click is decided on `pointerdown`, and acted on at `click`:
  // - a menu opened from the form (the project picker) blocks pointer events on the
  //   page while it is open, so the `click` that follows the press on its trigger
  //   is reported on the document root, not on the trigger;
  // - closing the form shifts the page, and doing that before the click lands
  //   would make the click miss what was pressed.
  const formRef = useRef<HTMLFormElement>(null);
  const isEmpty = form.title.trim() === '' && form.description.trim() === '';
  useEffect(() => {
    if (isModal || !isEmpty) return;
    // null until a press is seen: the click that opened the form must not close it.
    let pressedOutside: boolean | null = null;
    const handlePointerDown = (e: PointerEvent) => {
      pressedOutside = !e.composedPath().some(
        (node) =>
          node === formRef.current ||
          // Pickers opened from the form render outside it, in a portal.
          (node instanceof Element &&
            node.matches('[data-radix-popper-content-wrapper], [role="dialog"], [role="menu"]'))
      );
    };
    const handleClick = () => {
      if (pressedOutside) onClose();
      pressedOutside = null;
    };
    document.addEventListener('pointerdown', handlePointerDown, true);
    document.addEventListener('click', handleClick);
    return () => {
      document.removeEventListener('pointerdown', handlePointerDown, true);
      document.removeEventListener('click', handleClick);
    };
  }, [isModal, isEmpty, onClose]);

  const handleKeyDown = (e: React.KeyboardEvent<HTMLFormElement>) => {
    // Escape cancels the inline form, discarding what was typed. In the modal the Dialog
    // handles it. An open picker closes on that Escape instead (it marks the event handled).
    if (!isModal && e.key === 'Escape' && !e.defaultPrevented) {
      e.preventDefault();
      onClose();
    }
  };

  return (
    <form
      ref={formRef}
      onSubmit={(e) => {
        e.preventDefault();
        form.submit();
      }}
      onKeyDown={handleKeyDown}
      className={s.form}
    >
      {/* Task name and description */}
      <div className={s.fields}>
        <input
          type="text"
          placeholder="Task name"
          aria-label="Task name"
          value={form.title}
          onChange={(e) => form.setTitle(e.target.value)}
          className={cn('w-full border-0 p-0 text-ink placeholder:text-ink-faint focus:outline-none', s.title)}
          autoFocus
        />
        <input
          type="text"
          placeholder="Description"
          aria-label="Description"
          value={form.description}
          onChange={(e) => form.setDescription(e.target.value)}
          className={cn('w-full border-0 p-0 text-ui placeholder:text-ink-faint focus:outline-none', s.description)}
        />
      </div>

      {/* Date / priority chips */}
      <div className={cn('flex items-center', s.chips)}>
        {isModal && form.dueDate ? (
          // The chip is a group of two buttons: the picker trigger and a separate "clear".
          <div className={cn('flex items-center h-[28px] rounded-[5px] text-ui transition-colors', s.chip, s.dateChipActive)}>
            <DueDatePicker value={form.dueDate} onChange={(date) => form.setDueDate(date ?? '')}>
              <button type="button" className="flex h-full items-center gap-1.5 rounded-[3px] cursor-pointer">
                <Calendar aria-hidden="true" className="h-4 w-4" />
                {formatDueDate(form.dueDate)}
              </button>
            </DueDatePicker>
            <button
              type="button"
              aria-label="Clear date"
              onClick={() => form.setDueDate('')}
              className="ml-0.5 flex items-center rounded-[3px] hover:text-green-900 cursor-pointer"
            >
              <X aria-hidden="true" className="h-3 w-3" />
            </button>
          </div>
        ) : (
          <DueDatePicker value={form.dueDate} onChange={(date) => form.setDueDate(date ?? '')}>
            <button
              type="button"
              className={cn(
                'flex items-center h-[28px] rounded-[5px] text-ui transition-colors cursor-pointer',
                s.chip,
                form.dueDate ? s.dateChipActive : s.chipIdle
              )}
            >
              <Calendar aria-hidden="true" className="h-4 w-4" />
              {form.dueDate ? formatDueDate(form.dueDate) : 'Date'}
            </button>
          </DueDatePicker>
        )}

        <PriorityPicker
          onChange={form.setPriority}
          onClear={form.priority ? () => form.setPriority(undefined) : undefined}
        >
          <button
            type="button"
            className={cn(
              'flex items-center h-[28px] rounded-[5px] text-ui transition-colors cursor-pointer',
              s.chip,
              priorityStyle
                ? cn(priorityStyle.text, isModal && ['border-current', priorityStyle.bg])
                : s.chipIdle
            )}
          >
            <Flag aria-hidden="true" className="h-4 w-4" />
            {form.priority ? priorityShortLabel(form.priority) : 'Priority'}
          </button>
        </PriorityPicker>
      </div>

      {/* Footer: project selector and action buttons */}
      <div className={cn('flex items-center justify-between border-t', s.footer)}>
        <ProjectPicker allSpaces onChange={(id, spaceId) => form.setProject(id ?? '', otherSpace(spaceId))}>
          <button
            type="button"
            className={cn(
              'flex items-center h-[32px] px-2 rounded-[5px] text-ui text-ink-muted hover:bg-surface-hover transition-colors cursor-pointer',
              s.project
            )}
          >
            <Inbox aria-hidden="true" className="h-4 w-4" />
            {otherSpaceName && `${otherSpaceName} · `}
            {selectedProject?.name || 'Inbox'}
            {isModal && <ChevronDown aria-hidden="true" className="h-3 w-3 text-ink-faint" />}
          </button>
        </ProjectPicker>

        <div className="flex items-center gap-2">
          <Button type="button" variant="subtle" size="compact" onClick={onClose} className={s.button}>
            Cancel
          </Button>
          <Button type="submit" variant="brand" size="compact" disabled={!form.canSubmit} className={s.button}>
            {form.isPending ? 'Adding...' : 'Add task'}
          </Button>
        </div>
      </div>
    </form>
  );
}
