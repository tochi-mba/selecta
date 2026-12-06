import { readFileSync } from 'node:fs';
import { afterEach, describe, expect, it, vi } from 'vitest';

// Pressing an upload notification on a phone (T-20261130-1405): the phone shows it through the
// service worker (public/cloud-sw.js), run here in a made-up worker, which brings SelectaDJ
// forward at Upload music; the page moves itself when asked (uploadAway.ts openFromWorker).

const navigate = vi.fn();
vi.mock('../../router', () => ({ navigate: (to: string) => navigate(to) }));

const ORIGIN = 'https://selecta.test';

type Tab = { url: string; focused: boolean; focus: ReturnType<typeof vi.fn>; postMessage: ReturnType<typeof vi.fn>; navigate: ReturnType<typeof vi.fn> };

/** A browser tab at `path`. `answers`: its page says it opened the page asked for. */
function tab(path: string, { focused = false, answers = true } = {}): Tab {
  const one: Tab = {
    url: `${ORIGIN}${path}`,
    focused,
    focus: vi.fn(async () => one),
    postMessage: vi.fn((_message: unknown, ports: MessagePort[]) => { if (answers) ports[0].postMessage('opened'); }),
    navigate: vi.fn(async (to: string) => { one.url = `${ORIGIN}${to}`; return one; }),
  };
  return one;
}

/** cloud-sw.js in a made-up worker with these tabs open. */
function worker(tabs: Tab[]) {
  const heard = new Map<string, (event: unknown) => void>();
  const openWindow = vi.fn(async () => null);
  const self = {
    location: { origin: ORIGIN },
    addEventListener: (type: string, listener: (event: unknown) => void) => { heard.set(type, listener); },
    skipWaiting: async () => undefined,
    clients: { claim: async () => undefined, matchAll: async () => tabs, openWindow },
  };
  new Function('self', readFileSync(`${process.cwd()}/public/cloud-sw.js`, 'utf8'))(self);
  const press = async (data?: unknown) => {
    let work: Promise<unknown> = Promise.resolve();
    const notification = { data, close: vi.fn() };
    heard.get('notificationclick')!({ notification, waitUntil: (promise: Promise<unknown>) => { work = promise; } });
    await work;
    return notification;
  };
  return { press, openWindow };
}

afterEach(() => navigate.mockReset());

describe('pressing an upload notification shown by the service worker', () => {
  it('brings the SelectaDJ tab forward, and it opens Upload music itself', async () => {
    const room = tab('/r/abc');
    const library = tab('/library');
    const { press, openWindow } = worker([room, library]);
    const notification = await press({ open: '/upload' });
    expect(notification.close).toHaveBeenCalled();
    expect(library.focus).toHaveBeenCalled();
    expect(library.postMessage).toHaveBeenCalledWith({ type: 'cloud-open', path: '/upload' }, expect.any(Array));
    // the page moved itself, so an upload going on in it carries on
    expect(library.navigate).not.toHaveBeenCalled();
    expect(openWindow).not.toHaveBeenCalled();
    // a room's screen is never taken over
    expect(room.focus).not.toHaveBeenCalled();
  });

  it('loads Upload music in a tab whose page does not answer', async () => {
    const library = tab('/library', { answers: false });
    await worker([library]).press({ open: '/upload' });
    expect(library.navigate).toHaveBeenCalledWith('/upload');
  });

  it('brings forward a tab already on Upload music without moving it', async () => {
    const library = tab('/library', { focused: true });
    const upload = tab('/upload');
    await worker([library, upload]).press({ open: '/upload' });
    expect(upload.focus).toHaveBeenCalled();
    expect(upload.postMessage).not.toHaveBeenCalled();
    expect(library.focus).not.toHaveBeenCalled();
  });

  it('opens a new tab at Upload music when no SelectaDJ tab is open', async () => {
    const { press, openWindow } = worker([tab('/kiosk')]);
    await press({ open: '/upload' });
    expect(openWindow).toHaveBeenCalledWith('/upload');
  });

  it('opens nothing off this site, and with no page named only brings SelectaDJ forward', async () => {
    const library = tab('/library');
    const { press, openWindow } = worker([library]);
    await press({ open: 'https://elsewhere.test/upload' });
    await press({ open: '/api/uploads' });
    await press();
    expect(library.focus).toHaveBeenCalledTimes(3);
    expect(library.postMessage).not.toHaveBeenCalled();
    expect(library.navigate).not.toHaveBeenCalled();
    expect(openWindow).not.toHaveBeenCalled();
    const none = worker([]);
    await none.press({ open: '//elsewhere.test/upload' });
    expect(none.openWindow).toHaveBeenCalledWith('/');
  });
});

describe('the page asked to open Upload music', () => {
  it('names Upload music on a member’s own upload notifications only', async () => {
    const { uploadNotice } = await import('./uploadAway');
    expect(uploadNotice('All 3 songs were added.', 'ws').data).toEqual({ open: '/upload' });
    expect(uploadNotice('All 3 songs were added.', 'ws/venue').data).toBeUndefined();
  });

  it('opens the page the service worker names, and says it did', async () => {
    const { openFromWorker } = await import('./uploadAway');
    const port = { postMessage: vi.fn() };
    openFromWorker({ data: { type: 'cloud-open', path: '/upload' }, ports: [port as unknown as MessagePort] });
    expect(navigate).toHaveBeenCalledWith('/upload');
    expect(port.postMessage).toHaveBeenCalledWith('opened');
    for (const data of [{ type: 'cloud-open', path: '//elsewhere.test/x' }, { type: 'cloud-open', path: 'https://elsewhere.test' }, { type: 'other', path: '/upload' }, null]) {
      openFromWorker({ data, ports: [] });
    }
    expect(navigate).toHaveBeenCalledTimes(1);
  });
});
