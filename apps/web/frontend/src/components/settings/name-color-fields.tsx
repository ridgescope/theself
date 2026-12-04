'use client';

import { useState } from 'react';

export const iconButton =
  'flex h-7 w-7 shrink-0 items-center justify-center rounded text-ink-subtle hover:bg-surface-hover hover:text-ink cursor-pointer disabled:cursor-not-allowed disabled:opacity-30';
export const textInput =
  'h-[32px] min-w-0 flex-1 rounded-[5px] border border-hairline-strong px-2 text-body text-ink placeholder:text-ink-faint focus:border-ink-subtle focus:outline-none';
export const colorInput = 'h-7 w-7 shrink-0 cursor-pointer rounded border border-hairline-strong bg-white p-0.5';

interface Named {
  name: string;
  color: string;
}

/** The colour of a status or a label. The picker reports every step of a drag: the colour is saved when the picker is left. */
export function ColorField({ item, onRecolor }: { item: Named; onRecolor: (color: string) => void }) {
  const [draft, setDraft] = useState<string | null>(null);

  return (
    <input
      type="color"
      aria-label={`Colour of ${item.name}`}
      value={draft ?? item.color}
      onChange={(e) => setDraft(e.target.value)}
      onBlur={() => {
        if (draft && draft !== item.color) onRecolor(draft);
        setDraft(null);
      }}
      className={colorInput}
    />
  );
}

/** The name of a status or a label, edited in place: saved on Enter or on leaving the field, put back on Escape. */
export function NameField({ item, onRename }: { item: Named; onRename: (name: string) => void }) {
  const [draft, setDraft] = useState<string | null>(null);
  const commit = () => {
    const next = draft?.trim();
    if (next && next !== item.name) onRename(next);
    setDraft(null);
  };

  return (
    <input
      aria-label={`Name of ${item.name}`}
      value={draft ?? item.name}
      maxLength={100}
      onChange={(e) => setDraft(e.target.value)}
      onBlur={commit}
      onKeyDown={(e) => {
        if (e.key === 'Enter') {
          // Not a submit of a form this field may sit in
          e.preventDefault();
          e.currentTarget.blur();
        }
        if (e.key === 'Escape') {
          setDraft(null);
          e.stopPropagation();
        }
      }}
      className={textInput}
      style={{ color: item.color }}
    />
  );
}
