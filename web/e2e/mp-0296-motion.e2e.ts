import { expect, test, type Page } from '@playwright/test';
import { allRendered, JUMP, resetMix, spyOnAudio } from './helpers';

/**
 * ADR-0296 motion tokens, interruptions and truthful musical animation, measured in Edge with real
 * (muted) playback of the synthetic library in tests/e2e_server.py. Token and inventory checks are in
 * web/src/styles/motion-tokens.test.ts. Candidates for an independent reviewer.
 */

async function settle(page: Page) {
  await page.evaluate(() => Promise.all(document.getAnimations().filter((animation) => animation.effect?.getComputedTiming().endTime !== Infinity).map((animation) => animation.finished.catch(() => undefined))));
}

async function play(page: Page) {
  await page.getByRole('button', { name: /^(Play|Resume from)/ }).click();
  await expect(page.getByRole('button', { name: 'Pause', exact: true })).toBeVisible({ timeout: 30_000 });
}

/** Counts every redraw of the Listen visualizer canvas, without changing what it draws. */
async function countDraws(page: Page) {
  await page.addInitScript(() => {
    const clear = CanvasRenderingContext2D.prototype.clearRect;
    (window as unknown as { draws: number }).draws = 0;
    CanvasRenderingContext2D.prototype.clearRect = function counted(...args: Parameters<typeof clear>) {
      if ((this.canvas as HTMLCanvasElement).classList?.contains('music-visualizer')) (window as unknown as { draws: number }).draws += 1;
      return clear.apply(this, args);
    };
  });
}
const draws = (page: Page) => page.evaluate(() => (window as unknown as { draws: number }).draws);

async function strip(page: Page) {
  return page.evaluate(() => {
    const slider = document.querySelector('.strip[role="slider"]')!;
    const head = document.querySelector('.strip .playhead, .playhead') as HTMLElement;
    const box = slider.getBoundingClientRect();
    return {
      now: Number(slider.getAttribute('aria-valuenow')), max: Number(slider.getAttribute('aria-valuemax')),
      head: (head.getBoundingClientRect().left + head.getBoundingClientRect().width / 2 - box.left) / box.width,
      word: document.querySelector('.lyrics .current-word')?.textContent ?? null,
      countdown: document.querySelector('.countdown')?.getAttribute('aria-label') ?? null,
    };
  });
}

test.beforeEach(async ({ request }) => {
  await resetMix(request);
});

test('MP-0296-03 hovering never moves a control, and a press never shrinks its hit area', async ({ page }) => {
  // ADR-0477 rule 3 (superseding ADR-0296's pressed half): a hovered control's box never changes; a
  // pressed control may squash to --press-scale, but every point of its resting box still lands on it
  // while pressed, and its box is back within half a pixel after release.
  await page.setViewportSize({ width: 1440, height: 900 });
  let measured = 0;
  for (const route of ['/mixes', '/library', '/mix/current/edit', '/workshop']) {
    await page.goto(route);
    await expect(page.locator('main#main')).toBeVisible();
    await settle(page);
    const count = Math.min(await page.locator('main button:visible').count(), 14);
    for (let index = 0; index < count; index += 1) {
      const button = page.locator('main button:visible').nth(index);
      if (!(await button.isEnabled())) continue;
      // feel.css gives these no hit pad on purpose (their ::after already draws something), so the
      // resting-box half is checked only where the code promises it
      const padless = await button.evaluate((node) => node.matches("[aria-busy='true'], [data-working], [data-glow], .studio-cell, .inspector-resize, .nav *"));
      const before = await button.boundingBox();
      if (!before || before.y < 0 || before.y + before.height > 900) continue;
      const centre = { x: before.x + before.width / 2, y: before.y + before.height / 2 };
      await page.mouse.move(centre.x, centre.y);
      await page.waitForTimeout(300);
      const hovered = await button.boundingBox();
      await page.mouse.down();
      await page.waitForTimeout(150);
      // nine points of the resting box, each 2px inside: centre, four edge midpoints and four corners
      const inset = 2;
      const xs = [before.x + inset, centre.x, before.x + before.width - inset];
      const ys = [before.y + inset, centre.y, before.y + before.height - inset];
      const points = xs.flatMap((x) => ys.map((y) => ({ x, y })));
      const missed = padless ? [] : await button.evaluate((node, probes) => probes
        .filter(({ x, y }) => {
          const hit = document.elementFromPoint(x, y);
          return !hit || !(hit === node || node.contains(hit));
        })
        .map(({ x, y }) => `${Math.round(x)},${Math.round(y)}`), points);
      // let go somewhere inert, so nothing is actually pressed
      await page.mouse.move(2, 899);
      await page.mouse.up();
      await page.waitForTimeout(700);
      const released = await button.boundingBox();
      const name = `${route} button ${index}`;
      for (const [state, box] of [['hovered', hovered], ['released', released]] as const) {
        expect(Math.abs(box!.x - before.x), `${name} ${state} moved sideways`).toBeLessThanOrEqual(0.5);
        expect(Math.abs(box!.y - before.y), `${name} ${state} moved down`).toBeLessThanOrEqual(0.5);
        expect(Math.abs(box!.width - before.width), `${name} ${state} changed width`).toBeLessThanOrEqual(0.5);
        expect(Math.abs(box!.height - before.height), `${name} ${state} changed height`).toBeLessThanOrEqual(0.5);
      }
      expect(missed, `${name}: points of the resting box left the control while it was pressed`).toEqual([]);
      measured += 1;
      await page.keyboard.press('Escape');
    }
  }
  expect(measured).toBeGreaterThan(20);
});

test('MP-0296-04 countdown, lyric focus and playhead follow the real player clock', async ({ page, request }) => {
  await spyOnAudio(page);
  await allRendered(request);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/listen');
  // Listen first: counting the DJ controls before the page has drawn finds none and never opens them
  await expect(page.locator('.now .transport')).toBeVisible();
  const options = page.locator('details.view-options');
  if (await options.count() && !(await options.evaluate((node) => (node as HTMLDetailsElement).open))) await options.locator(':scope > summary').click();
  const countdown = page.getByRole('button', { name: 'Beat countdown' });
  if (await countdown.getAttribute('aria-pressed') === 'false') await countdown.click();
  await play(page);
  // jump near the hand-off, so the countdown is counting
  await page.getByRole('button', { name: JUMP }).click().catch(() => {});
  await page.waitForTimeout(400);
  const samples = [];
  for (let index = 0; index < 6; index += 1) {
    samples.push(await strip(page));
    await page.waitForTimeout(400);
  }
  for (const sample of samples) {
    // the playhead sits where the player's own time puts it (aria-valuenow is that time, rounded)
    expect(Math.abs(sample.head - sample.now / sample.max), `playhead at ${sample.head} for ${sample.now}/${sample.max}`).toBeLessThanOrEqual(1.5 / sample.max + 0.01);
  }
  expect(samples[samples.length - 1].now, 'the clock moves while playing').toBeGreaterThan(samples[0].now);
  // paused: nothing that follows the music moves on its own
  await page.getByRole('button', { name: 'Pause', exact: true }).click();
  await page.waitForTimeout(300);
  const paused = await strip(page);
  await page.waitForTimeout(1500);
  const later = await strip(page);
  expect(later.now).toBe(paused.now);
  expect(Math.abs(later.head - paused.head)).toBeLessThanOrEqual(0.001);
  expect(later.word).toBe(paused.word);
  expect(later.countdown).toBe(paused.countdown);
  const counted = samples.filter((sample) => sample.countdown);
  expect(counted.length, 'countdown shown while counting').toBeGreaterThan(0);
});

test('MP-0296-04 lyric focus moves only with the song', async ({ page, request }) => {
  await allRendered(request);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/listen');
  await play(page);
  await expect(page.locator('.lyrics .current-word')).toHaveCount(1, { timeout: 30_000 });
  const words = new Set<string>();
  for (let index = 0; index < 10; index += 1) {
    words.add((await strip(page)).word ?? '');
    await page.waitForTimeout(400);
  }
  expect(words.size, 'the focused word follows the song').toBeGreaterThan(1);
  await page.getByRole('button', { name: 'Pause', exact: true }).click();
  await page.waitForTimeout(300);
  const held = (await strip(page)).word;
  await page.waitForTimeout(1500);
  expect((await strip(page)).word).toBe(held);
});

test('MP-0296-05 rapid close, seek and route changes leave no stale animation behind', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/workshop');
  await page.evaluate(() => localStorage.setItem('selecta.prefs', JSON.stringify({ motion: 'expressive' })));
  await page.goto('/mixes');
  const customize = page.getByRole('button', { name: 'Customize' });
  for (let index = 0; index < 6; index += 1) {
    await customize.click();
    await page.keyboard.press('Escape');
  }
  // the rail names /mixes "Make a Mix" (ADR-0115 intent names)
  for (const link of ['Library', 'Workspace', 'Make a Mix', 'Library', 'Make a Mix']) {
    await page.getByRole('link', { name: link, exact: true }).first().click();
  }
  await page.goto('/listen');
  await play(page);
  const slider = page.getByRole('slider', { name: 'Where in the song' });
  await slider.focus();
  for (let index = 0; index < 6; index += 1) await page.keyboard.press(index % 2 ? 'ArrowLeft' : 'ArrowRight');
  await page.getByRole('link', { name: 'Make a Mix', exact: true }).first().click();
  // the pointer would rest on the rail link it clicked, whose icon nudges on hover: a slow runner
  // draws the new page under it late, so that nudge starts late. It is not left behind; move away.
  await page.mouse.move(100, 520); // the empty rail below its links
  await page.waitForTimeout(800);
  const left = await page.evaluate(leftBehind);
  expect(left.overlays, 'a closed overlay is still in the page').toBe(0);
  expect(left.stale).toEqual([]);
  expect(left.opacity).toBe('1');
  // The song is still playing in the mini-player, and the music's own motion is new on every kick or
  // frame by design, so it is told apart above; with the song paused, that stops too and nothing at
  // all is left running.
  const pause = page.locator('.mini-play button');
  await expect(pause).toHaveAttribute('aria-label', 'Pause');
  await pause.click();
  await expect(pause).toHaveAttribute('aria-label', 'Resume');
  await page.waitForTimeout(800);
  const still = await page.evaluate(leftBehind);
  expect(still.stale).toEqual([]);
  expect(still.music, 'the music keeps moving the page after a pause').toEqual([]);
});

/** What the page has left running: closed overlays, finite animations still running long after they
 * should have finished or on detached nodes, and the music's own motion. The beat bus pulses the
 * chrome marked `data-beat` and the playing bars on every kick (595548d0), and the aurora's pools
 * glide to a new place about every 100ms and punch on kicks (7bb8c94a): while a song plays they are
 * always fresh, never left behind, so they are listed apart. Their own rule is to stop with the music. */
function leftBehind() {
  const music = '[data-beat], [data-playing-bars] > i, .ambient-layer, .ambient-layer *';
  const running = document.getAnimations().filter((animation) => {
    const timing = (animation.effect as KeyframeEffect | null)?.getComputedTiming();
    return animation.playState === 'running' && !(timing && timing.iterations === Infinity);
  });
  const target = (animation: Animation) => (animation.effect as KeyframeEffect | null)?.target as Element | null;
  const ofMusic = (animation: Animation) => !!target(animation)?.isConnected && target(animation)!.matches(music);
  // a transition is named by its property and element, so a failure says what was left running
  const name = (animation: Animation) => {
    if ((animation as CSSAnimation).animationName) return (animation as CSSAnimation).animationName;
    const on = target(animation);
    const classes = on ? [...on.classList].join('.') : '';
    return `transition ${(animation as CSSTransition).transitionProperty ?? ''} on ${on?.tagName.toLowerCase() ?? 'nothing'}${classes ? `.${classes}` : ''}`;
  };
  return {
    overlays: document.querySelectorAll('.overlay').length,
    stale: running.filter((animation) => !ofMusic(animation) && (!target(animation)?.isConnected
      || Number((animation.effect as KeyframeEffect | null)?.getComputedTiming().endTime ?? 0) < 1000)).map(name),
    music: running.filter(ofMusic).map(name),
    opacity: getComputedStyle(document.querySelector('main#main')!).opacity,
  };
}

test('MP-0296-06 Still and reduced motion remove decorative movement while the music data keeps updating', async ({ page }) => {
  await countDraws(page);
  for (const mode of ['still', 'os-reduce'] as const) {
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.emulateMedia({ reducedMotion: mode === 'os-reduce' ? 'reduce' : 'no-preference' });
    await page.goto('/workshop');
    await page.evaluate((motion) => localStorage.setItem('selecta.prefs', JSON.stringify({ motion })), mode === 'still' ? 'still' : 'expressive');
    await page.goto('/listen');
    await play(page);
    await page.keyboard.press('f');
    await expect(page.locator('.now.stage')).toBeVisible();
    await page.waitForTimeout(500);
    const start = await page.evaluate(() => ({ draws: (window as unknown as { draws: number }).draws, now: Number(document.querySelector('[role="slider"][aria-valuenow]')?.getAttribute('aria-valuenow') ?? 'NaN') }));
    await page.waitForTimeout(2000);
    const reading = await page.evaluate(() => ({
      draws: (window as unknown as { draws: number }).draws,
      running: document.getAnimations().filter((animation) => animation.playState === 'running').map((animation) => (animation as CSSAnimation).animationName ?? 'transition'),
      transitions: [...document.querySelectorAll('main *')].filter((node) => { const style = getComputedStyle(node); return style.transitionDuration.split(',').some((part) => parseFloat(part) > 0); }).length,
      clock: document.querySelector('.now.stage')?.textContent ?? '',
    }));
    expect(reading.running, `${mode}: decorative animations`).toEqual([]);
    expect(reading.transitions, `${mode}: transitions left on`).toBe(0);
    expect(reading.draws - start.draws, `${mode}: the visualizer keeps animating`).toBeLessThanOrEqual(1);
    // still the music clock: Pause and leave stage, the clock has moved on from where it was
    await page.keyboard.press('f');
    const now = Number(await page.getByRole('slider', { name: 'Where in the song' }).getAttribute('aria-valuenow'));
    expect(now, `${mode}: the clock stopped`).toBeGreaterThan(Number.isNaN(start.now) ? 0 : start.now);
    await page.getByRole('button', { name: 'Pause', exact: true }).click();
  }
});

test('MP-0296-07 the visualizer draws at most 30 frames a second while playing and nothing while hidden', async ({ page }) => {
  await countDraws(page);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.emulateMedia({ reducedMotion: 'no-preference' });
  await page.goto('/listen');
  await play(page);
  await page.keyboard.press('f');
  await expect(page.locator('canvas.music-visualizer')).toBeVisible();
  await page.waitForTimeout(500);
  const before = await draws(page);
  const started = Date.now();
  await page.waitForTimeout(3000);
  const drawn = await draws(page) - before;
  const seconds = (Date.now() - started) / 1000;
  expect(drawn / seconds, 'frames a second while playing').toBeLessThanOrEqual(31.5);
  expect(drawn, 'it does draw while playing').toBeGreaterThan(seconds * 5);
  // the tab goes to the background
  await page.evaluate(() => {
    Object.defineProperty(document, 'hidden', { configurable: true, get: () => true });
    Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => 'hidden' });
    document.dispatchEvent(new Event('visibilitychange'));
  });
  await page.waitForTimeout(300);
  const hidden = await draws(page);
  await page.waitForTimeout(2000);
  expect(await draws(page) - hidden, 'draws while hidden').toBe(0);
  // and back
  await page.evaluate(() => {
    Object.defineProperty(document, 'hidden', { configurable: true, get: () => false });
    Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => 'visible' });
    document.dispatchEvent(new Event('visibilitychange'));
  });
  await page.waitForTimeout(1000);
  expect(await draws(page) - hidden, 'draws again once visible').toBeGreaterThan(3);
});
