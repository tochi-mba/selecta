import { useEffect, useState } from 'react';
import { flagOn } from '../flags';
import { lucy } from './client';
import { serializePageContext, type LucyPageContext } from './pageStarters';

/** "Ask Lucy here" buttons (flag `lucy.page_hooks`). The server decides which hooks a page shows,
 * one closed question each behind a gate that shows nothing when unsure (`src/selecta/lucy/hooks.py`);
 * the page words them here, with the names it already shows. A hook only fills Lucy's drawer: nothing
 * is sent until the person sends it. */

export type HookWords = { label: string; prompt: string };

export function hookWords(id: string, ctx: LucyPageContext): HookWords | null {
  const picked = ctx.selectedSongIds?.length ?? 0;
  switch (id) {
    case 'listen_steer':
      return { label: 'Steer what’s next', prompt: 'Keep the song playing now and lift the energy over the next few songs, with smooth steps.' };
    case 'listen_bridge':
      return {
        label: ctx.nextSongTitle ? `Smooth into ${ctx.nextSongTitle}` : 'Smooth the next transition',
        prompt: 'Look at the next transition in this mix and find a bridge song from my library if it is rough.',
      };
    case 'edit_seam':
      return typeof ctx.selectedSeamIndex === 'number'
        ? {
          label: `Ask about transition ${ctx.selectedSeamIndex}`,
          prompt: `Look at transition ${ctx.selectedSeamIndex} in this mix. Is it rough, and which song from my library would bridge it?`,
        }
        : null;
    case 'edit_audit':
      return { label: 'Check every transition', prompt: 'Check every transition in this mix and tell me which ones need work, with a song to try for each.' };
    case 'library_sequence':
      return picked >= 2
        ? { label: `Order ${picked} selected`, prompt: `Put my ${picked} selected songs in the smoothest order and propose them as a mix.` }
        : null;
    case 'library_tidy':
      return { label: 'What needs tidying?', prompt: 'Check my library for songs marked never play, set aside, or kept nowhere that plays, and tell me what to tidy.' };
    case 'rooms_weave':
      return {
        label: (ctx.waitingRequests ?? 0) > 0 ? `Weave in ${ctx.waitingRequests} requests` : 'Weave in requests',
        prompt: 'Weave the waiting requests in this room into the mix after the song playing now, in a smooth order.',
      };
    case 'rooms_energy':
      return { label: 'Keep the energy up', prompt: 'Keep the room’s energy up: propose the next few songs after the one playing now, each a small lift.' };
    default:
      return null;
  }
}

const cache = new Map<string, string[]>();

/** The hooks this page shows, by id; none while Lucy is off for the page, or when asking fails. */
export function useLucyHooks(ctx: LucyPageContext | null, available: boolean): string[] {
  const body = ctx ? serializePageContext(ctx) : undefined;
  const key = body ? JSON.stringify(body) : '';
  const [ids, setIds] = useState<string[]>(() => cache.get(key) ?? []);
  useEffect(() => {
    if (!available || !key || !flagOn('lucy.page_hooks')) {
      setIds([]);
      return undefined;
    }
    const kept = cache.get(key);
    if (kept) {
      setIds(kept);
      return undefined;
    }
    let live = true;
    const timer = window.setTimeout(() => {
      lucy.hooks(body).then((answer) => {
        const found = Array.isArray(answer?.hooks) ? answer.hooks.filter((one): one is string => typeof one === 'string') : [];
        if (cache.size > 100) cache.clear();
        cache.set(key, found);
        if (live) setIds(found);
      }).catch(() => {
        if (live) setIds([]);
      });
    }, 250);
    return () => {
      live = false;
      window.clearTimeout(timer);
    };
    // the key carries everything the body says
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [available, key]);
  return ids;
}

/** For tests: forget the hooks asked for so far. */
export function forgetHooks(): void {
  cache.clear();
}
