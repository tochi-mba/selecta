/* Lucy's chat scrolls under a finger on a phone: the bottom sheet over any page and the full page.
 * Real touch gestures (CDP touch events) in the browser, against the made-up library from
 * tests/e2e_server.py and Lucy's built-in planner; no AI service is called. */
import { APIRequestContext, CDPSession, expect, Locator, Page, test } from '@playwright/test';
import { resetMix } from './helpers';

test.use({ viewport: { width: 375, height: 740 }, hasTouch: true, isMobile: true });

test.beforeEach(async ({ request }) => {
  await resetMix(request);
  await request.put('/api/lucy/settings', { data: { enabled: true } });
});

/** A finger drag the browser turns into a real scroll gesture: down, steps, then up (a fling if
 * `fling`, otherwise the finger rests a moment before lifting). */
async function swipe(page: Page, from: { x: number; y: number }, to: { x: number; y: number }, fling = false): Promise<void> {
  const cdp: CDPSession = await page.context().newCDPSession(page);
  const steps = 12;
  await cdp.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x: from.x, y: from.y }] });
  for (let i = 1; i <= steps; i += 1) {
    await cdp.send('Input.dispatchTouchEvent', {
      type: 'touchMove',
      touchPoints: [{ x: from.x + ((to.x - from.x) * i) / steps, y: from.y + ((to.y - from.y) * i) / steps }],
    });
    await page.waitForTimeout(fling ? 4 : 16);
  }
  if (!fling) await page.waitForTimeout(120);
  await cdp.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
  await cdp.detach();
}

const scrollTopOf = (node: Locator) => node.evaluate((el) => el.scrollTop);

const composer = (page: Page) => page.getByRole('textbox', { name: 'Message to Lucy' });

/** Talks to Lucy in the open sheet until the chat is a few screens tall. */
async function fillChat(page: Page, turns: string[]): Promise<void> {
  for (const [index, text] of turns.entries()) {
    await composer(page).fill(text);
    await page.getByRole('button', { name: 'Send' }).click();
    await expect(page.locator('.lucy-msg.is-assistant')).toHaveCount(index + 1, { timeout: 60_000 });
    await expect(page.locator('.lucy-msg.is-assistant').last()).not.toHaveAttribute('data-status', 'streaming');
    await page.waitForTimeout(400);
  }
}

test('the Lucy sheet on a phone scrolls up under a finger, and stays where it is left', async ({ page }) => {
  await page.goto('/library');
  await page.locator('header button[data-focus-key="lucy-header-pill"]').click();
  const sheet = page.getByRole('dialog', { name: 'Lucy' });
  await expect(sheet).toBeVisible();
  await fillChat(page, ['make me 6 songs', 'how many songs?', 'which transitions are ready?', 'how many songs?']);
  const stream = sheet.locator('.lucy-drawer-stream');
  await page.waitForTimeout(1500);
  const info = await page.evaluate(() => {
    const read = (selector: string) => {
      const node = document.querySelector<HTMLElement>(selector)!;
      const rect = node.getBoundingClientRect();
      return { selector, top: Math.round(rect.top), height: Math.round(rect.height), scrollHeight: node.scrollHeight, client: node.clientHeight, overflow: getComputedStyle(node).overflowY };
    };
    return ['.overlay-panel', '.overlay-body', '.lucy-drawer', '.lucy-drawer-head', '.lucy-drawer-tabs', '.lucy-drawer-chat', '.lucy-drawer-stream', '.lucy-drawer-composer'].map(read);
  });
  // the box is bounded and its spacer is a screen at most, never a runaway that feeds on itself
  const spacer = await stream.locator('.lucy-log-spacer').evaluate((node) => node.getBoundingClientRect().height);
  expect(spacer).toBeLessThanOrEqual(740);
  expect(info.find((one) => one.selector === '.lucy-drawer-stream')!.client).toBeLessThan(500);
  // the composer stays on screen under the chat: the sheet's own body does not scroll it away
  expect(await composer(page).evaluate((node) => node.getBoundingClientRect().bottom)).toBeLessThanOrEqual(740);
  const body = sheet.locator('.overlay-body');
  const start = [await scrollTopOf(stream), await scrollTopOf(body)];
  const bounds = (await stream.boundingBox())!;
  const x = bounds.x + bounds.width / 2;
  // a finger dragging down moves the content down: older messages come into view
  await swipe(page, { x, y: bounds.y + 24 }, { x, y: bounds.y + bounds.height - 24 });
  await page.waitForTimeout(800);
  const after = await scrollTopOf(stream);
  console.log('scrollTop stream/body', start, '->', after, await scrollTopOf(body));
  expect(after, 'the chat moved toward older messages under the finger').toBeLessThan(start[0] - 40);
  // and it stays there: nothing pulls it back down
  await page.waitForTimeout(1200);
  expect(Math.abs((await scrollTopOf(stream)) - after)).toBeLessThanOrEqual(2);
});

test('the full Lucy page on a phone scrolls up under a finger, and stays where it is left', async ({ page, request }) => {
  const made = await (await request.post('/api/lucy/conversations', { data: { title: 'Phone page scroll' } })).json();
  const turns = ['make me 6 songs', 'how many songs?', 'which transitions are ready?', 'how many songs?'];
  for (const [index, text] of turns.entries()) {
    const sent = await request.post(`/api/lucy/conversations/${made.id}/turns`, {
      data: { client_id: `mp-${Date.now()}-${index}`, text, expected_revision: null },
    });
    expect(sent.ok()).toBe(true);
    await expect.poll(async () => {
      const snap = await (await request.get(`/api/lucy/conversations/${made.id}`)).json();
      return snap.messages.filter((m: { role: string; status: string }) => m.role === 'assistant' && m.status === 'complete').length;
    }, { timeout: 60_000 }).toBe(index + 1);
  }
  await page.goto(`/mixes/lucy/${made.id}`);
  await expect(page.locator('.lucy-msg')).toHaveCount(turns.length * 2);
  await page.waitForTimeout(800);
  await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
  await page.waitForTimeout(500);
  const start = await page.evaluate(() => window.scrollY);
  expect(start).toBeGreaterThan(300);
  // a swipe down the page, then a fling: older messages come into view and the page stays there
  await swipe(page, { x: 187, y: 200 }, { x: 187, y: 560 });
  await page.waitForTimeout(600);
  await swipe(page, { x: 187, y: 200 }, { x: 187, y: 560 }, true);
  await page.waitForTimeout(1500);
  const after = await page.evaluate(() => window.scrollY);
  console.log('page scrollY', start, '->', after);
  expect(after, 'the page moved toward older messages under the finger').toBeLessThan(start - 200);
  await page.waitForTimeout(1200);
  expect(Math.abs((await page.evaluate(() => window.scrollY)) - after)).toBeLessThanOrEqual(2);
});
