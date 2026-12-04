/** Single source of truth for priority levels, labels and colours (P1 = highest). */

export const PRIORITY_LEVELS = [1, 2, 3, 4] as const;

/** Tasks without an explicit priority are displayed as P4. */
export const DEFAULT_PRIORITY = 4;

interface PriorityStyle {
  /** Flag / label text colour. */
  text: string;
  /** Chip background when the priority is selected. */
  bg: string;
  /** Border colour of the round completion checkbox. */
  border: string;
}

export const priorityStyles: Record<number, PriorityStyle> = {
  1: { text: 'text-red-500', bg: 'bg-red-50', border: 'border-red-500' },
  2: { text: 'text-orange-500', bg: 'bg-orange-50', border: 'border-orange-500' },
  3: { text: 'text-blue-500', bg: 'bg-blue-50', border: 'border-blue-500' },
  4: { text: 'text-gray-400', bg: 'bg-gray-50', border: 'border-ink-faint' },
};

export function priorityShortLabel(priority: number): string {
  return `P${priority}`;
}

export function priorityFullLabel(priority: number): string {
  return `Priority ${priority}`;
}
