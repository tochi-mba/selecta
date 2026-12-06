import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it } from 'vitest';
import { setFlags } from '../flags';
import { DATA_SAVER_KEY, dataSaverChoice, dataSaverNow, metered } from './dataSaver';
import { DataSaverSetting } from './DataSaverSetting';
import { PROBE_RATE, PROBE_SAMPLES, playsLite, probeBytes } from './liteProbe';

// cloud.data_saver (T-20261125-5dc9): when the player plays compressed copies, the member's
// choice under Settings, and the probe that keeps a browser which does not decode them exactly
// on the lossless files.

afterEach(() => {
  localStorage.clear();
  act(() => setFlags(null));
});

const on = () => act(() => setFlags({ 'cloud.data_saver': true }));

describe('when the player saves data', () => {
  it('counts the browser’s data saver, mobile data and a slow link, and nothing it cannot see', () => {
    expect(metered({ saveData: true, effectiveType: '4g' })).toBe(true);
    expect(metered({ type: 'cellular', effectiveType: '4g' })).toBe(true);
    for (const slow of ['slow-2g', '2g', '3g']) expect(metered({ effectiveType: slow })).toBe(true);
    expect(metered({ type: 'wifi', effectiveType: '4g' })).toBe(false);
    // Safari and Firefox say nothing of their connection
    expect(metered(null)).toBe(false);
  });

  it('follows the member’s choice, only while the flag is on', () => {
    const phone = { type: 'cellular' };
    const wifi = { type: 'wifi', effectiveType: '4g' };
    localStorage.setItem(DATA_SAVER_KEY, 'always');
    expect(dataSaverNow(wifi)).toBe(false); // the flag is off
    on();
    expect(dataSaverNow(wifi)).toBe(true);
    localStorage.setItem(DATA_SAVER_KEY, 'never');
    expect(dataSaverNow(phone)).toBe(false);
    localStorage.removeItem(DATA_SAVER_KEY);
    expect(dataSaverChoice()).toBe('auto');
    expect(dataSaverNow(phone)).toBe(true);
    expect(dataSaverNow(wifi)).toBe(false);
  });
});

describe('the Data saver card', () => {
  it('is gone with the flag off', () => {
    const { container } = render(<DataSaverSetting />);
    expect(container).toBeEmptyDOMElement();
    expect(screen.queryByText(/Data saver/)).toBeNull();
  });

  it('offers three choices and keeps the one chosen on this device', async () => {
    on();
    render(<DataSaverSetting />);
    expect(screen.getByRole('heading', { name: 'Data saver' })).toBeInTheDocument();
    const automatic = screen.getByRole('radio', { name: /On mobile data and slow connections/ });
    expect(automatic).toBeChecked();
    await userEvent.click(screen.getByRole('radio', { name: /^Always/ }));
    expect(localStorage.getItem(DATA_SAVER_KEY)).toBe('always');
    await userEvent.click(screen.getByRole('radio', { name: /^Never/ }));
    expect(localStorage.getItem(DATA_SAVER_KEY)).toBe('never');
    await userEvent.click(automatic);
    expect(localStorage.getItem(DATA_SAVER_KEY)).toBeNull();
    expect(screen.getByText(/Exports are always made from the lossless files/)).toBeInTheDocument();
  });
});

describe('the probe for exact decoding', () => {
  const decodedAs = (length: number, sampleRate: number) => async () => ({ length, duration: length / sampleRate, sampleRate });

  it('is a real Ogg Opus stream', () => {
    const text = new TextDecoder('latin1').decode(new Uint8Array(probeBytes()));
    expect(text.startsWith('OggS')).toBe(true);
    expect(text).toContain('OpusHead');
  });

  it('passes a browser that decodes it to its exact length, at whatever rate it plays', async () => {
    expect(await playsLite(decodedAs(PROBE_SAMPLES, PROBE_RATE))).toBe(true);
    // resampled to 44.1 kHz: 4,416.4 samples, either side of it
    expect(await playsLite(decodedAs(4416, 44_100))).toBe(true);
    expect(await playsLite(decodedAs(4417, 44_100))).toBe(true);
  });

  it('fails one that keeps the encoder’s delay, pads the end, or cannot decode it', async () => {
    expect(await playsLite(decodedAs(PROBE_SAMPLES + 312, PROBE_RATE))).toBe(false);
    expect(await playsLite(decodedAs(5760, PROBE_RATE))).toBe(false);
    expect(await playsLite(async () => null)).toBe(false);
    expect(await playsLite(async () => { throw new Error('EncodingError'); })).toBe(false);
  });
});
