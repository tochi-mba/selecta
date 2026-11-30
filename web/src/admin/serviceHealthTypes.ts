// What GET /api/admin/health answers (src/selecta/admin/service_health.py), and the words the
// Service health page uses for its numbers.

export type Fail = { error: string };
export type Window = 'hour' | 'day';

export type Group = {
  group: string; requests: number; errors_5xx: number; over_5s: number; over_20s: number;
  p50_ms: number | null; p95_ms: number | null; p99_ms: number | null; max_ms: number | null; mean_ms: number | null;
};
export type Process = {
  process_id: string; host: string; started_at: number; last_seen_at: number; stopped_at: number | null;
  alive: boolean; ended: 'clean' | 'without a clean stop' | null; memory_bytes: number | null; peak_bytes: number | null;
  limit_bytes: number | null; limit_source: string | null; checks_waiting: number; checks_running: number;
};
export type Api = {
  measured: boolean; processes: Process[]; live_processes: number;
  memory: { now_bytes: number | null; peak_bytes: number | null; limit_bytes: number | null; limit_source: string | null };
  restarts: { starts: number; unclean: number };
  total: Group; groups: Group[];
  slow_routes: { route: string; over_5s: number; over_20s: number }[];
};
export type Who = { workspace_id: string; user_id: string | null; email: string | null };
export type Uploads = {
  planned: number; finished: number; accepted: number; refused: number;
  refused_by_code: { code: string; count: number }[];
  waiting_for_check: number; checks_waiting_now: number; checks_running_now: number;
  check_waits: number; check_wait_avg_s: number | null; check_wait_max_s: number | null; busy_429: number; checks_done: number;
  bytes_accepted: number; bytes_per_hour: number | null; checks_at_once: number; check_wait_s: number;
  accounts: (Who & { uploads: number; accepted: number; refused: number; bytes_accepted: number })[];
  can_open: boolean;
};
export type Browsers = {
  unreachable: number; offline: number; accounts: number; closed_while_unreachable: number;
  median_ms: number | null; longest_ms: number | null; short_share: number | null;
  lengths: { label: string; count: number }[];
  busiest_five_minutes: { count: number; at: number } | null;
  accounts_top: (Who & { episodes: number })[];
  can_open: boolean; capped: boolean;
};
export type Rule = { kind: string; label: string; state: 'firing' | 'ok' | 'unknown'; value: string; threshold: string; means: string; todo: string };
export type HealthAlert = { id: string; created_at: number; kind: string; summary: string; acknowledged_at: number | null };
export type Health = {
  now: number; window: Window;
  api: Api | Fail; uploads: Uploads | Fail; browsers: Browsers | Fail; rules: Rule[] | Fail; alerts: HealthAlert[] | Fail;
  settings: { restarts_per_hour: number; unreachable_episodes: number; memory_limit_env: string };
};

export function failed<T>(value: T | Fail | undefined): value is Fail {
  return !!value && typeof value === 'object' && !Array.isArray(value) && 'error' in (value as object);
}

/** "340 ms", "4.6 s", "1 min 20 s". */
export function duration(ms: number | null | undefined): string {
  if (ms === null || ms === undefined) return 'none';
  if (ms < 1000) return `${Math.round(ms)} ms`;
  if (ms < 60_000) return `${(ms / 1000).toFixed(ms < 10_000 ? 1 : 0)} s`;
  const minutes = Math.floor(ms / 60_000); const seconds = Math.round((ms % 60_000) / 1000);
  return seconds ? `${minutes} min ${seconds} s` : `${minutes} min`;
}

/** Binary megabytes, as an instance's memory limit is set: "412 MB of 512 MB". */
export function megabytes(value: number | null | undefined): string {
  if (value === null || value === undefined) return 'unknown';
  return `${Math.round(value / 1024 / 1024)} MB`;
}

export function share(part: number | null | undefined, whole: number | null | undefined): number | null {
  if (part === null || part === undefined || !whole) return null;
  return part / whole;
}

export const RULE_TONE = { firing: 'bad', ok: 'ok', unknown: 'neutral' } as const;
export const RULE_WORDS = { firing: 'Firing', ok: 'Quiet', unknown: 'Not measured yet' } as const;

/** Each number on the page: what it means and what to do when it looks wrong. */
export const MEANING: Record<string, [string, string]> = {
  memory: ['The most memory any live API process uses now, as its container counts it (upload check children included), against the instance’s limit.', 'Over 85% for long: lower SELECTA_UPLOAD_CHECKS_AT_ONCE, or move the API service to a bigger instance and set SELECTA_MEMORY_LIMIT_MB to match.'],
  peak: ['The highest memory any API process reached in this window, sampled every 5 seconds.', 'A peak near the limit with restarts beside it is an out-of-memory kill. Look at what was uploading then.'],
  starts: ['API processes that started in this window. A deploy starts new ones too.', 'Many starts with no deploy: read Ended without a clean stop.'],
  unclean: ['Processes that stopped reporting without stopping cleanly: killed for memory, or crashed. A deploy stops cleanly and is not counted.', 'Look at the peak memory and Render’s events for the API service at those times.'],
  requests: ['Requests the API answered, with the time to the first byte of each answer.', 'Nothing to do on its own; read it beside the times.'],
  p95: ['95 of every 100 requests were answered faster than this. Upload checks and CORS preflights are left out.', 'Over a second or two: look at Slow routes and Checks waiting. Over 5 s for 5 minutes raises an alert.'],
  errors: ['Answers with a 5xx status: the API failed, or a refusal the server meant as unavailable.', 'Read the API logs for the route groups with errors.'],
  slow: ['Requests over 5 seconds, and over 20 seconds, to the first byte.', 'One route alone: read its logs. Every route at once: the instance is starved of CPU or memory.'],
  planned: ['Files members asked to upload in this window.', 'Nothing on its own; a burst here explains load elsewhere.'],
  finished: ['Uploads whose transfer to storage finished in this window (checked or waiting for a check).', 'Far below Planned for long: transfers are stalling in browsers.'],
  accepted: ['Uploads checked and kept as songs.', 'None while many finish: look at Refused and Checks waiting.'],
  refused: ['Uploads the check refused, by code. upload_check_busy is not here: it is a wait, not a verdict.', 'Mostly one code (not_audio, too_long): a member’s files, nothing to fix. validation_timeout or validation_failed rising: the instance is too slow for the checks.'],
  waiting_check: ['Songs uploaded whose check has not run yet: their uploader asks again after each upload_check_busy.', 'Stays high: checks are queued behind each other. See Checks waiting.'],
  checks_waiting: ['Checks waiting for a turn now, across the live API processes. Each process runs only a few at once.', 'Stays high: lower SELECTA_UPLOAD_CHECKS_AT_ONCE if memory is the problem, or give the API more CPU so each check is quicker.'],
  checks_running: ['Checks running now, each in its own sandboxed process.', 'Always at the limit: uploads are arriving faster than they are checked.'],
  wait: ['How long a check waited for its turn in this window, on average and at the longest.', 'Near SELECTA_UPLOAD_CHECK_WAIT_S (45 s): checks are being refused as busy; give the API more CPU.'],
  busy: ['Checks that waited the whole allowed time and answered 429 upload_check_busy. The uploader asks again by itself; nothing is lost.', 'Many: the check queue is overloaded. See Checks waiting.'],
  bytes: ['Bytes of accepted uploads in this window, and per hour.', 'Nothing on its own; it shows how heavy the upload traffic is.'],
  unreachable: ['Times a member’s browser had a network but SelectaDJ’s service did not answer it, reported when the service came back or the page closed.', 'Many short ones are the service flapping: look at Memory, Restarts and Requests.'],
  episode_length: ['How long the episodes lasted. Under 30 seconds is a blip; minutes is an outage.', 'Mostly short: the service is up but too slow or restarting. Long: it was down.'],
  busiest: ['The most episodes that ended in any five minutes of this window.', 'A spike lines up with a restart or a memory peak above.'],
  offline: ['Times a browser lost its own network. This is the member’s connection, not SelectaDJ.', 'Nothing to fix on the service.'],
};
