'use client';

import { createContext, useCallback, useContext, useMemo, useState, ReactNode } from 'react';
import { useSearchParams } from 'next/navigation';
import { useQuery } from '@tanstack/react-query';
import { spacesApi } from '@/lib/api';
import { ALL_SPACES, setCurrentSpaceId } from '@/lib/space';
import { Space } from '@/types';

const SPACE_FILTER_STORAGE_KEY = 'theself.spaceFilter';

interface SpaceContextType {
  /** The user's spaces: the personal one first, then organizations. */
  spaces: Space[];
  /** The user's personal space. */
  personal: Space;
  /**
   * The space of the view on screen: the one named by the `space` URL
   * parameter, or the personal space. New tasks and the project pickers
   * default to it.
   */
  current: Space;
  /**
   * The space filter of Today, Upcoming, Overdue and No date: the ids of the
   * spaces the user chose to see there. Empty means every space (the default).
   */
  spaceFilter: ReadonlySet<string>;
  toggleSpaceFilter: (spaceId: string) => void;
  clearSpaceFilter: () => void;
  /** The spaces those lists show: the chosen ones, or all of them. */
  listedSpaces: Space[];
  /**
   * Scope those lists are loaded with: ALL_SPACES when the user has more than
   * one space (the space filter is then applied to the loaded tasks),
   * otherwise undefined for the only space.
   */
  scope: typeof ALL_SPACES | undefined;
  /** `spaceId` when it is not the current space, else undefined: the `space` argument of hooks and API calls. */
  otherSpace: (spaceId: string | undefined | null) => string | undefined;
}

const SpaceContext = createContext<SpaceContextType | null>(null);

function readSpaceFilter(): ReadonlySet<string> {
  try {
    const stored: unknown = JSON.parse(window.localStorage.getItem(SPACE_FILTER_STORAGE_KEY) ?? '[]');
    return new Set(Array.isArray(stored) ? stored.filter((id): id is string => typeof id === 'string') : []);
  } catch {
    return new Set();
  }
}

function storeSpaceFilter(chosen: ReadonlySet<string>): void {
  try {
    window.localStorage.setItem(SPACE_FILTER_STORAGE_KEY, JSON.stringify([...chosen]));
  } catch {
    // The choice just does not survive a reload.
  }
}

/**
 * Loads the user's spaces and derives the current one from the URL. Children
 * render only once it is known, so every request they make names a space the
 * user can open.
 */
export function SpaceProvider({ children }: { children: ReactNode }) {
  const { data: spaces, error, refetch } = useQuery({ queryKey: ['spaces'], queryFn: () => spacesApi.list() });
  const requestedId = useSearchParams().get('space');
  const [chosenSpaces, setChosenSpaces] = useState(readSpaceFilter);

  // A link may name a space the user has since left: fall back to the personal space.
  const current = spaces ? spaces.find((space) => space.id === requestedId) ?? spaces[0] : undefined;
  if (current) {
    // Requests are made from effects and event handlers, after render, so they already see this value.
    setCurrentSpaceId(current.id);
  }

  // A space the user has left must not stay chosen, and choosing every space is the same as choosing none.
  const spaceFilter = useMemo(() => {
    if (chosenSpaces.size === 0 || !spaces) return chosenSpaces;
    const valid = spaces.filter((space) => chosenSpaces.has(space.id)).map((space) => space.id);
    if (valid.length === spaces.length) return new Set<string>();
    return valid.length === chosenSpaces.size ? chosenSpaces : new Set(valid);
  }, [chosenSpaces, spaces]);

  const toggleSpaceFilter = useCallback(
    (spaceId: string) => {
      const next = new Set(spaceFilter);
      if (next.has(spaceId)) {
        next.delete(spaceId);
      } else {
        next.add(spaceId);
      }
      setChosenSpaces(next);
      storeSpaceFilter(next);
    },
    [spaceFilter]
  );

  const clearSpaceFilter = useCallback(() => {
    setChosenSpaces(new Set());
    storeSpaceFilter(new Set());
  }, []);

  const value = useMemo((): SpaceContextType | null => {
    if (!spaces || !current) return null;
    return {
      spaces,
      personal: spaces[0],
      current,
      spaceFilter,
      toggleSpaceFilter,
      clearSpaceFilter,
      listedSpaces: spaceFilter.size === 0 ? spaces : spaces.filter((space) => spaceFilter.has(space.id)),
      scope: spaces.length > 1 ? ALL_SPACES : undefined,
      otherSpace: (spaceId) => (spaceId && spaceId !== current.id ? spaceId : undefined),
    };
  }, [spaces, current, spaceFilter, toggleSpaceFilter, clearSpaceFilter]);

  if (!value) {
    return (
      <div className="flex min-h-dvh flex-col items-center justify-center gap-2 text-muted-foreground">
        {error ? (
          <>
            <p>Couldn&apos;t load your spaces</p>
            <p className="text-ui">{error.message}</p>
            <button
              type="button"
              onClick={() => refetch()}
              className="text-ui font-medium text-brand hover:underline cursor-pointer"
            >
              Try again
            </button>
          </>
        ) : (
          'Loading...'
        )}
      </div>
    );
  }

  return <SpaceContext.Provider value={value}>{children}</SpaceContext.Provider>;
}

export function useSpace() {
  const ctx = useContext(SpaceContext);
  if (!ctx) throw new Error('useSpace must be used within SpaceProvider');
  return ctx;
}
