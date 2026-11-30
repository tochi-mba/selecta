import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { setLivePrices } from './livePrices';
import { PLAN_PRICES, perDayWords, PRICES_INCLUDE_VAT } from './prices';
import { Welcome } from './Welcome';
import { LANDING_FLAGS, setLandingFlags, type LandingFlag } from './welcome/landingFlags';
import { EVERY_PLAN, PROMISES, YOURS_KEEPS, YOURS_TITLE } from './welcome/sections';

// The v3 plans strip and its extras (cloud.welcome_plans_dual and the two after it) need billing
// flags this build ships off, so the page here is the one a default build shows: the v2 strip.
// welcome/plansDual.test.tsx covers the v3 strip.
const SOLD: LandingFlag[] = ['cloud.welcome_plans_dual', 'cloud.welcome_storage_addons', 'cloud.welcome_party_pass'];
const ALL = Object.fromEntries(LANDING_FLAGS.map((id) => [id, !SOLD.includes(id)])) as Record<LandingFlag, boolean>;
const open = (flags: Partial<Record<LandingFlag, boolean>> | null, handlers: { onSignIn?: () => unknown; onSignUp?: () => unknown } = {}) => {
  setLandingFlags(flags);
  return render(<Welcome problem={null} onSignIn={handlers.onSignIn ?? (() => undefined)} onSignUp={handlers.onSignUp ?? (() => undefined)} />);
};
const page = (container: HTMLElement) => container.querySelector('main.welcome')!;

/** The page as it was before any landing flag existed: its parts, in order, and its words. */
function expectEarlierPage(container: HTMLElement) {
  expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('Your music, mixed seamlessly.');
  expect(screen.getByText('SelectaDJ plans and plays seamless DJ mixes from the music on your own devices. Guests can request songs from a room by QR code.')).toBeInTheDocument();
  expect(Array.from(page(container).children, (child) => child.className)).toEqual(['welcome-top', 'welcome-hero', 'welcome-benefits', 'welcome-steps', 'gate-foot']);
  expect(screen.getAllByRole('heading', { level: 2 }).map((heading) => heading.textContent)).toEqual(['Your own music', 'Seamless from start to finish', 'Requests from the room', 'From a folder of songs to a full set']);
  expect(container.querySelector('input[type="file"]')).toBeNull();
  expect(container.textContent).not.toMatch(/£|month|Never play|No platform/);
}

describe('the landing page for a signed-out visitor', () => {
  afterEach(() => {
    setLandingFlags(null);
    setLivePrices(null);
    vi.unstubAllGlobals();
  });

  it('is the earlier page until the service has said which landing features are on', () => {
    // the answer never arrives in this test: nothing new may be drawn on a guess
    vi.stubGlobal('fetch', vi.fn(() => new Promise<Response>(() => undefined)));
    const { container } = open(null);
    expectEarlierPage(container);
    expect(screen.getByRole('button', { name: 'Sign in' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Create account' })).toBeInTheDocument();
  });

  it('is the earlier page with every landing flag off', () => {
    const { container } = open(Object.fromEntries(LANDING_FLAGS.map((id) => [id, false])));
    expectEarlierPage(container);
  });

  it('asks the service, and draws what it says is on', async () => {
    const answer = { ...ALL, 'cloud.welcome_prices': false };
    const fetched = vi.fn(async (_url: string) => ({ ok: true, json: async () => ({ mode: 'cloud', flags: answer }) }) as Response);
    vi.stubGlobal('fetch', fetched);
    const { container } = open(null);
    await waitFor(() => expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('Host the night, not the laptop.'));
    expect(fetched).toHaveBeenCalledTimes(1);
    expect(String(fetched.mock.calls[0][0])).toMatch(/\/api\/status$/);
    expect(container.querySelector('.welcome-try')).not.toBeNull();
    expect(container.querySelector('.welcome-plans')).toBeNull();
  });

  it('leads with the two jobs, keeps both ways in, and puts hearing a blend straight after the hero', () => {
    const onSignIn = vi.fn();
    const onSignUp = vi.fn();
    const { container } = open(ALL, { onSignIn, onSignUp });
    expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('Host the night, not the laptop.');
    expect(screen.getByText(/SelectaDJ is an auto DJ for the music files you own\./)).toHaveTextContent('On a quiet night, it makes the music you already own feel new.');
    const cards = within(screen.getByRole('list', { name: 'What SelectaDJ does' })).getAllByRole('heading', { level: 2 }).map((heading) => heading.textContent);
    expect(cards).toEqual(['Host the night without babysitting the laptop', 'Make your own music feel new', 'Your own music']);
    // Rooms are Premium's, and the host card says so
    expect(screen.getByText(/With Premium, guests ask for songs from their own phones and you stay in charge\./)).toBeInTheDocument();
    expect(Array.from(page(container).children, (child) => child.className)).toEqual([
      'welcome-top', 'welcome-hero', 'welcome-try', 'welcome-lucy', 'welcome-benefits', 'welcome-steps', 'welcome-promises', 'welcome-yours', 'welcome-plans', 'gate-foot',
    ]);
    fireEvent.click(screen.getByRole('button', { name: 'Sign in' }));
    fireEvent.click(screen.getByRole('button', { name: 'Create account' }));
    return waitFor(() => { expect(onSignIn).toHaveBeenCalledTimes(1); expect(onSignUp).toHaveBeenCalledTimes(1); });
  });

  it('has one page heading and a real heading for every section, in order', () => {
    open(ALL);
    expect(screen.getAllByRole('heading', { level: 1 })).toHaveLength(1);
    const sections = screen.getAllByRole('heading', { level: 2 }).map((heading) => heading.textContent);
    expect(sections).toEqual([
      'Blend two of your songs',
      'Meet Lucy',
      'Host the night without babysitting the laptop', 'Make your own music feel new', 'Your own music',
      'From a folder of songs to a full set',
      'Three things SelectaDJ will not do',
      YOURS_TITLE,
      'Plans',
    ]);
    // every landmark section is named by its heading
    for (const region of screen.getAllByRole('region')) expect(region).toHaveAccessibleName();
  });

  it('shows the plans from the one price list: monthly, the yearly total beside it, per day beside it, and what each is for', () => {
    open(ALL);
    const plans = within(screen.getByRole('region', { name: 'Plans' }));
    const cards = plans.getAllByRole('listitem');
    expect(cards.map((card) => within(card).getByRole('heading', { level: 3 }).textContent)).toEqual(['Free', 'Standard', 'Premium']);
    expect(cards[0]).toHaveTextContent('£0');
    expect(cards[0]).toHaveTextContent('The full auto DJ on your own music.');
    expect(cards[0]).not.toHaveTextContent(/a day|year/);
    for (const [card, id, job] of [[cards[1], 'standard', 'Your own DJ, planning with you.'], [cards[2], 'premium', 'Host the night: guests request, you stay in charge.']] as const) {
      const price = PLAN_PRICES[id];
      // the monthly price is the figure; the per-day one sits beside it, never in its place
      expect(within(card).getByText(price.month).tagName).toBe('B');
      expect(within(card).getByText(perDayWords(price)!).tagName).toBe('SMALL');
      expect(card).toHaveTextContent(`or ${price.year}`);
      expect(card).toHaveTextContent(job);
    }
    expect(cards[1]).toHaveTextContent('£6.99 / month');
    expect(cards[1]).toHaveTextContent('about 23p a day');
    expect(cards[1]).toHaveTextContent('or £59 / year');
    expect(cards[2]).toHaveTextContent('£12.99 / month');
    expect(cards[2]).toHaveTextContent('about 43p a day');
    expect(cards[2]).toHaveTextContent('or £109 / year');
    expect(plans.getByText(EVERY_PLAN)).toBeInTheDocument();
    expect(EVERY_PLAN).toBe('Every plan, Free included, gets the transitions.');
  });

  it('says whose the files are and what SelectaDJ keeps, in the words the Library already uses', () => {
    open(ALL);
    const yours = within(screen.getByRole('region', { name: YOURS_TITLE }));
    expect(YOURS_TITLE).toBe('Your files. No platform can switch them off.');
    expect(yours.getByText(YOURS_KEEPS)).toBeInTheDocument();
    // the same promise the Library and the glossary make (cloud/DeviceMusicEmpty.tsx, copy.ts): details
    // and measurements and a fingerprint are kept, the audio never
    expect(YOURS_KEEPS).toContain('each song’s details and measurements, such as title, artist, length, tempo and key, and a fingerprint, never the audio');
    expect(YOURS_KEEPS).not.toMatch(/keeps (only )?each song’s title, artist and a fingerprint/);
  });

  // billing.live_prices: the strip shows what Stripe has now, which is what Checkout charges
  const LIVE = { source: 'stripe', currency: 'gbp', prices_include_vat: true, plans: [{ id: 'free', month: 0, year: 0 }, { id: 'standard', month: 799, year: 6900 }, { id: 'premium', month: 1499, year: 12900 }] };
  const service = (prices: unknown, ok = true) => vi.fn(async (url: string) => (String(url).endsWith('/api/billing/prices')
    ? { ok, json: async () => prices }
    : { ok: true, json: async () => ({ mode: 'cloud', flags: ALL }) }) as Response);
  const asked = (fetched: ReturnType<typeof service>, path: string) => fetched.mock.calls.filter((call) => String(call[0]).endsWith(path)).length;

  it('shows the prices Stripe has now on the plans strip, and the per-day figure worked out from them', async () => {
    const fetched = service(LIVE);
    vi.stubGlobal('fetch', fetched);
    open(ALL);
    const plans = within(screen.getByRole('region', { name: 'Plans' }));
    // the built-in prices are drawn at once; nothing waits on the request
    expect(plans.getAllByRole('listitem')[1]).toHaveTextContent('£6.99 / month');
    await waitFor(() => expect(plans.getAllByRole('listitem')[1]).toHaveTextContent('£7.99 / month'));
    const cards = plans.getAllByRole('listitem');
    expect(cards[0]).toHaveTextContent('£0');
    expect(cards[1]).toHaveTextContent('about 26p a day');
    expect(cards[1]).toHaveTextContent('or £69 / year');
    expect(cards[2]).toHaveTextContent('£14.99 / month');
    expect(cards[2]).toHaveTextContent('about 49p a day');
    expect(cards[2]).toHaveTextContent('or £129 / year');
    expect(plans.getByTestId('prices-include-vat')).toHaveTextContent(PRICES_INCLUDE_VAT);
    expect(asked(fetched, '/api/billing/prices')).toBe(1);
  });

  it.each([
    ['Stripe’s prices do not all say tax is included', { ...LIVE, prices_include_vat: false }, '£7.99 / month'],
    ['the service is showing its built-in prices', { ...LIVE, source: 'catalogue' }, '£6.99 / month'],
    ['the service cannot answer', {}, '£6.99 / month'],
  ])('says nothing about VAT when %s', async (_name, prices, standard) => {
    const fetched = service(prices, Object.keys(prices as object).length > 0);
    vi.stubGlobal('fetch', fetched);
    open(ALL);
    await waitFor(() => expect(asked(fetched, '/api/billing/prices')).toBe(1));
    const plans = within(screen.getByRole('region', { name: 'Plans' }));
    await waitFor(() => expect(plans.getAllByRole('listitem')[1]).toHaveTextContent(standard));
    expect(plans.queryByTestId('prices-include-vat')).toBeNull();
    expect(screen.getByRole('region', { name: 'Plans' }).textContent).not.toMatch(/VAT/i);
  });

  it('with billing.live_prices off the strip shows the built-in prices and asks the service nothing', async () => {
    const fetched = service(LIVE);
    vi.stubGlobal('fetch', fetched);
    open({ ...ALL, 'billing.live_prices': false });
    await Promise.resolve();
    const plans = within(screen.getByRole('region', { name: 'Plans' }));
    expect(plans.getAllByRole('listitem')[1]).toHaveTextContent('£6.99 / month');
    expect(plans.getAllByRole('listitem')[2]).toHaveTextContent('or £109 / year');
    expect(plans.queryByTestId('prices-include-vat')).toBeNull();
    expect(asked(fetched, '/api/billing/prices')).toBe(0);
  });

  it('promises only the three faults the code rules out', () => {
    open(ALL);
    const promises = within(screen.getByRole('region', { name: 'Three things SelectaDJ will not do' }));
    expect(promises.getAllByRole('heading', { level: 3 }).map((heading) => heading.textContent)).toEqual(PROMISES.map((promise) => promise.fault));
    // T-20261130-c85f: the key-moved blend moves a song's pitch on purpose, so the promise is the
    // pitch sliding with the tempo, and it says when a song is moved
    expect(PROMISES.map((promise) => promise.fault)).toEqual(['Play the same song twice', 'Play a song you ruled out', 'Let a song’s pitch slide with its tempo']);
    expect(PROMISES[2].rule).toMatch(/only moved higher or lower when you said two songs fit once one is moved, and only for that transition\.$/);
    for (const promise of PROMISES) expect(promises.getByText(promise.rule)).toBeInTheDocument();
    // T-20261126-fd85: endings, first verses, keys and vocals were checked and are not guaranteed
    const said = PROMISES.map((promise) => `${promise.fault} ${promise.rule}`).join(' ');
    expect(said).not.toMatch(/ending|verse|vocal|\bkeys?\b|clash/i);
  });

  it('makes no claim it cannot keep, and uses no pressure', () => {
    const { container } = open(ALL);
    const text = container.textContent ?? '';
    // T-20261124-8c73: VAT is only said when Stripe reports every price as tax inclusive, and
    // nothing has been read from Stripe here
    expect(text).not.toMatch(/VAT/i);
    expect(text).not.toMatch(/coming soon|not yet|limited time|ends in|\bwas £|% off|hurry/i);
    expect(text).not.toContain('—');
    expect(text).not.toMatch(/\bturns?\b|tokens?|Claude|GPT/);
    // sound is never started by the page: there is no audio element and nothing set to autoplay
    expect(container.querySelector('audio, video, [autoplay]')).toBeNull();
  });

  it.each(LANDING_FLAGS.map((id) => [id]))('with %s off its part is gone and the rest of the page stays', (off) => {
    const { container } = open({ ...ALL, [off]: false });
    const parts: Record<LandingFlag, string | null> = {
      'cloud.welcome_jobs': null,
      'cloud.try_blend': 'welcome-try',
      'cloud.welcome_prices': 'welcome-plans',
      'cloud.welcome_durability': 'welcome-yours',
      'cloud.welcome_promises': 'welcome-promises',
      // the dots sit inside the hero: off, the hero stays and only they go
      'cloud.welcome_stage': null,
      'cloud.welcome_lucy': 'welcome-lucy',
      // the v3 strip takes the plans strip's place, and its extras sit inside it
      'cloud.welcome_plans_dual': null,
      'cloud.welcome_storage_addons': null,
      'cloud.welcome_party_pass': null,
      // off, the plans strip shows the built-in prices, so no part of the page goes
      'billing.live_prices': null,
    };
    const expected = ['welcome-top', 'welcome-hero', 'welcome-try', 'welcome-lucy', 'welcome-benefits', 'welcome-steps', 'welcome-promises', 'welcome-yours', 'welcome-plans', 'gate-foot'].filter((name) => name !== parts[off]);
    expect(Array.from(page(container).children, (child) => child.className)).toEqual(expected);
    expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent(off === 'cloud.welcome_jobs' ? 'Your music, mixed seamlessly.' : 'Host the night, not the laptop.');
    // no empty container or heading is left behind
    for (const heading of screen.getAllByRole('heading')) expect(heading.textContent?.trim()).not.toBe('');
    for (const section of container.querySelectorAll('main.welcome > section, main.welcome > ul')) expect(section.children.length).toBeGreaterThan(0);
  });

  it('still says a sign-in problem under the headline', () => {
    setLandingFlags(ALL);
    render(<Welcome problem="Sign-in did not finish. Try again." onSignIn={() => undefined} onSignUp={() => undefined} />);
    expect(screen.getByRole('alert')).toHaveTextContent('Sign-in did not finish. Try again.');
  });
});
