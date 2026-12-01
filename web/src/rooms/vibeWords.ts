// Room vibe (`rooms.vibe_pulse`, rooms/vibe_pulse.py): the three kind directions a guest can give,
// in the words a guest's phone, the host's page and a paired screen all use. No negative one.

export type VibeDirection = 'higher' | 'steady' | 'chill';
/** The room's lean over the last ten minutes, as counts that name nobody. */
export type VibePulse = { higher: number; steady: number; chill: number; total: number; direction: VibeDirection | null };

export const VIBE_WORDS: Readonly<Record<VibeDirection, string>> = { higher: 'Lift energy', steady: 'Keep pace', chill: 'Chill down' };
export const VIBE_ORDER: readonly VibeDirection[] = ['higher', 'steady', 'chill'];

/** The direction most guests chose, in words, with how many chose any; null when nobody has. */
export function vibeLine(vibe: VibePulse | null | undefined): string | null {
  if (!vibe || !vibe.total || !vibe.direction) return null;
  return `${VIBE_WORDS[vibe.direction]} (${vibe.total === 1 ? '1 guest' : `${vibe.total} guests`})`;
}
