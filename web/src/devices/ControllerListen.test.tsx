import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { ControllerListen } from './ControllerListen';

// T-20261130-911f: with the speaker line (devices.speaker_picker) the devices are listed once, in
// Play on; the page keeps only the suggestion

vi.mock('../shell/PageLink', () => ({ PageLink: ({ children }: { children: unknown }) => <a href="#">{children as string}</a> }));

const devices = [
  { device_id: 'phone', name: 'Phone', last_seen_at: 100, online: true, songs: 0, reported_at: null },
  { device_id: 'laptop', name: 'Laptop', last_seen_at: 100, online: true, songs: 40, reported_at: 90 },
  { device_id: 'desk', name: 'Desk', last_seen_at: 100, online: true, songs: 20, reported_at: 90 },
];
const props = { mixName: 'Friday', mixSongs: 3, devices, thisDeviceId: 'phone', now: 100, asking: null, onPlayOn: vi.fn() };

describe('ControllerListen beside Play on', () => {
  it('lists the devices itself without the speaker line', () => {
    render(<ControllerListen {...props} />);
    expect(screen.getByRole('region', { name: 'Your devices with music' })).toBeInTheDocument();
  });

  it('keeps only the suggestion when the speaker line opens Play on', () => {
    render(<ControllerListen {...props} speaker={<p>Nothing is playing</p>} />);
    expect(screen.getByTestId('play-on')).toHaveTextContent('Play on Laptop');
    expect(screen.queryByRole('region', { name: 'Your devices with music' })).toBeNull();
  });
});
