import { render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { setFlags } from '../flags';
import { feelOff } from '../test/feel';
import { cloudAccount } from '../test/cloudAccount';
import { Billing } from './Billing';
import { launchTiles, PurchaseCelebration, receiptDate, type Receipt } from './PurchaseCelebration';

// What you bought, after Checkout (billing.purchase_celebration): a short syncing state, then
// what is active with a receipt summary and three tiles. Nothing loops, and with the feel's motion
// off (Still, reduced motion) nothing is marked to move. Checked at a phone's and a desktop's width.

const node = (globalThis as unknown as { process: { cwd(): string; getBuiltinModule(id: string): unknown } }).process;
const fs = node.getBuiltinModule('node:fs') as { readFileSync(path: string, encoding: 'utf8'): string };

afterEach(() => setFlags(null));

const WIDTHS = [375, 1280] as const;
function atWidth(width: number) {
  Object.defineProperty(window, 'innerWidth', { configurable: true, value: width });
  window.dispatchEvent(new Event('resize'));
}

const RECEIPT: Receipt = {
  plan: 'premium',
  plan_label: 'Pro',
  interval: 'month',
  renews_at: Date.UTC(2026, 11, 30) / 1000,
  ends_at: null,
  addon: { id: 'storage_250', label: '250 GB', interval: 'year' },
  party_pass: null,
};

describe('PurchaseCelebration', () => {
  it.each(WIDTHS)('says it is syncing while Stripe settles, with nothing else yet, at %ipx', (width) => {
    atWidth(width);
    const { container } = render(<PurchaseCelebration state="syncing" kind="plan" planLabel="Pro" receipt={null} />);
    expect(screen.getByText(/Syncing with Stripe/)).toBeTruthy();
    expect(container.querySelector('[aria-busy="true"]')).toBeTruthy();
    expect(container.querySelectorAll('.cloud-celebrate-tiles li')).toHaveLength(0);
  });

  it.each(WIDTHS)('shows what is active, the receipt and three tiles at %ipx', (width) => {
    atWidth(width);
    render(<PurchaseCelebration state="active" kind="plan" planLabel="Pro" receipt={RECEIPT} />);
    expect(screen.getByRole('heading', { name: 'You’re on Pro' })).toBeTruthy();
    const receipt = screen.getByTestId('purchase-receipt');
    expect(receipt.textContent).toContain('Pro, billed monthly');
    expect(receipt.textContent).toContain('250 GB Cloud storage, billed yearly');
    expect(receipt.textContent).toContain(receiptDate(RECEIPT.renews_at!));
    expect(receiptDate(RECEIPT.renews_at!)).toBe('30 December 2026');
    expect(screen.getByText(/Cancel any time/)).toBeTruthy();
    expect(screen.getByRole('heading', { name: 'Start here' })).toBeTruthy();
    const tiles = screen.getAllByRole('link');
    expect(tiles).toHaveLength(3);
    expect(tiles[0].getAttribute('href')).toBe('/listen');
  });

  it('marks nothing to move with the feel motion off', () => {
    feelOff();
    const { container } = render(<PurchaseCelebration state="active" kind="pass" planLabel="Free" receipt={null} />);
    expect(container.querySelector('[data-stagger]')).toBeNull();
    expect(container.querySelector('[style]')).toBeNull();
    expect(screen.getByRole('heading', { name: 'Your Party Night Pass is ready' })).toBeTruthy();
  });

  it('never loops an animation', () => {
    const css = fs.readFileSync(`${node.cwd()}/src/cloud/account.css`, 'utf8');
    const section = css.slice(css.indexOf('.cloud-celebrate'));
    expect(section).not.toMatch(/infinite/);
    expect(section).not.toMatch(/@keyframes/);
  });

  it('has three tiles for every kind of purchase', () => {
    for (const kind of ['plan', 'pass', 'addon', 'pack'] as const) {
      expect(launchTiles(kind, 'standard')).toHaveLength(3);
    }
    expect(launchTiles('plan', 'standard')[0].title).toBe('Open a Hangout Room');
    expect(launchTiles('plan', 'premium')[0].title).toBe('Open a Party Room');
  });

  it('takes the place of the one confirmed line on Plan and billing only with its flag', () => {
    const account = { ...cloudAccount({ plan: 'premium' }), features: { 'billing.purchase_celebration': true } };
    const { unmount } = render(<Billing account={account} busy={false} phase="confirmed" consentVersion="v1" onCheckout={() => {}} onPortal={() => {}} />);
    expect(screen.getByRole('heading', { name: 'You’re on Premium' })).toBeTruthy();
    unmount();
    render(<Billing account={{ ...account, features: {} }} busy={false} phase="confirmed" consentVersion="v1" onCheckout={() => {}} onPortal={() => {}} />);
    expect(screen.queryByRole('heading', { name: /You’re on/ })).toBeNull();
    expect(screen.getByText(/Thanks for subscribing/)).toBeTruthy();
  });
});
