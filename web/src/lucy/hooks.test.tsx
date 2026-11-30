import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { Request } from '../api';
import { setFlags } from '../flags';
import type { PlayerLike } from '../playerContract';
import { ActivityCard } from '../views/LucyCards';
import { LucyPageHooks } from '../views/LucyHookButton';
import { lucy, setLucyTransport } from './client';
import { forgetHooks, hookWords } from './hooks';
import { LucyHostProvider, useLucyHost } from './LucyHost';
import type { LucyPageContext } from './pageStarters';
import { forgetReruns } from './reruns';
import type { Card } from './types';

// ADR-0490 phase 5: "Ask Lucy here" on Listen, Studio, the Library and Rooms (flag lucy.page_hooks),
// and a step card's filter edit run again with no model (flag lucy.reruns).

afterEach(() => {
  vi.restoreAllMocks();
  setFlags(null);
  setLucyTransport(null);
  forgetHooks();
  forgetReruns();
});

const listen: LucyPageContext = { surface: 'listen', label: 'Listening: Ye', playingSongId: 4, playingIndex: 2, nextSongTitle: 'Essence' };

function Drawer() {
  const host = useLucyHost();
  return <p data-testid="drawer">{host.mode}:{host.draft}:{host.pageContext?.surface ?? ''}</p>;
}

function Page({ context }: { context: LucyPageContext | null }) {
  return (
    <LucyHostProvider player={{} as PlayerLike} setMixData={() => undefined}>
      <LucyPageHooks context={context} />
      <Drawer />
    </LucyHostProvider>
  );
}

describe('Ask Lucy here', () => {
  it('words each hook the server lets through with what the page shows', () => {
    expect(hookWords('listen_bridge', listen)?.label).toBe('Smooth into Essence');
    expect(hookWords('edit_seam', { surface: 'edit', label: 'Studio', selectedSeamIndex: 3 })?.label).toBe('Ask about transition 3');
    expect(hookWords('edit_seam', { surface: 'edit', label: 'Studio' })).toBeNull();
    expect(hookWords('library_sequence', { surface: 'library', label: 'Library', selectedSongIds: [1] })).toBeNull();
    expect(hookWords('rooms_weave', { surface: 'rooms', label: 'Rooms', roomId: 'r', waitingRequests: 4 })?.label).toBe('Weave in 4 requests');
    expect(hookWords('made_up', listen)).toBeNull();
  });

  it('sends the page context, shows the gated hooks and opens the drawer with the words filled in', async () => {
    const asked = vi.spyOn(lucy, 'hooks').mockResolvedValue({ hooks: ['listen_steer', 'listen_bridge'] });
    render(<Page context={listen} />);
    const steer = await screen.findByRole('button', { name: /Steer what’s next/ });
    expect(screen.getByRole('button', { name: /Smooth into Essence/ })).toBeInTheDocument();
    expect(asked).toHaveBeenCalledWith({ surface: 'listen', label: 'Listening: Ye', playing_song_id: 4, playing_index: 2 });
    expect(screen.getByTestId('drawer').textContent).toBe('closed::listen');
    fireEvent.click(steer);
    expect(screen.getByTestId('drawer').textContent).toMatch(/^drawer:Keep the song playing now.*:listen$/);
  });

  it('shows nothing when the gate shows nothing, or when asking fails', async () => {
    const asked = vi.spyOn(lucy, 'hooks').mockResolvedValue({ hooks: [] });
    const { container } = render(<Page context={listen} />);
    await waitFor(() => expect(asked).toHaveBeenCalled());
    expect(container.querySelector('.lucy-page-hooks')).toBeNull();
    asked.mockRejectedValue(new Error('offline'));
    forgetHooks();
    render(<Page context={{ ...listen, playingSongId: 5 }} />);
    await waitFor(() => expect(asked).toHaveBeenCalledTimes(2));
    expect(container.querySelector('.lucy-page-hooks')).toBeNull();
  });

  it('with the flag off asks nothing, sends no context and leaves no gap', async () => {
    setFlags({ 'lucy.page_hooks': false });
    const asked = vi.spyOn(lucy, 'hooks').mockResolvedValue({ hooks: ['listen_steer'] });
    const { container } = render(<Page context={listen} />);
    await new Promise((resolve) => setTimeout(resolve, 350));
    expect(asked).not.toHaveBeenCalled();
    expect(container.querySelector('.lucy-page-hooks, .lucy-hook-btn')).toBeNull();
    expect(screen.getByTestId('drawer').textContent).toBe('closed::');
  });
});

const filterCard = (more: Partial<Card> = {}): Card => ({
  plan: 'p1', step: 's2', run: 'r1', turn: 't1', op: 'tracks.filter', family: 'search', title: 'Filtering songs',
  status: 'completed', attempt: 1, count: 2, notices: [],
  visual: { filters: [{ field: 'artist', op: 'contains', value: 'burna' }], matched: 2, items: [] }, ...more,
});

const cloud = () => setLucyTransport({ request: (async () => ({})) as Request, base: '/lucy-cloud', pollMs: 500 });

describe('a step card run again with new filters', () => {
  it('changes a filter, runs it with no model and shows the new result on the card', async () => {
    cloud();
    const ran = vi.spyOn(lucy, 'rerun').mockResolvedValue({
      plan: 'p1', step: 's2', ok: true, ran: ['s2'], ms: 12,
      cards: { s2: { count: 1, visual: { filters: [{ field: 'artist', op: 'contains', value: 'rema' }], matched: 1, items: [{ id: 3, title: 'Calm', artist: 'Rema' }] } } },
    });
    render(<ActivityCard card={filterCard()} still />);
    fireEvent.click(screen.getByText('Change and run again'));
    fireEvent.change(screen.getByLabelText('Artist has'), { target: { value: 'rema' } });
    fireEvent.click(screen.getByRole('button', { name: 'Run again' }));
    await screen.findByText(/1 result now\. Nothing was proposed or saved\./);
    expect(ran).toHaveBeenCalledWith('p1', 's2', [{ field: 'artist', op: 'contains', value: 'rema' }]);
    expect(screen.getAllByText('1 result').length).toBeGreaterThan(0);
  });

  it('keeps a number a number and says why a run was refused', async () => {
    cloud();
    const { ApiError } = await import('../api');
    const ran = vi.spyOn(lucy, 'rerun').mockRejectedValue(new ApiError('Those filters can’t be used.', 422, 'invalid_filters'));
    render(<ActivityCard card={filterCard({ visual: { filters: [{ field: 'tempo', op: 'gte', value: 120 }] } })} still />);
    fireEvent.click(screen.getByText('Change and run again'));
    fireEvent.change(screen.getByLabelText('Tempo at least'), { target: { value: '124' } });
    fireEvent.click(screen.getByRole('button', { name: 'Run again' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Those filters can’t be used.');
    expect(ran).toHaveBeenCalledWith('p1', 's2', [{ field: 'tempo', op: 'gte', value: 124 }]);
  });

  it('is not offered in local mode, on a step that is not a search or filter, or with the flag off', () => {
    const { rerender } = render(<ActivityCard card={filterCard()} still />);
    expect(screen.queryByText('Change and run again')).toBeNull();
    cloud();
    rerender(<ActivityCard card={filterCard({ op: 'proposals.new' })} still />);
    expect(screen.queryByText('Change and run again')).toBeNull();
    setFlags({ 'lucy.reruns': false });
    rerender(<ActivityCard card={filterCard({ step: 's3' })} still />);
    expect(screen.queryByText('Change and run again')).toBeNull();
  });
});
