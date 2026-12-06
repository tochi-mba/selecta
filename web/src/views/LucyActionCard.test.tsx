import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from '../api';
import { lucy } from '../lucy/client';
import type { ChatAction } from '../lucy/types';
import type { PlayerLike } from '../playerContract';
import { ActionCard, previewWords, redoWords, type ActionHandlers } from './LucyActionCard';

const HELD = 'selecta.lucy.actions';

function action(overrides: Partial<ChatAction> = {}): ChatAction {
  return {
    id: 'act_1', kind: 'mix.apply', status: 'pending', title: 'Cut the old songs after this one',
    summary: 'Keeps what is playing and drops the songs from before 2010.',
    preview: { before: 82, after: 61, removed: 21, next_up: { title: 'Umbrella', artist: 'Rihanna' } },
    options: [{ id: 'apply', label: 'Apply', primary: true }, { id: 'now', label: 'Play now', primary: false }],
    result: null, undo: { available: false }, error: null, run_on_page: null,
    conversation_id: 'cv_1', turn_id: 'turn_1', created_at: 100, updated_at: 100,
    ...overrides,
  };
}

function handlers(extra: Partial<ActionHandlers> = {}): ActionHandlers & { onUpdate: ReturnType<typeof vi.fn> } {
  return { player: null, onUpdate: vi.fn(), onAsk: vi.fn(async () => {}), ...extra } as ActionHandlers & { onUpdate: ReturnType<typeof vi.fn> };
}

const player = () => ({ playFrom: vi.fn(async () => {}) }) as unknown as PlayerLike & { playFrom: ReturnType<typeof vi.fn> };

function setOnline(online: boolean) {
  Object.defineProperty(window.navigator, 'onLine', { configurable: true, get: () => online });
  window.dispatchEvent(new Event(online ? 'online' : 'offline'));
}

afterEach(() => {
  vi.restoreAllMocks();
  window.sessionStorage.clear();
  setOnline(true);
});

describe('the preview line', () => {
  it('says the change in one line, with the next song', () => {
    expect(previewWords(action().preview)).toBe('82 to 61 songs, 21 removed, next up: Rihanna - Umbrella');
    expect(previewWords({ added: 3, minutes: 12.4 })).toBe('3 added, 12 min');
    expect(previewWords({ next_up: { title: 'Umbrella', artist: '' } })).toBe('Next up: Umbrella');
    expect(previewWords(null)).toBe('');
  });
});

describe('Lucy’s action card', () => {
  it('pending: the main option first, the others, Not now, and the change in one line', () => {
    render(<ActionCard action={action()} handlers={handlers()} />);
    const card = screen.getByRole('article', { name: 'Cut the old songs after this one' });
    expect(within(card).getByText('Waiting for you')).toBeInTheDocument();
    expect(within(card).getByText('Keeps what is playing and drops the songs from before 2010.')).toBeInTheDocument();
    expect(within(card).getByText('82 to 61 songs, 21 removed, next up: Rihanna - Umbrella')).toBeInTheDocument();
    const buttons = within(card).getAllByRole('button').map((button) => button.textContent);
    expect(buttons).toEqual(['Apply', 'Play now', 'Not now']);
    expect(within(card).getByRole('button', { name: 'Apply' })).toHaveClass('primary');
  });

  it('accepting sends the option under a key and moves the card on with the reply', async () => {
    const applied = action({ status: 'applied', updated_at: 101, result: { message: 'Your mix is 61 songs now.', next_up: { title: 'Umbrella', artist: 'Rihanna' } }, undo: { available: true } });
    const accept = vi.spyOn(lucy, 'acceptAction').mockResolvedValue(applied);
    const given = handlers();
    render(<ActionCard action={action()} handlers={given} />);
    await userEvent.click(screen.getByRole('button', { name: 'Apply' }));
    expect(accept).toHaveBeenCalledWith('act_1', { idempotency_key: expect.any(String), option: 'apply' });
    expect(given.onUpdate).toHaveBeenCalledWith(applied);
    // answered: the key is done with
    expect(window.sessionStorage.getItem(HELD)).toBeNull();
  });

  it('applying: a working mark and every button disabled', () => {
    render(<ActionCard action={action({ status: 'applying' })} handlers={handlers()} />);
    const card = screen.getByRole('article');
    expect(card).toHaveAttribute('aria-busy', 'true');
    expect(within(card).getByText('Applying…', { selector: '.status' })).toBeInTheDocument();
    for (const button of within(card).getAllByRole('button')) expect(button).toBeDisabled();
    expect(within(card).getAllByRole('button')[0]).toHaveAttribute('data-working', 'true');
  });

  it('applied: the result, Next up and Undo while it is available', async () => {
    const applied = action({ status: 'applied', result: { message: 'Your mix is 61 songs now.', next_up: { title: 'Umbrella', artist: 'Rihanna' } }, undo: { available: true } });
    const undone = { ...applied, status: 'undone' as const, updated_at: 102 };
    const undo = vi.spyOn(lucy, 'undoAction').mockResolvedValue(undone);
    const given = handlers();
    render(<ActionCard action={applied} handlers={given} />);
    expect(screen.getByText('Your mix is 61 songs now.')).toBeInTheDocument();
    expect(screen.getByText('Next up:', { exact: false })).toHaveTextContent('Next up: Rihanna - Umbrella');
    await userEvent.click(screen.getByRole('button', { name: 'Undo' }));
    expect(undo).toHaveBeenCalledWith('act_1', { idempotency_key: expect.any(String) });
    expect(given.onUpdate).toHaveBeenCalledWith(undone);
  });

  it('applied move: Undo moves the music back through this page, then says how it went', async () => {
    const moved = action({ kind: 'playback.moveTo', status: 'applied', title: 'Move the music: to Kitchen', result: { message: 'Moving the music to Kitchen.' }, undo: { available: true } });
    const back = { ...moved, status: 'applying' as const, updated_at: 102, run_on_page: { kind: 'playback.moveTo', args: { device_id: 'dev_laptop', device_name: 'Laptop', move: true, undo: true } } };
    const undone = { ...back, status: 'undone' as const, updated_at: 103, run_on_page: null };
    vi.spyOn(lucy, 'undoAction').mockResolvedValue(back);
    const told = vi.spyOn(lucy, 'actionDone').mockResolvedValue(undone);
    // the shell's Move answers for the device that was playing
    const moving = (event: Event) => {
      event.preventDefault();
      (event as CustomEvent<{ reply: (answer: { ok: boolean; message: string }) => void }>).detail.reply({ ok: true, message: 'The music is on Laptop now.' });
    };
    window.addEventListener('selecta-move-to-device', moving);
    try {
      const given = handlers();
      render(<ActionCard action={moved} handlers={given} />);
      await userEvent.click(screen.getByRole('button', { name: 'Undo' }));
      await waitFor(() => expect(told).toHaveBeenCalledWith('act_1', { outcome: 'applied', message: 'The music is on Laptop now.' }));
      expect(given.onUpdate).toHaveBeenLastCalledWith(undone);
    } finally {
      window.removeEventListener('selecta-move-to-device', moving);
    }
  });

  it('applied: the next song is named once, not in the message and again on its own line', () => {
    render(<ActionCard action={action({ status: 'applied', result: { message: 'Your mix now has 24 songs. Next up: VICTONY - SLICK.', next_up: { title: 'SLICK', artist: 'VICTONY' } }, undo: { available: true } })} handlers={handlers()} />);
    expect(screen.getByText('Your mix now has 24 songs.')).toBeInTheDocument();
    expect(screen.getAllByText(/Next up:/)).toHaveLength(1);
    expect(screen.getByText('Next up:', { exact: false })).toHaveTextContent('Next up: VICTONY - SLICK');
  });

  it('applied with Undo gone: says why, with no button', () => {
    render(<ActionCard action={action({ status: 'applied', result: { message: 'Done.' }, undo: { available: false, reason: 'Your mix changed again since, so this can’t be undone.' } })} handlers={handlers()} />);
    expect(screen.getByText('Your mix changed again since, so this can’t be undone.')).toBeInTheDocument();
    expect(screen.queryByRole('button')).toBeNull();
  });

  it.each([
    ['declined', 'You said not now.'],
    ['replaced', 'Lucy replaced this with a newer suggestion.'],
    ['undone', 'You undid this.'],
  ] as const)('%s: quiet, with no buttons', (status, words) => {
    render(<ActionCard action={action({ status })} handlers={handlers()} />);
    expect(screen.getByRole('article')).toHaveClass('is-muted');
    expect(screen.getByText(words)).toBeInTheDocument();
    expect(screen.queryByRole('button')).toBeNull();
  });

  it('stale: says the mix changed and sends Lucy the redo in the conversation', async () => {
    const stale = action({ status: 'stale' });
    const given = handlers();
    render(<ActionCard action={stale} handlers={given} />);
    expect(screen.getByText('Your mix changed since. Ask Lucy to redo it.')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Ask Lucy to redo it' }));
    expect(given.onAsk).toHaveBeenCalledWith(redoWords(stale));
    expect(redoWords(stale)).toContain('Cut the old songs after this one');
  });

  it('failed: the reason and Try again, under a new key', async () => {
    const accept = vi.spyOn(lucy, 'acceptAction').mockResolvedValue(action({ status: 'applied', updated_at: 105, result: { message: 'Done.' } }));
    window.sessionStorage.setItem(HELD, JSON.stringify({ act_1: { op: 'accept', key: 'old-key', option: 'apply' } }));
    render(<ActionCard action={action({ status: 'failed', error: 'Two songs left your library.' })} handlers={handlers()} />);
    expect(screen.getByText('Two songs left your library.')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }));
    expect(accept).toHaveBeenCalledTimes(1);
    expect(accept.mock.calls[0][1].idempotency_key).not.toBe('old-key');
  });

  it('a 409 stale on accept shows the stale card', async () => {
    vi.spyOn(lucy, 'acceptAction').mockRejectedValue(new ApiError('Your mix changed since Lucy asked.', 409, 'stale'));
    render(<ActionCard action={action()} handlers={handlers()} />);
    await userEvent.click(screen.getByRole('button', { name: 'Apply' }));
    expect(await screen.findByText('Your mix changed since. Ask Lucy to redo it.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Ask Lucy to redo it' })).toBeInTheDocument();
    expect(window.sessionStorage.getItem(HELD)).toBeNull();
  });

  it('a 409 not_waiting says it was already answered, and offers nothing to press', async () => {
    vi.spyOn(lucy, 'acceptAction').mockRejectedValue(new ApiError('Not waiting.', 409, 'not_waiting'));
    render(<ActionCard action={action()} handlers={handlers()} />);
    await userEvent.click(screen.getByRole('button', { name: 'Apply' }));
    expect(await screen.findByText('This was already answered, maybe on another device.')).toBeInTheDocument();
    expect(screen.queryByRole('button')).toBeNull();
  });

  it('read-only: a 403 not_allowed keeps the card and its state, with no buttons', async () => {
    vi.spyOn(lucy, 'acceptAction').mockRejectedValue(new ApiError('Only members who can edit mixes can apply this.', 403, 'not_allowed'));
    render(<ActionCard action={action()} handlers={handlers()} />);
    await userEvent.click(screen.getByRole('button', { name: 'Apply' }));
    expect(await screen.findByText('Only members who can edit mixes can apply this.')).toBeInTheDocument();
    expect(screen.getByText('Waiting for you')).toBeInTheDocument();
    expect(screen.queryByRole('button')).toBeNull();
  });

  it('read-only from the start: a kind this member may not act on shows why, with no buttons', () => {
    const accept = vi.spyOn(lucy, 'acceptAction');
    render(<ActionCard action={action()} handlers={handlers({ readOnly: { 'mix.apply': 'Only someone who can change this account’s music can do this.' } })} />);
    expect(screen.getByText('Only someone who can change this account’s music can do this.')).toBeInTheDocument();
    expect(screen.getByText('Waiting for you')).toBeInTheDocument();
    expect(screen.queryByRole('button')).toBeNull();
    expect(accept).not.toHaveBeenCalled();
  });

  it('read-only for one kind leaves another kind’s buttons alone', () => {
    render(<ActionCard action={action()} handlers={handlers({ readOnly: { 'songs.neverPlay': 'Only someone who can change this account’s music can do this.' } })} />);
    expect(screen.getByRole('button', { name: 'Apply' })).toBeEnabled();
  });

  it('offline: the buttons are off and say they need a connection', () => {
    setOnline(false);
    render(<ActionCard action={action()} handlers={handlers()} />);
    const line = screen.getByText('Needs a connection');
    for (const button of screen.getAllByRole('button')) {
      expect(button).toBeDisabled();
      expect(button).toHaveAttribute('aria-describedby', line.id);
    }
    act(() => setOnline(true));
    expect(screen.queryByText('Needs a connection')).toBeNull();
    expect(screen.getByRole('button', { name: 'Apply' })).toBeEnabled();
  });

  it('a lost reply is sent again under the same key, so it never happens twice', async () => {
    const accept = vi.spyOn(lucy, 'acceptAction')
      .mockRejectedValueOnce(new TypeError('Failed to fetch'))
      .mockResolvedValueOnce(action({ status: 'applied', updated_at: 103, result: { message: 'Done.' } }));
    const given = handlers();
    render(<ActionCard action={action()} handlers={given} />);
    await userEvent.click(screen.getByRole('button', { name: 'Play now' }));
    expect(await screen.findByText(/may not have happened/)).toBeInTheDocument();
    const first = accept.mock.calls[0][1];
    // kept for this tab, so a reload offers the same press again
    expect(JSON.parse(window.sessionStorage.getItem(HELD)!).act_1).toMatchObject({ op: 'accept', key: first.idempotency_key, option: 'now' });
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }));
    expect(accept).toHaveBeenCalledTimes(2);
    expect(accept.mock.calls[1][1]).toEqual(first);
    expect(given.onUpdate).toHaveBeenCalledTimes(1);
    expect(window.sessionStorage.getItem(HELD)).toBeNull();
  });

  it('a press left waiting from an earlier visit is offered again under its key', async () => {
    window.sessionStorage.setItem(HELD, JSON.stringify({ act_1: { op: 'accept', key: 'kept-key', option: 'apply' } }));
    const accept = vi.spyOn(lucy, 'acceptAction').mockResolvedValue(action({ status: 'applied', updated_at: 104, result: { message: 'Done.' } }));
    render(<ActionCard action={action()} handlers={handlers()} />);
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }));
    expect(accept).toHaveBeenCalledWith('act_1', { idempotency_key: 'kept-key', option: 'apply' });
  });

  it('run_on_page: the page skips with its player, then says how it went', async () => {
    const accepted = action({ kind: 'mix.skipTo', status: 'applying', updated_at: 101, run_on_page: { kind: 'mix.skipTo', args: { position: 3, title: 'Umbrella' } } });
    const done = { ...accepted, status: 'applied' as const, updated_at: 102, run_on_page: null, result: { message: 'Skipped to Umbrella.' } };
    vi.spyOn(lucy, 'acceptAction').mockResolvedValue(accepted);
    const told = vi.spyOn(lucy, 'actionDone').mockResolvedValue(done);
    const playing = player();
    const given = handlers({ player: playing });
    render(<ActionCard action={action({ kind: 'mix.skipTo', options: [{ id: 'accept', label: 'Skip to it', primary: true }] })} handlers={given} />);
    await userEvent.click(screen.getByRole('button', { name: 'Skip to it' }));
    await waitFor(() => expect(told).toHaveBeenCalled());
    // position 3 is the third song: the player counts from 0
    expect(playing.playFrom).toHaveBeenCalledWith(2);
    expect(told).toHaveBeenCalledWith('act_1', { outcome: 'applied', message: 'Skipped to Umbrella.' });
    expect(given.onUpdate).toHaveBeenNthCalledWith(1, accepted);
    expect(given.onUpdate).toHaveBeenLastCalledWith(done);
    expect(window.sessionStorage.getItem(HELD)).toBeNull();
  });

  it('run_on_page: a lost /done reply is told again, and the skip is never done twice', async () => {
    const accepted = action({ kind: 'mix.skipTo', status: 'applying', updated_at: 101, run_on_page: { kind: 'mix.skipTo', args: { song_index: 4 } } });
    vi.spyOn(lucy, 'acceptAction').mockResolvedValue(accepted);
    const told = vi.spyOn(lucy, 'actionDone')
      .mockRejectedValueOnce(new ApiError('Service unavailable', 503))
      .mockResolvedValueOnce({ ...accepted, status: 'applied', updated_at: 102, run_on_page: null, result: { message: 'Skipped to song 5.' } });
    const playing = player();
    const given = handlers({ player: playing });
    const { rerender } = render(<ActionCard action={action({ kind: 'mix.skipTo' })} handlers={given} />);
    await userEvent.click(screen.getByRole('button', { name: 'Apply' }));
    expect(await screen.findByText(/Skipped to song 5\. SelectaDJ didn’t hear back yet/)).toBeInTheDocument();
    // the reply that came back is what the page now shows
    rerender(<ActionCard action={accepted} handlers={given} />);
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }));
    await waitFor(() => expect(told).toHaveBeenCalledTimes(2));
    expect(playing.playFrom).toHaveBeenCalledTimes(1);
    expect(told.mock.calls[1][1]).toEqual({ outcome: 'applied', message: 'Skipped to song 5.' });
  });

  it('declining says Not now to the server', async () => {
    const declined = action({ status: 'declined', updated_at: 101 });
    const decline = vi.spyOn(lucy, 'declineAction').mockResolvedValue(declined);
    const given = handlers();
    render(<ActionCard action={action()} handlers={given} />);
    await userEvent.click(screen.getByRole('button', { name: 'Not now' }));
    expect(decline).toHaveBeenCalledWith('act_1');
    expect(given.onUpdate).toHaveBeenCalledWith(declined);
  });
});
