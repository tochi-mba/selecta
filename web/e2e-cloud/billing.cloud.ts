import { expect, test } from '@playwright/test';
import { accessible, listener, signedIn } from './cloud';

// SC-0402-04 (meters) and SC-0403-04 (checkout consent and confirmation), on the real Cloud API.

test('Plan & billing shows storage, analysis today, the share of Lucy left and exports, with resets', async ({ page, request }) => {
  const user = listener('meters');
  await signedIn(page, request, user, { songs: 2, seconds: 2 });
  await request.post('/test/usage', { data: { user, amounts: { analysis_song: 12, 'lucy_turn.everyday': 9, export: 1 } } });
  await page.goto('/account/billing');
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Plan & billing');
  const storage = page.getByRole('region', { name: 'Cloud storage' });
  await expect(storage).toContainText('of 10.0 GB');
  await expect(page.getByRole('region', { name: 'Songs analysed today' })).toContainText('12 of 150 songs');
  await expect(page.getByRole('region', { name: 'Songs analysed today' })).toContainText('Resets');
  // Lucy is a share of the month left, never a count of turns (ADR-0484 rule 4): 9 used of 40 is 77% left
  const lucy = page.getByRole('region', { name: 'Lucy usage' });
  await expect(lucy.getByRole('meter', { name: 'This month' })).toHaveAttribute('aria-valuetext', /^77% left, back (\d+ \w+|\w+ \d+)$/);
  await expect(lucy).not.toContainText(/turn/i);
  await expect(page.getByRole('region', { name: 'Exports this month' })).toContainText('1 of 3 exports');
  await expect(page.getByRole('region', { name: 'Your plan' }).getByRole('listitem').filter({ hasText: 'Lucy Basic.' })).toBeVisible();
  await accessible(page, 'billing');
});

test('checkout needs all three consents, sends the consent version, and waits for the snapshot', async ({ page, request }) => {
  const user = listener('checkout');
  await signedIn(page, request, user, { path: '/account/billing' });
  await request.post('/test/checkout-delay', { data: { seconds: 4 } });
  // the plan picker: a radio per plan, then one Continue button for the chosen plan
  await page.getByRole('radiogroup', { name: 'Plan' }).getByRole('radio', { name: /^Premium/ }).check();
  const choose = page.getByRole('button', { name: 'Continue with Premium' });
  await expect(choose).toBeDisabled();
  await page.getByLabel('I agree to the subscription terms.').check();
  await page.getByLabel('I ask for access to start immediately.').check();
  await expect(choose).toBeDisabled();
  await page.getByLabel(/14-day cancellation right/).check();
  await expect(page.getByText(/Consent wording version terms-e2e-2026-11/)).toBeVisible();
  // before any payment the page says what every plan includes (billing.plan_jobs) and, by the
  // button, how cancelling works (billing.cancel_terms), with nothing about refunds
  await expect(page.getByTestId('every-plan')).toContainText('Every plan includes the transitions themselves, on Free too');
  const cancelling = page.getByTestId('cancel-terms');
  await expect(cancelling).toContainText('Cancel any time from this page, in the Stripe billing portal.');
  await expect(cancelling).toContainText('nothing in your library is deleted');
  await expect(cancelling).not.toContainText(/refund/i);

  const sent = page.waitForRequest((sent) => sent.url().endsWith('/api/billing/checkout'));
  await choose.click();
  const body = (await sent).postDataJSON();
  expect(body).toEqual({
    plan: 'premium', interval: 'month', consent_version: 'terms-e2e-2026-11',
    accepted_terms: true, requested_immediate_access: true, acknowledged_cancellation_right: true,
  });

  await expect(page.getByRole('heading', { name: 'Test checkout: premium' })).toBeVisible();
  await page.getByRole('button', { name: 'Pay' }).click();
  // Back on Selecta before the "webhook" lands: never a premature "You're on Premium". The purchase
  // celebration (billing.purchase_celebration, on by default) says it is syncing meanwhile.
  await expect(page.getByText('Syncing with Stripe. This takes a few seconds, and you can stay on this page.')).toBeVisible();
  await expect(page.getByText(/You’re on Premium/)).toHaveCount(0);
  // the plan is said on the side bar's account button, as it was on the older rail's chip
  const account = page.getByRole('navigation', { name: 'Main' }).getByRole('button', { name: /^Account: / });
  await expect(account).toContainText('Free plan');
  await expect(page.getByRole('heading', { name: 'You’re on Premium' })).toBeVisible({ timeout: 30_000 });
  await expect(account).toContainText('Premium plan');
  await expect(page.getByRole('region', { name: 'Cloud storage' })).toContainText('of 100.0 GB');
  expect(new URL(page.url()).search).toBe('');
});

test('a paid plan changes or cancels in the portal', async ({ page, request }) => {
  const user = listener('portal');
  await signedIn(page, request, user, { path: '/account/billing' });
  await request.post('/test/checkout-delay', { data: { seconds: 0 } });
  for (const box of ['I agree to the subscription terms.', 'I ask for access to start immediately.']) await page.getByLabel(box).check();
  await page.getByLabel(/14-day cancellation right/).check();
  await page.getByRole('radiogroup', { name: 'Plan' }).getByRole('radio', { name: /^Standard/ }).check();
  await page.getByRole('button', { name: 'Continue with Standard' }).click();
  await page.getByRole('button', { name: 'Pay' }).click();
  await expect(page.getByText(/You’re on Standard/)).toBeVisible({ timeout: 30_000 });
  // The server only returns to an https address, and this test server has no TLS: send the
  // request on as the production site would (https), and let the fake portal come back over http.
  await page.route('**/api/billing/portal', async (route) => {
    const body = route.request().postDataJSON() as { return_url: string };
    await route.continue({ postData: JSON.stringify({ return_url: body.return_url.replace(/^http:/, 'https:') }) });
  });
  await page.getByRole('button', { name: 'Change plan' }).click();
  await expect(page.getByRole('heading', { name: 'Test billing portal' })).toBeVisible();
  await page.getByRole('link', { name: 'Return to SelectaDJ' }).click();
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Plan & billing');
});
