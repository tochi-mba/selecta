import { useEffect, useRef, useState } from 'react';
import type { StatusKind } from '../../ui/controls';
import { labelOf, type ReadyBook } from './uploadStages';
import { Row } from './UploadList';
import type { UploadItem } from './uploadRunState';

// Every song of a run, one by one (`cloud.upload_pipeline`), drawn a screenful at a time so a list
// of 5,000 or more scrolls as smoothly as one of fifty: every row is one height, only the rows in
// view (and a few either side) are drawn, and the rest of the frame is empty space of the right
// size, so the scrollbar is honest. Each drawn row says its place in the whole for a screen reader.

/** One row's height in pixels; the stylesheet holds every row of this list to it. */
export const EVERY_ROW = 88;
/** Rows drawn beyond each edge of the frame, so a fast scroll never shows a blank. */
const OVERSCAN = 8;
/** The frame's height before it has been measured: about eight rows. */
const FIRST_HEIGHT = EVERY_ROW * 8;

/** Where an added song's analysis is, said in the row in place of "Added". */
function readyStatus(item: UploadItem, book: ReadyBook | null): { kind: StatusKind; words: string } | undefined {
  if (item.state !== 'added' || !item.asset || !book) return undefined;
  switch (book.get(item.asset)?.state) {
    case 'ready': return { kind: 'ready', words: 'Ready to mix' };
    case 'failed': return { kind: 'needs-action', words: 'Not analysed' };
    case 'too_long': return { kind: 'unavailable', words: 'Over 30 minutes' };
    default: return { kind: 'working', words: 'Analysing' };
  }
}

/** Which rows to draw for a frame scrolled to `top` and `height` tall. */
export function windowOf(count: number, top: number, height: number): { first: number; last: number } {
  const first = Math.max(0, Math.floor(top / EVERY_ROW) - OVERSCAN);
  const last = Math.min(count, Math.ceil((top + height) / EVERY_ROW) + OVERSCAN);
  return { first, last: Math.max(first, last) };
}

export function UploadEvery({ items, book, scope }: { items: readonly UploadItem[]; book: ReadyBook | null; scope: string }) {
  const frame = useRef<HTMLDivElement>(null);
  const [top, setTop] = useState(0);
  const [height, setHeight] = useState(FIRST_HEIGHT);
  useEffect(() => {
    const node = frame.current;
    if (!node) return undefined;
    setHeight(node.clientHeight || FIRST_HEIGHT);
    if (typeof ResizeObserver === 'undefined') return undefined;
    const watch = new ResizeObserver(() => setHeight(node.clientHeight || FIRST_HEIGHT));
    watch.observe(node);
    return () => watch.disconnect();
  }, []);
  const { first, last } = windowOf(items.length, top, height);
  const drawn = items.slice(first, last);
  return (
    // the frame scrolls; the list inside it is as tall as every row would be, with the rows out of
    // view stood in for by its padding
    <div
      ref={frame}
      className="up-list up-every-frame"
      // focusable, so the list scrolls from the keyboard
      tabIndex={0}
      onScroll={(event) => setTop(event.currentTarget.scrollTop)}
    >
      <ul className="up-every-list" aria-label="Every song in this upload" style={{ paddingBlockStart: first * EVERY_ROW, paddingBlockEnd: (items.length - last) * EVERY_ROW }}>
        {drawn.map((item, index) => (
          <Row key={item.id} item={item} scope={scope} idle={false} label={labelOf(item, book)} status={readyStatus(item, book)} posinset={first + index + 1} setsize={items.length} />
        ))}
      </ul>
    </div>
  );
}
