import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { PlayerLike } from '../playerContract';
import { fakeBackend } from '../test/backend';
import { clearToasts, Toaster } from '../ui/toasts';
import { lucy } from './client';
import { LucyHostProvider, useLucyHost } from './LucyHost';

// T-20261206-c991: the booth and the spotlight press Stop without waiting for it, so a stop the
// server refuses is said as a problem rather than dropped.

afterEach(() => { cleanup(); clearToasts(); vi.restoreAllMocks(); vi.unstubAllGlobals(); });

function StopButton() {
  const host = useLucyHost();
  return (
    <>
      <button type="button" onClick={() => host.setConversationId('cv_1')}>Open</button>
      <button type="button" onClick={() => void host.stop()}>Stop Lucy</button>
    </>
  );
}

describe('Stop from the Lucy host', () => {
  it('says so when Lucy could not be stopped', async () => {
    fakeBackend({});
    const stop = vi.spyOn(lucy, 'stop').mockRejectedValue(new Error('Lucy is out of reach just now.'));
    render(<LucyHostProvider player={{} as PlayerLike} setMixData={() => undefined}><StopButton /><Toaster /></LucyHostProvider>);
    fireEvent.click(screen.getByRole('button', { name: 'Open' }));
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Stop Lucy' })); });
    expect(stop).toHaveBeenCalledWith('cv_1');
    expect(await screen.findByText('Lucy is out of reach just now.')).toBeInTheDocument();
  });
});
