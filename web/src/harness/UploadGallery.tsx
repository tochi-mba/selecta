// The Upload music page on its own (`/harness?page=upload&state=...`), for looking at every state
// without a server: an invented account, an invented API that answers from memory, and files that
// are only names and sizes. Nothing is read from this device and nothing is sent anywhere. Built
// only with SELECTA_CLOUD_E2E=1, like the rest of the harness.
//
//   state   empty | leftovers | ready | fit | running | stopped | done | mixed | duplicates |
//           rights | blocked | many | chip
//           and, leaving the tab (`cloud.upload_keeps_going`): kept | kept-choose | asking |
//           elsewhere | elsewhere-idle | unreachable | offline | stalled | room | notify |
//           chip-kept | chip-room | chip-offline | second-tab (nothing of its own: open it beside
//           a tab in another of these states to see one tab show the other's upload)
//           and, carrying on after a reload (`cloud.upload_resume`): kept and chip-kept draw the one
//           Carry on uploading button | carry-refused (the browser said no) | reload-note (the
//           device has room for a copy of a few songs only, so the page names the rest) |
//           pipeline-reload (the same, songs on their way in)
//           and, songs on their way in (`cloud.upload_pipeline`): pipeline (mid-run with problems
//           and songs already in the library) | pipeline-ready (some ready to mix early) |
//           pipeline-done | pipeline-many (5,000 songs) | pipeline-paused | chip-pipeline |
//           pipeline-off (the same run as pipeline with the flag off: the page as before)
//   theme   light | dark (else the system's)
//   venue   1 draws it as an organisation's venue page does (one column, no Cloud storage)
import { useEffect, useMemo, useState } from 'react';
import '../styles/tokens.css';
import '../styles/boot.css';
import '../style.css';
import '../styles/shell.css';
import '../styles/polish.css';
import '../styles/foundation.css';
import '../styles/cloud-ui.css';
import '../styles/cloud-shell.css';
import '../styles/icons.css';
import '../styles/depth.css';
import '../styles/typography.css';
import '../cloud/cloud.css';
import type { Account, Api } from '../cloud/api';
import { PageUploadChip } from '../cloud/uploadPage/PageUploadChip';
import { UploadPage } from '../cloud/uploadPage/UploadPage';
import { addFiles, addSongs, startUploads, stopUploads } from '../cloud/uploadPage/uploadRun';
import { scopeOf } from '../cloud/uploadPage/uploadRunState';
import { UPLOAD_TUNING } from '../cloud/uploadPage/uploadRunEngine';
import { COPY_TUNING, memoryCopies } from '../cloud/uploadPage/uploadCopies';
import { forgetEveryKept } from '../cloud/uploadPage/uploadKeepStore';
import { publish, runFor, type FileHandleLike } from '../cloud/uploadPage/uploadRunState';
import type { UploadSession } from '../cloud/uploadParts';
import { setAccountFeatures } from '../flags';
import { LiveRegion } from '../ui/controls';
import { Toaster } from '../ui/toasts';

const params = new URLSearchParams(location.search);
const state = params.get('state') ?? 'empty';
/** States that show what happens when the member leaves the tab. */
const KEEPS = ['second-tab', 'kept', 'kept-choose', 'asking', 'elsewhere', 'elsewhere-idle', 'unreachable', 'offline', 'stalled', 'room', 'notify', 'chip-kept', 'chip-room', 'chip-offline', 'carry-refused', 'reload-note'];
const keeps = KEEPS.includes(state);
const chipState = state === 'chip' || state.startsWith('chip-');
/** States drawn with `cloud.upload_pipeline`; `pipeline-off` is the same run with it off. */
const piped = (state.startsWith('pipeline') || state === 'chip-pipeline') && state !== 'pipeline-off';
/** The room the invented device has for copies of songs: a few songs' worth where the page says
 * which a reload would ask for again, else plenty. */
const COPY_ROOM = state === 'reload-note' || state === 'pipeline-reload' ? 120 * 1_000_000 : null;
/** Songs whose analysis the invented studio finishes, and how long after acceptance. */
const READY_AFTER_MS = state === 'pipeline-done' ? 0 : 2500;
const venue = params.get('venue') === '1';
const WORKSPACE = 'ws-harness';
const MB = 1_000_000;
const PART = 8 * 1024 * 1024;

/** A file that is only a name and a size: its pieces weigh what they should and hold nothing. */
function fakeFile(name: string, size: number): File {
  return { name, size, type: 'audio/mpeg', lastModified: 1, slice: (start: number, end: number) => ({ size: Math.max(0, end - start) }) } as unknown as File;
}

const NAMES = [
  'Burna Boy - Last Last.flac', 'Tems - Free Mind.mp3', 'Wizkid - Essence (feat. Tems).flac', 'Asake - Lonely At The Top.mp3',
  'Ayra Starr - Rush.wav', 'Rema - Calm Down.mp3', 'Davido - Unavailable (feat. Musa Keys).flac', 'Omah Lay - Soso.mp3',
  'Fireboy DML - Peru.m4a', 'CKay - Love Nwantiti (Acoustic Version) [Remastered for the long name test 2026].flac', 'Tyla - Water.mp3', 'Libianca - People.aiff',
];
const songs = (count: number, tag = '') => Array.from({ length: count }, (_unused, index) => fakeFile(`${tag}${String(index + 1).padStart(2, '0')} ${NAMES[index % NAMES.length]}`, (6 + ((index * 7) % 38)) * MB));

const leftover = (index: number): UploadSession => ({ id: `left-${index}`, name: `${String(index + 1).padStart(2, '0')} ${NAMES[index % NAMES.length]}`, size: 31 * MB, sha256: `old-${index}`, part_size: PART, part_count: 4, status: 'uploading' });

function account(over: boolean): Account {
  const limit = 50_000 * MB;
  const used = over ? limit + 1_200 * MB : state === 'fit' ? limit - 180 * MB : 18_400 * MB;
  return {
    user: { id: 'u', email: 'owner@example.test', email_verified: true },
    workspace: { id: WORKSPACE, name: 'Harness', role: 'owner' },
    entitlement: { plan: 'premium', plan_version: 1, storage_limit_bytes: limit, storage_used_bytes: used, storage_state: over ? 'over_quota_read_only' : 'ok' },
    usage: { storage: { used_bytes: used, committed_bytes: used, reserved_bytes: 0, limit_bytes: limit, over_by_bytes: Math.max(0, used - limit), state: over ? 'over_quota_read_only' : 'ok', over_since: null }, library: { songs: 36, soft_cap: 5000 } } as Account['usage'],
    experience: { local_first: false, hosted: true },
    features: {},
    feature_locks: {},
  };
}

/** Every upload the invented API has planned, by its id. */
const sessions = new Map<string, { name: string; size: number }>();
/** When each accepted upload was kept, for the invented studio's analysis. */
const accepted = new Map<string, number>();
/** Albums the invented catalogue knows, by artist; the rest fall back to the artist. */
const ALBUMS: Record<string, string> = { 'Burna Boy': 'Love, Damini', Tems: 'Born in the Wild', Wizkid: 'Made in Lagos', Asake: 'Work of Art', Rema: 'Rave & Roses' };

/** The invented studio's answer for one stored song: its name from the file, as tags would give it. */
function readiness(id: string) {
  const name = sessions.get(id)?.name ?? '';
  // the harness's own markers ("long-mix", "b03") and the track number are not part of the name
  const stem = name.replace(/\.[a-z0-9]+$/i, '').replace(/^(have-it|long-mix|drops) /, '').replace(/^[a-z]?\d+ /, '');
  const [artist, title] = stem.includes(' - ') ? stem.split(' - ', 2) : [undefined, stem];
  const lead = artist?.split(' (')[0];
  const at = accepted.get(id) ?? Date.now();
  const number = Number(id.split('-')[1] ?? 0);
  const state = name.includes('long-mix') ? 'too_long' : Date.now() - at >= READY_AFTER_MS + (number % 7) * 1500 * Math.sign(READY_AFTER_MS) ? 'ready' : 'working';
  return { id, state, title, ...(lead ? { artist: lead } : {}), ...(lead && ALBUMS[lead] ? { album: ALBUMS[lead] } : {}), song_id: 1000 + number };
}

/** An API that answers from memory. A file's name decides what happens to it. */
function fakeApi(): Api {
  let rightsAgreed = state !== 'rights';
  let made = 0;
  const wait = (ms: number) => new Promise((resolve) => window.setTimeout(resolve, ms));
  return (async (path: string, init?: RequestInit) => {
    if (!navigator.onLine) throw new TypeError('Failed to fetch');
    const method = init?.method ?? 'GET';
    await wait(60);
    if (path === '/uploads' && method === 'GET') return { uploads: state === 'leftovers' ? Array.from({ length: 32 }, (_unused, index) => leftover(index)) : [] };
    if (path === '/uploads/rights') {
      if (method === 'POST') rightsAgreed = true;
      return { applies: true, reason: null, accepted: rightsAgreed, version: 'v1', statement: 'I own these recordings or have the right to upload them for my own listening, and I understand SelectaDJ keeps them private to my account.', wording_sha256: 'x', accepted_at: rightsAgreed ? 1 : null };
    }
    if (path === '/uploads/plan') {
      const { files } = JSON.parse(String(init?.body)) as { files: { name: string; size: number; sha256: string }[] };
      return {
        uploads: files.map((file, index) => {
          const base = { index, name: file.name, refused: null as string | null, duplicate_of: null as string | null, same_as: null, session: null as UploadSession | null };
          if (file.name.includes('too-big')) return { ...base, refused: 'This file is 612.0 MB, over the 500 MB limit per file.' };
          if (file.name.includes('no-room')) return { ...base, refused: 'That needs 0.1 GB, and 49.9 GB of 50.0 GB is in use.', refusal_code: 'quota' };
          const id = `up-${made++}`;
          sessions.set(id, file);
          return { ...base, duplicate_of: file.name.includes('have-it') ? 'asset-1' : null, session: { id, name: file.name, size: file.size, sha256: file.sha256, part_size: PART, part_count: Math.max(1, Math.ceil(file.size / PART)), status: 'uploading' } };
        }),
      };
    }
    const found = /^\/uploads\/([^/]+)(\/parts|\/complete)?$/.exec(path);
    if (found) {
      const [, id, tail] = found;
      if (method === 'DELETE') { sessions.delete(id); return {}; }
      if (tail === '/parts') {
        const [number] = (JSON.parse(String(init?.body)) as { part_numbers: number[] }).part_numbers;
        return { part_urls: { [String(number)]: `fake://${id}/${number}` } };
      }
      if (tail === '/complete') {
        await wait(500);
        if (sessions.get(id)?.name.includes('not-audio')) return { status: 'rejected', error: 'This file is not audio SelectaDJ can read.', rejection_code: 'not_audio' };
        accepted.set(id, Date.now());
        return { status: 'accepted', asset_id: id };
      }
      return { upload: { id, name: sessions.get(id)?.name ?? '', size: 0, status: 'uploading', error: null }, uploaded_parts: [] };
    }
    if (path === '/hosted/songs/ready') {
      const { ids } = JSON.parse(String(init?.body)) as { ids: string[] };
      return { songs: ids.filter((id) => sessions.has(id)).map(readiness) };
    }
    if (path === '/hosted/songs') return { songs: [], counts: { ready: 36, running: 2, queued: 9, failed: 0, not_started: 0 }, totals: { waiting: 9, running: 2, done: 36, failed: 0, total: 47 }, estimate_s: null, seconds_each: 0, total: 47 };
    return {};
  }) as Api;
}

/** Pieces that take as long as their size at `speed` bytes a second, saying how far they have got. */
/** A list as it comes back after a reload: `added` songs already in the cloud library, the rest
 * waiting for their files (a handle to read again, or to be chosen again). */
function seedKept(scope: string, files: File[], added: number, away: 'ask' | 'choose', asking = false, notAllowed = false) {
  addFiles(scope, files);
  const run = runFor(scope);
  // the invented browser asks, and allows reading, with the press
  let allowed = 'prompt';
  const handle = {
    kind: 'file', name: 'kept', getFile: async () => files[0],
    queryPermission: async () => allowed, requestPermission: async () => { allowed = 'granted'; return allowed; },
  } as FileHandleLike;
  run.order.forEach((id, index) => {
    const item = run.items.get(id)!;
    const entry = run.entries.get(id)!;
    if (index < added) { run.items.set(id, { ...item, state: 'added', sent: item.size }); return; }
    entry.file = undefined;
    if (away === 'ask') entry.handle = handle;
    run.items.set(id, { ...item, away });
  });
  publish(run, { kept: { savedAt: Date.now() - 3 * 3600_000, wasRunning: true }, asking, notAllowed });
}

function installTransport(speed: number) {
  UPLOAD_TUNING.hash = async (file) => { await new Promise((resolve) => window.setTimeout(resolve, 80)); return `sha-${(file as File).name}`; };
  UPLOAD_TUNING.retryMs = () => 300;
  // the invented service always answers, so a song whose connection drops is that song's trouble
  // (states that show the service away say so themselves); the unreachable state keeps the real probe
  if (piped) UPLOAD_TUNING.answers = async () => true;
  UPLOAD_TUNING.put = (url, body, signal, onProgress) => new Promise((resolve, reject) => {
    const started = performance.now();
    // a step every tenth of a second until the piece has gone: a made-up send, not a poll
    const step = () => {
      if (signal?.aborted) { reject(new DOMException('Stopped', 'AbortError')); return; }
      if (!navigator.onLine || (sessions.get(url.split('/')[2])?.name ?? '').includes('drops')) { reject(new TypeError('The connection dropped.')); return; }
      const sent = Math.min(body.size, ((performance.now() - started) / 1000) * speed);
      onProgress(sent);
      if (sent >= body.size) resolve({ ok: true, status: 200 });
      else window.setTimeout(step, 100);
    };
    window.setTimeout(step, 100);
  });
}

export function UploadGallery() {
  const api = useMemo(fakeApi, []);
  const scope = scopeOf(WORKSPACE, venue ? 'venue-1' : undefined);
  const [ready, setReady] = useState(false);
  useEffect(() => {
    const theme = params.get('theme');
    if (theme) document.documentElement.dataset.theme = theme;
    document.documentElement.dataset.cloud = 'on';
    setAccountFeatures({ 'cloud.upload_page': true, 'cloud.upload_keeps_going': keeps || piped, 'cloud.upload_resume': keeps || piped, 'cloud.hosted_render': true, 'cloud.move_to_cloud': state === 'rights', 'cloud.stored_media': true, 'cloud.one_shell': true, 'cloud.upload_pipeline': piped });
    // the invented device keeps its copies of songs in memory: nothing is written to this browser
    COPY_TUNING.store = memoryCopies(COPY_ROOM, 400);
    COPY_TUNING.here = () => true;
    // a bar that never moves, for the time left to be taken away
    const slow = ['running', 'chip', 'stopped', 'unreachable', 'offline', 'notify', 'chip-offline', 'pipeline', 'pipeline-off', 'pipeline-paused', 'chip-pipeline', 'reload-note', 'pipeline-reload'].includes(state);
    installTransport(state === 'stalled' ? 0 : slow ? 4 * MB : 400 * MB);
    // each state starts from nothing: a list an earlier state kept on this device is not brought
    // back (a second tab leaves the first tab's list as it is)
    if (state === 'second-tab') setReady(true);
    else void forgetEveryKept().then(() => setReady(true));
    const later = (work: () => void, ms: number) => window.setTimeout(work, ms);
    const begin = (files: File[], start: boolean) => later(() => { addFiles(scope, files); if (start) later(() => startUploads(scope), 50); }, 200);
    if (state === 'ready') begin(songs(12), false);
    if (state === 'fit') begin(songs(12), false);
    if (state === 'many') begin(songs(500), false);
    if (state === 'running' || state === 'chip') begin(songs(14), true);
    if (state === 'stopped') { begin(songs(14), true); later(() => stopUploads(scope), 4000); }
    if (state === 'done') begin(songs(8), true);
    if (state === 'duplicates') begin([...songs(5), fakeFile('have-it Burna Boy - Ye.flac', 31 * MB), fakeFile('have-it Tems - Higher.mp3', 9 * MB), fakeFile('have-it Wizkid - Ojuelegba.mp3', 8 * MB)], true);
    const many = (count: number) => Array.from({ length: count }, (_unused, index) => fakeFile(`${String(index + 1).padStart(4, '0')} ${NAMES[index % NAMES.length]}`, (8 + ((index * 7) % 30)) * MB));
    if (state === 'kept' || state === 'chip-kept') later(() => seedKept(scope, many(2000), 347, 'ask'), 200);
    if (state === 'kept-choose') later(() => seedKept(scope, many(40), 12, 'choose'), 200);
    if (state === 'asking') later(() => seedKept(scope, many(2000), 347, 'ask', true), 200);
    if (state === 'carry-refused') later(() => seedKept(scope, many(2000), 347, 'ask', false, true), 200);
    // chosen on the page, so this tab has the list and its songs keep copies as they would here
    const chosen = (files: File[]) => later(() => { void addSongs(scope, files.map((file) => ({ file, path: file.name }))).then(() => later(() => startUploads(scope), 50)); }, 200);
    if (state === 'reload-note') chosen(songs(14));
    if (state === 'pipeline-reload') chosen(songs(24));
    if (state === 'elsewhere' || state === 'elsewhere-idle') {
      later(() => publish(runFor(scope), { elsewhere: { running: state === 'elsewhere', total: 2000, settled: 641, added: 630, bytes: 23_000 * MB, doneBytes: 7_400 * MB } }), 200);
    }
    if (state === 'unreachable' || state === 'offline' || state === 'chip-offline') {
      begin(songs(14), true);
      later(() => publish(runFor(scope), { offline: true, waitReason: state === 'unreachable' ? 'unreachable' : 'offline', rate: null }), 1500);
    }
    if (state === 'stalled') begin(songs(14), true);
    if (state === 'notify') {
      // the browser pane answers "denied" for every page; the offer is drawn as a browser that has
      // not been asked yet draws it
      try { Object.defineProperty(Notification, 'permission', { configurable: true, get: () => 'default' }); } catch { /* no notifications here */ }
      begin(many(120), true);
    }
    if (state === 'room' || state === 'chip-room') begin([...songs(3), fakeFile('no-room Asake - Sungba.flac', 96 * MB), ...songs(6, 'b')], true);
    // a run with a bit of everything: songs going in, some that are not audio, some too big, some
    // the library has, one whose connection keeps dropping and two over 30 minutes
    // (the troubles first, so they show within seconds of opening)
    const troubled = () => [
      fakeFile('not-audio Cover scan.mp3', 2 * MB), fakeFile('not-audio Notes renamed.mp3', 1 * MB), fakeFile('not-audio Ringtone.m4a', 1 * MB),
      fakeFile('too-big Live Set (3 hours).wav', 612 * MB), fakeFile('too-big Radio Show.wav', 840 * MB),
      fakeFile('have-it Burna Boy - Ye.flac', 31 * MB), fakeFile('have-it Tems - Higher.mp3', 9 * MB), fakeFile('have-it Wizkid - Ojuelegba.mp3', 8 * MB), fakeFile('have-it Asake - Joha.mp3', 7 * MB),
      fakeFile('drops Rema - Charm.mp3', 7 * MB), fakeFile('long-mix DJ Set - Lagos Sunset.mp3', 8 * MB), fakeFile('long-mix DJ Set - Afro House Hour.mp3', 9 * MB),
      ...songs(24),
    ];
    if (state === 'pipeline' || state === 'pipeline-off' || state === 'chip-pipeline') begin(troubled(), true);
    if (state === 'pipeline-paused') { begin(troubled(), true); later(() => stopUploads(scope), 6000); }
    if (state === 'pipeline-ready') begin([...songs(40), fakeFile('have-it Tems - Higher.mp3', 9 * MB)], true);
    if (state === 'pipeline-done') begin([...songs(36), fakeFile('long-mix DJ Set - Lagos Sunset.mp3', 48 * MB)], true);
    if (state === 'pipeline-many') begin(many(5000), true);
    if (state === 'mixed') begin([...songs(4), fakeFile('too-big Live Set (3 hours).wav', 612 * MB), fakeFile('no-room Asake - Sungba.flac', 96 * MB), fakeFile('not-audio Notes renamed.mp3', 2 * MB), fakeFile('drops Rema - Charm.mp3', 7 * MB), fakeFile('have-it Tems - Higher.mp3', 9 * MB)], true);
  }, [api, scope]);
  if (!ready) return null;
  const who = account(state === 'blocked');
  const blocked = state === 'blocked' ? 'You’re 1.2 GB over your plan’s storage, so new uploads and exports are paused. Remove songs or upgrade to continue.' : null;
  const page = chipState
    ? <p className="hint">Another page of SelectaDJ. The upload carries on, and the line above says how it is going.</p>
    : <UploadPage api={api} workspaceId={WORKSPACE} venueId={venue ? 'venue-1' : undefined} blocked={blocked} account={venue ? undefined : who} />;
  return (
    <div className="shell" data-mode="cloud">
      <nav className="nav" aria-label="Main"><span className="brand">SelectaDJ</span><ul><li><a href="#x">Listen</a></li><li><a href="#x">Make a Mix</a></li><li><a href="#x">Library</a></li><li><a href="#x" aria-current="page">Upload music</a></li></ul></nav>
      <div className="content" id="content">
        <div className="shell-banners">{chipState && <PageUploadChip api={api} workspaceId={WORKSPACE} />}</div>
        <main className="page" id="main" data-place="uploads">
          <h1 className="display small">{chipState ? 'Library' : venue ? 'Upload music for this venue' : 'Upload music'}</h1>
          <div className="stack">{page}</div>
        </main>
      </div>
      <LiveRegion />
      <Toaster />
    </div>
  );
}
