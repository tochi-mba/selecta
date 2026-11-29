import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import type { Api } from './api';
import { MusicStorageSection } from './MusicStorageSettings';

describe('MusicStorageSection', () => {
  it('renders a valid group toggle and switches storage mode', async () => {
    const calls: string[] = [];
    let mode: 'device' | 'cloud' = 'device';
    const api = vi.fn(async (path: string, init?: RequestInit) => {
      calls.push(`${init?.method ?? 'GET'} ${path}`);
      if (path === '/account/music-storage' && !init?.method) {
        return { mode, revision: mode === 'device' ? 1 : 2, can_use_cloud: true, migration: null };
      }
      if (path === '/account/music-storage' && init?.method === 'PUT') {
        mode = 'cloud';
        return { mode, revision: 2, can_use_cloud: true, migration: null };
      }
      throw new Error(`unexpected ${path}`);
    });
    const onModeChanged = vi.fn();
    render(<MusicStorageSection api={api as unknown as Api} workspaceId="ws-1" onModeChanged={onModeChanged} />);

    const group = await screen.findByRole('group', { name: 'Where your music is kept' });
    expect(group).toBeInTheDocument();
    const deviceBtn = screen.getByRole('button', { name: 'On this device' });
    const cloudBtn = screen.getByRole('button', { name: 'Cloud storage' });
    expect(deviceBtn).toHaveAttribute('aria-pressed', 'true');
    expect(cloudBtn).toHaveAttribute('aria-pressed', 'false');

    await userEvent.click(cloudBtn);
    await waitFor(() => expect(cloudBtn).toHaveAttribute('aria-pressed', 'true'));
    expect(calls).toContain('PUT /account/music-storage');
    expect(onModeChanged).toHaveBeenCalledTimes(1);
  });

  it('fetches real cloud assets when an active cloud-to-device restore is running', async () => {
    const api = vi.fn(async (path: string) => {
      if (path === '/account/music-storage') {
        return {
          mode: 'device',
          revision: 3,
          can_use_cloud: true,
          migration: { target_mode: 'device', status: 'active', total: 2, done: 0, verified: 0, failed: 0 },
        };
      }
      if (path.startsWith('/assets?')) {
        return {
          assets: [
            { id: 'a1', name: 'Track One.flac', size: 1234, sha256: 'abc123', format: 'flac', duration_seconds: 180, sample_rate: 44100, channels: 2, created_at: 1 },
            { id: 'a2', name: 'Track Two.wav', size: 5678, sha256: 'def456', format: 'wav', duration_seconds: 210, sample_rate: 44100, channels: 2, created_at: 2 },
          ],
          next_cursor: null,
        };
      }
      throw new Error(`unexpected ${path}`);
    });
    render(<MusicStorageSection api={api as unknown as Api} workspaceId="ws-1" />);

    expect(await screen.findByRole('heading', { name: 'Save your cloud library to this device' })).toBeInTheDocument();
    expect(api).toHaveBeenCalledWith('/assets?limit=200', undefined, 'ws-1');
  });
});
