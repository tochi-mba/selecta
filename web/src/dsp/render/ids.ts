/** Who rendered and measured a transition on this device, kept apart from the DSP so a page can
 * name it without loading the renderer. docs/engineering/device-render.md lists them.
 *
 * A result names the renderer and the stretcher together, as `web-render-1+wsola-stretch-v1`:
 * the stretcher is the one stage that cannot match the Desktop's (Rubber Band), so a clip made
 * with another stretcher is a different implementation. Bump the renderer's id when any stage
 * changes what it returns. */

/** The port of render(), in_context(), audit() and the repair rule (web/src/dsp/render/). */
export const RENDER_IMPLEMENTATION = 'web-render-1';

/** Signalsmith Stretch as the warp stretcher, with `render.device_stretch` on (warpSignalsmith.ts). */
export const SIGNALSMITH_WARP_ID = 'signalsmith-stretch-1.3.2-warp-v1';

/** `POCKET_REACH`: seconds each way the pocket nudge searches (render/engine.py); grids further
 * apart read as no lag, or lock onto a wrong peak nearby (T-20261204-d98f). */
export const POCKET_REACH = 0.02;
/** `POCKET_REACH_WIDE`: with `render.pocket_reach` on, as far as the beat check and duck reach. */
export const POCKET_REACH_WIDE = 0.045;
/** Named after the renderer in a clip made with the wider reach, so a clip kept with one reach is
 * never served as the other's. */
export const POCKET_WIDE_ID = 'pocket-reach-45ms';

/** The renderer's id as a clip names it: `RENDER_IMPLEMENTATION`, and `POCKET_WIDE_ID` when the
 * nudge searched further than `POCKET_REACH`. */
export const rendererId = (pocketReach: number = POCKET_REACH): string =>
  (pocketReach === POCKET_REACH ? RENDER_IMPLEMENTATION : `${RENDER_IMPLEMENTATION}+${POCKET_WIDE_ID}`);

/** The Python script schema it reads (`script_json.SCHEMA_VERSION`). */
export const SCRIPT_SCHEMA = 1;
