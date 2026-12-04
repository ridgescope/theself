import { splitLinks } from '@/lib/links';
import { cn } from '@/lib/utils';

interface LinkifiedTextProps {
  text: string;
  linkClassName?: string;
}

/**
 * Text with its http(s) URLs rendered as links that open in a new tab.
 * Meant for text inside a clickable or draggable parent (a task row, a note
 * card): activating a link does not also trigger the parent.
 */
export function LinkifiedText({ text, linkClassName }: LinkifiedTextProps) {
  return (
    <>
      {splitLinks(text).map((segment, index) =>
        segment.href ? (
          <a
            key={index}
            href={segment.href}
            target="_blank"
            rel="noopener noreferrer"
            // Otherwise dragging by the link would drag the URL instead of the row.
            draggable={false}
            onClick={(e) => e.stopPropagation()}
            onKeyDown={(e) => e.stopPropagation()}
            className={cn(
              'underline decoration-ink-faint underline-offset-2 hover:text-brand hover:decoration-brand',
              'rounded-[2px] outline-none focus-visible:ring-2 focus-visible:ring-ring',
              linkClassName
            )}
          >
            {segment.text}
          </a>
        ) : (
          segment.text
        )
      )}
    </>
  );
}
