'use client';

import { ReactNode } from 'react';
import { Flag } from 'lucide-react';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { PRIORITY_LEVELS, priorityFullLabel, priorityShortLabel, priorityStyles } from '@/lib/priority';

interface PriorityPickerProps {
  onChange: (priority: number) => void;
  /** When given, a "No priority" item is offered and calls this. */
  onClear?: () => void;
  /** The trigger element (rendered through `asChild`). */
  children: ReactNode;
  /** 'full' lists "Priority 1"; 'short' lists "P1". */
  labels?: 'full' | 'short';
  contentClassName?: string;
}

/** Dropdown listing the four priority levels. */
export function PriorityPicker({
  onChange,
  onClear,
  children,
  labels = 'full',
  contentClassName,
}: PriorityPickerProps) {
  const formatLabel = labels === 'full' ? priorityFullLabel : priorityShortLabel;

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>{children}</DropdownMenuTrigger>
      <DropdownMenuContent align="start" className={contentClassName}>
        {PRIORITY_LEVELS.map((priority) => (
          <DropdownMenuItem
            key={priority}
            onClick={() => onChange(priority)}
            className={priorityStyles[priority].text}
          >
            <Flag className="h-4 w-4 mr-2" />
            {formatLabel(priority)}
          </DropdownMenuItem>
        ))}
        {onClear && (
          <DropdownMenuItem onClick={onClear}>
            No priority
          </DropdownMenuItem>
        )}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
