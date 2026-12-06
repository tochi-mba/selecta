import { useEffect, useState } from 'react';
import { copyPlace } from '../copy';
import { useFlag } from '../flags';
import { above, below } from '../styles/breakpoints';

/** How the editor is laid out for the window it is in (editor.phone_layout):
 *  - `sheet`: one column; an opened song or transition rises from the bottom (a phone, up to 640px)
 *  - `panes`: the list and the opened song or transition side by side (wider than 640px, or a phone
 *    on its side, under 500px tall)
 *  - `classic`: the editor as it was: the flag is off, or the transition inspector is on. The local
 *    app keeps it at every size: it renders every transition and keeps its Arrange, Story and Detail
 *    views, its inspector, Studio and their small-screen promises (a narrow window, 400% zoom). A
 *    browser mix (Cloud) has the inspector once this device has made transitions
 *    (cloud/browserFlags.ts), and still gets the sheet when upright, so its songs stay above the fold.
 * Decided by the window's size and the app it is in, never by which device it is. */
export type EditorLayout = 'sheet' | 'panes' | 'classic';

export const COMPACT = `${below('phone')} and (min-height: 500px)`;
export const SHORT = '(max-height: 499px)';
/** where the classic editor already puts its inspector beside the timeline */
export const WIDE = above('laptop');
export const NARROWER = below('laptop');

function matches(query: string): boolean {
  return typeof window.matchMedia === 'function' && window.matchMedia(query).matches;
}

export function layoutFor(inspector: boolean, cloud = copyPlace() === 'cloud'): EditorLayout {
  // A browser mix on an upright phone gets the bottom-sheet PhoneEditor so its songs stay above the
  // fold (37d4c559), inspector or not; the local app's classic editor keeps every action there.
  if (matches(COMPACT) && (cloud || !inspector)) return 'sheet';
  if (inspector) return 'classic';
  // Each layout needs its own query to say yes, so no answer at all (a test page, an old browser, a
  // stub that answers no to everything) keeps the editor as it was.
  if (matches(SHORT) || matches(NARROWER) || matches(WIDE)) return 'panes';
  return 'classic';
}

export function useEditorLayout(): EditorLayout {
  const on = useFlag('editor.phone_layout');
  const inspector = useFlag('seam_inspector');
  const [layout, setLayout] = useState<EditorLayout>(() => (on ? layoutFor(inspector) : 'classic'));
  useEffect(() => {
    if (!on) {
      setLayout('classic');
      return undefined;
    }
    const update = () => setLayout(layoutFor(inspector));
    update();
    if (typeof window.matchMedia !== 'function') return undefined;
    const lists = [COMPACT, SHORT, NARROWER, WIDE].map((query) => window.matchMedia(query));
    for (const list of lists) list.addEventListener?.('change', update);
    return () => { for (const list of lists) list.removeEventListener?.('change', update); };
  }, [on, inspector]);
  return layout;
}
