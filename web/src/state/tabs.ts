/** Two tabs playing at once would sound terrible, so the tab that starts playing takes the sound and
 * the others pause and say why. Nothing's lost: pressing play there takes it back. */

const tab = `${Date.now()}-${Math.random().toString(36).slice(2)}`;
let channel: BroadcastChannel | null = null;

function open(): BroadcastChannel | null {
  if (channel || typeof BroadcastChannel === 'undefined') return channel;
  channel = new BroadcastChannel('selecta-audio');
  return channel;
}

/** `kind` (ADR-0475 F44): the mix, or a preview; a preview pauses the mix in every other tab, a
 * mix start in the Cloud shell only stops previews (which tab plays the mix is audioTab.ts's). */
export type TabSound = 'mix' | 'preview';

export function sayThisTabIsPlaying(kind: TabSound = 'mix') {
  open()?.postMessage({ playing: tab, kind });
}

export function whenAnotherTabPlays(handle: (kind: TabSound) => void): () => void {
  const line = open();
  if (!line) return () => {};
  const listen = (event: MessageEvent) => {
    if (event.data?.playing && event.data.playing !== tab) handle(event.data.kind === 'preview' ? 'preview' : 'mix');
  };
  line.addEventListener('message', listen);
  return () => line.removeEventListener('message', listen);
}
