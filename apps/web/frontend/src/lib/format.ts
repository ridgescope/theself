import { format, parseISO } from 'date-fns';
import { SOMEDAY, daysFromToday } from './dates';

/** Schedule as shown on tasks and pickers: "Today", "Tomorrow", "Nov 24" or "Someday". */
export function formatDueDate(dateStr: string): string {
  if (dateStr === SOMEDAY) return 'Someday';
  const date = parseISO(dateStr);
  const days = daysFromToday(dateStr);
  if (days === 0) return 'Today';
  if (days === 1) return 'Tomorrow';
  return format(date, 'MMM d');
}

/** Estimated duration in minutes: "45m", "1h" or "1h 30m". */
export function formatMinutes(minutes: number): string {
  if (minutes < 60) return `${minutes}m`;
  const hours = Math.floor(minutes / 60);
  const mins = minutes % 60;
  return mins > 0 ? `${hours}h ${mins}m` : `${hours}h`;
}
