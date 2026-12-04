'use client';

import { useId, useState } from 'react';
import { format } from 'date-fns';
import { Bot, X } from 'lucide-react';
import { LinkifiedText } from '@/components/task/linkified-text';
import { AutosizeTextarea } from '@/components/ui/autosize-textarea';
import { Button } from '@/components/ui/button';
import { ConfirmDialog } from '@/components/ui/confirm-dialog';
import { useAuth } from '@/hooks/use-auth';
import { useAddComment, useComments, useDeleteComment } from '@/hooks/use-comments';
import { parseServerDate } from '@/lib/dates';
import { cn } from '@/lib/utils';
import { Actor, Task, TaskComment } from '@/types';

const moment = (value: string) => format(parseServerDate(value), 'd MMM yyyy, HH:mm');

/** A person's or an agent's name; agents are marked, since they can be named like anyone. */
export function ActorName({ actor, className }: { actor: Actor; className?: string }) {
  return (
    <span className={cn('inline-flex items-center gap-1', className)}>
      {actor.type === 'agent' && <Bot aria-label="Agent" className="h-3.5 w-3.5 shrink-0 text-ink-subtle" />}
      {actor.name ?? (actor.type === 'agent' ? 'Agent' : 'Someone')}
    </span>
  );
}

function Comment({ comment, own, onDelete }: { comment: TaskComment; own: boolean; onDelete: () => void }) {
  const [confirming, setConfirming] = useState(false);

  return (
    <li className="group py-2">
      <div className="flex items-center gap-2 text-caption text-ink-subtle">
        <ActorName actor={comment.author} className="font-semibold text-ink" />
        <span>{moment(comment.created_at)}</span>
        {comment.edited && <span>edited</span>}
        {own && (
          <button
            type="button"
            aria-label="Delete comment"
            title="Delete"
            onClick={() => setConfirming(true)}
            className="ml-auto rounded p-0.5 opacity-0 transition-opacity hover:bg-surface-hover hover:text-ink focus-visible:opacity-100 group-hover:opacity-100 cursor-pointer"
          >
            <X aria-hidden="true" className="h-3.5 w-3.5" />
          </button>
        )}
      </div>
      <div className="mt-0.5 whitespace-pre-wrap break-words text-ui text-ink">
        <LinkifiedText text={comment.body} />
      </div>
      <ConfirmDialog
        open={confirming}
        onOpenChange={setConfirming}
        title="Delete this comment?"
        description="It cannot be brought back."
        confirmLabel="Delete"
        cancelLabel="Cancel"
        onConfirm={onDelete}
        variant="destructive"
      />
    </li>
  );
}

/** The comments of a task, oldest first, and a field to add one. Agents report their progress here. */
export function Comments({ task }: { task: Task }) {
  const { user } = useAuth();
  const { data: comments = [], error } = useComments(task.id);
  const addComment = useAddComment(task.id);
  const deleteComment = useDeleteComment(task.id);
  const [text, setText] = useState('');
  const fieldId = useId();
  const canAdd = text.trim().length > 0 && !addComment.isPending;

  const add = () => {
    if (!canAdd) return;
    const sent = text;
    // The field stays open while the request runs: only the text that was sent is cleared
    addComment.mutate(sent.trim(), { onSuccess: () => setText((current) => (current === sent ? '' : current)) });
  };

  return (
    <section className="mt-6 border-t border-hairline pt-4">
      <label htmlFor={fieldId} className="text-caption font-semibold text-ink-muted">
        Comments{comments.length > 0 && ` · ${comments.length}`}
      </label>
      {error && <p className="mt-1 text-ui text-ink-subtle">Couldn&apos;t load the comments ({error.message})</p>}
      {comments.length > 0 && (
        <ul className="mt-1 divide-y divide-hairline">
          {comments.map((comment) => (
            <Comment
              key={comment.id}
              comment={comment}
              own={comment.author.type === 'user' && comment.author.id === user?.id}
              onDelete={() => deleteComment.mutate(comment.id)}
            />
          ))}
        </ul>
      )}
      <div className="mt-2 rounded-[10px] border border-[#e0e0e0] p-2">
        <AutosizeTextarea
          id={fieldId}
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            // As in the task itself: Enter sends, Shift+Enter makes a new line
            if (e.key === 'Enter' && !e.shiftKey) {
              e.preventDefault();
              add();
            }
          }}
          placeholder="Comment"
          className="w-full min-h-[24px] border-0 bg-transparent text-ui text-ink outline-none placeholder:text-ink-faint"
        />
        {text.trim().length > 0 && (
          <div className="mt-1 flex justify-end">
            <Button variant="brand" size="sm" onClick={add} disabled={!canAdd} className="text-ui">
              {addComment.isPending ? 'Adding...' : 'Comment'}
            </Button>
          </div>
        )}
      </div>
    </section>
  );
}
