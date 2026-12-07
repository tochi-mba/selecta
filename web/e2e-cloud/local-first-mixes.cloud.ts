import { expect, test } from '@playwright/test';
import { listener } from './cloud';
import { asLocalFirst, connectOnThisDevice, seeded } from './localFirst';

// BF-0462-05: the shared Make a Mix, MixSetup and My Mixes render in local-first Cloud against the
// recipe store. A mix made here is a recipe on the real e2e server (immutable revisions over
// catalogue identities); this browser keeps which recipe is its current mix, so the mix is still
// there after a reload. BF-0465-03: a grandfathered account's mix plays one song from this device
// and one from its hosted library, and the queue says which is which.
//
// What this cannot show: how the transition sounds. The browser works each one out as it plays;
// only listening can judge it.

test('a new member makes a mix from the songs on this device, and it is still there after a reload', async ({ page, request }) => {
  const user = listener('lf-mixes');
  const made = await seeded(request, user, { local_songs: 3, local_titles: ['Alpha here', 'Bravo here', 'Charlie away'] });
  const [alpha, bravo] = made.local_songs;
  await asLocalFirst(page, user);
  await connectOnThisDevice(page, made.workspace_id, [{ songId: alpha, title: 'Alpha here', audio: true }, { songId: bravo, title: 'Bravo here', audio: true }]);

  await page.goto('/mixes');
  await expect(page.getByRole('heading', { name: 'Make a Mix', level: 1 })).toBeVisible();
  // the quick mix (QuickMix.tsx): what can play here, then the mix it will play and how long
  const quick = page.getByRole('region', { name: 'Make a new mix' });
  await expect(quick.getByText('2 of 3 songs can play on this device.')).toBeVisible();
  await expect(quick.locator('.quick-play-words')).toContainText('Your songs, in your browser');
  await expect(quick.locator('.quick-play-words')).toContainText('2 songs.');

  // MixSetup: only what a browser mix can honour, the ending and no stem controls (the energy
  // shape and feel come once the songs are measured, browserFlags.ts)
  await page.getByRole('button', { name: /Shape this mix/ }).click();
  const setup = page.getByRole('dialog', { name: 'Shape the next mix' });
  await expect(setup.getByLabel('Take me to')).toBeVisible();
  await setup.getByLabel('Take me to').fill('Alpha');
  await setup.getByRole('option').getByRole('button', { name: /Alpha here/ }).click();
  await expect(setup.getByText('Mixes will try to finish on')).toBeVisible();
  await setup.getByRole('button', { name: 'Done shaping' }).click();

  await page.getByRole('button', { name: 'Play', exact: true }).click();
  await expect(page).toHaveURL(/\/listen$/);
  await expect(page.getByText('Bravo here').first()).toBeVisible();

  // a reload keeps the current mix: My Mixes reads it back from the server and shows it as the
  // current mix (the one shell's mixer, cloud.one_shell), named after its own songs
  await page.goto('/mixes/mine');
  await expect(page.getByRole('heading', { name: 'My Mixes' })).toBeVisible();
  const current = page.getByRole('region', { name: 'Current mix' });
  await expect(current.getByRole('heading', { name: 'Bravo here to Alpha here' })).toBeVisible({ timeout: 20_000 });
  await expect(current).toContainText('2 songs');
  // and Listen plays it in the order it keeps: the ending chosen in MixSetup last
  await page.getByRole('navigation', { name: 'Main' }).getByRole('link', { name: 'Listen', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Bravo here' })).toBeVisible();
});

test('a grandfathered account mixes a device song with a hosted one, and the queue names both sources', async ({ page, request }) => {
  const user = listener('lf-mixed');
  // "Song 1.wav" is hosted and joined the catalogue as an accepted upload does
  const made = await seeded(request, user, { songs: 1, seconds: 12, catalogue: true, local_songs: 1, local_titles: ['Device song'] });
  const [device] = made.local_songs;
  await asLocalFirst(page, user, { hosted: true });
  await connectOnThisDevice(page, made.workspace_id, [{ songId: device, title: 'Device song', audio: true }]);

  await page.goto('/library');
  // each row's place chip says where the song is kept (PlaceChip.tsx), and neither needs a line
  // saying it cannot play here
  const place = (title: string) => page.locator('li.song-row', { hasText: title }).locator('.place-chip');
  await expect(place('Device song')).toHaveAttribute('title', /On this device/);
  await expect(place('Song 1')).toHaveAttribute('title', /In your cloud library/);
  await expect(page.locator('li.song-row .place-line[data-can-play="no"]')).toHaveCount(0);

  await page.getByRole('navigation', { name: 'Main' }).getByRole('link', { name: 'Make a Mix', exact: true }).click();
  await page.getByRole('button', { name: 'Play', exact: true }).click();
  await expect(page).toHaveURL(/\/listen$/);
  const queue = page.getByTestId('queue-sources');
  await expect(queue.locator('li', { hasText: 'Device song' })).toContainText('From this device', { timeout: 20_000 });
  // the hosted song is looked up as the engine reaches for it, which locally can take some
  // seconds after the first press of a visit (T-20261125-b2cd)
  await expect(queue.locator('li', { hasText: 'Song 1' })).toContainText('From your cloud library', { timeout: 40_000 });
});

test('an account with songs in both places makes the current mix with the shared mixer', async ({ page, request }) => {
  const user = listener('lf-one-mixer');
  const made = await seeded(request, user, { songs: 1, seconds: 12, catalogue: true, local_songs: 1, local_titles: ['Device song'] });
  const [device] = made.local_songs;
  await asLocalFirst(page, user, { hosted: true });
  await connectOnThisDevice(page, made.workspace_id, [{ songId: device, title: 'Device song', audio: true }]);

  await page.goto('/mixes');
  await expect(page.getByRole('heading', { name: 'Make a Mix', level: 1 })).toBeVisible();
  // the shared mixer, never the separate card
  await expect(page.getByRole('region', { name: 'Make a new mix' })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Your mix' })).toHaveCount(0);
  await page.getByRole('button', { name: 'Play', exact: true }).click();
  await expect(page).toHaveURL(/\/listen$/);
  const queue = page.getByTestId('queue-sources');
  await expect(queue.locator('li', { hasText: 'Device song' })).toContainText('From this device', { timeout: 20_000 });
  // the cloud copy is looked up as the music reaches it; the test above waits for that answer
  await expect(queue.locator('li', { hasText: 'Song 1' })).toContainText(/From your cloud library|Checked when it comes up/);

  // the mini player follows it across pages
  await page.getByRole('navigation', { name: 'Main' }).getByRole('link', { name: 'Library', exact: true }).click();
  await expect(page.locator('aside.mini')).toContainText(/Device song|Song 1/);
  // and it is the current mix: My Mixes reads it back after a reload
  await page.goto('/mixes/mine');
  const current = page.getByRole('region', { name: 'Current mix' });
  await expect(current.getByRole('heading', { name: 'Device song to Song 1' })).toBeVisible({ timeout: 20_000 });
  await expect(current).toContainText('2 songs');
});
