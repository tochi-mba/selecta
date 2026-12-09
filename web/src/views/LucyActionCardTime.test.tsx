import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import type { ChatAction } from '../lucy/types';
import { ActionCard, type ActionHandlers } from './LucyActionCard';

const handlers = { player: null, onUpdate: vi.fn() } as ActionHandlers;
// 16:14 today, local time, in seconds
const at = new Date();
at.setHours(16, 14, 0, 0);
const appliedAt = Math.floor(at.getTime() / 1000);

const applied: ChatAction = {
  id: 'act_1', kind: 'mix.apply', status: 'applied', title: 'Cut the old songs', summary: '',
  preview: null, options: [{ id: 'apply', label: 'Apply', primary: true }],
  result: { message: 'Done: your mix now has 32 songs', next_up: { title: '42 - Rihanna - S&M', artist: 'Unknown artist' } },
  undo: { available: false }, error: null, run_on_page: null,
  conversation_id: 'cv_1', turn_id: 'turn_1', created_at: appliedAt - 600, updated_at: appliedAt,
};

describe('an action card whose state changed after later messages', () => {
  it('says when its state was reached', () => {
    render(<ActionCard action={applied} handlers={handlers} changedLater />);
    const time = at.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' });
    expect(screen.getByText(`Applied ${time}`)).toBeTruthy();
    // the next song is named clean, not as its file was tagged
    expect(screen.getByText(/Rihanna - S&M/).textContent).not.toMatch(/42/);
  });

  it('keeps its plain state line otherwise', () => {
    render(<ActionCard action={{ ...applied, id: 'act_2' }} handlers={handlers} />);
    expect(screen.getByText('Done')).toBeTruthy();
  });
});
