import { act, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { setFlags } from '../../flags';
import { RemoteStep, type StepProps } from './steps';

// T-20261125-6b8d (devices.remote_qr): the Remote step offers a QR code for this SelectaDJ, drawn in
// bands so the feel system can bring it in as an opacity-only wave; Finish is kept.

const props = (): StepProps => ({ state: { capability: null } as unknown as StepProps['state'], onChange: vi.fn(), deps: {} as StepProps['deps'], session: () => null } as unknown as StepProps);
afterEach(() => act(() => setFlags(null)));

describe('the onboarding Remote step', () => {
  it('shows a QR code that opens this SelectaDJ, in wave bands, with Finish', () => {
    act(() => setFlags({ 'devices.remote_qr': true, 'devices.remote_control': true }));
    render(<RemoteStep {...props()} />);
    const qr = screen.getByTestId('onboarding-remote-qr');
    expect(qr.dataset.link).toBe(`${location.origin}/listen`);
    expect(qr.hasAttribute('data-qr-wave')).toBe(true);
    expect(qr.querySelectorAll('path[style*="--i"]').length).toBeGreaterThan(1);
    expect(screen.getByRole('img', { name: 'QR code that opens SelectaDJ on your phone' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Finish' })).toBeInTheDocument();
  });

  it('with the flag off, says how in words and draws no code', () => {
    act(() => setFlags({ 'devices.remote_qr': false }));
    render(<RemoteStep {...props()} />);
    expect(screen.queryByTestId('onboarding-remote-qr')).toBeNull();
    expect(screen.getByText(/Open SelectaDJ on it and sign in with the same account/)).toBeInTheDocument();
  });
});
