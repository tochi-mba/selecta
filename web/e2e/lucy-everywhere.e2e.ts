/* Lucy on every page (flag lucy.everywhere, ADR-0353 amendment 2026-11-30): the header entry, the
 * drawer that keeps the player, the Shift+L quick ask, and the resting face that draws nothing.
 * Runs against the made-up library from tests/e2e_server.py; no AI service is called and nothing is
 * sent to Lucy. Playback is real and muted. */
import { expect, Page, test } from '@playwright/test';
import { audioClock, PAGES, resetMix, soundsRestarted, soundsStarted, spyOnAudio } from './helpers';

test.beforeEach(async ({ request }) => {
  await resetMix(request);
  await request.put('/api/lucy/settings', { data: { enabled: true } });
});

const pill = (page: Page) => page.locator('header button[data-focus-key="lucy-header-pill"]');

/** Running CSS or Web animations inside any Lucy face on the page. */
const faceAnimations = (page: Page) => page.evaluate(() => document.getAnimations()
  .filter((animation) => {
    const target = (animation.effect as KeyframeEffect | null)?.target;
    return target instanceof Element && !!target.closest('.lucy-face');
  }).length);

test('the Lucy entry sits in the header of every page and never floats over content', async ({ page }) => {
  for (const path of PAGES) {
    await page.goto(path);
    await expect(pill(page), `${path} has no Lucy entry in its header`).toBeVisible();
    const floating = await page.evaluate(() => [...document.querySelectorAll('body *')]
      .filter((node) => ['fixed', 'sticky'].includes(getComputedStyle(node).position)
        && /lucy/i.test(`${node.className} ${node.getAttribute('aria-label') ?? ''}`)
        && !node.closest('header, nav, [role="dialog"]'))
      .map((node) => node.className));
    expect(floating, `${path} has a floating Lucy`).toEqual([]);
  }
});

test('at rest the face is a still drawing: no animation runs and the character is not loaded', async ({ page }) => {
  const avatarRequests: string[] = [];
  page.on('request', (sent) => { if (/agent-robot-avatar/i.test(sent.url())) avatarRequests.push(sent.url()); });
  await page.goto('/library');
  await expect(pill(page).locator('.lucy-face')).toHaveAttribute('data-awake', 'false');
  await expect(pill(page).locator('svg.lucy-face-svg')).toBeVisible();
  await page.waitForTimeout(1500);
  expect(await faceAnimations(page)).toBe(0);
  expect(avatarRequests).toEqual([]);
});

test('opening Lucy keeps the music playing and the player reachable', async ({ page }) => {
  await spyOnAudio(page);
  await page.goto('/mixes');
  await page.locator('section.mix-quick').getByRole('button', { name: 'Play', exact: true }).click();
  await expect(page.locator('.mini, .now .transport').getByRole('button', { name: 'Pause' }).first()).toBeVisible({ timeout: 60_000 });
  await expect.poll(() => soundsStarted(page), { timeout: 30_000 }).toBeGreaterThan(0);
  // moving within the app, never a reload: a reload would stop the music itself
  await page.getByRole('navigation', { name: 'Main' }).getByRole('link', { name: 'Library', exact: true }).click();
  await expect(page).toHaveURL(/\/library$/);
  const contexts = (await audioClock(page)).length;
  // restarts only: a transition rendered meanwhile schedules its clip and the next song ahead
  const restarted = await soundsRestarted(page);

  await pill(page).click();
  const drawer = page.getByRole('dialog', { name: 'Lucy' });
  await expect(drawer).toBeVisible();
  const pause = page.locator('.mini').getByRole('button', { name: 'Pause' });
  await expect(pause).toBeVisible();
  const reachable = await pause.evaluate((node) => {
    const rect = node.getBoundingClientRect();
    const hit = document.elementFromPoint(rect.left + rect.width / 2, rect.top + rect.height / 2);
    return !!hit && (hit === node || node.contains(hit));
  });
  expect(reachable, 'the drawer covers the Pause button').toBe(true);

  const clock = (await audioClock(page))[0];
  await page.waitForTimeout(1200);
  expect((await audioClock(page))[0]).toBeGreaterThan(clock);
  expect((await audioClock(page)).length).toBe(contexts);
  expect(await soundsRestarted(page)).toBe(restarted);

  await page.keyboard.press('Escape');
  await expect(drawer).toBeHidden();
  await expect(pill(page)).toBeFocused();
});

test('L opens the drawer, Shift+L the quick ask, and typing L in a field opens neither', async ({ page }) => {
  await page.goto('/library');
  await expect(pill(page)).toBeVisible();
  await page.keyboard.press('Shift+L');
  const quick = page.getByRole('dialog', { name: 'Ask Lucy' });
  await expect(quick).toBeVisible();
  await expect(quick.getByRole('textbox', { name: 'Quick message to Lucy' })).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(quick).toBeHidden();

  await page.keyboard.press('l');
  await expect(page.getByRole('dialog', { name: 'Lucy' })).toBeVisible();
  await page.keyboard.press('Escape');

  const search = page.getByRole('searchbox').first();
  await search.click();
  await search.type('lol');
  await expect(page.getByRole('dialog', { name: 'Lucy' })).toBeHidden();
  await expect(page.getByRole('dialog', { name: 'Ask Lucy' })).toBeHidden();
});

test('with reduced motion the open drawer still runs no face animation', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.goto('/library');
  await pill(page).click();
  await expect(page.getByRole('dialog', { name: 'Lucy' })).toBeVisible();
  await page.waitForTimeout(1500);
  expect(await faceAnimations(page)).toBe(0);
});

test('on a phone the entry fits the header and the open drawer never widens the page', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 });
  await page.goto('/library');
  const entry = await pill(page).boundingBox();
  expect(entry).not.toBeNull();
  expect(entry!.x + entry!.width).toBeLessThanOrEqual(375);
  expect(entry!.height).toBeGreaterThanOrEqual(24);
  await pill(page).click();
  const drawer = page.getByRole('dialog', { name: 'Lucy' });
  await expect(drawer).toBeVisible();
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  expect(overflow).toBeLessThanOrEqual(0);
});
