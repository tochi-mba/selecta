// The staff console's Must-have survey page against a fake admin API: the share against the bar,
// the counts, the plan filter, what members wrote (the very disappointed first), and who sees it.
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import AdminArea, { PAGES } from './AdminArea';
import { HELP, TOURS } from './help';
import { GROUPS, shareWords, type Summary, type SurveyTally } from './SurveyPage';

const summary = (very: number, somewhat: number, not: number, gone: number, label?: string): Summary => {
  const answered = very + somewhat + not + gone;
  const still = very + somewhat + not;
  const share = still ? very / still : null;
  return {
    answered, still_using: still, counts: { very_disappointed: very, somewhat_disappointed: somewhat, not_disappointed: not, no_longer_use: gone },
    share_very: share, share_very_of_all: answered ? very / answered : null, meets_bar: share !== null && share >= 0.4, enough_answers: answered >= 40, label,
  };
};
const TALLY: SurveyTally = {
  survey: 'must_have', as_of: Date.now() / 1000 - 30, bar: 0.4, min_sample: 40,
  feelings: ['very_disappointed', 'somewhat_disappointed', 'not_disappointed', 'no_longer_use'],
  all: summary(4, 4, 1, 1), plans: { free: summary(1, 3, 1, 1, 'Free'), premium: summary(3, 1, 0, 0, 'Premium') },
  not_now: { once: 2, closed: 1 }, asked_after: { blends: 8, days: 3, span_days: 7 }, kept_days: 730,
};
const OWNER = ['platform.dashboard.read', 'accounts.list', 'accounts.read_metadata'];

type Call = { method: string; path: string };
let calls: Call[] = [];
let permissions = OWNER;
let tally: SurveyTally = TALLY;

function wrote(query: URLSearchParams): [number, unknown] {
  const feeling = query.get('feeling')!;
  const plan = query.get('plan');
  const offset = Number(query.get('offset') ?? 0);
  if (feeling === 'very_disappointed') {
    const all = plan === 'premium'
      ? [{ answered_at: 500, plan: 'premium', who_benefits: 'Wedding hosts', main_benefit: null, improve: null }]
      : [
        { answered_at: 900, plan: 'free', who_benefits: null, main_benefit: 'No dead air between songs', improve: 'A sleep timer' },
        { answered_at: 500, plan: 'premium', who_benefits: 'Wedding hosts', main_benefit: null, improve: null },
        { answered_at: 100, plan: 'free', who_benefits: null, main_benefit: 'My old files feel new', improve: null },
      ];
    const page = plan === 'premium' ? all : all.slice(offset, offset + 2);
    const shown = offset + page.length;
    return [200, { page: { feeling, plan, total: all.length, answers: page, next_offset: shown < all.length ? shown : null } }];
  }
  if (feeling === 'somewhat_disappointed') {
    return [200, { page: { feeling, plan, total: 1, answers: [{ answered_at: 300, plan: 'free', who_benefits: null, main_benefit: null, improve: 'Cheaper for one party a year' }], next_offset: null } }];
  }
  return [200, { page: { feeling, plan, total: 0, answers: [], next_offset: null } }];
}

function answer(method: string, path: string): [number, unknown] {
  const [route, search = ''] = path.split('?');
  if (route === '/api/admin/session') return [201, { id: 'session-1', expires_at: 4_000_000_000 }];
  if (route.startsWith('/api/admin/me/preferences/')) return [200, {}];
  if (route === '/api/admin/me') return [200, { user_id: 'me', email: 'me@example.test', roles: [{ role: 'owner', title: 'Owner', scope: 'platform:*' }], permissions,
    session: { id: 'session-1', expires_at: Date.now() / 1000 + 3600 }, environment: 'staging', changes_until: null, can_write: true, actions: [], preferences: { welcome: { done: true } } }];
  if (route.startsWith('/api/admin/alerts')) return [200, { alerts: [] }];
  if (route === '/api/admin/actions') return [200, { actions: [] }];
  if (route === '/api/admin/survey/must-have') return [200, { tally }];
  if (route === '/api/admin/survey/must-have/answers') return wrote(new URLSearchParams(search));
  return [404, { detail: { code: 'not_found' } }];
}

beforeEach(() => {
  calls = [];
  permissions = OWNER;
  tally = TALLY;
  window.history.pushState({}, '', '/admin/survey');
  vi.stubGlobal('fetch', vi.fn(async (url: string, init: RequestInit = {}) => {
    const path = url.replace(/^https?:\/\/[^/]+/, '');
    const method = init.method ?? 'GET';
    calls.push({ method, path });
    const [status, body] = answer(method, path);
    return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
  }));
});
afterEach(() => vi.unstubAllGlobals());

const token = async () => 'staff-token';
async function enter(features: Record<string, boolean> | null = null) {
  render(<AdminArea token={token} onLeave={() => undefined} origin="" email="me@example.test" features={features} />);
  return within(await screen.findByRole('navigation', { name: 'Console pages' }));
}
const words = (feeling: string) => calls.filter((call) => call.path.includes('/answers?') && call.path.includes(`feeling=${feeling}`));

describe('the share against the bar, in one sentence', () => {
  it('says when there is nothing to say yet', () => {
    expect(shareWords(summary(0, 0, 0, 0), 0.4, 40)).toEqual({ level: 'partial', text: 'No answers yet.' });
    expect(shareWords(summary(0, 0, 0, 2), 0.4, 40).text).toBe('2 members answered, and none of them still uses SelectaDJ.');
  });

  it('is only green when the bar is met with enough answers to trust it', () => {
    const thin = shareWords(summary(4, 4, 1, 1), 0.4, 40);
    expect(thin.level).toBe('partial');
    expect(thin.text).toBe('44% would be very disappointed without SelectaDJ (4 of the 9 who still use it). That meets the 40% bar. With fewer than 40 answers, read this as a direction, not a result.');
    expect(shareWords(summary(20, 20, 5, 3), 0.4, 40)).toEqual({ level: 'ok', text: '44% would be very disappointed without SelectaDJ (20 of the 45 who still use it). That meets the 40% bar.' });
    expect(shareWords(summary(10, 30, 5, 0), 0.4, 40)).toEqual({ level: 'partial', text: '22% would be very disappointed without SelectaDJ (10 of the 45 who still use it). The bar is 40%.' });
  });
});

describe('the Must-have survey page', () => {
  it('is a console page with help and a tour, shown with the overview permission and its flag', async () => {
    const page = PAGES.find((one) => one.id === 'survey')!;
    expect(page).toMatchObject({ label: 'Must-have survey', needs: 'platform.dashboard.read', flag: 'admin.must_have_survey' });
    expect(HELP.survey.purpose).toContain('40%');
    expect(TOURS.survey.map((step) => step.target)).toEqual(['survey-share', 'survey-plan', 'survey-counts', 'survey-words']);
    const nav = await enter();
    expect(nav.getByRole('link', { name: 'Must-have survey' })).toHaveAttribute('aria-current', 'page');
    expect(await screen.findByRole('heading', { level: 1, name: 'Must-have survey' })).toBeInTheDocument();
    await screen.findByText(/44% would be very disappointed/);
    for (const step of TOURS.survey) expect(document.querySelector(`[data-tour="${step.target}"]`), step.target).not.toBeNull();
  });

  it('is gone from the console when its flag is off, and asks the server nothing', async () => {
    const nav = await enter({ 'admin.must_have_survey': false });
    expect(nav.queryByRole('link', { name: 'Must-have survey' })).toBeNull();
    expect(calls.some((call) => call.path.includes('/admin/survey/'))).toBe(false);
  });

  it('leads with the share, then the count for every answer and who said Not now', async () => {
    await enter();
    expect(await screen.findByText(/44% would be very disappointed without SelectaDJ \(4 of the 9 who still use it\)\. That meets the 40% bar\./)).toBeInTheDocument();
    expect(screen.getByText(/With fewer than 40 answers, read this as a direction/)).toBeInTheDocument();
    const table = screen.getByRole('region', { name: 'Answers to the first question' });
    const rows = within(table).getAllByRole('row').slice(1).map((row) => within(row).getAllByRole('cell').map((cell) => cell.textContent));
    expect(rows).toEqual([['Very disappointed', '4', '40%'], ['Somewhat disappointed', '4', '40%'], ['Not disappointed', '1', '10%'], ['I no longer use it', '1', '10%']]);
    expect(screen.getByText(/2 members said Not now and may be asked once more; 1 member said it twice and will not be asked again\./)).toBeInTheDocument();
    expect(screen.getByText(/after at least 8 transitions were made for them, on at least 3 days, the first and last at least 7 days apart/)).toBeInTheDocument();
    expect(screen.getByText(/kept for 2 years, or until the account is deleted/)).toBeInTheDocument();
  });

  it('shows what the very disappointed wrote first, open, a page at a time, without naming anyone', async () => {
    await enter();
    const section = within(await screen.findByRole('region', { name: 'What members wrote' }));
    expect(section.getAllByRole('heading', { level: 3 }).map((heading) => heading.textContent?.replace(/\s*\d+$/, '').trim())).toEqual(GROUPS.map((group) => group.label));
    expect(await section.findByText('No dead air between songs')).toBeInTheDocument();
    expect(section.getByText('A sleep timer')).toBeInTheDocument();
    expect(section.getByText('Wedding hosts')).toBeInTheDocument();
    expect(section.queryByText('My old files feel new')).toBeNull();
    expect(section.getByText('Showing 2 of 3.')).toBeInTheDocument();
    await userEvent.click(section.getByRole('button', { name: 'Show more' }));
    expect(await section.findByText('My old files feel new')).toBeInTheDocument();
    expect(section.getByText('Showing 3 of 3.')).toBeInTheDocument();
    expect(section.queryByRole('button', { name: 'Show more' })).toBeNull();
    // what holds the somewhat disappointed back is open too
    expect(await section.findByText('Cheaper for one party a year')).toBeInTheDocument();
    // the words, the plan and the day: never an email, a user or a workspace
    expect(screen.getByRole('region', { name: 'What members wrote' }).textContent).not.toMatch(/@|example\.test|user|workspace/i);
  });

  it('loads the other two groups only when they are opened', async () => {
    await enter();
    const section = within(await screen.findByRole('region', { name: 'What members wrote' }));
    await section.findByText('No dead air between songs');
    expect(words('not_disappointed')).toEqual([]);
    expect(words('no_longer_use')).toEqual([]);
    const closed = section.getAllByRole('button', { name: 'Show what they wrote' });
    expect(closed).toHaveLength(2);
    expect(closed[0]).toHaveAttribute('aria-expanded', 'false');
    await userEvent.click(closed[0]);
    await waitFor(() => expect(words('not_disappointed')).toHaveLength(1));
    expect(await section.findByText('Nothing written yet.')).toBeInTheDocument();
  });

  it('filters by the plan members were on, keeps the choice in the address, and asks for that plan’s words', async () => {
    await enter();
    await screen.findByText(/44% would be very disappointed/);
    await userEvent.selectOptions(screen.getByRole('combobox', { name: 'Plan when they answered' }), 'Premium');
    expect(await screen.findByText(/75% would be very disappointed without SelectaDJ \(3 of the 4 who still use it\)/)).toBeInTheDocument();
    expect(window.location.search).toBe('?plan=premium');
    const section = within(screen.getByRole('region', { name: 'What members wrote' }));
    expect(await section.findByText('Wedding hosts')).toBeInTheDocument();
    await waitFor(() => expect(section.queryByText('No dead air between songs')).toBeNull());
    expect(calls.some((call) => call.path.includes('feeling=very_disappointed') && call.path.includes('plan=premium'))).toBe(true);
    await userEvent.selectOptions(screen.getByRole('combobox', { name: 'Plan when they answered' }), 'All plans');
    expect(window.location.search).toBe('');
  });

  it('opens on the plan in the address', async () => {
    window.history.pushState({}, '', '/admin/survey?plan=free');
    await enter();
    expect(await screen.findByText(/20% would be very disappointed without SelectaDJ \(1 of the 5 who still use it\)\. The bar is 40%\./)).toBeInTheDocument();
    expect(screen.getByRole('combobox', { name: 'Plan when they answered' })).toHaveValue('free');
  });

  it('shows every plan when the address names one nobody answered on', async () => {
    window.history.pushState({}, '', '/admin/survey?plan=standard');
    await enter();
    expect(await screen.findByText(/44% would be very disappointed/)).toBeInTheDocument();
    expect(screen.getByRole('combobox', { name: 'Plan when they answered' })).toHaveValue('');
    await waitFor(() => expect(words('very_disappointed')).toHaveLength(1));
    expect(words('very_disappointed')[0].path).not.toContain('plan=');
  });

  it('shows a role that cannot open customer records the counts and never asks for the words', async () => {
    permissions = ['platform.dashboard.read'];
    await enter();
    expect(await screen.findByText(/44% would be very disappointed/)).toBeInTheDocument();
    const section = within(screen.getByRole('region', { name: 'What members wrote' }));
    expect(section.getByText('Your role shows the counts.')).toBeInTheDocument();
    expect(section.getByText(/each read of it is in the audit log/)).toBeInTheDocument();
    expect(calls.some((call) => call.path.includes('/answers'))).toBe(false);
  });

  it('says so before anyone has answered', async () => {
    tally = { ...TALLY, all: summary(0, 0, 0, 0), plans: {}, not_now: { once: 0, closed: 0 } };
    await enter();
    expect(await screen.findByText(/^No answers yet\./)).toBeInTheDocument();
    expect(screen.getAllByText('No share yet')).toHaveLength(2);
    expect(screen.getByText(/0 members said Not now/)).toBeInTheDocument();
  });

  it('says when the tally cannot be read, and offers to try again', async () => {
    vi.stubGlobal('fetch', vi.fn(async (url: string, init: RequestInit = {}) => {
      const path = url.replace(/^https?:\/\/[^/]+/, '');
      if (path.startsWith('/api/admin/survey/')) return new Response(JSON.stringify({ detail: { code: 'forbidden' } }), { status: 403, headers: { 'Content-Type': 'application/json' } });
      const [status, body] = answer(init.method ?? 'GET', path);
      return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
    }));
    await enter();
    expect(await screen.findByRole('alert')).toHaveTextContent('Your role does not allow this.');
    expect(screen.getByRole('button', { name: 'Try again' })).toBeInTheDocument();
  });
});
