import { describe, expect, it } from 'vitest';
import type { Request } from './accountFacts';
import { songEditsProvider } from './songEdits';

// The account's song edits for the shared engine (planner.song_edits): numbers out, numbers in,
// and the song plays straight on anything else.

const ask = { index: 2, entered: 12.345678, leave: 150, duration: 200, recent: [70, 80.123456] };

function account(answer: unknown) {
  const sent: { path: string; body: unknown }[] = [];
  const request = (async (path: string, init?: RequestInit) => {
    sent.push({ path, body: JSON.parse(String(init?.body)) });
    if (answer instanceof Error) throw answer;
    return answer;
  }) as Request;
  return { sent, request };
}

describe('song edits from the account', () => {
  it('asks with the song and its seconds only, and plays the edit it answers', async () => {
    const { sent, request } = account({ edit: { spans: [[12.3457, 60], [90, 150]], heard: 107.65 } });
    const provider = songEditsProvider({ request, songIdAt: (index) => (index === 2 ? 41 : null), on: () => true });
    expect(await provider(ask)).toEqual({ spans: [{ from: 12.3457, to: 60 }, { from: 90, to: 150 }] });
    expect(sent).toEqual([{ path: '/planning/edits', body: { song: 41, entered: 12.3457, leave: 150, recent: [70, 80.1235] } }]);
  });

  it('plays the song straight with the flag off, no song, a refusal or an answer it cannot play', async () => {
    const off = account({ edit: { spans: [[12.3457, 60], [90, 150]] } });
    expect(await songEditsProvider({ request: off.request, songIdAt: () => 41, on: () => false })(ask)).toBeNull();
    expect(off.sent).toEqual([]);
    const nobody = account({ edit: null });
    expect(await songEditsProvider({ request: nobody.request, songIdAt: () => null, on: () => true })(ask)).toBeNull();
    expect(nobody.sent).toEqual([]);
    const refused = account(Object.assign(new Error('not measured'), { status: 409 }));
    expect(await songEditsProvider({ request: refused.request, songIdAt: () => 41, on: () => true })(ask)).toBeNull();
    const wrong = account({ edit: { spans: [[20, 60], [90, 150]] } });
    expect(await songEditsProvider({ request: wrong.request, songIdAt: () => 41, on: () => true })(ask)).toBeNull();
  });
});
