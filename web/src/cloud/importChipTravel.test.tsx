import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ImportChip } from './ImportChip';
import { cancelImportSession, clearImportSession, importSnapshot, startImportSession, type ImportRunner } from './importSession';

// T-20261125-7a7a: See progress carries the chip into the import card on More > This device.

const router = vi.hoisted(() => ({ navigate: vi.fn() }));
const scene = vi.hoisted(() => ({ wanted: true }));
vi.mock('../router', async (real) => ({ ...(await real<typeof import('../router')>()), navigate: router.navigate }));
vi.mock('../shell/sceneTransition', async (real) => ({
  ...(await real<typeof import('../shell/sceneTransition')>()),
  sceneTransitionsSupported: () => true,
  sceneTransitionsWanted: () => scene.wanted,
}));

const { openImportCard } = await import('./CloudShellNotices');
const flush = () => new Promise((resolve) => setTimeout(resolve, 0));
const forever: ImportRunner = (_source, _progress, signal) => new Promise((resolve) => {
  signal.addEventListener('abort', () => resolve({ imported: 0, duplicates: 0, failed: 0, skipped: 0, cancelled: true, paused: false }));
});

afterEach(async () => {
  cancelImportSession();
  await flush();
  clearImportSession();
  router.navigate.mockReset();
  scene.wanted = true;
});

describe('the import chip grows into the import card', () => {
  it('See progress hands over the chip, which travels as the import card', async () => {
    void startImportSession({ source: [], run: forever, workspaceId: 'ws-1', folder: 'Music', kind: 'folder' });
    await vi.waitFor(() => expect(importSnapshot().phase).toBe('running'));
    render(<ImportChip onView={openImportCard} workspaceId="ws-1" />);
    await act(flush);
    fireEvent.click(screen.getByRole('button', { name: 'See progress' }));
    const chip = document.querySelector('.cloud-import-chip');
    expect(router.navigate).toHaveBeenCalledWith('/workshop', { share: [[chip, 'import-card']] });
  });

  it('without page transitions the page simply changes', () => {
    scene.wanted = false;
    const chip = document.body.appendChild(document.createElement('div'));
    openImportCard(chip);
    expect(router.navigate).toHaveBeenCalledWith('/workshop');
    chip.remove();
  });
});
