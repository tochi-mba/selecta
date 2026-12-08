import { fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { fs, ROOT } from '../../test/sheets';
import { camelotCompatible } from '../deviceMusicDiscoveries';
import { LucySandbox } from './LucySandbox';
import {
  ARC, BEATMATCH_GAP, BRIDGE, CLIMBED, JUMP_FROM, JUMP_TO, PEAK, percent, QUEUE, REQUESTS, SCENARIOS, seamWords, tempoGap, wovenQueue,
} from './sandboxScenarios';

describe('the scripted scenarios say only what their numbers say', () => {
  it('the tempo jump is 26.7%, a fade, and the bridge brings it to 4.1%, beatmatched', () => {
    expect(percent(tempoGap(JUMP_FROM, JUMP_TO))).toBe('26.7%');
    expect(tempoGap(JUMP_FROM, JUMP_TO)).toBeGreaterThan(BEATMATCH_GAP);
    expect(seamWords(JUMP_FROM, JUMP_TO)).toMatch(/a fade$/);
    expect(percent(tempoGap(JUMP_FROM, BRIDGE))).toBe('4.1%');
    expect(seamWords(JUMP_FROM, BRIDGE)).toBe('4.1% apart in tempo, same key: a beatmatched blend');
    // the moved song lands beside one close enough to beatmatch, in a key that sits with it
    expect(tempoGap(CLIMBED, JUMP_TO)).toBeLessThanOrEqual(BEATMATCH_GAP);
    expect(camelotCompatible(CLIMBED.key, JUMP_TO.key)).toBe(true);
  });

  it('beatmatches at the same tempo gap as the planner (fit.py CLOSE_TEMPO), so the sandbox cannot drift from the real choice', () => {
    const planner = fs.readFileSync(`${ROOT}src/selecta/planner_core/fit.py`, 'utf8').match(/^CLOSE_TEMPO = ([\d.]+)$/m);
    expect(planner).not.toBeNull();
    expect(BEATMATCH_GAP).toBe(Number(planner![1]));
  });

  it('the two-hour arc is eight quarter hours, every key change sits with the one before, and the peak is the most energy', () => {
    expect(ARC).toHaveLength(8);
    for (let index = 1; index < ARC.length; index += 1) expect(camelotCompatible(ARC[index - 1].key, ARC[index].key), `${ARC[index - 1].key} to ${ARC[index].key}`).toBe(true);
    expect(PEAK.energy).toBe(Math.max(...ARC.map((block) => block.energy)));
    const arc = SCENARIOS.find((one) => one.id === 'arc')!;
    expect(arc.steps.at(-1)!.says).toContain('Every key change in the two hours is to a key that sits with the one before.');
  });

  it('each placed request is beatmatched with a key that sits beside the song before it, and the one that fits nowhere waits', () => {
    expect(REQUESTS).toHaveLength(4);
    for (const request of REQUESTS) {
      if (request.after === null) {
        expect(Math.min(...QUEUE.map((song) => tempoGap(song, request)))).toBeGreaterThan(BEATMATCH_GAP);
        continue;
      }
      const before = QUEUE[request.after];
      expect(tempoGap(before, request)).toBeLessThanOrEqual(BEATMATCH_GAP);
      expect(camelotCompatible(before.key, request.key)).toBe(true);
    }
    const woven = wovenQueue(4);
    expect(woven).toHaveLength(QUEUE.length + REQUESTS.length);
    expect(woven.at(-1)).toMatchObject({ request: true, waiting: true });
    // every neighbour pair the requests made in the queue blends cleanly
    const played = woven.filter((row) => !row.waiting).map((row) => row.song);
    for (let index = 1; index < played.length; index += 1) {
      expect(tempoGap(played[index - 1], played[index])).toBeLessThanOrEqual(BEATMATCH_GAP);
      expect(camelotCompatible(played[index - 1].key, played[index].key)).toBe(true);
    }
  });
});

describe('Meet Lucy on the landing page', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('is labelled an interactive preview and asks nothing of the network', () => {
    const fetched = vi.fn();
    vi.stubGlobal('fetch', fetched);
    render(<LucySandbox />);
    const card = screen.getByRole('region', { name: 'Meet Lucy' });
    expect(within(card).getByText('Interactive preview')).toBeInTheDocument();
    expect(card).toHaveTextContent('made-up songs');
    for (const scenario of SCENARIOS) {
      fireEvent.click(within(card).getByRole('button', { name: scenario.label }));
      for (let step = 1; step < scenario.steps.length; step += 1) fireEvent.click(within(card).getByRole('button', { name: 'Next step' }));
    }
    expect(fetched).not.toHaveBeenCalled();
  });

  it('steps through a job one press at a time, says each step, and starts again', () => {
    render(<LucySandbox />);
    const choice = screen.getByRole('button', { name: 'Fix a tempo jump' });
    expect(choice).toHaveAttribute('aria-pressed', 'false');
    fireEvent.click(choice);
    expect(choice).toHaveAttribute('aria-pressed', 'true');
    const bridge = SCENARIOS.find((one) => one.id === 'bridge')!;
    const steps = () => within(screen.getByRole('list', { name: 'What Lucy does' })).getAllByRole('listitem');
    expect(steps()).toHaveLength(1);
    expect(screen.getByText('Step 1 of 3')).toBeInTheDocument();
    // the newest step is said politely (Lucy's face keeps its own status line for her tricks)
    expect(screen.getByText(`Lucy: ${bridge.steps[0].says}`)).toHaveAttribute('role', 'status');
    expect(screen.getByRole('list', { name: 'The songs in order, with each transition' })).toHaveTextContent('26.7% apart in tempo');
    const next = screen.getByRole('button', { name: 'Next step' });
    fireEvent.click(next);
    fireEvent.click(next);
    expect(steps()).toHaveLength(3);
    expect(steps()[2]).toHaveAttribute('aria-current', 'step');
    expect(screen.getByRole('list', { name: 'The songs in order, with each transition' })).toHaveTextContent('4.1% apart in tempo, same key: a beatmatched blend');
    // the same button carries on as Start again, so keyboard focus is never dropped
    expect(next).toHaveTextContent('Start again');
    fireEvent.click(next);
    expect(steps()).toHaveLength(1);
  });

  it('weaves the four requests in, one press each, and keeps the one that does not fit waiting', () => {
    render(<LucySandbox />);
    fireEvent.click(screen.getByRole('button', { name: 'Fit in 4 requests' }));
    for (let step = 1; step < REQUESTS.length; step += 1) fireEvent.click(screen.getByRole('button', { name: 'Next step' }));
    const queue = screen.getByRole('list', { name: 'The queue, in the order it plays' });
    expect(within(queue).getAllByRole('listitem')).toHaveLength(QUEUE.length + REQUESTS.length);
    expect(queue).toHaveTextContent('Request, waiting for the wind-down');
  });

  it('keeps every job reachable by keyboard: plain buttons in a named group', () => {
    render(<LucySandbox />);
    const group = screen.getByRole('group', { name: 'Choose a job for Lucy' });
    const buttons = within(group).getAllByRole('button');
    expect(buttons.map((button) => button.textContent)).toEqual(SCENARIOS.map((one) => one.label));
    for (const button of buttons) expect(button.tagName).toBe('BUTTON');
    // the dots are decoration: hidden from screen readers
    expect(document.querySelector('.welcome-lucy-dots .dot-matrix')).toHaveAttribute('aria-hidden', 'true');
  });
});
