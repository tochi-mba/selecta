import { expect, test } from '@playwright/test';
import { accessible, goTo, listener, signedIn } from './cloud';

// SC-0407-03 (polling fallback when the event stream is blocked), SC-0391-04 (the cloud site's
// origin allowlist; web/e2e/pages.e2e.ts keeps the local "only talks to this computer") and
// SC-0404-05 (Lucy settings show only the person's own choices).

const overQuota = (page: import('@playwright/test').Page) => page.getByRole('status').filter({ hasText: 'over Free’s' });

test('with the event stream live, a server change reaches the page at once', async ({ page, request }) => {
  const user = listener('live');
  await signedIn(page, request, user, { songs: 1, seconds: 1 });
  await expect(page.getByText(/Live updates are paused/)).toHaveCount(0);
  await request.post('/test/quota', { data: { user, limit_bytes: 1_000 } });
  await expect(overQuota(page)).toBeVisible({ timeout: 8_000 });
});

test('with the event stream blocked, the page falls back to polling and stays correct', async ({ page, request }) => {
  const user = listener('blocked');
  await page.route('**/api/events**', (route) => route.abort('blockedbyclient'));
  await signedIn(page, request, user, { songs: 1, seconds: 1 });
  // folded into the page's notice line, so it is there to read without taking a row of its own
  await expect(page.getByText(/Live updates are paused on this network/)).toBeAttached();
  // Changes no event announces: only polling can find them.
  await request.post('/test/quota-silent', { data: { user, limit_bytes: 1_000 } });
  await expect(overQuota(page)).toBeVisible({ timeout: 25_000 });
  await request.post('/test/quota-silent', { data: { user, limit_bytes: 10_000_000_000 } });
  await expect(overQuota(page)).toHaveCount(0, { timeout: 25_000 });

  await page.unroute('**/api/events**');
  // the stream is back once the notice goes
  await expect(page.getByText(/Live updates are paused/)).toHaveCount(0, { timeout: 45_000 });
});

test('the cloud site only talks to its allowlisted origins', async ({ page, request, baseURL }) => {
  // In production those are the API, R2, Stripe and AuthKit; this harness serves all of them
  // from one origin, so anything else is a leak.
  const allowed = new Set([new URL(baseURL!).origin]);
  const elsewhere: string[] = [];
  page.on('request', (sent) => {
    const url = new URL(sent.url());
    if (!['data:', 'blob:'].includes(url.protocol) && !allowed.has(url.origin)) elsewhere.push(sent.url());
  });
  await signedIn(page, request, listener('origins'), { songs: 2, seconds: 10 });
  for (const target of ['Library', 'Upload music', 'Plan & billing', 'Account', 'My Mixes']) {
    await goTo(page, target);
    await expect(page.getByRole('heading', { level: 1 })).toBeVisible();
  }
  await goTo(page, 'Library');
  await expect(page.locator('li.song-row', { hasText: 'Song 2' }).first()).toBeVisible();
  expect(elsewhere).toEqual([]);
});

test('Lucy settings in Cloud show the plan’s level, the share of Lucy left and only the person’s choices', async ({ page, request }) => {
  const user = listener('lucy');
  await signedIn(page, request, user, { path: '/account' });
  await request.post('/test/usage', { data: { user, amounts: { 'lucy_turn.everyday': 4 } } });
  await page.reload();
  // the card is titled for the plan, with the plan's Lucy level as its badge (4ee3dc70)
  const lucy = page.getByRole('region', { name: 'Lucy on your plan' });
  await expect(lucy.getByRole('heading', { name: 'Lucy on your plan' })).toBeVisible();
  await expect(lucy.getByText('Lucy Basic', { exact: true })).toBeVisible();
  // a share of the month left, never a count of turns (ADR-0484 rule 4): 4 used of 40 is 90% left
  await expect(lucy.getByRole('meter', { name: 'This month' })).toHaveAttribute('aria-valuetext', /^90% left/);
  await expect(lucy.getByText(/turns/)).toHaveCount(0);
  for (const hidden of [/Who does the planning/, /API key/, /Spending limit/, /Most rounds/]) await expect(page.getByText(hidden)).toHaveCount(0);
  // no model, key or limit to type: the page's only text field is the workspace's name
  await expect(lucy.getByRole('textbox')).toHaveCount(0);
  await expect(lucy.getByRole('spinbutton')).toHaveCount(0);
  // only what Cloud does is offered: no memory row, and no sharing choices that change nothing (ADR-0476)
  await expect(lucy.getByRole('checkbox', { name: /Memory and history|Share/ })).toHaveCount(0);
  // what is never sent is listed from the server's own answer (LucyCloudSettings.tsx)
  await expect(lucy.getByRole('list', { name: 'Never sent:' }).getByRole('listitem').first()).toBeVisible();
  await page.getByRole('checkbox', { name: /Saving drafts/ }).uncheck();
  await lucy.getByRole('button', { name: 'Save changes' }).click();
  await expect(lucy.getByRole('status')).toHaveText('All changes saved.');
  await page.reload();
  await expect(page.getByRole('checkbox', { name: /Saving drafts/ })).not.toBeChecked();
  await accessible(page, 'account');
});
