import { Button } from '@/components/ui/button';
import { Task } from '@/types';

interface ConflictBannerProps {
  /** The task as the server has it now. */
  conflict: Task;
  /** The texts the person started from: a text that differs from them was changed by somebody else. */
  base: { title: string; description: string };
  onDiscard: () => void;
  onSaveOver: () => void;
}

/**
 * Shown under the texts of a task when somebody changed the same text while
 * the person was editing: nothing was saved, and the person chooses. It shows
 * the server's value of each text that somebody else changed.
 */
export function ConflictBanner({ conflict, base, onDiscard, onSaveOver }: ConflictBannerProps) {
  return (
    <div role="alert" className="mt-3 rounded-[6px] border border-amber-300 bg-amber-50 p-3 text-ui text-ink">
      <div className="font-semibold">
        {conflict.updated_by?.name ?? 'Someone'} changed this task while you were editing
      </div>
      <p className="mt-1 text-ink-muted">Your text is not saved yet. This is the task as it is now:</p>
      {conflict.title !== base.title && <div className="mt-2 font-semibold break-words">{conflict.title}</div>}
      {(conflict.description ?? '') !== base.description && (
        <div className="mt-2 max-h-[200px] overflow-y-auto whitespace-pre-wrap break-words rounded-[4px] bg-white p-2">
          {conflict.description || <span className="text-ink-subtle">No description</span>}
        </div>
      )}
      <div className="mt-3 flex justify-end gap-2">
        <Button variant="outline" size="sm" onClick={onDiscard} className="text-ui">
          Discard mine
        </Button>
        <Button variant="brand" size="sm" onClick={onSaveOver} className="text-ui">
          Save mine over it
        </Button>
      </div>
    </div>
  );
}
