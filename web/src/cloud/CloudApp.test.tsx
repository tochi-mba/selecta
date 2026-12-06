import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cloudAccount } from '../test/cloudAccount';
import type { Account } from './api';

const SIGNED_IN = { id: 'user-1', email: 'listener@example.test', emailVerified: true };
const auth = vi.hoisted(() => {
  class LoginRequiredError extends Error {}
  return { user: null as unknown, signIn: vi.fn(), signOut: vi.fn(), LoginRequiredError, noTokenFor: 0 };
});
vi.mock('@workos-inc/authkit-react', () => ({
  LoginRequiredError: auth.LoginRequiredError,
  useAuth: () => ({
    isLoading: false,
    user: auth.user,
    // `noTokenFor` calls answer as AuthKit does mid-redirect: a user, but no token yet.
    getAccessToken: async () => {
      if (auth.noTokenFor > 0) { auth.noTokenFor -= 1; throw new auth.LoginRequiredError('No access token available'); }
      return 'token';
    },
    signIn: auth.signIn, signUp: vi.fn(), signOut: auth.signOut,
  }),
}));

const { CloudApp, pageFor } = await import('./CloudApp');
await import('./CloudSignedIn');
const { configureConnection } = await import('./connection');

let account: Account;
const requests: string[] = [];
/** What /api/events answers: null is a blocked stream, so the page polls. */
let events: string | null = null;
/** From which /api/account call on the session counts as revoked (Infinity: never). */
let revokedFromCall = Infinity;
let signOutEverywhere: Response | null = null;
let deleted: Response | null = null;

beforeEach(() => {
  // the connection store is one per tab: a test that left it unreachable must not leak
  configureConnection({ reset: true });
  account = cloudAccount();
  requests.length = 0;
  events = null;
  revokedFromCall = Infinity;
  signOutEverywhere = null;
  deleted = null;
  auth.user = SIGNED_IN;
  auth.signIn.mockReset();
  auth.signOut.mockReset();
  let accountCalls = 0;
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    requests.push(`${init?.method ?? 'GET'} ${url}`);
    const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } });
    if (url === '/api/account' && init?.method !== 'DELETE') {
      accountCalls += 1;
      if (accountCalls >= revokedFromCall) return json({ detail: { code: 'session_revoked', message: 'You were signed out. Sign in again.' } }, 401);
      return json(account);
    }
    if (url === '/api/account' && init?.method === 'DELETE') return deleted ? deleted.clone() : new Response(null, { status: 204 });
    if (url === '/api/account/sign-out-everywhere') return signOutEverywhere?.clone() ?? json({ revoked_before: 1, sessions_revoked: 2, devices_signed_out: 1, playback_stopped: true });
    if (url === '/api/events') {
      if (events === null) throw new TypeError('blocked');
      return new Response(events, { status: 200, headers: { 'content-type': 'text/event-stream' } });
    }
    if (url.startsWith('/api/uploads')) return json({ uploads: [] });
    if (url.startsWith('/api/assets?')) return json({ assets: [], next_cursor: null });
    if (url === '/api/account/lucy') return json({ enabled: true, phases: { chat: true, proposals: true, commit: true, memory: false, voice: false }, privacy: { share_lyrics: false, share_history: false }, tier: 'Lucy Basic', usage: { used: 0, limit: 40, fair_use: false, resets_at: null } });
    return new Response('{}', { status: 404 });
  }));
});

afterEach(() => { window.history.replaceState({}, '', '/'); });

describe('the Cloud app', () => {
  it('maps addresses to pages', () => {
    expect(pageFor('/account/billing')).toBe('billing');
    expect(pageFor('/account')).toBe('settings');
    expect(pageFor('/library')).toBe('library');
    expect(pageFor('/listen')).toBe('listen');
    expect(pageFor('/upload')).toBe('uploads');
    expect(pageFor('/')).toBe('home');
  });

  it('shows the over-quota banner everywhere and pauses uploads, not the library', async () => {
    account = { ...cloudAccount({ used: 12e9, limit: 10e9 }), experience: { local_first: false, hosted: true } };
    window.history.replaceState({}, '', '/upload');
    render(<CloudApp />);
    // a standing condition, said politely (role=status), not as an alert
    expect(await screen.findByText(/You’re 2.0 GB over Free’s 10.0 GB/)).toBeInTheDocument();
    expect(await screen.findByRole('button', { name: 'Start upload' })).toBeDisabled();
    await userEvent.click(screen.getByRole('button', { name: 'Manage storage' }));
    await waitFor(() => expect(window.location.pathname).toBe('/library'));
  });

  it('says it is polling when the event stream is blocked', async () => {
    window.history.replaceState({}, '', '/account');
    render(<CloudApp />);
    expect(await screen.findByText(/Live updates are paused on this network/)).toBeInTheDocument();
  });

  it('shows no error when AuthKit has a user but no token yet, as mid sign-in redirect', async () => {
    auth.noTokenFor = 1;
    render(<CloudApp />);
    await waitFor(() => expect(auth.noTokenFor).toBe(0));
    await new Promise((settle) => setTimeout(settle, 50));
    expect(screen.queryByText('No access token available')).not.toBeInTheDocument();
    expect(screen.queryByText(/Sign in again/i)).not.toBeInTheDocument();
  });

  it('confirms a return from Checkout from the server, not the address', async () => {
    window.history.replaceState({}, '', '/account/billing?checkout=success&session_id=cs_1');
    render(<CloudApp />);
    expect(await screen.findByText('Confirming your payment…')).toBeInTheDocument();
    expect(screen.queryByText(/You’re on/)).toBeNull();
    account = cloudAccount({ plan: 'premium', limit: 100e9 });
    await waitFor(() => expect(screen.getByText(/You’re on Premium/)).toBeInTheDocument(), { timeout: 5000 });
  });

  it('puts Download my data and Lucy’s own settings on the Account page', async () => {
    window.history.replaceState({}, '', '/account');
    render(<CloudApp />);
    expect(await screen.findByRole('button', { name: 'Download my data' })).toBeInTheDocument();
    expect(await screen.findByText('Lucy Basic')).toBeInTheDocument();
    expect(requests).toContain('GET /api/account/lucy');
  });

  it('closes up around a feature switched off for this account: no menu entry or upload page', async () => {
    account = { ...cloudAccount(), features: { 'cloud.uploads': false, 'cloud.stored_media': false } };
    window.history.replaceState({}, '', '/upload');
    render(<CloudApp />);
    const menu = await screen.findByRole('navigation', { name: 'Main' });
    expect(menu.querySelector('a[href="/upload"]')).toBeNull();
    expect(requests.filter((asked) => asked.includes('/api/uploads'))).toEqual([]);
  });

  it('reads its decisions again when the stream says the flags changed', async () => {
    events = 'event: selecta\ndata: {"topic":"flags.changed","payload":{"version":7}}\n\n';
    window.history.replaceState({}, '', '/account');
    render(<CloudApp />);
    const initialReads = () => requests.filter((r) => r === 'GET /api/account').length;
    await waitFor(() => expect(initialReads()).toBeGreaterThanOrEqual(1));
    account = { ...cloudAccount(), features: { 'cloud.uploads': false } };
    await waitFor(() => expect(initialReads()).toBeGreaterThanOrEqual(2), { timeout: 5000 });
  });

  it('a change of Music storage reaches the open page without a reload', async () => {
    // another device switched this account to On this device: the stream says so, the account is
    // read again, and the page that is open stops saying Cloud storage things
    events = 'event: selecta\ndata: {"topic":"workspace.storage_mode_changed","payload":{"mode":"device","revision":3}}\n\n';
    const base = { features: { 'cloud.local_first': true, 'cloud.uploads': true, 'cloud.stored_media': true, 'library.places': true } };
    const before = { ...cloudAccount(), ...base, experience: { local_first: true, hosted: true } };
    const after = { ...cloudAccount({ used: 0 }), ...base, experience: { local_first: true, hosted: false } };
    // the first read answers as it was, every later one as it is now
    let reads = 0;
    account = { toJSON: () => { reads += 1; return reads === 1 ? before : after; } } as unknown as Account;
    window.history.replaceState({}, '', '/library');
    const { container } = render(<CloudApp />);
    const menu = await screen.findByRole('navigation', { name: 'Main' });
    await waitFor(() => expect(reads).toBeGreaterThanOrEqual(2), { timeout: 5000 });
    await waitFor(() => expect(container.querySelector('.cloud-footer')).toHaveTextContent('Your music files stay on your devices; your account keeps their details.'), { timeout: 5000 });
    // the place that uploads is gone from the menu, and nothing was reloaded to get there
    expect(menu.querySelector('a[href="/upload"]')).toBeNull();
    expect(container.querySelector('.cloud-footer')).not.toHaveTextContent('cloud library');
  });

  it('never tells an account switched to On this device with songs still uploaded that its audio stays on this device (T-20261129-5d34)', async () => {
    const copyWords = await import('../copy');
    account = { ...cloudAccount(), features: { 'cloud.local_first': true, 'cloud.stored_media': true }, experience: { local_first: true, hosted: false } };
    render(<CloudApp />);
    await screen.findByRole('navigation', { name: 'Main' });
    // its uploaded songs are still kept in its cloud library: both places, not this device alone
    await waitFor(() => expect(copyWords.musicHome()).toBe('both'));
    expect(copyWords.words().startAudioStays).not.toBe('Your audio stays on this device.');
  });

  it('shows "You were signed out" when the event stream says the sign-in was revoked', async () => {
    events = 'event: selecta\ndata: {"topic":"session.revoked","payload":{}}\n\n';
    revokedFromCall = 2;
    render(<CloudApp />);
    expect(await screen.findByRole('heading', { name: 'You were signed out' }, { timeout: 5000 })).toBeInTheDocument();
    expect(screen.getByText(/password reset/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Sign in again' }));
    expect(auth.signOut).toHaveBeenCalledTimes(1);
  });

  it('starts a new sign-in when AuthKit no longer has the stale session to sign out', async () => {
    events = 'event: selecta\ndata: {"topic":"session.revoked","payload":{}}\n\n';
    revokedFromCall = 2;
    auth.signOut.mockRejectedValueOnce(new Error('no active session'));
    render(<CloudApp />);
    expect(await screen.findByRole('heading', { name: 'You were signed out' }, { timeout: 5000 })).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: 'Sign in again' }));

    await waitFor(() => expect(auth.signIn).toHaveBeenCalledWith({ state: { returnTo: '/' } }));
  });

  it('signs out here after signing out everywhere, and says so when some devices stay signed in', async () => {
    window.history.replaceState({}, '', '/account');
    const { unmount } = render(<CloudApp />);
    await userEvent.click(await screen.findByRole('button', { name: 'Sign out everywhere' }));
    await userEvent.click(within(await screen.findByRole('alertdialog')).getByRole('button', { name: 'Sign out everywhere' }));
    await waitFor(() => expect(auth.signOut).toHaveBeenCalledTimes(1));
    expect(requests).toContain('POST /api/account/sign-out-everywhere');
    unmount();

    auth.signOut.mockReset();
    window.history.replaceState({}, '', '/account');
    signOutEverywhere = new Response(JSON.stringify({ detail: { code: 'sign_out_incomplete', message: 'Signed out here, but some devices may stay signed in. Try again.' } }), { status: 502, headers: { 'content-type': 'application/json' } });
    render(<CloudApp />);
    await userEvent.click(await screen.findByRole('button', { name: 'Sign out everywhere' }));
    await userEvent.click(within(await screen.findByRole('alertdialog')).getByRole('button', { name: 'Sign out everywhere' }));
    // a keyed POST is tried again on a 5xx (cloud.idempotency), so the words come after the retries
    expect(await screen.findByText(/some devices may stay signed in/, {}, { timeout: 5000 })).toBeInTheDocument();
    expect(auth.signOut).not.toHaveBeenCalled();
  });

  it('says why AuthKit sent the person back unsigned-in, then cleans the address', async () => {
    auth.user = null;
    window.history.replaceState({}, '', '/library?error=access_denied&error_description=%3Cb%3Ehi%3C%2Fb%3E&state=x');
    render(<CloudApp />);
    expect(await screen.findByRole('alert')).toHaveTextContent('Sign-in was cancelled. Choose Sign in to try again.');
    expect(screen.queryByText('hi')).toBeNull();
    expect(`${window.location.pathname}${window.location.search}`).toBe('/library');
    expect(screen.getByRole('button', { name: 'Sign in' })).toBeInTheDocument();
  });

  it('shows no sign-in problem on a plain visit', async () => {
    auth.user = null;
    render(<CloudApp />);
    expect(await screen.findByRole('heading', { level: 1, name: /^Host\s*the\s*night,\s*not\s*the\s*laptop\.$/ })).toBeInTheDocument();
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('shows Rooms in the shell when on, as a teaser on Account when locked, or not at all', async () => {
    account = { ...cloudAccount({ plan: 'premium' }), features: { rooms: true } };
    const { unmount } = render(<CloudApp />);
    const nav = await screen.findByRole('navigation', { name: 'Main' });
    expect(nav.querySelector('a[href="/rooms"]')).not.toBeNull();
    unmount();

    window.history.replaceState({}, '', '/account');
    account = { ...cloudAccount(), features: { rooms: false }, feature_locks: { rooms: 'premium' } };
    const teaser = render(<CloudApp />);
    expect(await screen.findByText('Premium feature')).toBeInTheDocument();
    expect(screen.getByText(/Rooms are part of Premium/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Explore Premium' })).toBeInTheDocument();
    teaser.unmount();

    window.history.replaceState({}, '', '/account');
    account = { ...cloudAccount(), features: { rooms: false } };
    render(<CloudApp />);
    expect(await screen.findByRole('button', { name: 'Download my data' })).toBeInTheDocument();
    expect(screen.queryByText('Host a request room')).toBeNull();
  });

  it('asks before deleting the account on Account settings, in a dialog rather than window.confirm', async () => {
    const native = vi.spyOn(window, 'confirm');
    window.history.replaceState({}, '', '/account');
    render(<CloudApp />);
    await userEvent.click(await screen.findByRole('button', { name: 'Delete account' }));
    const dialog = await screen.findByRole('alertdialog', { name: 'Delete your SelectaDJ account?' });
    expect(native).not.toHaveBeenCalled();
    await userEvent.click(within(dialog).getByRole('button', { name: 'Keep my account' }));
    await waitFor(() => expect(screen.queryByRole('alertdialog')).toBeNull());
    expect(requests).not.toContain('DELETE /api/account');

    await userEvent.click(screen.getByRole('button', { name: 'Delete account' }));
    await userEvent.click(within(await screen.findByRole('alertdialog')).getByRole('button', { name: 'Delete my account' }));
    await waitFor(() => expect(auth.signOut).toHaveBeenCalledTimes(1));
    expect(requests).toContain('DELETE /api/account');
    native.mockRestore();
  });

  it('says why when the server refuses the deletion', { timeout: 15_000 }, async () => {
    window.history.replaceState({}, '', '/account');
    deleted = new Response(JSON.stringify({ detail: { message: 'Deleting is paused for a moment. Try again.' } }), { status: 503, headers: { 'content-type': 'application/json' } });
    render(<CloudApp />);
    await userEvent.click(await screen.findByRole('button', { name: 'Delete account' }));
    await userEvent.click(within(await screen.findByRole('alertdialog')).getByRole('button', { name: 'Delete my account' }));
    // a bare 503 is tried again a few times while the status check says the service answers
    // (resilientRequest.ts), so the refusal's words arrive after those tries
    expect(await screen.findByText(/Deleting is paused for a moment/, {}, { timeout: 10_000 })).toBeInTheDocument();
    expect(auth.signOut).not.toHaveBeenCalled();
  });
});
