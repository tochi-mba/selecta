import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { CloudLucy, LucyCloudSettings } from './LucyCloudSettings';

const STATUS: CloudLucy = {
  enabled: true,
  phases: { chat: true, proposals: true, commit: true, memory: false, voice: false, auto_apply: false },
  privacy: { share_lyrics: false, share_history: false },
  data_classes: [{ id: 'conversation', label: 'What you write to Lucy', sent: true }],
  tier: 'Lucy Standard',
  usage: { used: 120, limit: 440, fair_use: false, resets_at: Date.UTC(2026, 11, 1) / 1000 },
};

function fakeRequest() {
  return vi.fn(async (_path: string, init?: RequestInit) => (init?.body ? { ...STATUS, ...JSON.parse(String(init.body)) } : STATUS)) as unknown as (<T>(path: string, init?: RequestInit) => Promise<T>) & { mock: { calls: [string, RequestInit?][] } };
}

describe('Apply my mix changes without asking (lucy.actions)', () => {
  it('is off by default, says what always asks, and saves as phases.auto_apply', async () => {
    const request = fakeRequest();
    render(<LucyCloudSettings request={request} />);
    const toggle = await screen.findByRole('checkbox', { name: /Apply my mix changes without asking/ });
    expect(toggle).not.toBeChecked();
    expect(toggle).toHaveAccessibleDescription('Playback, rooms and song marks always ask you first.');
    await userEvent.click(toggle);
    await userEvent.click(screen.getByRole('button', { name: 'Save changes' }));
    await waitFor(() => expect(request.mock.calls.some(([, init]) => init?.method === 'PUT')).toBe(true));
    const put = request.mock.calls.find(([, init]) => init?.method === 'PUT')!;
    expect(JSON.parse(String(put[1]!.body)).phases).toMatchObject({ auto_apply: true, proposals: true, commit: true });
    expect(await screen.findByText('All changes saved.')).toBeInTheDocument();
    expect(screen.getByRole('checkbox', { name: /Apply my mix changes without asking/ })).toBeChecked();
  });

  it('follows Use Lucy: off, the choice can’t be changed', async () => {
    render(<LucyCloudSettings request={fakeRequest()} />);
    await userEvent.click(await screen.findByLabelText('Use Lucy'));
    expect(screen.getByRole('checkbox', { name: /Apply my mix changes without asking/ })).toBeDisabled();
  });

  it('flag off: the setting and its words are gone', async () => {
    render(<LucyCloudSettings request={fakeRequest()} features={{ 'lucy.actions': false }} />);
    expect(await screen.findByLabelText('Use Lucy')).toBeInTheDocument();
    expect(screen.queryByText(/without asking/)).toBeNull();
    expect(screen.queryByText(/always ask you first/)).toBeNull();
  });
});
