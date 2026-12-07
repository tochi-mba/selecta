import { randomId } from './ids';
export type SeamState = {
  status: 'none' | 'queued' | 'rendering' | 'ready' | 'failed';
  key: string;
  label?: string;
  style?: string;
  why?: string;
  error?: string;
  passed?: boolean;
  fell_back?: boolean;
  a_source_start?: number;
  b_source_end?: number;
  duration?: number;
  switch_at?: number;
  preview_seam?: number;
  bars?: number;
  rating?: string;
  eta?: number;
  tried?: { move: string; why: string }[];
  checks?: { name: string; passed: boolean; text: string; value: string }[];
  /** Cloud in the browser: the clip this device made, played from memory (seamInspection.ts). */
  preview_url?: string;
};

export type SeamSettings = {
  move?: string;
  bars?: number;
  exit_bar?: number;
  entry_bar?: number;
  phrase?: string;
};

export type MixItem = {
  position: number;
  song_id: number;
  artist: string;
  title: string;
  duration: number;
  bpm: number | null;
  key: string | null;
  energy?: number | null;
  locked: boolean;
  seam: { settings: SeamSettings; state: SeamState; too_soon?: boolean } | null;
  from_request?: { kind: 'requested' | 'bridge'; for?: string | null };
};

export type Eta = { seconds: number; low: number; high: number; late?: boolean };
export type MixEta = Eta & { seams: number };

export type RenderReview = {
  needs_listen_through: boolean;
  affected_transitions: string[];
  notice?: string | null;
};

export type MixData = {
  mix: MixItem[];
  name: string;
  can_undo: boolean;
  undone?: string | null;
  eta?: MixEta;
  draft?: { id: number; place: number | null };
  render_review?: RenderReview | null;
  /** A member's first mix only (mixes.first_peak): how the planner itself rated each hand-off it
   * planned, for the first-listen recap. */
  first_listen?: { seams: { from: number; to: number; score: number }[] };
};

export type DraftInfo = {
  id: number;
  name: string;
  songs: number;
  seconds: number;
  seams: number;
  ready: number;
  failed: number;
  waiting: number;
  rendering: boolean;
  place: number | null;
  eta: Eta | null;
  to_render: number;
  missing: number;
  /** The draft's songs in order, for its Mix Sleeve. An older server doesn't send it. */
  song_ids?: number[];
};

export type DraftList = {
  drafts: DraftInfo[];
  current: { name: string; songs: number; left: number; eta: Eta };
  out_of_room: boolean;
};

export type SeamOptions = {
  moves: { name: string; label: string; description: string; available: boolean; reason: string | null }[];
  exits: { bar: number; time: number; kind: string }[];
  entries: { bar: number; time: number; kind: string }[];
  lengths: number[];
  studio?: { available: boolean; reason: string | null };
  links: { phrase: string; line_a: string; line_b: string; score: number }[];
  tempo_gap: number;
  keys: string[];
};

export type Status = {
  counts: Record<string, number>;
  steering: {
    mix_language: string;
    stems: string;
    energy_arc: number[] | null;
    target: string | null;
    target_label?: string | null;
  };
  moves: Record<string, string>;
  analysis_running: boolean;
  analysing: number[];
  mix_rendering: boolean;
  mixes_in_line?: number;
  transitions_ready?: number;
  new_songs?: { count: number; first: string | null; at: number } | null;
  eta?: {
    analysis: Eta & { songs: number; after_mix: boolean };
    line: Record<string, number>;
    jobs: Record<string, number>;
    accuracy?: { jobs: number; typical_miss: number | null };
  };
  /** `found` and `done` (files in the folder, files looked at) arrive while a scan runs, once the
   * folder has been listed; older servers never send them. */
  scan: { status: string; folder?: string; music?: number; set_aside?: number; error?: string; found?: number; done?: number };
  /** Each feature flag and whether it's on in this build. An older server doesn't say. */
  flags?: Record<string, boolean>;
  /** library.places, in a Cloud shell with a cloud library: how many songs are kept where. Kept
   * out of `counts`, whose values are all plain numbers. */
  places?: PlaceCounts;
};

/** library.places: songs on this device, in the cloud library, in both, on another of the
 * member's devices, and in no place at all (no device holds it and there is no cloud copy). */
export type PlaceCounts = { here: number; cloud: number; both: number; other: number; none: number };

/** library.places: one song's copy in the cloud library, every kept copy of it counted. */
export type CloudCopy = { asset_id: string; bytes: number; format: string | null; copies: number; measuring?: boolean };

/** library.places: where one song is kept, each place on its own. `device` is this device:
 * plays, needs permission again, needs choosing again, or not here. `other` names the member's
 * other devices that hold it (open now, or not), and `devices` is how many devices the server
 * counts holding it, this one perhaps among them. */
export type SongPlacesInfo = {
  device: 'here' | 'reauth' | 'reconnect' | null;
  cloud: CloudCopy | null;
  other: { devices: number; online: readonly string[]; before: readonly string[] };
};

export type SongRow = {
  id: number;
  artist: string | null;
  title: string | null;
  genre: string | null;
  duration: number;
  bpm: number | null;
  camelot: string | null;
  lyric_status: string | null;
  never: boolean;
  priority: boolean;
  /** ADR-0475 R5: where it would play, said only when that is not this device. */
  where?: string;
};

export type SongDetail = {
  id: number;
  artist: string;
  title: string;
  duration: number;
  bpm: number;
  key: string;
  peaks: number[];
  bar_times?: number[];
  beat_times?: number[];
  beats_per_bar?: number;
  sections: { label: string; start: number; end: number }[];
  lines: { start: number; end: number; text: string; words?: { start: number; end: number }[] }[];
  lyric_status?: string | null;
};

/** cloud.listen_grid: a song's measured grid, from `GET /api/song-facts/{song_id}/grid`. */
export type SongGrid = Pick<SongDetail, 'bpm' | 'sections'> & { id: number; beat_times: number[]; bar_times: number[]; beats_per_bar: number };

export type Link = {
  phrase: string;
  kind: string;
  a: number;
  b: number;
  artist_a: string;
  title_a: string;
  artist_b: string;
  title_b: string;
  line_a: string;
  line_b: string;
  moves: string[];
  move: string;
  state: SeamState;
  worked: boolean;
};

export type LinkList = { links: Link[]; prepared: number; preparing: number; eta?: number };

export type VibeCard = {
  key: string;
  name: string;
  blurb: string;
  songs: number;
  ready: boolean;
  needs: number;
  artists: string[];
  group: string;
  family: string | null;
  tempo: [number, number] | null;
  moves: string;
  seconds: number;
  /** GP-0259-07: the measured song facts this idea chooses by; older servers omit it */
  basis?: string[];
};

export type Suggestion = {
  song_id: number;
  artist: string;
  title: string;
  bpm: number | null;
  key: string | null;
  duration: number;
  reason: string;
  analysed: boolean;
};

export type Storage = {
  used_bytes: number;
  cache_bytes: number;
  kept_bytes: number;
  budget_bytes: number;
  largest_budget_bytes: number;
  smallest_budget_bytes: number;
  free_bytes: number;
  total_bytes: number;
};

/** What went wrong, so a page can tell a missing thing from a conflict from a stopped server. */
export class ApiError extends Error {
  status: number;
  code: string;
  /** T0244: the request's own operation id, the same one Diagnostics lists beside its outcome. */
  operation: string;

  constructor(message: string, status: number, code = '', operation = '') {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.operation = operation;
  }
}

/** The operation id a request was sent with, if it had one. */
function operationOf(init?: RequestInit): string {
  const headers = init?.headers;
  if (!headers) return '';
  if (headers instanceof Headers) return headers.get('x-operation-id') ?? '';
  if (Array.isArray(headers)) return headers.find(([name]) => name.toLowerCase() === 'x-operation-id')?.[1] ?? '';
  return (headers as Record<string, string>)['x-operation-id'] ?? '';
}

/** What a stopped server looks like to someone using the app, wherever it comes up. It doesn't say
 * whether a change got through, because when the connection drops nobody can know. */
export const OFFLINE_WORDS = 'Can’t reach SelectaDJ right now. Try again in a moment.';

/** The server broke, rather than saying no. Its own "Internal Server Error" helps nobody. */
export const SERVER_FAILED_WORDS = 'Something went wrong inside SelectaDJ. Your music and mixes are safe. Try again.';

export type ProblemKind = 'offline' | 'missing' | 'conflict' | 'invalid' | 'storage' | 'server' | 'off';

export function problemKind(error: unknown): ProblemKind {
  if (!(error instanceof ApiError)) return 'offline';
  if (error.code === 'flag_off') return 'off';
  if (error.code === 'storage_full') return 'storage';
  if (error.status === 404) return 'missing';
  if (error.status === 409) return 'conflict';
  if (error.status >= 400 && error.status < 500) return 'invalid';
  return 'server';
}

/** T0094: when a change got no answer at all (the server stopped, restarted or the connection
 * dropped), it is sent again with the same operation id after these pauses. The server keeps the
 * first answer to every operation on disk, so a change that did land comes back as its first
 * answer instead of happening twice. Tests turn the pauses off in src/test/setup.ts. */
let mutationRetryDelays: readonly number[] = [500, 1500];
export function setMutationRetryDelays(delays: readonly number[]) {
  mutationRetryDelays = delays;
}

/** A fresh id for one change, safe for the server to echo and list (`kind-random`). */
function newOperationId(kind = 'op'): string {
  const random = randomId();
  return `${kind}-${random}`;
}

export async function send<T>(path: string, init?: RequestInit): Promise<T> {
  // Reads have a recovery deadline. Never abort a mutation and imply it did not happen.
  const controller = !init?.method || init.method === 'GET' ? new AbortController() : null;
  const timeout = controller ? window.setTimeout(() => controller.abort(), 20000) : null;
  const resendable = init?.method === 'POST' && !!operationOf(init);
  try {
  let response: Response;
  for (let attempt = 0; ; attempt += 1) {
    try {
      response = await fetch(`/api${path}`, controller ? { ...init, signal: controller.signal } : init);
      break;
    } catch (error) {
      // only "nothing answered": a refusal or an error reply is an answer and is never resent
      if (!resendable || !(error instanceof TypeError) || attempt >= mutationRetryDelays.length) throw error;
      await new Promise((done) => window.setTimeout(done, mutationRetryDelays[attempt]));
    }
  }
  if (!response.ok) {
    // a page can tell a missing route from anything else, because an older server won't have new ones
    let detail = response.status === 404 ? 'Not Found' : response.status >= 500 ? SERVER_FAILED_WORDS : 'SelectaDJ couldn’t do that. Try again.';
    let code = '';
    try {
      const body = await response.json();
      // a framework's bare "Internal Server Error" says nothing a listener can use; keep ours
      const generic = response.status >= 500 && body.detail === 'Internal Server Error';
      detail = typeof body.detail === 'string' && !generic ? body.detail : detail;
      code = body.code ?? '';
    } catch {
      /* the status text will do */
    }
    // an id post() made up only for resending is not one a page can look up in Diagnostics (T0244)
    throw new ApiError(detail, response.status, code, init && madeUpIds.has(init) ? '' : operationOf(init));
  }
  return await response.json();
  } catch (error) {
    if (controller?.signal.aborted) throw new ApiError('SelectaDJ is taking too long to respond. Try again.', 408, 'read_timeout');
    // what a browser throws when nothing answered at all, in words that only make sense to a developer
    if (error instanceof TypeError) throw new Error(OFFLINE_WORDS);
    throw error;
  } finally {
    if (timeout !== null) window.clearTimeout(timeout);
  }
}

/** How long a page waits for a change's answer before it frees its controls and says so. */
const ANSWER_LIMIT_MS = 45_000;

/** Waits for `work`, but not for ever: with no answer after `ms` it rejects with the same 408 a slow
 * read gets, so the page can offer another go. The work itself is never cancelled (a change may
 * still land), and an answer that comes after the limit is handed to `late`. */
export function answerWithin<T>(work: Promise<T>, ms = ANSWER_LIMIT_MS, late?: (value: T) => void): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    let over = false;
    const timer = window.setTimeout(() => {
      over = true;
      reject(new ApiError('SelectaDJ is taking too long to respond. Try again.', 408, 'answer_timeout'));
    }, ms);
    work.then(
      (value) => { window.clearTimeout(timer); if (over) late?.(value); else resolve(value); },
      (error) => { window.clearTimeout(timer); if (!over) reject(error); },
    );
  });
}

/** How a view asks the server for anything (ADR-0462): the exact shape of the injected client.
 * Locally it is `send` over the relative `/api`; in Cloud it is the authenticated client with the
 * bearer token and workspace header. Views receive one on `ViewProps.request` and never import the
 * local client directly (importBoundaries.test.ts holds them to it). */
export type Request = <T>(path: string, init?: RequestInit) => Promise<T>;

/** A JSON request's init: the method, then the body as JSON with its content type, and any extra
 * headers. With no body it is the method alone. */
export function jsonInit(method: string, body?: unknown, headers?: Record<string, string>): RequestInit {
  if (body === undefined) return headers ? { method, headers } : { method };
  return { method, headers: { 'content-type': 'application/json', ...headers }, body: JSON.stringify(body) };
}

/** The local client as a `Request`: what App injects, and what standalone local surfaces default to. */
export const request: Request = (path, init) => send(path, init);

export type Client = {
  get: <T>(path: string) => Promise<T>;
  post: <T>(path: string, body?: unknown, headers?: Record<string, string>) => Promise<T>;
  del: <T>(path: string, headers?: Record<string, string>) => Promise<T>;
};

/** One client per request, made once: a view calling `clientFor(request)` on every render gets the
 * same client back, so it is as stable in hook dependencies as the old module-level `get`. */
const clients = new WeakMap<Request, Client>();

/** get/post/del over an injected request, with the local helpers' exact semantics. */
export function clientFor(via: Request = request): Client {
  const known = clients.get(via);
  if (known) return known;
  const made: Client = {
    get: <T,>(path: string): Promise<T> => via<T>(path),
    // The operation-id behaviour is identical to the local `post`: every change carries one
    // (T0094), and an id made up here is remembered so an ApiError does not present it as
    // something Diagnostics could look up (T0244).
    post: <T,>(path: string, body?: unknown, headers?: Record<string, string>): Promise<T> => {
      const init: RequestInit = {
        method: 'POST',
        headers: { 'content-type': 'application/json', 'x-operation-id': newOperationId(), ...headers },
        body: JSON.stringify(body ?? {}),
      };
      if (!headers || !('x-operation-id' in headers)) madeUpIds.add(init);
      return via<T>(path, init);
    },
    del: <T,>(path: string, headers?: Record<string, string>): Promise<T> => via<T>(path, { method: 'DELETE', headers }),
  };
  clients.set(via, made);
  return made;
}

export const get = <T,>(path: string) => send<T>(path);

/** T0068: raw bytes from the local server (song and stem audio, seam clips, backups), which the JSON
 * helpers above do not carry. Callers check `ok` themselves, because each says its own words. */
export const fetchBytes = (path: string, init?: RequestInit): Promise<Response> =>
  init ? fetch(`/api${path}`, init) : fetch(`/api${path}`);

/** Requests whose operation id post() made up, rather than the page choosing it. */
const madeUpIds = new WeakSet<RequestInit>();

// T0094: every change carries an operation id, so resending it after a lost answer is safe.
export const post = <T,>(path: string, body?: unknown, headers?: Record<string, string>) => clientFor(request).post<T>(path, body, headers);

export const del = <T,>(path: string, headers?: Record<string, string>) => clientFor(request).del<T>(path, headers);

export type LibrarySong = {
  id: number;
  artist: string | null;
  title: string | null;
  genre: string | null;
  /** library.album_year: the album and year the file's tags gave; absent when the flag is off. */
  album?: string | null;
  year?: number | null;
  duration: number;
  bpm: number | null;
  camelot: string | null;
  detected_bpm: number | null;
  detected_camelot: string | null;
  override_bpm: number | null;
  override_camelot: string | null;
  music_override: number | null;
  energy: number | null;
  grid_confidence: number | null;
  lyric_status: string | null;
  never: boolean;
  priority: boolean;
  match?: string | null;
  readiness: { status: string; reason: string };
  /** Where this song can play from, in a shell whose music lives on the member's devices
   * (local-first Cloud, BF-0462-04). The local server never sends it: its files are on this computer. */
  availability?: SongAvailability;
  /** ADR-0469 amendment 2: the files of this one song, when the person has more than one (two
   * folders with the same song, an MP3 and a FLAC). Shown in the song's details; never as rows. */
  versions?: SongVersion[];
  /** library.places: where the song is kept (this device, the cloud library, other devices). */
  places?: SongPlacesInfo;
};

/** One file of a song: its own catalogue id, length and format, whether this device holds it,
 * and whether it is the id the song is known by (its mixes and requests use that one). */
export type SongVersion = { id: number; length: number; format: string | null; here: boolean; primary: boolean };

/** here: a file on this device that opens; reauth: on this device, but the browser needs the
 * member's permission again; hosted: a hosted copy in SelectaDJ Cloud plays it; elsewhere: on
 * another of the member's devices, not this one; nowhere: on none of their devices right now. */
/** `reconnect`: connected on this device before, by files picked for one visit; picking them
 * again plays them (the browser keeps no lasting access to picked files). */
export type SongAvailability = 'here' | 'reauth' | 'reconnect' | 'hosted' | 'elsewhere' | 'nowhere';

export type LibraryPage = { songs: LibrarySong[]; total: number; next: string | null };

export type Jobs = {
  worker: { running: boolean; rendering_the_mix: boolean };
  mix: { queued: number; rendering: number; failed: number; none: number; ready: number };
  drafts_in_line: number;
  storage_full: boolean;
  analysis: { running: boolean; paused: boolean; asked_for: number; left: number };
  failed_seams: { from: string; to: string; why?: string }[];
  failed_songs: { id: number; title: string | null; artist: string | null }[];
  estimates: string;
};

export type Folders = {
  folders: { path: string; available: boolean; songs: number }[];
  watch_every: number;
};

/** Saving a mix to a file, as a job that outlives whatever started it. `seams_ready` is a real count of
 * the transitions in this job's snapshot. There's deliberately no percentage. */
export type ExportJobState = 'preparing' | 'encoding' | 'ready' | 'failed' | 'cancelling' | 'cancelled' | 'interrupted' | 'expired';

export type ExportJob = {
  id: string;
  state: ExportJobState;
  scope: 'current' | 'draft';
  draft: number | null;
  mix_name: string;
  /** Stable identity of the frozen song order and rendered transitions. Older saved jobs may omit it. */
  revision?: string;
  songs: { song_id: number; title: string; artist: string }[];
  seams: { key: string; from: string; to: string }[];
  seams_total: number;
  seams_ready: number;
  seconds_estimate: number;
  name: string;
  seconds: number | null;
  error: string | null;
  created_at: number;
  can_cancel: boolean;
  quiet_seconds: number;
  /** The finished file's peak level, 0 to 1, in even slices, measured while it was verified. */
  shape?: number[] | null;
  /** Cloud in the browser: the finished file, kept in this tab's memory (localExport.ts). */
  url?: string;
};

/** What Selecta can say about a folder before reading it, from GET /api/folders/check. */
export type FolderCheck = {
  ok: boolean;
  kind: 'ok' | 'missing' | 'invalid' | 'not_a_folder' | 'no_access' | 'already_added' | 'inside_added' | 'empty' | 'no_audio';
  reason: string;
  path: string;
  audio_files: number | null;
};
