import { flushSync } from 'react-dom';
import { feelOn } from '../feel/root';
import { prefs, setPrefs, type Prefs } from '../state/prefs';

type TransitionDocument = Document & { startViewTransition?: (update: () => void) => { finished?: Promise<unknown> } | undefined };

/**
 * Choose comfortable or compact rows as one change of look, not a jump (T-20261125-7004, ADR-0477
 * plan 3.2): the page as it was fades into the page as it is by a view transition, the way choosing
 * a theme spreads the new colours from the theme button (shell/Shell.tsx useThemeReveal). The
 * change is flushed inside the transition, so the new rows are what it captures. With the feel's
 * motion off, without the API, or while a page or theme transition is running, rows change at once.
 */
export function chooseDensity(density: Prefs['density']) {
  if (prefs().density === density) return;
  const change = () => setPrefs({ density });
  const doc = document as TransitionDocument;
  const root = document.documentElement;
  const busy = root.dataset.nav !== undefined || root.dataset.themeReveal !== undefined || root.dataset.densityMorph !== undefined;
  if (busy || !feelOn('motion') || typeof doc.startViewTransition !== 'function') {
    change();
    return;
  }
  const done = () => { delete root.dataset.densityMorph; };
  root.dataset.densityMorph = '';
  try {
    const finished = doc.startViewTransition(() => flushSync(change))?.finished;
    if (finished) finished.then(done, done);
    else done();
  } catch {
    // a browser that refuses still gets the rows it asked for
    done();
    change();
  }
}
