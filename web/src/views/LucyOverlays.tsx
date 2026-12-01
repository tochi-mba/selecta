import { Suspense } from 'react';
import { useLucyHost } from '../lucy/LucyHost';
import { lazyPage as lazy } from '../ui/staleBuild';

const LucyBooth = lazy(() => import('./LucyBooth').then((m) => ({ default: m.LucyBooth })));
const LucyDrawer = lazy(() => import('./LucyDrawer').then((m) => ({ default: m.LucyDrawer })));
const LucySpotlight = lazy(() => import('./LucySpotlight').then((m) => ({ default: m.LucySpotlight })));

/** Global Lucy overlays mounted once above routes in App and CloudShell.
 * Lazy-loaded on demand so users who do not open Lucy pay zero JS cost on initial boot. */
export function LucyOverlays() {
  const host = useLucyHost();
  if (!host || host.mode === 'closed') return null;
  return (
    <Suspense fallback={null}>
      {host.mode === 'drawer' && <LucyDrawer />}
      {host.mode === 'spotlight' && <LucySpotlight />}
      {host.mode === 'booth' && <LucyBooth />}
    </Suspense>
  );
}
