import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { LUCY_USAGE_EVENT } from '../cloud/lucyUsage';
import { LUCY_WINDOWS } from '../test/cloudAccount';
import { CloudLucy, LucyCloudSettings, NOT_SENT_TO_LUCYS_AI, SENT_TO_LUCYS_AI } from './LucyCloudSettings';

const STATUS: CloudLucy = {
  enabled: true,
  phases: { chat: true, proposals: true, commit: true, memory: false, voice: false },
  privacy: { share_lyrics: false, share_history: false },
  data_classes: [
    { id: 'conversation', label: 'What you write to Lucy', sent: true },
    { id: 'catalogue', label: 'Your songs: title, artist, album and length', sent: true },
    { id: 'unmeasured', label: 'Your songs’ tempo, key and energy', sent: false },
    { id: 'audio', label: 'Audio', sent: false },
  ],
  tier: 'Lucy Standard',
  usage: { used: 120, limit: 440, fair_use: false, resets_at: Date.UTC(2026, 11, 1) / 1000 },
};

function fakeRequest() {
  return vi.fn(async (_path: string, init?: RequestInit) => (init?.body ? { ...STATUS, ...JSON.parse(String(init.body)) } : STATUS)) as unknown as (<T>(path: string, init?: RequestInit) => Promise<T>) & { mock: { calls: [string, RequestInit?][] } };
}

describe('Lucy settings in Cloud', () => {
  it('shows the plan’s Lucy level and the share of this month left, not a count, provider, model, key or limits', async () => {
    render(<LucyCloudSettings request={fakeRequest()} />);
    // the card is titled for the plan, with the plan's Lucy level as its badge
    expect(await screen.findByRole('heading', { name: 'Lucy on your plan' })).toBeInTheDocument();
    expect(screen.getByText('Lucy Standard')).toBeInTheDocument();
    // 120 used of 440 is 72.7% left, said as 72% so it never flatters (ADR-0484 rule 5)
    expect(screen.getByText('This month', { selector: 'b' })).toBeInTheDocument();
    expect(screen.getByRole('meter', { name: 'This month' })).toHaveAttribute('aria-valuenow', '72');
    expect(screen.getByRole('meter', { name: 'This month' })).toHaveAttribute('aria-valuetext', expect.stringMatching(/^72% left, back (1 Dec|Dec 1)$/));
    expect((document.querySelector('.lucy-usage') as HTMLElement).textContent).not.toMatch(/turn|440|120/i);
    for (const hidden of [/who does the planning/i, /API key/i, /spending limit/i, /most rounds/i, /most steps/i, /most seconds/i, /I agree to send/i]) {
      expect(screen.queryByText(hidden)).toBeNull();
    }
    for (const field of [/^model/i, /address/i, /API key/i, /spending/i]) expect(screen.queryByLabelText(field)).toBeNull();
    expect(screen.queryAllByRole('textbox')).toEqual([]);
    expect(screen.queryAllByRole('spinbutton')).toEqual([]);
    expect(screen.getByLabelText('Use Lucy')).toBeChecked();
    // what goes to the AI provider is the server's own list, said plainly, in two lists
    const sent = screen.getByRole('list', { name: SENT_TO_LUCYS_AI });
    expect(Array.from(sent.querySelectorAll('li'), (item) => item.textContent)).toEqual(['What you write to Lucy', 'Your songs: title, artist, album and length']);
    const kept = screen.getByRole('list', { name: NOT_SENT_TO_LUCYS_AI });
    expect(Array.from(kept.querySelectorAll('li'), (item) => item.textContent)).toEqual(['Your songs’ tempo, key and energy', 'Audio']);
  });

  it('shows what the server says is sent, and keeps no list of its own', async () => {
    // tempo and key switched on for the account: the same page says so with no change here
    const measured: CloudLucy = { ...STATUS, data_classes: [
      { id: 'measured', label: 'Your songs’ tempo (BPM) and musical key, where SelectaDJ measured them', sent: true },
      { id: 'unmeasured', label: 'Your songs’ energy', sent: false },
    ] };
    const { unmount } = render(<LucyCloudSettings request={(async () => measured) as never} />);
    expect(await screen.findByText('Your songs’ tempo (BPM) and musical key, where SelectaDJ measured them')).toBeInTheDocument();
    expect(screen.getByRole('list', { name: NOT_SENT_TO_LUCYS_AI })).toHaveTextContent('Your songs’ energy');
    expect(screen.queryByText(/titles, artists, albums and lengths/)).toBeNull();
    unmount();
    // a server that sends no list is shown no claim at all
    const { data_classes: _none, ...bare } = STATUS;
    render(<LucyCloudSettings request={(async () => bare) as never} />);
    expect(await screen.findByRole('heading', { name: 'Lucy on your plan' })).toBeInTheDocument();
    expect(screen.queryByText(SENT_TO_LUCYS_AI)).toBeNull();
    expect(screen.queryByText('Privacy')).toBeNull();
  });

  it('saves only the person’s own choices', async () => {
    const request = fakeRequest();
    render(<LucyCloudSettings request={request} />);
    await userEvent.click(await screen.findByRole('checkbox', { name: /Proposals/ }));
    await userEvent.click(screen.getByRole('button', { name: 'Save changes' }));
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('All changes saved.'));
    const [path, init] = request.mock.calls.at(-1)!;
    expect(path).toBe('/account/lucy');
    expect(init?.method).toBe('PUT');
    expect(Object.keys(JSON.parse(String(init?.body))).sort()).toEqual(['enabled', 'phases', 'privacy']);
    expect(JSON.parse(String(init?.body)).phases.proposals).toBe(false);
    // what was saved for the rows Cloud does not offer goes back exactly as it came
    expect(JSON.parse(String(init?.body)).phases.memory).toBe(false);
    expect(JSON.parse(String(init?.body)).privacy).toEqual({ share_lyrics: false, share_history: false });
  });

  it('offers nothing Cloud does not do: no memory row and no sharing choices (ADR-0476)', async () => {
    render(<LucyCloudSettings request={fakeRequest()} />);
    await screen.findByRole('heading', { name: 'Lucy on your plan' });
    // Cloud keeps no memory between conversations and sends no lyrics or listening history
    expect(screen.queryByRole('checkbox', { name: /Memory and history/ })).toBeNull();
    expect(screen.queryByRole('checkbox', { name: /Share/ })).toBeNull();
    expect(document.body.textContent).not.toMatch(/remembers what you tell it|These choices send text/);
    // Apply my mix changes without asking is Cloud's own (lucy.actions)
    expect(screen.getAllByRole('checkbox').map((box) => box.closest('label')?.textContent?.trim().split(' ')[0])).toEqual(['Use', 'Chat', 'Proposals', 'Saving', 'Voice', 'Apply']);
  });

  it('leaves out a phase whose feature is off for this account', async () => {
    render(<LucyCloudSettings request={fakeRequest()} features={{ 'lucy.voice': false }} />);
    await screen.findByRole('heading', { name: 'Lucy on your plan' });
    expect(screen.queryByRole('checkbox', { name: /Voice input/ })).toBeNull();
    expect(screen.getByRole('checkbox', { name: /Proposals/ })).toBeInTheDocument();
  });

  it('says fair use, with no count, for a plan that sets Lucy no monthly limit', async () => {
    const request = vi.fn(async () => ({ ...STATUS, usage: { used: 3, limit: null, fair_use: true, resets_at: null } })) as never;
    render(<LucyCloudSettings request={request} />);
    expect(await screen.findByText('Lucy on your plan is fair use, with a very high limit.')).toBeInTheDocument();
    expect(screen.queryByRole('meter', { name: 'This month' })).toBeNull();
    expect((document.querySelector('.lucy-usage') as HTMLElement).textContent).not.toMatch(/turn|\b3\b/i);
  });
});

describe('Lucy settings with the usage read model (ADR-0484)', () => {
  const NEVER_SHOWN = /turn|token|\$|Sonnet|Opus|Haiku|Claude/i;
  /** The page's markup without the ids React makes up afresh for each render. */
  const sameAs = (html: string) => html.replace(/\b(id|for|name|aria-labelledby|aria-describedby|aria-controls)="[^"]*"/g, '');
  const withWindows = (usage_windows: unknown) => vi.fn(async () => ({ ...STATUS, usage_windows })) as never;

  it('shows the share of this month left, never a count of turns, while the server does not send the new figures', async () => {
    const absent = render(<LucyCloudSettings request={fakeRequest()} />);
    await absent.findByRole('heading', { name: 'Lucy on your plan' });
    expect(absent.getByRole('meter', { name: 'This month' })).toBeInTheDocument();
    expect((absent.container.querySelector('.lucy-usage') as HTMLElement).textContent).not.toMatch(NEVER_SHOWN);
    expect(absent.queryByRole('meter', { name: 'This week' })).toBeNull();
    const before = sameAs(absent.container.innerHTML);
    absent.unmount();
    // a key that is there but null is the same as no key
    const empty = render(<LucyCloudSettings request={withWindows(null)} />);
    await empty.findByRole('heading', { name: 'Lucy on your plan' });
    expect(sameAs(empty.container.innerHTML)).toBe(before);
  });

  it('shows the two lines in place of the turns once the figures are there, and nothing counted behind them', async () => {
    render(<LucyCloudSettings request={withWindows(LUCY_WINDOWS)} />);
    expect(await screen.findByRole('meter', { name: 'This session' })).toHaveAttribute('aria-valuetext', '72% left, back at 16:40');
    expect(screen.getByRole('meter', { name: 'This week' })).toHaveAttribute('aria-valuetext', '90% left, back Thursday 09:00');
    expect(screen.queryByRole('meter', { name: 'This month' })).toBeNull();
    const usage = document.querySelector('.lucy-usage') as HTMLElement;
    expect(usage.textContent).not.toMatch(NEVER_SHOWN);
    expect(document.querySelector('.lucy-cloud-meter')).toBeNull();
    // the person's own choices are untouched
    expect(screen.getByLabelText('Use Lucy')).toBeChecked();
  });

  it('reads the meter again when the server says the usage moved, keeping unsaved choices', async () => {
    let left = 72;
    const request = vi.fn(async () => ({ ...STATUS, usage_windows: { ...LUCY_WINDOWS, session: { ...LUCY_WINDOWS.session!, left } } })) as never;
    render(<LucyCloudSettings request={request} />);
    await userEvent.click(await screen.findByRole('checkbox', { name: /Saving drafts/ }));
    left = 40;
    window.dispatchEvent(new Event(LUCY_USAGE_EVENT));
    await waitFor(() => expect(screen.getByRole('meter', { name: 'This session' })).toHaveAttribute('aria-valuenow', '40'));
    expect(screen.getByRole('checkbox', { name: /Saving drafts/ })).not.toBeChecked();
  });
});
