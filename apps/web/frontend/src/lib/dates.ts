import { addDays, differenceInCalendarDays, format, nextMonday, parseISO } from 'date-fns';

const DATE_KEY_FORMAT = 'yyyy-MM-dd';
const HAS_UTC_OFFSET = /Z$|[+-]\d{2}:?\d{2}$/;

/** Format a Date as the `yyyy-MM-dd` key used for task due dates. */
export function toDateKey(date: Date): string {
  return format(date, DATE_KEY_FORMAT);
}

/**
 * The time zone that decides which calendar day "today" is: the signed-in
 * person's, from their account (`setTimeZone`, called on sign-in). The backend
 * computes overdue tasks and today's lists in the same zone, so the app must
 * agree with it whatever the zone of the browser: otherwise a task due "today"
 * here is neither today's nor overdue there, and drops out of every list.
 * Until the account is loaded it is the browser's.
 */
export const TIME_ZONE_CHANGED = 'theself:time-zone-changed';

/** The time zone of this browser, as an IANA name. */
export function browserTimeZone(): string {
  return Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC';
}

// en-CA formats a date as yyyy-MM-dd
const dayFormatIn = (timeZone: string) =>
  new Intl.DateTimeFormat('en-CA', { timeZone, year: 'numeric', month: '2-digit', day: '2-digit' });

let currentTimeZone = typeof window === 'undefined' ? 'UTC' : browserTimeZone();
let businessDayFormat = dayFormatIn(currentTimeZone);

/** Use this time zone for "today" from now on; views that show today's tasks are told. */
export function setTimeZone(timeZone: string): void {
  if (timeZone === currentTimeZone) return;
  try {
    businessDayFormat = dayFormatIn(timeZone);
  } catch {
    return; // a name this browser does not know: keep the one in use
  }
  currentTimeZone = timeZone;
  if (typeof window !== 'undefined') window.dispatchEvent(new Event(TIME_ZONE_CHANGED));
}

/** The time zone "today" is computed in. */
export function currentTimeZoneName(): string {
  return currentTimeZone;
}

/** Today's date key (`yyyy-MM-dd`) in the business time zone. */
export function todayKey(): string {
  return businessDayFormat.format(new Date());
}

/**
 * Today in the business time zone as a Date at local midnight: the form
 * `parseISO` gives a due-date key, so the two compare as calendar days.
 */
export function businessToday(): Date {
  return parseISO(todayKey());
}

/** Calendar days from today to a due-date key: 0 today, 1 tomorrow, negative for the past. */
export function daysFromToday(dateKey: string): number {
  return differenceInCalendarDays(parseISO(dateKey), businessToday());
}

/**
 * Schedule value meaning "some day": the task is planned but has no date and
 * can never be overdue. Pickers and forms carry a task's schedule as one value:
 * a `yyyy-MM-dd` date, SOMEDAY, or null/'' for no date.
 */
export const SOMEDAY = 'someday';

/** A task's schedule as a single picker value. */
export function scheduleOf(task: { due_date: string | null; someday: boolean }): string | null {
  return task.someday ? SOMEDAY : task.due_date;
}

/** The task fields that store a picker value. Both are always sent, so one replaces the other. */
export function scheduleFields(value: string | null | undefined): { due_date: string | null; someday: boolean } {
  if (value === SOMEDAY) return { due_date: null, someday: true };
  return { due_date: value || null, someday: false };
}

/**
 * Due-date shortcuts. Functions, not constants: they must be evaluated when
 * the user acts, otherwise a tab left open overnight offers yesterday's dates.
 */
export const dueDateShortcuts = {
  today: () => todayKey(),
  tomorrow: () => toDateKey(addDays(businessToday(), 1)),
  /** "Next week" always means the coming Monday. */
  nextWeek: () => toDateKey(nextMonday(businessToday())),
};

/**
 * Parse a datetime sent by the backend. The backend stores and returns naive
 * UTC without an offset (e.g. "2026-11-24T08:00:00"); parsing that directly
 * would read it as local time. Values that already carry an offset are kept.
 */
export function parseServerDate(value: string): Date {
  return parseISO(HAS_UTC_OFFSET.test(value) ? value : `${value}Z`);
}
