import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { AccountData, downloadExport, EXPORT_FILE } from './AccountData';
import { dataGroupAbout } from './AccountPage';

beforeEach(() => {
  vi.stubGlobal('URL', Object.assign(URL, { createObjectURL: vi.fn(() => 'blob:export'), revokeObjectURL: vi.fn() }));
});

describe('Download my data', () => {
  it('fetches the export with the signed-in token and saves it as a ZIP', async () => {
    const clicked: string[] = [];
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function click(this: HTMLAnchorElement) { clicked.push(`${this.download} ${this.href}`); });
    const fetchSpy = vi.fn(async () => new Response(new TextEncoder().encode('PK zip'), { status: 200, headers: { 'content-type': 'application/zip' } }));
    const size = await downloadExport('tok', 'ws-1', fetchSpy as unknown as typeof fetch);
    expect(size).toBeGreaterThan(0);
    const [url, init] = fetchSpy.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe('/api/account/export');
    expect(new Headers(init.headers).get('Authorization')).toBe('Bearer tok');
    expect(new Headers(init.headers).get('X-Workspace-ID')).toBe('ws-1');
    expect(clicked).toEqual([`${EXPORT_FILE} blob:export`]);
  });

  it('says what the archive holds once it has downloaded', async () => {
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
    vi.stubGlobal('fetch', vi.fn(async () => new Response(new TextEncoder().encode('zip'), { status: 200 })));
    render(<AccountData token={async () => 'tok'} workspaceId="ws-1" />);
    await userEvent.click(screen.getByRole('button', { name: 'Download my data' }));
    // the notice says it arrived and where to look; what the archive holds is the list above it
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent(`Your export has downloaded (0.0 MB). Look for ${EXPORT_FILE} in your downloads.`));
    const holds = screen.getByRole('list', { name: 'What is in the file' });
    expect(holds).toHaveTextContent('as settings.json');
    expect(holds).toHaveTextContent('as mixes.json');
  });

  it('says the server’s reason in plain words when the export fails, never its code', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ detail: { code: 'asset_export_unavailable' } }), { status: 503 })));
    render(<AccountData token={async () => 'tok'} workspaceId="ws-1" />);
    await userEvent.click(screen.getByRole('button', { name: 'Download my data' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Your audio files couldn’t be read from storage just now.');
  });
});

// What the file holds is said for where the account keeps its music: on its devices only, in its
// cloud library only, or both (and then both halves are said).
describe('what Download a copy says about your music', () => {
  const holds = () => screen.getByRole('list', { name: 'What is in the file' });

  it('music on devices only: the files are not in it', () => {
    render(<AccountData token={async () => 'tok'} workspaceId="ws-1" withAudio={false} />);
    expect(holds()).toHaveTextContent('Not your music files. They stay on your own devices, so they are not in it.');
    expect(holds()).not.toHaveTextContent('cloud library');
  });

  it('a cloud library only: the original audio is in it, and no device is named', () => {
    render(<AccountData token={async () => 'tok'} workspaceId="ws-1" withAudio />);
    expect(holds()).toHaveTextContent('Your original audio, exactly as you added it.');
    // (the settings line lists Devices, the page; nothing says where music files are)
    expect(holds().textContent).not.toMatch(/music files|on your devices|your own devices/);
  });

  it('both places: the uploaded songs are in it, and the files on devices are not', () => {
    render(<AccountData token={async () => 'tok'} workspaceId="ws-1" withAudio deviceMusic />);
    expect(holds()).toHaveTextContent('The songs in your cloud library, as the original files you uploaded.');
    expect(holds()).toHaveTextContent('Not the music on your devices. Those files stay where they are, so they are not in it.');
    // the whole-truth line replaces the half that said all of it was in the file
    expect(holds()).not.toHaveTextContent('Your original audio, exactly as you added it.');
  });
});

describe('the line under Data & privacy', () => {
  it('names only what the group holds for this account', () => {
    expect(dataGroupAbout()).toBe('Take a copy of what SelectaDJ keeps for you.');
    expect(dataGroupAbout({ musicStorage: true })).toBe('Take a copy of what SelectaDJ keeps for you and choose where your music is kept.');
    expect(dataGroupAbout({ deviceData: true })).toBe('Take a copy of what SelectaDJ keeps for you and see what stays on this device.');
    expect(dataGroupAbout({ musicStorage: true, deviceData: true })).toBe('Take a copy of what SelectaDJ keeps for you, choose where your music is kept and see what stays on this device.');
  });

  it('says nothing of this device where no card about it is drawn', () => {
    // with Workspace on (the default) the card that says what stays on this device lives there
    expect(dataGroupAbout({ musicStorage: true })).not.toMatch(/this device/);
  });
});
