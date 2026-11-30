import { useEffect, useSyncExternalStore } from 'react';
import { countOf } from '../ui/format';
import './statusLine.css';

// cloud.status_line: the notices above a page never move it. Ongoing work (uploads, checking
// music, an open room) is a chip in the top bar; a notice that needs a decision floats as one line
// under the bar, over the page, and can be set aside; what waits behind it is counted here, in the
// top bar, by `StatusNotes`. NoticeStack.tsx (in `line` mode) publishes the count and reads whether
// the waiting notes are shown, through this small store, because the two sit in different parts
// of the frame (the bar and the banner slot).

type Tally = { waiting: number; open: boolean };
let tally: Tally = { waiting: 0, open: false };
const listeners = new Set<() => void>();
const tell = () => { for (const listener of listeners) listener(); };

export function setNoticeTally(next: Partial<Tally>): void {
  const merged = { ...tally, ...next };
  // nothing waiting: nothing to show either
  if (merged.waiting === 0) merged.open = false;
  if (merged.waiting === tally.waiting && merged.open === tally.open) return;
  tally = merged;
  tell();
}

export function useNoticeTally(): Tally {
  return useSyncExternalStore((listener) => { listeners.add(listener); return () => { listeners.delete(listener); }; }, () => tally, () => tally);
}

/** The count in the top bar of the notes set aside or waiting behind the one line; pressing it
 * shows them all, over the page. Draws nothing with none. */
export function StatusNotes() {
  const { waiting, open } = useNoticeTally();
  if (!waiting) return null;
  return (
    <button type="button" className="status-notes" aria-expanded={open} onClick={() => setNoticeTally({ open: !open })} data-testid="status-notes">
      {open ? `Hide ${countOf(waiting, 'note')}` : countOf(waiting, 'note')}
    </button>
  );
}

/** Marks the page root while the line is on, so the notice stack floats instead of stacking. */
export function useStatusLine(on: boolean): void {
  useEffect(() => {
    if (!on) return undefined;
    const root = document.documentElement;
    root.dataset.statusLine = 'on';
    return () => { delete root.dataset.statusLine; setNoticeTally({ waiting: 0 }); };
  }, [on]);
}
