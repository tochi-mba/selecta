import { act, cleanup, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { setFlags } from '../flags';
import { resetPrefs, setPrefs } from '../state/prefs';
import { CloudError } from './api';
import { VerifyEmail } from './Gate';

// T-20261125-5557: the verify-email gate can send the email again (flag cloud.verify_email_resend).
// The server answers the real seconds until the next is allowed; the button waits exactly that
// long behind a ring that empties over it, and the gate says when the email went.
const SENT_AT = new Date(2026, 11, 6, 14, 5, 0);
const resendButton = () => screen.getByRole('button', { name: /Resend email|Sending/ });
const ringMs = () => (document.querySelector('.cooldown-ring') as SVGElement | null)?.style.getPropertyValue('--cooldown-ms') ?? null;

function mount(resend: () => Promise<{ retry_after_s: number }>) {
  return render(<VerifyEmail email="new@example.test" onSignOut={() => undefined} resend={resend} />);
}

const press = async () => { await act(async () => { resendButton().click(); await vi.advanceTimersByTimeAsync(0); }); };

beforeEach(() => { vi.useFakeTimers(); vi.setSystemTime(SENT_AT); setFlags({}); });
afterEach(() => { cleanup(); setFlags(null); resetPrefs(); vi.useRealTimers(); });

describe('sending the verification email again', () => {
  it('says when it went, and waits the server’s minute behind a ring that empties over it', async () => {
    const resend = vi.fn(async () => ({ retry_after_s: 60 }));
    mount(resend);
    await press();
    expect(resend).toHaveBeenCalledTimes(1);
    const said = screen.getByRole('status');
    expect(said).toHaveTextContent(/Sent again at 2:05/);
    expect(said).toHaveTextContent(/You can send another at 2:06/);
    expect(resendButton()).toBeDisabled();
    expect(resendButton()).toHaveAttribute('aria-describedby', said.id);
    expect(ringMs()).toBe('60000ms');
    await act(async () => { await vi.advanceTimersByTimeAsync(59_000); });
    expect(resendButton()).toBeDisabled();
    await act(async () => { await vi.advanceTimersByTimeAsync(1_000); });
    expect(resendButton()).toBeEnabled();
    expect(ringMs()).toBeNull();
    expect(screen.getByRole('status')).not.toHaveTextContent(/send another/);
  });

  it('waits as long as a refusal says when one had just gone, and draws no ring under Still', async () => {
    const refused = new CloudError('An email was sent a moment ago.', 429, 'verification_email_wait', { detail: { code: 'verification_email_wait', retry_after_s: 420 } });
    mount(vi.fn(async () => { throw refused; }));
    await press();
    expect(screen.getByRole('status')).toHaveTextContent(/An email was sent a moment ago\. You can send another at 2:12/);
    expect(ringMs()).toBe('420000ms');
    cleanup();
    act(() => setPrefs({ motion: 'still' }));
    mount(vi.fn(async () => ({ retry_after_s: 60 })));
    await press();
    expect(resendButton()).toBeDisabled();
    expect(ringMs()).toBeNull();
    expect(screen.getByRole('status')).toHaveTextContent(/You can send another at 2:06/);
  });

  it('says why when the email could not be sent, and can be pressed again', async () => {
    mount(vi.fn(async () => { throw new CloudError('The email couldn’t be sent just now. Try again in a minute.', 503, 'identity_unavailable'); }));
    await press();
    expect(screen.getByRole('alert')).toHaveTextContent('The email couldn’t be sent just now. Try again in a minute.');
    expect(resendButton()).toBeEnabled();
    expect(screen.queryByRole('status')).toBeNull();
  });

  it('is not offered with cloud.verify_email_resend off, and the gate holds together without it', () => {
    setFlags({ 'cloud.verify_email_resend': false });
    mount(vi.fn(async () => ({ retry_after_s: 60 })));
    expect(screen.queryByRole('button', { name: 'Resend email' })).toBeNull();
    expect(screen.getByRole('button', { name: 'I’ve verified my email' })).toBeVisible();
    expect(screen.getByText(/Can’t find the email\?/)).toBeVisible();
  });
});
