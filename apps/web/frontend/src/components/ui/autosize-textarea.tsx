'use client';

import { ComponentProps, useEffect, useLayoutEffect, useRef } from 'react';
import { cn } from '@/lib/utils';

function fitToContent(el: HTMLTextAreaElement) {
  el.style.height = 'auto';
  el.style.height = `${el.scrollHeight}px`;
}

/**
 * A controlled textarea that is always as tall as its content (no scrollbar,
 * no manual resize). Set the smallest height with a `min-h-*` class. It
 * re-measures when the value changes and when its width changes.
 */
export function AutosizeTextarea({ className, value, ...props }: ComponentProps<'textarea'>) {
  const ref = useRef<HTMLTextAreaElement>(null);

  useLayoutEffect(() => {
    if (ref.current) fitToContent(ref.current);
  }, [value]);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    let lastWidth = el.clientWidth;
    const observer = new ResizeObserver(() => {
      // Only a width change re-wraps the text; ignore the height changes made here.
      if (el.clientWidth !== lastWidth) {
        lastWidth = el.clientWidth;
        fitToContent(el);
      }
    });
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  return (
    <textarea
      ref={ref}
      rows={1}
      value={value}
      className={cn('resize-none overflow-hidden', className)}
      {...props}
    />
  );
}
