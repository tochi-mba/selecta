import { afterEach, describe, expect, it, vi } from 'vitest';

// Room vibe on a guest's phone (rooms.vibe_pulse): three kind directions under the playing song,
// one standing choice, sent to the room's own vibe route; there is no negative button.

const sent: { path: string; body: unknown }[] = [];
let refuse = false;

vi.mock('../../rooms/dom', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../rooms/dom')>();
  return {
    ...real,
    call: async (path: string, init?: RequestInit) => {
      sent.push({ path, body: init?.body ? JSON.parse(String(init.body)) : undefined });
      if (refuse) throw new Error('That isn’t on in this room.');
      return {};
    },
  };
});

const social = await import('./social');
const song = { song_id: 7, title: 'Tune', artist: 'Band', length_s: 200 };
const view = (vibe: boolean) => ({ room_name: 'Party', now_playing: song, social: { vibe } });
const said: string[] = [];
let redraws = 0;
social.init({ base: () => '/api/guest/rooms/room-1', shelf: () => 'room-1', redraw: () => { redraws += 1; }, reread: () => undefined, say: (text) => { said.push(text); }, buzz: () => undefined });

const flush = async () => { for (let i = 0; i < 5; i += 1) await Promise.resolve(); };
const pills = (node: HTMLElement | null) => [...(node?.querySelectorAll<HTMLButtonElement>('.g-vibe-pill') ?? [])];

afterEach(() => { sent.length = 0; said.length = 0; refuse = false; social.stop(); });

describe('the guest’s room vibe', () => {
  it('offers Lift energy, Keep pace and Chill down, and nothing negative', () => {
    const shown = pills(social.hero(view(true)));
    expect(shown.map((pill) => pill.textContent)).toEqual(['Lift energy', 'Keep pace', 'Chill down']);
    expect(shown.every((pill) => pill.getAttribute('aria-pressed') === 'false')).toBe(true);
  });

  it('is not there when the room does not offer it', () => {
    expect(social.hero(view(false))).toBeNull();
  });

  it('sends the choice and shows it as this guest’s own', async () => {
    pills(social.hero(view(true)))[0].click();
    await flush();
    expect(sent).toEqual([{ path: '/api/guest/rooms/room-1/vibe', body: { direction: 'higher' } }]);
    expect(said[0]).toBe('Lift energy: sent. The DJ sees which way the room leans, never who said it.');
    expect(pills(social.hero(view(true)))[0].getAttribute('aria-pressed')).toBe('true');
    expect(redraws).toBeGreaterThan(0);
  });

  it('puts the choice back and says why when the room refuses it', async () => {
    refuse = true;
    pills(social.hero(view(true)))[2].click();
    await flush();
    expect(said).toEqual(['That isn’t on in this room.']);
    expect(pills(social.hero(view(true))).every((pill) => pill.getAttribute('aria-pressed') === 'false')).toBe(true);
  });
});
