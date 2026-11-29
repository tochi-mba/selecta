import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import type { BlendWords, TryPlan } from './blendWords';
import { STEP_WORDS, TryBlend, type TryBlendModules } from './TryBlend';
import type { PlayEnd, PlayProgress, PrepareStep, TryBlend as BlendEngine } from './blendEngine';

const song = (name: string) => new File(['x'], name, { type: 'audio/mpeg' });
const WORDS: BlendWords = {
  move: 'Blend, 16 bars',
  why: 'The tempos match, so both play in time for 16 bars and trade the bass on a bar line.',
  facts: [
    { label: 'Tempo', text: '124 BPM into 124 BPM.' },
    { label: 'Key', text: 'A minor into C major: relative keys, which share their notes.' },
    { label: 'Where they join', text: 'The blend begins 3:00 into the first song, on a beat, and both songs play together for 16 bars (31 seconds). The second song comes in from its start.' },
  ],
  fellBack: false,
};
const PLAN = {} as TryPlan;

function doubles(prepare?: BlendEngine['prepare']) {
  let finish: (end: PlayEnd) => void = () => undefined;
  let report: (progress: PlayProgress) => void = () => undefined;
  const engine = {
    open: vi.fn(async () => null),
    prepare: vi.fn(prepare ?? (async (_first: File, _second: File, onStep: (step: PrepareStep) => void) => {
      for (const step of Object.keys(STEP_WORDS) as PrepareStep[]) onStep(step);
      return PLAN;
    })),
    play: vi.fn((onProgress: (progress: PlayProgress) => void) => new Promise<PlayEnd>((done) => { finish = done; report = onProgress; })),
    togglePause: vi.fn(() => false),
    stop: vi.fn(() => finish({ finished: false, problem: null })),
    dispose: vi.fn(),
  } satisfies BlendEngine;
  const load = vi.fn(async (): Promise<TryBlendModules> => ({ createTryBlend: () => engine, blendWords: () => WORDS }));
  return { engine, load, finish: (end: PlayEnd) => finish(end), report: (progress: PlayProgress) => report(progress) };
}

function open(made = doubles(), onSignUp: () => unknown = () => undefined) {
  const view = render(<TryBlend onSignUp={onSignUp} load={made.load} />);
  const picker = view.container.querySelector<HTMLInputElement>('input[type="file"]')!;
  const pick = (...files: File[]) => fireEvent.change(picker, { target: { files } });
  return { ...made, ...view, picker, pick };
}

describe('Blend two of your songs, on the landing page (cloud.try_blend)', () => {
  it('says what it is, that nothing leaves the device, and offers the picker', () => {
    const { picker, load } = open();
    expect(screen.getByRole('heading', { level: 2, name: 'Blend two of your songs' })).toBeInTheDocument();
    expect(screen.getByText('Your songs stay on this device. Nothing is uploaded and nothing is kept.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Choose two songs' })).toBeInTheDocument();
    // any number of audio files can be offered; only audio is asked for
    expect(picker.multiple).toBe(true);
    expect(picker.accept).toContain('audio/*');
    // the engine is not fetched for a visitor who never reaches for it
    expect(load).not.toHaveBeenCalled();
    expect(screen.queryByRole('button', { name: 'Blend them' })).toBeNull();
  });

  it('fetches the engine when the visitor reaches for the picker, and opens the picker on a press', () => {
    const { load, picker } = open();
    const pressed = vi.spyOn(picker, 'click');
    fireEvent.focus(screen.getByRole('button', { name: 'Choose two songs' }));
    expect(load).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole('button', { name: 'Choose two songs' }));
    expect(pressed).toHaveBeenCalledTimes(1);
    expect(load).toHaveBeenCalledTimes(1);
  });

  it('lists the two songs in the order they play, and can swap them or take one at a time', () => {
    const { pick } = open();
    pick(song('first.mp3'));
    expect(screen.getByRole('status')).toHaveTextContent('One song chosen: first.mp3. Choose one more.');
    expect(screen.queryByRole('button', { name: 'Blend them' })).toBeNull();
    pick(song('second.flac'));
    const names = () => within(screen.getByRole('list', { name: 'The songs you chose, in the order they play' })).getAllByRole('listitem').map((item) => item.textContent);
    expect(names()).toEqual(['1first.mp3 plays first', '2second.flac comes in second']);
    expect(screen.getByRole('status')).toHaveTextContent('Two songs chosen: first.mp3, then second.flac.');
    fireEvent.click(screen.getByRole('button', { name: 'Swap the order' }));
    expect(names()).toEqual(['1second.flac plays first', '2first.mp3 comes in second']);
  });

  it('takes the first two of a bigger choice and says so', () => {
    const { pick } = open();
    pick(song('a.mp3'), song('b.mp3'), song('c.mp3'));
    expect(screen.getByText('SelectaDJ blends two songs here, so it took the first two you chose.')).toBeInTheDocument();
    expect(screen.getAllByRole('listitem')).toHaveLength(2);
  });

  it('blends on a press, shows each real step, says what it chose and why, and makes no sound until Play', async () => {
    let step: (next: PrepareStep) => void = () => undefined;
    let ready: (plan: TryPlan) => void = () => undefined;
    const made = doubles((_first, _second, onStep) => { step = onStep; return new Promise<TryPlan>((done) => { ready = done; }); });
    const { pick, engine } = open(made);
    pick(song('first.mp3'), song('second.mp3'));
    fireEvent.click(await screen.findByRole('button', { name: 'Blend them' }));
    await waitFor(() => expect(engine.prepare).toHaveBeenCalledTimes(1));
    expect(engine.prepare.mock.calls[0].slice(0, 2).map((file) => (file as File).name)).toEqual(['first.mp3', 'second.mp3']);
    // the five steps, with the one running marked; a second press starts nothing new
    act(() => step('planning'));
    const steps = within(screen.getByRole('list', { name: 'What SelectaDJ is doing' })).getAllByRole('listitem');
    expect(steps).toHaveLength(5);
    expect(steps[3]).toHaveAttribute('aria-current', 'step');
    expect(steps[3]).toHaveTextContent('Measuring tempo and beat, and choosing the blend');
    expect(steps[0]).toHaveTextContent('(done)');
    expect(screen.getByRole('status')).toHaveTextContent('Measuring tempo and beat, and choosing the blend.');
    fireEvent.click(screen.getByRole('button', { name: 'Blending…' }));
    expect(engine.prepare).toHaveBeenCalledTimes(1);

    await act(async () => { ready(PLAN); });
    const result = screen.getByRole('heading', { level: 3, name: 'SelectaDJ chose: Blend, 16 bars' }).parentElement!;
    expect(result).toHaveFocus();
    expect(within(result).getByText(WORDS.why!)).toBeInTheDocument();
    for (const fact of WORDS.facts) expect(within(result).getByText(fact.text)).toBeInTheDocument();
    expect(within(result).getByText('The move is picked from the two songs’ tempo and beat. The key is shown as it was measured.')).toBeInTheDocument();
    expect(screen.getByRole('status')).toHaveTextContent('The blend is ready. SelectaDJ chose: Blend, 16 bars. Press Play the blend to hear it.');
    // never autoplay
    expect(engine.play).not.toHaveBeenCalled();
    expect(screen.getByText(/Sound starts only when you press Play\./)).toBeInTheDocument();
  });

  it('plays on a press with a bar that says where the blend is, can pause and stop, and ends on the way in', async () => {
    const signUp = vi.fn();
    const { pick, engine, report, finish } = open(doubles(), signUp);
    pick(song('first.mp3'), song('second.mp3'));
    fireEvent.click(await screen.findByRole('button', { name: 'Blend them' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Play the blend' }));
    expect(engine.play).toHaveBeenCalledTimes(1);
    act(() => report({ phase: 'playing', elapsed: 20, total: 53, mark: 12, window: 31, song: 0 }));
    const bar = screen.getByRole('progressbar', { name: 'The blend, playing' });
    expect(bar).toHaveAttribute('aria-valuenow', '20');
    expect(bar).toHaveAttribute('aria-valuemax', '53');
    expect(bar).toHaveAttribute('aria-valuetext', '0:20 of 0:53, the blend');
    fireEvent.click(screen.getByRole('button', { name: 'Pause' }));
    expect(engine.togglePause).toHaveBeenCalledTimes(1);
    expect(screen.getByRole('status')).toHaveTextContent('Paused.');
    expect(screen.getByRole('button', { name: 'Stop' })).toBeInTheDocument();
    // while it plays the songs cannot be changed under it
    expect(screen.queryByRole('button', { name: 'Choose different songs' })).toBeNull();

    await act(async () => { finish({ finished: true, problem: null }); });
    expect(screen.getByRole('status')).toHaveTextContent('The blend has finished.');
    expect(screen.getByRole('button', { name: 'Play it again' })).toBeInTheDocument();
    expect(screen.queryByRole('progressbar')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Create account' }));
    await waitFor(() => expect(signUp).toHaveBeenCalledTimes(1));
  });

  it('stops on a press and offers the blend again', async () => {
    const { pick, engine } = open();
    pick(song('first.mp3'), song('second.mp3'));
    fireEvent.click(await screen.findByRole('button', { name: 'Blend them' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Play the blend' }));
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Stop' })); });
    expect(engine.stop).toHaveBeenCalledTimes(1);
    expect(screen.getByRole('status')).toHaveTextContent('Stopped.');
    expect(screen.getByRole('button', { name: 'Play the blend' })).toBeInTheDocument();
  });

  it('says a problem aloud in plain words and lets the visitor choose again', async () => {
    const made = doubles(async () => { throw new Error('The second song could not be read as audio. Choose a different file.'); });
    const { pick } = open(made);
    pick(song('first.mp3'), song('notes.txt'));
    fireEvent.click(await screen.findByRole('button', { name: 'Blend them' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('The second song could not be read as audio. Choose a different file.');
    expect(screen.getByRole('button', { name: 'Choose different songs' })).toBeEnabled();
    expect(screen.getByRole('button', { name: 'Blend them' })).toBeInTheDocument();
    expect(screen.queryByRole('heading', { level: 3 })).toBeNull();
  });

  it('waits for the engine before offering Blend, so the sound is opened inside the press', async () => {
    const made = doubles();
    let arrive: (modules: TryBlendModules) => void = () => undefined;
    const load = vi.fn(() => new Promise<TryBlendModules>((done) => { arrive = done; }));
    const { pick } = open({ ...made, load });
    pick(song('first.mp3'), song('second.mp3'));
    expect(screen.getByRole('button', { name: 'Getting ready…' })).toBeDisabled();
    const modules = await made.load();
    await act(async () => { arrive(modules); });
    fireEvent.click(screen.getByRole('button', { name: 'Blend them' }));
    // opened in the press itself, before anything is awaited
    expect(made.engine.open).toHaveBeenCalledTimes(1);
    await screen.findByRole('button', { name: 'Play the blend' });
  });

  it('says so in plain words when the engine cannot be fetched, and tries again on the next press', async () => {
    const load = vi.fn(async (): Promise<TryBlendModules> => { throw new Error('Failed to fetch dynamically imported module'); });
    const { pick } = open({ ...doubles(), load });
    pick(song('first.mp3'), song('second.mp3'));
    fireEvent.click(await screen.findByRole('button', { name: 'Blend them' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('SelectaDJ could not load the blend on this connection. Check it, then press Blend them again.');
    expect(load).toHaveBeenCalledTimes(2);
  });

  it('lets the engine go when the page leaves', async () => {
    const { pick, engine, unmount } = open();
    pick(song('first.mp3'), song('second.mp3'));
    fireEvent.click(await screen.findByRole('button', { name: 'Blend them' }));
    await screen.findByRole('button', { name: 'Play the blend' });
    unmount();
    expect(engine.dispose).toHaveBeenCalledTimes(1);
  });
});
