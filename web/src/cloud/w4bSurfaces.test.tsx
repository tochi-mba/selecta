import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { BusinessContext, type BusinessCtx } from '../business/context';
import { PeoplePage } from '../business/venue/PeoplePage';
import { clearToasts } from '../ui/toasts';
import type { Api } from './api';
import { importSummaryWords, milestoneOf } from './importAnnouncer';
import { IDLE_IMPORT } from './importSession';
import { UploadsPanel } from './Uploads';

/** The W4 surfaces polish: shared confirmations instead of window.confirm and import milestones said once. */

afterEach(() => {
  vi.useRealTimers();
  clearToasts();
});

describe('Uploads duplicate question', () => {
  it('asks in the shared dialog, and skipping cancels that upload only', async () => {
    const confirm = vi.spyOn(window, 'confirm');
    const calls: string[] = [];
    const api = vi.fn(async (path: string, init?: RequestInit) => {
      calls.push(`${init?.method ?? 'GET'} ${path}`);
      if (path === '/uploads') return { uploads: [] };
      if (path === '/uploads/plan') return { uploads: [{ index: 0, name: 'song.wav', session: { id: 'up-9', name: 'song.wav', size: 1, sha256: 'x', part_size: 4, part_count: 1, status: 'uploading' }, duplicate_of: 'a1' }] };
      if (init?.method === 'DELETE') return {};
      throw new Error(`unexpected ${path}`);
    });
    const setNotice = vi.fn();
    const { container } = render(<UploadsPanel api={api as unknown as Api} workspaceId="ws" setError={() => {}} setNotice={setNotice} blocked={null} />);
    await userEvent.upload(container.querySelector('input[type="file"]') as HTMLInputElement, new File(['x'], 'song.wav', { type: 'audio/wav' }));
    await userEvent.click(screen.getByRole('button', { name: 'Start upload' }));
    const dialog = await screen.findByRole('alertdialog', { name: 'Keep another copy of song.wav?' });
    await userEvent.click(within(dialog).getByRole('button', { name: 'Skip this file' }));
    await waitFor(() => expect(calls).toContain('DELETE /uploads/up-9'));
    expect(await screen.findByText('A matching copy is already in your library.')).toBeInTheDocument();
    expect(confirm).not.toHaveBeenCalled();
  });
});

describe('People remove', () => {
  it('asks before removing someone, and removes only on yes', async () => {
    const confirm = vi.spyOn(window, 'confirm');
    const removeMember = vi.fn(async () => {});
    const client = { people: vi.fn(async () => ({ members: [{ id: 'm1', name: 'Ada', email: 'ada@example.test', role: 'staff', venue_ids: null }], invitations: [] })), removeMember, invite: vi.fn() };
    const value = { org: { id: 'o1', role: 'owner' }, venues: [], client, readOnly: false, offline: false } as unknown as BusinessCtx;
    render(<BusinessContext.Provider value={value}><PeoplePage /></BusinessContext.Provider>);
    expect((await screen.findByText('Ada')).closest('li')).toHaveTextContent(/Ada \(ada@example\.test\): \w/);
    await userEvent.click(screen.getByRole('button', { name: 'Remove Ada' }));
    const dialog = screen.getByRole('alertdialog', { name: 'Remove Ada from this organisation?' });
    await userEvent.click(within(dialog).getByRole('button', { name: 'Keep it' }));
    expect(removeMember).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole('button', { name: 'Remove Ada' }));
    await userEvent.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Yes, remove it' }));
    await waitFor(() => expect(removeMember).toHaveBeenCalledWith('o1', 'm1'));
    expect(confirm).not.toHaveBeenCalled();
  });
});

describe('import milestones', () => {
  const running = (registered: number, total: number | null) => ({ ...IDLE_IMPORT, phase: 'running' as const, registered, total });
  it('speaks at the start, each quarter and the end, never per file', () => {
    expect(milestoneOf(running(0, null), 1)).toEqual({ key: '1:started', words: 'Checking your music has started.' });
    expect(milestoneOf(running(10, 100), 1)?.key).toBe('1:started');
    expect(milestoneOf(running(26, 100), 1)).toEqual({ key: '1:q1', words: 'Checking your music: 25 percent done, 26 of 100.' });
    expect(milestoneOf(running(49, 100), 1)?.key).toBe('1:q1');
    expect(milestoneOf(running(75, 100), 1)?.key).toBe('1:q3');
    expect(milestoneOf(running(100, 100), 1)?.key).toBe('1:q3');
    const summary = { imported: 3, duplicates: 1, failed: 0, skipped: 0, cancelled: false, paused: false };
    expect(milestoneOf({ ...IDLE_IMPORT, phase: 'finished', summary }, 1)).toEqual({ key: '1:end', words: `Checking your music finished. ${importSummaryWords(summary)}` });
    expect(milestoneOf(IDLE_IMPORT, 1)).toBeNull();
  });
});
