'use client';

import { useState, useEffect, useRef } from 'react';
import { toast } from 'sonner';
import { Task, TaskUpdate } from '@/types';
import { conflictingTask, useTask, useUpdateTask, useDeleteTask, useCompleteTask, useUncompleteTask } from '@/hooks/use-tasks';
import { useProjects } from '@/hooks/use-projects';
import { useSpace } from '@/contexts/space-context';
import { Dialog, DialogContent, DialogTitle } from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import { AutosizeTextarea } from '@/components/ui/autosize-textarea';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { ConfirmDialog } from '@/components/ui/confirm-dialog';
import { X, MoreHorizontal, Trash2, Inbox, ExternalLink, Link2, AlignLeft } from 'lucide-react';
import { extractLinks } from '@/lib/links';
import { taskUrl } from '@/lib/task-link';
import { Comments } from './comments';
import { ConflictBanner } from './conflict-banner';
import { TaskProperties } from './task-properties';
import { DEFAULT_PRIORITY, priorityStyles } from '@/lib/priority';
import { cn } from '@/lib/utils';

interface TaskDetailModalProps {
  /** Task to show; null closes the modal. */
  taskId: string | null;
  onClose: () => void;
}

/** The texts of a task at one of its versions: what an edit of them starts from. */
interface TextBase {
  version: number;
  title: string;
  description: string;
}

const textBaseOf = (task: Task): TextBase => ({
  version: task.version,
  title: task.title,
  description: task.description ?? '',
});

/**
 * Task editing dialog. It renders the live task from the query cache, so what
 * is on screen is always what the server (or a pending optimistic update)
 * says; a failed save rolls the value back instead of leaving a stale one.
 */
export function TaskDetailModal({ taskId, onClose }: TaskDetailModalProps) {
  const { data: task, error } = useTask(taskId);
  // The id comes from the address, so it may name a task that is gone, or one of a space the person cannot open
  const missing = !!taskId && ((!task && !!error) || !!task?.deleted);
  // The task whose card has been on screen: if that one goes (deleted here or by somebody else) the card just closes
  const shownId = useRef<string | null>(null);
  useEffect(() => {
    if (task && !missing) shownId.current = task.id;
  }, [task, missing]);

  useEffect(() => {
    if (!missing) return;
    if (shownId.current !== taskId) {
      toast.error("Couldn't open the task", { description: 'It was deleted, or the link is to a task you cannot see.' });
    }
    onClose();
    // Once per task id: `onClose` is a new function on every render of the page
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [missing, taskId]);

  if (!task || missing) return null;

  // Keyed by task so drafts and open popovers never carry over to another task.
  return <TaskDetail key={task.id} task={task} onClose={onClose} />;
}

function TaskDetail({ task, onClose }: { task: Task; onClose: () => void }) {
  // The only local copies of task data are text drafts: what the user is typing,
  // or has just submitted and is still being saved. null means "show the live task".
  const [draft, setDraft] = useState<{ title: string; description: string } | null>(null);
  const [isEditing, setIsEditing] = useState(false);
  // What the texts were, and at which version, when the person started typing: the edit is made from
  // that. Someone else (an agent, another tab) may change the task meanwhile; the save says which
  // version it started from, so that a change made in between is noticed instead of overwritten.
  const [base, setBase] = useState<TextBase | null>(null);
  // The task as the server has it, when it changed the same text the person was editing
  const [conflict, setConflict] = useState<Task | null>(null);
  const [showDeleteConfirm, setShowDeleteConfirm] = useState(false);

  // undefined for a task of the current space
  const { otherSpace } = useSpace();
  const { data: projects = [] } = useProjects(otherSpace(task.space_id));
  // Separate instance for title/description saves: per-call mutate callbacks only run
  // for an instance's latest call, and a later field change (the side column's) must not swallow them.
  const updateText = useUpdateTask({ handlesConflict: true });
  const deleteTask = useDeleteTask();
  const completeTask = useCompleteTask();
  const uncompleteTask = useUncompleteTask();

  const title = draft?.title ?? task.title;
  const titleLinks = extractLinks(task.title);
  const description = draft?.description ?? task.description ?? '';
  const priority = task.priority || DEFAULT_PRIORITY;
  const selectedProject = projects.find(p => p.id === task.project_id);


  const editDraft = (changes: { title?: string; description?: string }) => {
    if (!base) setBase(textBaseOf(task));
    setDraft({ title, description, ...changes });
    setIsEditing(true);
  };

  const handleEditStart = () => {
    if (!isEditing) editDraft({});
  };

  const stopEditing = () => {
    setDraft(null);
    setBase(null);
    setConflict(null);
    setIsEditing(false);
  };

  /**
   * Send `updates` (the texts the person changed) as an edit of version `version`.
   * `submitted` is the draft they were taken from, still on screen while the request runs.
   * `retried`: a conflict was already stepped over once for this save.
   */
  const sendTexts = (updates: TaskUpdate, version: number, from: TextBase, submitted: object, retried = false) => {
    updateText.mutate(
      { id: task.id, data: updates, expectedVersion: version },
      {
        onSuccess: (saved) => {
          // Unless the user has started typing again, go back to showing the live task;
          // if they have, what they type now is an edit of what was just saved.
          setDraft((current) => (current === submitted ? null : current));
          setBase((current) => (current === from ? null : textBaseOf(saved)));
        },
        onError: (error) => {
          const theirs = conflictingTask(error);
          if (theirs) {
            const changedTheSame =
              (updates.title !== undefined && theirs.title !== from.title) ||
              (updates.description !== undefined && (theirs.description ?? '') !== from.description);
            if (!changedTheSame && !retried) {
              // The task changed, but not the text being saved (a date, a label, the other
              // text): the edit still stands, as an edit of the task as it is now. Exactly
              // what was sent is sent again; whatever has been typed since is left alone.
              sendTexts(updates, theirs.version, from, submitted, true);
              return;
            }
            setConflict(theirs);
          }
          // The cache was rolled back; reopen the editor with the unsaved text for a retry.
          setIsEditing(true);
        },
      }
    );
  };

  /**
   * Save the draft. Only the texts that differ from `from`, what they were when the person
   * started typing, are sent: a text the person did not touch is never written, whatever it
   * has become on the server meanwhile. `version` is the version the edit claims to be made
   * from: that of `from`, or, to save over a conflict, the version of the task as it is now.
   */
  const saveDraft = (from: TextBase, version = from.version) => {
    const newTitle = draft?.title.trim();
    const updates: TaskUpdate = {};
    // An empty title is not saved; the fields fall back to the current task.
    if (draft && newTitle) {
      if (newTitle !== from.title) updates.title = newTitle;
      if (draft.description !== from.description) updates.description = draft.description;
    }
    if (!draft || !newTitle || Object.keys(updates).length === 0) {
      stopEditing();
      return;
    }

    // Keep showing the submitted text until the request settles, so the field
    // never flashes the old value while the optimistic update is being applied.
    const submitted = { title: newTitle, description: draft.description };
    setDraft(submitted);
    setBase(from);
    setConflict(null);
    setIsEditing(false);
    // Saving over a conflict was the person's decision: another conflict is shown, not stepped over
    sendTexts(updates, version, from, submitted, version !== from.version);
  };

  const handleSave = () => saveDraft(base ?? textBaseOf(task));

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    // Enter without Shift saves the task
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      handleSave();
    }
    // Shift+Enter allows new line (default textarea behavior)
  };


  const handleCheckboxChange = (checked: boolean) => {
    if (checked) {
      // The lists already show the task as done; a failure restores it and shows a toast.
      completeTask.mutate(task.id);
      onClose();
    } else {
      uncompleteTask.mutate(task.id);
    }
  };

  const copyLink = async () => {
    const url = taskUrl(task);
    try {
      await navigator.clipboard.writeText(url);
      toast.success('Link copied');
    } catch {
      // No clipboard access (an old browser, a page that is not focused): show it to be copied by hand
      toast.message('Link to this task', { description: url, duration: 15000 });
    }
  };

  const handleDeleteConfirm = () => {
    deleteTask.mutate(task.id, {
      onSuccess: () => {
        setShowDeleteConfirm(false);
        onClose();
      },
    });
  };

  return (
    <Dialog open onOpenChange={(isOpen) => !isOpen && onClose()}>
      {/* Never taller or wider than the viewport: the header stays put and the body scrolls. */}
      <DialogContent
        className="flex max-h-[calc(100dvh-2rem)] w-[864px] flex-col gap-0 overflow-hidden p-0 sm:max-w-[calc(100%-2rem)]"
        showCloseButton={false}
      >
        <DialogTitle className="sr-only">Edit task: {task.title}</DialogTitle>
        {/* Header - like Todoist */}
        <div className="flex shrink-0 items-center justify-between h-[48px] px-3 border-b border-hairline">
          <div className="flex min-w-0 items-center gap-2 text-ui text-ink-muted">
            <Inbox aria-hidden="true" className="h-4 w-4 shrink-0" />
            <span className="truncate">{selectedProject?.name ?? task.project_name ?? 'Inbox'}</span>
          </div>
          <div className="flex shrink-0 items-center gap-1">
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <button className="h-8 w-8 flex items-center justify-center rounded-[5px] text-ink-muted hover:bg-surface-hover transition-colors cursor-pointer" aria-label="More options">
                  <MoreHorizontal aria-hidden="true" className="h-5 w-5" />
                </button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end">
                <DropdownMenuItem onClick={copyLink}>
                  <Link2 className="h-4 w-4 mr-2" />
                  Copy link to task
                </DropdownMenuItem>
                <DropdownMenuItem onClick={() => setShowDeleteConfirm(true)} className="text-red-600">
                  <Trash2 className="h-4 w-4 mr-2" />
                  Delete task
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
            <button onClick={onClose} className="h-8 w-8 flex items-center justify-center rounded-[5px] text-ink-muted hover:bg-surface-hover transition-colors cursor-pointer" aria-label="Close">
              <X aria-hidden="true" className="h-5 w-5" />
            </button>
          </div>
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain">
          {/* Two columns from md up, stacked below it */}
          <div className="flex flex-col md:min-h-[500px] md:flex-row">
            {/* Left column - Task content */}
            <div className="min-w-0 flex-1 p-4 md:pr-6">
              {/* Checkbox + Editable area */}
              <div className="flex items-start gap-3">
                <Checkbox
                  checked={task.completed}
                  onCheckedChange={handleCheckboxChange}
                  aria-label="Complete task"
                  className={cn(
                    'mt-[7px] rounded-full size-[22px] border-2 shrink-0 cursor-pointer',
                    'data-[state=checked]:bg-gray-400 data-[state=checked]:border-gray-400',
                    priorityStyles[priority].border
                  )}
                />

                {/* Editable content area with border on focus */}
                <div
                  className={cn(
                    'min-w-0 flex-1 rounded-[10px] transition-all',
                    isEditing ? 'border border-[#e0e0e0] bg-white p-3' : 'p-0'
                  )}
                >
                  <AutosizeTextarea
                    value={title}
                    onChange={(e) => editDraft({ title: e.target.value })}
                    onFocus={handleEditStart}
                    onKeyDown={handleKeyDown}
                    className={cn(
                      'w-full min-h-[28px] text-[20px] font-semibold text-ink bg-transparent border-0 outline-none',
                      'whitespace-pre-wrap break-words',
                      task.completed && 'line-through text-gray-400'
                    )}
                    placeholder="Task name"
                    aria-label="Task name"
                  />

                  {/* The title is an editable field, so its links are offered separately */}
                  {titleLinks.length > 0 && (
                    <ul className="mt-1 space-y-0.5">
                      {titleLinks.map((href) => (
                        <li key={href} className="flex min-w-0">
                          <a
                            href={href}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="inline-flex min-w-0 items-center gap-1 text-ui text-ink-muted hover:text-brand rounded-[2px] outline-none focus-visible:ring-2 focus-visible:ring-ring"
                          >
                            <ExternalLink aria-hidden="true" className="h-3.5 w-3.5 shrink-0" />
                            <span className="truncate">{href}</span>
                          </a>
                        </li>
                      ))}
                    </ul>
                  )}

                  {/* Description: one line until there is text, and as tall as the text after that.
                      While empty it reads as a placeholder with an icon before it. */}
                  <div className={cn('relative', isEditing ? 'mt-1' : 'mt-1.5')}>
                    {description === '' && (
                      <AlignLeft aria-hidden="true" className="pointer-events-none absolute left-0 top-[3px] h-3.5 w-3.5 text-ink-faint" />
                    )}
                    <AutosizeTextarea
                      value={description}
                      onChange={(e) => editDraft({ description: e.target.value })}
                      onFocus={handleEditStart}
                      onKeyDown={handleKeyDown}
                      className={cn(
                        'block w-full text-ui text-ink bg-transparent border-0 outline-none placeholder:text-ink-faint',
                        description === '' && 'pl-5'
                      )}
                      placeholder="Description"
                      aria-label="Description"
                    />
                  </div>

                  {/* Someone changed the same text meanwhile: nothing was saved, and the person chooses */}
                  {isEditing && conflict && (
                    <ConflictBanner
                      conflict={conflict}
                      base={base ?? textBaseOf(task)}
                      onDiscard={stopEditing}
                      onSaveOver={() => saveDraft(base ?? textBaseOf(task), conflict.version)}
                    />
                  )}

                  {/* Cancel/Save buttons - only show when editing */}
                  {isEditing && !conflict && (
                    <div className="flex justify-end gap-2 mt-2">
                      <Button variant="outline" size="sm" onClick={stopEditing} className="text-ui">
                        Cancel
                      </Button>
                      <Button variant="brand" size="sm" onClick={handleSave} className="text-ui">
                        Save
                      </Button>
                    </div>
                  )}
                </div>
              </div>

              <Comments task={task} />
            </div>

            <TaskProperties task={task} />
          </div>
        </div>
      </DialogContent>

      <ConfirmDialog
        open={showDeleteConfirm}
        onOpenChange={setShowDeleteConfirm}
        title="Delete task"
        description="Are you sure you want to delete this task? This action cannot be undone."
        confirmLabel="Delete"
        cancelLabel="Cancel"
        onConfirm={handleDeleteConfirm}
        variant="destructive"
      />
    </Dialog>
  );
}
