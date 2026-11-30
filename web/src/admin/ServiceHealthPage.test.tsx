// The Service health page against a fake admin API: the headline names a firing rule, each
// number explains itself, a section that failed says so on its own, and the window is a choice.
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import AdminArea from './AdminArea';
import { duration, megabytes } from './serviceHealthTypes';

const PERMS = ['platform.dashboard.read', 'jobs.read', 'accounts.list'];
const MB = 1024 * 1024;
let paths: string[] = [];

const group = (name: string, p95: number) => ({
  group: name, requests: 120, errors_5xx: 2, over_5s: 3, over_20s: 1, p50_ms: 40, p95_ms: p95, p99_ms: p95 * 2, max_ms: 22_000, mean_ms: 300,
});

function health(window: string) {
  return {
    now: 1000, window,
    api: {
      measured: true, live_processes: 1,
      processes: [{ process_id: 'p1', host: 'srv-1', started_at: 900, last_seen_at: 990, stopped_at: null, alive: true, ended: null,
        memory_bytes: 470 * MB, peak_bytes: 500 * MB, limit_bytes: 512 * MB, limit_source: 'the default (512 MB)', checks_waiting: 4, checks_running: 3 }],
      memory: { now_bytes: 470 * MB, peak_bytes: 500 * MB, limit_bytes: 512 * MB, limit_source: 'the default (512 MB)' },
      restarts: { starts: 5, unclean: 4 },
      total: group('all', 5_600), groups: [group('uploads', 5_600), group('account', 900)],
      slow_routes: [{ route: 'GET /api/account', over_5s: 3, over_20s: 1 }],
    },
    uploads: { error: 'Couldn’t read the upload pipeline (OperationalError). The rest of the page is current.' },
    browsers: {
      unreachable: 40, offline: 2, accounts: 6, closed_while_unreachable: 1, median_ms: 3_000, longest_ms: 40_000, short_share: 0.9,
      lengths: [{ label: 'under 5 s', count: 30 }, { label: '5 to 30 s', count: 6 }, { label: '30 s to 2 min', count: 4 }, { label: '2 to 10 min', count: 0 }, { label: '10 min or more', count: 0 }],
      busiest_five_minutes: { count: 22, at: 950 },
      accounts_top: [{ workspace_id: 'w1', user_id: 'u1', email: 'dj@example.test', episodes: 12 }],
      can_open: true, capped: false,
    },
    rules: [
      { kind: 'service.memory_high', label: 'Memory: 85% of the instance’s limit', state: 'firing', value: '500 MB of 512 MB (98%) at most in 5 minutes', threshold: '85%', means: 'Close to being killed.', todo: 'Lower SELECTA_UPLOAD_CHECKS_AT_ONCE.' },
      { kind: 'service.latency_high', label: 'Requests: slower than 5 seconds for 5 minutes', state: 'ok', value: 'fine', threshold: '5 s', means: 'Slow.', todo: 'Look.' },
      { kind: 'service.restarts', label: 'Restarts', state: 'unknown', value: 'none', threshold: '3', means: 'Restarts.', todo: 'Look.' },
    ],
    alerts: [],
    settings: { restarts_per_hour: 3, unreachable_episodes: 20, memory_limit_env: 'SELECTA_MEMORY_LIMIT_MB' },
  };
}

function answer(path: string): [number, unknown] {
  if (path === '/api/admin/session') return [201, { id: 's1', expires_at: 4_000_000_000 }];
  if (path === '/api/admin/me') return [200, { user_id: 'me', roles: [{ role: 'owner', title: 'Owner', scope: 'platform:*' }], permissions: PERMS,
    session: { id: 's1', expires_at: Date.now() / 1000 + 3600 }, environment: 'development', changes_until: null, can_write: false,
    role_matrix: {}, actions: [], preferences: { welcome: { done: true } } }];
  if (path.startsWith('/api/admin/health')) return [200, health(new URL(path, 'https://x.test').searchParams.get('window') ?? 'hour')];
  if (path.startsWith('/api/admin/alerts')) return [200, { alerts: [] }];
  if (path === '/api/admin/actions') return [200, { actions: [] }];
  return [404, { detail: { code: 'not_found' } }];
}

beforeEach(() => {
  paths = [];
  window.history.pushState({}, '', '/admin/health');
  vi.stubGlobal('fetch', vi.fn(async (url: string) => {
    const path = url.replace(/^https?:\/\/[^/]+/, '');
    paths.push(path);
    const [code, body] = answer(path);
    return new Response(JSON.stringify(body), { status: code, headers: { 'Content-Type': 'application/json' } });
  }));
});
afterEach(() => vi.unstubAllGlobals());

describe('the Service health page', () => {
  it('leads with the firing rule and keeps working when one section fails', async () => {
    render(<AdminArea token={async () => 't'} onLeave={() => undefined} origin="" features={null} />);
    await screen.findByRole('region', { name: 'API' });
    expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('Service health');
    expect(document.querySelector('.admin-headline')).toHaveTextContent('Memory: 85% of the instance’s limit: 500 MB of 512 MB (98%)');
    expect(within(screen.getByRole('region', { name: 'Upload pipeline' })).getByRole('alert')).toHaveTextContent('Couldn’t read the upload pipeline');
    const browsers = within(screen.getByRole('region', { name: 'What members’ browsers saw' }));
    expect(browsers.getByRole('link', { name: 'dj@example.test' })).toBeInTheDocument();
    expect(screen.getByText('Firing')).toBeInTheDocument();
    expect(screen.getByText('Not measured yet')).toBeInTheDocument();
  });

  it('explains a number and what to do about it', async () => {
    render(<AdminArea token={async () => 't'} onLeave={() => undefined} origin="" features={null} />);
    await screen.findByRole('region', { name: 'API' });
    const button = screen.getByRole('button', { name: 'What is Memory now?' });
    await userEvent.click(button);
    const text = document.getElementById(button.getAttribute('aria-controls') ?? '')?.textContent ?? '';
    expect(text).toMatch(/What to do: .*SELECTA_UPLOAD_CHECKS_AT_ONCE/);
  });

  it('reads the day when the day is chosen, and the page hides with its flag off', async () => {
    const { unmount } = render(<AdminArea token={async () => 't'} onLeave={() => undefined} origin="" features={null} />);
    await screen.findByRole('region', { name: 'API' });
    await userEvent.click(screen.getByRole('button', { name: 'Last day' }));
    await vi.waitFor(() => expect(paths).toContain('/api/admin/health?window=day'));
    expect(window.location.search).toBe('?window=day');
    unmount();
    render(<AdminArea token={async () => 't'} onLeave={() => undefined} origin="" features={{ 'admin.service_health': false }} />);
    await screen.findByRole('navigation', { name: 'Console pages' });
    expect(screen.queryByRole('link', { name: 'Service health' })).not.toBeInTheDocument();
  });

  it('formats lengths and memory in plain words', () => {
    expect([duration(340), duration(4_560), duration(80_000), duration(null)]).toEqual(['340 ms', '4.6 s', '1 min 20 s', 'none']);
    expect(megabytes(512 * MB)).toBe('512 MB');
  });
});
