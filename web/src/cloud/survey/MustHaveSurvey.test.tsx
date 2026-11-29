import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { PLAYBACK_COMMAND_EVENT } from '../../devices/playbackWire';
import { ROOM_EVENT } from '../../rooms/useRoomSession';
import { clearToasts, Toaster } from '../../ui/toasts';
import { setTabBusy } from '../accountTabs';
import type { Account, Api } from '../api';
import { MustHaveSurvey } from './MustHaveSurvey';
import {
  BUSY_RETRY_MS, DRAFT_KEY, FEELING_QUESTION, FIRST_LOOK_MS, MAX_ANSWER, MEMORY_KEY, readMemory, remember, SETTLE_MS, SURVEY_FLAG, WORDS, WRITTEN,
  type Standing,
} from './mustHave';

// The survey prompt against a fake server: when it shows, when it steps back, what Answer now and
// Not now do, and that the form can be used with a keyboard and read by a screen reader.

const ACCOUNT = {
  user: { id: 'ann', email: 'ann@example.test', email_verified: true },
  workspace: { id: 'ws-ann', name: 'Personal', role: 'owner' },
  entitlement: { plan: 'free', plan_version: 1, storage_limit_bytes: 0, storage_used_bytes: 0, storage_state: 'ok' },
  features: { [SURVEY_FLAG]: true },
  feature_locks: {},
} as Account;

let clock = 0;
const now = () => clock;
type Call = { path: string; method: string; body: unknown; workspace?: string };

function server(first: Standing['state'] = 'due') {
  const calls: Call[] = [];
  const state = { standing: first as Standing['state'], fail: '' as string, dismissals: 0 };
  const api = vi.fn(async (path: string, init?: RequestInit, workspace?: string) => {
    const method = init?.method ?? 'GET';
    calls.push({ path, method, body: init?.body ? JSON.parse(String(init.body)) : undefined, workspace });
    if (state.fail) throw new Error(state.fail);
    if (path === '/account/survey' && method === 'GET') return { survey: 'must_have', ask: state.standing === 'due', state: state.standing };
    if (path === '/account/survey/dismiss') { state.dismissals += 1; return { dismissals: state.dismissals, ask_again: state.dismissals < 2 }; }
    return { recorded: true, already: false };
  }) as unknown as Api;
  const asked = () => calls.filter((call) => call.method === 'GET').length;
  return { api, calls, state, asked };
}

function mount(api: Api, features: Record<string, boolean> = { [SURVEY_FLAG]: true }) {
  return render(<><MustHaveSurvey api={api} account={{ ...ACCOUNT, features }} now={now} /><Toaster /></>);
}

/** The page looks for a quiet moment (it does so every two seconds, and when the tab comes back). */
async function look() {
  await act(async () => { fireEvent(document, new Event('visibilitychange')); });
}
const card = () => screen.queryByRole('region', { name: WORDS.title });

beforeEach(() => {
  clock = 10_000_000;
  window.history.pushState({}, '', '/library');
  setTabBusy({ playing: false, room: false, importing: false, uploading: false });
});
afterEach(() => {
  clearToasts();
  setTabBusy({ playing: false, room: false, importing: false, uploading: false });
});

async function shown(first: Standing['state'] = 'due') {
  const made = server(first);
  const view = mount(made.api);
  clock += FIRST_LOOK_MS;
  await look();
  await waitFor(() => expect(card()).toBeInTheDocument());
  return { ...made, view };
}

describe('MustHaveSurvey: when it shows', () => {
  it('draws nothing and asks the server nothing while the flag is off or unknown to the server', async () => {
    for (const features of [{ [SURVEY_FLAG]: false }, {}] as Record<string, boolean>[]) {
      const { api, calls } = server();
      const { container, unmount } = mount(api, features);
      clock += FIRST_LOOK_MS * 5;
      await look();
      expect(container.querySelector('.cloud-survey')).toBeNull();
      expect(calls).toEqual([]);
      unmount();
    }
  });

  it('waits out the first minute, then asks the server once and shows one quiet question', async () => {
    const { api, asked, calls } = server();
    mount(api);
    clock += FIRST_LOOK_MS - 1;
    await look();
    expect(asked()).toBe(0);
    expect(card()).toBeNull();
    clock += 1;
    await look();
    await waitFor(() => expect(card()).toBeInTheDocument());
    expect(calls).toEqual([{ path: '/account/survey', method: 'GET', body: undefined, workspace: 'ws-ann' }]);
    const question = within(card()!);
    expect(question.getByRole('status')).toHaveTextContent(WORDS.ask);
    expect(question.getByRole('button', { name: WORDS.open })).toBeInTheDocument();
    expect(question.getByRole('button', { name: WORDS.notNow })).toBeInTheDocument();
    // it is a line on the page, never a dialog over it
    expect(screen.queryByRole('dialog')).toBeNull();
    await look();
    expect(asked()).toBe(1);
  });

  it.each(['not_yet', 'later', 'answered', 'closed'] as const)('shows nothing when the server says %s, and does not ask again from this browser soon', async (state) => {
    const first = server(state);
    const { unmount } = mount(first.api);
    clock += FIRST_LOOK_MS;
    await look();
    await waitFor(() => expect(first.asked()).toBe(1));
    expect(card()).toBeNull();
    expect(readMemory('ann')?.state).toBe(state === 'answered' || state === 'closed' ? 'done' : 'wait');
    unmount();
    const second = server('due');
    mount(second.api);
    clock += FIRST_LOOK_MS;
    await look();
    expect(second.asked()).toBe(0);
    expect(card()).toBeNull();
  });

  it('asks nothing on Listen, in the editor, in a room or on Plan & billing, and asks once the page is a quiet one', async () => {
    const { api, asked } = server();
    mount(api);
    clock += FIRST_LOOK_MS;
    for (const path of ['/listen', '/mix/current/edit', '/rooms', '/account/billing', '/upload']) {
      window.history.pushState({}, '', path);
      await look();
      expect(asked(), path).toBe(0);
    }
    window.history.pushState({}, '', '/mixes');
    await look();
    await waitFor(() => expect(card()).toBeInTheDocument());
  });

  it('asks nothing while this tab plays, hosts a room, adds music or uploads', async () => {
    const { api, asked } = server();
    mount(api);
    clock += FIRST_LOOK_MS;
    for (const busy of [{ playing: true }, { room: true }, { importing: true }, { uploading: true }]) {
      setTabBusy({ playing: false, room: false, importing: false, uploading: false, ...busy });
      await look();
      expect(asked(), JSON.stringify(busy)).toBe(0);
    }
    setTabBusy({ playing: false, room: false, importing: false, uploading: false });
    await look();
    await waitFor(() => expect(card()).toBeInTheDocument());
  });

  it('never appears over a dialog or while someone is typing', async () => {
    const { api, asked } = server();
    mount(api);
    clock += FIRST_LOOK_MS;
    const dialog = document.body.appendChild(document.createElement('div'));
    dialog.setAttribute('role', 'dialog');
    await look();
    expect(asked()).toBe(0);
    dialog.remove();
    const box = document.body.appendChild(document.createElement('input'));
    box.focus();
    await look();
    expect(asked()).toBe(0);
    box.remove();
    fireEvent.keyDown(window, { key: 'a' });
    await look();
    expect(asked()).toBe(0);
    clock += 6_000;
    await look();
    await waitFor(() => expect(card()).toBeInTheDocument());
  });

  it('asks again later, and says nothing, when the account is busy or the server cannot be reached', async () => {
    const made = server('busy');
    mount(made.api);
    clock += FIRST_LOOK_MS;
    await look();
    await waitFor(() => expect(made.asked()).toBe(1));
    expect(card()).toBeNull();
    made.state.fail = 'offline';
    clock += BUSY_RETRY_MS;
    await look();
    await waitFor(() => expect(made.asked()).toBe(2));
    expect(card()).toBeNull();
    expect(screen.queryByRole('alert')).toBeNull();
    made.state.fail = '';
    made.state.standing = 'due';
    clock += BUSY_RETRY_MS - 1;
    await look();
    expect(made.asked()).toBe(2);
    clock += 1;
    await look();
    await waitFor(() => expect(card()).toBeInTheDocument());
    expect(readMemory('ann')).toBeUndefined();
  });
});

describe('MustHaveSurvey: stepping back', () => {
  it('goes away when music starts in this tab and comes back when it stops', async () => {
    await shown();
    setTabBusy({ playing: true });
    await look();
    expect(card()).toBeNull();
    setTabBusy({ playing: false });
    await look();
    expect(card()).toBeInTheDocument();
  });

  it('goes away on a page that is not quiet and comes back on one that is, without asking the server again', async () => {
    const { asked } = await shown();
    await act(async () => { window.history.pushState({}, '', '/listen'); });
    await look();
    expect(card()).toBeNull();
    await act(async () => { window.history.pushState({}, '', '/account'); });
    await look();
    expect(card()).toBeInTheDocument();
    expect(asked()).toBe(1);
  });

  it.each([PLAYBACK_COMMAND_EVENT, ROOM_EVENT])('steps back at once on %s and asks the server again once things have settled', async (event) => {
    const { asked, state } = await shown();
    await act(async () => { window.dispatchEvent(new Event(event)); });
    expect(card()).toBeNull();
    state.standing = 'busy';
    clock += SETTLE_MS - 1;
    await look();
    expect(asked()).toBe(1);
    clock += 1;
    await look();
    await waitFor(() => expect(asked()).toBe(2));
    expect(card()).toBeNull();
  });

  it('typing somewhere else never takes it away', async () => {
    await shown();
    const box = document.body.appendChild(document.createElement('input'));
    box.focus();
    fireEvent.keyDown(window, { key: 'a' });
    await look();
    expect(card()).toBeInTheDocument();
    box.remove();
  });

  it('hides when another tab of this browser answered', async () => {
    await shown();
    remember('ann', 'done', clock);
    await act(async () => { window.dispatchEvent(new StorageEvent('storage', { key: MEMORY_KEY, newValue: localStorage.getItem(MEMORY_KEY) })); });
    expect(card()).toBeNull();
  });
});

describe('MustHaveSurvey: Not now', () => {
  it('tells the server, goes away for this visit and remembers', async () => {
    const { calls, asked } = await shown();
    await userEvent.click(screen.getByRole('button', { name: WORDS.notNow }));
    expect(card()).toBeNull();
    await waitFor(() => expect(calls.at(-1)).toEqual({ path: '/account/survey/dismiss', method: 'POST', body: undefined, workspace: 'ws-ann' }));
    expect(readMemory('ann')?.state).toBe('wait');
    clock += BUSY_RETRY_MS * 3;
    await look();
    expect(card()).toBeNull();
    expect(asked()).toBe(1);
  });

  it('remembers for good once the server says it will not ask again', async () => {
    const { state } = await shown();
    state.dismissals = 1;
    await userEvent.click(screen.getByRole('button', { name: WORDS.notNow }));
    await waitFor(() => expect(readMemory('ann')?.state).toBe('done'));
  });

  it('still goes away when the server could not be told', async () => {
    const { state } = await shown();
    state.fail = 'offline';
    await userEvent.click(screen.getByRole('button', { name: WORDS.notNow }));
    expect(card()).toBeNull();
    expect(screen.queryByRole('alert')).toBeNull();
    expect(readMemory('ann')?.state).toBe('wait');
  });
});

describe('MustHaveSurvey: answering', () => {
  async function open() {
    const made = await shown();
    await userEvent.click(screen.getByRole('button', { name: WORDS.open }));
    const dialog = await screen.findByRole('dialog', { name: WORDS.title });
    return { ...made, dialog, form: within(dialog) };
  }

  it('opens the four questions in a named dialog, each with its label, the last three optional', async () => {
    const { dialog, form } = await open();
    expect(dialog).toHaveAttribute('aria-modal', 'true');
    const group = form.getByRole('radiogroup', { name: FEELING_QUESTION });
    expect(group).toHaveAttribute('aria-required', 'true');
    expect(within(group).getAllByRole('radio').map((radio) => (radio as HTMLInputElement).labels?.[0].textContent)).toEqual(
      ['Very disappointed', 'Somewhat disappointed', 'Not disappointed', 'I no longer use it'],
    );
    for (const question of WRITTEN) {
      const box = form.getByRole('textbox', { name: new RegExp(question.label.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')) });
      expect(box).toHaveAttribute('maxlength', String(MAX_ANSWER));
      expect(box).not.toBeRequired();
    }
    expect(form.getByText(WORDS.kept)).toBeInTheDocument();
    expect(form.getByRole('button', { name: WORDS.send })).toHaveAttribute('type', 'submit');
  });

  it('asks for the first answer before sending, in words tied to the group', async () => {
    const { form, calls } = await open();
    await userEvent.click(form.getByRole('button', { name: WORDS.send }));
    const alert = await form.findByRole('alert');
    expect(alert).toHaveTextContent(WORDS.choose);
    const group = form.getByRole('radiogroup');
    expect(group).toHaveAttribute('aria-invalid', 'true');
    expect(group).toHaveAttribute('aria-describedby', alert.id);
    expect(form.getAllByRole('radio')[0]).toHaveFocus();
    expect(calls.filter((call) => call.method === 'POST')).toEqual([]);
    await userEvent.click(form.getByRole('radio', { name: 'Not disappointed' }));
    expect(form.queryByRole('alert')).toBeNull();
  });

  it('sends the answers, thanks the member, and is gone for good', async () => {
    const { form, calls, asked } = await open();
    await userEvent.click(form.getByRole('radio', { name: 'Very disappointed' }));
    await userEvent.type(form.getByRole('textbox', { name: /main benefit/ }), '  No dead air ');
    await userEvent.type(form.getByRole('textbox', { name: /How can we improve/ }), 'A sleep timer');
    await userEvent.click(form.getByRole('button', { name: WORDS.send }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(calls.at(-1)).toEqual({
      path: '/account/survey', method: 'POST', workspace: 'ws-ann',
      body: { feeling: 'very_disappointed', who_benefits: '', main_benefit: 'No dead air', improve: 'A sleep timer' },
    });
    expect(card()).toBeNull();
    expect(await screen.findByText(WORDS.thanks)).toBeInTheDocument();
    expect(readMemory('ann')?.state).toBe('done');
    expect(sessionStorage.getItem(DRAFT_KEY)).toBeNull();
    clock += BUSY_RETRY_MS * 3;
    await look();
    expect(asked()).toBe(1);
    expect(card()).toBeNull();
  });

  it('can be answered with the keyboard alone', async () => {
    const { form, calls } = await open();
    const radios = form.getAllByRole('radio');
    radios[0].focus();
    await userEvent.keyboard(' ');
    expect(radios[0]).toBeChecked();
    await userEvent.tab();
    expect(form.getByRole('textbox', { name: /What kind of person/ })).toHaveFocus();
    await userEvent.keyboard('Hosts');
    await userEvent.tab();
    await userEvent.tab();
    await userEvent.tab();
    expect(form.getByRole('button', { name: WORDS.send })).toHaveFocus();
    await userEvent.keyboard('{Enter}');
    await waitFor(() => expect(calls.at(-1)?.method).toBe('POST'));
    expect((calls.at(-1)?.body as { who_benefits: string }).who_benefits).toBe('Hosts');
  });

  it('keeps what was written when the send fails, says so, and sends it on the next try', async () => {
    const { form, state, calls } = await open();
    await userEvent.click(form.getByRole('radio', { name: 'Somewhat disappointed' }));
    await userEvent.type(form.getByRole('textbox', { name: /How can we improve/ }), 'Cheaper');
    state.fail = 'SelectaDJ’s service isn’t answering right now. Try again in a moment.';
    await userEvent.click(form.getByRole('button', { name: WORDS.send }));
    expect(await form.findByRole('alert')).toHaveTextContent('isn’t answering right now. Try again in a moment. What you wrote is still here.');
    expect(form.getByRole('textbox', { name: /How can we improve/ })).toHaveValue('Cheaper');
    expect(form.getByRole('radio', { name: 'Somewhat disappointed' })).toBeChecked();
    expect(screen.getByRole('dialog')).toBeInTheDocument();
    state.fail = '';
    await userEvent.click(form.getByRole('button', { name: WORDS.send }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(calls.filter((call) => call.method === 'POST')).toHaveLength(2);
  });

  it('Escape closes the questions, gives focus back to Answer now, and keeps the draft', async () => {
    const { form } = await open();
    await userEvent.click(form.getByRole('radio', { name: 'Not disappointed' }));
    await userEvent.type(form.getByRole('textbox', { name: /main benefit/ }), 'Half a thought');
    await userEvent.keyboard('{Escape}');
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(card()).toBeInTheDocument();
    expect(screen.getByRole('button', { name: WORDS.open })).toHaveFocus();
    await userEvent.click(screen.getByRole('button', { name: WORDS.open }));
    const again = within(await screen.findByRole('dialog', { name: WORDS.title }));
    expect(again.getByRole('radio', { name: 'Not disappointed' })).toBeChecked();
    expect(again.getByRole('textbox', { name: /main benefit/ })).toHaveValue('Half a thought');
  });

  it('stays open while music starts elsewhere: nothing typed is pulled away', async () => {
    const { form } = await open();
    await userEvent.type(form.getByRole('textbox', { name: /main benefit/ }), 'Still typing');
    await act(async () => { window.dispatchEvent(new Event(PLAYBACK_COMMAND_EVENT)); });
    setTabBusy({ playing: true });
    await look();
    expect(screen.getByRole('dialog', { name: WORDS.title })).toBeInTheDocument();
    expect(form.getByRole('textbox', { name: /main benefit/ })).toHaveValue('Still typing');
  });
});
