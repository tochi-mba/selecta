import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cloudAccount } from '../test/cloudAccount';
import { setAccountFeatures, setFlags } from '../flags';
import type { Account } from './api';
import { Billing } from './Billing';
import { StorageAddons } from './BillingOffers';
import { setLivePrices } from './livePrices';
import { PLAN_PRICES_V3, STORAGE_ADDONS, yearlySavingPence } from './prices';
import { setLandingFlags } from './welcome/landingFlags';

// Plan catalogue v3 on Plan and billing (PR #210 Phase 6): Plus and Pro behind billing.plans_v3,
// the yearly saving worked out from the real prices with no "was" price, Cancel plan that never
// deletes a library (billing.one_click_cancel), and storage add-ons only for an account with the
// hosted grant (billing.storage_addons). Each is checked at a phone's width and a desktop's: jsdom
// lays nothing out, so the page must say the same at both.

const node = (globalThis as unknown as { process: { cwd(): string; getBuiltinModule(id: string): unknown } }).process;
const fs = node.getBuiltinModule('node:fs') as { readFileSync(path: string, encoding: 'utf8'): string };
const repoFile = (path: string) => fs.readFileSync(`${node.cwd()}/../${path}`, 'utf8');

afterEach(() => {
  setFlags(null);
  setAccountFeatures(null);
  setLivePrices(null);
  setLandingFlags(null);
});

const noop = () => {};
const WIDTHS = [375, 1280] as const;
function atWidth(width: number) {
  Object.defineProperty(window, 'innerWidth', { configurable: true, value: width });
  window.dispatchEvent(new Event('resize'));
}

function account(features: Record<string, boolean>, plan = 'free', extra: Partial<Account> = {}): Account {
  return { ...cloudAccount({ plan }), features, ...extra };
}
const V3 = { 'billing.plans_v3': true, 'billing.checkout': true, 'billing.portal': true };

describe('plan cards on catalogue v3 (billing.plans_v3)', () => {
  it.each(WIDTHS)('name Plus and Pro with their v3 prices and the saving from the real prices at %ipx', async (width) => {
    atWidth(width);
    const user = userEvent.setup();
    render(<Billing account={account(V3)} busy={false} phase="idle" consentVersion="v1" onCheckout={noop} onPortal={noop} />);
    expect(screen.getByRole('radio', { name: /^Plus/ })).toBeTruthy();
    expect(screen.getByRole('radio', { name: /^Pro/ })).toBeTruthy();
    expect(screen.getAllByText('£7.99').length).toBeGreaterThan(0);
    await user.click(screen.getByRole('button', { name: 'Annual' }));
    const saving = yearlySavingPence(PLAN_PRICES_V3.standard.monthPence, PLAN_PRICES_V3.standard.yearPence);
    expect(saving).toBe(2688);
    expect(screen.getByText(/Save £26\.88\./)).toBeTruthy();
    // never a made-up earlier price
    expect(document.body.textContent).not.toMatch(/\bwas\b/i);
  });

  it('sell Hangout Rooms on Plus and Party Rooms on Pro to a local-first account', () => {
    render(<Billing account={account(V3, 'free', { experience: { local_first: true, hosted: false } })} busy={false} phase="idle" consentVersion="v1" onCheckout={noop} onPortal={noop} localFirst />);
    const plus = screen.getByRole('radio', { name: /^Plus/ }).closest('label') as HTMLElement;
    const pro = screen.getByRole('radio', { name: /^Pro/ }).closest('label') as HTMLElement;
    expect(within(plus).getByText(/Two Hangout Rooms a month, each for up to 15 guests and 4 hours/)).toBeTruthy();
    expect(within(pro).getByText(/Party Rooms with no monthly limit, each for up to 100 guests and 12 hours/)).toBeTruthy();
    expect(within(pro).getByText(/TV stage, voting rounds, the live Vibe Pulse/)).toBeTruthy();
  });

  it('stay v2 when the server says nothing of the flag', () => {
    render(<Billing account={account({})} busy={false} phase="idle" consentVersion="v1" onCheckout={noop} onPortal={noop} />);
    expect(screen.queryByRole('radio', { name: /^Plus/ })).toBeNull();
    expect(screen.getByRole('radio', { name: /^Standard/ })).toBeTruthy();
  });

  it('match the catalogue in plans.py', () => {
    const source = repoFile('src/selecta/billing/plans.py');
    expect(source).toMatch(/max_guests=15,\s+max_hours=4,\s+request_renders_per_hour=60,\s+rooms_per_month=2/);
    expect(source).toMatch(/open_rooms=1, max_guests=100, max_hours=12/);
    expect(repoFile('src/selecta/billing/live_prices.py')).toMatch(/"standard": MappingProxyType\(\{"month": 799, "year": 6900\}\)/);
  });
});

describe('Cancel plan in one click (billing.one_click_cancel)', () => {
  it.each(WIDTHS)('opens the portal at cancelling and says nothing is deleted at %ipx', async (width) => {
    atWidth(width);
    const onPortal = vi.fn();
    const user = userEvent.setup();
    render(<Billing account={account({ ...V3, 'billing.one_click_cancel': true }, 'standard')} busy={false} phase="idle" consentVersion="v1" onCheckout={noop} onPortal={onPortal} />);
    await user.click(screen.getByRole('button', { name: 'Cancel plan' }));
    expect(onPortal).toHaveBeenCalledWith('cancel');
    expect(screen.getByTestId('cancel-keeps-library').textContent).toMatch(/nothing in your library is deleted/);
  });

  it('is gone with the flag off', () => {
    render(<Billing account={account(V3, 'standard')} busy={false} phase="idle" consentVersion="v1" onCheckout={noop} onPortal={noop} />);
    expect(screen.queryByRole('button', { name: 'Cancel plan' })).toBeNull();
  });
});

describe('storage add-ons (billing.storage_addons)', () => {
  const view = {
    available: true,
    reason: null,
    addons: STORAGE_ADDONS.map((addon) => ({ id: addon.id, label: addon.label, month: addon.monthPence, year: addon.yearPence, yearly_saving: 0, on_sale: { month: true, year: true } })),
    current: null,
  };

  it('are never asked for or shown without the hosted grant', () => {
    const api = vi.fn();
    render(<StorageAddons account={account({ ...V3, 'billing.storage_addons': true, 'cloud.hosted_media': false }, 'standard')} api={api} workspaceId="ws-1" />);
    expect(api).not.toHaveBeenCalled();
    expect(screen.queryByText('Cloud storage add-on')).toBeNull();
  });

  it.each(WIDTHS)('show the three sizes, prorated, to a hosted account at %ipx', async (width) => {
    atWidth(width);
    const api = vi.fn().mockResolvedValue(view);
    render(<StorageAddons account={account({ ...V3, 'billing.storage_addons': true, 'cloud.hosted_media': true }, 'standard')} api={api as never} workspaceId="ws-1" />);
    await waitFor(() => expect(screen.getByText('Cloud storage add-on')).toBeTruthy());
    expect(api).toHaveBeenCalledWith('/billing/storage-addon', undefined, 'ws-1');
    for (const size of ['100 GB', '250 GB', '500 GB']) expect(screen.getByText(size)).toBeTruthy();
    expect(screen.getByText(/every change is prorated/)).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Add 100 GB' })).toBeTruthy();
  });

  it('are left out when nothing is on sale here', async () => {
    const api = vi.fn().mockResolvedValue({ ...view, available: false, reason: 'addons_not_configured' });
    const { container } = render(<StorageAddons account={account({ ...V3, 'billing.storage_addons': true, 'cloud.hosted_media': true }, 'standard')} api={api as never} workspaceId="ws-1" />);
    await waitFor(() => expect(api).toHaveBeenCalled());
    expect(container.textContent).toBe('');
  });
});
