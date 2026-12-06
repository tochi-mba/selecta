import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { PairingCodeEntry } from './forms/PairingCodeEntry';
import PairStart, { pairTarget, type PairPlace } from './PairStart';
import { PAIR_COPY } from './copy/onboarding';
import { pairLink } from '../kiosk/copy';
import type { Api } from '../cloud/api';

// T-20261129-50ea: /pair?code= finds the venue and fills the code in; an expired code is said plainly.

const place = (org: string, venue: string): PairPlace => ({ org: { id: org, name: `Org ${org}` } as PairPlace['org'], venue: { id: venue, name: `Venue ${venue}`, status: 'active' } as PairPlace['venue'] });
const api = (() => Promise.resolve({})) as unknown as Api;
afterEach(() => window.history.replaceState({}, '', '/'));

describe('the pairing address', () => {
  it('the player QR carries its code to /pair', () => {
    expect(pairLink('https://app.selectadj.app', 'AB12CD')).toBe('https://app.selectadj.app/pair?code=AB12CD');
  });

  it('opens the one venue with the code', async () => {
    window.history.replaceState({}, '', '/pair?code=ab-12cd');
    const onOpen = vi.fn();
    render(<PairStart api={api} onOpen={onOpen} places={async () => [place('o1', 'v1')]} />);
    await act(async () => undefined);
    expect(onOpen).toHaveBeenCalledWith('/b/o1/v/v1?code=AB12CD');
  });

  it('asks which venue when there are several', async () => {
    window.history.replaceState({}, '', '/pair?code=AB12CD');
    const onOpen = vi.fn();
    render(<PairStart api={api} onOpen={onOpen} places={async () => [place('o1', 'v1'), place('o2', 'v2')]} />);
    fireEvent.click(await screen.findByRole('link', { name: 'Venue v2, Org o2' }));
    expect(onOpen).toHaveBeenCalledWith('/b/o2/v/v2?code=AB12CD');
    expect(pairTarget(place('o1', 'v1'), 'short')).toBe('/b/o1/v/v1');
  });

  it('says so when there is no venue to pair at', async () => {
    render(<PairStart api={api} onOpen={vi.fn()} places={async () => []} />);
    expect(await screen.findByText(/None of your organisations has a venue/)).toBeInTheDocument();
  });
});

describe('pairing with the code from the link', () => {
  it('fills the code in, and says plainly when it has run out', async () => {
    const onPair = vi.fn(async () => { throw Object.assign(new Error('gone'), { code: 'no_such_pairing' }); });
    render(<PairingCodeEntry zones={[{ id: 'z1', name: 'Bar' } as never]} onPair={onPair} initialCode="ab12cd" />);
    expect(screen.getByText(PAIR_COPY.fromPlayer)).toBeInTheDocument();
    expect(screen.getByDisplayValue('AB12CD')).toBeInTheDocument();
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Pair player' })); });
    expect(await screen.findByText(PAIR_COPY.expired)).toBeInTheDocument();
  });
});
