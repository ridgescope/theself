import { useState } from 'react';

function readIds(storageKey: string): string[] {
  try {
    const stored: unknown = JSON.parse(window.localStorage.getItem(storageKey) ?? '[]');
    return Array.isArray(stored) ? stored.filter((id): id is string => typeof id === 'string') : [];
  } catch {
    return [];
  }
}

/**
 * A yes/no choice about one thing among many (a space or a description that is
 * collapsed), remembered in this browser: `storageKey` holds, as a JSON array,
 * the ids of the things it is "yes" for.
 */
export function useStoredFlag(storageKey: string, id: string): [boolean, (value: boolean) => void] {
  const [value, setValue] = useState(() => readIds(storageKey).includes(id));
  const set = (next: boolean) => {
    setValue(next);
    try {
      const others = readIds(storageKey).filter((other) => other !== id);
      window.localStorage.setItem(storageKey, JSON.stringify(next ? [...others, id] : others));
    } catch {
      // The choice just does not survive a reload.
    }
  };
  return [value, set];
}
