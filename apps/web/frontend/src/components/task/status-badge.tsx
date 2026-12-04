import { TaskStatus } from '@/types';
import { cn } from '@/lib/utils';

/**
 * The status of a task ("In progress", "Waiting", ...), in the colour its space gave it. Shown only on tasks that
 * have one, so a list of ordinary tasks stays as quiet as it was.
 */
export function StatusBadge({ status, className }: { status: TaskStatus; className?: string }) {
  return (
    <span
      className={cn('inline-flex shrink-0 items-center gap-1 rounded-[3px] px-1.5 py-px text-xs font-medium leading-4', className)}
      // The colour is the space's own choice: a tint of it behind the name keeps any colour readable
      style={{ color: status.color, backgroundColor: `${status.color}1a` }}
    >
      <span aria-hidden="true" className="h-1.5 w-1.5 rounded-full" style={{ backgroundColor: status.color }} />
      {status.name}
    </span>
  );
}
