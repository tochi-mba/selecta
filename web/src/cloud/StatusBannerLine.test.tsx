import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { fetchStatusBanner, StatusBannerLine, useStatusBanner, type StatusBanner } from './StatusBannerLine';

const reply = (banner: unknown, status = 200) => vi.fn(async () => new Response(JSON.stringify({ banner }), { status, headers: { 'content-type': 'application/json' } }));

function Probe({ on, fetcher }: { on: boolean; fetcher: typeof fetch }) {
  return <StatusBannerLine banner={useStatusBanner(on, fetcher)} />;
}

const maintenance: StatusBanner = { id: 'b1', text: 'Maintenance at 22:00', level: 'maintenance', dismissable: true };

describe('cloud.status_banner', () => {
  it('reads the public endpoint and is null when nothing is live or the service fails', async () => {
    const live = reply(maintenance);
    expect(await fetchStatusBanner(live as unknown as typeof fetch)).toEqual(maintenance);
    expect((live.mock.calls[0] as unknown as [string])[0]).toBe('/api/status-banner');
    expect(await fetchStatusBanner(reply(null) as unknown as typeof fetch)).toBeNull();
    expect(await fetchStatusBanner(reply(maintenance, 404) as unknown as typeof fetch)).toBeNull();
    expect(await fetchStatusBanner((async () => { throw new Error('offline'); }) as unknown as typeof fetch)).toBeNull();
  });

  it('shows the banner as a status and puts a dismissable one away', async () => {
    render(<Probe on fetcher={reply(maintenance) as unknown as typeof fetch} />);
    const line = await screen.findByRole('status');
    expect(line.textContent).toContain('Planned maintenance: Maintenance at 22:00');
    await userEvent.click(screen.getByRole('button', { name: 'Dismiss' }));
    expect(screen.queryByRole('status')).toBeNull();
  });

  it('says a service problem as an alert, without a dismiss when staff did not allow one', async () => {
    render(<Probe on fetcher={reply({ ...maintenance, level: 'incident', dismissable: false, text: 'Uploads are slow' }) as unknown as typeof fetch} />);
    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toContain('Service problem: Uploads are slow');
    expect(screen.queryByRole('button')).toBeNull();
  });

  it('asks for nothing and draws nothing with the flag off', async () => {
    const fetcher = reply(maintenance);
    const { container } = render(<Probe on={false} fetcher={fetcher as unknown as typeof fetch} />);
    await waitFor(() => expect(container.textContent).toBe(''));
    expect(fetcher).not.toHaveBeenCalled();
  });
});
