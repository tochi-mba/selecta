import { readFileSync } from 'node:fs';
import { expect, test } from '@playwright/test';
import { accessible, agreeIfAsked, goTo, listener, mainNav, r2Log, signedIn, switchOff } from './cloud';

// SC-0402-03 (over quota), SC-0398-05 (upload resume) and SC-0412-04 (data export).


test('over quota: the banner names the overage, uploads wait, listening and downloads still work', async ({ page, request }) => {
  const user = listener('over');
  await signedIn(page, request, user, { songs: 2, seconds: 3 });
  // the earlier upload panel's controls (Uploads.tsx), with cloud.upload_page off for this person
  await switchOff(request, user, ['cloud.upload_page']);
  await page.reload();
  await request.post('/test/quota', { data: { user, limit_bytes: 100_000 } });
  const banner = page.getByRole('status').filter({ hasText: 'over Free’s' });
  await expect(banner).toBeVisible();
  await expect(banner).toContainText(/You’re \d+\.\d MB over Free’s 0\.1 MB/);
  await expect(banner).toContainText('Nothing has been deleted.');
  await accessible(page, 'over-quota overview');

  await goTo(page, 'Upload music');
  await expect(page.getByText(/new uploads and exports are paused/)).toBeVisible();
  await expect(page.getByRole('button', { name: 'Start upload' })).toBeDisabled();
  await expect(page.locator('input[type=file]:not([data-pick="folder"])')).toBeDisabled();

  await banner.getByRole('button', { name: 'Manage storage' }).click();
  await expect(mainNav(page).getByRole('link', { name: 'Library', exact: true })).toHaveAttribute('aria-current', 'page');
  // the songs stay in the library to play (the shared mixer's cloud copies: cloudLibraryMedia.test.ts)
  await expect(page.locator('li.song-row', { hasText: 'Song 1' }).first()).toBeVisible();

  await goTo(page, 'Account');
  const download = page.waitForEvent('download');
  await page.getByRole('button', { name: 'Download my data' }).click();
  expect((await download).suggestedFilename()).toBe('selectadj-account-export.zip');

  await goTo(page, 'Plan & billing');
  await expect(page.getByRole('region', { name: 'Exports this month' })).toContainText('Paused while you are over your Cloud storage limit');
  await banner.getByRole('button', { name: 'Upgrade' }).click();
  await expect(page.getByRole('radiogroup', { name: 'Plan' }).getByRole('radio', { name: /^Premium/ })).toBeVisible();
});

test('Download my data saves a ZIP with originals, settings.json and mixes.json', async ({ page, request }) => {
  const user = listener('export');
  await signedIn(page, request, user, { songs: 1, seconds: 1, path: '/account' });
  const download = page.waitForEvent('download');
  await page.getByRole('button', { name: 'Download my data' }).click();
  const saved = await download;
  expect(saved.suggestedFilename()).toBe('selectadj-account-export.zip');
  // A ZIP's central directory names every entry in plain bytes.
  const names = readFileSync(await saved.path()).toString('latin1');
  for (const entry of ['settings.json', 'mixes.json', 'manifest.json', 'assets.json', 'originals/']) expect(names).toContain(entry);
  // the card says what the file holds, one line each (defd3675)
  const holds = page.getByRole('list', { name: 'What is in the file' });
  await expect(holds).toContainText('as the original files you uploaded');
  await expect(holds).toContainText('settings.json');
  await expect(holds).toContainText('mixes.json');
});

test('a refreshed browser carries on an upload from the parts already uploaded', async ({ page, request }) => {
  const user = listener('resume');
  await signedIn(page, request, user, { path: '/upload' });
  // the earlier upload panel's controls (Uploads.tsx), with cloud.upload_page off for this person
  await switchOff(request, user, ['cloud.upload_page']);
  await page.reload();
  // 60 seconds of WAV is about 10.6 MB: two 8 MiB parts.
  const audio = Buffer.from(await (await request.get('/test/wav?seconds=60')).body());
  const file = { name: 'Long Take.wav', mimeType: 'audio/wav', buffer: audio };
  await request.delete('/test/r2/log');
  await request.post('/test/r2/fail-parts', { data: { parts: [2] } });

  await page.locator('input[type=file]:not([data-pick="folder"])').setInputFiles(file);
  await agreeIfAsked(page);
  await page.getByRole('button', { name: 'Start upload' }).click();
  await expect(page.getByText('Needs attention', { exact: true })).toBeVisible({ timeout: 60_000 });
  const before = await r2Log(request);
  expect(before.filter((entry) => entry.method === 'PUT' && entry.status === 200).map((entry) => entry.part)).toEqual([1]);

  await request.post('/test/r2/fail-parts', { data: { parts: [] } });
  await page.reload();
  const unfinished = page.getByRole('region', { name: 'Unfinished uploads' });
  await expect(unfinished).toContainText('Long Take.wav');
  await page.locator('input[type=file]:not([data-pick="folder"])').setInputFiles(file);
  await agreeIfAsked(page);
  await page.getByRole('button', { name: 'Start upload' }).click();
  await expect(page.getByText('Upload accepted')).toBeVisible({ timeout: 60_000 });
  const sent = (await r2Log(request)).filter((entry) => entry.method === 'PUT' && entry.status === 200).map((entry) => entry.part);
  // Part 1 went once, before the refresh; only part 2 was sent after it.
  expect(sent).toEqual([1, 2]);
  await expect(unfinished).toHaveCount(0);
  // the upload is kept in the cloud library (an account whose only song arrived this way still
  // opens on the welcome steps, so the server's own list is read)
  const kept = await request.get('/api/assets?limit=50', { headers: { Authorization: `Bearer e2e:${user}` } });
  expect(kept.ok(), await kept.text()).toBeTruthy();
  expect(((await kept.json()).assets as { name: string }[]).map((asset) => asset.name)).toContain('Long Take.wav');
});
