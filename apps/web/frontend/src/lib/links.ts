/** A piece of text: either plain text or an http(s) URL found in it. */
export interface TextSegment {
  text: string;
  /** Set when the segment is a link. */
  href?: string;
}

// Only http(s): anything else (javascript:, data:, ...) stays plain text.
const URL_PATTERN = /https?:\/\/[^\s<>"']+/gi;
// Punctuation that usually ends the sentence around a URL rather than the URL itself.
const TRAILING_PUNCTUATION = /[.,;:!?…»”’]+$/;

/** Drop a closing bracket only when the URL has no matching opening one, as in "(see https://x.y/z)". */
function trimUrl(url: string): string {
  let trimmed = url.replace(TRAILING_PUNCTUATION, '');
  for (const [open, close] of [['(', ')'], ['[', ']']]) {
    while (trimmed.endsWith(close) && trimmed.split(close).length > trimmed.split(open).length) {
      trimmed = trimmed.slice(0, -1).replace(TRAILING_PUNCTUATION, '');
    }
  }
  return trimmed;
}

/** Split text into plain and link segments. Concatenating the segments gives the text back. */
export function splitLinks(text: string): TextSegment[] {
  const segments: TextSegment[] = [];
  let cursor = 0;
  for (const match of text.matchAll(URL_PATTERN)) {
    const url = trimUrl(match[0]);
    if (!URL.canParse(url)) continue;
    const start = match.index;
    if (start > cursor) segments.push({ text: text.slice(cursor, start) });
    segments.push({ text: url, href: url });
    cursor = start + url.length;
  }
  if (cursor < text.length) segments.push({ text: text.slice(cursor) });
  return segments;
}

/** The URLs found in a text, in order. */
export function extractLinks(text: string): string[] {
  return [...new Set(splitLinks(text).flatMap((segment) => (segment.href ? [segment.href] : [])))];
}
