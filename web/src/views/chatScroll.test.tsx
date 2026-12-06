import { act, renderHook } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { END_PX, followBy, PEEK_PX, spacerFor, useChatScroll } from './chatScroll';

const VIEW = 600;
const rect = (top: number, height: number) => ({ top, bottom: top + height, height, left: 0, right: 300, width: 300, x: 0, y: top, toJSON: () => ({}) }) as DOMRect;

/** A drawer-like chat: a 600px box that scrolls, holding a transcript of parts with set heights.
 * jsdom lays nothing out, so each part's place comes from the heights above it. */
function chat(heights: Array<[string, number]>) {
  const box = document.createElement('div');
  const root = document.createElement('section');
  const log = document.createElement('div');
  log.setAttribute('role', 'log');
  const list = document.createElement('ol');
  list.className = 'lucy-log';
  log.append(list);
  const spacer = document.createElement('div');
  spacer.className = 'lucy-log-spacer';
  root.append(log, spacer);
  box.append(root);
  document.body.append(box);
  let top = 0;
  const items: HTMLElement[] = [];
  const spacerHeight = () => parseFloat(spacer.style.height) || 0;
  const total = () => items.reduce((sum, one) => sum + Number(one.dataset.h), 0) + spacerHeight();
  const offsetOf = (item: HTMLElement) => items.slice(0, items.indexOf(item)).reduce((sum, one) => sum + Number(one.dataset.h), 0);
  let viewHeight = () => VIEW;
  Object.defineProperty(box, 'clientHeight', { get: () => viewHeight() });
  Object.defineProperty(box, 'scrollHeight', { get: total });
  Object.defineProperty(box, 'scrollTop', { get: () => top, set: (value: number) => { top = Math.max(0, Math.min(value, Math.max(0, total() - VIEW))); } });
  box.getBoundingClientRect = () => rect(0, viewHeight());
  const add = (className: string, height: number) => {
    const item = document.createElement('li');
    item.className = className;
    item.dataset.h = String(height);
    item.getBoundingClientRect = () => rect(offsetOf(item) - top, Number(item.dataset.h));
    items.push(item);
    list.append(item);
    return item;
  };
  for (const [className, height] of heights) add(className, height);
  return { box, root, spacer, add, spacerHeight, total, setViewHeight: (next: () => number) => { viewHeight = next; }, top: () => top, scrollTo: (value: number) => { box.scrollTop = value; } };
}

function follow(world: ReturnType<typeof chat>, options: { openAt?: 'page' | 'latest'; ongoing?: boolean } = {}) {
  let key = 0;
  const hook = renderHook(({ contentKey }) => {
    const scroll = useChatScroll({ scroller: () => world.box, log: () => world.root, contentKey, active: true, scope: 'c1', ...options });
    scroll.spacerRef(world.spacer);
    return scroll;
  }, { initialProps: { contentKey: 'k0' } });
  const changed = () => { key += 1; hook.rerender({ contentKey: `k${key}` }); };
  return { ...hook, changed };
}

/** The person moves the box themselves: a wheel, then the scroll it makes. */
function yourScroll(world: ReturnType<typeof chat>, to: number) {
  act(() => {
    world.box.dispatchEvent(new Event('wheel'));
    world.scrollTo(to);
    world.box.dispatchEvent(new Event('scroll'));
  });
}

afterEach(() => { document.body.innerHTML = ''; });

describe('the arithmetic', () => {
  it('follows only far enough to show the newest part, and never past its start', () => {
    expect(followBy({ top: 100, bottom: 300 }, { top: 0, bottom: 600 })).toBe(0);
    expect(followBy({ top: 500, bottom: 700 }, { top: 0, bottom: 600 })).toBe(100);
    // taller than the view: its start stops a peek under the top
    expect(followBy({ top: 300, bottom: 1500 }, { top: 0, bottom: 600 })).toBe(300 - PEEK_PX);
    expect(followBy({ top: -40, bottom: 900 }, { top: 0, bottom: 600 })).toBe(0);
  });

  it('makes room for the message to reach the top, and none once the turn fills the view', () => {
    expect(spacerFor(750, 800, { top: 0, bottom: 600 })).toBe(600 - PEEK_PX - 50);
    expect(spacerFor(100, 2000, { top: 0, bottom: 600 })).toBe(0);
  });
});

describe('UF-0387-07 sending keeps what matters in view, and streaming never takes away your place', () => {
  it('puts your message at the top when you send, then shows the steps under it and a long answer from its start', () => {
    const world = chat([['lucy-msg is-assistant', 400], ['lucy-msg is-user', 50], ['lucy-msg is-assistant', 300]]);
    const view = follow(world);
    act(() => view.result.current.sent());
    world.add('lucy-msg is-user is-sending', 50);
    view.changed();
    // your message sits a peek under the top, with room made under it
    expect(world.top()).toBe(750 - PEEK_PX);
    expect(world.spacerHeight()).toBe(VIEW - PEEK_PX - 50);

    // Lucy's steps fit under it: nothing moves
    world.add('lucy-log-plan', 200);
    view.changed();
    expect(world.top()).toBe(750 - PEEK_PX);

    // a long answer: its start comes to the top, its tail is not chased
    const answer = world.add('lucy-msg is-assistant', 900);
    view.changed();
    expect(answer.getBoundingClientRect().top).toBe(PEEK_PX);
  });

  it('keeps a card that asks you to decide in view when it arrives under the answer', () => {
    const world = chat([['lucy-msg is-user', 50]]);
    const view = follow(world);
    act(() => view.result.current.sent());
    world.add('lucy-msg is-user', 50);
    view.changed();
    world.add('lucy-log-plan', 300);
    world.add('lucy-msg is-assistant', 250);
    const card = world.add('lucy-log-action', 180);
    view.changed();
    const shown = card.getBoundingClientRect();
    expect(shown.top).toBeGreaterThanOrEqual(0);
    expect(shown.bottom).toBeLessThanOrEqual(VIEW);
  });

  it('a finished conversation stays where the page opened it, at its top', () => {
    const world = chat([['lucy-msg is-user', 50], ['lucy-msg is-assistant', 900], ['lucy-msg is-user', 50], ['lucy-msg is-assistant', 900]]);
    const view = follow(world);
    world.add('lucy-note', 40);
    view.changed();
    expect(world.top()).toBe(0);
  });

  it('counts nothing a conversation held when it opened, only what arrives after its messages are in', () => {
    // the page draws the transcript empty first, then the conversation's messages arrive all at once
    const world = chat([]);
    const hook = renderHook(({ contentKey, loaded }) => {
      const scroll = useChatScroll({ scroller: () => world.box, log: () => world.root, contentKey, active: true, scope: 'c1', loaded });
      scroll.spacerRef(world.spacer);
      return scroll;
    }, { initialProps: { contentKey: 'empty', loaded: false } });
    for (const [className, height] of [['lucy-msg is-user', 50], ['lucy-log-plan', 200], ['lucy-msg is-assistant', 900]] as const) world.add(className, height);
    hook.rerender({ contentKey: 'opened', loaded: true });
    expect(hook.result.current.fresh).toBe(0);
    world.add('lucy-msg is-user', 50);
    hook.rerender({ contentKey: 'later', loaded: true });
    expect(hook.result.current.fresh).toBe(1);
  });

  it('counts nothing of another conversation opened in its place', () => {
    const world = chat([['lucy-msg is-user', 50], ['lucy-msg is-assistant', 900]]);
    const hook = renderHook(({ contentKey, loaded, scope }) => {
      const scroll = useChatScroll({ scroller: () => world.box, log: () => world.root, contentKey, active: true, scope, loaded });
      scroll.spacerRef(world.spacer);
      return scroll;
    }, { initialProps: { contentKey: 'one', loaded: true, scope: 'c1' } });
    // the page asks for c2: one render still shows c1, then the view empties, then c2 arrives
    hook.rerender({ contentKey: 'one', loaded: true, scope: 'c2' });
    world.root.querySelectorAll('.lucy-log > li').forEach((item) => item.remove());
    hook.rerender({ contentKey: 'empty', loaded: false, scope: 'c2' });
    for (const [className, height] of [['lucy-msg is-user', 50], ['lucy-log-plan', 200], ['lucy-msg is-assistant', 900]] as const) world.add(className, height);
    hook.rerender({ contentKey: 'two', loaded: true, scope: 'c2' });
    expect(hook.result.current.fresh).toBe(0);
  });

  it('leaves you where you are once you scroll up, counts what is new, and takes you to it only when asked', () => {
    const world = chat([['lucy-msg is-user', 50], ['lucy-msg is-assistant', 900]]);
    const view = follow(world, { ongoing: true });
    yourScroll(world, 100);
    world.add('lucy-log-plan', 200);
    view.changed();
    world.add('lucy-msg is-assistant', 300);
    view.changed();
    expect(world.top()).toBe(100);
    expect(view.result.current.fresh).toBe(2);

    act(() => view.result.current.jump());
    expect(view.result.current.fresh).toBe(0);
    const last = world.root.querySelector<HTMLElement>('.lucy-log > li:last-child')!.getBoundingClientRect();
    expect(last.bottom).toBeLessThanOrEqual(VIEW);
  });

  it('follows again once you scroll back to the end yourself', () => {
    const world = chat([['lucy-msg is-user', 50], ['lucy-msg is-assistant', 900]]);
    const view = follow(world, { ongoing: true });
    yourScroll(world, 0);
    yourScroll(world, 50 + 900 - VIEW - END_PX / 2);
    const added = world.add('lucy-log-plan', 200);
    view.changed();
    expect(added.getBoundingClientRect().bottom).toBeLessThanOrEqual(VIEW);
    expect(view.result.current.fresh).toBe(0);
  });

  it('a scroll it made itself is never taken as yours', () => {
    const world = chat([['lucy-msg is-user', 50], ['lucy-msg is-assistant', 900]]);
    const view = follow(world, { ongoing: true });
    act(() => {
      world.scrollTo(0);
      world.box.dispatchEvent(new Event('scroll'));
    });
    const added = world.add('lucy-log-plan', 200);
    view.changed();
    expect(added.getBoundingClientRect().bottom).toBeLessThanOrEqual(VIEW);
  });
});

/** A finger on the box: it goes down, drags (the scroll that makes), and the page reports each step. */
function finger(world: ReturnType<typeof chat>) {
  const fire = (type: string, target: EventTarget = world.box) => act(() => { target.dispatchEvent(new Event(type, { bubbles: true })); });
  return {
    down: () => fire('touchstart'),
    move: (to: number) => { fire('touchmove'); act(() => { world.scrollTo(to); world.box.dispatchEvent(new Event('scroll')); }); },
    coast: (to: number) => act(() => { world.scrollTo(to); world.box.dispatchEvent(new Event('scroll')); }),
    up: () => fire('touchend', window),
  };
}

describe('a finger scrolling Lucy on a phone', () => {
  afterEach(() => { vi.useRealTimers(); });

  it('is never pulled back to the newest part while it drags, however much arrives', () => {
    const world = chat([['lucy-msg is-user', 50], ['lucy-msg is-assistant', 1400]]);
    const view = follow(world, { ongoing: true });
    const touch = finger(world);
    world.scrollTo(500);
    touch.down();
    // a resize with nothing scrolled yet (the address bar, a streaming step) must not take the view
    world.add('lucy-log-plan', 200);
    view.changed();
    const held = world.top();
    expect(held).toBe(500);
    touch.move(held - 120);
    world.add('lucy-msg is-assistant', 300);
    view.changed();
    world.add('lucy-log-plan', 100);
    view.changed();
    expect(world.top()).toBe(held - 120);
    touch.up();
    expect(view.result.current.fresh).toBe(2);
  });

  it('keeps the swipe its own while it coasts after the finger lifts, so a late scroll is still yours', () => {
    vi.useFakeTimers();
    vi.setSystemTime(0);
    const world = chat([['lucy-msg is-user', 50], ['lucy-msg is-assistant', 1400]]);
    const view = follow(world, { ongoing: true });
    const touch = finger(world);
    touch.down();
    touch.move(600);
    touch.up();
    // the fling carries on well past the old 350 ms window, one frame at a time
    for (let at = 16, to = 560; at <= 900; at += 16, to -= 6) {
      act(() => { vi.setSystemTime(at); });
      touch.coast(to);
    }
    // it came to rest away from the end: reading, so new parts are counted, never chased
    const rested = world.top();
    world.add('lucy-log-plan', 200);
    view.changed();
    expect(world.top()).toBe(rested);
    expect(view.result.current.fresh).toBe(1);
  });

  it('catches up with what arrived once the finger and its coasting are done, if it was following', () => {
    vi.useFakeTimers();
    vi.setSystemTime(0);
    const world = chat([['lucy-msg is-user', 50], ['lucy-msg is-assistant', 900]]);
    const view = follow(world, { ongoing: true });
    world.scrollTo(900 + 50 - VIEW);
    const touch = finger(world);
    touch.down();
    const added = world.add('lucy-log-plan', 200);
    view.changed();
    // held still while the finger is down
    expect(added.getBoundingClientRect().bottom).toBeGreaterThan(VIEW);
    touch.up();
    act(() => { vi.advanceTimersByTime(600); });
    expect(added.getBoundingClientRect().bottom).toBeLessThanOrEqual(VIEW);
  });

  it('a wheel still lets the page follow the moment it stops, as before', () => {
    const world = chat([['lucy-msg is-user', 50], ['lucy-msg is-assistant', 900]]);
    const view = follow(world, { ongoing: true });
    yourScroll(world, 50 + 900 - VIEW);
    const added = world.add('lucy-log-plan', 200);
    view.changed();
    expect(added.getBoundingClientRect().bottom).toBeLessThanOrEqual(VIEW);
  });
});

describe('a box that has grown to hold the whole chat', () => {
  it('never asks for a spacer taller than the screen, so it cannot feed on itself', () => {
    const world = chat([['lucy-msg is-user', 50], ['lucy-msg is-assistant', 400]]);
    // no height of its own: it is as tall as everything inside it, the spacer too
    world.setViewHeight(() => world.total());
    const view = follow(world, { ongoing: true });
    act(() => view.result.current.sent());
    world.add('lucy-msg is-user is-sending', 50);
    for (let round = 0; round < 6; round += 1) view.changed();
    expect(world.spacerHeight()).toBeLessThanOrEqual(window.innerHeight);
  });
});

describe('holding a reader’s place where the browser cannot (Safari before 27)', () => {
  afterEach(() => { vi.unstubAllGlobals(); });

  const reading = () => {
    const world = chat([['lucy-msg is-user', 300], ['lucy-msg is-assistant', 300], ['lucy-msg is-user', 300], ['lucy-msg is-assistant', 900]]);
    const view = follow(world);
    yourScroll(world, 700);
    return { world, view };
  };

  it('puts the place back when a part above it grows', () => {
    vi.stubGlobal('CSS', { supports: () => false });
    const { world, view } = reading();
    // the second part (above the view's top) opens 200px taller
    (world.root.querySelectorAll('li')[1] as HTMLElement).dataset.h = '500';
    act(() => view.changed());
    expect(world.top()).toBe(900);
  });

  it('leaves it to a browser that anchors scrolling itself', () => {
    vi.stubGlobal('CSS', { supports: (rule: string) => rule === 'overflow-anchor: auto' });
    const { world, view } = reading();
    (world.root.querySelectorAll('li')[1] as HTMLElement).dataset.h = '500';
    act(() => view.changed());
    expect(world.top()).toBe(700);
  });
});
