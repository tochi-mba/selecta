import { useEffect } from 'react';
import type { MixData } from './api';
import { App } from './App';
import { bindServerArt } from './media/serverArt';
import { watchLowPower } from './ui/lowPower';

/** The local app as RuntimeApp starts it: App, plus what only the running app binds once at its
 * root. Tests render App on its own, so neither binding runs there. */
export function LocalRoot({ initialMix }: { initialMix: MixData | null }) {
  // Lower decorative motion on a device that can't keep up.
  useEffect(() => watchLowPower(), []);
  // ADR-0478 FL-0478-02: this computer reads each song's own cover from its file and serves it, so
  // the cover ladder asks here (only while library.art_embedded is on).
  useEffect(() => bindServerArt((songId) => `/api/songs/${songId}/art`), []);
  return <App initialMix={initialMix} />;
}
