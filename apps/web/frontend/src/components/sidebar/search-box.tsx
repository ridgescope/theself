'use client';

import { useEffect, useRef, useState } from 'react';
import { useRouter, useSearchParams } from 'next/navigation';
import { Search } from 'lucide-react';
import { Input } from '@/components/ui/input';

const DEBOUNCE_MS = 250;

interface SearchBoxProps {
  /** Called when the user submits the search with Enter. */
  onSubmit?: () => void;
}

/**
 * Sidebar search field, a view of the `q` search param. Typing updates the URL
 * after a short pause with `router.replace` (no history entry per keystroke).
 * `q` is added next to the current `view` param, so clearing the field goes
 * back to the view the search started from (Inbox when there is none).
 */
export function SearchBox({ onSubmit }: SearchBoxProps) {
  const router = useRouter();
  const urlQuery = useSearchParams().get('q') ?? '';

  const [value, setValue] = useState(urlQuery);
  // `committed` is the query this field last sent to the URL. When the URL
  // changes to anything else (a nav link, back/forward) the field follows it;
  // when it changes to `committed` it is only our own navigation landing, and
  // must not overwrite what has been typed since.
  const [committed, setCommitted] = useState(urlQuery);
  const [seenUrlQuery, setSeenUrlQuery] = useState(urlQuery);
  if (urlQuery !== seenUrlQuery) {
    setSeenUrlQuery(urlQuery);
    if (urlQuery !== committed) {
      setCommitted(urlQuery);
      setValue(urlQuery);
    }
  }

  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  useEffect(() => () => clearTimeout(timer.current), []);

  const commit = (text: string) => {
    clearTimeout(timer.current);
    // Read the live URL: the view may have changed while the debounce was pending.
    const params = new URLSearchParams(window.location.search);
    const query = text.trim() ? text : '';
    if ((params.get('q') ?? '') === query) return;
    if (query) {
      params.set('q', query);
    } else {
      params.delete('q');
    }
    setCommitted(query);
    const search = params.toString();
    router.replace(search ? `/?${search}` : '/');
  };

  const handleChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const text = e.target.value;
    setValue(text);
    clearTimeout(timer.current);
    timer.current = setTimeout(() => commit(text), DEBOUNCE_MS);
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'Enter') {
      commit(value);
      onSubmit?.();
    }
  };

  return (
    <div className="relative">
      <Search aria-hidden="true" className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-muted-foreground" />
      <Input
        placeholder="Search"
        aria-label="Search tasks"
        value={value}
        onChange={handleChange}
        onKeyDown={handleKeyDown}
        className="pl-9 text-ui"
      />
    </div>
  );
}
