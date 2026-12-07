import { flagOn } from '../flags';

/** A browser drawing the page without a graphics card (a computer with none, a remote desktop, a
 * virtual machine) pays for every blur by hand: opening the command palette, which blurs the whole
 * window behind it, took 400 to 530 ms of drawing on such a machine (P0136 trace, 7 Dec 2026). On
 * one, <html data-paint="software"> is set and the sheets leave out see-through blurs; the scrim's
 * own colour still dims the page. The browser's own test is asked: WebGL with
 * `failIfMajorPerformanceCaveat` refuses when only software drawing is on offer, and a browser
 * with no WebGL at all is treated the same. Part of `app.auto_low_motion`. */
export function markSoftwarePaint(): () => void {
  if (typeof document === 'undefined' || !flagOn('app.auto_low_motion')) return () => {};
  const root = document.documentElement;
  if (drawsInSoftware()) root.dataset.paint = 'software';
  return () => { delete root.dataset.paint; };
}

function drawsInSoftware(): boolean {
  try {
    const canvas = document.createElement('canvas');
    const gl = canvas.getContext('webgl', { failIfMajorPerformanceCaveat: true });
    if (!gl) return true;
    // give the context back at once, so the check holds none of the browser's few WebGL slots
    gl.getExtension('WEBGL_lose_context')?.loseContext();
    return false;
  } catch {
    // a browser that throws here cannot draw WebGL with a graphics card either
    return true;
  }
}
