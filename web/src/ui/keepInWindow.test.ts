import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { keepMenuInWindow, keepTipInWindow } from './controls';

// Menus and tooltips stay inside the window (T-20261201-bd41, T-20261201-b1a1). jsdom draws
// nothing, so each test gives the boxes the sizes Edge measured at 320 px.

const innerWidth = window.innerWidth;
const innerHeight = window.innerHeight;

function sized(element: HTMLElement, box: { width: number; height: number; left?: number; top?: number }) {
  Object.defineProperty(element, 'offsetWidth', { configurable: true, get: () => box.width });
  Object.defineProperty(element, 'offsetHeight', { configurable: true, get: () => box.height });
  Object.defineProperty(element, 'offsetLeft', { configurable: true, get: () => box.left ?? 0 });
  Object.defineProperty(element, 'offsetTop', { configurable: true, get: () => box.top ?? 0 });
}

function placed(element: HTMLElement, rect: { left: number; top: number; width: number; height: number }) {
  element.getBoundingClientRect = () => ({ ...rect, x: rect.left, y: rect.top, right: rect.left + rect.width, bottom: rect.top + rect.height, toJSON: () => rect }) as DOMRect;
}

beforeEach(() => {
  Object.defineProperty(window, 'innerWidth', { configurable: true, value: 320 });
  Object.defineProperty(window, 'innerHeight', { configurable: true, value: 640 });
});

afterEach(() => {
  Object.defineProperty(window, 'innerWidth', { configurable: true, value: innerWidth });
  Object.defineProperty(window, 'innerHeight', { configurable: true, value: innerHeight });
  document.body.innerHTML = '';
});

function menu(buttonLeft: number, listWidth = 190) {
  const holder = document.createElement('div');
  const list = document.createElement('div');
  holder.append(list);
  document.body.append(holder);
  placed(holder, { left: buttonLeft, top: 26, width: 44, height: 44 });
  // as the stylesheet hangs it: under the button, from the button's right edge
  sized(list, { width: listWidth, height: 168, left: 44 - listWidth, top: 48 });
  return list;
}

describe('a menu near the middle of a 320 px screen', () => {
  it('moves along to the window’s edge instead of flipping off the other side', () => {
    // the theme button where Edge draws it at 320 px: its list would start at -3 px
    const list = menu(143);
    keepMenuInWindow(list, list.parentElement!);
    expect(list.style.right).toBe('auto');
    // 8 px from the window's left edge, so it ends at 198 px, not 333 px
    expect(list.style.left).toBe('-135px');
  });

  it('stays where the stylesheet put it when all of it is inside', () => {
    const list = menu(213);
    keepMenuInWindow(list, list.parentElement!);
    expect(list.style.left).toBe('');
    expect(list.style.right).toBe('');
  });

  it('is never wider than the window', () => {
    const list = menu(143, 400);
    keepMenuInWindow(list, list.parentElement!);
    expect(list.style.maxWidth).toBe('304px');
    expect(list.style.minWidth).toBe('0px');
  });

  it('opens upwards when there is no room below and there is above', () => {
    const list = menu(213);
    list.parentElement!.getBoundingClientRect = () => ({ left: 213, top: 560, width: 44, height: 44, x: 213, y: 560, right: 257, bottom: 604, toJSON: () => ({}) }) as DOMRect;
    keepMenuInWindow(list, list.parentElement!);
    expect(list.style.bottom).toBe('100%');
    expect(list.style.top).toBe('auto');
  });
});

function tip(anchorLeft: number, anchorTop = 525) {
  const anchor = document.createElement('span');
  const words = document.createElement('span');
  anchor.append(words);
  document.body.append(anchor);
  placed(anchor, { left: anchorLeft, top: anchorTop, width: 50, height: 44 });
  sized(words, { width: 192, height: 50 });
  return words;
}

describe('a tooltip', () => {
  it('on the Next button at 320 px moves left until it ends inside the window', () => {
    const words = tip(239);
    keepTipInWindow(words);
    // it would have run from 239 px to 431 px; now it ends 8 px inside the edge
    expect(words.style.left).toBe('-119px');
    expect(words.style.top).toBe('');
  });

  it('keeps its control’s left edge when it fits', () => {
    const words = tip(16);
    keepTipInWindow(words);
    expect(words.style.left).toBe('');
  });

  it('shows under its control at the top of the window', () => {
    const words = tip(16, 10);
    keepTipInWindow(words);
    expect(words.style.bottom).toBe('auto');
    expect(words.style.top).toBe('calc(100% + 6px)');
  });

  it('is left alone while it is put away', () => {
    const words = tip(239);
    words.hidden = true;
    keepTipInWindow(words);
    expect(words.style.left).toBe('');
  });
});
