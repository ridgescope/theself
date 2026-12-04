'use client';

import { useMemo, useRef, useState } from 'react';
import { Plus, Tag, X } from 'lucide-react';
import { SquareCheckbox } from '@/components/task';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { Label } from '@/types';

interface LabelsFieldProps {
  /** The labels the task can carry, in the order they are listed. */
  labels: Label[];
  /** The labels the task has, as the task itself says them: shown before `labels` has loaded. */
  selected: Pick<Label, 'id' | 'name' | 'color'>[];
  onToggle: (labelId: string) => void;
}

/** The labels of a task: a searchable list of checkboxes in a popover, and the chosen ones as removable pills. */
export function LabelsField({ labels, selected, onToggle }: LabelsFieldProps) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState('');
  const headingRef = useRef<HTMLButtonElement>(null);

  const filteredLabels = useMemo(() => {
    if (!query.trim()) return labels;
    return labels.filter((label) => label.name.toLowerCase().includes(query.toLowerCase()));
  }, [labels, query]);
  const selectedIds = selected.map((label) => label.id);

  const changeOpen = (next: boolean) => {
    setOpen(next);
    if (!next) setQuery('');
  };

  return (
    <div>
      <Popover open={open} onOpenChange={changeOpen}>
        <div className="flex items-center justify-between mb-1.5">
          {/* Opens the popover too, but is not its trigger: the popover has one, the button next to
              it, which it is placed at and gives focus back to */}
          <button
            ref={headingRef}
            type="button"
            aria-haspopup="dialog"
            aria-expanded={open}
            onClick={() => changeOpen(!open)}
            className="text-caption text-ink-muted hover:text-ink transition-colors cursor-pointer"
          >
            Labels
          </button>
          <PopoverTrigger asChild>
            <button
              type="button"
              aria-label="Add label"
              className="h-5 w-5 flex items-center justify-center text-ink-subtle hover:text-ink transition-colors cursor-pointer"
            >
              <Plus aria-hidden="true" className="h-4 w-4" />
            </button>
          </PopoverTrigger>
        </div>
        <PopoverContent
          className="w-[250px] p-0"
          align="start"
          // A press on the heading is its own toggle, not a press outside that closes the popover first
          onInteractOutside={(event) => {
            if (headingRef.current?.contains(event.target as Node)) event.preventDefault();
          }}
        >
          <div className="p-2 border-b">
            <input
              type="text"
              placeholder="Type a label"
              aria-label="Filter labels"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              className="w-full px-2 py-1.5 text-ui border border-gray-200 rounded focus:outline-none focus:border-gray-400"
              autoFocus
            />
          </div>
          <div className="max-h-[300px] overflow-y-auto py-1">
            {filteredLabels.map((label) => {
              const isSelected = selectedIds.includes(label.id);
              return (
                // A label wrapping a checkbox: the whole row toggles it, with no nested controls.
                <label
                  key={label.id}
                  className="w-full flex items-center justify-between px-3 py-2 hover:bg-gray-50 transition-colors cursor-pointer"
                >
                  <span className="flex min-w-0 items-center gap-2">
                    <Tag aria-hidden="true" className="h-4 w-4 shrink-0" style={{ color: label.color }} />
                    <span className="truncate text-ui text-ink">{label.name}</span>
                  </span>
                  <SquareCheckbox
                    checked={isSelected}
                    onCheckedChange={() => onToggle(label.id)}
                  />
                </label>
              );
            })}
            {filteredLabels.length === 0 && (
              <div className="px-3 py-2 text-ui text-ink-subtle">
                No labels found
              </div>
            )}
          </div>
        </PopoverContent>
      </Popover>
      {/* Selected labels as removable pills */}
      {selected.length > 0 && (
        <div className="flex flex-wrap gap-1.5 mt-1">
          {selected.map((label) => (
            <span
              key={label.id}
              className="inline-flex items-center gap-1 text-caption pl-2 pr-1 py-0.5 rounded"
              style={{ backgroundColor: label.color + '20', color: label.color }}
            >
              {label.name}
              <button
                type="button"
                onClick={() => onToggle(label.id)}
                aria-label={`Remove label ${label.name}`}
                className="h-4 w-4 flex items-center justify-center hover:bg-black/10 rounded transition-colors cursor-pointer"
              >
                <X aria-hidden="true" className="h-3 w-3" />
              </button>
            </span>
          ))}
        </div>
      )}
    </div>
  );
}
