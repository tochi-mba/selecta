import { useLayoutEffect, useRef, useState, type ReactNode } from 'react';
import { countOf } from '../ui/format';
import { Icon } from '../ui/Icon';
import { setNoticeTally, useNoticeTally } from './StatusNotes';

/** The kinds of notice above a Cloud page, most pressing first. */
export const NOTICE_GROUPS = ['blocking', 'playback', 'progress', 'info'] as const;
export type NoticeGroup = (typeof NOTICE_GROUPS)[number];
export type NoticeGroups = Partial<Record<NoticeGroup, ReactNode>>;

/** cloud.page_layout: the notices above a Cloud page, one open at a time.
 *
 * Each notice stays a direct child of the shell's banner stack, so it keeps its own look; hidden
 * marks say which group the notices after them belong to. The first notice of the most pressing
 * group is open (`data-notice-expanded`), progress chips share one row, and the rest fold behind
 * one "2 more notes" button. A notice component decides for itself whether it draws anything, so
 * the stack reads what was really drawn, after every change, rather than guessing from props.
 *
 * cloud.status_line (`line`): the stack floats over the page instead of pushing it down. The open
 * notice is one line under the top bar with a button that sets it aside; the folded and set-aside
 * notes are counted in the top bar (StatusNotes.tsx), which shows them on a press. Progress goes to
 * the top bar as chips, so it is not passed here. A note set aside comes back if it goes away and
 * returns (the connection lost a second time is news again). */
export function NoticeStack({ line = false, ...groups }: NoticeGroups & { line?: boolean }) {
  const first = useRef<HTMLElement>(null);
  const more = useRef<HTMLButtonElement>(null);
  const aside = useRef(new WeakSet<Element>());
  const expandedNow = useRef<HTMLElement | null>(null);
  const arrangeNow = useRef<() => void>(() => undefined);
  const [folded, setFolded] = useState(0);
  const [hasOpen, setHasOpen] = useState(false);
  const [ownOpen, setOwnOpen] = useState(false);
  const shared = useNoticeTally();
  const open = line ? shared.open : ownOpen;
  useLayoutEffect(() => {
    const box = first.current?.parentElement;
    if (!box) return undefined;
    const arrange = () => {
      let group: string | null = null;
      let expanded: HTMLElement | null = null;
      let count = 0;
      for (const child of Array.from(box.children) as HTMLElement[]) {
        const mark = child.dataset.noticeMark;
        if (mark) { group = mark === 'end' ? null : mark; continue; }
        if (!group || child === more.current || child.dataset.noticeAside !== undefined) continue;
        delete child.dataset.noticeExpanded;
        delete child.dataset.noticeFolded;
        delete child.dataset.noticeChip;
        if (child.hidden) { aside.current.delete(child); continue; }
        if (group === 'progress') child.dataset.noticeChip = '';
        else if (!expanded && !aside.current.has(child)) { child.dataset.noticeExpanded = ''; expanded = child; }
        else { child.dataset.noticeFolded = ''; count += 1; }
      }
      expandedNow.current = expanded;
      setHasOpen(expanded !== null);
      setFolded(count);
    };
    arrangeNow.current = arrange;
    arrange();
    // what a notice draws changes without this component rendering again
    const watch = new MutationObserver(arrange);
    watch.observe(box, { childList: true, subtree: true, attributes: true, attributeFilter: ['hidden'] });
    return () => watch.disconnect();
  }, []);
  useLayoutEffect(() => { if (folded === 0) setOwnOpen(false); }, [folded]);
  useLayoutEffect(() => { if (line) setNoticeTally({ waiting: folded }); }, [line, folded]);
  useLayoutEffect(() => () => { if (line) setNoticeTally({ waiting: 0 }); }, [line]);
  const setAside = () => {
    if (expandedNow.current) aside.current.add(expandedNow.current);
    arrangeNow.current();
  };
  const mark = (group: NoticeGroup | 'end') => <i hidden data-notice-mark={group} ref={group === 'blocking' ? first : undefined} />;
  return (
    <>
      {mark('blocking')}{groups.blocking}
      {mark('playback')}{groups.playback}
      {mark('progress')}{groups.progress}
      {mark('info')}{groups.info}
      {!line && folded > 0 && (
        <button ref={more} type="button" className="notice-more" aria-expanded={open} onClick={() => setOwnOpen((was) => !was)}>
          {open ? `Hide ${countOf(folded, 'note')}` : countOf(folded, 'more note')}
        </button>
      )}
      {line && hasOpen && (
        <button type="button" className="notice-aside" data-notice-aside="" aria-label="Set this note aside" title="Set this note aside" onClick={setAside}>
          <Icon name="close" size="toolbar" />
        </button>
      )}
      {line && open && <i hidden data-notice-open="" />}
      {mark('end')}
      {/* the count is said when it changes, whether or not the button has focus */}
      <span className="visually-hidden notice-live" role="status">{folded > 0 && !open ? countOf(folded, line ? 'note waiting' : 'more note') : ''}</span>
    </>
  );
}
