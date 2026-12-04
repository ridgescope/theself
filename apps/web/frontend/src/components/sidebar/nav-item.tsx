import Link from 'next/link';
import { cn } from '@/lib/utils';

interface NavItemProps {
  /** Decorative icon; it inherits the row's text colour (brand when active) unless it sets its own. */
  icon: React.ReactNode;
  label: string;
  /** Dashboard view this row links to (`/?view=…`). */
  view: string;
  /** The space of the view when it is not the personal space (`&space=…`). */
  space?: string;
  count?: number;
  active?: boolean;
  /** Called when the link is activated, e.g. to close the mobile drawer. */
  onNavigate?: () => void;
  /**
   * Controls shown at the right end of the row (e.g. a project's menu). They
   * are siblings of the link, not children, so they stay valid interactive
   * elements. When given, the slot replaces the default count.
   */
  trailing?: React.ReactNode;
  className?: string;
}

/**
 * One sidebar navigation row: a real link (so it can be opened in a new tab)
 * stretched over the whole row, with an optional trailing slot above it.
 */
export function NavItem({ icon, label, view, space, count, active, onNavigate, trailing, className }: NavItemProps) {
  return (
    <div
      className={cn(
        'group relative w-full flex items-center gap-2 px-2 py-[5px] rounded-[5px] text-ui text-ink',
        'hover:bg-stone-200/50 transition-colors',
        active && 'bg-brand-soft text-brand font-medium',
        className
      )}
    >
      <Link
        href={`/?view=${encodeURIComponent(view)}${space ? `&space=${encodeURIComponent(space)}` : ''}`}
        aria-current={active ? 'page' : undefined}
        onClick={onNavigate}
        // The row may sit inside a draggable wrapper: drag that, not the link.
        draggable={false}
        className={cn(
          'flex flex-1 min-w-0 items-center gap-2 outline-none',
          'after:absolute after:inset-0 after:rounded-[5px]',
          'focus-visible:after:ring-2 focus-visible:after:ring-ring'
        )}
      >
        <span aria-hidden="true" className="flex shrink-0 items-center [&>svg]:h-4 [&>svg]:w-4">
          {icon}
        </span>
        <span className="flex-1 min-w-0 text-left truncate">{label}</span>
      </Link>
      {trailing ?? (
        count !== undefined && count > 0 && (
          <span className="text-caption text-ink-faint shrink-0">{count}</span>
        )
      )}
    </div>
  );
}
