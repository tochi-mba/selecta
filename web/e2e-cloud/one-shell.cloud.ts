import { expect, Page, test } from '@playwright/test';
import { rewriteJson } from '../e2e/helpers';
import { listener } from './cloud';
import { asLocalFirst, connectOnThisDevice, seeded } from './localFirst';

// `cloud.one_shell`, on by default since 2026-11-29: every Cloud account opens the same pages.
// Two accounts, each with the answer a default build gives it, walk Make a Mix, Listen, the
// Library and the way music is added:
//
// - music on this device only (no cloud library): the Cloud shell as it always was;
// - a cloud library (uploaded songs, the cloud studio on): the same shell, and the same Make a
//   Mix, never the separate "Your mix" card it had before.
//
// The test server gives `cloud.one_shell` its default since the older pages were retired
// (c1c56d7b); each person's account answer still names the flags this walk needs, as
// localFirst.ts does, so the walk holds whatever a build's default becomes.
// With ONE_SHELL_SHOTS set to a folder, Make a Mix is saved there for both accounts at 1440 and
// 390 pixels wide.

const SHOTS = process.env.ONE_SHELL_SHOTS;
const ONE_SHELL = { 'cloud.one_shell': true, 'library.places': true, 'cloud.account_mixes': true, 'cloud.hosted_render': true };

async function shot(page: Page, name: string) {
  if (!SHOTS) return;
  for (const [label, width, height] of [['desktop-1440', 1440, 900], ['phone-390', 390, 844]] as const) {
    await page.setViewportSize({ width, height });
    await page.waitForTimeout(400);
    await page.screenshot({ path: `${SHOTS}/${name}-${label}.png`, fullPage: true });
  }
  await page.setViewportSize({ width: 1280, height: 720 });
}

/** What Make a Mix is made of, without its data: the title, the lead under it and the mixer's
 * own controls. The two accounts must agree on all of it. */
async function makeAMixShape(page: Page) {
  await expect(page.getByRole('heading', { name: 'Make a Mix', level: 1 })).toBeVisible();
  const quick = page.getByRole('region', { name: 'Make a new mix' });
  await expect(quick).toBeVisible();
  return {
    title: await page.getByRole('main').getByRole('heading', { level: 1 }).innerText(),
    lead: await page.getByRole('main').locator('.page-lead').first().innerText(),
    play: await page.getByRole('button', { name: 'Play', exact: true }).count(),
    shape: await page.getByRole('button', { name: /Shape this mix/ }).count(),
    place: await page.getByRole('main').getAttribute('class'),
  };
}

async function oldCardGone(page: Page) {
  await expect(page.getByRole('heading', { name: 'Your mix' })).toHaveCount(0);
  await expect(page.getByText('Mixed on SelectaDJ’s servers')).toHaveCount(0);
  await expect(page.getByText('Mix it in this browser instead')).toHaveCount(0);
  await expect(page.locator('aside.cloud-rail')).toHaveCount(0);
}

let deviceShape: Awaited<ReturnType<typeof makeAMixShape>> | null = null;

test.describe.configure({ mode: 'serial' });

test('an account with music on this device walks Make a Mix, Listen, the Library and Connect music', async ({ page, request }) => {
  const user = listener('one-shell-device');
  const made = await seeded(request, user, { local_songs: 3, local_titles: ['Alpha here', 'Bravo here', 'Charlie here'] });
  // this server grants every test person the cloud library; this account has none, by a real rule
  const ungranted = await request.post('/test/flags/off', { data: { user, flags: ['cloud.hosted_media'] } });
  expect(ungranted.ok(), await ungranted.text()).toBeTruthy();
  await asLocalFirst(page, user);
  await connectOnThisDevice(page, made.workspace_id, made.local_songs.map((songId, at) => ({ songId, title: ['Alpha here', 'Bravo here', 'Charlie here'][at], audio: true })));

  await page.goto('/mixes');
  deviceShape = await makeAMixShape(page);
  await oldCardGone(page);
  await expect(page.getByRole('region', { name: 'Make a new mix' })).toContainText('3 songs ready on this device.');
  await shot(page, 'make-a-mix-device');

  const nav = page.getByRole('navigation', { name: 'Main' });
  for (const name of ['Listen', 'Make a Mix', 'My Mixes', 'Library']) await expect(nav.getByRole('link', { name, exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Play', exact: true }).click();
  await expect(page).toHaveURL(/\/listen$/);
  // the mix plays here: Listen names its songs (the queue names a source only when one is a problem)
  await expect(page.getByRole('main').getByText(/Alpha here|Bravo here|Charlie here/).first()).toBeVisible({ timeout: 30_000 });
  await expect(page.getByRole('heading', { name: 'Nothing is playing yet' })).toHaveCount(0);

  await nav.getByRole('link', { name: 'Library', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Library', level: 1 })).toBeVisible();
  await expect(page.getByRole('button', { name: /^Details for Alpha here / })).toBeVisible();
  // adding music is connecting it from this device; nothing offers an upload
  await page.getByRole('main').getByRole('button', { name: 'Connect music', exact: true }).click();
  await expect(page.getByRole('menuitem', { name: 'Choose a folder' })).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(nav.getByRole('link', { name: 'Upload music', exact: true })).toHaveCount(0);
});

test('an account with a cloud library walks the same Make a Mix, Listen, the Library and Upload music', async ({ page, request }) => {
  const user = listener('one-shell-cloud');
  await seeded(request, user, { songs: 3, seconds: 12, catalogue: true } as Parameters<typeof seeded>[2]);
  // what a default build answers for an account with the cloud library grant
  await asLocalFirst(page, user, { hosted: true, features: ONE_SHELL });

  await page.goto('/mixes');
  const shape = await makeAMixShape(page);
  await oldCardGone(page);
  // the same page as the device account's: any difference is in its data
  if (deviceShape) expect(shape).toEqual(deviceShape);
  // its songs play from the cloud library, so nothing says they are on this device
  await expect(page.getByRole('region', { name: 'Make a new mix' })).toContainText('3 songs ready to play here.');
  await expect(page.getByRole('region', { name: 'Make a new mix' })).not.toContainText('on this device');
  // no cloud worker runs on this server, so the songs are not analysed: the page says where that
  // stands, and that a mix does not wait for it
  const analysis = page.getByRole('region', { name: 'Your cloud library songs' });
  await expect(analysis).toContainText('0 of 3 songs');
  await expect(analysis).toContainText('You can make a mix and play it now');
  await shot(page, 'make-a-mix-cloud-library');

  await page.getByRole('button', { name: 'Play', exact: true }).click();
  await expect(page).toHaveURL(/\/listen$/);
  await expect(page.getByTestId('queue-sources').locator('li').first()).toContainText('From your cloud library', { timeout: 40_000 });

  const nav = page.getByRole('navigation', { name: 'Main' });
  for (const name of ['Listen', 'Make a Mix', 'My Mixes', 'Library']) await expect(nav.getByRole('link', { name, exact: true })).toBeVisible();
  await nav.getByRole('link', { name: 'Library', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Library', level: 1 })).toBeVisible();
  await expect(page.getByRole('button', { name: /^Details for Song 1 / })).toBeVisible();
  // adding music: uploading, from the Library's Add music; with library.places on, Upload music
  // keeps its address but has no place in the side bar (a83848cf)
  await expect(nav.getByRole('link', { name: 'Upload music', exact: true })).toHaveCount(0);
  await page.getByRole('main').getByRole('button', { name: 'Add music', exact: true }).click();
  await page.getByRole('menuitem', { name: 'Upload to your cloud library' }).click();
  await expect(page).toHaveURL(/\/upload$/);
  // the Upload music page (cloud.upload_page, a5ec44fb) starts with choosing files, not Start upload
  await expect(page.getByRole('heading', { name: 'Upload music', level: 1 })).toBeVisible();
  await expect(page.getByRole('main').getByRole('button', { name: 'Choose files' })).toBeVisible();
});

test('a cloud library account with music on its devices switched off gets the same Make a Mix, cloud only', async ({ page, request }) => {
  const user = listener('one-shell-cloud-only');
  await seeded(request, user, { songs: 3, seconds: 12, catalogue: true } as Parameters<typeof seeded>[2]);
  await page.route('**/api/account', (route) => rewriteJson(route, (account) => ({
    ...account,
    experience: { ...(account.experience ?? {}), local_first: false, hosted: true },
    features: { ...account.features, 'cloud.local_first': false, ...ONE_SHELL },
  })));
  await page.addInitScript((name) => localStorage.setItem('selecta-e2e-user', name), user);

  await page.goto('/mixes');
  const shape = await makeAMixShape(page);
  await oldCardGone(page);
  if (deviceShape) expect(shape).toEqual(deviceShape);
  await shot(page, 'make-a-mix-cloud-only');
  const nav = page.getByRole('navigation', { name: 'Main' });
  await expect(nav.getByRole('link', { name: 'This device', exact: true })).toHaveCount(0);
  // Upload music has no side bar place (a83848cf): with no device music the Library's header links
  // to it, as the only way music arrives
  await expect(nav.getByRole('link', { name: 'Upload music', exact: true })).toHaveCount(0);
  await nav.getByRole('link', { name: 'Library', exact: true }).click();
  await page.getByRole('main').getByRole('link', { name: 'Upload music', exact: true }).click();
  await expect(page).toHaveURL(/\/upload$/);
});
