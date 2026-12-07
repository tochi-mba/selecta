import { fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { Account, BillingStanding } from './api';
import { BillingStandingNotice, fingerprint, standingWords } from './BillingStanding';

const AT = Date.UTC(2026, 11, 4, 12) / 1000;

function account(standing: BillingStanding | null, features: Record<string, boolean> = {}): Account {
  return {
    user: { id: 'u', email: 'a@example.com', email_verified: true },
    workspace: { id: 'w', name: 'Mine', role: 'owner' },
    entitlement: { plan: 'standard', plan_version: 1, storage_limit_bytes: 0, storage_used_bytes: 0, storage_state: 'ok' },
    billing: { consent_version: '1', standing },
    features: { 'billing.standing': true, 'billing.portal': true, ...features },
    feature_locks: {},
  };
}

const failed: BillingStanding = { state: 'payment_failed', plan_label: 'Standard', at: AT, key: 'payment_failed:sub_1:1', can_manage: true };

afterEach(() => localStorage.clear());

describe('billing moments', () => {
  it('says each moment in plain words with its date', () => {
    expect(standingWords(failed, 'UTC')!.text).toMatch(/^We couldn’t take your last payment\. Your Standard plan stays until .*2026.*\. Update your card to keep it\.$/);
    expect(standingWords({ ...failed, state: 'cancelling' }, 'UTC')!.text).toMatch(/^Your Standard plan ends on .+\. After that you’re on Free\.$/);
    expect(standingWords({ ...failed, state: 'ended_payment_failed' }, 'UTC')!.text).toMatch(/because payment failed\. Your music and mixes are still here\.$/);
    expect(standingWords({ ...failed, state: 'action_required', at: null }, 'UTC')!.text).toMatch(/confirm your payment for Standard/);
  });

  it('says a paused plan as paused, with a way to start it again, and never as ended', () => {
    const paused = standingWords({ ...failed, state: 'paused' }, 'UTC')!;
    expect(paused.text).toMatch(/^Your Standard plan has been paused since .*2026.* and won’t renew while it is\. You’re on Free until it starts again\. Your music and mixes are still here\.$/);
    expect(paused).toMatchObject({ tone: 'info', action: 'Start it again' });
    expect(paused.text).not.toMatch(/ended|cancel|failed/);
    expect(standingWords({ ...failed, state: 'paused', at: null }, 'UTC')!.text).toMatch(/^Your Standard plan is paused and won’t renew while it is\./);
  });

  it('says a pause chosen in the portal before it starts, on Plan & billing only (T-20261129-3f80)', () => {
    const pausing: BillingStanding = { ...failed, state: 'pausing', resumes_at: failed.at! + 30 * 86_400, key: 'pausing:sub_1:1' };
    const words = standingWords(pausing, 'UTC')!;
    expect(words.text).toMatch(/^Your Standard plan pauses on .*2026.* and starts again on .+\.$/);
    expect(words).toMatchObject({ tone: 'info', action: 'Remove the pause' });
    expect(standingWords({ ...pausing, resumes_at: null }, 'UTC')!.text).toMatch(/^Your Standard plan pauses on .*2026.*\.$/);
    const portal = vi.fn();
    const { rerender, container } = render(<BillingStandingNotice account={account(pausing, { 'billing.pause': true })} place="billing" onPortal={portal} />);
    fireEvent.click(screen.getByRole('button', { name: 'Remove the pause' }));
    expect(portal).toHaveBeenCalledTimes(1);
    rerender(<BillingStandingNotice account={account(pausing, { 'billing.pause': true })} place="shell" onPortal={portal} />);
    expect(container.textContent).toBe('');
    rerender(<BillingStandingNotice account={account(pausing, { 'billing.pause': false })} place="billing" onPortal={portal} />);
    expect(container.textContent).toBe('');
  });

  it('shows a paused plan only where pausing is on, in the shell and on Plan & billing', () => {
    const paused: BillingStanding = { ...failed, state: 'paused', key: 'paused:sub_1:1' };
    const portal = vi.fn();
    const { rerender, container } = render(<BillingStandingNotice account={account(paused, { 'billing.pause': true })} place="shell" onPortal={portal} />);
    // calm, not an alarm: a status with no "Contact support", and a way back in
    expect(screen.getByRole('status')).toHaveTextContent('until it starts again');
    expect(screen.queryByRole('alert')).toBeNull();
    expect(screen.queryByRole('link', { name: 'Contact support' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Start it again' }));
    expect(portal).toHaveBeenCalledTimes(1);
    rerender(<BillingStandingNotice account={account(paused, { 'billing.pause': false })} place="shell" onPortal={portal} />);
    expect(container.textContent).toBe('');
    rerender(<BillingStandingNotice account={account(paused, { 'billing.pause': true, 'billing.portal': false })} place="billing" onPortal={portal} />);
    expect(screen.getByRole('status')).toHaveTextContent('has been paused since');
    expect(screen.queryByRole('button', { name: 'Start it again' })).toBeNull();
  });

  it('says nothing for a moment a newer server names and this page does not know', () => {
    const unknown = { ...failed, state: 'something_new', key: 'new:1' } as unknown as BillingStanding;
    expect(standingWords(unknown)).toBeNull();
    const { container } = render(<BillingStandingNotice account={account(unknown)} place="billing" onPortal={() => undefined} />);
    expect(container.textContent).toBe('');
  });

  it('opens the portal from the notice, and stays dismissed for that event only', () => {
    const portal = vi.fn();
    const { rerender } = render(<BillingStandingNotice account={account(failed)} place="shell" onPortal={portal} />);
    fireEvent.click(screen.getByRole('button', { name: 'Update card' }));
    expect(portal).toHaveBeenCalledTimes(1);
    expect(screen.getByRole('link', { name: 'Contact support' }).getAttribute('href')).toMatch(/^mailto:support@selectadj\.app\?/);
    fireEvent.click(screen.getByRole('button', { name: 'Dismiss' }));
    expect(screen.queryByRole('alert')).toBeNull();
    // storage keeps a one-way fingerprint, never the event key itself
    const stored = Object.keys(localStorage).map((name) => localStorage.getItem(name) ?? '').join(' ');
    expect(stored).not.toContain(failed.key);
    expect(stored).not.toContain('payment');
    expect(stored).toContain(fingerprint(failed.key));
    rerender(<BillingStandingNotice account={account(failed)} place="shell" onPortal={portal} />);
    expect(screen.queryByRole('alert')).toBeNull();
    // a new event (cancelling) has a new key and shows again
    rerender(<BillingStandingNotice key="next" account={account({ ...failed, state: 'cancelling', key: 'cancelling:sub_1:2' })} place="shell" onPortal={portal} />);
    expect(screen.getByRole('button', { name: 'Keep my plan' })).toBeTruthy();
  });

  it('tells a member who cannot manage billing who can, and shows nothing with the flag off', () => {
    const { rerender, container } = render(<BillingStandingNotice account={account({ ...failed, can_manage: false })} place="billing" onPortal={() => undefined} />);
    expect(screen.queryByRole('button', { name: 'Update card' })).toBeNull();
    expect(screen.getByText('The workspace owner can update the payment details.')).toBeTruthy();
    rerender(<BillingStandingNotice account={account(failed, { 'billing.standing': false })} place="billing" onPortal={() => undefined} />);
    expect(container.textContent).toBe('');
  });
});
