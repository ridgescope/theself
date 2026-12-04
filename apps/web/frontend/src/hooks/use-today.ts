import { useEffect, useSyncExternalStore } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { TIME_ZONE_CHANGED, todayKey } from '@/lib/dates';

const listeners = new Set<() => void>();

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

/**
 * Today's date key (`yyyy-MM-dd`, in the person's time zone), kept current:
 * the component renders again when the day changes (`useDayWatcher`). For
 * everything that depends on what "today" is: lists grouped by date, and
 * anything that shows a date relative to today ("Today", "Tomorrow", overdue).
 */
export function useTodayKey(): string {
  return useSyncExternalStore(subscribe, todayKey, todayKey);
}

/**
 * Notices that the day has changed in a tab left open over midnight (checked
 * every minute, when the tab is shown again, and when the person's time zone
 * changes): tells every `useTodayKey` and loads the task lists again, because
 * which tasks are overdue changed too. Mounted once, in the app shell.
 */
export function useDayWatcher(): void {
  const queryClient = useQueryClient();

  useEffect(() => {
    let seen = todayKey();
    const check = () => {
      const now = todayKey();
      if (now === seen) return;
      seen = now;
      listeners.forEach((listener) => listener());
      queryClient.invalidateQueries({ queryKey: ['tasks'] });
    };
    const timer = window.setInterval(check, 60_000);
    document.addEventListener('visibilitychange', check);
    window.addEventListener(TIME_ZONE_CHANGED, check);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener('visibilitychange', check);
      window.removeEventListener(TIME_ZONE_CHANGED, check);
    };
  }, [queryClient]);
}
