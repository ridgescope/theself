'use client';

import { ReactNode, useState } from 'react';
import { parseISO } from 'date-fns';
import { Calendar } from '@/components/ui/calendar';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { useTodayKey } from '@/hooks/use-today';
import { SOMEDAY, dueDateShortcuts, toDateKey } from '@/lib/dates';
import { cn } from '@/lib/utils';

interface DueDatePickerProps {
  /** Current schedule: a `yyyy-MM-dd` date or SOMEDAY; omit when there is no single value (bulk edit). */
  value?: string | null;
  /** Called with a `yyyy-MM-dd` date, SOMEDAY, or null for "No date". */
  onChange: (date: string | null) => void;
  /** The trigger element (rendered through `asChild`). */
  children: ReactNode;
  align?: 'start' | 'center' | 'end';
  side?: 'top' | 'right' | 'bottom' | 'left';
  /** Offer "No date" even when `value` is empty. */
  alwaysOfferNoDate?: boolean;
  /** Move keyboard focus into the calendar when the popover opens. */
  focusCalendar?: boolean;
}

const SHORTCUTS = [
  { label: 'Today', color: 'text-green-600', getDate: dueDateShortcuts.today },
  { label: 'Tomorrow', color: 'text-orange-500', getDate: dueDateShortcuts.tomorrow },
  { label: 'Next week', color: 'text-blue-500', getDate: dueDateShortcuts.nextWeek },
];

// `block`: as inline-blocks the buttons would add up, side by side, to the popover's intrinsic width.
const itemClass = 'block w-full text-left px-3 py-1.5 text-ui rounded hover:bg-gray-100 cursor-pointer';

/** Popover with Today / Tomorrow / Next week / Someday / No date shortcuts and a calendar. */
export function DueDatePicker({
  value,
  onChange,
  children,
  align = 'start',
  side,
  alwaysOfferNoDate = false,
  focusCalendar = false,
}: DueDatePickerProps) {
  const [open, setOpen] = useState(false);
  const today = useTodayKey();
  const selectedDate = value && value !== SOMEDAY ? parseISO(value) : undefined;

  const choose = (date: string | null) => {
    onChange(date);
    setOpen(false);
  };

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>{children}</PopoverTrigger>
      <PopoverContent
        className="w-auto p-0"
        align={align}
        side={side}
        // The popover gives the focus to its first button. With `focusCalendar` it goes to the day the
        // calendar marks as focused (`autoFocus` below), which a dialog under the popover does not let
        // the calendar take by itself.
        onOpenAutoFocus={(event) => {
          if (!focusCalendar) return;
          const day = (event.currentTarget as HTMLElement | null)?.querySelector<HTMLElement>(
            '[data-slot="calendar"] [data-focused="true"] button'
          );
          if (day) {
            event.preventDefault();
            day.focus();
          }
        }}
      >
        <div className="p-2 border-b space-y-1">
          {SHORTCUTS.map((shortcut) => (
            <button
              key={shortcut.label}
              type="button"
              className={itemClass}
              onClick={() => choose(shortcut.getDate())}
            >
              <span className={shortcut.color}>{shortcut.label}</span>
            </button>
          ))}
          <button type="button" className={itemClass} onClick={() => choose(SOMEDAY)}>
            <span className="text-purple-600">Someday</span>
          </button>
          {(value || alwaysOfferNoDate) && (
            <button type="button" className={cn(itemClass, 'text-gray-500')} onClick={() => choose(null)}>
              No date
            </button>
          )}
        </div>
        <Calendar
          mode="single"
          selected={selectedDate}
          // Open on the month of the chosen date rather than the current month.
          defaultMonth={selectedDate}
          onSelect={(date) => {
            if (date) choose(toDateKey(date));
          }}
          // The person's day, which is what the Today shortcut gives, not the browser's
          today={parseISO(today)}
          autoFocus={focusCalendar}
        />
      </PopoverContent>
    </Popover>
  );
}
