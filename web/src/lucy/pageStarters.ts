/**
 * Context-aware starter prompts and readable page labels for Lucy's ubiquitous entry points
 * (Header Pill, Spotlight Quick-Ask, Co-Pilot Drawer, and inline page hooks).
 */

export type LucySurface =
  | 'listen'
  | 'edit'
  | 'library'
  | 'rooms'
  | 'mixes'
  | 'harmonic'
  | 'workspace'
  | 'devices'
  | 'uploads'
  | 'account'
  | 'lucy';

export type LucyPageContext = {
  surface: LucySurface;
  /** Short human label shown in the context chip, e.g. "Listening: Onyebu Chi". */
  label: string;
  scopeKind?: 'current' | 'draft';
  draftId?: number;
  /** The mix this page shows, when it shows one (a Cloud mix id). */
  mixId?: string;
  playingSongId?: number;
  playingTitle?: string;
  playingIndex?: number;
  nextSongTitle?: string;
  nextSeamFaded?: boolean;
  nextSeamReason?: string;
  songsRemaining?: number;
  selectedSongIds?: number[];
  /** The transition the page points at, counted from 1: #N joins songs N and N + 1. */
  selectedSeamIndex?: number;
  roomId?: string;
  waitingRequests?: number;
  unbackedCount?: number;
};

export type StarterChip = {
  label: string;
  prompt: string;
};

export function startersFor(ctx: LucyPageContext | null): StarterChip[] {
  if (!ctx) {
    return [
      { label: 'Plan a 1-hour mix', prompt: 'Plan a 1-hour seamless mix from my library that builds energy naturally.' },
      { label: 'Audit my current mix', prompt: 'Audit my current mix for rough tempo or key jumps and suggest smoother transitions.' },
      { label: 'Find hidden gems', prompt: 'Find upbeat tracks in my library that fit together well and I have not used yet.' },
    ];
  }

  switch (ctx.surface) {
    case 'listen': {
      const chips: StarterChip[] = [];
      if (ctx.nextSeamFaded && ctx.nextSongTitle) {
        chips.push({
          label: `Bridge into ${ctx.nextSongTitle}`,
          prompt: `The next transition into ${ctx.nextSongTitle} is fading instead of beatmatching. Find a bridge song from my library so it blends smoothly.`,
        });
      } else {
        chips.push({
          label: 'Steer the next 30 min',
          prompt: 'Keep what is playing right now, then build the energy up over the next 30 minutes without rough jumps.',
        });
      }
      if ((ctx.songsRemaining ?? 99) <= 3) {
        chips.push({
          label: 'Extend this vibe +30 min',
          prompt: 'Add 30 more minutes to the end of this mix matching the feel of the last few songs, with no repeats.',
        });
      } else {
        chips.push({
          label: 'Smooth rough jumps ahead',
          prompt: 'Check the upcoming transitions in this mix and smooth out any rough tempo or key jumps.',
        });
      }
      chips.push({
        label: 'Drop slow tracks ahead',
        prompt: 'Keep the song playing now and swap out anything too slow in the rest of this mix for higher-energy tracks.',
      });
      return chips.slice(0, 3);
    }

    case 'edit':
      return [
        {
          label: typeof ctx.selectedSeamIndex === 'number' ? `Diagnose transition #${ctx.selectedSeamIndex}` : 'Audit all transitions',
          prompt:
            typeof ctx.selectedSeamIndex === 'number'
              ? `Look at transition ${ctx.selectedSeamIndex} in this mix. Why might it clash, and what song or bridge would blend cleaner?`
              : 'Audit every transition in this mix for large tempo gaps, key clashes, or energy dips, and propose fixes.',
        },
        { label: 'Fit to 45 minutes', prompt: 'Trim or reshape this mix so it runs close to 45 minutes while keeping its opening and closing vibe.' },
        { label: 'Smooth the pacing', prompt: 'Reorder the middle of this mix so the tempo and energy rise smoothly without jarring drops.' },
      ];

    case 'library': {
      const selected = ctx.selectedSongIds?.length ?? 0;
      const chips: StarterChip[] = [];
      if (selected >= 2) {
        chips.push({
          label: `Sequence ${selected} selected`,
          prompt: `Put my ${selected} selected songs into the smoothest harmonic and tempo order and propose them as a mix.`,
        });
        chips.push({
          label: `Build around ${selected} songs`,
          prompt: `Build a 45-minute mix anchored around my ${selected} selected songs, adding bridges where tempos are far apart.`,
        });
      } else {
        chips.push({
          label: 'Dig for hidden gems',
          prompt: 'Search my library for great warm-up tracks around 100 to 112 BPM that pair cleanly.',
        });
      }
      if ((ctx.unbackedCount ?? 0) > 0) {
        chips.push({
          label: `Clean up ${ctx.unbackedCount} unbacked`,
          prompt: 'Show me which songs in my library are kept nowhere, duplicated, or non-music so I can clean them up safely.',
        });
      } else {
        chips.push({
          label: 'Audit duplicates & storage',
          prompt: 'Check my library for duplicate songs, non-music files, or uploaded tracks already backed up on my device.',
        });
      }
      chips.push({
        label: 'Tell me my library DNA',
        prompt: 'Summarize the tempo range, keys, and top artists in my library, and point out any gaps.',
      });
      return chips.slice(0, 3);
    }

    case 'rooms':
      return [
        {
          label: (ctx.waitingRequests ?? 0) > 0 ? `Weave ${ctx.waitingRequests} waiting requests` : 'Weave guest requests',
          prompt: 'Look at the waiting guest requests in this room and sequence the best ones into the upcoming mix with smooth bridges.',
        },
        { label: 'Keep dancefloor energy up', prompt: 'Propose 6 crowd-pleasing tracks to keep the room energized after the next request.' },
        { label: 'Plan a wind-down finale', prompt: 'Plan the final 20 minutes for this room with classic sing-along closers.' },
      ];

    case 'harmonic':
      return [
        { label: 'Mix from confirmed chords', prompt: 'Build a seamless mix anchored around the songs whose harmonic matches I approved.' },
        { label: 'Find harmonic chains', prompt: 'Find a 10-song chain in my library with tight Camelot key and tempo flow.' },
        { label: 'Explain harmonic keys', prompt: 'Explain which keys in my library have the most compatible songs to mix together.' },
      ];

    case 'devices':
    case 'workspace':
    case 'uploads':
    case 'account':
      return [
        { label: 'Which songs play on this device?', prompt: 'Check which songs in my current mix are playable on this device vs only on another device or in Cloud.' },
        { label: 'How can I free Cloud storage?', prompt: 'Tell me which songs in my Cloud library are already safely backed up on a local device so I can reclaim space.' },
        { label: 'What does my plan include?', prompt: 'Summarize what my current SelectaDJ plan includes and how Lucy usage works.' },
      ];

    default:
      return [
        { label: 'Multi-act party plan', prompt: 'Plan a 2-hour party mix: warm-up for 30 minutes, peak dancefloor for 60 minutes, and a smooth cool-down.' },
        { label: 'Audit my current mix', prompt: 'Check my current mix for rough tempo or key jumps and propose fixes.' },
        { label: 'Discover fresh combinations', prompt: 'Pick 12 songs from my library that blend cleanly by tempo and key.' },
      ];
  }
}

export function serializePageContext(ctx: LucyPageContext | null): Record<string, unknown> | undefined {
  if (!ctx) return undefined;
  // the server's `PageContext` (src/selecta/lucy/page_context.py) reads these keys; every id
  // is checked against the account there before Lucy is told anything about it
  return {
    surface: ctx.surface,
    ...(ctx.label ? { label: ctx.label.slice(0, 160) } : {}),
    ...(ctx.mixId ? { mix_id: ctx.mixId.slice(0, 64) } : {}),
    ...(ctx.scopeKind ? { scope_kind: ctx.scopeKind } : {}),
    ...(typeof ctx.draftId === 'number' ? { draft_id: ctx.draftId } : {}),
    ...(typeof ctx.playingSongId === 'number' ? { playing_song_id: ctx.playingSongId } : {}),
    ...(typeof ctx.playingIndex === 'number' ? { playing_index: ctx.playingIndex } : {}),
    ...(ctx.selectedSongIds?.length ? { selected_song_ids: ctx.selectedSongIds.slice(0, 200) } : {}),
    ...(typeof ctx.selectedSeamIndex === 'number' ? { selected_seam_index: ctx.selectedSeamIndex } : {}),
    ...(ctx.roomId ? { room_id: ctx.roomId } : {}),
  };
}
