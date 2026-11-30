import { LucyBooth } from './LucyBooth';
import { LucyDrawer } from './LucyDrawer';
import { LucySpotlight } from './LucySpotlight';

/** Global Lucy overlays mounted once above routes in App and CloudShell. */
export function LucyOverlays() {
  return (
    <>
      <LucyDrawer />
      <LucySpotlight />
      <LucyBooth />
    </>
  );
}
