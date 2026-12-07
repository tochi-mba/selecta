import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { setAccountFeatures } from '../../flags';
import { CloudError, type Account, type Api } from '../api';
import type { UploadSession } from '../uploadParts';
import { UploadsPanel } from '../Uploads';
import { PageUploadChip } from './PageUploadChip';
import { COPY_TUNING, memoryCopies } from './uploadCopies';
import { addFiles, endUploadRuns } from './uploadRun';
import { UPLOAD_TUNING } from './uploadRunEngine';
import { publish, runFor, type FileHandleLike } from './uploadRunState';

const PART = 4;
const song = (name: string) => new File(['0123456789'], name, { type: 'audio/mpeg' });
const leftover = (index: number): UploadSession => ({ id: `left-${index}`, name: `left ${index}.flac`, size: 99, sha256: `x${index}`, part_size: PART, part_count: 3, status: 'uploading' });

function fakeApi(unfinished: UploadSession[] = [], options: { clearFails?: boolean } = {}) {
  const calls: string[] = [];
  let open = [...unfinished];
  const api = (async (path: string, init?: RequestInit) => {
    const method = init?.method ?? 'GET';
    calls.push(`${method} ${path}`);
    if (path === '/uploads') return { uploads: open };
    if (path === '/uploads/clear') {
      if (options.clearFails) throw new Error('an older server');
      const { ids } = JSON.parse(String(init?.body)) as { ids: string[] };
      calls.push(`cleared ${ids.length}`);
      open = open.filter((session) => !ids.includes(session.id));
      return { cleared: ids };
    }
    if (path === '/uploads/plan') {
      const { files } = JSON.parse(String(init?.body)) as { files: { name: string; size: number; sha256: string }[] };
      return { uploads: files.map((file, index) => ({ index, name: file.name, refused: null, duplicate_of: null, same_as: null, session: { id: `up-${file.name}`, name: file.name, size: file.size, sha256: file.sha256, part_size: PART, part_count: 3, status: 'uploading' } })) };
    }
    const found = /^\/uploads\/([^/]+)(\/parts|\/complete)?$/.exec(path);
    if (!found) return {};
    if (method === 'DELETE') { open = open.filter((session) => session.id !== decodeURIComponent(found[1])); return {}; }
    if (found[2] === '/parts') return { part_urls: { [String((JSON.parse(String(init?.body)) as { part_numbers: number[] }).part_numbers[0])]: 'put://x' } };
    if (found[2] === '/complete') return { status: 'accepted' };
    return { upload: { id: found[1], name: '', size: 10, status: 'uploading', error: null }, uploaded_parts: [] };
  }) as Api;
  return { api, calls };
}

const account = (used: number, limit: number): Account => ({
  user: { id: 'u', email: 'a@example.test', email_verified: true },
  workspace: { id: 'ws', name: 'W', role: 'owner' },
  entitlement: { plan: 'premium', plan_version: 1, storage_limit_bytes: limit, storage_used_bytes: used, storage_state: 'ok' },
  experience: { local_first: false, hosted: true },
  features: {},
  feature_locks: {},
});

const before = { ...UPLOAD_TUNING };
const panel = (api: Api, extra: Partial<Parameters<typeof UploadsPanel>[0]> = {}) => <UploadsPanel api={api} workspaceId="ws" setError={() => {}} setNotice={() => {}} blocked={null} {...extra} />;
const choose = (container: HTMLElement, files: File[]) => fireEvent.change(container.querySelector('input[data-pick="files"]') as HTMLInputElement, { target: { files } });

beforeEach(() => {
  setAccountFeatures({ 'cloud.upload_page': true, 'cloud.move_to_cloud': false, 'cloud.hosted_render': false });
  UPLOAD_TUNING.hash = async (file) => `sha-${(file as File).name}`;
  UPLOAD_TUNING.put = async (_url, body, _signal, onProgress) => { onProgress(body.size); return { ok: true, status: 200 }; };
});

afterEach(() => {
  endUploadRuns();
  setAccountFeatures(null);
  Object.assign(UPLOAD_TUNING, before);
});

describe('Upload music (cloud.upload_page)', () => {
  it('is the earlier panel, untouched, while the flag is off or the account has not named it', () => {
    setAccountFeatures({ 'cloud.upload_page': false });
    const { unmount } = render(panel(fakeApi().api));
    expect(screen.getByRole('button', { name: 'Start upload' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Choose files' })).toBeNull();
    unmount();
    setAccountFeatures(null);
    render(panel(fakeApi().api));
    expect(screen.getByRole('button', { name: 'Start upload' })).toBeInTheDocument();
  });

  it('opens on the way to add songs, with Cloud storage used and left beside it', async () => {
    render(panel(fakeApi().api, { account: account(18_400_000_000, 50_000_000_000) }));
    expect(screen.getByRole('heading', { name: 'Add songs to your cloud library' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Choose files' })).toBeEnabled();
    const storage = screen.getByRole('region', { name: 'Cloud storage' });
    expect(storage).toHaveTextContent('31.6 GB left');
    expect(storage).toHaveTextContent('18.4 GB of 50.0 GB used');
    expect(document.body).not.toHaveTextContent(/object storage|private library|\bparts?\b|tracks/i);
  });

  it('lists what was chosen with sizes, says what was left out, and warns when it will not fit', () => {
    const { container } = render(panel(fakeApi().api, { account: account(49_999_999_990, 50_000_000_000) }));
    choose(container, [song('a.mp3'), new File(['x'], 'cover.jpg')]);
    choose(container, [song('b.mp3')]);
    expect(screen.getByRole('heading', { name: '2 songs ready to upload' })).toBeInTheDocument();
    const list = screen.getByRole('list', { name: 'Songs in this upload' });
    expect(within(list).getAllByRole('listitem')).toHaveLength(2);
    expect(list).toHaveTextContent('a.mp3');
    expect(screen.getByText(/These songs need 1 KB and you have 1 KB of Cloud storage left/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Remove a.mp3' }));
    expect(screen.getByRole('heading', { name: '1 song ready to upload' })).toBeInTheDocument();
  });

  it('uploads with one bar for the batch, then says where the songs went', async () => {
    const onAccepted = vi.fn();
    const { container } = render(panel(fakeApi().api, { onAccepted, account: account(0, 50_000_000_000) }));
    choose(container, [song('a.mp3'), song('b.mp3')]);
    await userEvent.click(screen.getByRole('button', { name: 'Upload 2 songs' }));
    await screen.findByRole('heading', { name: 'All 2 songs are in your cloud library' });
    expect(screen.getByText('They are in your cloud library now.')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Open your Library' })).toHaveAttribute('href', '/library');
    expect(onAccepted).toHaveBeenCalled();
  });

  it('lets a song that needs another try be dismissed, letting go of its upload, with no id shown', async () => {
    setAccountFeatures({ 'cloud.upload_page': true, 'cloud.upload_pipeline': true, 'cloud.move_to_cloud': false, 'cloud.hosted_render': false });
    const base = fakeApi();
    const api = (async (path: string, init?: RequestInit) => {
      if (path === '/uploads/up-lapsed.mp3/complete') {
        throw new CloudError("Reservation 01a21a79-2d94-7af0-b9b3-fd9faea737d3 was expired, so it can't be committed.", 400, 'invalid_upload');
      }
      return base.api(path, init);
    }) as Api;
    const { container } = render(panel(api, { account: account(0, 50_000_000_000) }));
    choose(container, [song('ok.mp3'), song('lapsed.mp3')]);
    await userEvent.click(screen.getByRole('button', { name: 'Upload 2 songs' }));
    const card = await screen.findByRole('region', { name: '1 song needs another try' });
    expect(card).not.toHaveTextContent(/reservation|01a21a79/i);
    expect(within(card).getByRole('button', { name: 'Try it again' })).toBeInTheDocument();
    await userEvent.click(within(card).getByRole('button', { name: 'Dismiss' }));
    await waitFor(() => expect(screen.queryByRole('region', { name: '1 song needs another try' })).toBeNull());
    // the refused upload was let go, so no Cloud storage stays held for a song left out
    expect(base.calls).toContain('DELETE /uploads/up-lapsed.mp3');
  });

  it('says why uploads are paused in place of the way to add songs', () => {
    render(panel(fakeApi().api, { blocked: 'You’re 1.2 GB over your plan’s storage.' }));
    expect(screen.getByRole('heading', { name: 'Uploads are paused' })).toBeInTheDocument();
    expect(screen.getByText('You’re 1.2 GB over your plan’s storage.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Choose files' })).toBeNull();
  });

  it('makes uploads that did not finish one line, with names behind a disclosure and one way to clear', async () => {
    const fake = fakeApi(Array.from({ length: 32 }, (_unused, index) => leftover(index)));
    render(panel(fake.api));
    const card = await screen.findByRole('region', { name: '32 uploads did not finish' });
    expect(card).toHaveTextContent(/carries on from where it stopped/);
    expect(card).not.toHaveTextContent(/\bparts?\b/i);
    expect(within(card).getByText('Show their names')).toBeInTheDocument();
    await userEvent.click(within(card).getByRole('button', { name: 'Clear them' }));
    // asked first, in the shared dialog
    expect(await screen.findByText(/The files on your device are not touched/)).toBeInTheDocument();
    await userEvent.click(screen.getAllByRole('button', { name: 'Clear them' }).at(-1)!);
    await waitFor(() => expect(screen.queryByRole('region', { name: /did not finish|Clearing/ })).toBeNull());
    expect(fake.calls.filter((call) => call.startsWith('DELETE /uploads/left-'))).toHaveLength(32);
  });

  // storage.clear_uploads_together (T-20261129-96dc)
  async function clearAll(count: number) {
    await userEvent.click(within(await screen.findByRole('region', { name: `${count} uploads did not finish` })).getByRole('button', { name: 'Clear them' }));
    await userEvent.click(screen.getAllByRole('button', { name: 'Clear them' }).at(-1)!);
    await waitFor(() => expect(screen.queryByRole('region', { name: /did not finish|Clearing/ })).toBeNull());
  }

  it('clears many unfinished uploads fifty to a request', async () => {
    setAccountFeatures({ 'cloud.upload_page': true, 'cloud.move_to_cloud': false, 'cloud.hosted_render': false, 'storage.clear_uploads_together': true });
    const fake = fakeApi(Array.from({ length: 120 }, (_unused, index) => leftover(index)));
    render(panel(fake.api));
    await clearAll(120);
    expect(fake.calls.filter((call) => call === 'POST /uploads/clear')).toHaveLength(3);
    expect(fake.calls.filter((call) => call.startsWith('cleared ')).sort()).toEqual(['cleared 20', 'cleared 50', 'cleared 50']);
    expect(fake.calls.filter((call) => call.startsWith('DELETE '))).toEqual([]);
  });

  it('clears them one each when the request together fails', async () => {
    setAccountFeatures({ 'cloud.upload_page': true, 'cloud.move_to_cloud': false, 'cloud.hosted_render': false, 'storage.clear_uploads_together': true });
    const fake = fakeApi(Array.from({ length: 7 }, (_unused, index) => leftover(index)), { clearFails: true });
    render(panel(fake.api));
    await clearAll(7);
    expect(fake.calls.filter((call) => call === 'POST /uploads/clear')).toHaveLength(1);
    expect(fake.calls.filter((call) => call.startsWith('DELETE /uploads/left-'))).toHaveLength(7);
  });

  it('draws an organisation’s venue page without the personal parts', () => {
    render(panel(fakeApi().api, { venueId: 'venue-1', account: account(0, 1) }));
    expect(screen.getByRole('button', { name: 'Choose files' })).toBeInTheDocument();
    expect(screen.queryByRole('region', { name: 'Cloud storage' })).toBeNull();
    expect(screen.queryByText(/private to your account/)).toBeNull();
  });
});

describe('the line above every page', () => {
  it('is not drawn with nothing to say, and says how a run that ended out of sight went', async () => {
    const { api } = fakeApi();
    const { container: page, unmount } = render(panel(api));
    const { container: line } = render(<PageUploadChip api={api} workspaceId="ws" />);
    expect(line).toBeEmptyDOMElement();
    choose(page, [song('a.mp3')]);
    fireEvent.click(screen.getByRole('button', { name: 'Upload 1 song' }));
    // the member opens another page while it goes
    unmount();
    await waitFor(() => expect(line).toHaveTextContent('1 song added to your cloud library'));
    fireEvent.click(within(line).getByRole('button', { name: 'Done' }));
    expect(line).toBeEmptyDOMElement();
  });
});

describe('carrying on after a reload (cloud.upload_resume)', () => {
  const copyBefore = { ...COPY_TUNING };
  beforeEach(() => {
    setAccountFeatures({ 'cloud.upload_page': true, 'cloud.move_to_cloud': false, 'cloud.hosted_render': false, 'cloud.upload_keeps_going': true, 'cloud.upload_resume': true });
    // the device keeps nothing: no room for a copy of any song
    COPY_TUNING.store = memoryCopies(0);
    COPY_TUNING.here = () => true;
    COPY_TUNING.settleMs = 1;
  });
  afterEach(() => { Object.assign(COPY_TUNING, copyBefore); vi.unstubAllGlobals(); });

  /** A list as it comes back after a reload: one song added, the rest kept behind the browser's OK. */
  function seedKept(count: number) {
    addFiles('ws', Array.from({ length: count + 1 }, (_unused, index) => song(`s${index}.mp3`)));
    const run = runFor('ws');
    let allowed = 'prompt';
    const handle = { kind: 'file', name: 'kept', getFile: async () => song('s1.mp3'), queryPermission: async () => allowed, requestPermission: vi.fn(async () => { allowed = 'granted'; return allowed; }) };
    run.order.forEach((id, index) => {
      const item = run.items.get(id)!;
      const entry = run.entries.get(id)!;
      if (index === 0) { run.items.set(id, { ...item, state: 'added', sent: item.size }); return; }
      entry.file = undefined;
      entry.handle = handle as FileHandleLike;
      run.items.set(id, { ...item, away: 'ask' });
    });
    publish(run, { kept: { savedAt: Date.now() - 3_600_000, wasRunning: true } });
    return handle;
  }

  it('puts one Carry on uploading button at the top of the page and in the line above every page, and one press carries on', async () => {
    const handle = seedKept(2);
    const { api } = fakeApi();
    const { container: page } = render(panel(api));
    const { container: line } = render(<PageUploadChip api={api} workspaceId="ws" />);
    const top = within(page).getByRole('region', { name: 'Your uploads can carry on' });
    expect(page.querySelector('.up-main')?.firstElementChild).toBe(top);
    expect(within(page).getAllByRole('button', { name: /^Carry on/ })).toHaveLength(1);
    expect(within(top).getByRole('button', { name: 'Carry on uploading 2 songs' })).toBeEnabled();
    expect(within(line).getByRole('button', { name: 'Carry on uploading 2 songs' })).toBeInTheDocument();
    // nothing to choose again while the browser can give the songs back
    expect(within(page).queryByRole('button', { name: 'Choose a folder' })).toBeNull();
    await userEvent.click(within(line).getByRole('button', { name: 'Carry on uploading 2 songs' }));
    await waitFor(() => expect(screen.queryByRole('region', { name: 'Your uploads can carry on' })).toBeNull());
    expect(handle.requestPermission).toHaveBeenCalledTimes(1);
    await screen.findByRole('heading', { name: 'All 3 songs are in your cloud library' });
  });

  it('keeps the button after the browser says no, and offers choosing the songs again second', async () => {
    const handle = seedKept(2);
    handle.requestPermission.mockImplementation(async () => 'denied');
    render(panel(fakeApi().api));
    await userEvent.click(screen.getByRole('button', { name: 'Carry on uploading 2 songs' }));
    const top = await screen.findByRole('region', { name: 'Your uploads can carry on' });
    await waitFor(() => expect(top).toHaveTextContent('Your browser did not allow it.'));
    expect(within(top).getByRole('button', { name: 'Carry on uploading 2 songs' })).toBeEnabled();
    expect(within(top).getByRole('button', { name: 'Choose them again' })).toBeInTheDocument();
    expect(screen.queryByText('Choose it again')).toBeNull();
  });

  it('names the songs a reload would ask for again when the device has no room for their copies', async () => {
    const { container } = render(panel(fakeApi().api));
    choose(container, [song('a.mp3'), song('b.mp3')]);
    const note = await screen.findByRole('region', { name: 'If this page reloads, 2 songs need choosing again' });
    expect(note).toHaveTextContent('This device has room for a copy of the next songs only');
    expect(within(note).getByText('a.mp3')).toBeInTheDocument();
    expect(document.body).not.toHaveTextContent(/—|not yet|coming soon/i);
  });

  it('tries the browser’s own picker again, plainly, before the plain file input', async () => {
    const file = song('kept.mp3');
    const handle = { kind: 'file', name: 'kept.mp3', getFile: async () => file };
    const opened = vi.fn(async (options: { startIn?: string }) => { if (options.startIn) throw new TypeError('This browser does not start in music.'); return [handle]; });
    vi.stubGlobal('showOpenFilePicker', opened);
    vi.stubGlobal('showDirectoryPicker', vi.fn());
    const { container } = render(panel(fakeApi().api));
    const input = container.querySelector('input[data-pick="files"]') as HTMLInputElement;
    const plainClick = vi.spyOn(input, 'click');
    await userEvent.click(screen.getByRole('button', { name: 'Choose files' }));
    await screen.findByRole('heading', { name: '1 song ready to upload' });
    expect(opened).toHaveBeenCalledTimes(2);
    expect(plainClick).not.toHaveBeenCalled();
  });

  it('says how many files a folder chosen with the browser’s own picker left out (T-20261130-1e0a)', async () => {
    const read = vi.fn();
    const file = (name: string) => ({ kind: 'file', name, getFile: async () => { read(name); return song(name); } });
    const art = { kind: 'directory', name: 'Art', values: async function* () { yield file('cover.jpg'); yield file('b.flac'); } };
    const crates = { kind: 'directory', name: 'Crates', values: async function* () { yield file('a.mp3'); yield file('notes.txt'); yield art; } };
    vi.stubGlobal('showOpenFilePicker', vi.fn());
    vi.stubGlobal('showDirectoryPicker', vi.fn(async () => crates));
    render(panel(fakeApi().api));
    await userEvent.click(screen.getByRole('button', { name: 'Choose a folder' }));
    await screen.findByRole('heading', { name: '2 songs ready to upload' });
    expect(screen.getByText(/^2 files were left out: SelectaDJ takes /)).toBeInTheDocument();
    // what is not music is counted, never read
    expect(read.mock.calls.map(([name]) => name).sort()).toEqual(['a.mp3', 'b.flac']);
  });

  it('says what a folder of no music left out, with nothing listed', async () => {
    const file = (name: string) => ({ kind: 'file', name, getFile: async () => song(name) });
    const art = { kind: 'directory', name: 'Art', values: async function* () { yield file('cover.jpg'); yield file('back.png'); yield file('notes.txt'); } };
    vi.stubGlobal('showOpenFilePicker', vi.fn());
    vi.stubGlobal('showDirectoryPicker', vi.fn(async () => art));
    render(panel(fakeApi().api));
    await userEvent.click(screen.getByRole('button', { name: 'Choose a folder' }));
    expect(await screen.findByText(/^3 files were left out: SelectaDJ takes /)).toBeInTheDocument();
    expect(screen.queryByRole('list', { name: 'Songs in this upload' })).toBeNull();
  });
});

describe('songs on their way in (cloud.upload_pipeline)', () => {
  /** The page's API, and the cloud studio's answer: Tems is analysed, the rest are still working. */
  function studioApi() {
    const { api: base, calls } = fakeApi();
    const api = (async (path: string, init?: RequestInit) => {
      if (path === '/uploads/plan') {
        const { files } = JSON.parse(String(init?.body)) as { files: { name: string; size: number; sha256: string }[] };
        const planned = await base(path, init) as { uploads: Record<string, unknown>[] };
        return { uploads: planned.uploads.map((one, index) => (files[index].name.startsWith('big') ? { ...one, refused: 'This file is 612.0 MB, over the 500 MB limit per file.', session: null } : one)) };
      }
      if (path === '/hosted/songs/ready') {
        calls.push(`POST ${path}`);
        const { ids } = JSON.parse(String(init?.body)) as { ids: string[] };
        return { songs: ids.map((id) => (id.includes('tems') ? { id, state: 'ready', artist: 'Tems', title: 'Free Mind', album: 'For Broken Ears', song_id: 4 } : { id, state: 'working' })) };
      }
      const answer = await base(path, init);
      return path.endsWith('/complete') ? { ...(answer as object), asset_id: `asset-${decodeURIComponent(path.split('/')[2])}` } : answer;
    }) as Api;
    return { api, calls };
  }

  beforeEach(() => {
    setAccountFeatures({ 'cloud.upload_page': true, 'cloud.move_to_cloud': false, 'cloud.hosted_render': true, 'cloud.upload_pipeline': true });
  });

  it('shows the stages, problems first, the songs ready now and every song behind one disclosure', async () => {
    const { api, calls } = studioApi();
    const { container } = render(panel(api, { account: account(0, 50_000_000_000) }));
    choose(container, [song('tems.mp3'), song('b.mp3'), song('big.mp3')]);
    await userEvent.click(screen.getByRole('button', { name: 'Upload 3 songs' }));
    const strip = await screen.findByRole('group', { name: 'Where the songs have got' });
    expect(within(strip).getByRole('progressbar', { name: 'Sent' })).toBeInTheDocument();
    expect(within(strip).getByRole('progressbar', { name: 'Ready to mix' })).toBeInTheDocument();
    await screen.findByRole('region', { name: '1 song is ready now' });
    expect(screen.getByText('No need to wait for the rest.')).toBeInTheDocument();
    expect(calls.some((call) => call === 'POST /hosted/songs/ready')).toBe(true);
    expect(screen.getByRole('region', { name: '1 file is too big to upload' })).toBeInTheDocument();
    expect(screen.getByRole('region', { name: 'Just became ready' })).toHaveTextContent('For Broken Ears');
    // the per-song list is closed until asked for, then names songs by their tags
    const every = container.querySelector('details.up-every') as HTMLDetailsElement;
    expect(screen.queryByRole('list', { name: 'Every song in this upload' })).toBeNull();
    every.open = true;
    fireEvent(every, new Event('toggle'));
    const list = await screen.findByRole('list', { name: 'Every song in this upload' });
    expect(list).toHaveTextContent('Tems - Free Mind');
    expect(list).toHaveTextContent('Ready to mix');
    expect(document.body).not.toHaveTextContent(/2,000|left out|\u2014/);
  });

  it('is the page as before with the flag off', async () => {
    setAccountFeatures({ 'cloud.upload_page': true, 'cloud.move_to_cloud': false, 'cloud.hosted_render': false, 'cloud.upload_pipeline': false });
    const { container } = render(panel(studioApi().api, { account: account(0, 50_000_000_000) }));
    choose(container, [song('a.mp3')]);
    await userEvent.click(screen.getByRole('button', { name: 'Upload 1 song' }));
    await screen.findByRole('heading', { name: 'Your song is in your cloud library' });
    expect(screen.queryByRole('group', { name: 'Where the songs have got' })).toBeNull();
    expect(container.querySelector('details.up-every')).toBeNull();
  });
});
