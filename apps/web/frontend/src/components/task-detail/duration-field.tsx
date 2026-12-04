'use client';

import { useState } from 'react';
import { Clock } from 'lucide-react';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { formatMinutes } from '@/lib/format';

const DURATION_PRESETS_MINUTES = [15, 30, 60, 120, 180];

interface DurationFieldProps {
  /** Estimated minutes; null for none. */
  duration: number | null;
  /** Called only with a value that differs from `duration`. */
  onChange: (minutes: number | null) => void;
}

/** The estimated duration of a task: presets and a field for any number of minutes. */
export function DurationField({ duration, onChange }: DurationFieldProps) {
  // What is being typed into the minutes field; null shows the saved duration
  const [durationDraft, setDurationDraft] = useState<string | null>(null);
  const [open, setOpen] = useState(false);
  const durationInput = durationDraft ?? (duration ? String(duration) : '');

  const handleDurationChange = (minutes: number | null) => {
    setDurationDraft(null);
    if (minutes !== duration) onChange(minutes);
  };

  const commitDurationDraft = () => {
    if (durationDraft === null) return;
    const parsed = parseInt(durationDraft, 10);
    if (durationDraft === '') {
      handleDurationChange(null);
    } else if (!isNaN(parsed) && parsed > 0) {
      handleDurationChange(parsed);
    } else {
      setDurationDraft(null);
    }
  };

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <button className="flex items-center gap-2 text-ui w-full text-left cursor-pointer">
          <Clock className="h-4 w-4 text-ink-subtle" />
          <span className={duration ? 'text-ink' : 'text-ink-subtle'}>
            {duration ? formatMinutes(duration) : 'No duration'}
          </span>
        </button>
      </PopoverTrigger>
      <PopoverContent className="w-auto p-0" align="start">
        <div className="p-2 border-b space-y-1">
          {DURATION_PRESETS_MINUTES.map((m) => (
            <button
              key={m}
              className="w-full text-left px-3 py-1.5 text-sm rounded hover:bg-gray-100 cursor-pointer"
              onClick={() => {
                handleDurationChange(m);
                setOpen(false);
              }}
            >
              {formatMinutes(m)}
            </button>
          ))}
          {duration && (
            <button
              className="w-full text-left px-3 py-1.5 text-sm rounded hover:bg-gray-100 text-gray-500 cursor-pointer"
              onClick={() => {
                handleDurationChange(null);
                setOpen(false);
              }}
            >
              No duration
            </button>
          )}
        </div>
        <div className="p-2">
          <div className="flex items-center gap-1">
            <input
              type="text"
              value={durationInput}
              onChange={(e) => setDurationDraft(e.target.value)}
              onBlur={commitDurationDraft}
              onKeyDown={(e) => {
                if (e.key !== 'Enter') return;
                commitDurationDraft();
                setOpen(false);
              }}
              placeholder="minutes"
              aria-label="Duration in minutes"
              className="w-20 px-2 py-1 text-sm border border-gray-200 rounded focus:outline-none focus:border-gray-400"
            />
            <span className="text-xs text-gray-500">min</span>
          </div>
        </div>
      </PopoverContent>
    </Popover>
  );
}
